# AA-1281 — CIS 525 (migration-only PR): weekly golden-subset eval settings

Part of AA-1281 (a weekly golden-subset eval of the tour rewrite, the agency tour writer and the blog writer under a
cost cap; root ecosystem audit section 7.1, risk 9). The code PR that reads these keys is described in `AA-1281.md`.

## Decisions
- Four settings (tech lead S279: every threshold, cap and policy value is an admin-editable setting):
  - `cis.quality.golden_weekly_enabled` (bool, default on): the weekly schedule queues the run.
  - `cis.spend.golden_weekly_cap_usd` (usd 0.05-5, default 1): the most every weekly run of one ISO week may spend,
    read from `shared.llm_call_log` (stage `golden_weekly_eval`). The tech lead approved 1 USD a week (about 4 USD a
    month) on 06/12/2026 because the tour-writing and blog-writing pipelines are still not stable. Max 5 so a typo
    cannot open a large spend.
  - `cis.quality.golden_weekly_items_per_stage` (int 3-10, default 3): fixed samples per writer; the plan file lists
    10 per writer. Its minimum (3) is also the fewest paired samples a verdict needs.
  - `cis.quality.golden_weekly_margin_claims` (numeric 0.5-10, default 4): the non-inferiority margin, the one the
    writer proofs pre-registered.
- Approval `single` for all four (like the other spend tolerances of CIS 524): the tech lead is the only reviewer today.
- `services/writer_proof/weekly_settings.py` (keys + clamped readers that fall back to the compiled default) ships in
  this PR so the settings-lint reader check finds a reader for each new key; the code PR carries a byte-identical copy.

## Changed
- Nothing runs differently on apply: no value row is seeded and nothing on main reads the keys until the code PR.
- Review fix: the cap's description and guide no longer promise that three samples of each writer fit in 1 USD (not measured); they say the cap is split by what each writer's samples cost, a writer that cannot fit enough samples for a verdict is skipped that week, and the Weekly tab shows how many fit. `compiled_defaults.json` regenerated.

## Tradeoffs
- No new table: the weekly runs are rows of `shared.prompt_eval_runs` / `shared.eval_item_result` (so no DM-7.1
  retention row is needed and the existing Eval runs page opens them).
- A weekly cap instead of a per-run cap: a manual first run and the scheduled run of the same week share one budget.

## Should know
- Class contract (config rows INSERTed into an existing table, no migrate directive line): MIG-4, applied by Infra
  Migration Apply when every job table is idle; then the code PR.
- Renumber if 525 is taken at merge: `git grep '525_'` and `'525'` (migration, compiled_defaults `_generated`, the
  integration test `tests/integration/test_aa1281_migration_525.py`, this note).
