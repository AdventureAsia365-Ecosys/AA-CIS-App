# S298 lane l3 — no issue ids in the Platform › Settings and Plans text (CIS 499)

S297 UI evidence (AA-1191 lane, finding F2) showed a plan feature description on Tenant 360 › Subscription that named a
repo job, an issue id and a migration number (`crm.ai_budget_usd_monthly`). The memory rule: user-visible text in every
app never shows an issue id; comments, tests and PRs keep them.

## Decisions

- **Scope = every user-visible setting text**, not only the one feature: 79 CIS setting descriptions named an issue id
  (`Platform > Compliance (AA-1170): ...`, `(AA-789)`, `(AA-1003 R6)`, ...). Labels and guides had none. The two plan
  feature descriptions that named ids or jobs (`crm.ai_budget_usd_monthly`, `ai.budget_addon_usd_monthly`) are
  rewritten in plain words.
- **Mechanical edit, reviewed line by line**: the id and its parentheses go; where the id carried meaning the sentence
  keeps it in words ("the refresh job of AA-1146 part 2" -> "the content refresh job ... once it ships", "the
  pre-AA-792 rule" -> "the earlier rule", "AA-741 phase 3 measured" -> "an earlier measurement found").
- **Session numbers (S285) and migration numbers (CIS 437) in setting text are left**: they are not issue ids and the
  rule names issue ids; rewriting another 40 descriptions is a separate copy pass (follow-up).
- **Guards**: a unit test reads the generated `shared/settings/compiled_defaults.json` (every seed, guide and edit
  block of every migration) and fails on an id in any label, description or guide; the integration test of 499 checks
  the replayed `shared.setting_definition` and `shared.entitlement_feature`; the migration's own post-check refuses to
  apply while any description still names an id.

## Changed

- `api/migrations/499_s298_descriptions_without_issue_ids.sql` (contract), `shared/settings/compiled_defaults.json`
  (regenerated), `tests/unit/test_s298_no_issue_ids_in_setting_text.py`, `tests/integration/test_s298_migration_499.py`.

## Tradeoffs

- MIG-4 deviation (the 424 / 427 / 460 / 468 precedent): migration and regenerated compiled defaults in one PR, because
  the seed-parity test binds them. The reader serves the new text from the compiled defaults as soon as the image is
  deployed; the rows follow on the Migration Apply.

## Should know

- The CRM's own setting descriptions (AA-Partner `compiled_defaults.json`) hold no issue id today; the AA-Partner PR of
  this lane adds the same guard there.
- The post-check scans every row on apply: a description added on Dev by hand with an id would stop 499 (none exists
  in the migrations).
