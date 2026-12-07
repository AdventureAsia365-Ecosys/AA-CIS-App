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
- **External Spend tree: not in this PR.** The tree's narrow-rows rewrite was slower on the local stand-in (its
  `OFFSET 0` turns off the parallel scan), and the CIS merge queue squashes a PR into one commit, so it cannot ride
  here as a "separate commit". It moved to its own branch `s307/perf-cis-crm-bk-1b-spend-tree` (note
  `AA-1209-spend-tree-narrow-rows.md` there) and ships only if the Dev measurement shows it faster.
- **Erasure merge sums every additive column.** `services/erasure/inventory.MERGE_SQL['shared.llm_call_daily']` kept only
  calls, fallbacks, tokens and cost when it folded an erased tenant's rollup rows into the NULL-tenant rows, so the
  ledger v2 columns (cache tokens, estimate/refused/error counts, latency sums) of the erased tenant were lost (and set
  to 0 on a newly inserted NULL-tenant row). Harmless while the rollup was empty; with recent days rolled it would
  undercount `b2b_ops` `TENANT_SPEND_SQL` (reads `refused_calls`). Pre-existing, fixed here because this change exposes
  it; `test_erasure_merge_keeps_every_additive_rollup_column` checks every column on the conflict and insert paths.
- **Import-time guard on the writer statement.** `LLM_DAILY_CLOSED_DAYS_SQL` is the V2 text plus a lower bound inserted
  by `str.replace`; `rollups.py` raises at import if the bound is missing (a whitespace edit of the V2 text would
  otherwise turn every 15-minute run into a full ledger scan with a per-row NOT EXISTS, still correct but slow).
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
- `services/erasure/inventory.py`: `MERGE_SQL['shared.llm_call_daily']` adds the seven ledger v2 columns.
- Tests: `tests/integration/test_aa1209_cost_rollup_reads_db.py` (new: parity of every new statement with the one it
  replaces, verbatim, under UTC, Asia/Ho_Chi_Minh and America/New_York across the 14/03/2021 DST change; rows on the
  first and last microsecond of UTC days; windows starting and ending inside days and at midnight; a closed day with no
  rollup row; today raw; rolled days after their raw rows are deleted; the writer's grace, idempotence and lower bound;
  plans), `tests/unit/test_aa1209_cost_rollup_reads.py` (new: the writer statement, the cutoff, the job hook),
  updated SQL-shape pins in `tests/unit/test_aa702_admin_audit_fixes.py` and `tests/unit/test_s299_jev_spend_ops_sample.py`.
  The rollup-reads integration file also covers the erasure merge (every additive column, conflict and insert path).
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
  ranges a day. Measured once on the local 541k-row stand-in (jit off, as on Dev; warm cache, so these are planner
  sanity numbers, not the target): Tenant 360 internal total 84 → 7 ms (53,000 → 3,800 buffers), window 29 → 6 ms,
  Jev spend 7 → 2.5 ms. With an empty rollup the internal total costs more than before (per-day ranges instead of one
  scan), which is why the writer ships with the readers. The numbers that count are the Dev ones from
  `measure_cis_cost_reads.py` (W50 baseline: about 19,900 buffers, 8,800 from disk, 162–271 ms per call); they go into
  the PR description and the W51 review.
- **JIT.** The new Tenant 360 statements have high estimated costs (day lists are estimated at 1,000 rows), so with
  `jit = on` they would compile (230 ms locally). The Dev server runs with `jit = off` (S247 probe env line:
  `server=15.17 jit=off jit_above_cost=100000`), so no `SET LOCAL jit` is added; the measurement script prints the
  server's `jit` so a changed parameter group shows up. Dev's `jit=off` is not pinned in AA-CIS-Infra (no `jit`
  parameter in Terraform), so a new or prod parameter group could have `jit = on`: before prod, pin it in the parameter
  group or wrap these two reads in a transaction with `SET LOCAL jit = off` (follow-up under AA-1209).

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
- **Check the rollup on Dev BEFORE deploy.** Every reader treats any rollup row of a day as "the whole day is rolled",
  and the writer starts at the newest rolled day + 1. The 06/12 schema dump shows 5 inserts into `llm_call_daily` since
  the stats reset, while S286 found 0 rolled days. Stray rows for a recent day would make the writer skip every earlier
  day (correct, no speed-up), and a PARTIAL day would be read from the rollup and undercount every rollup reader (the
  platform cost, cost statement and the others already do). `measure_cis_cost_reads.py --rollup-check` compares every
  rolled day with its raw rows; deploy only on "OK" (empty, or complete days), otherwise delete those days from the
  rollup first.
- **The "roll once, from complete raw rows" rule now holds from D+1 06:00 UTC, not only at deletion after 180 days.**
  A late or backdated insert, or a future `cost_usd` re-pricing on a closed day, is left out of every reader at once
  (and lost for good once `retention_llm_call_log` deletes the raw rows). Follow-up under AA-1209: a cheap
  reconciliation of the last N rolled days (rollup vs raw `count(*)`, `sum(cost_usd)` while the raw rows exist) that
  alerts, or deletes and re-rolls the day.
- **A failing closed-day roll is quiet.** `roll_closed_days` errors only reach `llm_daily_error` in the job result and
  the worker log; the readers stay right (unrolled days read raw) but the Tenant 360 internal total slowly gets slower
  than before (per-day ranges over every day). Follow-up under AA-1209: show the rollup's lag (newest rolled day vs
  yesterday) or the last `llm_daily_error` where staff look (an ops sample or the usage explorer's rollup status).
- After deploy, the first scheduled `ai_usage_rollup` run (within 15 minutes) writes every closed day; check its result
  (`llm_daily_rows` > 0, no `llm_daily_error`) and `SELECT min(day), max(day), count(*) FROM shared.llm_call_daily`.
- The retention DRY RUN of `retention_llm_call_log` will report `rollup_pending` 0 from then on (the days are already
  rolled); that is expected.
