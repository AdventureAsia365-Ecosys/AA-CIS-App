# AA-1452 — place cover choice: the migration (CIS 562)

Migration-only PR (MIG-4) of AA-1452; the code PR's notes are `AA-1452.md`.

## Decisions
- The choice lives on the place: `shared.destinations.cover_photo_id` (FK to `shared.place_photo`, ON DELETE SET NULL)
  with `cover_chosen_by` and `cover_chosen_at`; a CHECK keeps who and when with every choice, a UNIQUE partial index
  keeps one place per photo (and serves the clear trigger's lookup).
- Not a `photo_kind` value (the issue's first idea, the AA-1435 pattern): `photo_kind` holds the photo import sheet's
  role (country cover, tour cover, article photo), one per photo, so a place choice there would have to refuse a tour's
  cover photo or take its role away. A column on the place keeps both roles and holds who and when.
- The clear rule is a trigger (`place_photo_place_cover_clear`, AFTER UPDATE OF destination_id, status): when the
  chosen photo leaves the place, is hidden (rejected) or gone, the choice is emptied. Seven code paths write
  `place_photo.destination_id` / `status` (photo sync, photo and folder assign, place decisions, destination match,
  place recheck, merges); one trigger covers them all and any later one.
- `shared.v_destination_photos` puts the chosen photo first, then 290's order; every refill reads position 1, so the
  refill keeps the choice with no change to the refill code.
- Class contract (ALTER of an existing table, a constraint, a trigger, a view change): applied by Infra Migration Apply.

## Changed
- `api/migrations/562_aa1452_place_cover_choice.sql` (number placeholder: `tools/github/mig_number.py` renumbers it at
  ship; the test and this note name it).
- `tests/integration/test_aa1452_place_cover_pg.py`: order, clear trigger (unlink, hide, gone, move), CHECK, unique
  index, re-apply, guard.

## Tradeoffs
- The trigger does not write an audit row: the action that unlinked or hid the photo writes its own; the place's cover
  audit (`photo_place_cover.chosen`) only holds what a person chose.

## Should know
- The file's guard hashes the whole view before and after; on Dev no place holds a choice when it runs, so the view
  answers exactly as before.
- Rollback is a forward migration (290's view, drop trigger and function, then drop the columns), after the code PR is
  reverted.
