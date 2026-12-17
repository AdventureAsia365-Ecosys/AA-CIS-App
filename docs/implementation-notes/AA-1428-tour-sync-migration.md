# AA-1428 — CIS 552, the record of the tour sync check (S314)

Migration-only PR (MIG-4) of the tour sync check. The check, its settings and its readers are the code PR that follows.

## Decisions

- **Two new tables, no column on `shared.rerun_wave`.** How a wave was closed is its own small table
  (`shared.rerun_wave_close`), so the file changes no existing object and is class expand.
- **A run cannot claim more than it proved.** `passed` needs an empty queue and no failing check, by CHECK. `not_ready`
  is the honest third answer: nothing failed, but the pipeline was still working or a check could not run.
- **Ids and counts only.** `checks` holds at most ten ids per check, never tour text.
- **The job removes old runs itself** (the window is a setting of the code PR), like `shared.llm_cost_reconcile`. The
  close row therefore keeps the run id without a foreign key, and its own copy of what differed.

## Changed

- `api/migrations/552_aa1428_tour_sync_run.sql`, `tests/integration/test_aa1428_migration_552.py`.

## Tradeoffs

- `rerun_wave_close` goes with its wave (`ON DELETE CASCADE`); no code deletes waves today.

## Should know

- The retention rows of both tables are in the root data standards (a root PR that merges before the Infra copy).
- The settings file of the check is the next number and ships with its readers.
