"""AA-1452 (S320) — the cover photo a person chooses for a place from the place's own photos, and its undo.

The choice is ``shared.destinations.cover_photo_id`` with who (``cover_chosen_by``) and when (``cover_chosen_at``)
(CIS 562). ``shared.v_destination_photos`` serves the chosen photo as position 1, and the automatic refill
(services/photos/sync.py ``fill_destination_covers``: the photo sync, the destination match, the folder and photo
assigns, the place recheck) writes position 1 into ``cover_image_url``, so a refill keeps the choice. A trigger of the
migration empties the choice when the photo leaves the place, is hidden (rejected) or gone, for every writer of
``shared.place_photo``; the automatic order then takes over at the next refill.

A choice writes the stored cover at once (``cover_image_url`` is what TripPlanner, the agency pages and the pool cover
chain read), even over a cover someone set by hand outside the photo library: staff chose this photo. The stored cover
from before the first choice is kept in the audit row (``auto_url``) and carried along while choices follow each other;
going back to no choice puts it back and then runs the refill rule for that place, so an undo restores the previous
cover exactly.

A choice also pins the chosen photo to the place: its ``destination_match_source`` becomes ``'manual'``, the CIS 303
mark of a place a person set, which every automatic writer leaves alone (the photo sync's re-match and tour-change
rules, the place recheck's move; the destination match and the photo place matcher only fill an empty place). So only
a person ends a choice: unlinking, moving or hiding the photo. The source the photo had is kept in the audit row
(``pinned_from``); when the choice moves to another photo or back to the automatic cover, a photo the choice pinned from
``'auto'`` gets ``'auto'`` again (only while it is still at the place and still pinned), so the matchers own it again.

Undo is a second choice: the caller sends the previous photo id (or null: the automatic cover again) with the photo
it expects to replace, so an undo never overwrites someone else's newer choice (409 ``cover_changed``).
"""
from __future__ import annotations

from typing import Optional

import structlog

from services.photos import urls as photo_urls

logger = structlog.get_logger()

PLACE_SQL = """SELECT d.id::text AS destination_id, d.name, d.country, d.duplicate_of::text AS duplicate_of,
                      d.cover_image_url, d.cover_photo_id::text AS chosen_photo_id, d.cover_chosen_by AS chosen_by,
                      d.cover_chosen_at AS chosen_at
                 FROM shared.destinations d WHERE d.id = $1::uuid"""
# The place's matched photos: the chosen one first, then the view's order (hand matches, file name). ``served``: a
# large rendition exists (only a served photo can be shown, so only it can be chosen).
PHOTOS_SQL = """
    SELECT p.id::text AS photo_id, p.file_name, p.place_label, (p.id = d.cover_photo_id) AS chosen,
           (p.s3_key_large IS NOT NULL) AS served, (p.s3_key_small IS NOT NULL) AS has_small
      FROM shared.place_photo p
      JOIN shared.destinations d ON d.id = p.destination_id
     WHERE p.destination_id = $1::uuid AND p.status = 'matched'
     ORDER BY (p.id = d.cover_photo_id) DESC NULLS LAST, (p.match_source = 'manual') DESC, p.file_name, p.id"""
COVER_SQL = """SELECT v.photo_id::text AS photo_id, v.path FROM shared.v_destination_photos v
                WHERE v.destination_id = $1::uuid AND v.position = 1"""
LOCK_SQL = """SELECT d.cover_photo_id::text AS chosen, d.cover_image_url, d.duplicate_of
                FROM shared.destinations d WHERE d.id = $1::uuid FOR UPDATE"""
CANDIDATE_SQL = """SELECT p.destination_match_source AS source FROM shared.place_photo p
                    WHERE p.id = $1::uuid AND p.destination_id = $2::uuid AND p.status = 'matched'
                      AND p.s3_key_large IS NOT NULL"""
# The place's latest cover choice (chain_seq: the audit trigger's insert order). Its ``auto_url`` is the stored cover
# from before the first of the choices that followed each other up to now.
PRIOR_SQL = """SELECT a.details->>'after' AS photo_id, a.details->>'auto_url' AS auto_url,
                      a.details->>'pinned_from' AS pinned_from
                 FROM acp_shared.audit_log a
                WHERE a.action = $1 AND a.resource_type = 'destination' AND a.resource_id = $2
                ORDER BY a.chain_seq DESC NULLS LAST, a.created_at DESC LIMIT 1"""
SET_SQL = """UPDATE shared.destinations SET cover_photo_id = $2::uuid, cover_chosen_by = $3, cover_chosen_at = now()
              WHERE id = $1::uuid"""
CLEAR_SQL = """UPDATE shared.destinations SET cover_photo_id = NULL, cover_chosen_by = NULL, cover_chosen_at = NULL,
                      cover_image_url = $2
                WHERE id = $1::uuid"""
# The chosen photo is position 1 of the view (CIS 562): store it as the place's cover.
STORE_SQL = """UPDATE shared.destinations d SET cover_image_url = $2 || v.path || '?size=large'
                 FROM shared.v_destination_photos v
                WHERE d.id = $1::uuid AND v.destination_id = d.id AND v.position = 1"""
# A choice pins its photo to the place (the CIS 303 'a person set it' mark), so no automatic writer moves it.
PIN_SQL = """UPDATE shared.place_photo SET destination_match_source = 'manual', updated_at = now()
            WHERE id = $1::uuid AND destination_id = $2::uuid AND destination_match_source IS DISTINCT FROM 'manual'"""
# The choice leaves a photo it pinned from 'auto': the matchers own it again (only while nothing else changed it).
UNPIN_SQL = """UPDATE shared.place_photo SET destination_match_source = 'auto', updated_at = now()
              WHERE id = $1::uuid AND destination_id = $2::uuid AND destination_match_source = 'manual'"""
AUTO = "auto"
ACTOR_MAX = 64   # technical-constant: the CHECK of destinations.cover_chosen_by (CIS 562) and the audit actor


class CoverError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(status, code, message)
        self.status, self.code, self.message = status, code, message

    def detail(self) -> dict:
        return {"code": self.code, "message": self.message}


async def describe(conn, destination_id: str, *, base: Optional[str] = None) -> dict:
    """The place, its matched photos (chosen first), the choice (who, when) and the cover travellers see now."""
    place = await conn.fetchrow(PLACE_SQL, destination_id)
    if place is None:
        raise CoverError(404, "not_found", "Place not found")
    rows = await conn.fetch(PHOTOS_SQL, destination_id)
    cover = await conn.fetchrow(COVER_SQL, destination_id)
    urls = await photo_urls.load(conn, [*(r["photo_id"] for r in rows if r["has_small"]), cover and cover["path"]],
                                 base=base)
    at = place["chosen_at"]
    return {
        "destination_id": place["destination_id"], "name": place["name"], "country": place["country"],
        "merged": place["duplicate_of"] is not None,
        "chosen_photo_id": place["chosen_photo_id"], "chosen_by": place["chosen_by"],
        "chosen_at": at.isoformat() if at is not None else None,
        "stored_cover_url": place["cover_image_url"],
        "cover": None if cover is None else {"photo_id": cover["photo_id"], "url": urls.of_path(cover["path"])},
        "photos": [{"photo_id": r["photo_id"], "file_name": r["file_name"], "place_label": r["place_label"],
                    "chosen": bool(r["chosen"]), "served": bool(r["served"]),
                    "url_small": urls.url(r["photo_id"]) if r["has_small"] else None} for r in rows],
    }


async def _prior(conn, destination_id: str, current: Optional[str],
                 stored: Optional[str]) -> tuple[Optional[str], Optional[str]]:
    """(auto_url, pinned_from) of the current choice. ``auto_url``: the stored cover from before the running chain of
    choices: the latest audit row's when that row made the current choice, else the cover stored now (no choice yet,
    or a choice the audit cannot explain). ``pinned_from``: the source the current photo had before the choice pinned
    it (None: unknown, so the pin stays)."""
    from services.acp_shared.audit_log import PlatformAuditAction

    if current is None:
        return stored, None
    prior = await conn.fetchrow(PRIOR_SQL, PlatformAuditAction.PHOTO_PLACE_COVER_CHOSEN, destination_id)
    if prior is not None and prior["photo_id"] == current:
        return prior["auto_url"], prior["pinned_from"]
    return stored, None


async def choose(conn, destination_id: str, photo_id: Optional[str], *, actor: str, base: str, expect: bool = False,
                 expected_photo_id: Optional[str] = None) -> dict:
    """Make ``photo_id`` the place's chosen cover (None: no choice, the automatic cover) and store it as the place's
    cover. Runs in the caller's transaction and writes the audit row last (QRY-4). ``expect``: refuse when the current
    choice is not ``expected_photo_id`` (the undo of a choice someone has changed since). Returns before and after."""
    from services.acp_shared.audit_log import PlatformAuditAction, write_audit_log
    from services.photos.sync import fill_destination_covers

    actor = actor[:ACTOR_MAX]
    locked = await conn.fetchrow(LOCK_SQL, destination_id)
    if locked is None:
        raise CoverError(404, "not_found", "Place not found")
    current, stored = locked["chosen"], locked["cover_image_url"]
    if expect and current != expected_photo_id:
        raise CoverError(409, "cover_changed", "Someone changed this place's cover since you opened it: reload it")
    if photo_id == current:
        return {"destination_id": destination_id, "chosen_photo_id": current, "previous_photo_id": current,
                "changed": False}
    if photo_id is not None and locked["duplicate_of"] is not None:
        raise CoverError(409, "merged", "This place was merged into another one: choose the cover there")
    pinned_from = None
    if photo_id is not None:
        candidate = await conn.fetchrow(CANDIDATE_SQL, photo_id, destination_id)
        if candidate is None:
            raise CoverError(422, "not_a_place_photo", "Choose a matched photo of this place that has its picture file")
        pinned_from = candidate["source"]
    auto_url, current_pinned_from = await _prior(conn, destination_id, current, stored)
    if current is not None and current_pinned_from == AUTO:
        await conn.execute(UNPIN_SQL, current, destination_id)
    if photo_id is None:
        await conn.execute(CLEAR_SQL, destination_id, auto_url)
        await fill_destination_covers(conn, destination_id)
    else:
        await conn.execute(SET_SQL, destination_id, photo_id, actor)
        await conn.execute(PIN_SQL, photo_id, destination_id)
        await conn.execute(STORE_SQL, destination_id, base)
    after_url = await conn.fetchval("SELECT cover_image_url FROM shared.destinations WHERE id = $1::uuid",
                                    destination_id)
    await write_audit_log(conn, tenant_id=None, actor=actor, action=PlatformAuditAction.PHOTO_PLACE_COVER_CHOSEN,
                          resource_type="destination", resource_id=destination_id,
                          details={"before": current, "after": photo_id, "undo": expect, "auto_url": auto_url,
                                   "url_before": stored, "url_after": after_url, "pinned_from": pinned_from})
    return {"destination_id": destination_id, "chosen_photo_id": photo_id, "previous_photo_id": current,
            "changed": True}


async def after_change(conn, *, actor: str, destination_id: str) -> tuple[Optional[str], Optional[str]]:
    """After the commit, best effort: one TripPlanner catalogue purge (its pages drop their cached copy) and one tour
    sync check (AA-1428) that proves the change. Returns (purge job id, sync check job id)."""
    from services.jobs.tripplanner_purge_job import enqueue_catalog_text
    from services.tour_sync import schedule as sync_schedule

    purge_job = await enqueue_catalog_text(conn, reason="photos_changed", created_by=actor)
    check_job = None
    try:
        async with conn.transaction():
            check_job, _ = await sync_schedule.queue_now(conn, sync_schedule.AFTER_CHANGE, actor)
    except Exception as exc:   # best effort: the nightly run proves it too
        logger.warning("place_cover_sync_check_not_queued", destination_id=destination_id, error=type(exc).__name__)
    return purge_job, check_job


__all__ = ["CoverError", "after_change", "choose", "describe"]
