# AA-1404 — CIS 537 (migration-only PR, with CIS 536 of AA-1409): the setting cis.content.review.policy_assignee

Part of AA-1404 after the tech lead's S311 scope change: the elephant-riding policy rows are rewording work for the
content writer, not a business-owner decision. The code PR is described in `AA-1404.md`.

## Decisions
- One setting, area content, platform scope, single approval (no money involved), enforced:
  `cis.content.review.policy_assignee`, enum `content_writer` (default) | `platform_owner` | `none`.
  `content_writer` = the active staff member holding the CIS role of the people-role preset "Content + B2B desk"
  (`content_b2b_desk`, CIS 532; the oldest account when several). `none`, or nobody fitting (missing, inactive, no
  `review.act`): the rows stay unassigned and are only counted.
- An enum, not a staff id: the value survives a person leaving (the next holder of the preset gets the rows), and the
  Settings page validates it without a staff lookup. `business_owner` is not a choice: the point of the scope change
  is that the business owner does not decide these rows.
- `services/quality/review_settings.py` names the key (`POLICY_ASSIGNEE`, `POLICY_ASSIGNEE_CHOICES`, `POLICY_SEED`,
  `CONTENT_PRESET`), outside `ALL`; the CIS 427 reader check needs the key named by code before the setting exists.
- Same PR as CIS 536 (AA-1409): one batch for the Infra copy and one Migration Apply run.

## Changed
- `api/migrations/537_aa1404_policy_reword_assignee.sql`, `shared/settings/compiled_defaults.json` (regenerated),
  `services/quality/review_settings.py`, `tests/unit/test_aa1404_policy_assignee_setting.py`,
  `tests/integration/test_aa1404_migration_537.py`.

## Tradeoffs
- The due date of a rewording row reuses `cis.content.review.due_days` (no second due setting): one rule for every
  assigned Review Queue row.

## Should know
- Class contract (a config row INSERTed into an existing table, no migrate directive). Applied by Infra Migration
  Apply when every job table is idle; then the code PR merges. The code reads the seed when the key is not compiled,
  so a deploy before the apply still routes to the content writer.
- Renumber if 537 is taken at merge: `git grep '537_'` and `"'537'"`, then rerun `scripts/settings/gen_compiled_defaults.py`.
