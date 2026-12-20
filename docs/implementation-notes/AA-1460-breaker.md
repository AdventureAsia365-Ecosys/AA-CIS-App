# AA-1460 (part 4) — LLM breaker row lock never waits

One of the four W52 DB review fixes (root audit `docs/audits/2026-12-20-S317-session/c43-w52/`, finding 5). The other
CIS parts ship in their own PRs with notes `AA-1460-jobcost.md` and `AA-1460-opsstatus.md`.

## Decisions

- **The finding.** `breaker._LOCK_SQL` (`SELECT … FROM shared.llm_provider_health … FOR UPDATE`) was the largest
  single `cis_app` consumer in W52: 2,200 calls, 281 ms mean, 5,975 ms max, ~6 buffers a call, so the time was row-lock
  waiting while many wave tasks recorded outcomes for the same deployment. Each transition opens a fresh connection
  and runs three statements through `connections.run_sync`, so a holder whose event loop is busy keeps the lock long
  and every other task queues behind it. The audit asked to read the RDS lock-wait log first; the lane has no DB
  access, and the code path explains the waits (one row per deployment, many writers), so the fix does not depend on
  it. The live check after deploy is the W53 statement stats (see the PR).
- **NOWAIT + queued outcomes (keeps the breaker's counting).** The lock is now `FOR UPDATE NOWAIT`. SQLSTATE 55P03
  (`LOCK_NOT_AVAILABLE`) becomes `RowBusy` in `_db` and is **not** a DB failure (no `DB_RETRY_S` back-off, unlike any
  other error). `_transition` then applies the outcome to the in-process copy (the circuit can open in this process
  at once) and appends it to `_pending[key]`. The next transition of that deployment in this process takes the queue
  out (so two threads never write one outcome twice), applies the queued outcomes in order and then its own, all in
  one locked transaction; a failure puts the queue back in front. `_ensure_loaded` flushes every queue before it
  reloads the snapshot (every `READ_TTL_S`, an existing technical constant), so a queued outcome is written within
  seconds even if that deployment gets no more calls. Net effect: the same writes in the same order as the old lock
  wait produced, a little later, never a wait on the call path.
- **The probe claim is never queued.** `admit` passes `queue_when_busy=False`: a busy row means another task is
  changing it (most likely taking or settling the probe), so this call does not probe and the route moves on. Exactly
  one probe across tasks stays true. The flush uses the same flag.
- **SKIP LOCKED / coalescing not chosen.** SKIP LOCKED returns no row, which `apply_transition` cannot tell from a
  missing row; coalescing per-process writes on a timer would need a new interval setting. NOWAIT plus the queue keeps
  every outcome and adds no threshold.

## Changed

- `shared/llm_client/breaker.py`: `_LOCK_SQL` NOWAIT, `_pending`, `_transition(queue_when_busy=)` with
  `_in_process` (the fallback), `_flush_pending`, `_db` maps 55P03 to `RowBusy`, `_ensure_loaded` flushes, `reset`
  clears the queue, module docstring.
- `shared/llm_client/breaker_pending.py` (new): `LOCK_NOT_AVAILABLE`, `RowBusy`, `lock_busy`, `compose`, `Pending`.
- `shared/llm_client/breaker_alert.py` (new): the AA-1018 connection-circuit alert (`circuit_alert_details`,
  `alert_connection_open`, their SQL), moved out of `breaker.py` unchanged and re-exported there, because
  `breaker.py` is at its code-health line budget (1,025, may not grow).
- `tests/unit/test_aa1002_no_behaviour_change.py`: the two new modules are classified on the call path.
- `docs/context/ai-gateway.md`: the breaker line names the NOWAIT behaviour.
- `tests/unit/test_aa1460_breaker_row_busy.py`, `tests/integration/test_aa1460_breaker_nowait_db.py`: new.

## Tradeoffs

- While a row is busy, the DB row lags this process's copy by up to one transition or one snapshot reload; other
  tasks see the queued failures a few seconds later than with the wait (they saw them later then too, after the
  wait). A process that stops with a non-empty queue loses those outcomes (the old code lost the waiting call's
  outcome the same way on a kill); the circuit still opens from the other tasks' writes.

## Should know

- Before/after on a real Postgres (integration test): with the row held `FOR UPDATE` by another connection, the old
  statement waits until the holder commits; the new one is refused in a few milliseconds (asserted < 1 s) and writes
  after the holder releases. The unit tests cover queue order, the flush on reload, the DB-down path keeping the
  queue, the declined probe and that 55P03 sets no back-off.
- `tests/unit/test_aa804_ledger_v2.py` failed twice (two tests) when run in one process with every unit test that
  names the breaker, and passes alone and next to the breaker tests: an order dependence around `call_log`, not
  this change (it touches no call-log code).
