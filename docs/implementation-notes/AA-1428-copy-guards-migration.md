# AA-1428 — CIS NEXT_cis: the copy check modes and prompt version s1_generate v5 (migration only, slice 2, S314)

## Decisions

- **The two copy checks are a policy switch, so each has a setting** (review of the code PR): `cis.quality_modes.
  a1_source_wording` (enforce, shadow, off; default enforce) and `cis.quality_modes.a1_meal_promise` (redraft, shadow,
  off; default redraft). Platform scope, maker-checker, evidence required. An administrator can turn a check that
  misfires to report-only without a deploy.
- The reader `services/quality/copy_guard_modes.py` ships here with the seed: the settings lint refuses a seeded key no
  code names. Nothing calls it until the code PR deploys.
- One `shared.prompt_version` row for the S1 writer prompt of the code PR (rule 10: the page's own voice; rule 8: an
  excluded meal is a "lunch stop (not included)"). Without it every `s1_generate` call would log `prompt_version` NULL.
- The rows go in before the code (MIG-4).

## Changed

- `api/migrations/NEXT_cis_aa1428_s1_copy_guards.sql`, `shared/settings/compiled_defaults.json` (generated),
  `services/quality/settings_keys.py` (`A1_COPY_CHECKS` in `ALL_KEYS`), `services/quality/copy_guard_modes.py` (new).
- `scripts/settings/gen_compiled_defaults.py` also reads a file with a placeholder number, so such a branch passes
  the seed parity test before its number is assigned.
- Tests: `tests/integration/test_aa1428_migration_NEXT_cis.py`, `tests/unit/quality/test_aa1428_copy_guard_modes.py`.

## Tradeoffs

- The hash is of the prompt text in the code PR. A wording change in review means: regenerate the row here when this file
  is not applied yet, else a new version (v6) in a new file.

## Should know

- The two keys move the change-control `gates` sha to `cce51fc5362f3d39`: the lock is accepted by the orchestrator, not
  by this lane, on this branch and before the push (`python -m services.quality.change_control --accept gates --evidence
  ... --refs AA-1428`). Until then `tests/unit/test_aa1052_change_control.py` fails two tests. It is not a parity change:
  the checks act once the code PR deploys. Assigning the number does not move the sha. The code PR moves another
  component, `prompt_registry`, and needs its own accept.
- The number is a placeholder (`tools/github/mig_number.py` sets it at ship and regenerates `compiled_defaults.json`).
- `copy_guard_modes.py` is in the code PR too, byte for byte the same, so that its branch runs on its own. After this PR
  merges, taking main into that branch leaves the file out of its diff.
- The code PR and its decisions: `docs/implementation-notes/AA-1428-copy-guards.md`.
