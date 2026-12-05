# AA-1279 — CIS 524 (migration-only PR): LLM cost reconciliation settings

Part of AA-1279 part 1 (make AI cost reconciliation trustworthy; root ecosystem audit S300 section 7.1, risk 8, decision
D6 of the S300 capacity review). The code PR that reads these keys is described in `AA-1279.md`.

## Decisions
- Six settings in area `spend`, single approval (like the other spend tolerances,
  `cis.spend.statement_cover_tolerance_*`): tolerance percent (5), noise floor in USD (0.01), nightly window in days
  (7, was the literal 3), the payer-change map (json) and, from the review fix pass, the small-day ratio
  rule: ratio limit (numeric x, default 2) and its floor in USD (0.0005).
- The old rule `|gap| <= max(0.05 USD, 5 %)` is replaced by "a gap below the noise floor is ok, else ok only within the
  percent". A fixed USD tolerance is what let every small day pass (a day 1,924 % off was `ok`).
- Default payer changes: the LLM fallback account (connection `acc3`) changed payer on 2026-11-11 and its own Cost
  Explorer view showed the earlier days again a week later (`trust_after_days: 7`); the main account (`acc2`) moved its
  billing on 2026-12-01 and loses the earlier days in its own view (no `trust_after_days`). Root lessons: "an account that
  leaves a reseller org sees only the days since" and "after a billing transfer the account cannot read the reseller-era
  Cost Explorer".
- `services/llm_cost/reconcile_settings.py` (keys + json shape check + parse) ships in this PR so the settings-lint
  reader check finds a reader for each new key; the code PR carries a byte-identical copy (two identical additions merge
  cleanly).

## Changed
- Nothing runs differently on apply: no value row is seeded; the code PR reads the defaults.

## Tradeoffs
- A json map instead of one setting per account: accounts change payer rarely; one key keeps Platform › Settings short.
- Noise floor 0.01 USD (the audit's suggestion): the smallest gap a person would act on; lower values ring bells on CE
  rounding.

## Should know
- Class contract (config rows INSERTed into an existing table): MIG-4, applied by Infra Migration Apply when every job
  table is idle; then the code PR.
- Renumber if 524 is taken at merge: `git grep '524_'` and `'524'` (migration, compiled_defaults `_generated`, the
  integration test, this note).

## Review fix pass (S305): the small-day ratio rule
- Decision: two more settings, `cis.spend.llm_reconcile_ratio_limit` (numeric, x, 1.5-100, default 2) and
  `cis.spend.llm_reconcile_ratio_floor_usd` (usd, 0-10, default 0.0005). Below the noise floor a day is still a
  mismatch when one figure is at least the limit times the other and the gap is at least the ratio floor.
- Why: the S300 main-account row 1,924 % off cannot be read from here (no DB access in a lane). Its ledger is either
  about 0.0195 USD (11/09, gap about 0.0185, caught by the 0.01 floor alone) or about 0.001 USD (a probe-only day,
  gap about 0.00095, under the 0.01 floor). The ratio rule flags both, so the Done-when item holds whichever day it is.
- Tradeoff: lowering the noise floor to 0.0005 for every day would also have caught it, but then the 5 % rule judges
  every sub-cent day (rounding bells); the ratio rule only fires on days several times off.
