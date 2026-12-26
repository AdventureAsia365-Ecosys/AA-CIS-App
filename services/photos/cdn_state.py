"""AA-1480 slice 5b — ``shared.place_photo.cdn_in_sync`` (CIS 572): do the files of this photo agree with the photo
statuses on the photos CDN? One rule for every writer:

    Whatever can change who may read a file writes ``cdn_in_sync = false`` and ``updated_at = now()`` on a photo that
    uses the file, in the same transaction and before any S3 call. Only services/photos/reject_tag.py writes true:
    after it read the statuses under its lock and S3 and CloudFront both answered, and only on a row that did not
    change since that read.

So a file that may be wrong always has a photo that says so, whatever stops half-way. The writers:

    a reject, its undo              the photo (api/routers/admin_photos.py, services/photos/place_decisions.py)
    gone from Drive, back again     the photo (sync.MARK_GONE_SQL, sync.UPSERT_SQL)
    stored files taken by md5       the photo that takes them (sync.UPSERT_SQL)
    a photo gets other files        the photo and every photo that shared its old ones (sync.UPSERT_SQL)
    files stored again              every photo that uses them, before the first S3 write (:func:`storing`)
    the 960 w file made later       the photo when it was rejected or stored meanwhile (photo_medium_backfill)

The files a photo leaves have no row afterwards, so nothing can close them later. A rejected photo that is still to
check therefore keeps its files until the check has closed them (:data:`REJECT_WAITS_SQL`, sync._Run.renditions).

NULL = no writer ever marked the photo: its files carry no tag, which is right unless the photo is rejected (the ones
rejected before this slice). A status change marks only its own photo: that photo still uses the file, so it stands for
it, and one check of the file reads the statuses of all of them.
"""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator, Awaitable, Callable, TypeVar

import asyncpg

T = TypeVar("T")
DEADLOCK_TRIES = 3   # technical-constant: Postgres ends one of two; the other is then done

# The photos whose files are to check ({0}: the row's alias).
TO_CHECK = "NOT coalesce({0}.cdn_in_sync, {0}.status <> 'rejected')"

# $1 photo ids.
MARK_SQL = "UPDATE shared.place_photo SET cdn_in_sync = false, updated_at = now() WHERE id = ANY($1::uuid[])"
# $1 the Drive file id: is the photo rejected, with files nobody checked yet?
REJECT_WAITS_SQL = f"""SELECT 1 FROM shared.place_photo p
                        WHERE p.drive_file_id = $1 AND p.status = 'rejected' AND {TO_CHECK.format("p")}"""
# $1 the Drive file id, $2 the file stem: the photo and every photo that uses a file about to be written.
MARK_STEM_SQL = """
    UPDATE shared.place_photo SET cdn_in_sync = false, updated_at = now()
     WHERE drive_file_id = $1 OR starts_with(s3_key_large, $2 || '-') OR starts_with(s3_key_medium, $2 || '-')
        OR starts_with(s3_key_small, $2 || '-') OR starts_with(s3_key_original, $2 || '-')"""
# Held by the sync while it writes the files of a stem; the tag step only tries it (shared) and leaves the photo to do.
STORE_LOCK_SQL = "SELECT pg_advisory_lock(hashtext('photo_store'), hashtext($1))"
STORE_UNLOCK_SQL = "SELECT pg_advisory_unlock(hashtext('photo_store'), hashtext($1))"
TRY_STEMS_SQL = """SELECT bool_and(pg_try_advisory_xact_lock_shared(hashtext('photo_store'), hashtext(s)))
                     FROM unnest($1::text[]) AS s"""


def stem(key: str) -> str:
    """``photos/<slug>/<drive file id>`` of a stored key: the part its four files share."""
    return key.rpartition("-")[0]


@asynccontextmanager
async def storing(conn: Any, file_id: str, file_stem: str) -> AsyncIterator[None]:
    """Around the S3 writes of a photo, also one without a row when the run read its rows: another run may have stored
    it since, and a person rejected it. A new S3 object has no tag, so the photos are marked first;
    no tag step can settle one of them before the writes are over, also when the worker dies (the lock belongs to the
    session of ``conn``, which is not in a transaction here)."""
    await conn.execute(STORE_LOCK_SQL, file_stem)
    try:
        await again_after_deadlock(lambda: conn.execute(MARK_STEM_SQL, file_id, file_stem))
        yield
    finally:
        await conn.execute(STORE_UNLOCK_SQL, file_stem)


async def again_after_deadlock(work: Callable[[], Awaitable[T]]) -> T:
    """Do ``work`` (one statement, or one whole transaction, so nothing of it is left) again when Postgres ended it to
    break a deadlock: photos that share files are marked together, in no fixed order."""
    for _ in range(DEADLOCK_TRIES - 1):
        try:
            return await work()
        except asyncpg.DeadlockDetectedError:
            continue
    return await work()


async def run_to_end(func: Callable, *args: Any) -> Any:
    """``asyncio.to_thread``, but a cancelled task waits for its thread: the lock around an S3 write must not be
    released while the thread still writes."""
    work = asyncio.ensure_future(asyncio.to_thread(func, *args))
    try:
        return await asyncio.shield(work)
    except asyncio.CancelledError:
        await asyncio.wait({work})
        raise


__all__ = ["MARK_SQL", "REJECT_WAITS_SQL", "TO_CHECK", "TRY_STEMS_SQL", "again_after_deadlock", "run_to_end", "stem",
           "storing"]
