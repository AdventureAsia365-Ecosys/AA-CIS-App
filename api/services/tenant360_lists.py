"""AA-1127 (C1, S283 UI audit) — Tenant 360's Tours and Pipeline lists (GET /admin/tenants/{id}/details).

The Tours tab read "Tours (25)" (the page length) while the header said 892, with no pager; "Pipeline (20)" was the
query's LIMIT, not a count. The tenant branch now pages its versions on the server (page / page_size, like the internal
catalog), lists every version the total counts (LEFT JOIN), and the summary carries the runs window the UI labels
"latest N".
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from api.services import llm_cost_split as split

# How many of the newest pipeline runs Tenant 360 lists (a display window, not a count).
PIPELINE_RUNS_SHOWN = 20

# $1 tenant, $2 page size, $3 offset; newest first, the same rows `SELECT COUNT(*) ... WHERE tenant_id = $1` counts.
TENANT_VERSIONS_PAGE_SQL = """
    SELECT ttv.id, NULL::uuid AS tour_id, pt.aa_name, rt.country,
           ttv.quality_score, ttv.version_number, ttv.status,
           'active'::text AS master_status, ttv.created_at
    FROM gold_aa_internal.tenant_tour_versions ttv
    LEFT JOIN gold_aa_internal.published_tours pt ON pt.id = ttv.published_tour_id
    LEFT JOIN silver_aa_internal.raw_tours rt ON rt.tour_id = pt.tour_id
    WHERE ttv.tenant_id = $1
    ORDER BY ttv.created_at DESC, ttv.id
    LIMIT $2 OFFSET $3
"""


# AA-702 / AA-718: a tenant's real LLM spend from shared.llm_call_log (same source as External Spend), all time and in
# the rolling 30-day window [$3, $4). Internal work is logged both as NULL and as the aa_internal UUID, so the internal
# tenant ($2 true) also counts the rows without a tenant. AA-838 (S291, C4.3 W48 finding 3): two disjoint branches
# (tenant_id = $1 / tenant_id IS NULL, the second skipped unless $2) instead of `tenant_id = $1 OR ($2 AND tenant_id IS
# NULL)`, whose OR kept the (tenant_id, created_at) index out and scanned the ledger (~13,000 blocks a call). Same
# rows, same sum (a NULL-tenant row never equals $1).
TENANT_COST_TOTAL_SQL = """
    SELECT COALESCE(SUM(c.usd), 0) FROM (
        SELECT SUM(cost_usd) AS usd FROM shared.llm_call_log WHERE tenant_id = $1
        UNION ALL
        SELECT SUM(cost_usd) FROM shared.llm_call_log WHERE $2 AND tenant_id IS NULL
    ) c
"""
TENANT_COST_WINDOW_SQL = """
    SELECT COALESCE(SUM(c.usd), 0) FROM (
        SELECT SUM(cost_usd) AS usd FROM shared.llm_call_log
         WHERE tenant_id = $1 AND created_at >= $3 AND created_at < $4
        UNION ALL
        SELECT SUM(cost_usd) FROM shared.llm_call_log
         WHERE $2 AND tenant_id IS NULL AND created_at >= $3 AND created_at < $4
    ) c
"""


# AA-1209 (S308, C4.3 W50 finding 2): the two sums above read most of the ledger for the internal tenant on every call
# (its NULL branch: ~19,900 buffers, ~8,800 from disk, 91 % of cis_app's disk reads in W50). ``tenant_cost`` now reads
# the UTC days rolled into shared.llm_call_daily (the closed-day roll, services/retention/rollups.roll_closed_days) from
# the rollup (a tenant's day is a handful of rows, index llm_call_daily_tenant_day_idx), and only the rest from the
# ledger (api/services/llm_cost_split.py). With nothing rolled it runs the two statements above, verbatim, so an empty
# rollup costs what it always did. $1 tenant, $2 internal; then the split's parameters. Each raw range is a LATERAL
# aggregate, run once per range as an index range: a plain JOIN of the ranges onto the ledger let the planner pick a
# parallel seq scan of every row with the ranges as a join filter (S308 local bench: 22,800 buffers, not 300).
_TENANT_ROLLED = """
        SELECT SUM(d.cost_usd) AS usd FROM shared.llm_call_daily d
         WHERE d.tenant_id = $1 AND d.day >= {rf} AND d.day <= {rt}
        UNION ALL
        SELECT SUM(d.cost_usd) FROM shared.llm_call_daily d
         WHERE $2 AND d.tenant_id IS NULL AND d.day >= {rf} AND d.day <= {rt}
        UNION ALL
        SELECT x.usd FROM unnest({lo}::timestamptz[], {hi}::timestamptz[]) g(lo, hi)
         CROSS JOIN LATERAL (SELECT SUM(l.cost_usd) AS usd FROM shared.llm_call_log l
                              WHERE l.tenant_id = $1 AND l.created_at >= g.lo AND l.created_at < g.hi) x
        UNION ALL
        SELECT x.usd FROM unnest({lo}::timestamptz[], {hi}::timestamptz[]) g(lo, hi)
         CROSS JOIN LATERAL (SELECT SUM(l.cost_usd) AS usd FROM shared.llm_call_log l
                              WHERE l.tenant_id IS NULL AND l.created_at >= g.lo AND l.created_at < g.hi) x
         WHERE $2"""
_TENANT_SCAN = """
        UNION ALL
        SELECT SUM(l.cost_usd) FROM shared.llm_call_log l
         WHERE l.tenant_id = $1 AND l.created_at >= {s} AND l.created_at < {u}
           AND NOT (l.created_at >= {a} AND l.created_at < {b})
        UNION ALL
        SELECT SUM(l.cost_usd) FROM shared.llm_call_log l
         WHERE $2 AND l.tenant_id IS NULL AND l.created_at >= {s} AND l.created_at < {u}
           AND NOT (l.created_at >= {a} AND l.created_at < {b})"""
TENANT_COST_SPLIT_SQL = ("SELECT COALESCE(SUM(c.usd), 0) FROM (" + _TENANT_ROLLED + "\n    ) c").format(
    **split.placeholders(3, scan=False))
TENANT_COST_SPLIT_SCAN_SQL = ("SELECT COALESCE(SUM(c.usd), 0) FROM (" + _TENANT_ROLLED + _TENANT_SCAN
                              + "\n    ) c").format(**split.placeholders(3, scan=True))


async def tenant_cost_between(conn, tenant_id, is_internal: bool, since: Optional[datetime],
                              until: Optional[datetime]):
    """The tenant's LLM spend over [since, until) (None, None = all time) inside the caller's snapshot."""
    p = await split.load(conn, since, until)
    if p is None:
        if since is None and until is None:
            return await conn.fetchval(TENANT_COST_TOTAL_SQL, tenant_id, is_internal)
        return await conn.fetchval(TENANT_COST_WINDOW_SQL, tenant_id, is_internal,
                                   since or split.MIN_TS, until or split.MAX_TS)
    if p.scan:
        return await conn.fetchval(TENANT_COST_SPLIT_SCAN_SQL, tenant_id, is_internal, *p.scan_args())
    return await conn.fetchval(TENANT_COST_SPLIT_SQL, tenant_id, is_internal, *p.range_args())


async def tenant_cost(conn, tenant_id, is_internal: bool, since: datetime, until: datetime) -> tuple:
    """(all-time, [since, until)) LLM spend of the tenant, both from one snapshot (GET /admin/tenants/{id}/details)."""
    async with split.snapshot(conn):
        total = await tenant_cost_between(conn, tenant_id, is_internal, None, None)
        window = await tenant_cost_between(conn, tenant_id, is_internal, since, until)
    return total, window
