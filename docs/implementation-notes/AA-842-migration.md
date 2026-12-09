# AA-842 — migration PR: CIS 535, the AI gateway tracing switches

S309 lane l22 (Claude Code). The migration-only half (MIG-4) of the AA-842 tracing pilot; the code half (spans,
exporter, gateway hooks) is `AA-842.md` in the code PR, which ships after this file is applied on Dev.

## Decisions

- **Three settings, not env vars** (tech lead S279: thresholds and policy switches are administrator-edited
  settings). Area `ai`, platform scope, maker-checker, cache 30 s, enforced:
  - `cis.llm.tracing_enabled` (bool, default **false**): the master switch. Off = no span, nothing exported.
  - `cis.llm.tracing_stages` (list, default `["s1_*", "ops_assist"]`): the stages traced while on. An entry ending in
    `*` is a prefix. The default is the pilot the tech lead approved (S309 G11): the S1 rewrite stages and ops assist.
  - `cis.llm.tracing_sample_pct` (pct 0–100, default 100): the share of the allowed stages' logical calls traced,
    decided once per logical call so a sampled call keeps all its attempt spans.
- **Maker-checker** on all three (the switch sends data to a new AWS store; the stage list widens it).
- **Contract class, no readiness raise**: config rows INSERTed into an existing table. The reader serves the compiled
  defaults (off) while the rows are missing, so nothing changes on apply.
- **The reader ships here** (`shared/llm_client/tracing_settings.py`): the settings lint
  (`tests/unit/test_s279_settings_lint.py`) refuses an enforced key with no reader in code. The code PR carries the
  same file byte for byte (an identical add merges cleanly), so it builds on its own before this PR merges.
- The reader passes the keys as constants (`settings.get(KEY)`) and turns any read error, an unknown key included,
  into "off": the code PR may reach a process whose compiled defaults do not know the keys yet.

## Changed

- `api/migrations/535_aa842_llm_tracing_settings.sql`: three `shared.setting_definition` rows with label and EN + VI
  guide (CIS 416 rule), a post-check, register 535.
- `shared/settings/compiled_defaults.json`: regenerated (`scripts/settings/gen_compiled_defaults.py`).
- `shared/llm_client/tracing_settings.py`: `policy()` → `TracingPolicy(enabled, stages, sample_pct)`, `allows(stage)`.
- Tests: `tests/unit/test_aa842_tracing_settings.py` (compiled shape, guides, reader rules, failures),
  `tests/integration/test_aa842_migration_535.py` (rows, no value row, compiled parity, re-run).

## Tradeoffs

- A stage allow-list by name (with a prefix form) instead of a per-stage column on `shared.llm_role_config`: no DDL,
  one place to read, and the pilot needs only two families. A per-stage column would be a contract DDL on a hot table.
- `sample_pct` is a platform value, not per stage: enough for a pilot; per-stage sampling can be a later JSON key.

## Should know

- Renumbering: `git grep '535_'` and `"'535'"` (this note, the migration, the integration test, the
  `_generated` line of `compiled_defaults.json`).
- Rollback: a new forward migration deleting the keys' value rows, then the keys (after the code PR is reverted).
