# AA-1409 — CIS 536 (migration-only PR): the setting cis.content.review.expire_live_days

Part of AA-1409 (close outdated Review Queue rows once a newer version of the tour is live). The code PR is described
in `AA-1409.md`.

## Decisions
- One setting, area content, platform scope, single approval (no money involved), enforced:
  `cis.content.review.expire_live_days`, int days 0-90, default 0. 0 = off: the daily pass runs the step as a dry run
  and records how many rows it would close; the tech lead reads that count before setting a value. Only
  administrators change it (Platform › Settings needs `settings.write`, admin role only).
- `services/quality/review_settings.py` names the key (`EXPIRE_LIVE_DAYS`, its own `EXPIRE_SEED`), outside `ALL` so the
  CIS 533 five stay as they are; the CIS 427 reader check needs the key named by code before the setting exists.

## Changed
- `api/migrations/536_aa1409_review_expire_live_setting.sql`, `shared/settings/compiled_defaults.json` (regenerated),
  `services/quality/review_settings.py`, `tests/unit/test_aa1409_review_expire_setting.py`,
  `tests/integration/test_aa1409_migration_536.py`.

## Tradeoffs
- A setting row instead of a code constant: the threshold is policy (tech lead S279), so it is admin-editable,
  audited, with an EN + VI guide.

## Should know
- Class contract (a config row INSERTed into an existing table, no migrate directive): copied to
  `AA-CIS-Infra/db/migrations/cis/` by the bot, applied by Infra Migration Apply when every job table is idle (root ADR
  0017a); then the code PR merges.
- Nothing runs differently on apply: no code on main reads the key yet.
- Renumber if 536 is taken at merge: `git grep '536_'` and `"'536'"` (the SQL, `compiled_defaults.json` `_generated`,
  the migration test, these notes), then rerun `scripts/settings/gen_compiled_defaults.py`.
