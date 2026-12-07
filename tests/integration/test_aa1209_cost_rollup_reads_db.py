"""AA-1209 (S307, C4.3 W50 finding 2) against real Postgres: the CIS admin cost reads and the closed-day rollup.

- ``services/retention/rollups.roll_closed_days``: rolls only UTC days that ended ``CLOSED_DAY_GRACE`` ago, each day
  once, from the day after the newest rolled day; its rows are the exact per-day sums of the raw rows; the retention
  job's own write then finds nothing pending;
- Tenant 360 cost sums (``api/services/tenant360_lists.py``) and the Jev spend (``shared/jev_credit.JEV_SPEND_SQL``):
  rolled days from ``shared.llm_call_daily``, other days raw. Equal to the statements they replace for every tenant,
  window and top-up date, with rows on the first and last microsecond of UTC days, a window starting and ending inside
  a day, a closed day without a rollup row (read raw), today (raw), and under session time zones with and without DST;
  still right after the raw rows of a rolled day are deleted (the old statements then undercount);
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

from api.services import tenant360_lists as t360  # noqa: E402
from services.retention import rollups  # noqa: E402
from shared import jev_credit  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
UTC = timezone.utc
STAGE = "aa1209_probe"
INTERNAL = "00000000-0000-0000-0000-000000000001"
TENANT = "0aa12090-0000-4000-8000-000000000001"
OTHER = "0aa12090-0000-4000-8000-000000000002"
THIRD = "0aa12090-0000-4000-8000-000000000003"
NOW = datetime(2021, 3, 20, 7, 30, tzinfo=UTC)          # "now": 20/03 is today, 19/03 and before are closed + rolled
ZONES = ("UTC", "Asia/Ho_Chi_Minh", "America/New_York")

# ── the statements before AA-1209, verbatim (parity references) ──────────────────────────────────────────────────

S291_TENANT_COST_TOTAL_SQL = """
    SELECT COALESCE(SUM(c.usd), 0) FROM (
        SELECT SUM(cost_usd) AS usd FROM shared.llm_call_log WHERE tenant_id = $1
        UNION ALL
        SELECT SUM(cost_usd) FROM shared.llm_call_log WHERE $2 AND tenant_id IS NULL
    ) c
"""
S291_TENANT_COST_WINDOW_SQL = """
    SELECT COALESCE(SUM(c.usd), 0) FROM (
        SELECT SUM(cost_usd) AS usd FROM shared.llm_call_log
         WHERE tenant_id = $1 AND created_at >= $3 AND created_at < $4
        UNION ALL
        SELECT SUM(cost_usd) FROM shared.llm_call_log
         WHERE $2 AND tenant_id IS NULL AND created_at >= $3 AND created_at < $4
    ) c
"""
# AA-838 (S291) started from this OR form; kept as the plainest reference.
OR_TENANT_COST_TOTAL_SQL = """
    SELECT COALESCE(SUM(cost_usd), 0) FROM shared.llm_call_log WHERE tenant_id = $1 OR ($2 AND tenant_id IS NULL)
"""
OR_TENANT_COST_WINDOW_SQL = """
    SELECT COALESCE(SUM(cost_usd), 0) FROM shared.llm_call_log
     WHERE (tenant_id = $1 OR ($2 AND tenant_id IS NULL)) AND created_at >= $3 AND created_at < $4
"""
S299_JEV_SPEND_SQL = """
    SELECT coalesce(sum(cost_usd), 0)::float AS spent
      FROM (SELECT d.cost_usd
              FROM shared.llm_call_daily d
             WHERE d.provider = 'typesafe' AND $1::date IS NOT NULL AND d.day >= $1::date
            UNION ALL
            SELECT l.cost_usd
              FROM shared.llm_call_log l
             WHERE l.provider = 'typesafe' AND $1::date IS NOT NULL
               AND l.created_at >= ($1::date::timestamp AT TIME ZONE 'UTC')
               AND NOT EXISTS (SELECT 1 FROM shared.llm_call_daily r
                                WHERE r.day = (l.created_at AT TIME ZONE 'UTC')::date)) spend
"""


def _at(day: date, h=0, m=0, s=0, us=0) -> datetime:
    return datetime(day.year, day.month, day.day, h, m, s, us, tzinfo=UTC)


D = [date(2021, 3, 10) + timedelta(days=i) for i in range(11)]     # 10/03 .. 20/03 (20/03 = today)


@pytest_asyncio.fixture
async def conn():
    c = await asyncpg.connect(DSN)
    tr = c.transaction()
    await tr.start()
    try:
        await c.execute("DELETE FROM shared.llm_call_daily")
        await c.execute("DELETE FROM shared.llm_call_log")
        for tid, slug in ((INTERNAL, "aa1209-internal"), (TENANT, "aa1209-tenant"), (OTHER, "aa1209-other"),
                          (THIRD, "aa1209-third")):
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


async def _ledger(c):
    """Rows of three tenants, the internal UUID and NULL, on every fixture day; rows on the first and last microsecond
    of a UTC day; Jev (typesafe) rows; a NULL cost; and today's rows."""
    n = 0
    for i, day in enumerate(D):
        for tenant in (TENANT, OTHER, THIRD, INTERNAL, None):
            n += 1
            await _log(c, _at(day, 9 + i % 5, 15), Decimal("0.001234") * n, tenant=tenant)
        await _log(c, _at(day), Decimal("0.5"), tenant=TENANT)                                  # first microsecond
        await _log(c, _at(day, 23, 59, 59, 999999), Decimal("0.25"), tenant=None)               # last microsecond
        await _log(c, _at(day, 12), Decimal("0.010101"), tenant=None, provider="typesafe", account=None, role="decide")
        await _log(c, _at(day, 23, 59, 59, 999999), Decimal("0.02"), provider="typesafe", account=None, role="decide")
    await _log(c, _at(D[3], 4), None, tenant=TENANT)                                          # NULL cost
    await _log(c, _at(D[-1], 6), Decimal("1.75"), tenant=TENANT)                              # today
    await _log(c, _at(D[-1], 7), Decimal("0.3"), tenant=None, provider="typesafe", account=None, role="decide")


async def _sums(c, sql_total, sql_window, windows):
    out = []
    for tid in (TENANT, OTHER, THIRD, INTERNAL, "0aa12090-0000-4000-8000-0000000000ff"):   # ff: no rows
        for internal in (False, True):
            out.append(await c.fetchval(sql_total, tid, internal))
            for since, until in windows:
                out.append(await c.fetchval(sql_window, tid, internal, since, until))
    return out


WINDOWS = (
    (NOW - timedelta(days=30), NOW),                     # the page's rolling 30 days: before every row
    (_at(D[2], 13, 5), NOW),                             # starts inside a rolled day
    (_at(D[2]), _at(D[8])),                              # exact UTC midnights
    (_at(D[2], 23, 59, 59, 999999), _at(D[8], 0, 0, 0, 1)),  # one microsecond of the edge days
    (_at(D[4], 10), _at(D[4], 11)),                      # inside one day
    (_at(D[8], 18), _at(D[-1], 6, 30)),                  # from a rolled day into today
    (_at(D[5]), _at(D[5])),                              # empty
)


# ── the closed-day rollup ─────────────────────────────────────────────────────────────────────────────────────────

def test_closed_day_cutoff_keeps_the_grace():
    assert rollups.CLOSED_DAY_GRACE == timedelta(hours=6)
    assert rollups.closed_day_cutoff(_at(D[5], 5, 59, 59)) == _at(D[4])
    assert rollups.closed_day_cutoff(_at(D[5], 6)) == _at(D[5])
    assert rollups.closed_day_cutoff(datetime(2021, 3, 15, 13, 0, tzinfo=timezone(timedelta(hours=7)))) == _at(D[5])


@pytest.mark.asyncio
async def test_roll_closed_days_rolls_each_closed_day_once_with_exact_sums(conn):
    await _ledger(conn)
    first = await rollups.roll_closed_days(conn, _at(D[5], 5, 59))     # 15/03 05:59 → days up to 13/03
    assert first > 0
    assert await conn.fetchval("SELECT max(day) FROM shared.llm_call_daily") == D[3]
    assert await rollups.roll_closed_days(conn, _at(D[5], 5, 59)) == 0  # idempotent
    assert await rollups.roll_closed_days(conn, NOW) > 0                # 20/03 07:30 → up to 19/03
    days = [r["day"] for r in await conn.fetch("SELECT DISTINCT day FROM shared.llm_call_daily ORDER BY 1")]
    assert days == D[:-1]                                                # never today
    per_day = await conn.fetch("""
        SELECT r.day, r.calls, r.cost, l.calls AS raw_calls, l.cost AS raw_cost
          FROM (SELECT day, sum(calls) AS calls, sum(cost_usd) AS cost FROM shared.llm_call_daily GROUP BY day) r
          JOIN (SELECT (created_at AT TIME ZONE 'UTC')::date AS day, count(*) AS calls,
                       coalesce(sum(cost_usd), 0) AS cost
                  FROM shared.llm_call_log GROUP BY 1) l USING (day)""")
    assert len(per_day) == len(D) - 1
    for r in per_day:
        assert (r["calls"], r["cost"]) == (r["raw_calls"], r["raw_cost"]), r["day"]
    # the retention job's own write (cutoff = today's midnight) finds every day already rolled
    assert await rollups.pending(conn, "llm_call_daily", _at(D[-1])) == 0
    assert await rollups.write(conn, "llm_call_daily", _at(D[-1])) == 0


@pytest.mark.asyncio
async def test_roll_closed_days_starts_after_the_newest_rolled_day(conn):
    """A plan with nothing new is an empty range; days under the newest rolled day are never revisited."""
    await _ledger(conn)
    await rollups.roll_closed_days(conn, NOW)
    await _log(conn, _at(D[2], 15), Decimal("9"), tenant=TENANT)       # a (hypothetical) late row on a rolled day
    assert await rollups.roll_closed_days(conn, NOW + timedelta(hours=1)) == 0
    await conn.execute("SET LOCAL enable_seqscan = off")                 # tiny tables: show the index path
    plan = "\n".join(r[0] for r in await conn.fetch(
        "EXPLAIN (COSTS OFF) " + rollups.LLM_DAILY_CLOSED_DAYS_SQL, _at(D[-1])))
    assert "Seq Scan on llm_call_log" not in plan, plan
    assert "AND (created_at >= COALESCE($1, '-infinity'::timestamp with time zone)))" in plan, plan
    assert rollups.LLM_DAILY_CLOSED_DAYS_SQL.count("max(r.day) + 1") == 1
    assert rollups.LLM_DAILY_CLOSED_DAYS_SQL.replace(rollups._CLOSED_LOWER, "") == rollups.LLM_DAILY_INSERT_V2_SQL


# ── Tenant 360 cost sums ──────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
@pytest.mark.parametrize("zone", ZONES)
async def test_tenant_cost_sums_equal_the_raw_statements_rolled_or_not(conn, zone):
    await conn.execute(f"SET LOCAL TimeZone = '{zone}'")
    await _ledger(conn)
    old = await _sums(conn, S291_TENANT_COST_TOTAL_SQL, S291_TENANT_COST_WINDOW_SQL, WINDOWS)
    assert old == await _sums(conn, OR_TENANT_COST_TOTAL_SQL, OR_TENANT_COST_WINDOW_SQL, WINDOWS)
    assert any(v for v in old)
    # nothing rolled: every day raw
    assert await _sums(conn, t360.TENANT_COST_TOTAL_SQL, t360.TENANT_COST_WINDOW_SQL, WINDOWS) == old
    # closed days rolled, today raw
    await rollups.roll_closed_days(conn, NOW)
    assert await _sums(conn, t360.TENANT_COST_TOTAL_SQL, t360.TENANT_COST_WINDOW_SQL, WINDOWS) == old
    # a closed day without a rollup row (rows the roll never saw, below the newest rolled day): read raw
    hole = date(2021, 3, 5)
    await _log(conn, _at(hole, 8), Decimal("2.5"), tenant=TENANT)
    await _log(conn, _at(hole, 9), Decimal("1.25"), tenant=None)
    old = await _sums(conn, S291_TENANT_COST_TOTAL_SQL, S291_TENANT_COST_WINDOW_SQL,
                      WINDOWS + ((_at(hole, 8, 30), NOW),))
    new = await _sums(conn, t360.TENANT_COST_TOTAL_SQL, t360.TENANT_COST_WINDOW_SQL,
                      WINDOWS + ((_at(hole, 8, 30), NOW),))
    assert new == old


@pytest.mark.asyncio
async def test_tenant_cost_sums_keep_a_rolled_day_after_its_raw_rows_go(conn):
    """Whole rolled days keep their cost once retention deletes their raw rows. A window edge INSIDE such a day can only
    count the raw rows left (none), as the old statement did: Tenant 360's window is 30 days, far inside the 180-day
    raw window, so its edges always fall on days that still have raw rows."""
    await _ledger(conn)
    await rollups.roll_closed_days(conn, NOW)
    gone = _at(D[4])
    kept = tuple(w for w in WINDOWS if w[0] <= gone and w[0] == _at(w[0].date()) or w[0] >= gone)
    assert len(kept) >= 4
    before = await _sums(conn, S291_TENANT_COST_TOTAL_SQL, S291_TENANT_COST_WINDOW_SQL, kept)
    await conn.execute("DELETE FROM shared.llm_call_log WHERE created_at < $1", gone)   # retention deleted them
    assert await _sums(conn, t360.TENANT_COST_TOTAL_SQL, t360.TENANT_COST_WINDOW_SQL, kept) == before
    assert await _sums(conn, S291_TENANT_COST_TOTAL_SQL, S291_TENANT_COST_WINDOW_SQL, kept) != before


@pytest.mark.asyncio
async def test_tenant_cost_sums_on_an_empty_ledger_are_zero(conn):
    for tid in (TENANT, INTERNAL):
        for internal in (False, True):
            assert await conn.fetchval(t360.TENANT_COST_TOTAL_SQL, tid, internal) == 0
            assert await conn.fetchval(t360.TENANT_COST_WINDOW_SQL, tid, internal, NOW - timedelta(days=30), NOW) == 0


@pytest.mark.asyncio
async def test_raw_days_are_index_ranges_per_day(conn):
    """The raw branches read one created_at index range per unrolled day (a LATERAL sum), never the tenant's or the
    window's rows with a per-row day test (the tables here are tiny, so sequential scans are off)."""
    await _ledger(conn)
    await conn.execute("ANALYZE shared.llm_call_log")
    await conn.execute("SET LOCAL enable_seqscan = off")
    for sql, args in ((t360.TENANT_COST_TOTAL_SQL, (INTERNAL, True)),
                      (t360.TENANT_COST_WINDOW_SQL, (INTERNAL, True, NOW - timedelta(days=30), NOW)),
                      (jev_credit.JEV_SPEND_SQL, (D[0],))):
        plan = "\n".join(r[0] for r in await conn.fetch("EXPLAIN (COSTS OFF) " + sql, *args))
        assert "Seq Scan on llm_call_log" not in plan, plan
        ranges = plan.count("(created_at >= d") + plan.count("(created_at >= g.d)")
        assert ranges >= (1 if "typesafe" in sql else 2), plan


# ── Jev spend ─────────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
@pytest.mark.parametrize("zone", ZONES)
async def test_jev_spend_equals_the_s299_statement(conn, zone):
    await conn.execute(f"SET LOCAL TimeZone = '{zone}'")
    assert await conn.fetchval(jev_credit.JEV_SPEND_SQL, D[0]) == 0.0           # no typesafe rows at all
    await _ledger(conn)
    starts = (None, date(2021, 1, 1), D[0], D[3], D[-1], date(2021, 4, 1))

    async def both():
        return [(await conn.fetchval(S299_JEV_SPEND_SQL, s), await conn.fetchval(jev_credit.JEV_SPEND_SQL, s))
                for s in starts]

    for old, new in await both():
        assert new == pytest.approx(old, abs=1e-12)
    await rollups.roll_closed_days(conn, NOW)
    pairs = await both()
    for old, new in pairs:
        assert new == pytest.approx(old, abs=1e-12)
    assert pairs[2][1] == pytest.approx(11 * (0.010101 + 0.02) + 0.3)
    await _log(conn, _at(date(2021, 3, 5), 8), Decimal("0.4"), provider="typesafe", account=None, role="decide")
    for old, new in await both():                                                # a closed day without rollup rows
        assert new == pytest.approx(old, abs=1e-12)
    rolled_only = await conn.fetchval(S299_JEV_SPEND_SQL, D[0])
    await conn.execute("DELETE FROM shared.llm_call_log WHERE created_at < $1", _at(D[4]))
    assert await conn.fetchval(jev_credit.JEV_SPEND_SQL, D[0]) == pytest.approx(rolled_only)


_DAILY_COLS = ("calls, fallback_calls, tokens_in, tokens_out, cost_usd, cache_read_tokens, cache_write_tokens, "
               "estimate_calls, refused_calls, error_calls, latency_ms_sum, latency_ms_count")


@pytest.mark.asyncio
async def test_erasure_merge_keeps_every_additive_rollup_column(conn):
    """The erasure merge (services/erasure/inventory.MERGE_SQL) folds an erased tenant's rollup rows into the
    NULL-tenant rows. With recent days rolled it now runs on real data: every additive column must survive, on the
    conflict path (a NULL-tenant row of the key exists) and on the insert path (it does not)."""
    from services.erasure.inventory import MERGE_SQL
    for tenant, stage, base in ((TENANT, "both", 1), (None, "both", 10), (TENANT, "only", 100)):
        await conn.execute(f"""
            INSERT INTO shared.llm_call_daily (day, app, tenant_id, stage, role, model, provider, account, is_shadow,
                                               {_DAILY_COLS})
            SELECT DATE '2021-03-20', 'cis', $1::uuid, $2::text, 'writer', 'm1', 'bedrock', NULL, false,
                   b, b + 1, b + 2, b + 3, b + 4, b + 5, b + 6, b + 7, b + 8, b + 9, b + 10, b + 11
              FROM (SELECT $3::bigint AS b) v
            """, tenant, stage, base)
    await conn.execute(MERGE_SQL["shared.llm_call_daily"], str(TENANT))
    rows = {r["stage"]: tuple(r)[1:] for r in await conn.fetch(
        f"SELECT stage, {_DAILY_COLS} FROM shared.llm_call_daily WHERE tenant_id IS NULL ORDER BY stage")}
    assert rows == {"both": tuple(11 + 2 * k for k in range(12)), "only": tuple(100 + k for k in range(12))}
