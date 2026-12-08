# AA-1393 — CIS 532: the Content + B2B desk preset (migration PR)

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
  get. `custom_content` is left as it is (first draft of this round granted it photos.bulk; dropped: 462's own guard
  wants exactly 18 seeded rows and the integration tests re-apply 462; the staff member holds content_ops, i.e. the
  built-in content_lead, which keeps photos.bulk in code). A
  custom_content holder loses the bulk photo jobs; an owner can add photos.bulk on the Staff page (audited).
- Preset `content_b2b_desk` "Content + B2B desk": CIS custom_content_writer, Booking set `custom_b2b_desk` (bk-092),
  CRM replaced by none, not additive, sort 25.
- `content_ops` relabelled "Content only" only while it still carries the seeded label (an owner's edit is kept).

## Changed
- `api/migrations/532_aa1393_content_desk_preset.sql`, `tests/integration/test_aa1393_migration_532.py`.
- `tests/integration/test_aa1155_migration_465.py`: the seed label of content_ops (the test database applies 532 too).

## Tradeoffs
- A seed fixes the role's capabilities at one point in time; the guard and the test fail if the file drifts.

## Should know
- Ship order (strict, stated in the file header too): (1) deploy the CIS code PR and the Booking PR; (2) DB Migrate
  bk-092 and this file; (3) View as the preset; (4) apply the preset. Under the old CIS code the Content writer
  (`review.act` without `content.publish`) publishes through Review Queue approve, promote, a draft's publish and the
  S1 auto publish while the two-person switch is off, and the resolver drops `places.read` / `place_cards.review`;
  under the old Booking code the B2B desk reads the masked supplier bank list. The preset apply refuses an unknown
  Booking custom role with 400, so bk-092 comes before the preset.
- Squash-merge message: describe the final behaviour. Commit 9b416da2a's subject says "custom_content keeps the bulk
  photo jobs"; the next commit reverses it: custom_content does NOT get `photos.bulk` (left as CIS 462 seeded it).
- Number: first given as 532; renumbered to 531 = main max + 1 (530) in fix round 1; back to 532 at merge, after
  CIS 531 (AA-1254, the Today queue SLA settings, PR #1849). If another lane merges 532 first,
  renumber to main max + 1 at merge (this file, the test, the SQL header, guard messages, `migration:532` tags and the
  `schema_versions` row).
