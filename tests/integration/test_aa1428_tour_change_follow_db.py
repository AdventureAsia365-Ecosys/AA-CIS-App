"""AA-1428 (S314 tour sync) on real Postgres (each test in one transaction, rolled back): what hangs on a tour's text
follows the version the tour serves.

* an atomize of a version that is no longer served writes nothing, also when the publish lands while a day is read;
* a re-read brings back an atom the pipeline had retired, never one staff deleted (the mark of the PATCH route, or the
  fan-out job of a delete from before the mark), until staff undo it;
* an atom that moves to another Segment leaves the old one;
* a publish closes the AA tour's own waiting review rows, never the row of an agency's copy, and queues ONE purge of the
  trip pages however many tours are published;
* the "source facts changed" mark goes with a sentence-repaired version.

Invented tours and places only. The model is a fake ($0)."""
import json
import os
import sys
import uuid
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.insert(0, os.path.dirname(__file__))
from conftest import BATCH_ID, DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402

from api.routers import admin_atoms  # noqa: E402
from services.acp_contract import a3_atomize, segment_matching, segment_members  # noqa: E402
from services.content_generation import s1_recompose_store as store  # noqa: E402
from services.jobs import tripplanner_purge_job as purge  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
MASTER = "00000000-0000-0000-0000-000000000001"
TEXT = ("Day 1 — Velmora\nWalk along the canal. Overnight in Velmora Mill.\n\n"
        "Day 2 — Corran Ridge\nClimb Corran Ridge to the chapel.")
HIGHLIGHTS = '["Canal walk", "Corran Ridge chapel"]'          # as process_export hands them over: JSON text
ATOMS = {1: [("Velmora Canal", "walk"), ("Velmora Mill", "visit")], 2: [("Corran Ridge", "climb")]}


class OnePool:
    """A pool of the one test connection, with the read helpers jobs and routes use."""

    def __init__(self, conn):
        self.conn = conn
        for name in ("fetch", "fetchrow", "fetchval", "execute"):
            setattr(self, name, getattr(conn, name))

    @asynccontextmanager
    async def acquire(self, timeout=None):
        yield self.conn


@pytest_asyncio.fixture
async def conn():
    c = await asyncpg.connect(DSN, server_settings={"app.tenant_id": MASTER})
    tr = c.transaction()
    await tr.start()
    try:
        yield c
    finally:
        await tr.rollback()
        await c.close()


async def _version(conn, tour: str, n: int) -> str:
    return str(await conn.fetchval(
        "INSERT INTO silver_aa_internal.generated_content (tour_id, tenant_id, version_num, aa_name, aa_summary, "
        "aa_highlights, aa_itineraries, seo_title, seo_meta, status, metadata) VALUES ($1::uuid, $2, $3, "
        "'Velmora Canal Walk', 'Two days in Velmora.', $5::jsonb, $4, 'Velmora Canal Walk', 'Two days in Velmora.', "
        "'approved', '{}'::jsonb) RETURNING id", tour, MASTER, n, TEXT, HIGHLIGHTS))


async def _tour(conn) -> tuple[str, str]:
    tour = str(uuid.uuid4())
    await conn.execute(
        "INSERT INTO silver_aa_internal.raw_tours (tour_id, tenant_id, batch_id, src_name, country, duration, "
        "src_itineraries, source_status, source_group_id, source_version) "
        "VALUES ($1::uuid, $2, $3, 'zz1428 Velmora', 'Vietnam', '2 days', 'Day 1: Velmora', 'active', $1::uuid, 1)",
        tour, MASTER, BATCH_ID)
    version = await _version(conn, tour, 1)
    await conn.execute(
        "INSERT INTO gold_aa_internal.published_tours (tour_id, generated_content_id, tenant_id, aa_name, aa_summary, "
        "aa_highlights, aa_itineraries, seo_title, seo_meta, master_status) SELECT tour_id, id, tenant_id, aa_name, "
        "aa_summary, aa_highlights, aa_itineraries, seo_title, seo_meta, 'active' "
        "FROM silver_aa_internal.generated_content WHERE id = $1::uuid", version)
    return tour, version


async def _serve(conn, tour: str, version: str) -> None:
    await conn.execute("UPDATE gold_aa_internal.published_tours SET generated_content_id = $2::uuid "
                       "WHERE tour_id = $1::uuid", tour, version)


async def _atomize(conn, tour: str, version: str, atoms=ATOMS, on_read=None, **kw) -> dict:
    """One run of the A3 atomize; ``on_read(day)`` happens while the day is read."""
    days = []

    async def read(prompt, role, **fields):
        day = fields["log_fields"]["day_number"]
        days.append(day)
        if on_read:
            await on_read(day)
        found = [{"place": p, "action": a, "evidence": "", "activity_type": "culture"} for p, a in atoms[day]]
        return found, SimpleNamespace(content="", model_used="fake", input_tokens=1, output_tokens=1, cost_usd=0.0,
                                      stop_reason="end_turn", satellite_account=None, fallback_used=False,
                                      provider="fake"), 1, None
    ledger = AsyncMock()
    with patch.object(a3_atomize, "_ask_atoms", read), \
            patch.object(a3_atomize, "record_call_with_pool", ledger), \
            patch.object(a3_atomize, "billed_fields", lambda _r: {}), \
            patch.object(a3_atomize, "ground_day_atoms", AsyncMock(side_effect=lambda found, *a: found)), \
            patch.object(a3_atomize, "get_stage_config",
                         AsyncMock(return_value=SimpleNamespace(model_id="fake", role="data"))):
        out = await a3_atomize.run_a3_atomize(
            tour, {"name": "Velmora Canal Walk", "summary": "Two days in Velmora.", "highlights": HIGHLIGHTS,
                   "itineraries": TEXT}, OnePool(conn), version_id=version, **kw)
    return {**out, "read": days, "ledger_rows": ledger.await_count}


async def _live(conn, tour: str) -> set[str]:
    return {r["place"] for r in await conn.fetch(
        "SELECT place FROM acp_contract.tour_atoms WHERE tour_id = $1::uuid AND NOT deleted", tour)}


async def _atom(conn, tour: str, place: str) -> str:
    return await conn.fetchval("SELECT atom_id FROM acp_contract.tour_atoms WHERE tour_id = $1::uuid AND place = $2",
                               tour, place)


# ── (a) the served version ──────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_a_late_atomize_of_a_replaced_version_writes_nothing(conn):
    tour, old = await _tour(conn)
    await _atomize(conn, tour, old)
    new = await _version(conn, tour, 2)
    await _serve(conn, tour, new)
    await _atomize(conn, tour, new, atoms={1: [("Velmora Bridge", "cross")], 2: ATOMS[2]})
    assert await _live(conn, tour) == {"Velmora Bridge", "Corran Ridge"}

    out = await _atomize(conn, tour, old, force=True)           # the old job, retried after the new text went live
    assert out["status"] == "superseded" and out["served_version_id"] == new and out["read"] == []
    assert await _live(conn, tour) == {"Velmora Bridge", "Corran Ridge"}


@pytest.mark.asyncio
async def test_a_publish_during_the_read_stops_the_write_and_keeps_the_ledger(conn):
    tour, old = await _tour(conn)
    new = await _version(conn, tour, 2)

    async def publish(day):
        if day == 2:
            await _serve(conn, tour, new)
    out = await _atomize(conn, tour, old, on_read=publish)
    assert out["status"] == "superseded" and out["read"] == [1, 2]
    assert out["ledger_rows"] == 2                              # day 2 was paid for, so it is in the ledger
    assert await _live(conn, tour) == {"Velmora Canal", "Velmora Mill"}
    assert await conn.fetch("SELECT day_number FROM acp_contract.atomize_day_fingerprint "
                            "WHERE tenant_tour_version_id = $1::uuid", old) == [(1,)]


# ── (d) what staff deleted ──────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_a_curated_atom_queues_the_places_of_its_tour_once(conn, monkeypatch):
    monkeypatch.setenv("PLACE_PIPELINE_AUTO", "on")
    tour, version = await _tour(conn)
    await _atomize(conn, tour, version)
    mill = await _atom(conn, tour, "Velmora Mill")
    await _patch(conn, mill, True)
    await _patch(conn, mill, False)
    jobs = await conn.fetch("SELECT payload FROM shared.job WHERE kind = 'place_extract' AND payload->>'tour_id' = $1",
                            tour)
    assert len(jobs) == 1 and json.loads(jobs[0]["payload"])["reason"] == f"atom_curated:{mill}"


async def _patch(conn, atom: str, deleted: bool) -> None:
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(pool=OnePool(conn))))
    with patch("services.quality.source_fanout.enqueue_safe", AsyncMock()), \
            patch("services.jobs.recompute_job.enqueue_recompute", AsyncMock(return_value=("j", True))), \
            patch.object(admin_atoms, "_record_atom_delete_outcome", AsyncMock()):
        await admin_atoms.patch_atom(atom, admin_atoms.AtomPatchRequest(deleted=deleted), request)


@pytest.mark.asyncio
async def test_a_reread_keeps_a_staff_delete_and_brings_back_a_pipeline_delete(conn):
    tour, version = await _tour(conn)
    await _atomize(conn, tour, version)
    mill = await _atom(conn, tour, "Velmora Mill")
    await conn.execute("UPDATE acp_contract.tour_atoms SET human_seam_notes = '[{\"kind\": \"quote\"}]' "
                       "WHERE atom_id = $1", mill)
    await _patch(conn, mill, True)
    await _patch(conn, mill, True)                              # twice: still one mark
    # the pipeline retires the ridge (the day is read without it), then reads it again
    await _atomize(conn, tour, version, atoms={1: ATOMS[1], 2: [("Corran Chapel", "visit")]}, force=True)
    assert await _live(conn, tour) == {"Velmora Canal", "Corran Chapel"}
    await _atomize(conn, tour, version, force=True)
    assert await _live(conn, tour) == {"Velmora Canal", "Corran Ridge"}
    notes = json.loads(await conn.fetchval("SELECT human_seam_notes FROM acp_contract.tour_atoms WHERE atom_id = $1",
                                           mill))
    assert [n["kind"] for n in notes] == ["quote", "staff_deleted"]

    await _patch(conn, mill, False)                             # the undo: the atom is the pipeline's again
    assert json.loads(await conn.fetchval("SELECT human_seam_notes FROM acp_contract.tour_atoms WHERE atom_id = $1",
                                          mill)) == [{"kind": "quote"}]
    await _atomize(conn, tour, version, force=True)
    assert await _live(conn, tour) == {"Velmora Canal", "Velmora Mill", "Corran Ridge"}


@pytest.mark.asyncio
@pytest.mark.parametrize("reasons,back", [(["atom_deleted"], False), (["atom_deleted", "atom_edited"], True)])
async def test_a_staff_delete_from_before_the_mark_is_read_from_its_fanout_job(conn, reasons, back):
    tour, version = await _tour(conn)
    await _atomize(conn, tour, version)
    mill = await _atom(conn, tour, "Velmora Mill")
    await conn.execute("UPDATE acp_contract.tour_atoms SET deleted = true WHERE atom_id = $1", mill)
    for i, reason in enumerate(reasons):
        await conn.execute(
            "INSERT INTO shared.job (kind, payload, status, created_at) VALUES ('source_fanout', $1::jsonb, "
            "'succeeded', now() + make_interval(secs => $2))",
            json.dumps({"source_kind": "atom", "source_ref": mill, "tour_id": tour, "reason": reason}), i)
    await _atomize(conn, tour, version, force=True)
    assert ("Velmora Mill" in await _live(conn, tour)) is back


# ── (e) one Segment per atom ────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_an_atom_that_moves_leaves_its_old_segment(conn):
    tour, version = await _tour(conn)
    await _atomize(conn, tour, version)
    canal, mill = await _atom(conn, tour, "Velmora Canal"), await _atom(conn, tour, "Velmora Mill")
    for sid in ("zz1428_a", "zz1428_b"):
        await conn.execute("INSERT INTO acp_contract.atom_segment (segment_id, canonical_place, canonical_action) "
                           "VALUES ($1, 'Velmora Canal', 'walk')", sid)
    await conn.executemany("INSERT INTO acp_contract.atom_segment_member (segment_id, atom_id) VALUES ($1, $2)",
                           [("zz1428_a", canal), ("zz1428_a", mill)])
    moved = await segment_members.place_members(conn, [SimpleNamespace(id="zz1428_b", atom_ids=(canal,))])
    rows = await conn.fetch("SELECT segment_id, atom_id FROM acp_contract.atom_segment_member "
                            "WHERE segment_id LIKE 'zz1428%' ORDER BY 1")
    assert moved == 1 and [tuple(r) for r in rows] == [("zz1428_a", mill), ("zz1428_b", canal)]


@pytest.mark.asyncio
async def test_the_segment_stage_leaves_every_atom_in_one_segment(conn):
    """An atom that sits in two Segments before the run (a row kept from before this rule) ends in one."""
    tour, version = await _tour(conn)
    await _atomize(conn, tour, version)
    pool = OnePool(conn)
    with patch.object(segment_matching, "_apart_pairs", AsyncMock(return_value=(frozenset(), 0))):
        await segment_matching.run_segment_matching(tour, pool)
        canal = await _atom(conn, tour, "Velmora Canal")
        await conn.execute("INSERT INTO acp_contract.atom_segment (segment_id, canonical_place, canonical_action) "
                           "VALUES ('zz1428_old', 'Somewhere Else', 'sail')")
        await conn.execute("INSERT INTO acp_contract.atom_segment_member (segment_id, atom_id) "
                           "VALUES ('zz1428_old', $1)", canal)
        out = await segment_matching.run_segment_matching(tour, pool)
    per_atom = await conn.fetch(
        "SELECT m.atom_id, count(*) AS n FROM acp_contract.atom_segment_member m JOIN acp_contract.tour_atoms a "
        "ON a.atom_id = m.atom_id WHERE a.tour_id = $1::uuid GROUP BY 1", tour)
    assert out["left_members_removed"] == 1 and {r["n"] for r in per_atom} == {1} and len(per_atom) == 3


# ── (b) + (c) the publish ───────────────────────────────────────────────────────────────────────────────────────

class _NoClose:
    def __init__(self, conn):
        self._conn = conn

    def __getattr__(self, name):
        return getattr(self._conn, name)

    async def close(self):
        return None


async def _publish(conn, version: str) -> dict:
    import services.jobs.a3_atomize_job  # noqa: F401  (registers the kind process_export enqueues)
    from services.export import handler
    with patch.object(handler.asyncpg, "connect", AsyncMock(return_value=_NoClose(conn))), \
            patch("services.tour_lifecycle.effects.recompute_after_status_change", AsyncMock()):
        return await handler.process_export(version, contract_exit="promote")


@pytest.mark.asyncio
async def test_a_publish_closes_its_own_reviews_and_leaves_the_agencys(conn):
    tour, old = await _tour(conn)
    new = await _version(conn, tour, 2)
    # the stand-in table of this database; the live column is nullable since the agency rows exist (CIS 103)
    await conn.execute("ALTER TABLE silver_aa_internal.review_queue ALTER COLUMN generated_content_id DROP NOT NULL")
    agency_tenant = await conn.fetchval(
        "SELECT tenant_id::text FROM shared.tenants ORDER BY tenant_id <> $1::uuid DESC LIMIT 1", MASTER)
    own, agency = [await conn.fetchval(
        "INSERT INTO silver_aa_internal.review_queue (tour_id, generated_content_id, tenant_id, review_status) "
        "VALUES ($1::uuid, $2::uuid, $3::uuid, 'pending') RETURNING id", tour, gc, tenant)
        for gc, tenant in ((old, MASTER), (None, agency_tenant))]
    await _publish(conn, new)
    status = {r["id"]: r["s"] for r in await conn.fetch(
        "SELECT id, review_status::text AS s FROM silver_aa_internal.review_queue WHERE tour_id = $1::uuid", tour)}
    assert status == {own: "dismissed", agency: "pending"}


@pytest.mark.asyncio
async def test_new_texts_of_live_tours_share_one_purge(conn):
    await conn.execute("DELETE FROM shared.job WHERE kind = 'tripplanner_purge'")
    for _ in range(3):
        tour, _old = await _tour(conn)
        await _publish(conn, await _version(conn, tour, 2))
    jobs = await conn.fetch("SELECT payload, run_after > now() AS waits, max_attempts FROM shared.job "
                            "WHERE kind = 'tripplanner_purge'")
    assert len(jobs) == 1
    payload = json.loads(jobs[0]["payload"])
    assert payload["catalog_text"] == {"reason": "master_published"} and payload["coalesced"] == 2
    assert jobs[0]["waits"] and jobs[0]["max_attempts"] == purge.MAX_ATTEMPTS


@pytest.mark.asyncio
async def test_the_shared_purge_never_absorbs_an_event_and_waits_at_most_twenty_minutes(conn):
    await conn.execute("DELETE FROM shared.job WHERE kind = 'tripplanner_purge'")
    await purge.enqueue_tenant_text(conn, None, reason="approval_setting", ref="zz1428", trigger="t", created_by="t")
    first = await purge.enqueue_catalog_text(conn, reason="graph_built")
    await conn.execute("UPDATE shared.job SET created_at = now() - interval '19 minutes', "
                       "run_after = now() + interval '30 seconds' WHERE id = $1::uuid", first)
    assert await purge.enqueue_catalog_text(conn, reason="master_published") == first
    wait = await conn.fetchval("SELECT extract(epoch FROM run_after - now())::int FROM shared.job WHERE id = $1::uuid",
                               first)
    assert wait == 60 and await conn.fetchval("SELECT count(*) FROM shared.job WHERE kind = 'tripplanner_purge'") == 2
    await conn.execute("UPDATE shared.job SET status = 'running', locked_by = 'w', locked_until = now() "
                       "WHERE id = $1::uuid", first)
    assert await purge.enqueue_catalog_text(conn, reason="master_published") not in (None, first)


# ── (f) the source mark ─────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_the_source_mark_goes_with_the_repaired_version(conn):
    tour, old = await _tour(conn)
    mark = ("INSERT INTO shared.source_change_mark (object_kind, object_id, tour_id, source_kind, source_ref, reason, "
            "changed_at, object_created_at, details, cleared_at, cleared_by) VALUES ('s1', $1::uuid, $2::uuid, "
            "'raw_tour', $3, 'raw_tour_edited', now(), now() - interval '1 day', '{\"fields\": [\"inclusions\"]}', "
            "$4, $5)")
    await conn.execute(mark, old, tour, "", None, None)
    await conn.execute(mark, old, tour, "done", None, None)
    await conn.execute("UPDATE shared.source_change_mark SET cleared_at = now(), cleared_by = 'zz' "
                       "WHERE source_ref = 'done' AND tour_id = $1::uuid", tour)
    decision = {"version_id": old, "tour_id": tour, "changed": ["summary"], "state": "due",
                "page": {"itineraries": TEXT, "seo_title": "Velmora Canal Walk", "seo_meta": "Two days in Velmora.",
                         "summary": "Two days."}}
    new = await store.insert_recomposed_version(conn, decision)
    rows = await conn.fetch("SELECT source_kind, source_ref, reason, details, object_created_at < now() - "
                            "interval '23 hours' AS facts_time FROM shared.source_change_mark "
                            "WHERE object_id = $1::uuid", new)
    assert len(rows) == 1 and rows[0]["source_ref"] == "" and rows[0]["facts_time"]
    assert json.loads(rows[0]["details"]) == {"fields": ["inclusions"], "carried_from": old}


# ── the purge job itself ────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_the_catalogue_notice_is_one_tripplanner_accepts(monkeypatch):
    sent = []

    async def post(url, body, headers):
        sent.append(json.loads(body))
        return 200, '{"purged": {"tags": ["tp-catalog"]}}'
    monkeypatch.setattr(purge, "_post", post)
    monkeypatch.setattr(purge, "hmac_secret", AsyncMock(return_value="k"))
    ctx = MagicMock(payload={"catalog_text": {"reason": "master_published"}, "trigger": "after_commit",
                             "coalesced": 7}, job_id="j1")
    out = await purge.run(ctx)
    assert sent == [{"contract": purge.CONTRACT, "tenant_text": [{"tenant_id": None, "reason": "approval_setting"}]}]
    assert out["delivered"] is True and out["catalog_text"] == "master_published" and out["coalesced"] == 7


# ── (e) the cleanup script ──────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_the_cleanup_counts_first_and_removes_only_what_it_showed(conn):
    from scripts.aa1428 import double_segment_atoms as clean
    await conn.execute("DELETE FROM acp_contract.atom_segment_member")
    tour, version = await _tour(conn)
    await _atomize(conn, tour, version)
    canal, mill = await _atom(conn, tour, "Velmora Canal"), await _atom(conn, tour, "Velmora Mill")
    for sid, place, action in (("zz1428_own", "Velmora Canal", "walk"), ("zz1428_big", "Somewhere Else", "sail")):
        await conn.execute("INSERT INTO acp_contract.atom_segment (segment_id, canonical_place, canonical_action) "
                           "VALUES ($1, $2, $3)", sid, place, action)
    await conn.executemany("INSERT INTO acp_contract.atom_segment_member (segment_id, atom_id) VALUES ($1, $2)",
                           [("zz1428_own", canal), ("zz1428_big", canal), ("zz1428_big", mill)])
    pool, out, saved = OnePool(conn), [], {}
    assert await clean.run(pool, {}, out=out.append) == 0
    pin = out[-1].split("PIN=")[1]
    assert "atoms_in_several_segments=1" in out[0] and f"atom={canal} segment=zz1428_big KEEP=zz1428_own" in out[1]
    assert await clean.run(pool, {"APPLY": "1"}, out=out.append) == 2
    assert await clean.run(pool, {"APPLY": "1", "PIN": "1:other"}, out=out.append) == 3
    assert await conn.fetchval("SELECT count(*) FROM acp_contract.atom_segment_member") == 3 and not saved
    assert await clean.run(pool, {"APPLY": "1", "PIN": pin}, out=out.append, save=saved.__setitem__) == 0
    rows = await conn.fetch("SELECT segment_id, atom_id FROM acp_contract.atom_segment_member ORDER BY 1")
    assert [tuple(r) for r in rows] == [("zz1428_big", mill), ("zz1428_own", canal)]
    restore = json.loads(next(iter(saved.values())))
    assert [(r["segment_id"], r["atom_id"]) for r in restore] == [("zz1428_big", canal)]
    await clean.run(pool, {}, out=out.append)
    assert out[-1].endswith("PIN=" + clean.pin_of([]))
