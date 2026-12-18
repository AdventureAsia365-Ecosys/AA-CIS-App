# AA-1435 (migration part) — the chosen tour cover is served first

Migration-only PR of AA-1435 (MIG-4). The code PR (the "Set as cover" button with undo) keeps its notes in
`AA-1435.md`.

## Decisions
- The choice lives where the photo import sheet already keeps it: `shared.place_photo.photo_kind = 'tour_cover'`
  (CIS 528, one per tour by `place_photo_one_tour_cover_idx`). The photo sync keeps it while the photo stays on its
  tour and clears it when the photo moves or is rejected, so a choice survives every automatic refill. No new column.
- `shared.v_tour_photos` puts that photo first among the tour's Drive photos; every other row keeps 290's order.
  A hand-made tour keeps its picks first (its cover is `manual_facts.cover_photo`, chosen in the content workspace).
- Class contract (a view definition change), placeholder number `NEXT_cis` (tools/github/mig_number.py at ship).

## Changed
- `api/migrations/NEXT_cis_aa1435_tour_cover_choice.sql`: the view, with 505's before/after guard over the tours
  without a chosen cover.
- `tests/integration/test_aa1435_tour_cover_pg.py`: order with and without a choice, unserved choice, hand-made tour,
  guard, re-apply.
- `tests/integration/test_aa1181_hand_made_images_pg.py`: the 505 re-apply test skips once a later file owns the view
  (re-applying 505 would undo this file for every later test).

## Tradeoffs
- A chosen photo that is not served (no large rendition) does not show; the automatic order takes over until it is.
- Place covers (`shared.destinations.cover_image_url`) are not part of this file; see `AA-1435.md`.

## Should know
- On Dev no photo holds `tour_cover` yet (S313 inventory), so the view answers exactly as before on apply.
