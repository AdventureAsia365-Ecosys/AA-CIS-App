# AA-1368 — CIS 533 (migration-only PR): Review Queue reviewer and due date columns, five settings

Part of AA-1368 (Review Queue reviewer + due date, bulk assign, daily reminder, decision audit). The code PR is
described in `AA-1368.md`.

## Decisions
- `silver_aa_internal.review_queue` gains four nullable columns (`assigned_to`, `assigned_by`, `assigned_at`,
  `due_at`), the CHECK `review_queue_assignment_chk` (reviewer and due date set together, `assigned_by` at most 100
  characters) and the partial index `idx_review_queue_assignee_pending` (pending rows by reviewer).
- Five settings, area content, platform scope, single approval, enforced: `cis.content.review.due_days` (3, 1-30),
  `default_reviewer` (business_owner | platform_owner), `auto_assign` (true), `reminders_enabled` (true),
  `reminder_hour_ict` (8, 0-23).
- `services/quality/review_settings.py` (only the keys and the seed) ships here: the CIS 427 integration test
  `test_every_enforced_cis_key_in_the_table_is_named_by_code` needs a reader in code for every enforced CIS key. The
  code PR carries byte-identical copies of this module, the SQL, the compiled defaults and the two tests, so the
  additions merge cleanly.

## Changed
- PR #1851 first carried the SQL with the code and a readiness raise to 533; the Migration preflight refused it
  (a contract file keeps the MIG-4 order). This PR is the split-off migration part.

## Tradeoffs
- One contract file instead of an expand column file plus a contract settings file: the settings rows and the CHECK
  are contract anyway, and two files would need two applies for no gain on Dev.

## Should know
- Class contract: copied to `AA-CIS-Infra/db/migrations/cis/` by the bot, applied by Infra Migration Apply when every
  job table is idle (root ADR 0017a); then the code PR (#1851) merges main and raises readiness to 533.
- Nothing runs differently on apply: no code on main reads the columns, and no value row is seeded.
- Renumber if 533 is taken at merge: `git grep '533_'` and `"'533'"` (the SQL, `compiled_defaults.json` `_generated`,
  `tests/integration/test_aa1368_migration_533.py`, these notes, readiness in the code PR), then rerun
  `scripts/settings/gen_compiled_defaults.py`.
