# AA-1402 part B: settings of the weekly place card sample, CIS migration (S318, lane l11-place-card-sample)

Part B replaces the place card review tile (removed in part A) with a weekly stratified sample of place cards. This note
covers the migration-only PR: the seven settings. The job kind, the draw, the verdict fields of the PATCH and the
exceptions are in `AA-1402.md` (CIS code PR, after this migration is applied).

## Decisions

- **Seven settings, area `content`, single approval, enforced** (tech lead S279: every policy number is a setting):
  `cis.content.place_card_sample.enabled` (kill switch), `.size_per_week` (default 10, 1-100), `.rebuild_error_pct`
  (THE per-stratum exception threshold, default 3 %, 0.5-50), `.min_n` (default 30, 5-200; also the cards per stratum
  of a baseline run), `.window_days` (default 182, 28-730), `.new_card_days` (default 7, 1-60) and
  `.thin_max_facts` (default 2, 0-10). The issue names the first four; the last three are the other numbers of the
  slice that read like policy (the look-back of the verdicts and two stratum definitions).
- **No job kind row**: CIS job kinds are registered in code (`@job_kind`); `shared.job.kind` has only the name CHECK.
- **Contract class** (no directive line): config rows INSERTed into an existing table.
- **Reader module ships here too** (`services/acp_shared/place_card_sample_settings.py`): settings-lint refuses an
  enforced compiled key that no code names. The code PR carries the identical file (identical adds merge clean).

## Changed

- `api/migrations/NEXT_cis_aa1402_place_card_sample_settings.sql` (number given at ship), regenerated
  `shared/settings/compiled_defaults.json`.
- `services/acp_shared/place_card_sample_settings.py` + `tests/unit/test_aa1402_place_card_sample_settings.py`.
- `tests/integration/test_aa1402_migration_NEXT_cis.py`: registered, rows equal the compiled defaults, bounds refused,
  re-run changes nothing.

## Tradeoffs

- Seven settings instead of four: more rows on Platform › Settings, but no policy number left in code.

## Should know

- Applied on Dev by Infra Migration Apply once every job table is idle; the code PR merges after that.
