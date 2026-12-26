# AA-1480 slice 5b — migration 572

## Decisions
- One column on `shared.place_photo`, not a table: the state belongs to the photo, and S3 cannot list objects by tag.
- No settings row: the reconcile step uses the existing `cis.photos.sync_max_new_per_run` as its batch size.

## Changed
- `api/migrations/572_aa1480_photo_cdn_blocked_at.sql`.

## Tradeoffs
- No index: a few thousand rows, one read per photo sync.

## Should know
- Applied before the code PR of this slice, which names the column in the reject, assign and sync statements.
