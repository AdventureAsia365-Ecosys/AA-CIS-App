# AA-1480 slice 5b — migration 572

## Decisions
- One column on `shared.place_photo`, not a table: the state belongs to the photo, and S3 cannot list objects by tag.
- A boolean "the files are known to agree" (`cdn_in_sync`), not a time "closed since": with a time, "rejected and empty" meant
  both "never tagged" and "tagged but not settled", and a photo that became live had no way to ask for its own files.
- NULL is "never marked", so the change needs no data update: the photos rejected before the slice are to check by their
  status, and the live ones cost nothing.
- No settings row: the reconcile step uses the existing `cis.photos.sync_max_new_per_run` as its batch size.

## Changed
- `api/migrations/572_aa1480_photo_cdn_blocked_at.sql`.

## Tradeoffs
- No index: a few thousand rows, one read per photo sync.

## Should know
- The file keeps the suffix `_aa1480_photo_cdn_blocked_at.sql` (the tests of the code PR look for it); the column is
  `cdn_in_sync`.
- Applied before the code PR of this slice, which names the column in the reject, assign and sync statements.
