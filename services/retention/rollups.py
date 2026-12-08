"""AA-825 — rollups written before raw rows expire (DM-7.4). Days and months are UTC.

Invariant: a day (llm_call_daily) or month (tenant_api_usage_monthly) is rolled up exactly once, in
one statement, from its COMPLETE raw rows, before the first raw row of it is deleted:
  - the cutoff passed in is a UTC midnight (runner.cutoff), so every day older than it is whole;
  - for months, the statement covers whole months up to the end of the cutoff's month, which is
    closed long ago (window 90 days > a month);
  - a day/month that already has any rollup row is skipped (NOT EXISTS), because its raw rows may
    already be partly deleted and recomputing would undercount. ON CONFLICT DO NOTHING is only a
    second guard.
Raw rows of a closed day/month never change afterwards (created_at / called_at default now()).

AA-1209 (S308, C4.3 W50 finding 2): the retention job is not the only writer of llm_call_daily any more. The scheduled
``ai_usage_rollup`` run also rolls every CLOSED UTC day (``roll_closed_days``) once it ended ``CLOSED_DAY_GRACE`` ago,
under the same invariant (one statement, complete raw rows, NOT EXISTS per day), so the cost readers that take "rolled
days from the rollup, other days from the raw ledger" (api/services/llm_cost_split.py and the older per-row readers)
read closed days from a few hundred rollup rows instead of the 330 MB ledger. Before, the rollup held only days the
retention job was about to delete (180 days old, still a DRY RUN on Dev), so every reader fell back to raw.

A rolled day is the authority for that day: once the retention job (or its S239 manual override) deletes raw rows of a
rolled day, the raw day is partial and the rollup keeps the whole day. That is why the W50 rollup check saw 17/09/2026
with 2,676 calls rolled and 2,476 raw: the S239 proof run rolled the whole day and then deleted its 200 oldest rows.
The only way a rolled day can be WRONG is rows arriving after its roll (a late insert, a re-priced cost): the
closed-day run re-checks the last ``RECHECK_DAYS`` rolled days and re-rolls a day whose raw rows are at least as many
as the rollup's and differ in a sum; a day with fewer raw rows than rolled ones lost raw rows and is never re-rolled.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

LLM_DAILY_INSERT_SQL = """
    INSERT INTO shared.llm_call_daily
        (day, app, tenant_id, stage, role, model, provider, account, is_shadow,
         calls, fallback_calls, tokens_in, tokens_out, cost_usd)
    SELECT (l.created_at AT TIME ZONE 'UTC')::date,
           coalesce(l.quality_signal ->> 'app', 'cis'),
           l.tenant_id, l.stage, l.role, l.model, l.provider, l.account,
           l.quality_signal @> '{"shadow": true}'::jsonb,
           count(*),
           count(*) FILTER (WHERE l.fallback_used),
           coalesce(sum(l.tokens_in), 0),
           coalesce(sum(l.tokens_out), 0),
           coalesce(sum(l.cost_usd), 0)
      FROM shared.llm_call_log l
     WHERE l.created_at < $1
       AND NOT EXISTS (SELECT 1 FROM shared.llm_call_daily d
                        WHERE d.day = (l.created_at AT TIME ZONE 'UTC')::date)
     GROUP BY 1, 2, 3, 4, 5, 6, 7, 8, 9
    ON CONFLICT ON CONSTRAINT llm_call_daily_key DO NOTHING
"""

# AA-1002 (S6, migration 312): the same rollup plus the cache split and the count of rows priced by estimate (a model
# no price source knew). Used only when both tables have the 312 columns (``_s6_columns_ready``), so the retention
# job keeps working before the migration is applied.
LLM_DAILY_INSERT_S6_SQL = """
    INSERT INTO shared.llm_call_daily
        (day, app, tenant_id, stage, role, model, provider, account, is_shadow,
         calls, fallback_calls, tokens_in, tokens_out, cost_usd,
         cache_read_tokens, cache_write_tokens, estimate_calls)
    SELECT (l.created_at AT TIME ZONE 'UTC')::date,
           coalesce(l.quality_signal ->> 'app', 'cis'),
           l.tenant_id, l.stage, l.role, l.model, l.provider, l.account,
           l.quality_signal @> '{"shadow": true}'::jsonb,
           count(*),
           count(*) FILTER (WHERE l.fallback_used),
           coalesce(sum(l.tokens_in), 0),
           coalesce(sum(l.tokens_out), 0),
           coalesce(sum(l.cost_usd), 0),
           coalesce(sum(l.cache_read_tokens), 0),
           coalesce(sum(l.cache_write_tokens), 0),
           count(*) FILTER (WHERE l.pricing_mode LIKE 'estimate%')
      FROM shared.llm_call_log l
     WHERE l.created_at < $1
       AND NOT EXISTS (SELECT 1 FROM shared.llm_call_daily d
                        WHERE d.day = (l.created_at AT TIME ZONE 'UTC')::date)
     GROUP BY 1, 2, 3, 4, 5, 6, 7, 8, 9
    ON CONFLICT ON CONSTRAINT llm_call_daily_key DO NOTHING
"""

# AA-804 (ledger v2, migration 319): the S6 rollup with app and is_shadow read from their real columns first (rows
# before 319 and TripPlanner's keep them in quality_signal: coalesce, no backfill), plus the outcome counts and the
# latency sum / count. calls stays every row of the group (refused / error attempts included, at 0 USD). Used only
# when both tables have the 319 columns (``_v2_columns_ready``).
LLM_DAILY_INSERT_V2_SQL = """
    INSERT INTO shared.llm_call_daily
        (day, app, tenant_id, stage, role, model, provider, account, is_shadow,
         calls, fallback_calls, tokens_in, tokens_out, cost_usd,
         cache_read_tokens, cache_write_tokens, estimate_calls,
         refused_calls, error_calls, latency_ms_sum, latency_ms_count)
    SELECT (l.created_at AT TIME ZONE 'UTC')::date,
           coalesce(l.app, l.quality_signal ->> 'app', 'cis'),
           l.tenant_id, l.stage, l.role, l.model, l.provider, l.account,
           coalesce(l.is_shadow, l.quality_signal @> '{"shadow": true}'::jsonb),
           count(*),
           count(*) FILTER (WHERE l.fallback_used),
           coalesce(sum(l.tokens_in), 0),
           coalesce(sum(l.tokens_out), 0),
           coalesce(sum(l.cost_usd), 0),
           coalesce(sum(l.cache_read_tokens), 0),
           coalesce(sum(l.cache_write_tokens), 0),
           count(*) FILTER (WHERE l.pricing_mode LIKE 'estimate%'),
           count(*) FILTER (WHERE l.status = 'refused'),
           count(*) FILTER (WHERE l.status = 'error'),
           coalesce(sum(l.latency_ms), 0),
           count(l.latency_ms)
      FROM shared.llm_call_log l
     WHERE l.created_at < $1
       AND NOT EXISTS (SELECT 1 FROM shared.llm_call_daily d
                        WHERE d.day = (l.created_at AT TIME ZONE 'UTC')::date)
     GROUP BY 1, 2, 3, 4, 5, 6, 7, 8, 9
    ON CONFLICT ON CONSTRAINT llm_call_daily_key DO NOTHING
"""

# ── AA-1209 (S308, CIS 527): the External Spend tree's counts ──────────────────────────────────────────────────
# The tree (api/routers/admin_llm_ops.py) shows per branch an ok-rate (ok / ok-eligible over the quality_signal keys of
# shared/llm_client/call_log.OK_RATE_KEYS), average atoms and output length, the truncated count and the last call. The
# rollup keeps them as additive counts and sums (an average is sum / count), so a reader adds rolled days and raw rows.
# These fragments are the one definition: the V3 writer below and the tree's raw branch (api/services/llm_usage_tree.py)
# use the same text.
TREE_OK_SQL = """(
            (l.quality_signal->>'passed') = 'true'
            OR (l.quality_signal->>'landed_in_clamp') = 'true'
            OR (l.quality_signal->>'meta_landed_in_band') = 'true'
            OR (l.quality_signal->>'required_markers_present') = 'true'
            OR (l.quality_signal->>'produced_statement') = 'true'
            OR (l.quality_signal->>'json_parsed') = 'true'
            OR (l.quality_signal->>'output_parsed') = 'true'
            OR (l.quality_signal->>'status') = 'pass')"""
TREE_OK_ELIGIBLE_SQL = """(
            l.quality_signal ? 'passed' OR l.quality_signal ? 'landed_in_clamp'
            OR l.quality_signal ? 'meta_landed_in_band' OR l.quality_signal ? 'required_markers_present'
            OR l.quality_signal ? 'produced_statement' OR l.quality_signal ? 'json_parsed'
            OR l.quality_signal ? 'output_parsed' OR l.quality_signal ? 'status')"""
# A numeric quality_signal value, NULL for anything else: the old tree cast without a guard, so one malformed value
# failed the whole page; in a rollup write it would fail every day's roll (and the retention job behind it).
_NUMERIC_RE = r"'^\s*[-+]?([0-9]+(\.[0-9]*)?|\.[0-9]+)([eE][-+]?[0-9]+)?\s*$'"


def tree_number_sql(key: str) -> str:
    """SQL for quality_signal ->> key as numeric when it is a plain number, else NULL (key: a fixed identifier)."""
    if not key.replace("_", "").isalnum():
        raise ValueError(f"not a quality_signal key: {key!r}")
    return (f"(CASE WHEN (l.quality_signal ->> '{key}') ~ {_NUMERIC_RE} "
            f"THEN (l.quality_signal ->> '{key}')::numeric END)")


TREE_COLUMNS = ("ok_calls", "ok_eligible_calls", "truncated_calls", "atoms_extracted_sum", "atoms_extracted_count",
                "output_len_chars_sum", "output_len_chars_count", "last_call_at")


def _v3_insert(where: str) -> str:
    atoms, out_len = tree_number_sql("atoms_extracted"), tree_number_sql("output_len_chars")
    return f"""
    INSERT INTO shared.llm_call_daily
        (day, app, tenant_id, stage, role, model, provider, account, is_shadow,
         calls, fallback_calls, tokens_in, tokens_out, cost_usd,
         cache_read_tokens, cache_write_tokens, estimate_calls,
         refused_calls, error_calls, latency_ms_sum, latency_ms_count,
         {", ".join(TREE_COLUMNS)})
    SELECT (l.created_at AT TIME ZONE 'UTC')::date,
           coalesce(l.app, l.quality_signal ->> 'app', 'cis'),
           l.tenant_id, l.stage, l.role, l.model, l.provider, l.account,
           coalesce(l.is_shadow, l.quality_signal @> '{{"shadow": true}}'::jsonb),
           count(*),
           count(*) FILTER (WHERE l.fallback_used),
           coalesce(sum(l.tokens_in), 0),
           coalesce(sum(l.tokens_out), 0),
           coalesce(sum(l.cost_usd), 0),
           coalesce(sum(l.cache_read_tokens), 0),
           coalesce(sum(l.cache_write_tokens), 0),
           count(*) FILTER (WHERE l.pricing_mode LIKE 'estimate%'),
           count(*) FILTER (WHERE l.status = 'refused'),
           count(*) FILTER (WHERE l.status = 'error'),
           coalesce(sum(l.latency_ms), 0),
           count(l.latency_ms),
           count(*) FILTER (WHERE {TREE_OK_SQL}),
           count(*) FILTER (WHERE {TREE_OK_ELIGIBLE_SQL}),
           count(*) FILTER (WHERE l.stop_reason = 'max_tokens'),
           coalesce(sum({atoms}), 0),
           count({atoms}),
           coalesce(sum({out_len}), 0),
           count({out_len}),
           max(l.created_at)
      FROM shared.llm_call_log l
     WHERE {where}
       AND NOT EXISTS (SELECT 1 FROM shared.llm_call_daily d
                        WHERE d.day = (l.created_at AT TIME ZONE 'UTC')::date)
     GROUP BY 1, 2, 3, 4, 5, 6, 7, 8, 9
    ON CONFLICT ON CONSTRAINT llm_call_daily_key DO NOTHING
"""


# The retention write ($1 = cutoff): every not-yet-rolled day below the cutoff, as V2 plus the tree's columns.
LLM_DAILY_INSERT_V3_SQL = _v3_insert("l.created_at < $1")
# The closed-day roll ($1 = cutoff): the same, bounded below by the day after the newest rolled day, so a run that
# has nothing new is an empty index range on llm_call_log_created_id_idx, not a scan of the whole ledger with a per-row
# NOT EXISTS. On an empty rollup ('-infinity') the first run rolls every closed day of the raw window once. Days below
# the newest rolled day are never revisited: every earlier write covered every day below its cutoff.
LLM_DAILY_CLOSED_DAYS_SQL = _v3_insert(
    "l.created_at < $1\n"
    "       AND l.created_at >= coalesce((SELECT (max(r.day) + 1)::timestamp AT TIME ZONE 'UTC'\n"
    "                                       FROM shared.llm_call_daily r), '-infinity'::timestamptz)")
# One day again ($1, $2 = its UTC midnights), after its rollup rows were deleted in the same transaction.
LLM_DAILY_DAY_SQL = _v3_insert("l.created_at >= $1 AND l.created_at < $2")
LLM_DAILY_DELETE_DAY_SQL = "DELETE FROM shared.llm_call_daily WHERE day = $1"

TREE_COLUMNS_SQL = """
    SELECT count(*) FROM information_schema.columns
     WHERE table_schema = 'shared' AND table_name = 'llm_call_daily' AND column_name = ANY($1::text[])
"""


async def _tree_columns_ready(conn) -> bool:
    return int(await conn.fetchval(TREE_COLUMNS_SQL, list(TREE_COLUMNS)) or 0) == len(TREE_COLUMNS)


V2_COLUMNS_SQL = """
    SELECT count(*) FROM information_schema.columns
     WHERE table_schema = 'shared'
       AND ((table_name = 'llm_call_log' AND column_name IN ('app', 'is_shadow', 'status', 'latency_ms'))
         OR (table_name = 'llm_call_daily'
             AND column_name IN ('refused_calls', 'error_calls', 'latency_ms_sum', 'latency_ms_count')))
"""


async def _v2_columns_ready(conn) -> bool:
    return int(await conn.fetchval(V2_COLUMNS_SQL) or 0) == 8


S6_COLUMNS_SQL = """
    SELECT count(*) FROM information_schema.columns
     WHERE table_schema = 'shared'
       AND ((table_name = 'llm_call_log' AND column_name IN ('cache_read_tokens', 'cache_write_tokens', 'pricing_mode'))
         OR (table_name = 'llm_call_daily'
             AND column_name IN ('cache_read_tokens', 'cache_write_tokens', 'estimate_calls')))
"""


async def _s6_columns_ready(conn) -> bool:
    return int(await conn.fetchval(S6_COLUMNS_SQL) or 0) == 6


LLM_DAILY_PENDING_SQL = """
    SELECT count(DISTINCT (l.created_at AT TIME ZONE 'UTC')::date)
      FROM shared.llm_call_log l
     WHERE l.created_at < $1
       AND NOT EXISTS (SELECT 1 FROM shared.llm_call_daily d
                        WHERE d.day = (l.created_at AT TIME ZONE 'UTC')::date)
"""

# $1 = cutoff; months are rolled whole, up to the end (exclusive) of the cutoff's UTC month.
_MONTH_END = "((date_trunc('month', $1::timestamptz AT TIME ZONE 'UTC') + interval '1 month') AT TIME ZONE 'UTC')"

TENANT_USAGE_MONTHLY_INSERT_SQL = f"""
    INSERT INTO shared.tenant_api_usage_monthly
        (month, tenant_id, actor_type, calls, ok_calls, rate_limited_calls, server_error_calls,
         response_ms_sum, response_ms_count)
    SELECT date_trunc('month', u.called_at AT TIME ZONE 'UTC')::date,
           u.tenant_id, u.actor_type,
           count(*),
           count(*) FILTER (WHERE u.status_code < 400),
           count(*) FILTER (WHERE u.status_code = 429),
           count(*) FILTER (WHERE u.status_code >= 500),
           coalesce(sum(u.response_ms), 0),
           count(u.response_ms)
      FROM shared.tenant_api_usage u
     WHERE u.called_at < {_MONTH_END}
       AND {_MONTH_END} <= now()
       AND NOT EXISTS (SELECT 1 FROM shared.tenant_api_usage_monthly m
                        WHERE m.month = date_trunc('month', u.called_at AT TIME ZONE 'UTC')::date)
     GROUP BY 1, 2, 3
    ON CONFLICT ON CONSTRAINT tenant_api_usage_monthly_key DO NOTHING
"""

TENANT_USAGE_MONTHLY_PENDING_SQL = f"""
    SELECT count(DISTINCT date_trunc('month', u.called_at AT TIME ZONE 'UTC'))
      FROM shared.tenant_api_usage u
     WHERE u.called_at < {_MONTH_END}
       AND NOT EXISTS (SELECT 1 FROM shared.tenant_api_usage_monthly m
                        WHERE m.month = date_trunc('month', u.called_at AT TIME ZONE 'UTC')::date)
"""

_SQL = {
    "llm_call_daily": (LLM_DAILY_INSERT_SQL, LLM_DAILY_PENDING_SQL),
    "tenant_api_usage_monthly": (TENANT_USAGE_MONTHLY_INSERT_SQL, TENANT_USAGE_MONTHLY_PENDING_SQL),
}


async def pending(conn, rollup: str, cutoff) -> int:
    """Days / months that a live run would roll up first (reported by a DRY RUN)."""
    return int(await conn.fetchval(_SQL[rollup][1], cutoff) or 0)


async def write(conn, rollup: str, cutoff) -> int:
    """Writes the rollup rows for every not-yet-rolled day / month older than the cutoff, in one
    statement (one transaction). Returns the number of rollup rows inserted."""
    async with conn.transaction():
        await conn.execute("SET LOCAL statement_timeout = '300s'")
        sql = _SQL[rollup][0]
        if rollup == "llm_call_daily":
            # AA-1209: one writer of llm_call_daily at a time (this one and the closed-day roll).
            await conn.execute(LLM_DAILY_LOCK_SQL)
        if rollup == "llm_call_daily" and await _tree_columns_ready(conn) and await _v2_columns_ready(conn):
            sql = LLM_DAILY_INSERT_V3_SQL
        elif rollup == "llm_call_daily" and await _v2_columns_ready(conn):
            sql = LLM_DAILY_INSERT_V2_SQL
        elif rollup == "llm_call_daily" and await _s6_columns_ready(conn):
            sql = LLM_DAILY_INSERT_S6_SQL
        status = await conn.execute(sql, cutoff)
    return int(status.split()[-1])


# ── AA-1209 (S308): closed days rolled soon after they end, recent days re-checked ─────────────────────────────────

# A UTC day is rolled once it ended this long ago. Same late-row margin as the hourly usage rollup, which re-rolls its
# last 6 hours (services/jobs/ai_usage_rollup_job.LATE_HOURS): created_at is the inserting transaction's start and no
# ledger transaction runs anywhere near that long. The safety margin of the invariant, not a policy value.
CLOSED_DAY_GRACE = timedelta(hours=6)  # technical-constant: rollup invariant margin, = ai_usage_rollup_job.LATE_HOURS
# The closed-day roll compares this many newest closed days with their raw rows on every run and re-rolls a day that
# gained rows or changed a sum after its roll. Far inside every window that deletes raw rows (the retention setting's
# minimum is 30 days, the S239 manual override's floor 21 days), so a re-checked day always has all its raw rows; a
# unit test keeps it below both.
RECHECK_DAYS = 3  # technical-constant: re-roll margin, must stay below every raw-row deletion window
# Serialises the two writers of llm_call_daily (the retention write and the closed-day roll) inside their transaction.
LLM_DAILY_LOCK_KEY = 1_209_000_527
LLM_DAILY_LOCK_SQL = f"SELECT pg_advisory_xact_lock({LLM_DAILY_LOCK_KEY})"

# $1, $2 = the first and the end (exclusive) day re-checked. Per rolled day: its rollup totals against its raw rows
# (one created_at index range per day). Returned: days whose raw rows are at least as many as the rolled calls but
# differ in a total (stale: re-roll), and days with fewer raw rows (raw rows were deleted: the rollup stays).
RECHECK_SQL = """
    WITH r AS (
        SELECT day, sum(calls) AS calls, sum(cost_usd) AS cost, sum(tokens_in) AS tin, sum(tokens_out) AS tout
          FROM shared.llm_call_daily
         WHERE day >= $1 AND day < $2
         GROUP BY day
    )
    SELECT r.day, x.calls >= r.calls AS stale
      FROM r CROSS JOIN LATERAL (
            SELECT count(*) AS calls, coalesce(sum(l.cost_usd), 0) AS cost,
                   coalesce(sum(l.tokens_in), 0) AS tin, coalesce(sum(l.tokens_out), 0) AS tout
              FROM shared.llm_call_log l
             WHERE l.created_at >= (r.day::timestamp AT TIME ZONE 'UTC')
               AND l.created_at < ((r.day + 1)::timestamp AT TIME ZONE 'UTC')) x
     WHERE (x.calls, x.cost, x.tin, x.tout) IS DISTINCT FROM (r.calls, r.cost, r.tin, r.tout)
     ORDER BY r.day
"""


def day_start(d: date) -> datetime:
    return datetime(d.year, d.month, d.day, tzinfo=timezone.utc)


def closed_day_cutoff(now: datetime) -> datetime:
    """The UTC midnight below which every day is closed and at least CLOSED_DAY_GRACE old. Pure."""
    t = (now - CLOSED_DAY_GRACE).astimezone(timezone.utc)
    return t.replace(hour=0, minute=0, second=0, microsecond=0)


async def roll_closed_days(pool, now: datetime | None = None) -> dict:
    """Roll every not-yet-rolled closed UTC day newer than the newest rolled day into shared.llm_call_daily, then
    re-check the last RECHECK_DAYS closed days and re-roll the stale ones, in one transaction. ``pool``: an asyncpg
    pool or connection. -> {"llm_daily_rows": n, "llm_daily_rerolled": [day, ...], "llm_daily_short_days": n}, or
    {"llm_daily_rows": 0, "llm_daily_skipped": reason} before CIS 319 / 527 are applied (a day rolled without the
    tree's columns would keep zero counts for good)."""
    cutoff = closed_day_cutoff(now or datetime.now(timezone.utc))
    acquire = getattr(pool, "acquire", None)
    if acquire is None:
        return await _roll_closed_days(pool, cutoff)
    async with acquire() as conn:
        return await _roll_closed_days(conn, cutoff)


async def _roll_closed_days(conn, cutoff: datetime) -> dict:
    async with conn.transaction():
        await conn.execute("SET LOCAL statement_timeout = '300s'")
        await conn.execute(LLM_DAILY_LOCK_SQL)
        if not (await _v2_columns_ready(conn) and await _tree_columns_ready(conn)):
            return {"llm_daily_rows": 0, "llm_daily_skipped": "CIS 319 / 527 columns missing"}
        status = await conn.execute(LLM_DAILY_CLOSED_DAYS_SQL, cutoff)
        rows = int(status.split()[-1])
        last = cutoff.date()
        checked = await conn.fetch(RECHECK_SQL, last - timedelta(days=RECHECK_DAYS), last)
        rerolled = []
        for r in checked:
            if not r["stale"]:
                continue
            await conn.execute(LLM_DAILY_DELETE_DAY_SQL, r["day"])
            status = await conn.execute(LLM_DAILY_DAY_SQL, day_start(r["day"]),
                                        day_start(r["day"] + timedelta(days=1)))
            rows += int(status.split()[-1])
            rerolled.append(r["day"].isoformat())
    return {"llm_daily_rows": rows, "llm_daily_rerolled": rerolled,
            "llm_daily_short_days": sum(1 for r in checked if not r["stale"])}
