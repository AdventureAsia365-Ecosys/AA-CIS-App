# AA-1460 (part 2) — Jobs page cost sum reads the ledger once

One of the four W52 DB review fixes (root audit `docs/audits/2026-12-20-S317-session/c43-w52/`, finding 3). The other
CIS parts ship in their own PRs with notes `AA-1460-opsstatus.md` and `AA-1460-breaker.md`.

## Decisions

- **Which statement.** The audit's "job list cost sum" is the summary read of the Jobs page
  (`GET /admin/job-runner/summary`): every job created in the last 30 days, grouped by kind and status, with
  `sum(JOB_COST_SQL)`. `JOB_COST_SQL` sums `shared.llm_call_log` per job row, so the statement ran one
  `llm_call_log_job_idx` probe per job plus a heap read per ledger row (~15,000 jobs, ~79,000 buffers, 355 ms mean,
  max 2.9 s in W52; it grows with the job table and every wave's ledger rows).
- **One ledger pass, same totals.** `admin_job_runner.JOB_COST_SUMMARY_SQL` groups the ledger by `job_id` once
  (bounded by the same 30-day cut-off) and hash-joins it to the window's jobs. The bound is exact: both `shared.job.created_at` and
  `shared.llm_call_log.created_at` default to `now()`, and a job's calls are written only after the job row
  committed and was claimed, so a ledger row of a job in the window is never older than the window start. A ledger
  row of a job created before the window is not joined, as before.
- **Not the daily roll-up.** The audit suggested `shared.llm_call_daily` for closed days; that table has no job
  dimension (day, app, tenant, stage, role, model, provider, account), so it cannot attribute cost to a job kind and
  status. The stored cost stamp (`progress.cost_stamp`, AA-1078) was not used either: a background ledger write
  (`record_call_sync` from a running loop) can land after the stamp, so it is not exact.
- **No index, no setting.** The 30-day window is the one the route already used (moved with the statement, no new
  literal). An index `llm_call_log (job_id) INCLUDE (cost_usd, created_at)` would allow index-only reads if the
  summary ever passes the 300 ms line again; not added (lane rule: say so, do not add).

## Changed

- `api/routers/admin_job_runner.py`: `JOB_COST_SUMMARY_SQL` (next to the route; `shared/jobs/queue.py` is at its
  code-health line budget), `summary` reads it.
- `tests/integration/test_aa1460_job_cost_summary.py`: new; compares with the per-row statement it replaces.

## Tradeoffs

- The ledger pass reads every job-tagged ledger row of the last 30 days, also those of a job outside the window
  (none can exist by the argument above) and of jobs the page would not show; that is still far fewer buffers than
  one probe per job. The list sort by cost (`JOB_SORTS["cost_usd"]`) still sums per row; it was not in the review.

## Should know

- EXPLAIN (ANALYZE, BUFFERS) on a throwaway PostgreSQL 16 (shared_buffers 128 MB), 21,212 synthetic jobs over 45
  days (14,140 in the window) and 524,249 ledger rows (333 MB, 74,249 tagged with a job, interleaved by time): before
  42,635 buffers, 322-354 ms warm (509 ms cold); after 16,561 buffers, 97-102 ms warm (145 ms cold). Same 18 rows.
