"""S299 (AA-838, C4.3 W49 findings 3 and 7) on a real Postgres (conftest replays every migration, CIS 504 included).

- CIS 504: the partial index llm_call_log_typesafe_created_idx, the window key cis.retention.ops_sample_days equal to its
  compiled default with a complete guide, and the edited cis.ops.status_history_days description;
- parity: the new JEV_SPEND_SQL (rolled days from shared.llm_call_daily, other days from the raw ledger) returns the
  same number as the old single read of shared.llm_call_log for every top-up date, rolled days included, and keeps it
  after the raw rows of a rolled day are deleted (the old read then undercounts);
- the raw part can use the partial index (Index Only Scan when sequential scans are off: the tables here are tiny);
- retention_ops_sample: a DRY RUN counts and deletes nothing, a manual live run deletes only samples older than the
  window, the first scheduled run is a DRY RUN, and the delete batches run AS cis_app with its CIS 475 grants.
Invented values only. Each module starts on a fresh copy of the replayed database (conftest).
"""
import json
import os
import sys
import uuid
from datetime import date, datetime, timedelta, timezone

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402
from services.jobs import retention_job  # noqa: E402
from services.retention import rollups, runner  # noqa: E402
from services.retention.policy import SPECS, WINDOW_SETTINGS, Part  # noqa: E402
from shared import jev_credit, settings  # noqa: E402
from shared.jobs import queue  # noqa: E402
from shared.jobs.registry import JobContext  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
KIND = "retention_ops_sample"
KEY = WINDOW_SETTINGS[(KIND, "raw")]
SUBJECT = "zz-s299-ops-sample"
STAGE = "zz_s299_jev_spend"

# The statement before S299 (shared/jev_credit.py up to CIS 503), kept here as the parity reference.
OLD_JEV_SPEND_SQL = """
    SELECT coalesce(sum(cost_usd), 0)::float AS spent
    FROM shared.llm_call_log
    WHERE provider = 'typesafe' AND $1::date IS NOT NULL AND created_at >= $1::date
"""

D0 = date(2025, 2, 27)          # invented days, older than any other test's rows
DAYS = [D0 + timedelta(days=i) for i in range(6)]


@pytest_asyncio.fixture
async def pool():
    p = await asyncpg.create_pool(DSN, min_size=1, max_size=4, server_settings={"timezone": "UTC"})
    yield p
    await p.close()


def _at(day: date, h=0, m=0, s=0, us=0) -> datetime:
    return datetime(day.year, day.month, day.day, h, m, s, us, tzinfo=timezone.utc)


async def _log(p, when, provider, cost, *, shadow=False):
    await p.execute(
        "INSERT INTO shared.llm_call_log (id, stage, role, model, cost_usd, quality_signal, created_at, provider, "
        "is_shadow) VALUES ($1, $2, 'validate', 'zz-model', $3, $4::jsonb, $5, $6, $7)",
        uuid.uuid4(), STAGE, cost, json.dumps({"shadow": shadow}), when, provider, shadow)


@pytest.mark.asyncio
async def test_504_index_setting_and_registration(pool):
    idx = await pool.fetchval(
        "SELECT pg_get_indexdef('shared.llm_call_log_typesafe_created_idx'::regclass)")
    assert "(created_at) INCLUDE (cost_usd) WHERE (provider = 'typesafe'::text)" in idx
    row = await pool.fetchrow(
        "SELECT default_value::text AS d, value_type, unit, min_value, max_value, area, scope_kind, approval, "
        "enforced, shared.setting_guide_complete(guide) AS guided FROM shared.setting_definition WHERE key = $1", KEY)
    assert json.loads(row["d"]) == 30 == settings.definition(KEY).default_value
    assert (row["value_type"], row["unit"], float(row["min_value"]), float(row["max_value"])) == ("int", "days", 14, 90)
    assert (row["area"], row["scope_kind"], row["approval"], row["enforced"], row["guided"]) == (
        "retention", "platform", "maker_checker", True, True)
    hist = await pool.fetchval("SELECT description FROM shared.setting_definition "
                               "WHERE key = 'cis.ops.status_history_days'")
    assert "retention_ops_sample" in hist and hist == settings.definition("cis.ops.status_history_days").description
    assert await pool.fetchval("SELECT count(*) FROM shared.schema_versions WHERE version = '504'") == 1


M504 = os.path.join(os.path.dirname(__file__), "..", "..", "api", "migrations",
                    "504_s299_jev_spend_index_ops_sample_retention.sql")


@pytest.mark.asyncio
async def test_504_rerun_changes_nothing(pool):
    body = open(M504, encoding="utf-8").read().replace("BEGIN;", "", 1).rsplit("COMMIT;", 1)[0]
    async with pool.acquire() as c:
        tr = c.transaction()
        await tr.start()
        try:
            before = await c.fetchval("SELECT count(*) FROM shared.setting_definition")
            await c.execute(body)
            assert await c.fetchval("SELECT count(*) FROM shared.setting_definition") == before
            assert await c.fetchval("SELECT count(*) FROM pg_indexes WHERE indexname = "
                                    "'llm_call_log_typesafe_created_idx'") == 1
        finally:
            await tr.rollback()


async def _seed_ledger(p):
    # Jev rows on each day (one at the first second of the day, one at the last microsecond), a NULL cost, a shadow
    # row, and rows of other providers on the same days (never counted).
    for i, day in enumerate(DAYS):
        await _log(p, _at(day), "typesafe", 0.010 + i / 1000)
        await _log(p, _at(day, 23, 59, 59, 999999), "typesafe", 0.200 + i / 100)
        await _log(p, _at(day, 12), "typesafe", None)
        await _log(p, _at(day, 13), "typesafe", 0.003, shadow=True)
        await _log(p, _at(day, 6), "openai", 1.5)
        await _log(p, _at(day, 7), None, 2.5)


async def _both(p, first_on):
    old = await p.fetchrow(OLD_JEV_SPEND_SQL, first_on)
    new = await p.fetchrow(jev_credit.JEV_SPEND_SQL, first_on)
    return float(old["spent"]), float(new["spent"])


@pytest.mark.asyncio
async def test_new_spend_sql_equals_the_old_one_with_and_without_rolled_days(pool):
    await _seed_ledger(pool)
    probes = [None, D0 - timedelta(days=1), *DAYS, DAYS[-1] + timedelta(days=1)]
    before = {}
    for first_on in probes:
        old, new = await _both(pool, first_on)
        assert new == pytest.approx(old, abs=1e-9), first_on
        before[first_on] = old
    assert before[None] == 0.0 and before[D0] > 0

    # The retention job rolls up every whole UTC day older than the cutoff (DM-7.4): days 0-2 are now rolled.
    async with pool.acquire() as conn:
        await rollups.write(conn, rollups_name(), _at(DAYS[3]))
    assert await pool.fetchval("SELECT count(DISTINCT day) FROM shared.llm_call_daily WHERE day = ANY($1::date[])",
                               DAYS[:3]) == 3
    for first_on in probes:
        old, new = await _both(pool, first_on)
        assert new == pytest.approx(old, abs=1e-9) and new == pytest.approx(before[first_on], abs=1e-9), first_on

    # A live retention run then deletes the raw rows of the rolled days: the new read keeps the number.
    await pool.execute("DELETE FROM shared.llm_call_log WHERE stage = $1 AND created_at < $2", STAGE, _at(DAYS[3]))
    old, new = await _both(pool, D0)
    assert new == pytest.approx(before[D0], abs=1e-9) and old < new


def rollups_name() -> str:
    return SPECS["retention_llm_call_log"].rollup


@pytest.mark.asyncio
async def test_the_raw_part_can_use_the_partial_index(pool):
    async with pool.acquire() as conn:
        await conn.execute("SET enable_seqscan = off")
        try:
            plan = "\n".join(r[0] for r in await conn.fetch("EXPLAIN " + jev_credit.JEV_SPEND_SQL, D0))
        finally:
            await conn.execute("RESET enable_seqscan")
    assert "llm_call_log_typesafe_created_idx" in plan, plan


# ── retention_ops_sample ────────────────────────────────────────────────────────────────────────

@pytest_asyncio.fixture
async def ops_pool(pool):
    await pool.execute("DELETE FROM acp_shared.ops_sample WHERE subject LIKE $1", SUBJECT + "%")
    await pool.execute("DELETE FROM shared.job WHERE kind = $1", KIND)
    yield pool
    await pool.execute("DELETE FROM acp_shared.ops_sample WHERE subject LIKE $1", SUBJECT + "%")
    await pool.execute("DELETE FROM shared.job WHERE kind = $1", KIND)


async def _sample(p, age_days: float, n: int) -> int:
    return int(await p.fetchval(
        "INSERT INTO acp_shared.ops_sample (sampled_at, kind, subject, app, state, value) "
        "VALUES (now() - make_interval(secs => $1 * 86400), 'app_health', $2, 'crm', 'ok', '{}'::jsonb) "
        "RETURNING sample_id", age_days, f"{SUBJECT}-{n}"))


async def _left(p, ids) -> set:
    rows = await p.fetch("SELECT sample_id FROM acp_shared.ops_sample WHERE sample_id = ANY($1::bigint[])", list(ids))
    return {r["sample_id"] for r in rows}


async def _run(p, payload):
    job_id, _ = await queue.enqueue(p, KIND, payload)
    row = await p.fetchrow("SELECT * FROM shared.job WHERE id = $1::uuid", job_id)
    result = await retention_job.run_spec(JobContext(p, queue._to_job(row)), SPECS[KIND])
    await p.execute("UPDATE shared.job SET status = 'succeeded', finished_at = now(), "
                    "result = $2::jsonb WHERE id = $1::uuid", job_id, json.dumps(result, default=str))
    return result


@pytest.mark.asyncio
async def test_dry_run_counts_and_a_live_run_deletes_only_expired_samples(ops_pool):
    old = {await _sample(ops_pool, 45, 1), await _sample(ops_pool, 32, 2)}
    young = {await _sample(ops_pool, 2, 3), await _sample(ops_pool, 29, 4)}

    dry = await _run(ops_pool, {"trigger": "manual"})
    assert dry["mode"] == "dry_run" and dry["windows"] == {"raw": 30} and dry["candidates_total"] >= 2
    assert dry["table"] == "acp_shared.ops_sample" and dry["rollup"] is None
    assert await _left(ops_pool, old | young) == old | young

    live = await _run(ops_pool, {"trigger": "manual", "dry_run": False, "max_rows": dry["candidates_total"]})
    assert live["mode"] == "live" and live["archived_total"] == 0 and live["deleted_total"] >= 2
    assert await _left(ops_pool, old | young) == young


@pytest.mark.asyncio
async def test_the_first_scheduled_run_is_a_dry_run(ops_pool):
    old = await _sample(ops_pool, 60, 5)
    res = await _run(ops_pool, {"trigger": "schedule"})
    assert res["mode"] == "dry_run" and "first run is a DRY RUN" in res["reason"]
    assert await _left(ops_pool, {old}) == {old}


@pytest.mark.asyncio
async def test_the_status_lists_the_new_kind(ops_pool):
    st = await retention_job.status(ops_pool)
    row = next(k for k in st["kinds"] if k["kind"] == KIND)
    assert row["table"] == "acp_shared.ops_sample" and row["parts"] == [{"part": "raw", "window_days": 30,
                                                                          "archive": False}]
    assert row["scheduled_mode"] == "dry_run" and row["override_allowed"] is False


@pytest.mark.asyncio
async def test_the_delete_batches_run_as_cis_app(ops_pool):
    await ops_pool.execute("GRANT USAGE ON SCHEMA acp_shared TO cis_app")   # Dev has it; the replay does not
    # CIS 504 grants the delete (CIS 475 gave SELECT, INSERT, UPDATE only)
    assert await ops_pool.fetchval("SELECT has_table_privilege('cis_app', 'acp_shared.ops_sample', 'DELETE')")
    old = {await _sample(ops_pool, 50, 10 + i) for i in range(3)}
    young = {await _sample(ops_pool, 3, 20)}
    spec = SPECS[KIND]
    part = spec.parts[0]
    async with ops_pool.acquire() as conn:
        await conn.execute("SET ROLE cis_app")
        try:
            cut = await runner.cutoff(conn, part.window_days)
            refs = await runner.fk_refs(conn, spec.table, spec.id_col)
            # the marker subject keeps the test to its own rows; batches of 2 exercise the bigint keyset resume
            mine = Part(part.name, part.window_days, archive=False, where=f"t.subject LIKE '{SUBJECT}%'")
            res = runner.PartResult(part=part.name, window_days=part.window_days, archive=False, cutoff="t")
            out = await runner.delete_part(conn, spec, mine, refs, cut, res, limit_rows=10, batch_size=2, pause_s=0)
        finally:
            await conn.execute("RESET ROLE")
    assert refs == [] and out.deleted == 3 and out.batches == 2
    assert await _left(ops_pool, old | young) == young
