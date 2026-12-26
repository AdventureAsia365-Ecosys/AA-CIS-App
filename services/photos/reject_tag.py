"""AA-1480 slice 5b — a rejected photo cannot be read through the photos CDN; an undo opens it again (root
photo-delivery.md 3.4).

The files stay in S3. Each file of a rejected photo gets the object tag ``aa-photo-access=rejected``, which the bucket
policy denies to the CDN (AA-CIS-Infra modules/s3 DenyPhotosCdnReadRejected); then its edge copies are invalidated. An
undo removes the tag and invalidates again, because the edge may keep the refusal for a minute.

A file is tagged when a rejected photo uses it and no live one does: photos with the same bytes share their files
(sync.MD5_STORED_SQL), so rejecting one of two never takes the other one down. A photo that is gone from Google Drive
(status ``gone``) is not live: nothing shows it, so it never keeps a file open. When it comes back, the reconcile step
of that sync opens the file.

``shared.place_photo.cdn_in_sync`` (CIS 572) says which photos to check: whoever changes a status or a file marks the
photo first (services/photos/cdn_state.py has the rule and the writers), and only this module settles it, after S3 and
CloudFront both answered and only when the row did not change since its status was read. So whatever fails is found
again by :func:`reconcile`, the last step of every photo_sync job, which also covers the photos rejected before this
slice. A checked photo is settled whatever came out: a rejected one that shares its files with a live one is done, and
the live one marks itself when that ends.

What it takes from the database pool: one connection a process (:func:`_turn`, taken before the connection), for one
photo at most ``LOCK_WAIT`` + ``S3_BUDGET_S`` + one S3 call, about half of the 60 s after which RDS ends an idle
transaction and its lock with it.

Neither entry point raises: a reject never fails because of S3. A failure is a ``photo_reject_tag_failed`` warning, and
in the nightly run an error of the job, which Content > Photos shows.
"""
from __future__ import annotations

import asyncio
import math
import time
import weakref
from typing import Any, Optional

import structlog

from services.photos import cdn_invalidation as CI
from services.photos.cdn_state import TO_CHECK, TRY_STEMS_SQL, run_to_end, stem
from services.photos.sync import MAX_CONSECUTIVE_ERRORS, PHOTO_KEY_PREFIX, photo_bucket

logger = structlog.get_logger()

# The two words of the bucket policy (AA-CIS-Infra accounts/aa365/photos_cdn.tf photos_cdn_reject_tag): change both.
TAG_KEY = "aa-photo-access"   # technical-constant: names the S3 object tag
TAG_VALUE = "rejected"        # technical-constant: names the S3 object tag

# One photo at a time over all processes: whoever tags reads the statuses under the lock, so the last decision wins.
LOCK_WAIT = "5s"       # technical-constant: then the photo stays to do
LOCK_TIMEOUT_SQL = f"SET LOCAL lock_timeout = '{LOCK_WAIT}'"
LOCK_SQL = "SELECT pg_advisory_xact_lock(hashtext('photo_reject_tag'))"
S3_BUDGET_S = 15.0     # technical-constant: no S3 call for a photo starts later; one call takes 13 s at most (_client)

_KEYS = "(VALUES ({0}.s3_key_large), ({0}.s3_key_medium), ({0}.s3_key_small), ({0}.s3_key_original))"
_SAME_FILE = "k.s3_key IN (q.s3_key_large, q.s3_key_medium, q.s3_key_small, q.s3_key_original)"
PHOTO_SQL = f"SELECT updated_at, {TO_CHECK.format('p')} AS to_check FROM shared.place_photo p WHERE p.id = $1::uuid"
# The files of one photo (closed: a rejected photo uses the file and no live one does; this photo counts too).
FILES_SQL = f"""
    SELECT DISTINCT k.s3_key,
           EXISTS (SELECT 1 FROM shared.place_photo q WHERE q.status = 'rejected' AND {_SAME_FILE})
           AND NOT EXISTS (SELECT 1 FROM shared.place_photo q
                            WHERE q.status NOT IN ('rejected', 'gone') AND {_SAME_FILE}) AS closed
      FROM shared.place_photo p CROSS JOIN LATERAL {_KEYS.format("p")} AS k(s3_key)
     WHERE p.id = $1::uuid AND k.s3_key IS NOT NULL"""
# Only while the row is still the one that was read: a decision or a re-sync made meanwhile stays to do.
SETTLE_SQL = """
    UPDATE shared.place_photo p SET cdn_in_sync = true FROM unnest($1::uuid[], $2::timestamptz[]) AS v(id, seen)
     WHERE p.id = v.id AND p.updated_at = v.seen RETURNING p.id::text AS id"""
# Live photos first (they may not load), then the rejected ones, then the ones gone from Google Drive.
PENDING_SQL = f"""
    SELECT p.id::text AS id, count(*) OVER () AS total FROM shared.place_photo p WHERE {TO_CHECK.format("p")}
     ORDER BY (p.status = 'gone'), (p.status = 'rejected'), p.updated_at, p.id LIMIT $1"""

_turns: "weakref.WeakKeyDictionary[Any, asyncio.Semaphore]" = weakref.WeakKeyDictionary()


def _turn() -> asyncio.Semaphore:
    """One run at a time in this process (one per event loop, like render.decode_budget). It is taken before a
    connection, so any number of rejects waits without holding one."""
    return _turns.setdefault(asyncio.get_running_loop(), asyncio.Semaphore(1))


def _client() -> Any:
    import boto3
    from botocore.config import Config

    # one attempt: a call that fails is tried again with the photo, by the next reconcile
    return boto3.client("s3", config=Config(connect_timeout=3, read_timeout=10,
                                            retries={"total_max_attempts": 1, "mode": "standard"}))


def _in_time(until: float) -> None:
    if time.monotonic() >= until:
        raise TimeoutError(f"S3 took more than {S3_BUDGET_S:g} s for one photo")


def set_tag(s3: Any, bucket: str, key: str, blocked: bool, until: float = math.inf) -> None:
    """Put the reject tag on one stored file, or take it off; other tags stay. A file that is not in S3 is done. No
    call starts after ``until`` (monotonic)."""
    from botocore.exceptions import ClientError

    _in_time(until)
    try:
        tags = s3.get_object_tagging(Bucket=bucket, Key=key).get("TagSet") or []
        rest = [t for t in tags if t["Key"] != TAG_KEY]
        want = rest + ([{"Key": TAG_KEY, "Value": TAG_VALUE}] if blocked else [])
        if want == tags:
            return
        _in_time(until)
        if want:
            s3.put_object_tagging(Bucket=bucket, Key=key, Tagging={"TagSet": want})
        else:
            s3.delete_object_tagging(Bucket=bucket, Key=key)
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") not in ("NoSuchKey", "404"):
            raise


def _set_tags(s3: Any, bucket: str, files: dict[str, bool]) -> None:
    until = time.monotonic() + S3_BUDGET_S
    for key, closed in files.items():
        set_tag(s3, bucket, key, closed, until)


async def _tag_photo(pool: Any, s3: Any, bucket: str, photo_id: str) -> Optional[dict]:
    """Bring the tags of one photo's files in line with the statuses now. None: nothing to check, or the sync is
    writing one of the files (the photo stays to do)."""
    async with pool.acquire() as conn, conn.transaction():
        await conn.execute(LOCK_TIMEOUT_SQL)
        await conn.execute(LOCK_SQL)
        photo = await conn.fetchrow(PHOTO_SQL, photo_id)     # before the statuses: a later change is not settled
        if photo is None or not photo["to_check"]:
            return None
        files = {r["s3_key"]: r["closed"] for r in await conn.fetch(FILES_SQL, photo_id)
                 if r["s3_key"].startswith(PHOTO_KEY_PREFIX)}
        if files:
            if not await conn.fetchval(TRY_STEMS_SQL, sorted({stem(k) for k in files})):
                return None
            await run_to_end(_set_tags, s3, bucket, files)
    return {"id": photo_id, "seen": photo["updated_at"], "keys": list(files), "closed": any(files.values())}


def _warn(exc: Exception, **fields: Any) -> str:
    error = f"{type(exc).__name__}: {str(exc)[:200]}"
    logger.warning("photo_reject_tag_failed", error=error, **fields)
    return error


async def _apply(pool: Any, photo_ids: list[str], dist: str, s3: Any, cf: Any) -> dict:
    """Tag or untag the files of each photo, invalidate their edge copies once, then settle the rows: {checked, closed
    (of them: with a file nobody may read), failed[, error, not_tried]}. A photo that failed stays to do."""
    out: dict[str, Any] = {"checked": 0, "closed": 0, "failed": 0}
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
        settled = {r["id"] for r in await pool.fetch(SETTLE_SQL, [d["id"] for d in done], [d["seen"] for d in done])}
    except Exception as exc:  # noqa: BLE001 — the tags are right; the copies at the edge and the rows are done again
        out["failed"], out["error"] = out["failed"] + len(done), _warn(exc, photos=len(done))
        return out
    out["checked"], out["closed"] = len(settled), sum(d["closed"] for d in done if d["id"] in settled)
    logger.info("photo_reject_tagged", **out)
    return out


async def after_decision(pool: Any, photo_ids: list[str], *, s3: Any = None, cf: Any = None) -> Optional[dict]:
    """After a reject or its undo is committed and answered (a FastAPI background task). Never raises. Without
    ``PHOTO_CDN_DISTRIBUTION_ID`` nothing runs here: the photo stays to do for the next photo_sync job."""
    dist = CI.distribution_id()
    if dist is None or not photo_ids:
        return None
    try:
        async with _turn():
            return await _apply(pool, photo_ids, dist, s3, cf)
    except Exception as exc:  # noqa: BLE001 — the decision is stored; the reconcile step does the rest
        _warn(exc, photos=len(photo_ids))
        return None


async def reconcile(pool: Any, *, limit: int, s3: Any = None, cf: Any = None) -> dict:
    """Check the photos to check, at most ``limit``: {pending (before this run), checked, closed, failed[, error]}.
    Never raises."""
    dist = CI.distribution_id()
    if dist is None:
        return {"skipped": "not_configured", "failed": 0}
    try:
        async with _turn():         # several sources sync side by side: the second one finds what the first one left
            rows = await pool.fetch(PENDING_SQL, limit)
            return {"pending": rows[0]["total"] if rows else 0,
                    **await _apply(pool, [r["id"] for r in rows], dist, s3, cf)}
    except Exception as exc:  # noqa: BLE001 — the photos of this run are synced already
        return {"failed": 1, "error": _warn(exc)}


__all__ = ["TAG_KEY", "TAG_VALUE", "after_decision", "reconcile", "set_tag"]
