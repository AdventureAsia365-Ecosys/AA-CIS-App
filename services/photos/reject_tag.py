"""AA-1480 slice 5b — a rejected photo cannot be read through the photos CDN; an undo opens it again (root
photo-delivery.md 3.4).

The files stay in S3. Each file of a rejected photo gets the object tag ``aa-photo-access=rejected``, which the bucket
policy denies to the CDN (AA-CIS-Infra modules/s3 DenyPhotosCdnReadRejected); then its edge copies are invalidated. An
undo removes the tag and invalidates again, because the edge may keep the refusal for a minute.

A file is tagged when a rejected photo uses it and no live one does: photos with the same bytes share their files
(sync.MD5_STORED_SQL), so rejecting one of two never takes the other one down. A photo that is gone from Google Drive
(status ``gone``) is not live: nothing shows it, so it never keeps a file open. When it comes back, the reconcile step
of that sync opens the file.

``shared.place_photo.cdn_blocked_at`` (CIS 572) is what the database knows about the tags: rejected and NULL = to tag,
not rejected and set = to untag. The reject and undo statements write it in their own transaction, the photo sync
clears it when it stores the files again (a new S3 object has no tag), and it is settled here only after S3 and
CloudFront both answered. So whatever fails is found again by :func:`reconcile`, the last step of every photo_sync job,
which also covers the photos rejected before this slice.

Neither entry point raises: a reject never fails because of S3. A failure is a ``photo_reject_tag_failed`` warning, and
in the nightly run an error of the job, which Content > Photos shows.
"""
from __future__ import annotations

import asyncio
from typing import Any, Optional

import structlog

from services.photos import cdn_invalidation as CI
from services.photos.sync import MAX_CONSECUTIVE_ERRORS, PHOTO_KEY_PREFIX, photo_bucket

logger = structlog.get_logger()

# The two words of the bucket policy (AA-CIS-Infra accounts/aa365/photos_cdn.tf photos_cdn_reject_tag): change both.
TAG_KEY = "aa-photo-access"   # technical-constant: names the S3 object tag
TAG_VALUE = "rejected"        # technical-constant: names the S3 object tag

# One photo at a time over all tasks: whoever tags reads the status under the lock, so the last decision wins.
LOCK_SQL = "SELECT pg_advisory_xact_lock(hashtext('photo_reject_tag'))"
# One reconcile at a time (several sources sync side by side); the second one finds what the first one left.
RECONCILE_LOCK_SQL = "SELECT pg_advisory_lock(hashtext('photo_reject_tag:reconcile'))"
RECONCILE_UNLOCK_SQL = "SELECT pg_advisory_unlock(hashtext('photo_reject_tag:reconcile'))"

_KEYS = "(VALUES ({0}.s3_key_large), ({0}.s3_key_medium), ({0}.s3_key_small), ({0}.s3_key_original))"
_SAME_FILE = "k.s3_key IN (q.s3_key_large, q.s3_key_medium, q.s3_key_small, q.s3_key_original)"
_LIVE = "q.status NOT IN ('rejected', 'gone')"
PHOTO_SQL = "SELECT status, updated_at FROM shared.place_photo WHERE id = $1::uuid"
# The files of one photo (closed: a rejected photo uses the file and no live one does; this photo counts too).
FILES_SQL = f"""
    SELECT DISTINCT k.s3_key,
           EXISTS (SELECT 1 FROM shared.place_photo q WHERE q.status = 'rejected' AND {_SAME_FILE})
           AND NOT EXISTS (SELECT 1 FROM shared.place_photo q WHERE {_LIVE} AND {_SAME_FILE}) AS closed
      FROM shared.place_photo p CROSS JOIN LATERAL {_KEYS.format("p")} AS k(s3_key)
     WHERE p.id = $1::uuid AND k.s3_key IS NOT NULL"""
# Settled only while the row is still the one that was read: a decision or a re-sync made meanwhile stays to do.
SETTLE_SQL = """
    UPDATE shared.place_photo p SET cdn_blocked_at = CASE WHEN v.blocked THEN now() END
      FROM unnest($1::uuid[], $2::timestamptz[], $3::boolean[]) AS v(id, seen, blocked)
     WHERE p.id = v.id AND p.updated_at = v.seen"""
# A rejected photo that shares a file just opened no longer has the tag on all its files.
UNSETTLE_SQL = f"""
    UPDATE shared.place_photo q SET cdn_blocked_at = NULL
     WHERE q.status = 'rejected' AND q.cdn_blocked_at IS NOT NULL
       AND EXISTS (SELECT 1 FROM unnest($1::text[]) AS k(s3_key) WHERE {_SAME_FILE})"""
# Photos to open come first (a live photo that does not load), then the oldest rejected ones. A gone photo with a time
# is not to do while no live photo uses its files; it is found again when it, or a new photo of the same bytes, is live.
PENDING_SQL = f"""
    WITH used AS (SELECT DISTINCT k.s3_key FROM shared.place_photo q CROSS JOIN LATERAL {_KEYS.format("q")} AS k(s3_key)
                   WHERE {_LIVE} AND k.s3_key IS NOT NULL)
    SELECT p.id::text AS id, count(*) OVER () AS total
      FROM shared.place_photo p
     WHERE (p.status = 'rejected' AND p.cdn_blocked_at IS NULL
            AND EXISTS (SELECT 1 FROM {_KEYS.format("p")} AS k(s3_key) WHERE k.s3_key IS NOT NULL
                           AND NOT EXISTS (SELECT 1 FROM used u WHERE u.s3_key = k.s3_key)))
        OR (p.cdn_blocked_at IS NOT NULL
            AND EXISTS (SELECT 1 FROM {_KEYS.format("p")} AS k(s3_key) JOIN used u ON u.s3_key = k.s3_key))
     ORDER BY (p.cdn_blocked_at IS NULL), p.updated_at, p.id
     LIMIT $1"""


def _client() -> Any:
    import boto3
    from botocore.config import Config

    return boto3.client("s3", config=Config(connect_timeout=3, read_timeout=10,
                                            retries={"max_attempts": 2, "mode": "standard"}))


def set_tag(s3: Any, bucket: str, key: str, blocked: bool) -> None:
    """Put the reject tag on one stored file, or take it off; other tags stay. A file that is not in S3 is done."""
    from botocore.exceptions import ClientError

    try:
        tags = s3.get_object_tagging(Bucket=bucket, Key=key).get("TagSet") or []
        rest = [t for t in tags if t["Key"] != TAG_KEY]
        want = rest + ([{"Key": TAG_KEY, "Value": TAG_VALUE}] if blocked else [])
        if want == tags:
            return
        if want:
            s3.put_object_tagging(Bucket=bucket, Key=key, Tagging={"TagSet": want})
        else:
            s3.delete_object_tagging(Bucket=bucket, Key=key)
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") not in ("NoSuchKey", "404"):
            raise


async def _tag_photo(pool: Any, s3: Any, bucket: str, photo_id: str) -> Optional[dict]:
    """Bring the tags of one photo's files in line with its status now; None: the photo has no files."""
    async with pool.acquire() as conn, conn.transaction():
        await conn.execute(LOCK_SQL)
        photo = await conn.fetchrow(PHOTO_SQL, photo_id)
        files = {r["s3_key"]: r["closed"] for r in await conn.fetch(FILES_SQL, photo_id)
                 if r["s3_key"].startswith(PHOTO_KEY_PREFIX)}
        if photo is None or not files:
            return None
        for key, closed in files.items():
            await asyncio.to_thread(set_tag, s3, bucket, key, closed)
    return {"id": photo_id, "seen": photo["updated_at"], "keys": list(files),
            "opened": [k for k, closed in files.items() if not closed],
            "blocked": photo["status"] == "rejected" and all(files.values())}


def _warn(exc: Exception, **fields: Any) -> str:
    error = f"{type(exc).__name__}: {str(exc)[:200]}"
    logger.warning("photo_reject_tag_failed", error=error, **fields)
    return error


async def _apply(pool: Any, photo_ids: list[str], dist: str, s3: Any, cf: Any) -> dict:
    """Tag or untag the files of each photo, invalidate their edge copies once, then settle the rows. Counts, and the
    last error; a photo that failed stays to do."""
    out: dict[str, Any] = {"blocked": 0, "opened": 0, "failed": 0}
    done, in_a_row = [], 0
    s3, bucket = s3 or await asyncio.to_thread(_client), photo_bucket()
    for n, pid in enumerate(photo_ids):
        try:
            one = await _tag_photo(pool, s3, bucket, pid)
            in_a_row = 0
        except Exception as exc:  # noqa: BLE001 — one photo must not stop the others
            out["failed"], out["error"], in_a_row = out["failed"] + 1, _warn(exc, photo_id=pid), in_a_row + 1
            if in_a_row >= MAX_CONSECUTIVE_ERRORS:      # S3 or the grant is out: the next run goes on
                out["not_tried"] = len(photo_ids) - n - 1
                break
            continue
        if one:
            done.append(one)
    if not done:
        return out
    try:
        await CI.invalidate(dist, [k for d in done for k in d["keys"]], cf=cf)
        await pool.execute(SETTLE_SQL, [d["id"] for d in done], [d["seen"] for d in done], [d["blocked"] for d in done])
        await pool.execute(UNSETTLE_SQL, [k for d in done for k in d["opened"]])
    except Exception as exc:  # noqa: BLE001 — the tags are right; the copies at the edge and the rows are done again
        out["failed"], out["error"] = out["failed"] + len(done), _warn(exc, photos=len(done))
        return out
    out["blocked"] = sum(d["blocked"] for d in done)
    out["opened"] = len(done) - out["blocked"]
    logger.info("photo_reject_tagged", **out)
    return out


async def after_decision(pool: Any, photo_ids: list[str], *, s3: Any = None, cf: Any = None) -> Optional[dict]:
    """After a reject or its undo is committed and answered (a FastAPI background task). Never raises. Without
    ``PHOTO_CDN_DISTRIBUTION_ID`` nothing runs here: the photo stays to do for the next photo_sync job."""
    dist = CI.distribution_id()
    if dist is None or not photo_ids:
        return None
    try:
        return await _apply(pool, photo_ids, dist, s3, cf)
    except Exception as exc:  # noqa: BLE001 — the decision is stored; the reconcile step does the rest
        _warn(exc, photos=len(photo_ids))
        return None


async def reconcile(pool: Any, *, limit: int, s3: Any = None, cf: Any = None) -> dict:
    """The photos whose status and tags differ, at most ``limit``: {pending, blocked, opened, failed[, error]}. Never
    raises."""
    dist = CI.distribution_id()
    if dist is None:
        return {"skipped": "not_configured", "failed": 0}
    try:
        async with pool.acquire() as lock:
            await lock.execute(RECONCILE_LOCK_SQL)
            try:
                rows = await lock.fetch(PENDING_SQL, limit)
                pending = rows[0]["total"] if rows else 0
                return {"pending": pending, **await _apply(pool, [r["id"] for r in rows], dist, s3, cf)}
            finally:
                await lock.execute(RECONCILE_UNLOCK_SQL)
    except Exception as exc:  # noqa: BLE001 — the photos of this run are synced already
        return {"failed": 1, "error": _warn(exc)}


__all__ = ["TAG_KEY", "TAG_VALUE", "after_decision", "reconcile", "set_tag"]
