"""AA-1436 slice 1 — the read-only tour workspace: one page per tour (design option B of AA-1417, root
docs/audits/2026-12-15-S313-tour-workspace/ section 4.4), keyed by the catalog key
(``raw_tours.source_key`` = ``COALESCE(source_group_id, tour_id)``, the key Booking and the CRM already hold).

One call assembles the page from what already exists, each part read once (no per-row query):

- summary, days: the tour's source row and its Master (``published_tours``); days with
  :func:`services.quality.review_days.split_days` (the canonical day heading of the S1 storage contract);
- places: ``geo.tour_place`` of the key (bounded);
- photos: :func:`services.photos.tour_cover.describe` (the Photos page's own reading);
- prices: the reference price by :mod:`services.reference_price.store` (only for a caller with
  ``reference_price.read``; the others get ``hidden``), the Booking "from" price and trip plans through the content
  workspace's reads (:mod:`services.content_workspace.store`, :mod:`services.content_workspace.impact`);
- suppliers: :func:`services.content_workspace.suppliers.by_ids` (Booking contract view);
- channels: the content workspace impact box (:func:`services.content_workspace.impact.impact`);
- history: versions, Review Queue rows and lifecycle events of the tour's source versions (bounded), and who sent the
  version that waits for review (:mod:`api.services.tour_workspace_waiting`, AA-1304);
- missing data: :func:`api.services.data_coverage.tour.tour_gaps` (the data coverage page's own rules) plus the
  reference price status (:func:`services.reference_price.store.status_of`), the from price and the supplier link.

Every part fails soft on its own (``available: false`` with a reason) so one unreadable view never blanks the page.
Nothing here writes; every edit button of the page opens the existing editor, whose route keeps its own POLICY and
approval routing.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from functools import partial
from typing import Any, Awaitable, Callable, Optional

import structlog

from api.services.data_coverage import tour as coverage_tour
from api.services.data_coverage.defs import MASTER_TENANT
from services.quality.review_days import split_days

logger = structlog.get_logger()

MAX_KEY = 64          # technical-constant: a catalog key is a uuid text; anything longer is not a key
PLACES_CAP = 300      # technical-constant: response bound (a tour has tens of places; the Places page lists all)
HISTORY_CAP = 20      # technical-constant: response bound per history kind (the full lists stay on their pages)


class TourNotFound(Exception):
    pass


TOUR_SQL = """
SELECT rt.tour_id::text AS tour_id, rt.source_key, rt.src_name, rt.src_subtitle, rt.country, rt.country_iso2,
       rt.duration, rt.group_size, rt.best_time_to_go, rt.period, rt.provider, rt.supplier_id::text AS supplier_id,
       rt.sku, rt.source_status::text AS source_status, rt.lifecycle_stage::text AS lifecycle_stage, rt.entry_origin,
       rt.src_itineraries, rt.price_raw, rt.ingest_at, rt.source_version, (rt.deleted_at IS NOT NULL) AS removed,
       pt.published_id, pt.aa_name, pt.aa_subtitle, pt.master_status, pt.published_at, pt.quality_score,
       pt.human_lock_at, pt.aa_itineraries, pt.master_updated_at
  FROM silver_aa_internal.raw_tours rt
  LEFT JOIN LATERAL (
       SELECT p.id::text AS published_id, p.aa_name, p.aa_subtitle, p.master_status::text AS master_status,
              p.published_at, p.quality_score, p.human_lock_at, p.aa_itineraries, p.updated_at AS master_updated_at
         FROM gold_aa_internal.published_tours p
        WHERE p.tour_id = rt.tour_id AND p.tenant_id = $2::uuid AND p.deleted_at IS NULL
        ORDER BY p.published_at DESC LIMIT 1) pt ON true
 WHERE rt.tenant_id = $2::uuid
   AND (rt.source_key = $1 OR rt.tour_id::text = $1
        -- the tour_id of an older, deleted source version (Master content can still point at it): its live version
        OR rt.source_key = (SELECT o.source_key FROM silver_aa_internal.raw_tours o
                             WHERE o.tour_id::text = $1 AND o.tenant_id = $2::uuid LIMIT 1))
 ORDER BY (rt.deleted_at IS NULL) DESC, (rt.source_key = $1) DESC, (rt.tour_id::text = $1) DESC,
          (rt.source_status::text = 'active') DESC, rt.source_version DESC
 LIMIT 1"""

PLACES_SQL = f"""
SELECT tp.day_index, tp.name, tp.activity, tp.destination_id::text AS destination_id,
       tp.place_card_id::text AS place_card_id
  FROM geo.tour_place tp
 WHERE tp.source_id = $1
 ORDER BY tp.day_index, tp.name
 LIMIT {PLACES_CAP + 1}"""

BUILD_SQL = "SELECT status, built_at, updated_at FROM geo.tour_build WHERE source_id = $1"

VERSIONS_SQL = f"""
SELECT gc.id::text AS id, gc.version_num, gc.status::text AS status, gc.origin, gc.created_at
  FROM silver_aa_internal.generated_content gc
  JOIN silver_aa_internal.raw_tours rt ON rt.tour_id = gc.tour_id
 WHERE rt.source_key = $1 AND gc.tenant_id = $2::uuid
 ORDER BY gc.created_at DESC
 LIMIT {HISTORY_CAP}"""

REVIEWS_SQL = f"""
SELECT rq.id::text AS id, rq.review_status::text AS review_status, rq.created_at, rq.reviewed_at,
       rq.tour_id::text AS tour_id
  FROM silver_aa_internal.review_queue rq
  JOIN silver_aa_internal.raw_tours rt ON rt.tour_id = rq.tour_id
 WHERE rt.source_key = $1
 ORDER BY rq.created_at DESC
 LIMIT {HISTORY_CAP}"""

LIFECYCLE_SQL = f"""
SELECT e.event, e.reason, e.action, e.occurred_at
  FROM gold_aa_internal.tour_lifecycle_event e
 WHERE e.source_id = $1
 ORDER BY e.occurred_at DESC
 LIMIT {HISTORY_CAP}"""


def _jsonable(v: Any) -> Any:
    if isinstance(v, (datetime, date)):
        return v.isoformat()
    if isinstance(v, Decimal):
        return float(v)
    return v


def _row(r: Any) -> dict:
    return {k: _jsonable(v) for k, v in dict(r).items()}


async def _soft(label: str, fn: Callable[[], Awaitable[Any]]) -> dict:
    """``{"available": True, **value}`` or ``{"available": False, "reason": <error class>}``; never raises."""
    try:
        value = await fn()
    except Exception as exc:  # noqa: BLE001 — one part never blanks the page
        logger.warning("tour_workspace_part_unreadable", part=label, error=type(exc).__name__)
        return {"available": False, "reason": type(exc).__name__}
    return {"available": True, **value}


def state_of(row: dict) -> str:
    """live | paused | not_published | retired — the tour's state as the workspace header shows it."""
    # A tour taken down whose every source version is deleted still opens read-only (Master content lists it).
    if row.get("removed") or row.get("source_status") != "active" or row.get("lifecycle_stage") == "retired":
        return "retired"
    if row.get("published_id") is None:
        return "not_published"
    return "live" if row.get("master_status") == "active" else "paused"


def days_of(row: dict) -> dict:
    """The days of the Master text (or of the source text before a first publish)."""
    source = "master" if row.get("aa_itineraries") else "source"
    text = row.get("aa_itineraries") or row.get("src_itineraries")
    _pre, days = split_days(text)
    return {"source": source, "has_text": bool((text or "").strip()),
            "days": [{"day": d.first, "last_day": d.last, "title": d.title} for d in days]}


def places_of(rows: list, build: Optional[dict]) -> dict:
    shown = [_row(r) for r in rows[:PLACES_CAP]]
    return {
        "build_status": build.get("status") if build else None,
        "built_at": _jsonable(build.get("built_at")) if build else None,
        "count": len(shown), "capped": len(rows) > PLACES_CAP,
        "unlinked": sum(1 for p in shown if p["destination_id"] is None),
        "without_card": sum(1 for p in shown if p["place_card_id"] is None),
        "items": shown,
    }


# Missing-data items outside the data coverage page: id -> (label, group, where it is fixed). All are backlog rows.
EXTRA_ITEMS: dict[str, tuple[str, str, Optional[str]]] = {
    "reference_price.missing": ("No reference price", "prices", "/admin/reference-prices"),
    "reference_price.suggested": ("Reference price not saved (a suggestion waits)", "prices",
                                  "/admin/reference-prices"),
    "reference_price.needs_review": ("Reference price needs review", "prices", "/admin/reference-prices"),
    "booking.no_trip_plan": ("No Booking trip plan", "prices", None),
    "booking.no_from_price": ("No price agencies can see", "prices", None),
    "supplier.not_linked": ("No supplier linked", "suppliers", "/admin/content-workspace/supplier-links"),
}


def _extra(item_id: str) -> dict:
    label, group, drill = EXTRA_ITEMS[item_id]
    return {"id": item_id, "label": label, "group": group, "kind": "backlog", "status": "gap", "drill": drill}


def extra_gaps(prices: dict, supplier: dict, summary: dict) -> list[dict]:
    """The :data:`EXTRA_ITEMS` a tour misses: the reference price status (the Reference prices page's own status), the
    Booking from price and the supplier link (the content workspace's reads). Also the rule of "Tours missing data"
    (:mod:`api.services.tours_missing`), which calls it per tour with its set-based reads."""
    ids: list[str] = []
    ref = prices.get("reference") or {}
    if ref.get("available") and f"reference_price.{ref.get('status')}" in EXTRA_ITEMS:
        ids.append(f"reference_price.{ref['status']}")
    booking = prices.get("booking") or {}
    if booking.get("available") and summary.get("state") == "live":
        # ``from_price`` None in the Booking box = the price view could not be read: not known, never "no price"
        unreadable = booking.get("from_price", False) is None
        if not booking.get("plans"):
            ids.append("booking.no_trip_plan")
        elif prices.get("from_price") is None and not unreadable:
            ids.append("booking.no_from_price")
    if supplier.get("available") and supplier.get("supplier") is None:
        ids.append("supplier.not_linked")
    return [_extra(i) for i in ids]


@dataclass(frozen=True)
class _Ctx:
    """What every section reader needs: the pool, the tour's source row and the caller's options."""
    pool: Any
    row: dict
    visible: Optional[frozenset]
    photo_base: str

    @property
    def key(self) -> str:
        return self.row["source_key"]

    @property
    def tour_id(self) -> str:
        return self.row["tour_id"]


def summary_of(row: dict) -> dict:
    """The workspace header: the Master's text where it exists, the source row's otherwise."""
    return {
        "tour_id": row["tour_id"], "catalog_key": row["source_key"], "state": state_of(row),
        "name": row["aa_name"] or row["src_name"], "source_name": row["src_name"],
        "subtitle": row["aa_subtitle"] or row["src_subtitle"], "country": row["country"],
        "country_iso2": row["country_iso2"], "duration": row["duration"], "group_size": row["group_size"],
        "best_time_to_go": row["best_time_to_go"] or row["period"], "sku": row["sku"],
        "entry_origin": row["entry_origin"], "lifecycle_stage": row["lifecycle_stage"],
        "master_status": row["master_status"], "published_at": _jsonable(row["published_at"]),
        "quality_score": _jsonable(row["quality_score"]), "locked": row["human_lock_at"] is not None,
        "ingested_at": _jsonable(row["ingest_at"]),
    }


async def _read_places(ctx: _Ctx) -> dict:
    async with ctx.pool.acquire() as conn:
        rows = await conn.fetch(PLACES_SQL, ctx.key)
        build = await conn.fetchrow(BUILD_SQL, ctx.key)
    return places_of(list(rows), dict(build) if build else None)


async def _read_photos(ctx: _Ctx) -> dict:
    from services.photos import tour_cover as TC

    async with ctx.pool.acquire() as conn:
        d = await TC.describe(conn, ctx.tour_id, base=ctx.photo_base)
    return {"count": len(d["photos"]), "chosen_photo_id": d["chosen_photo_id"], "cover": d["cover"],
            "items": d["photos"]}


async def _read_reference(ctx: _Ctx) -> dict:
    from services.reference_price import store as RP

    async with ctx.pool.acquire() as conn:
        item = RP.item_of(await RP.one_row(conn, ctx.key))
    return {"status": item["status"], "saved": item["saved"], "suggestion": item["suggestion"],
            "price_raw": item["price_raw"], "text_changed": item["text_changed"]}


async def _read_channels(ctx: _Ctx) -> dict:
    from services.content_workspace import impact as IM

    return await IM.impact(ctx.pool, ctx.tour_id, visible=ctx.visible)


async def _read_supplier(ctx: _Ctx) -> dict:
    from services.content_workspace import suppliers as S

    sid, provider = ctx.row["supplier_id"], ctx.row["provider"]
    if not sid:
        return {"supplier": None, "provider_text": provider}
    found = await S.by_ids(ctx.pool, [sid])
    if found is None:
        raise RuntimeError("supplier_view_unreadable")
    return {"supplier": found.get(sid) or {"id": sid, "company_name": None, "status": "missing"},
            "provider_text": provider}


async def _read_history(ctx: _Ctx) -> dict:
    async with ctx.pool.acquire() as conn:
        versions = [_row(r) for r in await conn.fetch(VERSIONS_SQL, ctx.key, MASTER_TENANT)]
        reviews = [_row(r) for r in await conn.fetch(REVIEWS_SQL, ctx.key)]
        events = [_row(r) for r in await conn.fetch(LIFECYCLE_SQL, ctx.key)]
    return {"versions": versions, "reviews": reviews, "lifecycle": events,
            "waiting": await _soft("waiting", partial(_read_waiting, ctx))}


async def _read_waiting(ctx: _Ctx) -> dict:
    """AA-1304: who sent the version that waits for review, and when."""
    from api.services import tour_workspace_waiting as WT

    async with ctx.pool.acquire() as conn:
        return await WT.read(conn, ctx.tour_id)


async def _read_gaps(ctx: _Ctx) -> dict:
    g = await coverage_tour.tour_gaps(ctx.pool, ctx.key)
    return {"live": g["live"], "as_of": g["as_of"], "items": g["items"]}


async def _prices_of(ctx: _Ctx, channel_part: dict, reference_price_read: bool) -> dict:
    """The reference price (hidden without ``reference_price.read``), the Booking from price and trip plans."""
    from services.content_workspace import store as CW

    if reference_price_read:
        ref_part = await _soft("reference_price", partial(_read_reference, ctx))
    else:
        ref_part = {"available": False, "reason": "hidden", "needs": "reference_price.read"}
    booking = channel_part.get("booking") if channel_part.get("available") else {"available": False}
    return {"reference": ref_part, "from_price": await CW._from_price(ctx.pool, ctx.key), "booking": booking}


async def _load_row(pool: Any, key_or_id: str) -> dict:
    k = (key_or_id or "").strip()
    if not k or len(k) > MAX_KEY:
        raise TourNotFound(k)
    async with pool.acquire() as conn:
        row = await conn.fetchrow(TOUR_SQL, k, MASTER_TENANT)
    if row is None:
        raise TourNotFound(k)
    return dict(row)


async def build_workspace(pool: Any, key_or_id: str, *, reference_price_read: bool,
                          visible: Optional[frozenset] = None, photo_base: str = "") -> dict:
    """The workspace of the tour whose catalog key (or source tour id) is ``key_or_id``. Raises
    :class:`TourNotFound` when no AA source row has that key or id."""
    ctx = _Ctx(pool=pool, row=await _load_row(pool, key_or_id), visible=visible, photo_base=photo_base)
    summary = summary_of(ctx.row)
    channel_part = await _soft("channels", partial(_read_channels, ctx))
    prices = await _prices_of(ctx, channel_part, reference_price_read)
    supplier_part = await _soft("supplier", partial(_read_supplier, ctx))
    gap_part = await _soft("gaps", partial(_read_gaps, ctx))
    if gap_part["available"]:
        gap_part["items"] = gap_part["items"] + extra_gaps(prices, supplier_part, summary)
    return {
        "summary": summary,
        "days": days_of(ctx.row),
        "places": await _soft("places", partial(_read_places, ctx)),
        "photos": await _soft("photos", partial(_read_photos, ctx)),
        "prices": prices,
        "supplier": supplier_part,
        "channels": channel_part,
        "history": await _soft("history", partial(_read_history, ctx)),
        "missing": gap_part,
    }
