"""AA-1181 (S299) slice (f) — images on hand-made tours: staff pick a cover and photos per day from the photo library
CIS already holds, instead of uploading files.

The library is shared.place_photo (AA-708): the AA photos synced from the CON board's Drive folders, stored in S3 with
their renditions, served at /content/photos/<id> (a redirect to the photos CDN) and carrying their ``credit``. Only a
matched photo with its renditions is offered (the rows the photo read views serve), one row per file: copies of the
same file (sha256) collapse to the canonical row, the id shared.v_tour_photos names in ``path`` (CIS 290), chosen across
every country before the country filter. No upload,
no new bucket, no new IAM: a staff upload of new files would need a write path to the photos prefix the API does not
have (follow-up in docs/implementation-notes/AA-1181.md).

A pick is a fact of the tour: ``manual_facts.cover_photo`` and ``manual_facts.days[i].photos`` (services/content_
workspace/facts.py), saved with the facts. shared.v_tour_photos (CIS 505) lists them first for the tour, so the catalog
views, the agency pool cover and Booking read them like the Drive photos of a sheet tour.

Every read fails soft (None) except :func:`check_picks`, which refuses a save that adds a photo the library does not
serve (422 ``photo_unknown``) or adds a photo to a day over the setting's cap (422 ``too_many_photos``). A photo picked
earlier and rejected since on the Photos page never blocks a save: it is shown as unavailable and the view leaves it
out.
"""
from __future__ import annotations

from typing import Iterable, Optional

import structlog

from services.content_workspace import policy
from services.photos import urls as photo_urls
from services.places.names import name_norm

logger = structlog.get_logger()

# A served library photo: matched, with its 1600 w rendition (the rule of shared.v_tour_photos).
_SERVED = "p.status = 'matched' AND p.s3_key_large IS NOT NULL"
# Great-circle distance in km from a place of the tour (``n``) to the photo's place (``lib``), haversine; the sine
# term is capped at 1 so rounding never leaves asin's domain. A photo without a place is filtered out before it
# (``least`` ignores a NULL: it would answer half the globe), so its distance is NULL.
_KM = ("2 * 6371 * asin(least(1, sqrt(power(sin(radians(n.lat - lib.lat) / 2), 2) "
       "+ cos(radians(lib.lat)) * cos(radians(n.lat)) * power(sin(radians(n.lng - lib.lng) / 2), 2))))")
# S300 (O8 of the S299 UI audit): after the photos of the day's places and an exact place match, the library lists
# the photos nearest to the tour's places (the catalog places of the day cards, looked up by name in the tour's
# country), so a tour with no photo of its own places sees the photos of the places around it first, not an
# alphabetical page of other regions. Photos without a place come last, then the old order.
# The canonical row of each file: the earliest served row of the same sha256 (CIS 290), else the row itself, chosen
# across every country (the id shared.v_tour_photos names in ``path``); a file is listed for a country when any served
# copy of it is in that country (the window runs before DISTINCT ON). A photo's country is the one of its place, else
# the one of its Drive folder (AA-1414: a photo of Cambodia in a Laos folder is offered for Cambodia, never for Laos).
_LIBRARY_SQL = f"""
    WITH near AS MATERIALIZED (
        SELECT d.lat, d.lng
          FROM shared.destinations d
         WHERE COALESCE(d.name_norm, lower(d.name)) = ANY($5::text[])
           AND d.duplicate_of IS NULL
           AND ($7::text IS NULL OR lower(d.country) = lower($7))
         LIMIT 50
    ), lib AS (
        SELECT DISTINCT ON (COALESCE(p.sha256, p.id::text))
               p.id, p.place_label, COALESCE(d.country, p.country) AS country, p.credit, p.width, p.height,
               p.tour_folder, p.file_name,
               d.name AS place, COALESCE(d.name_norm, lower(d.name)) AS place_key, d.lat, d.lng, p.created_at,
               bool_or($1::text IS NULL OR lower(COALESCE(d.country, p.country)) = lower($1))
                   OVER (PARTITION BY COALESCE(p.sha256, p.id::text)) AS in_country
          FROM shared.place_photo p
          LEFT JOIN shared.destinations d ON d.id = p.destination_id
         WHERE {_SERVED}
         ORDER BY COALESCE(p.sha256, p.id::text), p.created_at, p.id
    )
    SELECT lib.id::text AS id, lib.place_label, lib.country, lib.credit, lib.width, lib.height, lib.place,
           (SELECT round(min({_KM}))::int FROM near n WHERE lib.lat IS NOT NULL) AS distance_km
      FROM lib
     WHERE lib.in_country
       AND ($2::text = '' OR lib.place_key LIKE $3 OR lower(COALESCE(lib.place_label, '')) LIKE $4
            OR lower(COALESCE(lib.tour_folder, '')) LIKE $4)
     ORDER BY COALESCE(lib.place_key = ANY($5::text[]), false) DESC, COALESCE(lib.place_key = $2, false) DESC,
              distance_km NULLS LAST, lib.place NULLS LAST,
              lib.place_label NULLS LAST, lib.file_name, lib.id
     LIMIT $6
"""
_DESCRIBE_SQL = f"""
    SELECT p.id::text AS id, ({_SERVED}) AS available, p.place_label, p.country, p.credit, p.width, p.height,
           d.name AS place
      FROM shared.place_photo p
      LEFT JOIN shared.destinations d ON d.id = p.destination_id
     WHERE p.id = ANY($1::uuid[])
"""
_SERVED_IDS_SQL = f"SELECT p.id::text AS id FROM shared.place_photo p WHERE p.id = ANY($1::uuid[]) AND {_SERVED}"


class ImageError(Exception):
    """A save the image rules refuse (the store turns it into its WorkspaceError)."""

    def __init__(self, status: int, code: str, message: str, extra: Optional[dict] = None):
        super().__init__(status, code, message, extra)
        self.status, self.code, self.message, self.extra = status, code, message, extra or {}


def picked(facts: dict) -> list[str]:
    """Every photo id of a stored form: the cover, then each day's photos, once each, in order."""
    out: list[str] = []
    for pid in [facts.get("cover_photo"), *[p for d in facts.get("days") or [] for p in d.get("photos") or []]]:
        if pid and pid not in out:
            out.append(pid)
    return out


def urls(photo_id: str, built: photo_urls.PhotoUrls = photo_urls.PhotoUrls()) -> dict:
    """The stable path of a photo (its identity) and its public URLs."""
    return {"path": f"{photo_urls.ROUTE}{photo_id}", "url_small": built.url(photo_id, "small"),
            "url_large": built.url(photo_id, "large")}


def _item(r, available: bool = True, built: photo_urls.PhotoUrls = photo_urls.PhotoUrls()) -> dict:
    out = {"id": r["id"], **urls(r["id"], built), "available": available, "place_label": r["place_label"],
           "place": r["place"], "country": r["country"], "credit": r["credit"], "width": r["width"],
           "height": r["height"]}
    if "distance_km" in r.keys():   # library search only: km from the nearest place of the tour (None: unknown)
        out["distance_km"] = r["distance_km"]
    return out


async def _fetch(pool, sql: str, *args) -> Optional[list]:
    """Rows, or None when the library cannot be read (any error; the caller degrades)."""
    if pool is None:
        return None
    try:
        # A transaction of its own: on a shared connection a failed read is a savepoint rollback (suppliers.py rule).
        async with pool.acquire() as conn, conn.transaction():
            return await conn.fetch(sql, *args)
    except Exception as exc:  # noqa: BLE001 — degrade to "the library cannot be read"
        logger.warning("aa1181_photo_library_unreadable", error=type(exc).__name__)
        return None


def _country(value: Optional[str]):
    """The country of an ISO code or a name; None for a blank value, False for an unknown one."""
    from shared import countries

    if not value or not value.strip():
        return None
    c = countries.by_iso2(value) if len(value.strip()) == 2 else countries.resolve(value)
    return c if c is not None else False


async def search(pool, query: str, *, country: Optional[str], places: Iterable[Optional[str]] = (),
                 limit: int, near_country: Optional[str] = None) -> Optional[list[dict]]:
    """Library photos of the tour's country (``country`` is an ISO code or a name; None: every country) whose place,
    label or Drive folder contains ``query`` (accent-blind on the place; blank: every photo), the photos of ``places``
    (the day card's places) first, then an exact place match, then the nearest to those places (``distance_km``; the
    places are looked up in ``near_country``, the tour's country, else ``country``), then by place and label. None
    when unreadable."""
    c = _country(country)
    if c is False:
        return []
    near = _country(near_country) or c or None
    q = name_norm(query)
    raw = (query or "").strip().lower()
    keys = sorted({k for k in (name_norm(p) for p in places) if k})
    rows = await _fetch(pool, _LIBRARY_SQL, c.name if c else None, q, f"%{q}%", f"%{raw}%", keys, limit,
                        near.name if near else None)
    if rows is None:
        return None
    built = await photo_urls.load(pool, [r["id"] for r in rows])
    return [_item(r, built=built) for r in rows]


async def describe(pool, facts: dict) -> Optional[dict[str, dict]]:
    """{photo id: the photo as the editor shows it} of every pick of a stored form; ``available`` False for a photo the
    library no longer serves (rejected, or removed). {} without picks; None when the library cannot be read."""
    ids = picked(facts)
    if not ids:
        return {}
    rows = await _fetch(pool, _DESCRIBE_SQL, ids)
    if rows is None:
        return None
    built = await photo_urls.load(pool, ids)
    found = {r["id"]: _item(r, bool(r["available"]), built) for r in rows}
    return {pid: found.get(pid) or {"id": pid, **urls(pid, built), "available": False, "place_label": None,
                                    "place": None, "country": None, "credit": None, "width": None, "height": None}
            for pid in ids}


async def cover_available(pool, facts: dict) -> Optional[bool]:
    """Whether the cover photo is still served (None: no cover, or the library cannot be read)."""
    cover = facts.get("cover_photo")
    if not cover:
        return None
    rows = await _fetch(pool, _SERVED_IDS_SQL, [cover])
    return None if rows is None else bool(rows)


async def checklist_args(pool, facts: dict) -> dict:
    """The image arguments of the required list: whether a cover is required (setting) and still served."""
    rules = await policy.images()
    return {"cover_required": rules.cover_required, "cover_available": await cover_available(pool, facts)}


async def check_picks(db, stored: dict, old: dict) -> None:
    """Refuse a save that adds a photo to a day already holding more than ``max_day_photos`` (422 ``too_many_photos``)
    or that adds a photo the library does not serve (422 ``photo_unknown``). Only what the save adds is checked: a day
    over the cap with no new photo (the setting was lowered since) and a photo held before and rejected since never
    block a save. ``db`` has ``fetch`` (a connection, or the pool)."""
    held = set(picked(old))
    new = [p for p in picked(stored) if p not in held]
    if not new:
        return
    cap = (await policy.images()).max_day_photos
    crowded = [i + 1 for i, d in enumerate(stored.get("days") or [])
               if len(d.get("photos") or []) > cap and any(p not in held for p in d.get("photos") or [])]
    if crowded:
        raise ImageError(422, "too_many_photos", f"A day holds at most {cap} photos",
                         {"max_day_photos": cap, "days": crowded})
    served = {r["id"] for r in await db.fetch(_SERVED_IDS_SQL, new)}
    unknown = [p for p in new if p not in served]
    if unknown:
        raise ImageError(422, "photo_unknown", "A photo is not in the photo library any more: pick another",
                         {"photos": unknown})


__all__ = ["ImageError", "check_picks", "checklist_args", "cover_available", "describe", "picked", "search", "urls"]
