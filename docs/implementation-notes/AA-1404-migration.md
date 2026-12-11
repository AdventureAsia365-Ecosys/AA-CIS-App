# AA-1404 — CIS 537 (migration-only PR, with CIS 536 of AA-1409): the settings cis.content.review.policy_assignee and policy_reword_hint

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
- `services/quality/review_settings.py` names the keys (`POLICY_ASSIGNEE`, `POLICY_ASSIGNEE_CHOICES`, `POLICY_SEED`,
  `CONTENT_PRESET`, `POLICY_REWORD_HINT`, `POLICY_HINT_SEED`), outside `ALL`; the CIS 427 reader check needs the key named by code before the setting exists.
- Same PR as CIS 536 (AA-1409): one batch for the Infra copy and one Migration Apply run.
- Second row (fix pass after the independent review of the code PR): `cis.content.review.policy_reword_hint`, json
  `{"en": <line>, "vi": <line>}`, single approval, impact low, enforced. The hint lists what a tour may offer with
  elephants instead of riding (watch, feed, bathe, walk beside): animal-interaction policy wording the business owner
  may narrow without a deploy, and it had four copies that already disagreed (the API hint, the review page finding
  message, the EN and VI UI strings). Now one value: the code PR reads it (seed fallback
  `review_settings.POLICY_HINT_SEED`), the Settings API checks its shape (English required, one line each, at most
  400 characters).

## Changed
- `api/migrations/537_aa1404_policy_reword_assignee.sql`, `shared/settings/compiled_defaults.json` (regenerated),
  `services/quality/review_settings.py`, `tests/unit/test_aa1404_policy_assignee_setting.py`,
  `tests/integration/test_aa1404_migration_537.py`.

## Tradeoffs
- The due date of a rewording row reuses `cis.content.review.due_days` (no second due setting): one rule for every
  assigned Review Queue row.
- The review page's finding message reads the English line only (its finding messages are English today).

## Should know
- Class contract (a config row INSERTed into an existing table, no migrate directive). Applied by Infra Migration
  Apply when every job table is idle; then the code PR merges. The code reads the seed when the key is not compiled,
  so a deploy before the apply still routes to the content writer.
- Renumber if 537 is taken at merge: `git grep '537_'` and `"'537'"`, then rerun `scripts/settings/gen_compiled_defaults.py`.
