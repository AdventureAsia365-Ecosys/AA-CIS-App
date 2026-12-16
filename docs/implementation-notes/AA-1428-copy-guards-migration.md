# AA-1428 — CIS NEXT_cis: prompt version s1_generate v5 (migration only, slice 2, S314)

## Decisions

- One `shared.prompt_version` row for the S1 writer prompt of the code PR (rule 10: the page's own voice; rule 8: an
  excluded meal is a "lunch stop (not included)"). Without it every `s1_generate` call would log `prompt_version` NULL.
- The row goes in before the code (MIG-4). Nothing reads it until the code PR deploys.

## Changed

- `api/migrations/NEXT_cis_aa1428_s1_generate_v5.sql`, `tests/integration/test_aa1428_migration_NEXT_cis.py`.

## Tradeoffs

- The hash is of the prompt text in the code PR. A wording change in review means: regenerate the row here when this file
  is not applied yet, else a new version (v6) in a new file.

## Should know

- The number is a placeholder (`tools/github/mig_number.py` sets it at ship).
- The code PR and its decisions: `docs/implementation-notes/AA-1428-copy-guards.md`.
