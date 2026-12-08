# AA-1393 — CIS 531: the Content + B2B desk preset (migration PR)

The code, the charter and the main notes are in the AA-1393 code PR (`docs/implementation-notes/AA-1393.md`). This PR
only seeds rows.

## Decisions
- A new CIS custom role `custom_content_writer` "Content writer", not an edit of `custom_content` (CIS 462): whoever
  holds custom_content keeps it.
- **Based on `content`**, not `content_lead` (fix round 1). `admin_users.role` stores the role's `based_on` for its
  holder; authorisation never falls back to it, but the Staff page shows "based on …" and code that reads the column
  or `based_on` (Booking does for e-mails) would treat her as a content lead. `content` is the built-in role that
  writes and never publishes, which is what the charter says she is.
- 12 capabilities: custom_content's 18 minus `content.publish`, `master.admin`, `quality.write`, `wave.run`,
  `atoms.write` (a live edit of a published tour's atoms, atomize "all"), `a4.unpublish` (an agency takedown),
  `tenant.read` (every agency's plan price, overage and LLM cost through `sees_tenant_money`) and
  `tenant_content.read` (every agency's pieces), plus `places.read` and `place_cards.review`. Neither tenant read is
  needed to write tours or work the B2B desk; the built-in `content` role works without them. Conservative: every
  capability that publishes, takes down, spends or reads other agencies' money or text is left out; an owner can add
  one back on the Staff page (audited).
- `photos.write` is per photo only from the code PR on: the bulk photo jobs (Drive sync, its schedule, the rendition
  backfill, the destination match, the import sheet) move to the new `photos.bulk`, which the writer role does not
  get. `custom_content` gains `photos.bulk` here so it keeps the jobs it had through photos.write (only when it still
  holds photos.write; nothing else of custom_content changes).
- Preset `content_b2b_desk` "Content + B2B desk": CIS custom_content_writer, Booking set `custom_b2b_desk` (bk-092),
  CRM replaced by none, not additive, sort 25.
- `content_ops` relabelled "Content only" only while it still carries the seeded label (an owner's edit is kept).

## Changed
- `api/migrations/531_aa1393_content_desk_preset.sql`, `tests/integration/test_aa1393_migration_531.py`.
- `tests/integration/test_aa1155_migration_465.py`: the seed label of content_ops (the test database applies 531 too).
- `tests/integration/test_aa1155_migration_462.py`: compares only the rows 462 wrote (`created_by = 'migration:462'`),
  since 531 adds photos.bulk to custom_content and the test database applies every migration.

## Tradeoffs
- A seed fixes the role's capabilities at one point in time; the guard and the test fail if the file drifts.
- Between the code deploy and this apply, custom_content cannot start the bulk photo jobs (the code needs photos.bulk,
  the row is not there yet). Dev only, minutes; the order code first is still required (below).

## Should know
- Ship after the code PR (the resolver drops `places.read` / `place_cards.review` / `photos.bulk` until that code is
  deployed; and under the old code `review.act` still publishes for a custom role while the two-person switch is off)
  and apply after Booking bk-092 (the preset apply refuses an unknown Booking custom role with 400).
- Number: first given as 532; renumbered to 531 = main max + 1 (530) in fix round 1. If another lane merges 531 first,
  renumber to main max + 1 at merge (this file, the test, the SQL header, guard messages, `migration:531` tags and the
  `schema_versions` row).
