# AA-1209 (S307) — CIS admin cost reads: closed days from the daily rollup

Source: the weekly DB review C4.3 W50 (root `docs/audits/2026-12-07-S307-session/c43-w50/`, finding 2). The CIS admin
list and cost pages missed their C1.2 target for the first time: the External Spend tree (`_TREE_SQL`, mean 768 ms,
p95 about 1.5 s, 41 MB of temp per call) and the two Tenant 360 cost sums (new-call means 271 ms and 162 ms, about
19,900 buffers per call, together 91 % of `cis_app`'s disk reads in the week, about 50 GB). The review also asked to
bound the raw part of the Jev spend read (`shared/jev_credit.JEV_SPEND_SQL`). Epic AA-1209 ("act on what we measure").

## Decisions

- **The rollup has to be written before a reader can use it.** `shared.llm_call_daily` was written only by the
  retention job, for days it is about to delete (180 days old), and `retention_llm_call_log` is still in DRY RUN on
  Dev. The S286 ledger recheck found 0 rolled days; the 06/12 schema dump shows the table at 48 kB. So "closed days
  from the rollup" alone changes nothing: every day falls back to raw. This change adds a second writer,
  `services/retention/rollups.roll_closed_days`, that rolls each closed UTC day soon after it ends, with the same
  statement and invariant as the retention rollup (one statement, complete raw rows, NOT EXISTS per day, ON CONFLICT
  DO NOTHING). The retention job's own write then finds those days rolled and skips them (`pending == 0`), and its
  delete guard still holds.
- **Where the writer runs:** the scheduled `ai_usage_rollup` run (every 15 minutes, queued by the api ops sampler), after
  its hourly roll, in `schedule` mode only. No new job kind, no new schedule. A failure is logged and reported as
  `llm_daily_error` in the job result; it never fails the hourly run, because the rollup is only a read accelerator
  (every reader reads a day without rollup rows from the raw ledger). `AI_USAGE_ROLLUP=off` stops it too.
- **Bounded writes.** The writer's statement is `LLM_DAILY_INSERT_V2_SQL` plus `created_at >= (newest rolled day + 1)`
  (or `-infinity` on an empty rollup). A run with nothing new is an empty index range (0.15 ms on a 541k-row stand-in);
  the first run rolls every closed day of the raw window once (55k rollup rows from 541k ledger rows in 1.2 s on the
  stand-in; one transaction, statement timeout 300 s like the retention write).
- **Grace: `CLOSED_DAY_GRACE` = 6 hours, a code constant** (`# technical-constant`). Day D is rolled from D+1 06:00 UTC.
  It is the safety margin of the rollup invariant, not a policy value: the same late-row assumption the hourly rollup
  already makes (`ai_usage_rollup_job.LATE_HOURS` = 6). `created_at` is the inserting transaction's start; no ledger
  insert sits in a transaction anywhere near 6 hours (the W50 probe: 0 transactions over 60 s).
- **Readers split per UTC day, never per row.** Tenant 360 total and window sums and the Jev spend list the UTC days they
  cover (`generate_series` in 24-hour steps), test each day once for a rollup row, read rolled days from
  `shared.llm_call_daily` and every other day through one index range per day (a `LATERAL` sum, so the planner cannot
  swap it for a scan of every row of the tenant). The window's partial first and last days are always read raw, so
  a window that starts at "now minus 30 days" keeps its exact edge. A closed day without a rollup row is read raw
  (tested: a hole below the newest rolled day).
- **External Spend tree: no rollup (yet).** The tree shows quality counts, averages of `quality_signal` numbers, the
  truncated count and the last call time per branch; `shared.llm_call_daily` has none of them, and the lane's brief
  allows no migration except for an index. What this change does instead: one narrow row per call (its
  `quality_signal` read once, `OFFSET 0` so it is not flattened back), then the GROUP BY, then the tenant label. The
  sort under the aggregate no longer carries `quality_signal` (temp 7,200 → 2,100 blocks on the stand-in) and the scan
  becomes a `created_at` index range (28,500 → 9,200 buffers). It is a separate commit because the `OFFSET 0` also
  stops the parallel scan: on the stand-in (fast CPU, warm cache) it is slower (168 → 241 ms); on Dev, where the old
  statement reads about 10,000 blocks from disk per call, the measurement decides whether it ships.
- **No migration, no new index.** The rollup's existing `llm_call_daily_key` (leading `day`) and
  `llm_call_daily_tenant_day_idx (tenant_id, day)` serve every read; the raw days use
  `idx_llm_call_log_tenant_created`, `llm_call_log_created_id_idx` and the partial `llm_call_log_typesafe_created_idx`.
  CIS 528 (reserved) stays unused.

## Changed

- `services/retention/rollups.py`: `CLOSED_DAY_GRACE`, `LLM_DAILY_CLOSED_DAYS_SQL`, `closed_day_cutoff()`,
  `roll_closed_days()`.
- `services/jobs/ai_usage_rollup_job.py`: `schedule` mode calls `roll_closed_days` and adds `llm_daily_rows`
  (and `llm_daily_error` on a failure) to the result.
- `api/services/tenant360_lists.py`: `TENANT_COST_TOTAL_SQL`, `TENANT_COST_WINDOW_SQL` (same parameters, same callers in
  `api/routers/admin.py`).
- `shared/jev_credit.py`: `JEV_SPEND_SQL` (same parameter; `api/routers/admin_decisions.py` shares it).
- `api/services/llm_usage_tree.py` (new; `TREE_SQL`, moved out of `api/routers/admin_llm_ops.py` for the code-health file
  size ratchet, the router keeps `_TREE_SQL` as an alias): same parameters, same columns, same ORDER BY; separate commit.
- Tests: `tests/integration/test_aa1209_cost_rollup_reads_db.py` (new: parity of every new statement with the one it
  replaces, verbatim, under UTC, Asia/Ho_Chi_Minh and America/New_York across the 14/03/2021 DST change; rows on the
  first and last microsecond of UTC days; windows starting and ending inside days and at midnight; a closed day with no
  rollup row; today raw; rolled days after their raw rows are deleted; the writer's grace, idempotence and lower bound;
  plans), `tests/unit/test_aa1209_cost_rollup_reads.py` (new: the writer statement, the cutoff, the job hook),
  updated SQL-shape pins in `tests/unit/test_aa702_admin_audit_fixes.py` and `tests/unit/test_s299_jev_spend_ops_sample.py`.
- `docs/context/cost-and-jobs.md`: the rollup's two writers and the readers' split.

## Tradeoffs

- **A second writer of the rollup vs. a new table.** A dedicated "reporting rollup" would keep `llm_call_daily`'s
  meaning ("days whose raw rows may be gone") but needs a migration and doubles the invariant. Writing the same rows
  earlier keeps one rollup; every existing reader (platform cost, cost statement, cost ops, B2B and money reports,
  anomaly breaker, Jev spend) already reads "rolled day from the rollup, other day raw" per day, so they all get the
  same totals, faster. `cost_incidents` reads the rollup only when the raw rows were pruned; erasure merges a tenant's
  rollup rows into the NULL-tenant rows, which also covers the early rows.
- **Today stays raw.** The partial day is read from the ledger, so Tenant 360 and the Jev estimate stay live to the
  second; the cost is one or two days of raw rows (yesterday until 06:00 UTC).
- **Correlated LATERAL per day vs. a single range.** One index range per unrolled day costs a few hundred microseconds
  per day while the rollup is empty (the first 15 minutes after deploy, or if the schedule is off), then one or two
  ranges a day. Measured on the 541k-row stand-in (jit off, as on Dev): Tenant 360 internal total 84 → 7 ms
  (53,000 → 3,800 buffers), window 29 → 6 ms, Jev spend 7 → 2.5 ms; with an empty rollup the internal total costs more
  than before (per-day ranges instead of one scan), which is why the writer ships with the readers.
- **JIT.** The new Tenant 360 statements have high estimated costs (day lists are estimated at 1,000 rows), so with
  `jit = on` they would compile (230 ms locally). The Dev server runs with `jit = off` (S247 probe env line:
  `server=15.17 jit=off jit_above_cost=100000`), so no `SET LOCAL jit` is added; the measurement script prints the
  server's `jit` so a changed parameter group shows up.

## Should know

- **Exact equality holds while the raw rows of a rolled day exist** (the rollup row is their numeric sum). After
  `retention_llm_call_log` goes live and deletes old days, the all-time total and the Jev spend keep those days (the
  old statements lost them). A window edge inside a deleted day can only count the raw rows left, as before; the
  Tenant 360 window is 30 days, far inside the 180-day raw window.
- **Anything that changes a closed day's raw rows must change its rollup row too.** Today nothing updates
  `llm_call_log` costs after insert (checked: no `UPDATE shared.llm_call_log` in code; erasure updates both). A future
  re-pricing or backfill of `cost_usd` on old rows must delete and re-roll those days in `llm_call_daily`.
- **A late row into a day already rolled is not counted by the readers** (the day is read from the rollup). The 6-hour
  grace makes that impossible for normal inserts; a script that inserts ledger rows with an explicit old `created_at`
  would break the invariant (none exists).
- After deploy, the first scheduled `ai_usage_rollup` run (within 15 minutes) writes every closed day; check its result
  (`llm_daily_rows` > 0, no `llm_daily_error`) and `SELECT min(day), max(day), count(*) FROM shared.llm_call_daily`.
- The retention DRY RUN of `retention_llm_call_log` will report `rollup_pending` 0 from then on (the days are already
  rolled); that is expected.
