"""AA-1127 (C1, S283 UI audit) — Tenant 360's Tours and Pipeline lists (GET /admin/tenants/{id}/details).

The Tours tab read "Tours (25)" (the page length) while the header said 892, with no pager; "Pipeline (20)" was the
query's LIMIT, not a count. The tenant branch now pages its versions on the server (page / page_size, like the internal
catalog), lists every version the total counts (LEFT JOIN), and the summary carries the runs window the UI labels
"latest N".
"""
from __future__ import annotations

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
#
# AA-1209 (S307, C4.3 W50 finding 2): the two sums read about the whole ledger heap on every call for the internal
# tenant (its NULL branch is most of the ledger: ~19,900 buffers, ~8,800 from disk, 91 % of cis_app's disk reads in
# W50). Now, per UTC day: a day with a row in shared.llm_call_daily (written by the scheduled closed-day roll,
# services/retention/rollups.roll_closed_days, and by the retention job) is read from the rollup, where a tenant's day
# is a handful of rows (index llm_call_daily_tenant_day_idx); every other day (today, yesterday until the roll, any
# closed day the roll has not written) is read from the raw ledger, one (tenant_id, created_at) index range per day
# (a LATERAL sum per day, so the planner cannot trade it for a scan of all the tenant's rows), never with a per-row
# NOT EXISTS. The rollup is the exact numeric sum of a day's complete raw rows (rollups.py
# invariant), so the totals equal the raw-only sums while the raw rows are there, and stay right once
# retention_llm_call_log deletes them (the raw-only sums then lost those days). Days are UTC, whatever the session
# time zone. The day list is a small generate_series between the ledger's first and last created_at (index endpoints
# of llm_call_log_created_id_idx), so the per-day joins stay nested-loop index lookups. Steps are '24 hours', not
# '1 day': timestamptz + '1 day' keeps the session time zone's wall clock across a DST change.

# The all-time sum: every rolled day of the tenant, plus the raw rows of every unrolled day of the ledger.
TENANT_COST_TOTAL_SQL = """
    WITH raw_days AS (
        SELECT g.d AS lo, g.d + interval '24 hours' AS hi
          FROM (SELECT min(created_at) AS first_at, max(created_at) AS last_at FROM shared.llm_call_log) b,
               generate_series(date_trunc('day', b.first_at, 'UTC'), b.last_at, interval '24 hours') g(d)
         WHERE NOT EXISTS (SELECT 1 FROM shared.llm_call_daily r WHERE r.day = (g.d AT TIME ZONE 'UTC')::date)
    )
    SELECT COALESCE(SUM(c.usd), 0) FROM (
        SELECT SUM(r.cost_usd) AS usd FROM shared.llm_call_daily r WHERE r.tenant_id = $1
        UNION ALL
        SELECT SUM(r.cost_usd) FROM shared.llm_call_daily r WHERE $2 AND r.tenant_id IS NULL
        UNION ALL
        SELECT SUM(s.usd) FROM raw_days d CROSS JOIN LATERAL (
            SELECT SUM(l.cost_usd) AS usd FROM shared.llm_call_log l
             WHERE l.tenant_id = $1 AND l.created_at >= d.lo AND l.created_at < d.hi) s
        UNION ALL
        SELECT SUM(s.usd) FROM raw_days d CROSS JOIN LATERAL (
            SELECT SUM(l.cost_usd) AS usd FROM shared.llm_call_log l
             WHERE l.tenant_id IS NULL AND l.created_at >= d.lo AND l.created_at < d.hi) s
         WHERE $2
    ) c
"""
# The window [$3, $4): a rolled day lying wholly inside the window from the rollup; the window's partial first and last
# days, and every unrolled day, from the raw rows inside the window.
TENANT_COST_WINDOW_SQL = """
    WITH days AS (
        SELECT (g.d AT TIME ZONE 'UTC')::date AS day,
               greatest(g.d, $3::timestamptz) AS lo, least(g.d + interval '24 hours', $4::timestamptz) AS hi,
               g.d >= $3::timestamptz AND g.d + interval '24 hours' <= $4::timestamptz
                   AND EXISTS (SELECT 1 FROM shared.llm_call_daily r WHERE r.day = (g.d AT TIME ZONE 'UTC')::date)
                   AS rolled
          FROM generate_series(date_trunc('day', $3::timestamptz, 'UTC'), $4::timestamptz, interval '24 hours') g(d)
         WHERE g.d < $4::timestamptz
    )
    SELECT COALESCE(SUM(c.usd), 0) FROM (
        SELECT SUM(r.cost_usd) AS usd FROM days d
          JOIN shared.llm_call_daily r ON r.day = d.day AND r.tenant_id = $1
         WHERE d.rolled
        UNION ALL
        SELECT SUM(r.cost_usd) FROM days d
          JOIN shared.llm_call_daily r ON r.day = d.day AND r.tenant_id IS NULL
         WHERE $2 AND d.rolled
        UNION ALL
        SELECT SUM(s.usd) FROM days d CROSS JOIN LATERAL (
            SELECT SUM(l.cost_usd) AS usd FROM shared.llm_call_log l
             WHERE l.tenant_id = $1 AND l.created_at >= d.lo AND l.created_at < d.hi) s
         WHERE NOT d.rolled
        UNION ALL
        SELECT SUM(s.usd) FROM days d CROSS JOIN LATERAL (
            SELECT SUM(l.cost_usd) AS usd FROM shared.llm_call_log l
             WHERE l.tenant_id IS NULL AND l.created_at >= d.lo AND l.created_at < d.hi) s
         WHERE $2 AND NOT d.rolled
    ) c
"""
