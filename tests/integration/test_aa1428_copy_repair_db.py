"""AA-1428 slice 3 on real Postgres (conftest replays every migration; each test runs in one transaction that is rolled
back): scripts/aa1428/copy_repair_masters.py with services/content_generation/copy_repair_store.py.

* PLAN, GENERATE, APPLY: a new approved version with only the flagged sentences changed is published through
  ``process_export``; the old version stays; the tour stays active and gets no review row; the same APPLY again and the
  next PLAN find nothing to do;
* a partly repaired tour is published and not demoted;
* a version written whose publish failed is published by the next run, never written twice;
* a repair rolled back by a person is never published again, and the recompose reads the same history right;
* a tour locked by a person, or with a newer draft, is left alone.

process_export opens its own connection: it gets the test connection (never closed). The writer is a fake ($0).
Invented tours and places only (the country is a real one: raw_tours.country must be a listed country name)."""
import importlib.util
import json
import os
import sys
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import AsyncMock, patch

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.insert(0, os.path.dirname(__file__))
from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402

import services.jobs.a3_atomize_job  # noqa: E402,F401  (registers the a3_atomize kind process_export enqueues)

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
MASTER = "00000000-0000-0000-0000-000000000001"
BATCH_ID = "00000000-0000-0000-0000-000000000002"
SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "aa1428" / "copy_repair_masters.py"

SRC_ITIN = ("Day 1: Arrive in Velmora and walk along the canal to the guesthouse. Grade: moderate.\nMeals: D\n"
            "Day 2: Walk up Corran Ridge to the chapel, the oldest in the valley, and back.\nMeals: B")
RATES, OLDEST = "The source rates the day as moderate.", "Walk to the chapel, described in the source as the oldest."
PAGE_ITIN = (f"Day 1 — Arrive in Velmora\nArrive in Velmora and walk along the canal. {RATES}\nMeals: D\n\n"
             f"Day 2 — Corran Ridge walk\n{OLDEST} Then return to the station.\nMeals: B")
SUMMARY = "A two-day walking break in Velmora. The source gives May as the best time to go."
ANSWERS = {RATES: "The day is moderate.", OLDEST: "Walk to the chapel, the oldest in the valley.",
           "The source gives May as the best time to go.": "May is the best time to go."}
META = ("A two-day walking break in Velmora, Vietnam, with a canal walk to the guesthouse and a climb up "
        "Corran Ridge to the chapel before the station.")


class _NoClose:
    def __init__(self, conn):
        self._conn = conn

    def __getattr__(self, name):
        return getattr(self._conn, name)

    async def close(self):
        return None


class _OneConnPool:
    def __init__(self, conn):
        self.conn = conn

    @asynccontextmanager
    async def acquire(self, timeout=None):
        yield self.conn


@pytest_asyncio.fixture
async def conn():
    c = await asyncpg.connect(DSN)
    tr = c.transaction()
    await tr.start()
    try:
        yield c
    finally:
        await tr.rollback()
        await c.close()


@pytest.fixture(autouse=True)
def _no_recompute(monkeypatch):
    from services.content_generation import copy_repair_store as store
    monkeypatch.setattr("services.tour_lifecycle.effects.recompute_after_status_change", AsyncMock())
    monkeypatch.setattr(store, "prices", lambda _model: (2e-6, 1e-5))


async def _master(conn) -> tuple[str, str]:
    tour_id = uuid.uuid4()
    await conn.execute(
        "INSERT INTO silver_aa_internal.raw_tours (tour_id, tenant_id, batch_id, src_name, country, duration, "
        "src_itineraries, source_status, source_group_id, source_version) "
        "VALUES ($1, $2, $3, 'Velmora Ridge 2D', 'Vietnam', '2 days', $4, 'active', $5, 1)",
        tour_id, MASTER, BATCH_ID, SRC_ITIN, uuid.uuid4())
    meta = {"writer_version": "v2", "grounding": {"found": 0, "violations": []},
            "final_contract": {"verdict": "publish"}, "s1_job_id": str(uuid.uuid4())}
    gc = await conn.fetchval(
        "INSERT INTO silver_aa_internal.generated_content (tour_id, tenant_id, version_num, aa_name, aa_subtitle, "
        "aa_summary, aa_highlights, aa_itineraries, seo_title, seo_meta, status, metadata, model_editorial) "
        "VALUES ($1, $2, 1, 'Velmora Canal and Corran Ridge Walk', 'Two easy walking days from Velmora.', $3, "
        "'[\"Canal walk in Velmora\", \"Corran Ridge chapel\", \"Guesthouse night by the canal\"]'::jsonb, $4, "
        "'Velmora Canal and Corran Ridge Walk, 2 Days', $5, 'approved', $6::jsonb, 'invented-model') RETURNING id",
        tour_id, MASTER, SUMMARY, PAGE_ITIN, META, json.dumps(meta))
    await conn.execute(
        "INSERT INTO silver_aa_internal.quality_scores (generated_content_id, tour_id, tenant_id, score_overall, "
        "failure_codes, brand_audit_status, brand_audit_codes, brand_audit_issues, passed_count, failed_count) "
        "VALUES ($1, $2, $3, 9.5, '[]', 'pass', '[]', '[]', 4, 0)", gc, tour_id, MASTER)
    await conn.execute(
        "INSERT INTO gold_aa_internal.published_tours (tour_id, generated_content_id, tenant_id, aa_name, aa_summary, "
        "aa_itineraries, master_status) VALUES ($1, $2, $3, 'Velmora Canal and Corran Ridge Walk', $4, $5, 'active')",
        tour_id, gc, MASTER, SUMMARY, PAGE_ITIN)
    return str(tour_id), str(gc)


def _writer(answers: dict):
    def _repair(generated, _violations, _tour, **_kw):
        return {"generated": {k: answers.get(v, v) for k, v in generated.items()}, "error": "", "cost_usd": 0.0}
    return _repair


class _Desk:
    """The three steps as the orchestrator runs them, with the proposals file in memory."""

    def __init__(self, conn, tours: list[str]):
        spec = importlib.util.spec_from_file_location("copy_repair_masters", SCRIPT)
        self.mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.mod)
        self.conn, self.ids, self.files = conn, ",".join(tours), {}

    async def run(self, env: dict, **kw) -> tuple[int, list[str]]:
        from services.export import handler
        out: list[str] = []
        with patch.object(handler.asyncpg, "connect", AsyncMock(return_value=_NoClose(self.conn))):
            code = await self.mod.run(_OneConnPool(self.conn), {"TOUR_IDS": self.ids, **env}, out=out.append, **kw)
        return code, out

    async def generate(self, answers: dict) -> str:
        """The pin of the proposals."""
        _code, out = await self.run({})
        code, out = await self.run({"GENERATE": "1", "PIN": _pin(out), "MAX_USD": "5"}, repair=_writer(answers),
                                   save=self.files.__setitem__)
        assert code == 0, out
        return _pin(out)

    async def apply(self, pin: str, **kw) -> tuple[int, list[str]]:
        return await self.run({"APPLY": "1", "PIN": pin, "PROPOSALS": "memory"},
                              read=lambda _where: list(self.files.values())[-1], **kw)


def _pin(out: list[str]) -> str:
    return next(ln for ln in out if ln.startswith("PIN=")).removeprefix("PIN=")


async def _versions(conn, tour: str) -> list:
    return await conn.fetch("SELECT id::text AS id, version_num, status::text AS status, aa_summary, aa_itineraries, "
                            "aa_name, aa_highlights::text AS aa_highlights, seo_title, seo_meta, mobile_card_text, "
                            "metadata FROM silver_aa_internal.generated_content WHERE tour_id = $1 "
                            "ORDER BY version_num", uuid.UUID(tour))


async def _served(conn, tour: str):
    return await conn.fetchrow("SELECT generated_content_id::text AS id, aa_summary, aa_itineraries, "
                               "master_status::text AS master_status FROM gold_aa_internal.published_tours "
                               "WHERE tour_id = $1", uuid.UUID(tour))


async def _jobs_done(conn, tour: str) -> None:
    await conn.execute("UPDATE shared.job SET status = 'succeeded' WHERE kind = 'a3_atomize' "
                       "AND payload->>'tour_id' = $1", tour)


@pytest.mark.asyncio
async def test_plan_generate_apply_and_a_second_run_is_a_no_op(conn):
    tour, old = await _master(conn)
    desk = _Desk(conn, [tour])
    code, out = await desk.run({})
    assert code == 0 and "model=1" in out[1] and "for_the_model=3 unmapped=0" in out[2], out
    pin = await desk.generate(ANSWERS)
    assert len(await _versions(conn, tour)) == 1            # PLAN and GENERATE wrote no tour

    code, out = await desk.apply(pin)
    assert code == 0 and out[-1] == "applied: published=1", out
    v1, v2 = await _versions(conn, tour)
    want = PAGE_ITIN
    for before, after in ANSWERS.items():
        want = want.replace(before, after)
    assert v2["status"] == "approved" and v2["aa_itineraries"] == want
    assert v2["aa_summary"] == "A two-day walking break in Velmora. May is the best time to go."
    for same in ("aa_name", "aa_highlights", "seo_title", "seo_meta", "mobile_card_text"):
        assert v2[same] == v1[same], same
    assert v1["id"] == old and v1["aa_itineraries"] == PAGE_ITIN and v1["status"] == "approved"
    md = json.loads(v2["metadata"])
    assert md["copy_repair_of"] == old and md["writer"] == "copy-repair-v1" and "s1_job_id" not in md
    assert md["copy_repair"]["fields"] == ["summary", "itineraries"] and "published_at" in md["copy_repair"]
    assert md["final_contract"]["verdict"] == "publish"
    served = await _served(conn, tour)
    assert dict(served) == {"id": v2["id"], "aa_summary": v2["aa_summary"], "aa_itineraries": want,
                            "master_status": "active"}
    score = await conn.fetchrow("SELECT validator_fn_version, score_overall::float AS score FROM "
                                "silver_aa_internal.quality_scores WHERE generated_content_id = $1",
                                uuid.UUID(v2["id"]))
    assert score["validator_fn_version"] == "copy-repair-v1" and score["score"] == 9.5
    job = await conn.fetchrow("SELECT created_by, payload->>'version_id' AS version_id FROM shared.job "
                              "WHERE kind = 'a3_atomize' AND payload->>'tour_id' = $1", tour)
    assert dict(job) == {"created_by": "system:copy-repair", "version_id": v2["id"]}

    code, out = await desk.apply(pin)
    assert code == 0 and "already_applied=1" in out[0] and out[-1] == "applied: nothing due", out
    _code, out = await desk.run({})
    assert "clean=1" in out[1] and _pin(out).startswith("0:") and len(await _versions(conn, tour)) == 2


@pytest.mark.asyncio
async def test_a_partly_repaired_tour_is_published_and_not_demoted(conn):
    tour, _old = await _master(conn)
    desk = _Desk(conn, [tour])
    pin = await desk.generate({RATES: ANSWERS[RATES]})
    code, out = await desk.apply(pin)
    assert code == 0 and "partly=1" in out[0] and out[-1] == "applied: published=1", out
    _v1, v2 = await _versions(conn, tour)
    served = await _served(conn, tour)
    assert served["id"] == v2["id"] and served["master_status"] == "active" and v2["status"] == "approved"
    assert RATES not in v2["aa_itineraries"] and OLDEST in v2["aa_itineraries"] and v2["aa_summary"] == SUMMARY
    assert await conn.fetchval("SELECT count(*) AS n FROM silver_aa_internal.review_queue WHERE tour_id = $1",
                               uuid.UUID(tour)) == 0


@pytest.mark.asyncio
async def test_a_publish_that_failed_is_resumed_not_written_twice(conn):
    tour, old = await _master(conn)
    desk = _Desk(conn, [tour])
    pin = await desk.generate(ANSWERS)
    code, out = await desk.apply(pin, publish=AsyncMock(side_effect=RuntimeError("publish down")))
    assert code == 1 and "publish_failed=1" in out[-1] and (await _served(conn, tour))["id"] == old
    code, out = await desk.apply(pin)
    assert code == 0 and "resume=1" in out[0] and out[-1] == "applied: published=1", out
    versions = await _versions(conn, tour)
    assert len(versions) == 2 and (await _served(conn, tour))["id"] == versions[1]["id"]


@pytest.mark.asyncio
async def test_a_repair_a_person_rolled_back_is_never_published_again(conn):
    from services.content_generation import s1_recompose_store as st
    from services.export import handler
    tour, old = await _master(conn)
    desk = _Desk(conn, [tour])
    pin = await desk.generate(ANSWERS)
    assert (await desk.apply(pin))[0] == 0
    await _jobs_done(conn, tour)
    with patch.object(handler.asyncpg, "connect", AsyncMock(return_value=_NoClose(conn))):
        await handler.process_export(old, contract_exit="promote")
    await _jobs_done(conn, tour)
    _code, out = await desk.run({})
    assert "rolled_back=1" in out[1] and _pin(out).startswith("0:"), out
    code, out = await desk.apply(pin)
    assert code == 0 and "rolled_back=1" in out[0] and (await _served(conn, tour))["id"] == old, out
    # the recompose never takes the repair for a version of its own
    assert st.standing((await st.load(conn, [tour]))[0]) == ("newer_version", "")


@pytest.mark.asyncio
async def test_a_locked_tour_and_a_newer_draft_are_left_alone(conn):
    locked, _ = await _master(conn)
    drafted, _ = await _master(conn)
    desk = _Desk(conn, [locked, drafted])
    pin = await desk.generate(ANSWERS)
    await conn.execute("UPDATE gold_aa_internal.published_tours SET human_lock_at = now(), human_lock_by = 'test' "
                       "WHERE tour_id = $1", uuid.UUID(locked))
    await conn.execute("INSERT INTO silver_aa_internal.generated_content (tour_id, tenant_id, version_num, aa_name, "
                       "status) VALUES ($1, $2, 2, 'A newer draft', 'draft')", uuid.UUID(drafted), MASTER)
    code, out = await desk.apply(pin)
    assert code == 0 and "human_locked=1" in out[0] and "newer_version=1" in out[0], out
    assert out[-1] == "applied: nothing due" and len(await _versions(conn, locked)) == 1


@pytest.mark.asyncio
async def test_an_apply_on_a_wave_needs_it_open_and_holding_the_tour(conn):
    tour, _ = await _master(conn)
    desk = _Desk(conn, [tour])
    pin = await desk.generate(ANSWERS)
    wave = await conn.fetchval("INSERT INTO shared.rerun_wave (name, expected_tour_ids, status, created_by) "
                               "VALUES ('aa1428 copy repair test', $1::uuid[], 'open', 'test') RETURNING id::text",
                               [tour])
    env = {"APPLY": "1", "PIN": pin, "PROPOSALS": "memory", "WAVE_ID": wave}
    await conn.execute("UPDATE shared.rerun_wave SET paused_at = now(), paused_by = 'test' WHERE id = $1",
                       uuid.UUID(wave))
    code, out = await desk.run(env, read=lambda _w: list(desk.files.values())[-1])
    assert code == 2 and "paused" in out[-1]
    await conn.execute("UPDATE shared.rerun_wave SET paused_at = NULL, paused_by = NULL WHERE id = $1",
                       uuid.UUID(wave))
    code, out = await desk.run(env, read=lambda _w: list(desk.files.values())[-1])
    assert code == 0 and out[-1] == "applied: published=1", out


@pytest.mark.asyncio
async def test_the_shared_queries_prepare_for_this_kind(conn):
    from services.content_generation import copy_repair_store as store
    from services.content_generation import s1_recompose_store as st
    await conn.prepare(st.candidates_sql(store.KIND))
    await conn.prepare(st.INSERT_VERSION_SQL)
    await conn.prepare(st.MARK_PUBLISHED_SQL)
