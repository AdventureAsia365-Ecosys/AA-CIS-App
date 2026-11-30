# S299 (AA-838): a cheap Jev spend read and the ops_sample retention kind

Lane S299 L10. Source: the C4.3 weekly DB review W49 (root `docs/audits/2026-11-30-S299-session/c43-w49/README.md`),
finding 3 (`JEV_SPEND_SQL`, mean 302 ms, p95 ~590 ms, the biggest disk reader for `cis_app`) and finding 7
(`acp_shared.ops_sample` grows with no retention, 12.8 MB).

## Decisions

- **Jev spend: rollup split AND a partial index.** The brief preferred the `llm_call_daily` split or a sargable
  predicate on an existing index, an index only if neither works.
  - The split alone does not help today: `shared.llm_call_daily` is written only by a LIVE `retention_llm_call_log` run
    (`services/retention/rollups.py`), which is still DRY RUN with a 180-day window, so every day of the Jev window is a
    raw day and the raw part still filters `provider` with no index.
  - No existing index fits: the indexes lead with model, stage, tenant, account, status, job, tour or `created_at`
    alone. Jev rows have no fixed model or stage, so a `model = ANY(...)` rewrite would depend on data, not on the
    schema, and `created_at` alone is the whole window (what the old read did).
  - So: CIS 504 adds `llm_call_log_typesafe_created_idx` = btree (created_at) INCLUDE (cost_usd) WHERE provider =
    'typesafe' (partial: only Jev rows; INCLUDE: an index-only scan), and the SQL still takes the split. The split is
    needed for correctness anyway: once `retention_llm_call_log` goes live, the raw rows older than 180 days go, and
    the old read (since the first top-up) would undercount the spend and overstate the credit left.
- **Parity.** The new SQL equals the old one while the raw rows of a rolled day exist (the rollup is their sum, by UTC
  day). The integration test compares old vs new on fixtures for nine top-up dates, before and after a rollup, and
  shows that after the raw rows of rolled days are deleted the new read keeps the number and the old one drops.
- **ops_sample: a retention kind with a floored window.** `retention_ops_sample` (one more `TableSpec`; the AA-825
  runner, DRY RUN first, the 2x growth hold, no archive, no rollup, no pilot guard: no tenant column). Window: setting
  `cis.retention.ops_sample_days` (CIS 504, int days 14-90, default 30, maker-checker).
- **30 days, not the DM-7.1 proposal of 14.** The status page's error budget counts the partner CRM's availability from
  its `app_health` samples over `cis.ops.status_slo_window_days` (default 30, up to 90; `api/services/ops_status/slo.py`
  `HEALTH_SQL`). 14 days would silently halve that window. The custom range reads up to `cis.ops.status_history_days`
  (default 14, up to 30). The other readers read only the newest rows.
- **The window never goes below the readers' windows.** `policy.WINDOW_FLOORS` maps the part to those two settings and
  `policy.window_days()` takes the largest of the three. Raising the SLO window to 60 keeps 60 days of samples without a
  second edit. A floor change is a window change for the job, so the next scheduled run is a DRY RUN again (safe).
- **The runner learned an id column.** ops_sample's key is `sample_id` (bigint), the runner assumed `id`.
  `TableSpec.id_col` (default `id`) is used by the keyset, the deletes, the FK guard and `fk_refs`; the result rows
  still alias it `AS id`, so cursors and resume are unchanged.
- **Explicit DELETE grant.** CIS 475 granted `cis_app` SELECT, INSERT, UPDATE only, "no DELETE until a deletion job".
  On Dev, the `acp_shared` default privileges of `cis_owner` already give `cis_app` DELETE (live dump), so the job
  would work there, but the replayed test DB has no default privileges. CIS 504 grants it explicitly (a no-op on
  Dev); `test_aa1140_migration_475` now expects DELETE on ops_sample and still none on ops_event.

## Changed

- `shared/jev_credit.py` `JEV_SPEND_SQL` (shared with the Settings card in `api/routers/admin_decisions.py`).
- `services/retention/policy.py`: the new spec, `TableSpec.id_col`, `WINDOW_FLOORS`, `window_days()`; `current()` uses
  it for every kind (no floor elsewhere, so the other windows are unchanged).
- `services/retention/runner.py`: `spec.id_col` instead of `id`; `fk_refs(conn, table, id_col="id")`.
- `services/jobs/retention_job.py` passes `spec.id_col`; header list. `shared/llm_client/capacity.py` KIND_LINES.
- CIS 504: the index, the setting seed, the DELETE grant, the table comment, and the description of
  `cis.ops.status_history_days` (it called 14 days "the proposed retention"). `compiled_defaults.json` regenerated.
- Docs: `docs/context/cost-and-jobs.md`, `docs/context/tenancy.md`.

## Tradeoffs

- **Contract file, plain CREATE INDEX.** `llm_call_log` is ~502k rows, above the expand runner's 100k MIG-10 threshold.
  `CREATE INDEX CONCURRENTLY` needs a `-- migrate: no-transaction` file, which no CIS file uses yet and which the
  integration replay (`psycopg2` executes a file as one implicit transaction) cannot run (205 is a known replay
  failure for that reason). The CIS 319 precedent on this same ledger is a contract file with a plain build, applied
  with the job tables idle. The build holds a SHARE lock for the seconds it scans the table (ledger INSERTs wait).
- **One migration, two topics.** Both are contract config / index changes of one review, one number (504, after L6's
  503). Split if a reviewer prefers.
- **One window for every sample kind.** Only `app_health` needs 30 days; the others need 14. Two parts would save about
  half the rows (a few MB). Not worth a second setting.

## Should know

- **Commit 1 (migration-only) carries `compiled_defaults.json`**: the seed-parity test binds the seed block and the
  generated file (CIS 499 / 500 precedent). On its own it fails the settings-lint "no dead settings" rule (the new key
  has no reader until commit 2), so ship both commits in one PR like CIS 500 (#1735): the reader serves the compiled
  default while the row is missing, the code works without the index, and readiness does not require 504.
- **Live steps.** Infra copy of 504 → apply (job tables idle) → schema dump PR. Then on Dev: `POST
  /admin/job-runner/retention/run` for `retention_ops_sample` (DRY RUN), check the count (~22k rows minus the last 30
  days), one manual live run with that `max_rows`; scheduled runs go live after it. Platform > Compliance
  `retention_live_enabled` reads "fail" until that first live run (every kind in SPECS counts). Check the Jev Settings
  card / `POST /admin/decisions/jev-credit/check` shows the same spend as before, and in the W50 probe the statement
  mean drops from ~300 ms.
- **A later settings-edit of an earlier seed.** 504 edits the description of `cis.ops.status_history_days`, which CIS 499
  also edited. `test_s298_migration_499` now follows the `test_aa1096_migration_424` rule: keys a later file edits
  must equal the compiled default (504's text), not 499's block, and its rerun check leaves them out (a replay of 499
  alone puts 499's text back on them).
- **Follow-ups (not here).** `acp_shared.ops_event` (proposed 30 days) and `acp_shared.ops_external_check` (proposed 14
  days) still have no deletion job.
