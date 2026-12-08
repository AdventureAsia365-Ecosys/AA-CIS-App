# AA-1254 — CIS 531 (migration-only PR): Today queue wait-time settings

Part of AA-1254 (CIS Today page, root ADR 0025 decision 2 rule 5). The code PR that builds Today on these keys is
described in `AA-1254.md`.

## Decisions
- Nine settings in area `today`, int hours 1-720, platform scope, single approval, enforced, one per counted queue of
  the My work tiles: settings to approve 48, compliance exceptions to approve 72, erasure to approve 72, review waiting
  48, supply drafts 72, supply without description 168, AA content drafts 72, compliance holds 48, ops open problems 4.
  The three watch queues (held by policy, place cards, tours without a cover) get no key: a watch row is never late.
- `api/services/today_settings.py` (the keys and `sla_hours`, which falls back to the compiled default) ships in this PR,
  as CIS 524 / 525 did with their settings modules. CI needs it here: the CIS 427 integration test
  `test_every_enforced_cis_key_in_the_table_is_named_by_code` requires a reader in code for every enforced CIS key in the
  table. The code PR carries a byte-identical copy, so the two additions merge cleanly.
- `shared/settings/compiled_defaults.json` is regenerated in this PR (`scripts/settings/gen_compiled_defaults.py`). The
  unit parity test (`test_s279_settings_seed_parity.py`) and the CIS 416 integration test (every row has the compiled
  label and guide) require it in the same PR as the seed. The generated file is byte-identical to the code branch's.

## Changed
- Before this fix round the branch held only the SQL and its integration test, which failed Unit (seed parity),
  Integration (CIS 416 compiled label / guide, CIS 427 named by code) and the notes-present guard.
- Nothing runs differently on apply: no value row is seeded, and nothing on main calls `sla_hours` until the code PR
  merges.

## Tradeoffs
- Ship the reader module here instead of seeding the keys not enforced and flipping them with another migration: one
  migration instead of two, and the module has no caller yet, so it changes no behaviour.
- The migration header still says the code PR regenerates `compiled_defaults.json`. It was left as is because the SQL
  file must stay byte-identical to the Infra copy (`AA-CIS-Infra/db/migrations/cis/`).

## Should know
- Class contract (config rows INSERTed into an existing table): MIG-4, applied by Infra Migration Apply when every job
  table is idle; then the code PR.
- Renumber if 531 is taken at merge: `git grep '531_'` and `'531'` (migration, compiled_defaults `_generated`, the
  integration test, this note, the Infra copy).
- Another settings migration that merges first changes `compiled_defaults.json`: rerun the generator after a rebase.
- Unit shard 1 also failed once on `test_aa875_safe_http.py::test_e2e_redirect_to_noncanonical_numeric_host_is_refused[0]`
  (TimeoutError on the 1 s local test-server connect under CI load). Unrelated to this change; it passes locally.
