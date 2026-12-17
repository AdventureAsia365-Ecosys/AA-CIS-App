# AA-1428 — a busy worker keeps its jobs, a stopped recompute frees the lock (S314)

Night of 16/12/2026: the worker's CPU sat at 97-100 % for about seven hours. Jobs of many kinds logged `job_lease_lost`
although the worker never restarted, at least three whole recomputes were thrown away, and three more failed with
`RecomputeLockTimeout` behind a holder that was working.

## Root cause (confirmed in code, reproduced in a test)

1. Every job renewed its lease with a coroutine on the worker's event loop. A handler that holds that loop for longer
   than the 90 s lease stops all renewals of that worker.
2. The same worker's reaper then re-queued its own jobs, whose handlers were still running, and often claimed them
   again in the same cycle.
3. A cancelled recompute lives on in its thread. It looked at its stop flag only between stages, so it kept the platform
   lock to the end of `score` (29 minutes once).
4. The next recompute gave up after 1,800 s of a busy lock. A normal platform run takes 48-65 minutes.
5. `score` was CPU-bound for minutes: for every Segment and each of six markets it read and tokenized every bought
   keyword again.

`test_a_blocked_loop_keeps_its_lease_only_with_the_keeper[False-1]` is the old heartbeat on a real Postgres: it loses
the job.

## Decisions

- **One OS thread renews all leases** (`shared/jobs/lease.py`), with its own event loop and its own connection. Python
  hands the GIL over every few milliseconds, so a CPU-bound handler slows a beat but cannot stop it. A process would
  survive a GIL held by C code too, but it would also need to learn when the worker dies.
- **Lost and cancel come back through a future** of the worker's loop, so the wrapper reacts at once and the rest of
  `_execute_job` is unchanged. Admin cancel is still seen within one heartbeat (20 s).
- **Never renew a job whose handler is gone.** The lease is held exactly as long as the job's wrapper lives. If the
  worker's loop stops answering for good, renewals stop once it has been silent for the job's overdue age (expected
  seconds x `cis.ops.jobs_overdue_factor`): the existing setting, no new threshold. A dead process takes the thread with
  it, so it is found after one lease (90 s), as before.
- **A worker does not reap or re-claim what it runs.** `reap(worker_id=, running=)` and `claim(exclude=)`. This alone
  removes point 2, also when the keeper cannot reach the database for a while. Other workers still reap it.
- **Take-back is still needed, for one case**: during a deploy two workers are up, and the other one's reaper can
  re-queue a row after a database stall. `lease.take_back` takes the claim lock and matches the attempt number, the
  claim's own `attempt_started_at` and the reaper's error text. The attempt number alone is not enough: a release
  lowers it, so a later claim can carry the same number. A row the reaper *failed* (no attempts left) is not taken back:
  its terminal hook already ran.
- **The stop flag is read per Segment inside `score`**, before each market and before the write, never inside the write
  transaction. A stopped run leaves a market's current rows as they were.
- **Lock wait = overdue age.** Expected time is now 3,600 s, and a busy lock counts as stuck after expected x overdue
  factor (2 h by default). A run that is only slow is no longer called stuck. A stuck holder still shows: each attempt
  logs `recompute_lock_busy`, the waiting job fails with `recompute_lock_timeout` after the window, and the ops check
  `recompute_lifecycle_lag` fires after 30 minutes as before.
- **Word index for the demand pass** (`demand_index.DemandIndex`, cut out of `atom_ranking.py`). A keyword can only be claimed through a shared word
  that is not a kind of place, so only the rows under those words are read. Same candidates in the same order: compared
  with the old scan over four invented catalogues.

## Changed

- `shared/jobs/lease.py` (new: the keeper, `take_back`, `heartbeat` moved from `queue.py`), `worker.py` (`lease_connect`; `serve` ends the keeper),
  `queue.py` (`claim(exclude=)`, `reap(worker_id=, running=)`, `LEASE_EXPIRED_REQUEUED`).
- `services/jobs/recompute_job.py` (`EXPECTED_SECONDS` 3600, `lock_max_wait_seconds()`), `services/recompute/stages.py`
  (`ctx.stop_check`), `services/recompute/jev_scope.py` (the estimate uses the index),
  `services/acp_contract/demand_index.py` (new), `atom_ranking.py`, `keyword_qualify.py` (`words_of`).
- Tests: `tests/unit/jobs/test_aa1428_lease_keeper.py`, `tests/unit/test_aa1428_score_stage.py`,
  `tests/integration/test_aa1428_worker_lease.py`. Two recompute test files follow the new wait window, and one fake
  `claim` takes the new argument.
- No migration, no new setting.

## Who reads `expected_seconds` of `recompute`

| Reader | Effect of 1,800 -> 3,600 |
| --- | --- |
| `jobs_overdue` check and metric (`shared/jobs/backlog.py`) | Overdue after 2 h instead of 1 h. A normal 65-minute run was flagged before. |
| Jobs page ("slow after"), `/admin/job-runner/summary` | Shows 3,600 s. |
| Reliability report (OPS-14) | Compares runs with 3,600 s. |
| Deploy gate | None. It reads `deploy_blocking`; the long-kinds guard starts at 900 s and already lists `recompute`. |

## Database connections of the worker

Before: a pool of at most 14 (8 main slots + 4 monitoring slots + 2). After: the same pool plus 1 (`cis-worker-lease`),
so at most 15. `cis_app` may hold 90; about 35 connections were open that night. A recompute's own lock connection and
pool (at most 5) are unchanged. The pool keeps its size because a lesson guard (`test_aa737_worker_sizing`) ties it to
the slots.

## Profile of the score stage (synthetic: 6,000 Segments, 24,000 keyword rows, 6 markets, one laptop core)

| | Keyword scan | Index |
| --- | --- | --- |
| One Segment, one market | 3.55 ms | 0.02 ms |
| Whole stage (6 markets) | about 128 s (from 150 Segments) | under 1 s |

The worker has half a vCPU and shares it, so the share of the live stage is larger in seconds. The real gain is not
measured yet: read it from the first recompute after the deploy.

## Tradeoffs

- Left as is: `_candidate_questions` in the `landing` stage has the same shape (every PAA row per Segment in scope), but
  a normal run has few Segments in scope. A stopped run in `landing` or `route` still runs to the end of that stage.
- The worker's liveness row (`shared.job_worker.last_seen_at`) is still written from the event loop. During a long stall
  the Jobs page can show the worker as not live although its jobs are safe.
- The in-API dev worker keeps the old heartbeat (`lease.LoopHeartbeat`).
- `heartbeat` and the keyword matching moved to files of their own because `queue.py`, `worker.py` and
  `atom_ranking.py` may not grow (file-size ratchet); their code is unchanged apart from what is listed above.

## Should know

- `job_worker_loop_blocked` in the logs means the fix worked: the loop was silent for longer than the lease and the jobs
  stayed. Many of these still mean the worker is short of CPU (its size is a separate decision).
- Once recomputes are measured again after the index, lower `EXPECTED_SECONDS` to match, so a stuck run is seen sooner.
