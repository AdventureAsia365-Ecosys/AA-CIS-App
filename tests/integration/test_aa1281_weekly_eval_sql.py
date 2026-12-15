"""AA-1281 — the weekly golden-subset eval on real Postgres: its run rows pass the CIS 284 guards, its SQL reads the
baseline, the earlier weekly results and the week's ledger spend, and the admin read works as cis_app.

One transaction, rolled back. Triggers stay ON (the eval_item_result guard and the prompt_eval_runs freeze are part
of what is proven). The writer and the judge are fakes (no model call); the rows are invented (no text from the DB,
audits or prompts). Needs CIS 525 (conftest replays every migration).
"""
import json
import os
import sys
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.insert(0, os.path.dirname(__file__))
from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402

from services.writer_proof import weekly as wk  # noqa: E402
from services.writer_proof import weekly_runner as wr  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
NOW = datetime.now(timezone.utc)
INPUT = {"name": "Lantern Hills of Norvale", "days": 3}
SHA = "c" * 64


class OneConnPool:
    """The pool shape the stores use, over the test's one connection (so everything stays in its transaction)."""

    def __init__(self, conn):
        self.conn = conn

    @asynccontextmanager
    async def _acq(self):
        yield self.conn

    def acquire(self):
        return self._acq()

    async def fetchval(self, *a):
        return await self.conn.fetchval(*a)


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


def _plan() -> wk.Plan:
    real = wk.load_plan()
    stage = wk.StagePlan("s1", "a1", ("zz-aa1281-proof",), ("zz1281-a", "zz1281-b", "zz1281-c"))
    return wk.Plan(real.id, real.instrument, real.model_key, real.connection, (stage,))


async def _seed(c) -> dict:
    await c.execute("UPDATE shared.eval_golden_set SET status = 'superseded', superseded_at = now() "
                    "WHERE name = 'aa729' AND status = 'active'")
    gset = await c.fetchval(
        "INSERT INTO shared.eval_golden_set (name, version, status, source_uri, source_sha256, seed, holdout_pct, "
        "tier_rules, shared_inputs, meta, label_history, item_count, imported_by) VALUES ('aa729', '9.9.9', "
        "'active', 'file:zz-aa1281.json', $1, 7, 0.300, '{}', '{}', '{}', '[]', 3, 'pytest') RETURNING set_id",
        "e" * 64)
    items = {}
    for sample in ("zz1281-a", "zz1281-b", "zz1281-c"):
        items[sample] = await c.fetchval(
            "INSERT INTO shared.eval_golden_item (set_id, sample_id, writer, channel, scope, tenant_id, split, trap, "
            "kind, tiers, input, control_output, post_edit, label, label_verdict, label_source, refs, input_sha256) "
            "VALUES ($1, $2, 'a1', NULL, 'platform', NULL, 'holdout', false, 'synthetic', ARRAY['trek_hike'], "
            "$3::jsonb, NULL, false, '{\"verdict\": \"fail\"}', 'fail', 'synthetic', '{}', $4) RETURNING item_id",
            gset, sample, json.dumps(INPUT), SHA)
    proof = await c.fetchval(
        "INSERT INTO shared.prompt_eval_runs (pipeline, prompt_version, tour_count, cost_usd, details, triggered_by, "
        "run_kind, writer, golden_set_id, fingerprint) VALUES ('writing_memory', 'zz1281', 2, 0.5, $1::jsonb, "
        "'pytest', 'r2', 'a1', $2, '{}'::jsonb) RETURNING id",
        json.dumps({"prereg": {"id": "zz-aa1281-proof", "arm": "B"}}), gset)
    for sample in ("zz1281-a", "zz1281-b"):        # the proof measured two of the three samples
        await c.execute(
            "INSERT INTO shared.eval_item_result (run_id, item_id, writer, scope, arm, mode, phase, verdict, "
            "failure_codes, hard_stop, judge_version, cost_usd, details) VALUES ($1, $2, 'a1', 'platform', "
            "'candidate', 'regenerate', 'holdout', 'fail', '{}', false, $3, 0.1, $4::jsonb)",
            proof, items[sample], JV, json.dumps({"judge_claims": [{"class": "claim.unsupported"}] * 2}))
    return {"set": str(gset), "proof": str(proof), "items": items}


JV = "aa1048-two-step-v7-acc1:zz1281@gpt-6-luna"     # the plan's judge (AA-1212: acc1 sibling)


def _deps(claims: int, judge_version: str = "aa1048-two-step-v7-acc1:zz1281") -> wr.Deps:
    async def writer_fn(writer, inp, *, view, shared_inputs):
        return {"content_text": "Day 1 starts at the Velin market."}

    async def judge_fn(_pool, **kw):
        cl = [{"class": "claim.unsupported", "claim": f"Invented line {i}.", "why": "not in source"}
              for i in range(claims)]
        return SimpleNamespace(verdict="fail" if claims else "pass", score=8.0, failure_codes=[], model="gpt-6-luna",
                               judge_version=judge_version, claims=cl, counts={"flagged": claims},
                               model_key="gpt-6-luna", connection="acc1", provider_model=None,
                               evidence_sha=None)

    async def flush():
        return None
    return wr.Deps(writer_fn=writer_fn, judge_fn=judge_fn, flush=flush)


@pytest.fixture
def fakes(monkeypatch):
    from services.writing_memory import eval_judge, r2
    from shared import settings

    async def family(writer, judge_model=None):
        return []

    async def fresh(pool=None):
        return None

    async def samples(self, writer):
        return [0.05] * 10
    monkeypatch.setattr(r2, "check_judge_family", family)
    monkeypatch.setattr(settings, "ensure_fresh", fresh)
    monkeypatch.setattr(r2.PgStore, "item_cost_samples", samples)
    monkeypatch.setattr(eval_judge, "evidence_view",
                        lambda writer, inp, out, shared=None: SimpleNamespace(source="source", output="output"))
    monkeypatch.setattr(wk, "prereg_decision", lambda pre: {"alpha": 0.05, "noise_se_k": 2.0})
    return monkeypatch


@pytest.mark.asyncio
async def test_two_weeks_store_rows_pair_on_the_proof_then_on_the_first_week(conn, fakes):
    ids = await _seed(conn)
    pool = OneConnPool(conn)
    week1 = await wr.run_week(pool, trigger="manual", now=NOW, store=wr.WeeklyStore(pool), deps=_deps(2),
                              plan=_plan())
    (s1,) = week1["stages"]
    assert s1["paired"] == 2 and s1["verdict"] == "inconclusive"       # 2 pairs < the 3 the setting's minimum needs
    rows = await conn.fetch("SELECT r.arm, r.mode, r.verdict, r.details FROM shared.eval_item_result r "
                            "WHERE r.run_id = $1::uuid", s1["run_id"])
    assert len(rows) == 3 and {(r["arm"], r["mode"]) for r in rows} == {("candidate", "regenerate")}
    run = await conn.fetchrow("SELECT run_kind, verdict, stop_reason, triggered_by, details FROM "
                              "shared.prompt_eval_runs WHERE id = $1::uuid", s1["run_id"])
    assert (run["run_kind"], run["verdict"], run["stop_reason"]) == ("r2", "informative", "completed")
    assert run["triggered_by"].startswith("golden_weekly:") and json.loads(run["details"])["weekly"]["baseline"][
        "run_id"] == ids["proof"]

    week2 = await wr.run_week(pool, trigger="schedule", now=NOW + timedelta(days=7), store=wr.WeeklyStore(pool),
                              deps=_deps(2), plan=_plan())
    (s2,) = week2["stages"]
    assert s2["paired"] == 3 and s2["verdict"] == "non_inferior"       # the third sample pairs on week 1's result
    weekly = json.loads(await conn.fetchval("SELECT details FROM shared.prompt_eval_runs WHERE id = $1::uuid",
                                            s2["run_id"]))["weekly"]
    assert (weekly["baseline"]["from_prereg"], weekly["baseline"]["from_weekly"]) == (2, 1)


@pytest.mark.asyncio
async def test_week_spend_and_the_admin_read_as_cis_app(conn, fakes):
    await _seed(conn)
    pool = OneConnPool(conn)
    await wr.run_week(pool, now=NOW, store=wr.WeeklyStore(pool), deps=_deps(1), plan=_plan())
    _label, start = wk.iso_week(NOW)
    for stage, usd in (("golden_weekly_eval", 0.2), ("golden_weekly_eval", 0.05), ("t9_write", 3.0)):
        await conn.execute("INSERT INTO shared.llm_call_log (stage, role, model, cost_usd, quality_signal, created_at) "
                           "VALUES ($1, 'judge', 'zz-model', $2, '{}'::jsonb, $3)", stage, usd, start + timedelta(hours=1))
    await conn.execute("INSERT INTO shared.llm_call_log (stage, role, model, cost_usd, quality_signal, created_at) "
                       "VALUES ('golden_weekly_eval', 'judge', 'zz-model', 9, '{}'::jsonb, $1)",
                       start - timedelta(hours=1))                     # last week: not this week's spend
    assert await wr.WeeklyStore(pool).week_spend(start) == pytest.approx(0.25)
    await conn.execute("GRANT USAGE ON SCHEMA shared TO cis_app")
    await conn.execute("GRANT SELECT ON shared.prompt_eval_runs, shared.llm_call_log TO cis_app")
    await conn.execute("SET LOCAL ROLE cis_app")
    out = await wk.read_weekly(conn, limit=10, now=NOW)
    assert out["this_week"]["spent_usd"] == pytest.approx(0.25) and out["this_week"]["left_usd"] == pytest.approx(0.75)
    (week,) = out["weeks"]
    assert week["runs"][0]["stage"] == "s1" and week["runs"][0]["items"][0]["sample_id"] == "zz1281-a"
    assert "Velin" not in json.dumps(out, default=str)                 # counts only, never the output text


@pytest.mark.asyncio
async def test_a_judge_re_pin_sets_a_new_baseline_and_the_next_week_pairs_on_it(conn, fakes):
    await _seed(conn)
    pool = OneConnPool(conn)
    await wr.run_week(pool, now=NOW, store=wr.WeeklyStore(pool), deps=_deps(2), plan=_plan())
    later = NOW + timedelta(days=7)
    (s2,) = (await wr.run_week(pool, now=later, store=wr.WeeklyStore(pool), deps=_deps(2, "zz1281-v8"),
                               plan=_plan()))["stages"]
    assert (s2["verdict"], s2["paired"]) == ("baseline_set", 0)       # neither the proof nor week 1 used this judge
    (s3,) = (await wr.run_week(pool, now=later + timedelta(days=7), store=wr.WeeklyStore(pool),
                               deps=_deps(3, "zz1281-v8"), plan=_plan()))["stages"]
    assert (s3["verdict"], s3["paired"]) == ("non_inferior", 3)
    weekly = json.loads(await conn.fetchval("SELECT details FROM shared.prompt_eval_runs WHERE id = $1::uuid",
                                            s3["run_id"]))["weekly"]
    assert (weekly["baseline"]["from_prereg"], weekly["baseline"]["from_weekly"]) == (0, 3)
    assert {it["baseline_claims"] for it in weekly["items"]} == {2}   # week 2's rows, not week 1's or the proof's


@pytest.mark.asyncio
async def test_a_skipped_writer_is_a_finished_run_on_the_admin_read(conn, fakes):
    await _seed(conn)
    pool = OneConnPool(conn)
    fakes.setattr(wr.ws, "cap_usd", lambda: 0.05)                       # below one sample's reservation
    (st,) = (await wr.run_week(pool, now=NOW, store=wr.WeeklyStore(pool), deps=_deps(1), plan=_plan()))["stages"]
    assert (st["verdict"], st["skipped_reason"], st["cost_usd"]) == ("skipped", "budget_short", 0.0)
    run = await conn.fetchrow("SELECT tour_count, cost_usd::float AS cost_usd, stop_reason, verdict, finished_at "
                              "FROM shared.prompt_eval_runs WHERE id = $1::uuid", st["run_id"])
    assert (run["tour_count"], run["cost_usd"], run["stop_reason"], run["verdict"]) == (
        0, 0.0, "budget_cap", "informative") and run["finished_at"] is not None
    out = await wk.read_weekly(conn, limit=10, now=NOW)
    (shown,) = out["weeks"][0]["runs"]
    assert (shown["verdict"], shown["skipped_reason"], shown["fits_samples"]) == ("skipped", "budget_short", 0)
