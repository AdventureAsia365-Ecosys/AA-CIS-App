"""AA-1209 (S308, C4.3 W50 finding 2) against real Postgres: the closed-day rollup and the cost reads that use it.

- ``services/retention/rollups.roll_closed_days``: rolls only UTC days that ended ``CLOSED_DAY_GRACE`` ago, each day
  once, from the day after the newest rolled day; its rows (CIS 527 columns included) are the exact per-day sums of
  the raw rows; it re-rolls a recent day that gained a late row, and never a day that lost raw rows (the 17/09/2026
  case: the S239 retention proof rolled the whole day, then deleted 200 of its rows, so the rollup is the authority);
- Tenant 360 cost sums (``api/services/tenant360_lists.tenant_cost``) and the External Spend tree
  (``api/services/llm_usage_tree.read_tree``): equal to the raw-only statements for every tenant and window, with an
  empty rollup (the raw-only statement runs, verbatim), a current rollup (index ranges), a rollup covering little of
  the window (one pass that skips the rolled span), a hole, and under session time zones with and without DST;
- with an empty rollup the new path adds one cheap planning query and nothing else (buffers measured, not times), and
  with a current rollup it reads a fraction of the old statement's buffers;
- the erasure merge into the NULL-tenant rollup rows keeps every additive column (``services/erasure/inventory``).

Invented values only, fixture days in March 2021 (the US DST change is 14/03/2021), tenants ``0aa12090-…``. Each test
empties the two ledger tables inside its own transaction, which is rolled back.
"""
import json
import os
import sys
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402

from api.routers.admin_llm_ops import _TREE_SQL  # noqa: E402
from api.services import llm_cost_split as split  # noqa: E402
from api.services import llm_usage_tree as tree  # noqa: E402
from api.services import tenant360_lists as t360  # noqa: E402
from services.erasure import inventory  # noqa: E402
from services.retention import rollups  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
UTC = timezone.utc
STAGE = "aa1209_probe"
INTERNAL = "00000000-0000-0000-0000-000000000001"
TENANT = "0aa12090-0000-4000-8000-000000000001"
OTHER = "0aa12090-0000-4000-8000-000000000002"
NOBODY = "0aa12090-0000-4000-8000-0000000000ff"
NOW = datetime(2021, 3, 20, 7, 30, tzinfo=UTC)          # "now": 20/03 is today, 19/03 and before are closed
ZONES = ("UTC", "Asia/Ho_Chi_Minh", "America/New_York")
D = [date(2021, 3, 10) + timedelta(days=i) for i in range(11)]     # 10/03 .. 20/03 (20/03 = today)


def _at(day: date, h=0, m=0, s=0, us=0) -> datetime:
    return datetime(day.year, day.month, day.day, h, m, s, us, tzinfo=UTC)


# Windows: all of it, a "rolling 30 days" one starting and ending inside days, whole days, one inside a single day.
WINDOWS = [
    (_at(D[0], 0), _at(D[-1], 23)),
    (_at(D[1], 13, 17), NOW),
    (_at(D[2]), _at(D[8])),
    (_at(D[4], 5), _at(D[4], 20)),
    (_at(D[3], 23, 59, 59, 999999), _at(D[7], 0, 0, 0, 1)),
]


@pytest_asyncio.fixture
async def conn():
    c = await asyncpg.connect(DSN)
    tr = c.transaction()
    await tr.start()
    try:
        await c.execute("DELETE FROM shared.llm_call_daily")
        await c.execute("DELETE FROM shared.llm_call_log")
        for tid, slug in ((INTERNAL, "aa1209-internal"), (TENANT, "aa1209-tenant"), (OTHER, "aa1209-other")):
            await c.execute("INSERT INTO shared.tenants (tenant_id, name, slug, posts_per_week) "
                            "VALUES ($1, $2, $3, 3) ON CONFLICT (tenant_id) DO NOTHING", tid, slug, slug)
        yield c
    finally:
        await tr.rollback()
        await c.close()


async def _log(c, when: datetime, cost, *, tenant=None, provider="bedrock", account="acc1", model="m-a",
               stage=STAGE, role="writer", qs=None, fallback=False, stop=None, tokens=(10, 5)):
    await c.execute(
        "INSERT INTO shared.llm_call_log (id, tenant_id, stage, role, model, tokens_in, tokens_out, cost_usd, "
        "quality_signal, created_at, provider, account, fallback_used, stop_reason, app, status, latency_ms) "
        "VALUES ($1, $2::uuid, $3, $4, $5, $6, $7, $8, $9::jsonb, $10, $11, $12, $13, $14, 'cis', 'ok', 900)",
        uuid.uuid4(), tenant, stage, role, model, tokens[0], tokens[1], cost, json.dumps(qs or {}), when, provider,
        account, fallback, stop)


QS = [{"passed": True, "atoms_extracted": 4}, {"passed": False, "output_len_chars": 812},
      {"status": "pass", "output_len_chars": "640"}, {"json_parsed": "true"}, {"atoms_extracted": 2.5},
      {"note": "no ok key"}, {}]


async def _ledger(c):
    """Rows of two tenants, the internal UUID and NULL on every fixture day, with the tree's quality keys, fallbacks,
    truncated calls and NULL accounts; rows on the first and last microsecond of UTC days; a NULL cost; today."""
    n = 0
    for i, day in enumerate(D):
        for tenant in (TENANT, OTHER, INTERNAL, None):
            n += 1
            await _log(c, _at(day, 9 + i % 5, 15), Decimal("0.001234") * n, tenant=tenant, qs=QS[n % len(QS)],
                       model=("m-a", "m-b")[n % 2], fallback=n % 3 == 0, stop=("max_tokens" if n % 4 == 0 else None),
                       account=(None if n % 5 == 0 else "acc1"), tokens=(n, n * 2))
        await _log(c, _at(day), Decimal("0.5"), tenant=TENANT, qs={"passed": True})            # first microsecond
        await _log(c, _at(day, 23, 59, 59, 999999), Decimal("0.25"), tenant=None)               # last microsecond
        await _log(c, _at(day, 12), Decimal("0.010101"), provider="typesafe", account=None, role="decide")
    await _log(c, _at(D[3], 4), None, tenant=TENANT)                                          # NULL cost
    await _log(c, _at(D[-1], 6), Decimal("1.75"), tenant=TENANT)                              # today


async def _old_cost(c, tid, internal, since, until):
    if since is None:
        return await c.fetchval(t360.TENANT_COST_TOTAL_SQL, tid, internal)
    return await c.fetchval(t360.TENANT_COST_WINDOW_SQL, tid, internal, since, until)


async def _assert_cost_parity(c):
    for tid in (TENANT, OTHER, INTERNAL, NOBODY):
        for internal in (False, True):
            for since, until in [(None, None)] + WINDOWS:
                new = await t360.tenant_cost_between(c, tid, internal, since, until)
                assert new == await _old_cost(c, tid, internal, since, until), (tid, internal, since, until)


def _norm(rows):
    out = []
    for r in rows:
        d = dict(r)
        for k in ("avg_atoms_extracted", "avg_output_len_chars"):
            d[k] = None if d[k] is None else round(float(d[k]), 9)
        d["total_cost_usd"] = round(d["total_cost_usd"], 9)
        out.append(d)
    return sorted(out, key=lambda d: json.dumps(d, sort_keys=True, default=str))


async def _assert_tree_parity(c):
    for since, until in WINDOWS:
        old = await c.fetch(_TREE_SQL, since, until)
        new = await tree.read_tree(c, since, until, _TREE_SQL)
        assert old, (since, until)
        assert _norm(new) == _norm(old), (since, until)
        assert [list(r.keys()) for r in new[:1]] == [list(r.keys()) for r in old[:1]]
        # the router's ORDER BY: tenant label, account, model, stage
        key = [(r["tenant_label"], r["account"], r["model"], r["stage"]) for r in new]
        assert [k[0] for k in key] == sorted(k[0] for k in key)


async def _rollup_vs_raw(c, day):
    """(rollup totals, raw totals) of one UTC day, the tree's columns included."""
    lo, hi = _at(day), _at(day + timedelta(days=1))
    rolled = await c.fetchrow(
        "SELECT sum(calls) AS calls, sum(cost_usd) AS cost, sum(ok_calls) AS ok, sum(ok_eligible_calls) AS elig, "
        "sum(truncated_calls) AS trunc, sum(atoms_extracted_sum) AS atoms, sum(atoms_extracted_count) AS atoms_n, "
        "sum(output_len_chars_sum) AS olen, sum(output_len_chars_count) AS olen_n, max(last_call_at) AS last "
        "FROM shared.llm_call_daily WHERE day = $1", day)
    raw = await c.fetchrow(
        f"""SELECT count(*) AS calls, sum(l.cost_usd) AS cost,
                   count(*) FILTER (WHERE {rollups.TREE_OK_SQL}) AS ok,
                   count(*) FILTER (WHERE {rollups.TREE_OK_ELIGIBLE_SQL}) AS elig,
                   count(*) FILTER (WHERE l.stop_reason = 'max_tokens') AS trunc,
                   coalesce(sum((l.quality_signal->>'atoms_extracted')::numeric), 0) AS atoms,
                   count((l.quality_signal->>'atoms_extracted')::numeric) AS atoms_n,
                   coalesce(sum((l.quality_signal->>'output_len_chars')::numeric), 0) AS olen,
                   count((l.quality_signal->>'output_len_chars')::numeric) AS olen_n, max(l.created_at) AS last
              FROM shared.llm_call_log l WHERE l.created_at >= $1 AND l.created_at < $2""", lo, hi)
    return dict(rolled), dict(raw)


# ── the closed-day roll ───────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_closed_day_roll_rolls_each_closed_day_once_with_the_tree_columns(conn):
    await _ledger(conn)
    out = await rollups.roll_closed_days(conn, NOW)
    assert out["llm_daily_rows"] > 0 and out["llm_daily_rerolled"] == [] and out["llm_daily_short_days"] == 0
    days = [r["day"] for r in await conn.fetch("SELECT DISTINCT day FROM shared.llm_call_daily ORDER BY day")]
    assert days == D[:-1]                                   # 20/03 is today: not closed
    for day in days:
        rolled, raw = await _rollup_vs_raw(conn, day)
        assert rolled["cost"] == (raw["cost"] or 0) and rolled == {**raw, "cost": rolled["cost"]}, day
    again = await rollups.roll_closed_days(conn, NOW)
    assert again["llm_daily_rows"] == 0 and again["llm_daily_rerolled"] == []
    # the retention job's own write then finds nothing pending below the same cutoff
    assert await rollups.pending(conn, "llm_call_daily", rollups.closed_day_cutoff(NOW)) == 0


@pytest.mark.asyncio
async def test_grace_keeps_yesterday_unrolled_until_06_utc(conn):
    await _ledger(conn)
    await rollups.roll_closed_days(conn, _at(D[-1], 5, 59))
    assert await conn.fetchval("SELECT max(day) FROM shared.llm_call_daily") == D[-3]
    await rollups.roll_closed_days(conn, _at(D[-1], 6, 0))
    assert await conn.fetchval("SELECT max(day) FROM shared.llm_call_daily") == D[-2]


@pytest.mark.asyncio
async def test_a_late_row_into_a_recent_rolled_day_is_rerolled(conn):
    await _ledger(conn)
    await rollups.roll_closed_days(conn, NOW)
    await _log(conn, _at(D[-2], 15), Decimal("9.99"), tenant=OTHER, qs={"passed": True})   # lands after the roll
    rolled, raw = await _rollup_vs_raw(conn, D[-2])
    assert rolled["calls"] + 1 == raw["calls"]
    out = await rollups.roll_closed_days(conn, NOW)
    assert out["llm_daily_rerolled"] == [D[-2].isoformat()]
    rolled, raw = await _rollup_vs_raw(conn, D[-2])
    assert rolled == {**raw, "cost": rolled["cost"]} and rolled["cost"] == raw["cost"]
    assert (await rollups.roll_closed_days(conn, NOW))["llm_daily_rerolled"] == []


@pytest.mark.asyncio
async def test_a_day_that_lost_raw_rows_keeps_its_rollup(conn):
    """The 17/09/2026 shape: the day was rolled whole, then raw rows of it were deleted (the S239 retention proof).
    The rollup is the authority; no re-check re-rolls it, inside or outside the re-check window, and every reader
    takes the day from the rollup."""
    await _ledger(conn)
    await rollups.roll_closed_days(conn, NOW)
    for day in (D[-2], D[1]):                               # inside and outside the re-check window
        before, _ = await _rollup_vs_raw(conn, day)
        await conn.execute("DELETE FROM shared.llm_call_log WHERE id IN (SELECT id FROM shared.llm_call_log "
                           "WHERE created_at >= $1 AND created_at < $2 LIMIT 2)",   # any two rows of the day
                           _at(day), _at(day + timedelta(days=1)))
        out = await rollups.roll_closed_days(conn, NOW)
        assert out["llm_daily_rerolled"] == []
        after, raw = await _rollup_vs_raw(conn, day)
        assert after == before and raw["calls"] == before["calls"] - 2
    assert (await rollups.roll_closed_days(conn, NOW))["llm_daily_short_days"] == 1       # D[-2] only
    # Tenant 360 reads the whole day from the rollup: the all-time sum still has the deleted rows' cost
    rolled_all = await conn.fetchval("SELECT sum(cost_usd) FROM shared.llm_call_daily")
    raw_today = await conn.fetchval("SELECT sum(cost_usd) FROM shared.llm_call_log WHERE created_at >= $1", _at(D[-1]))
    total = sum([await t360.tenant_cost_between(conn, t, True, None, None) for t in (INTERNAL,)]
                + [await t360.tenant_cost_between(conn, t, False, None, None) for t in (TENANT, OTHER)])
    assert total == rolled_all + raw_today


# ── the readers ───────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_empty_rollup_runs_the_raw_only_statements(conn):
    await _ledger(conn)
    for since, until in [(None, None)] + WINDOWS:
        assert await split.load(conn, since, until) is None
    await _assert_cost_parity(conn)
    await _assert_tree_parity(conn)


@pytest.mark.asyncio
@pytest.mark.parametrize("zone", ZONES)
async def test_current_rollup_equals_the_raw_only_statements(conn, zone):
    await _ledger(conn)
    await rollups.roll_closed_days(conn, NOW)
    await conn.execute(f"SET LOCAL TIME ZONE '{zone}'")
    p = await split.load(conn, *WINDOWS[1])
    assert p is not None and not p.scan and p.rolled_from == D[2] and p.rolled_to == D[-2]
    await _assert_cost_parity(conn)
    await _assert_tree_parity(conn)


@pytest.mark.asyncio
async def test_a_hole_in_the_rollup_is_read_raw(conn):
    await _ledger(conn)
    await rollups.roll_closed_days(conn, NOW)
    await conn.execute("DELETE FROM shared.llm_call_daily WHERE day IN ($1, $2)", D[5], D[6])
    p = await split.load(conn, None, None)
    assert p.raw_lo[-1] == _at(D[5]) and p.raw_hi[-1] == _at(D[7])
    await _assert_cost_parity(conn)
    await _assert_tree_parity(conn)


@pytest.mark.asyncio
async def test_a_rollup_covering_little_of_the_window_reads_raw_in_one_pass(conn):
    await _ledger(conn)
    await rollups.roll_closed_days(conn, _at(D[3], 7))     # rolls 10/03 .. 12/03 only
    p = await split.load(conn, None, None)
    assert p.scan and (p.rolled_from, p.rolled_to) == (D[0], D[2])
    await _assert_cost_parity(conn)
    await _assert_tree_parity(conn)


# ── cost: buffers with an empty and a current rollup (EXPLAIN ANALYZE BUFFERS, not times) ────────────────────────

async def _buffers(c, sql, *args) -> int:
    plan = await c.fetchval("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + sql, *args)
    top = (json.loads(plan) if isinstance(plan, str) else plan)[0]
    p = top["Plan"]
    planning = top.get("Planning", {})
    return (p["Shared Hit Blocks"] + p["Shared Read Blocks"]
            + planning.get("Shared Hit Blocks", 0) + planning.get("Shared Read Blocks", 0))


async def _ledger_seq_scans(c, sql, *args) -> int:
    """Seq Scan nodes on shared.llm_call_log in the executed plan (a split read must reach the ledger by index only).
    The fixture ledger is small, so the planner is tempted the way a 240k-row ledger tempted it in the S308 bench:
    parallel scans cost nothing. A JOIN of the ranges onto the ledger then plans a parallel seq scan of every row; a
    LATERAL aggregate per range keeps its index range."""
    tempt = {"parallel_setup_cost": "0", "parallel_tuple_cost": "0", "min_parallel_table_scan_size": "0"}
    for k, v in tempt.items():
        await c.execute(f"SET LOCAL {k} = {v}")
    try:
        plan = await c.fetchval("EXPLAIN (ANALYZE, FORMAT JSON) " + sql, *args)
    finally:
        for k in tempt:
            await c.execute(f"RESET {k}")
    top = (json.loads(plan) if isinstance(plan, str) else plan)[0]["Plan"]
    stack, n = [top], 0
    while stack:
        node = stack.pop()
        n += node.get("Node Type", "").endswith("Seq Scan") and node.get("Relation Name") == "llm_call_log"
        stack.extend(node.get("Plans", []))
    return n


async def _bulk_ledger(c, days=60, per_day=2000):
    """A larger internal-heavy ledger: per_day rows a day, 90 % without a tenant (the internal NULL branch)."""
    await c.execute(
        """INSERT INTO shared.llm_call_log (id, tenant_id, stage, role, model, tokens_in, tokens_out, cost_usd,
                                            quality_signal, created_at, provider, account, app, status)
           SELECT gen_random_uuid(), CASE WHEN g % 10 = 0 THEN $1::uuid END, $2, 'writer', 'm-a', 10, 5, 0.001,
                  '{"passed": true, "atoms_extracted": 3}'::jsonb,
                  $3::timestamptz + make_interval(secs => g * 86400.0 / $5::int), 'bedrock', 'acc1', 'cis', 'ok'
             FROM generate_series(0, $4::int * $5::int - 1) g""",
        TENANT, STAGE, _at(D[-1]) - timedelta(days=days), days, per_day)
    await c.execute("ANALYZE shared.llm_call_log")


async def _cost_buffers(c, since, until, now):
    """(old statement, new path) buffers for the internal tenant's all-time and window sums."""
    old = (await _buffers(c, t360.TENANT_COST_TOTAL_SQL, INTERNAL, True)
           + await _buffers(c, t360.TENANT_COST_WINDOW_SQL, INTERNAL, True, since, until))
    new = 0
    for s, u in ((None, None), (since, until)):
        lo, hi = split.full_days(s, u)
        new += await _buffers(c, split.ROLLED_DAYS_SQL, lo, hi)
        p = await split.load(c, s, u)
        if p is None:
            new += (await _buffers(c, t360.TENANT_COST_TOTAL_SQL, INTERNAL, True) if s is None else
                    await _buffers(c, t360.TENANT_COST_WINDOW_SQL, INTERNAL, True, s, u))
        elif p.scan:
            new += await _buffers(c, t360.TENANT_COST_SPLIT_SCAN_SQL, INTERNAL, True, *p.scan_args())
        else:
            new += await _buffers(c, t360.TENANT_COST_SPLIT_SQL, INTERNAL, True, *p.range_args())
    return old, new


@pytest.mark.asyncio
async def test_never_slower_than_the_raw_only_statements(conn):
    await _bulk_ledger(conn)
    now = _at(D[-1], 7, 30)
    since, until = now - timedelta(days=30), now
    # empty rollup: the raw-only statements, plus a planning query of a few buffers
    old, new = await _cost_buffers(conn, since, until, now)
    assert new <= old + 40, (old, new)
    # a rollup covering a few days: one pass that skips them, still no more than the old statements
    await rollups.roll_closed_days(conn, now - timedelta(days=35))
    await conn.execute("ANALYZE shared.llm_call_daily")
    assert (await split.load(conn, None, None)).scan
    old, new = await _cost_buffers(conn, since, until, now)
    assert new <= old * 1.1 + 40, (old, new)
    # a current rollup: a fraction of the old statements' buffers
    await rollups.roll_closed_days(conn, now)
    await conn.execute("ANALYZE shared.llm_call_daily")
    old, new = await _cost_buffers(conn, since, until, now)
    assert new * 4 < old, (old, new)
    # ... reaching the ledger through index ranges only (the S308 bench caught a JOIN of the ranges planned as a
    # parallel seq scan of every row)
    for s, u in ((None, None), (since, until)):
        p = await split.load(conn, s, u)
        assert not p.scan
        assert await _ledger_seq_scans(conn, t360.TENANT_COST_SPLIT_SQL, INTERNAL, True, *p.range_args()) == 0
        assert await _ledger_seq_scans(conn, tree.TREE_SPLIT_SQL, *p.range_args()) == 0
    # the tree's 30-day window too
    p = await split.load(conn, since, until)
    tree_old = await _buffers(conn, _TREE_SQL, since, until)
    tree_new = (await _buffers(conn, split.ROLLED_DAYS_SQL, *split.full_days(since, until))
                + await _buffers(conn, tree.TREE_SPLIT_SQL, *p.range_args()))
    assert tree_new * 4 < tree_old, (tree_old, tree_new)


# ── erasure merge ─────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_erasure_merge_keeps_every_additive_rollup_column(conn):
    await _ledger(conn)
    await rollups.roll_closed_days(conn, NOW)
    cols = list(inventory._LLM_DAILY_SUMS)
    sums_sql = "SELECT " + ", ".join(f"sum({c}) AS {c}" for c in cols) + ", max(last_call_at) AS last " \
               "FROM shared.llm_call_daily"
    before = dict(await conn.fetchrow(sums_sql))
    tenant_rows = await conn.fetchval("SELECT count(*) FROM shared.llm_call_daily WHERE tenant_id = $1", TENANT)
    assert tenant_rows > 0
    await conn.execute(inventory.MERGE_SQL["shared.llm_call_daily"], TENANT)
    await conn.execute("DELETE FROM shared.llm_call_daily WHERE tenant_id = $1", TENANT)
    assert dict(await conn.fetchrow(sums_sql)) == before
