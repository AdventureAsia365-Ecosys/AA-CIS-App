# AA-1488 — the note of a waiting row

## Decisions
- What a person has to check is written on the waiting record, not in a file beside CIS (tech lead, S328).
- Review Queue: `review_queue.reviewer_notes`, which the list already returned and no page showed. No migration.
- Duplicate Review: the key `staff_note` of the staged row's payload, beside `twice_in_file`. No migration: the tour
  made from a row takes named fields only, so the note never reaches a tour (tested).
- Rights: `review.act` for a review, `content.write` for a staged row (the rights of their decisions).

## Changed
- `api/routers/admin_pipeline/staff_notes.py`: `POST /admin/review-queue/{id}/note`, `POST /admin/upload-staging/{id}/note`.
- `GET /admin/upload-staging/{batch_id}`: `staff_note` per row.
- `frontend/app/admin/_components/StaffNote.tsx`: the note in the list, the review page and the comparison of a row.

## Tradeoffs
- The note ends with its row: a decided staged row is deleted and a new draft opens a new review. The audit rows
  `review.note_set` and `upload_staging.note_set` keep the text.
- The last save wins when two people edit one note; both texts are in the audit log.

## Should know
- A reject note, an automatic close, a tour that leaves the catalogue and a day publish add their text under the note.
- The list shows the note on pending rows only; on a closed row it can hold the reason it was closed.
