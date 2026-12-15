# AA-1415 — migration CIS 545 (raw_tours source cells, tab and rows)

Migration-only PR of AA-1415 phase 2 (S313). The code PR that reads and writes these columns follows it (MIG-4); its
notes are in `AA-1415.md`. The four Upload and sheet backfill settings are CIS 546, a contract settings-seed file in
the code PR.

## Decisions

- **Four nullable columns on `silver_aa_internal.raw_tours`**: `raw_data jsonb` (the source cells of the tour as the
  Upload read them: every row of a block tour, the unmapped columns, region / trip type / SEO columns, how an
  "INCLUSIONS & EXCLUSIONS" cell was split), `source_tab text`, `source_row_from integer`, `source_row_to integer`.
  No default, no backfill: tours uploaded before the code PR keep NULL (their sheet, tab and rows are not known).
- **Shape checks with the columns**: `raw_data` is an object, a tab name is 1..100 characters, a row range is both
  ends or neither, `from >= 1` and `to >= from`. Added in the same file while every row is NULL, so nothing is scanned
  for a violation.
- **The settings seed moved out to CIS 546 in the code PR** (S313, after the root PR opener refused this PR): a
  migration-only PR may not carry a settings seed, because the Settings Lint reads a seeded key without its reader as
  a dead setting (root `tools/github/migration_only.py`, GRD-18). Same split as CIS 541 (schema, migration-only) and
  542 (settings seed, in the AA-1413 code PR). `services/ingestion/policy.py`, `compiled_defaults.json` and the SEEDED
  parity test `tests/unit/test_aa1415_upload_policy.py` moved with the seed; this PR holds the migration, its
  integration test and this note.

## Changed

- `api/migrations/545_aa1415_raw_tours_source_rows.sql` (contract: ALTER of an existing table, a DO post-check of the
  columns and checks; no migrate directive line).
- `tests/integration/test_aa1415_migration_545.py` (registered once, nullable columns, shape checks, idempotent
  re-run).

## Tradeoffs

- `raw_data` duplicates the itinerary text already in `src_itineraries` (the cells of every row are kept as read).
  About 1,000 tours of a few KB each on Dev; kept for traceability (scope item 5 of the issue) over size.
- Contact-like columns (email, phone, contact, WhatsApp) are left out of `raw_data` by the parser, not by a database
  rule: the column comment says supplier text only.

## Should know

- Apply on Dev by Infra Migration Apply when every job table is idle (root ADR 0017a); the code PR raises readiness to
  require 545 (`REQUIRED_CIS_ABOVE_GAP`), so its deploy waits at schema-gate until the file is applied. The code PR is
  stacked on this branch and carries 546, applied after it merges.
- Number 545 is the CIS main max + 1 on 15/12/2026; if another file takes it first, renumber with
  `tools/github/mig_number.py` (it rewrites this file, the test and these notes).
- Rollback is a new forward migration after the code PR is reverted (drop the constraints and columns).
