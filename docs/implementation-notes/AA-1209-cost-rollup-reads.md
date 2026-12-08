# AA-1209 (S307 → S308) — CIS admin cost reads: closed days from the daily rollup

Source: the weekly DB review C4.3 W50 (root `docs/audits/2026-12-07-S307-session/c43-w50/`, finding 2). The CIS admin
cost pages missed their C1.2 target for the first time: the External Spend tree (`_TREE_SQL`, mean 768 ms, p95 about
1.5 s, about 41 MB of temp per call) and the two Tenant 360 cost sums (new-call means 271 ms and 162 ms, about 19,900
buffers per call, together 91 % of `cis_app`'s disk reads in the week). Epic AA-1209 ("act on what we measure").

S307 wrote a first version (branches `s307/perf-cis-crm-bk-1-cis-cost-rollup` and `s307/perf-cis-crm-bk-1b-spend-tree`,
not shipped). It stopped on two blockers: the rollup check found 17/09 with 2,676 calls in the rollup and 2,476 in the
raw ledger, and the new Tenant 360 internal total was slower than the old one while the rollup was empty
(118 → 300 ms on Dev). S308 ports that work onto a fresh branch from `main`, explains and guards the first blocker and
replaces the read path so the second one cannot happen.

This change ships as two PRs: the migration-only PR (CIS 527) first, then the code PR.

## Blocker 1: why 17/09/2026 disagrees (2,676 rolled vs 2,476 raw)

Cause: **raw rows were deleted after the day was rolled; the rollup is right and the raw day is short.** The S239 session
(16/10/2026, AA-825) proved the retention job with a manual override, live, limited to 200 rows per table: "rollup bằng
đúng số gốc trước khi xoá ($26.794948), file S3 rows=200". The retention job rolls every whole day below its cutoff
(17/09, complete: 2,676 calls) BEFORE it deletes, then deletes by keyset on `(created_at, id)` from the oldest row, and
stopped at its 200-row limit inside that day. 2,676 − 2,476 = 200 exactly, and the ledger's oldest row is now
17/09 07:28 UTC (the rows from midnight to 07:28 are the ones archived to S3).

The other candidates do not fit: late rows or rows written after the roll ADD raw rows (raw would be larger); shadow rows
are a rollup key, counted on both sides; a time zone cut would show as rows moved to the neighbour day, but there are no
raw rows before 17/09 at all. `aa1209_rollup_diagnose.py` (scratch, run through ecsx) prints the evidence per
hypothesis: the ICT-day count, the per-`is_shadow` and per-stage split (every stage short, none longer), the hourly
histogram (empty before 07:28) and the live `retention_llm_call_log` runs from `shared.job`.

So the S307 check's "DO NOT DEPLOY until those days are deleted" was the wrong reading: deleting 17/09 from the rollup
would LOSE the 200 archived rows' cost from every rollup reader. A short day is the normal state of a rolled day once
retention runs live (every live run with a row limit can stop inside a day). The only wrong state is a STALE day: at
least as many raw rows as rolled calls and a different total (a row inserted or re-priced after the roll).

## Decisions

- **CIS 527 adds the External Spend tree's own columns to `shared.llm_call_daily`**: `ok_calls`, `ok_eligible_calls`,
  `truncated_calls`, `atoms_extracted_sum` / `_count`, `output_len_chars_sum` / `_count` (averages are sum / count,
  so they add up across days and raw rows) and `last_call_at`. Constant defaults, no rewrite. Contract class (ALTER of
  an existing table, root ADR 0017 d3), applied by hand with the job tables idle.
- **Rows rolled before 527 keep 0 / NULL.** On Dev that is one day, 17/09/2026 (5 rows, the S239 retention proof run).
  Its raw rows are partly deleted (see "Blocker 1" above), so a backfill from raw would be wrong; the tree shows no
  ok-rate or average for that day (its eligible count is 0, so it does not move the rate) and its calls, tokens and
  cost stay right. It is 82 days old, outside the tree's default 30-day window.
- **A second writer keeps the rollup current** (ported from S307): `rollups.roll_closed_days`, called by the scheduled
  `ai_usage_rollup` run (`schedule` mode only, every 15 minutes), rolls every closed UTC day that ended
  `CLOSED_DAY_GRACE` (6 h, = the hourly rollup's `LATE_HOURS`) ago, bounded below by the newest rolled day + 1 (an empty
  index range when nothing is new). Same statement and invariant as the retention write (V3 = V2 + the 527 columns),
  with a transaction advisory lock (`LLM_DAILY_LOCK_KEY`) shared by both writers so they never interleave. It skips
  (and says so in the result) until CIS 319 and 527 are applied, because a day rolled without the tree's columns would
  keep zero counts for good. A failure is `llm_daily_error` in the job result and never fails the hourly run.
- **The cause cannot recur as a wrong number: re-check, not rule.** The same run compares the last `RECHECK_DAYS` (3)
  closed days with their raw rows (calls, cost, tokens in / out) and re-rolls a STALE day; a SHORT day (fewer raw rows)
  is never re-rolled. `RECHECK_DAYS` stays far below every window that deletes raw rows (the setting's minimum and the
  override's floor; a unit test pins it), so a re-checked day always has all its raw rows. Tests:
  `test_a_late_row_into_a_recent_rolled_day_is_rerolled`, `test_a_day_that_lost_raw_rows_keeps_its_rollup` (the
  17/09 shape, inside and outside the re-check window).
- **Readers never slower than before** (`api/services/llm_cost_split.py`, blocker 2). S307's readers walked every UTC
  day of the window with one index range per unrolled day; with an empty rollup that read the heap row by row where the
  old statement read it in order (118 → 300 ms). Now `ROLLED_DAYS_SQL` (a loose index scan of the rollup's key plus
  the ledger's index endpoints, a few buffers) lists the rolled days wholly inside the window, and:
  - nothing rolled → the reader runs its OLD statement, verbatim (`TENANT_COST_TOTAL_SQL` / `_WINDOW_SQL`,
    `_TREE_SQL`): same plan, same cost, plus that one planning query;
  - the rollup covers most of the window → rolled days from the rollup, the edges and holes through LATERAL index
    ranges (one aggregate per range: a plain JOIN of the ranges onto the ledger was planned as a parallel seq scan of
    every row on a 240k-row local ledger; `_ledger_seq_scans` in the integration test now fails on that shape);
  - the rollup covers little (more than `RAW_RANGE_MAX` = 4 days of ledger time outside the rolled span, e.g. Dev today:
    only 17/09 rolled) → one ordered pass over the window that skips the rolled span, the old plan plus one filter.
  Plan and read run in one REPEATABLE READ read-only snapshot, so a roll or a retention delete in between cannot count a
  day twice or lose it.
- **Erasure merge sums every additive column** (ported from S307, extended with the 527 columns and `last_call_at`).
  It used to keep only calls, fallbacks, tokens and cost, so the NULL-tenant row lost an erased tenant's other counts.
- **Jev spend (`shared/jev_credit.JEV_SPEND_SQL`) is not changed here.** S307 rewrote it per day; it is called with a
  pool as well as a connection (`api/routers/admin_decisions.py` gathers it with other pool reads), so it cannot take
  the split's snapshot without changing its callers, and it already reads rolled days from the rollup. Its raw part
  still visits the typesafe rows of rolled days (dropped by a NOT EXISTS); follow-up if W51 still shows it.
- **No admin setting for `CLOSED_DAY_GRACE`, `RECHECK_DAYS`, `RAW_RANGE_MAX`:** they are invariant margins and a plan
  switch point (marked `technical-constant`), not policy values a business owner would tune.

## Changed

- `api/migrations/527_aa1209_llm_call_daily_tree_counts.sql` (new), `tests/integration/test_aa1209_migration_527.py`
  (new: types, defaults, registration, re-run).
- `services/retention/rollups.py`: the tree fragments (`TREE_OK_SQL`, `TREE_OK_ELIGIBLE_SQL`, `tree_number_sql`),
  `LLM_DAILY_INSERT_V3_SQL`, `LLM_DAILY_CLOSED_DAYS_SQL`, `LLM_DAILY_DAY_SQL`, the shared advisory lock (also taken by
  `write`), `CLOSED_DAY_GRACE`, `RECHECK_DAYS`, `RECHECK_SQL`, `closed_day_cutoff`, `roll_closed_days`.
- `services/jobs/ai_usage_rollup_job.py`: `schedule` mode calls `roll_closed_days`; result keys `llm_daily_rows`,
  `llm_daily_rerolled`, `llm_daily_short_days`, `llm_daily_skipped` / `llm_daily_error`.
- `api/services/llm_cost_split.py` (new): the planner. `api/services/llm_usage_tree.py` (new): the tree's split read.
- `api/services/tenant360_lists.py`: `TENANT_COST_SPLIT_SQL`, `TENANT_COST_SPLIT_SCAN_SQL`, `tenant_cost_between`,
  `tenant_cost` (the two old statements stay, verbatim, as the empty-rollup path).
- `api/routers/admin.py` (Tenant 360 details: one `tenant_cost` call), `api/routers/admin_llm_ops.py` (the tree calls
  `llm_usage_tree.read_tree` with `_TREE_SQL`).
- `services/erasure/inventory.py`: `MERGE_SQL['shared.llm_call_daily']`.
- `api/core/readiness.py`: 527 in `REQUIRED_CIS_ABOVE_GAP` (the erasure merge names the 527 columns).
- Tests: `tests/integration/test_aa1209_cost_rollup_reads_db.py` (new), `tests/unit/test_aa1209_cost_rollup_reads.py`
  (new), the SQL-shape pin in `tests/unit/test_aa702_admin_audit_fixes.py`, the `DetailsDb` fake in
  `tests/unit/test_aa1035_s267_fix_pass.py` (answers the planning read and keeps the caller's snapshot).
- `docs/context/cost-and-jobs.md`: the rollup's two writers, the re-check rule and the readers' split.

## Tradeoffs

- **Columns on the existing rollup vs. a second "tree" rollup table.** A separate table would double the "rolled once,
  from complete raw rows" invariant and every writer. One rollup row already has the tree's grouping keys (plus app and
  shadow, which the tree sums over), so the counts ride along.
- **Re-check a few days vs. reconcile every day.** Comparing every rolled day with raw would cost a full ledger scan per
  run and cannot tell a short day from a stale one after retention. Three days cover every late-row path we have (the
  6-hour grace already covers normal inserts); older stale days are a script's job (`aa1209_rollup_repair.py`).
- **Old statement verbatim on an empty rollup vs. always the split.** Two code paths per reader, but the empty case is
  provably the old cost, and parity tests run every reader both ways.
- **Local measurements** (240k-row stand-in, 80 days × 3,000 rows, 90 % internal; interleaved medians of 15, jit on,
  shared and noisy machine, planner sanity numbers, not the target):

  | rollup | T360 internal total old → new | tree 30 d old → new |
  |---|---|---|
  | empty | 54.2 → 53.5 ms | 110.4 → 112.5 ms |
  | 5 old days only (scan path) | 57.7 → 71.6 ms | 124.1 → 119.9 ms |
  | current | 51.7 → 2.4 ms | 124.5 → 9.1 ms |

  Buffers (EXPLAIN ANALYZE, T360 total + window): empty 11,277 → 11,294; current 11,198 → 572; tree 5,646 → 268. The
  scan path has the old plan plus one filter per row (33 vs 30 ms in EXPLAIN); it only lasts until the first scheduled
  closed-day roll after deploy (≤ 15 minutes) or while that roll is failing.

## Should know

- **Exact equality holds while the raw rows of a rolled day exist.** On Dev the internal tenant's all-time total will
  differ from the old statement by the 200 archived rows of 17/09: the new number is the right one (the old one lost
  them). `aa1209_measure_reads.py` prints "equal after SHORT days" for that.
- **Do not delete 17/09 from the rollup.** It is complete; the raw day is not.
- **Anything that changes a closed day's raw rows must change its rollup row too** (a backfill, a re-pricing): delete
  and re-roll the day (`aa1209_rollup_repair.py` does it for every STALE day, DRY RUN by default). The re-check repairs
  only the last 3 closed days.
- **A failing closed-day roll is quiet** (`llm_daily_error` in the job result and the worker log). Readers stay right
  (unrolled days read raw) and fall back to the old cost. Follow-up under AA-1209: show the rollup's lag where staff
  look (usage explorer's rollup status or an ops sample).
- **JIT.** The split statements have high estimated costs; Dev runs `jit = off` (probe env line). Before prod, pin
  `jit` in the parameter group or wrap the reads in `SET LOCAL jit = off` (follow-up under AA-1209).
- `docs/context/cost-and-jobs.md` says the manual override cutoff is ">= 31 days old"; the code's
  `OVERRIDE_MIN_AGE_DAYS` is 21. Not touched here.
- Docs impact of 527 on the root pages the hook names (ai-gateway, ai-use-register, catalogue, schema-ownership): none
  of them lists `llm_call_daily` columns.
- After deploy, the first scheduled `ai_usage_rollup` run (within 15 minutes) rolls every closed day from 18/09; check
  its result (`llm_daily_rows` > 0, no `llm_daily_error`) and `aa1209_rollup_repair.py` DRY RUN (`SHORT=1` for 17/09,
  `STALE=0`).
