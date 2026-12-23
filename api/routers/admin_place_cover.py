"""AA-1452 (S320) — the cover photo staff choose for a place, with undo (Content › Places › Covers).

  GET  /admin/photos/places/covers?country=&q=&chosen=&page=&page_size=
       places with at least one served photo (not merged into another place), one page, server-side filters: the
       stored cover, the photo count and whether a person chose the cover (who, when).
  GET  /admin/photos/places/{destination_id}/cover
       the place's matched photos (the chosen one first), the choice (who, when) and the cover shown now.
  POST /admin/photos/places/{destination_id}/cover  {photo_id | null, expected_photo_id?}
       choose (null: the automatic cover again); undo = {photo_id: previous, expected_photo_id: the photo it replaces}
       (409 cover_changed when someone chose another one since; 409 merged; 422 not_a_place_photo).

The logic is services/photos/place_cover.py; the choice is shared.destinations.cover_photo_id (CIS 562), first in
shared.v_destination_photos, so the automatic refill keeps it. Write capability photos.write (the tour cover's,
POST /admin/photos/tours/{id}/cover); the GETs are unlisted reads (content.read), like the tour cover's. A separate
router because admin_photos.py is at the code-health line limit; same prefix as the photo routes.
"""
from __future__ import annotations

import uuid
from typing import Optional

import structlog
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict

from api.core.staff_authz import staff_policy
from services.places.names import name_norm

logger = structlog.get_logger()

router = APIRouter(prefix="/admin/photos/places", tags=["admin-photos"], dependencies=[Depends(staff_policy)])

PAGE_SIZE_MAX = 100   # technical-constant: rows of one page of the Covers tab (the UI asks 50)
# $1 country (NULL: all), $2 words (NULL: all), $3 only places with a chosen cover, $4 limit, $5 offset.
LIST_SQL = """
    WITH ph AS (
        SELECT p.destination_id, count(*) AS photos FROM shared.place_photo p
         WHERE p.status = 'matched' AND p.destination_id IS NOT NULL AND p.s3_key_large IS NOT NULL
         GROUP BY p.destination_id)
    SELECT d.id::text AS destination_id, d.name, d.country, ph.photos::int AS photos, d.cover_image_url,
           d.cover_photo_id::text AS chosen_photo_id, d.cover_chosen_by AS chosen_by, d.cover_chosen_at AS chosen_at,
           count(*) OVER ()::int AS total
      FROM ph JOIN shared.destinations d ON d.id = ph.destination_id
     WHERE d.duplicate_of IS NULL AND ($1::text IS NULL OR d.country = $1)
       AND ($2::text IS NULL OR d.name_norm LIKE '%' || $2 || '%' OR lower(d.name) LIKE '%' || $2 || '%')
       AND (NOT $3::bool OR d.cover_photo_id IS NOT NULL)
     ORDER BY d.country, d.name, d.id LIMIT $4 OFFSET $5"""


class PlaceCoverRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    photo_id: Optional[str] = None            # null: no choice, the automatic cover
    expected_photo_id: Optional[str] = None   # undo: the choice it replaces; a newer one by someone else is a 409


def _uuid(value: Optional[str], field: str) -> Optional[str]:
    if value in (None, ""):
        return None
    try:
        return str(uuid.UUID(str(value)))
    except ValueError:
        raise HTTPException(status_code=422, detail=f"{field} is not a UUID") from None


def small_url(stored: Optional[str]) -> Optional[str]:
    """The thumbnail of a stored cover served by the photo library (its large URL with size=small); None otherwise."""
    if not stored or "/content/photos/" not in stored or not stored.endswith("?size=large"):
        return None
    return stored[: -len("large")] + "small"


def list_row(r) -> dict:
    at = r["chosen_at"]
    return {"destination_id": r["destination_id"], "name": r["name"], "country": r["country"],
            "photos": r["photos"], "cover_url_small": small_url(r["cover_image_url"]),
            "has_stored_cover": r["cover_image_url"] is not None, "chosen": r["chosen_photo_id"] is not None,
            "chosen_by": r["chosen_by"], "chosen_at": at.isoformat() if at is not None else None}


@router.get("/covers", summary="Places with photos and their cover (chosen by a person or automatic), one page")
async def place_covers(request: Request, country: Optional[str] = Query(None, max_length=80),
                       q: Optional[str] = Query(None, max_length=80), chosen: bool = False,
                       page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=PAGE_SIZE_MAX)):
    words = name_norm(" ".join((q or "").lower().split())) or None
    rows = await request.app.state.pool.fetch(LIST_SQL, country or None, words, chosen, page_size,
                                              (page - 1) * page_size)
    return {"page": page, "page_size": page_size, "total": rows[0]["total"] if rows else 0,
            "places": [list_row(r) for r in rows]}


@router.get("/{destination_id}/cover", summary="A place's matched photos, its chosen cover and the cover shown now")
async def place_cover(destination_id: str, request: Request):
    from services.photos import place_cover as PC
    from services.photos.sync import public_base
    async with request.app.state.pool.acquire() as conn:
        try:
            return await PC.describe(conn, _uuid(destination_id, "destination_id"), base=public_base())
        except PC.CoverError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.detail()) from None


@router.post("/{destination_id}/cover", summary="Choose a place's cover photo (or undo a choice)")
async def choose_place_cover(destination_id: str, body: PlaceCoverRequest, request: Request,
                             x_admin_user_id: Optional[str] = Header(None)):
    """Writes shared.destinations.cover_photo_id (who, when) and the stored cover; the refill keeps it. After the
    commit, best effort: one catalogue purge and one tour sync check (AA-1428)."""
    from services.photos import place_cover as PC
    from services.photos.sync import public_base
    did, pid = _uuid(destination_id, "destination_id"), _uuid(body.photo_id, "photo_id")
    expect = "expected_photo_id" in body.model_fields_set
    expected = _uuid(body.expected_photo_id, "expected_photo_id")
    actor = f"admin:{x_admin_user_id or 'unknown'}"[:64]
    base = public_base()
    async with request.app.state.pool.acquire() as conn:
        try:
            async with conn.transaction():
                done = await PC.choose(conn, did, pid, actor=actor, base=base, expect=expect,
                                       expected_photo_id=expected)
        except PC.CoverError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.detail()) from None
        jobs = await PC.after_change(conn, actor=actor, destination_id=did) if done["changed"] else (None, None)
        view = await PC.describe(conn, did, base=base)
    logger.info("admin_place_cover_chosen", destination_id=did, before=done["previous_photo_id"],
                after=done["chosen_photo_id"], undo=expect, actor=actor)
    return {**done, "purge_job_id": jobs[0], "sync_check_job_id": jobs[1], "place": view}
