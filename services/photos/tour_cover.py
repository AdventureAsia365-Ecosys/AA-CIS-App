"""AA-1435 (S315) — the cover photo a person chooses for a tour from the tour's own Drive photos, and its undo.

The choice is ``shared.place_photo.photo_kind = 'tour_cover'`` on one matched photo of the tour: the column the photo
import sheet already writes (CIS 528, one per tour by ``place_photo_one_tour_cover_idx``). The photo sync keeps it
while the photo stays on that tour and clears it when the photo moves or is rejected (services/photos/sync.py,
api/routers/admin_photos.py ASSIGN_SQL), so the choice survives every automatic refill. ``shared.v_tour_photos``
serves it as position 1 among the tour's Drive photos (CIS migration of AA-1435), the row catalog.v_tour's
cover_photo_path, the agency pool cover chain and Booking read, so nothing is copied here.

A hand-made tour (raw_tours.entry_origin 'manual') takes its cover from manual_facts.cover_photo, chosen in the content
workspace with its own save rules (reason, two-person publish): this module refuses it (409 ``hand_made``).

Undo is a second choice: the caller sends the previous photo id (or null: the automatic cover again) with the photo
it expects to replace, so an undo never overwrites someone else's newer choice (409 ``cover_changed``).

A choice never loses a role a person gave in the photo import sheet. The country's cover (``country_cover``, one per
country) is refused (422 ``country_cover``: change it in the sheet). A photo the sheet put in the article (``body``
with its ``sort_order``) may be chosen: the audit row keeps that role as ``replaced``, and when the choice is cleared
again (an undo, a newer choice, back to automatic) the photo gets its ``body`` role and order back, read from the
tour's latest cover audit row when that row made this photo the choice.
"""
from __future__ import annotations

from typing import Optional

import structlog

from services.photos import urls as photo_urls

logger = structlog.get_logger()

TOUR_SQL = """SELECT rt.tour_id::text AS tour_id, rt.src_name, rt.country, rt.entry_origin
                FROM silver_aa_internal.raw_tours rt WHERE rt.tour_id = $1::uuid"""
# The tour's matched photos: the chosen one first, then 290's order. ``served``: a large rendition exists (only a
# served photo can be shown, so only it can be chosen).
PHOTOS_SQL = """
    SELECT p.id::text AS photo_id, p.file_name, p.place_label, p.photo_kind, (p.photo_kind = 'tour_cover') AS chosen,
           (p.s3_key_large IS NOT NULL) AS served, (p.s3_key_small IS NOT NULL) AS has_small
      FROM shared.place_photo p
     WHERE p.tour_id = $1::uuid AND p.status = 'matched'
     ORDER BY (p.photo_kind = 'tour_cover') DESC NULLS LAST, (p.match_source = 'manual') DESC, p.file_name, p.id"""
COVER_SQL = """SELECT v.photo_id::text AS photo_id, v.path FROM shared.v_tour_photos v
                WHERE v.tour_id = $1::uuid AND v.position = 1"""
CHOSEN_SQL = """SELECT p.id::text AS photo_id FROM shared.place_photo p
                 WHERE p.tour_id = $1::uuid AND p.photo_kind = 'tour_cover' AND p.status <> 'rejected'
                 FOR UPDATE"""
CANDIDATE_SQL = """SELECT p.photo_kind, p.sort_order FROM shared.place_photo p
                    WHERE p.id = $1::uuid AND p.tour_id = $2::uuid AND p.status = 'matched'
                      AND p.s3_key_large IS NOT NULL"""
# The tour's latest cover choice (chain_seq: the audit trigger's insert order, also within one transaction). Its
# ``replaced`` is the sheet role the chosen photo held before (null: none).
PRIOR_SQL = """SELECT a.details->>'after' AS photo_id, a.details->'replaced'->>'kind' AS kind,
                      (a.details->'replaced'->>'sort_order')::int AS sort_order
                 FROM acp_shared.audit_log a
                WHERE a.action = $1 AND a.resource_type = 'tour' AND a.resource_id = $2
                ORDER BY a.chain_seq DESC NULLS LAST, a.created_at DESC LIMIT 1"""
# Clearing the choice puts back the photo's sheet role ($2/$3: 'body' and its order) or none (NULL, NULL); sort_order
# goes with photo_kind (the rule of ASSIGN_SQL and the sync's UPSERT_SQL).
CLEAR_SQL = """UPDATE shared.place_photo SET photo_kind = $2, sort_order = $3, updated_at = now()
                WHERE id = $1::uuid AND photo_kind = 'tour_cover'"""
SET_SQL = """UPDATE shared.place_photo SET photo_kind = 'tour_cover', sort_order = NULL, updated_at = now()
              WHERE id = $1::uuid"""


class CoverError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(status, code, message)
        self.status, self.code, self.message = status, code, message

    def detail(self) -> dict:
        return {"code": self.code, "message": self.message}


async def describe(conn, tour_id: str, *, base: Optional[str] = None) -> dict:
    """The tour, its matched photos (chosen first) and the cover travellers see now."""
    tour = await conn.fetchrow(TOUR_SQL, tour_id)
    if tour is None:
        raise CoverError(404, "not_found", "Tour not found")
    rows = await conn.fetch(PHOTOS_SQL, tour_id)
    cover = await conn.fetchrow(COVER_SQL, tour_id)
    urls = await photo_urls.load(conn, [*(r["photo_id"] for r in rows if r["has_small"]), cover and cover["path"]],
                                 base=base)
    chosen = next((r["photo_id"] for r in rows if r["chosen"]), None)
    return {
        "tour_id": tour["tour_id"], "name": tour["src_name"], "country": tour["country"],
        "hand_made": tour["entry_origin"] == "manual",
        "chosen_photo_id": chosen,
        "cover": None if cover is None else {"photo_id": cover["photo_id"], "url": urls.of_path(cover["path"])},
        "photos": [{"photo_id": r["photo_id"], "file_name": r["file_name"], "place_label": r["place_label"],
                    "kind": r["photo_kind"], "chosen": bool(r["chosen"]), "served": bool(r["served"]),
                    "url_small": urls.url(r["photo_id"]) if r["has_small"] else None} for r in rows],
    }


async def _replaced_role(conn, tour_id: str, photo_id: str) -> Optional[dict]:
    """Refuse a photo that cannot be chosen; return the sheet role the choice replaces (``body`` + order) or None."""
    cand = await conn.fetchrow(CANDIDATE_SQL, photo_id, tour_id)
    if cand is None:
        raise CoverError(422, "not_a_tour_photo", "Choose a matched photo of this tour that has its picture file")
    if cand["photo_kind"] == "country_cover":
        raise CoverError(422, "country_cover", "This photo is the country's cover: change that in the photo import "
                         "sheet, or choose another photo")
    return {"kind": "body", "sort_order": cand["sort_order"]} if cand["photo_kind"] == "body" else None


async def _clear(conn, tour_id: str, current: str) -> Optional[dict]:
    """Clear the current choice, giving the photo back the sheet role the choice replaced; return that role."""
    from services.acp_shared.audit_log import PlatformAuditAction

    prior = await conn.fetchrow(PRIOR_SQL, PlatformAuditAction.PHOTO_TOUR_COVER_CHOSEN, tour_id)
    restored = None
    if prior is not None and prior["photo_id"] == current and prior["kind"] == "body":
        restored = {"kind": "body", "sort_order": prior["sort_order"]}
    await conn.execute(CLEAR_SQL, current, *((restored["kind"], restored["sort_order"]) if restored else (None, None)))
    return restored


async def choose(conn, tour_id: str, photo_id: Optional[str], *, actor: str, expect: bool = False,
                 expected_photo_id: Optional[str] = None) -> dict:
    """Make ``photo_id`` the tour's chosen cover (None: no choice, the automatic cover). Runs in the caller's
    transaction and writes the audit row last (QRY-4). ``expect``: refuse when the current choice is not
    ``expected_photo_id`` (the undo of a choice someone has changed since). Returns the choice before and after."""
    from services.acp_shared.audit_log import PlatformAuditAction, write_audit_log

    await conn.execute("SELECT pg_advisory_xact_lock(hashtext('tour_cover:' || $1))", tour_id)
    tour = await conn.fetchrow(TOUR_SQL, tour_id)
    if tour is None:
        raise CoverError(404, "not_found", "Tour not found")
    if tour["entry_origin"] == "manual":
        raise CoverError(409, "hand_made", "A hand-made tour takes its cover from its facts: choose it in the tour "
                         "editor's Facts tab")
    current = await conn.fetchval(CHOSEN_SQL, tour_id)
    if expect and current != expected_photo_id:
        raise CoverError(409, "cover_changed", "Someone changed this tour's cover since you opened it: reload it")
    if photo_id == current:
        return {"tour_id": tour_id, "chosen_photo_id": current, "previous_photo_id": current, "changed": False}
    replaced = None if photo_id is None else await _replaced_role(conn, tour_id, photo_id)
    restored = None if current is None else await _clear(conn, tour_id, current)
    if photo_id is not None:
        await conn.execute(SET_SQL, photo_id)
    await write_audit_log(conn, tenant_id=None, actor=actor, action=PlatformAuditAction.PHOTO_TOUR_COVER_CHOSEN,
                          resource_type="tour", resource_id=tour_id,
                          details={"before": current, "after": photo_id, "undo": expect, "replaced": replaced,
                                   "restored": restored})
    return {"tour_id": tour_id, "chosen_photo_id": photo_id, "previous_photo_id": current, "changed": True}


async def after_change(conn, *, actor: str, tour_id: str) -> tuple[Optional[str], Optional[str]]:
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
        logger.warning("tour_cover_sync_check_not_queued", tour_id=tour_id, error=type(exc).__name__)
    return purge_job, check_job


__all__ = ["CoverError", "after_change", "choose", "describe"]
