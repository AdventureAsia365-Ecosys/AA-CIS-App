-- Migration 572: AA-1480 slice 5b — shared.place_photo.cdn_blocked_at: which photos have the reject tag on their files.
--
-- Why. A rejected photo becomes unreadable through the photos CDN by an S3 object tag that the bucket policy denies
-- (root docs/architecture/photo-delivery.md 3.4). The tag is written after the reject is committed, so an S3 failure must
-- be found again and retried. S3 cannot list objects by tag; this column is what the database knows about the tags.
--
-- What. One nullable timestamptz column, no default, no index (a few thousand rows, read once per photo sync), no CHECK.
--   rejected     + NULL     = the files still need the tag (every photo rejected before this slice starts here)
--   rejected     + a time   = the files carry the tag and the edge copies are gone
--   not rejected + a time   = the files may still carry the tag: remove it (the undo sets this, then clears it)
--   not rejected + NULL     = nothing to do
-- The photo sync clears it when it stores a photo's files again: a new S3 object has no tag.
-- No data change. No grant change: cis_app holds table-level grants on shared.place_photo, which cover a new column.
-- DM-6.1: no personal data. DM-7.1: no new table.
--
-- Class: CONTRACT (root ADR 0017 decision 3; no migrate directive line): it alters an existing table. Applied on Dev by
-- Infra Migration Apply when every job table is idle (root ADR 0017a), BEFORE the code that names the column deploys.
--
-- Number. Assigned at ship by tools/github/mig_number.py (root).
--
-- Locks. ADD COLUMN (nullable, no default: catalog only) takes ACCESS EXCLUSIVE on shared.place_photo for a moment;
-- lock_timeout 5s. Idempotent, one transaction, self-registering.
--
-- Rollback (a NEW forward migration, after the code that names the column is reverted):
--   ALTER TABLE shared.place_photo DROP COLUMN cdn_blocked_at;

BEGIN;

SET LOCAL lock_timeout = '5s';

ALTER TABLE shared.place_photo ADD COLUMN IF NOT EXISTS cdn_blocked_at timestamptz;

COMMENT ON COLUMN shared.place_photo.cdn_blocked_at IS
    'AA-1480 (CIS 572): when the files of this photo got the S3 tag that stops the photos CDN from reading them. '
    'Rejected and NULL: still to tag. Not rejected and set: still to untag. Written by services/photos/reject_tag.py, '
    'the reject and assign routes and the photo sync.';

INSERT INTO shared.schema_versions (version, applied_at, description)
VALUES ('572', now(), 'AA-1480: shared.place_photo.cdn_blocked_at (which rejected photos are closed on the photos CDN)')
ON CONFLICT (version) DO NOTHING;

COMMIT;
