# AA-1393 — CIS 532: the Content + B2B desk preset (migration PR)

The code, the charter and the main notes are in the AA-1393 code PR (`docs/implementation-notes/AA-1393.md`). This PR
only seeds rows.

## Decisions
- A new CIS custom role `custom_content_writer` "Content writer" (based on content_lead), not an edit of
  `custom_content` (CIS 462): whoever holds custom_content keeps it.
- 14 capabilities: custom_content's 18 minus `content.publish`, `master.admin`, `quality.write`, `wave.run`,
  `atoms.write` (a live edit of a published tour's atoms, atomize "all") and `a4.unpublish` (an agency takedown), plus
  `places.read` and `place_cards.review`. Conservative: every capability that publishes, takes down or spends without
  the business owner is left out; an owner can add one back on the Staff page (audited).
- Preset `content_b2b_desk` "Content + B2B desk": CIS custom_content_writer, Booking set `custom_b2b_desk` (bk-094),
  CRM replaced by none, not additive, sort 25.
- `content_ops` relabelled "Content only" only while it still carries the seeded label (an owner's edit is kept).

## Changed
- `api/migrations/532_aa1393_content_desk_preset.sql`, `tests/integration/test_aa1393_migration_532.py`.
- `tests/integration/test_aa1155_migration_465.py`: the seed label of content_ops (the test database applies 532 too).

## Tradeoffs
- A seed fixes the role's capabilities at one point in time; the guard and the test fail if the file drifts.

## Should know
- Ship after the code PR (the resolver drops `places.read` / `place_cards.review` until that code is deployed) and
  apply after Booking bk-094 (the preset apply refuses an unknown Booking custom role with 400).
- Number 532 was given by the orchestrator; renumber to main max + 1 at merge (this file, the test, the SQL header,
  guard messages and the `schema_versions` row).
