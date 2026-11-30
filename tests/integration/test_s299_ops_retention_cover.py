"""S299 (AA-838, AA-1197) on a real Postgres (conftest replays every migration, CIS 507 included).

- CIS 507: registered; the four keys (two retention windows, two cost statement tolerances) equal their compiled
  defaults with a complete guide; the keyset index of the event retention; cis_app may DELETE from both tables;
  a re-run changes nothing;
- retention_ops_event: a DRY RUN counts and deletes nothing; a live run deletes only events that ENDED before the
  window, never an open event, never one that ended inside the window (however old its start), never one inside an
  incident's timeline (resolved or open);
- retention_ops_external_check: a live run deletes only results older than the window; the first scheduled run is a
  DRY RUN; the retention status lists both kinds;
- the delete batches of both kinds run AS cis_app (the incident guard reads acp_shared.ops_incident with its grant).
Invented subjects, targets and titles only. Each module starts on a fresh copy of the replayed database (conftest).
"""
import json
import os
import sys

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402
from api.services import cost_statement_settings as cs  # noqa: E402
from services.jobs import retention_job  # noqa: E402
from services.retention import runner  # noqa: E402
from services.retention.policy import SPECS, WINDOW_SETTINGS, Part  # noqa: E402
from shared import settings  # noqa: E402
from shared.jobs import queue  # noqa: E402
from shared.jobs.registry import JobContext  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
EVENT, CHECK = "retention_ops_event", "retention_ops_external_check"
KEYS = (WINDOW_SETTINGS[(EVENT, "closed")], WINDOW_SETTINGS[(CHECK, "raw")], cs.COVER_USD, cs.COVER_SHARE)
MARK = "zz-s299-l16"
M507 = os.path.join(os.path.dirname(__file__), "..", "..", "api", "migrations",
                    "507_s299_ops_retention_statement_cover.sql")


@pytest_asyncio.fixture
async def pool():
    p = await asyncpg.create_pool(DSN, min_size=1, max_size=4, server_settings={"timezone": "UTC"})
    yield p
    await p.close()


async def _clean(p):
    await p.execute("DELETE FROM acp_shared.ops_event WHERE dedupe_key LIKE $1", MARK + "%")
    await p.execute("DELETE FROM acp_shared.ops_external_check WHERE target LIKE $1", MARK + "%")
    await p.execute("DELETE FROM acp_shared.ops_incident WHERE title LIKE $1", MARK + "%")
    await p.execute("DELETE FROM shared.job WHERE kind = ANY($1::text[])", [EVENT, CHECK])


@pytest_asyncio.fixture
async def ops_pool(pool):
    await _clean(pool)
    yield pool
    await _clean(pool)


# ── CIS 507 ─────────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_507_registered_settings_index_and_grants(pool):
    assert await pool.fetchval("SELECT count(*) FROM shared.schema_versions WHERE version = '507'") == 1
    for key in KEYS:
        row = await pool.fetchrow(
            "SELECT default_value::text AS d, value_type, unit, min_value, max_value, area, scope_kind, approval, "
            "enforced, shared.setting_guide_complete(guide) AS guided FROM shared.setting_definition WHERE key = $1",
            key)
        d = settings.definition(key)
        assert json.loads(row["d"]) == d.default_value, key
        assert (row["value_type"], row["unit"], float(row["min_value"]), float(row["max_value"])) == (
            d.value_type, d.unit, float(d.min_value), float(d.max_value)), key
        assert row["scope_kind"] == "platform" and row["enforced"] and row["guided"], key
    rows = {r["key"]: r for r in await pool.fetch(
        "SELECT key, area, approval, default_value::text AS d FROM shared.setting_definition WHERE key = ANY($1)",
        list(KEYS))}
    assert {k: (r["area"], r["approval"], json.loads(r["d"])) for k, r in rows.items()} == {
        "cis.retention.ops_event_days": ("retention", "maker_checker", 30),
        "cis.retention.ops_external_check_days": ("retention", "maker_checker", 14),
        "cis.spend.statement_cover_tolerance_usd": ("spend", "single", 1),
        "cis.spend.statement_cover_tolerance_share": ("spend", "single", 0.2),
    }
    idx = await pool.fetchval("SELECT pg_get_indexdef('acp_shared.ops_event_ended_at_idx'::regclass)")
    assert "(ended_at, event_id) WHERE (ended_at IS NOT NULL)" in idx
    for table in ("acp_shared.ops_event", "acp_shared.ops_external_check"):
        assert await pool.fetchval("SELECT has_table_privilege('cis_app', $1, 'DELETE')", table), table
    for table in ("ops_event", "ops_external_check"):
        comment = await pool.fetchval("SELECT obj_description(format('acp_shared.%I', $1::text)::regclass)", table)
        assert f"retention_{table}" in comment and "CIS 507" in comment


@pytest.mark.asyncio
async def test_507_rerun_changes_nothing(pool):
    body = open(M507, encoding="utf-8").read().replace("BEGIN;", "", 1).rsplit("COMMIT;", 1)[0]
    async with pool.acquire() as c:
        tr = c.transaction()
        await tr.start()
        try:
            before = await c.fetchval("SELECT count(*) FROM shared.setting_definition")
            await c.execute(body)
            assert await c.fetchval("SELECT count(*) FROM shared.setting_definition") == before
            assert await c.fetchval("SELECT count(*) FROM pg_indexes WHERE indexname = 'ops_event_ended_at_idx'") == 1
        finally:
            await tr.rollback()


# ── fixtures ────────────────────────────────────────────────────────────────────────────────────────────────────

async def _event(p, n: int, started_days: float, ended_days, kind="alarm") -> int:
    """An event that started ``started_days`` ago and ended ``ended_days`` ago (None: still open)."""
    return int(await p.fetchval(
        "INSERT INTO acp_shared.ops_event (occurred_at, ended_at, kind, severity, app, subject, title, dedupe_key) "
        "VALUES (now() - make_interval(secs => $1::float8 * 86400), "
        "        CASE WHEN $2::float8 IS NULL THEN NULL ELSE now() - make_interval(secs => $2 * 86400) END, "
        "        $3, 'sev2', 'crm', 'zz-alarm', $4, $4) RETURNING event_id",
        started_days, ended_days, kind, f"{MARK}-{n}"))


async def _incident(p, declared_days: float, resolved_days) -> int:
    status = "investigating" if resolved_days is None else "resolved"
    return int(await p.fetchval(
        "INSERT INTO acp_shared.ops_incident (title, severity, status, app, owner, declared_by, declared_at, "
        "updated_at, resolved_at) "
        "VALUES ($1, 'sev2', $2, 'crm', 'admin:zz', 'admin:zz', "
        "        now() - make_interval(secs => $3::float8 * 86400), now(), "
        "        CASE WHEN $4::float8 IS NULL THEN NULL ELSE now() - make_interval(secs => $4 * 86400) END) "
        "RETURNING incident_id", f"{MARK} incident", status, declared_days, resolved_days))


async def _check(p, n: int, age_days: float) -> int:
    return int(await p.fetchval(
        "INSERT INTO acp_shared.ops_external_check (source, checked_at, target, app, host, state) "
        "VALUES ('worker', now() - make_interval(secs => $1::float8 * 86400), $2, 'cis', 'zz.example.com', 'ok') "
        "RETURNING check_id", age_days, f"{MARK}-{n}"))


async def _left(p, table, id_col, ids) -> set:
    rows = await p.fetch(f"SELECT {id_col} AS id FROM acp_shared.{table} WHERE {id_col} = ANY($1::bigint[])",
                         list(ids))
    return {r["id"] for r in rows}


async def _run(p, kind, payload):
    job_id, _ = await queue.enqueue(p, kind, payload)
    row = await p.fetchrow("SELECT * FROM shared.job WHERE id = $1::uuid", job_id)
    result = await retention_job.run_spec(JobContext(p, queue._to_job(row)), SPECS[kind])
    await p.execute("UPDATE shared.job SET status = 'succeeded', finished_at = now(), "
                    "result = $2::jsonb WHERE id = $1::uuid", job_id, json.dumps(result, default=str))
    return result


# ── retention_ops_event ─────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_only_events_that_ended_before_the_window_go(ops_pool):
    gone = {await _event(ops_pool, 1, 60, 59), await _event(ops_pool, 2, 45, 31, kind="deploy")}
    kept = {
        await _event(ops_pool, 3, 90, None),           # still open (alarm firing for 90 days)
        await _event(ops_pool, 4, 50, 5),              # started long ago, ended inside the window
        await _event(ops_pool, 5, 3, 2),               # young
    }
    dry = await _run(ops_pool, EVENT, {"trigger": "manual"})
    assert dry["mode"] == "dry_run" and dry["windows"] == {"closed": 30} and dry["candidates_total"] == 2
    assert dry["table"] == "acp_shared.ops_event" and dry["rollup"] is None
    assert await _left(ops_pool, "ops_event", "event_id", gone | kept) == gone | kept

    live = await _run(ops_pool, EVENT, {"trigger": "manual", "dry_run": False, "max_rows": dry["candidates_total"]})
    assert live["mode"] == "live" and live["archived_total"] == 0 and live["deleted_total"] == 2
    assert await _left(ops_pool, "ops_event", "event_id", gone | kept) == kept


@pytest.mark.asyncio
async def test_events_of_an_incident_timeline_are_kept_with_the_incident(ops_pool):
    # A resolved incident 100 days ago (declared 100 d, resolved 98 d): its timeline runs from the largest lookback
    # (1 day) before it was declared until it was resolved. An open incident declared 40 days ago keeps everything
    # since 41 days ago.
    await _incident(ops_pool, 100, 98)
    in_old = {await _event(ops_pool, 10, 100.5, 99), await _event(ops_pool, 11, 98.5, 97)}   # lookback / before end
    outside = {await _event(ops_pool, 12, 102, 101.5), await _event(ops_pool, 13, 97, 96)}   # before / after
    await _incident(ops_pool, 40, None)
    in_open = {await _event(ops_pool, 14, 40.5, 35), await _event(ops_pool, 15, 38, 33)}
    dry = await _run(ops_pool, EVENT, {"trigger": "manual"})
    assert dry["candidates_total"] == 2
    live = await _run(ops_pool, EVENT, {"trigger": "manual", "dry_run": False, "max_rows": 2})
    assert live["deleted_total"] == 2
    assert await _left(ops_pool, "ops_event", "event_id", in_old | outside | in_open) == in_old | in_open


# ── retention_ops_external_check ────────────────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_only_external_results_older_than_the_window_go(ops_pool):
    old = {await _check(ops_pool, 1, 20), await _check(ops_pool, 2, 15.5)}
    young = {await _check(ops_pool, 3, 1), await _check(ops_pool, 4, 12)}
    dry = await _run(ops_pool, CHECK, {"trigger": "manual"})
    assert dry["mode"] == "dry_run" and dry["windows"] == {"raw": 14} and dry["candidates_total"] == 2
    assert await _left(ops_pool, "ops_external_check", "check_id", old | young) == old | young
    live = await _run(ops_pool, CHECK, {"trigger": "manual", "dry_run": False, "max_rows": 2})
    assert live["mode"] == "live" and live["deleted_total"] == 2
    assert await _left(ops_pool, "ops_external_check", "check_id", old | young) == young


@pytest.mark.asyncio
async def test_the_first_scheduled_runs_are_dry_runs_and_the_status_lists_both(ops_pool):
    ev, ch = await _event(ops_pool, 20, 80, 79), await _check(ops_pool, 20, 60)
    for kind in (EVENT, CHECK):
        res = await _run(ops_pool, kind, {"trigger": "schedule"})
        assert res["mode"] == "dry_run" and "first run is a DRY RUN" in res["reason"], kind
    assert await _left(ops_pool, "ops_event", "event_id", {ev}) == {ev}
    assert await _left(ops_pool, "ops_external_check", "check_id", {ch}) == {ch}
    st = {k["kind"]: k for k in (await retention_job.status(ops_pool))["kinds"]}
    assert st[EVENT]["table"] == "acp_shared.ops_event" and st[EVENT]["parts"] == [
        {"part": "closed", "window_days": 30, "archive": False}]
    assert st[CHECK]["table"] == "acp_shared.ops_external_check" and st[CHECK]["parts"] == [
        {"part": "raw", "window_days": 14, "archive": False}]
    assert st[EVENT]["scheduled_mode"] == st[CHECK]["scheduled_mode"] == "dry_run"


@pytest.mark.asyncio
async def test_the_delete_batches_run_as_cis_app(ops_pool):
    await ops_pool.execute("GRANT USAGE ON SCHEMA acp_shared TO cis_app")   # Dev has it; the replay does not
    await _incident(ops_pool, 200, 199)                                     # the guard reads ops_incident
    events = {await _event(ops_pool, 30 + i, 70, 65) for i in range(3)}
    open_event = await _event(ops_pool, 40, 70, None)
    checks = {await _check(ops_pool, 30 + i, 40) for i in range(3)}
    young = await _check(ops_pool, 40, 2)
    outs = {}
    for kind, mark_col in ((EVENT, "dedupe_key"), (CHECK, "target")):
        spec = SPECS[kind]
        part = spec.parts[0]
        async with ops_pool.acquire() as conn:
            await conn.execute("SET ROLE cis_app")
            try:
                cut = await runner.cutoff(conn, part.window_days)
                refs = await runner.fk_refs(conn, spec.table, spec.id_col)
                where = f"t.{mark_col} LIKE '{MARK}%'" + (f" AND {part.where}" if part.where else "")
                mine = Part(part.name, part.window_days, archive=False, where=where)
                res = runner.PartResult(part=part.name, window_days=part.window_days, archive=False, cutoff="t")
                outs[kind] = (refs, await runner.delete_part(conn, spec, mine, refs, cut, res, limit_rows=10,
                                                             batch_size=2, pause_s=0))
            finally:
                await conn.execute("RESET ROLE")
    for kind, (refs, out) in outs.items():
        assert refs == [] and out.deleted == 3 and out.batches == 2, kind     # batches of 2: the keyset resumes
    assert await _left(ops_pool, "ops_event", "event_id", events | {open_event}) == {open_event}
    assert await _left(ops_pool, "ops_external_check", "check_id", checks | {young}) == {young}
