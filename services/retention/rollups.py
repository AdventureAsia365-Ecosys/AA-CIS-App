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

S307 (AA-1209, C4.3 W50 finding 2): the retention job is not the only writer of llm_call_daily any more. The scheduled
``ai_usage_rollup`` run also rolls every CLOSED UTC day (``roll_closed_days``) once it is ``CLOSED_DAY_GRACE`` old,
under the same invariant (one statement, complete raw rows, NOT EXISTS per day), so the cost readers that split
"rolled days from the rollup, other days from the raw ledger" read closed days from a few hundred rollup rows instead of
the 330 MB ledger. Before S307 the rollup held only days the retention job was about to delete (180 days old, and that
kind is still in DRY RUN on Dev), so it was empty and every reader fell back to raw for every day.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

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
        if rollup == "llm_call_daily" and await _v2_columns_ready(conn):
            sql = LLM_DAILY_INSERT_V2_SQL
        elif rollup == "llm_call_daily" and await _s6_columns_ready(conn):
            sql = LLM_DAILY_INSERT_S6_SQL
        status = await conn.execute(sql, cutoff)
    return int(status.split()[-1])


# ── S307 (AA-1209): closed days rolled soon after they end ─────────────────────────────────────────────────────────

# A UTC day is rolled up only once it ended this long ago. Same late-row assumption as the hourly usage rollup, which
# re-rolls its last 6 hours (services/jobs/ai_usage_rollup_job.LATE_HOURS): a ledger row is visible within 6 hours of
# its created_at (created_at is the inserting transaction's start; no ledger transaction runs that long). Not a policy
# value (nothing to tune per tenant or plan): the safety margin of the rollup invariant, so a code constant.
CLOSED_DAY_GRACE = timedelta(hours=6)  # technical-constant: rollup invariant margin, = ai_usage_rollup_job.LATE_HOURS

# The V2 rollup bounded below by the day after the newest rolled day, so a run that has nothing new to roll is an empty
# index range on llm_call_log_created_id_idx, not a scan of the whole ledger with a per-row NOT EXISTS. The first run on
# an empty rollup (no newest day: '-infinity') rolls every closed day of the raw window once. Days below the newest
# rolled day are never revisited: every earlier write covered every day below its cutoff (a day with no raw rows has
# no rollup row and needs none), and a reader that finds a day without a rollup row reads that day raw anyway.
_V2_UPPER = "     WHERE l.created_at < $1\n"
_CLOSED_LOWER = ("       AND l.created_at >= coalesce((SELECT (max(r.day) + 1)::timestamp AT TIME ZONE 'UTC'\n"
                 "                                       FROM shared.llm_call_daily r), '-infinity'::timestamptz)\n")
LLM_DAILY_CLOSED_DAYS_SQL = LLM_DAILY_INSERT_V2_SQL.replace(_V2_UPPER, _V2_UPPER + _CLOSED_LOWER, 1)
# A whitespace edit of LLM_DAILY_INSERT_V2_SQL would make the replace a no-op: still correct, but every 15-minute run
# would scan the whole ledger with a per-row NOT EXISTS. Fail at import instead.
if _CLOSED_LOWER not in LLM_DAILY_CLOSED_DAYS_SQL:  # pragma: no cover — only reached after a bad edit
    raise RuntimeError("rollups: LLM_DAILY_CLOSED_DAYS_SQL lost its lower bound (LLM_DAILY_INSERT_V2_SQL changed)")


def closed_day_cutoff(now: datetime) -> datetime:
    """The UTC midnight below which every day is closed and at least CLOSED_DAY_GRACE old. Pure."""
    t = (now - CLOSED_DAY_GRACE).astimezone(timezone.utc)
    return t.replace(hour=0, minute=0, second=0, microsecond=0)


async def roll_closed_days(pool, now: datetime | None = None) -> int:
    """Roll every not-yet-rolled closed UTC day newer than the newest rolled day into shared.llm_call_daily, in one
    statement (one transaction). Returns the rollup rows inserted; 0 when the ledger v2 columns are missing (the
    retention job keeps its own fallbacks for those). ``pool``: an asyncpg pool or connection."""
    cutoff = closed_day_cutoff(now or datetime.now(timezone.utc))
    acquire = getattr(pool, "acquire", None)
    if acquire is None:
        return await _roll_closed_days(pool, cutoff)
    async with acquire() as conn:
        return await _roll_closed_days(conn, cutoff)


async def _roll_closed_days(conn, cutoff: datetime) -> int:
    async with conn.transaction():
        await conn.execute("SET LOCAL statement_timeout = '300s'")
        if not await _v2_columns_ready(conn):
            return 0
        status = await conn.execute(LLM_DAILY_CLOSED_DAYS_SQL, cutoff)
    return int(status.split()[-1])
