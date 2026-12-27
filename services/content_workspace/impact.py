"""AA-1181 (S299) slice (e) — the impact box of the hand-made tour editor: before a person publishes, which agencies,
TripPlanner pages and Booking items the change reaches. Read only, from data cis_app may read; every part fails soft
on its own (the box says what it could not read and never blocks the publish).

What each part is based on (catalog key = ``COALESCE(raw_tours.source_group_id, tour_id)``, the key every app uses):

- **Agencies**: the tenants holding a tenant tour version (``gold_aa_internal.tenant_tour_versions``, the T2 rewrite;
  the "tour picked" of the tenant Marketplace, ADR-2026-038 §0.3) of any source version of the key. Internal tenants
  are not counted (the AA tenant is the source itself). ``own_text``: the agency edited its text (``edit_source =
  'tenant_edit'``); its pages keep that text after a new master publish.
- **TripPlanner pages**: CIS cannot read TripPlanner's own tables (only the ops and notice views are granted, none
  lists pages), so the signal is the CIS side of what TripPlanner reads. The AA site shows the tour while it is served
  in ``catalog.v_tour`` (Master active and source active: :mod:`shared.tour_liveness`); an agency site shows it while
  the agency's row is in ``catalog.v_tenant_tour_v1`` (CIS 404: a servable version, agency in service, a
  ``tripplanner`` subscription, tour served) and TripPlanner answers the site only while ``tp.hosted`` resolves for the
  agency (``catalog.v_tenant_tripplanner_v1.served``, CIS 379 / 429). Those catalog views are not granted to cis_app,
  so this module evaluates their rules on the CIS tables they read.
- **Booking**: only through contract views Booking already grants to cis_app: ``booking.v_ops_trip_plan_keys`` (bk-025,
  the trip plans per catalog key and whether each is sellable; keys only, no plan names) and ``booking.v_from_prices``
  (bk-040, price.from.v1). No new cross-schema read.

Names of agencies are returned only for the tenants the caller's tenant scope reaches (api/core/tenant_scope.py:
content and viewer reach only the AA tenant, so they get the counts); the others are counted in ``hidden``.
"""
from __future__ import annotations

from typing import Any, Optional

import structlog

from shared import tour_liveness as _tl

logger = structlog.get_logger()

MASTER_TENANT = "00000000-0000-0000-0000-000000000001"
_KEY = "COALESCE(rt.source_group_id, rt.tour_id)::text"

_TOUR_SQL = """
    SELECT rt.tour_id::text AS tour_id, (COALESCE(rt.source_group_id, rt.tour_id))::text AS catalog_key,
           rt.source_status::text AS source_status, rt.deleted_at, pt.master_status::text AS master_status,
           pt.deleted_at AS master_deleted_at
      FROM silver_aa_internal.raw_tours rt
      LEFT JOIN gold_aa_internal.published_tours pt ON pt.tour_id = rt.tour_id
     WHERE rt.tour_id = $1::uuid
"""
# Whether any source version of the key is served on the AA catalog (the catalog._live_tour rule).
_SERVED_SQL = f"""
    SELECT EXISTS (
        SELECT 1 FROM gold_aa_internal.published_tours pt
          JOIN silver_aa_internal.raw_tours rt ON rt.tour_id = pt.tour_id
         WHERE {_KEY} = $1 AND pt.tenant_id = '{MASTER_TENANT}'::uuid
           AND {_tl.live_master_sql("pt")} AND {_tl.live_source_sql("rt")}) AS served
"""
# One row per agency holding a version of the key. ``servable`` is the text rule of catalog.v_tenant_tour_v1 (CIS 404:
# the view's WHERE and catalog_owner's row policy together).
TENANTS_SQL = f"""
    WITH v AS (
        SELECT v.tenant_id, v.status, v.edit_source, v.qa_status, v.created_at,
               jsonb_typeof(v.rewritten_content) = 'object' AS is_object
          FROM gold_aa_internal.tenant_tour_versions v
          JOIN gold_aa_internal.published_tours pt ON pt.id = v.published_tour_id
          JOIN silver_aa_internal.raw_tours rt ON rt.tour_id = pt.tour_id
         WHERE {_KEY} = $1
    )
    SELECT t.tenant_id::text AS tenant_id, t.name::text AS name, t.slug::text AS slug, t.kind, t.account_status,
           count(*)::int AS versions, max(v.created_at) AS last_version_at,
           bool_or(v.edit_source = 'tenant_edit') AS own_text,
           bool_or(v.is_object AND (v.status = 'approved'
                                    OR (v.status = 'pending' AND v.edit_source = 'tenant_edit')
                                    OR (v.status = 'ai_generated' AND v.qa_status = 'passed'))) AS servable,
           t.account_status IN ('trial', 'active', 'past_due') AS in_service
      FROM v
      JOIN shared.tenants t ON t.tenant_id = v.tenant_id
     WHERE t.kind <> 'internal'
     GROUP BY t.tenant_id, t.name, t.slug, t.kind, t.account_status
     ORDER BY lower(t.name::text), t.tenant_id
"""
# The TripPlanner switches of those agencies: a tripplanner subscription (the v_tenant_tour_v1 rule) and tp.hosted
# resolved (the v_tenant_tripplanner_v1 ``served`` rule).
TRIPPLANNER_SQL = """
    SELECT t.tenant_id::text AS tenant_id,
           EXISTS (SELECT 1 FROM shared.tenant_subscription s
                    WHERE s.tenant_id = t.tenant_id AND s.product = 'tripplanner') AS subscribed,
           EXISTS (SELECT 1 FROM shared.v_tenant_entitlement_resolved r
                    WHERE r.tenant_id = t.tenant_id AND r.feature_key = 'tp.hosted') AS hosted
      FROM shared.tenants t
     WHERE t.tenant_id = ANY($1::uuid[])
"""
BOOKING_PLANS_SQL = """
    SELECT count(*)::int AS plans, count(*) FILTER (WHERE sellable)::int AS sellable
      FROM booking.v_ops_trip_plan_keys WHERE source_system = 'cis' AND source_id = $1
"""
BOOKING_PRICE_SQL = """
    SELECT EXISTS (SELECT 1 FROM booking.v_from_prices WHERE source_system = 'cis' AND source_id = $1) AS priced
"""
# AA-1316: the same two reads for every catalog key at once ("Tours missing data").
BOOKING_PLANS_BY_KEY_SQL = """
    SELECT source_id, count(*)::int AS plans, count(*) FILTER (WHERE sellable)::int AS sellable
      FROM booking.v_ops_trip_plan_keys WHERE source_system = 'cis' GROUP BY source_id
"""
BOOKING_PRICED_KEYS_SQL = """
    SELECT DISTINCT source_id FROM booking.v_from_prices WHERE source_system = 'cis' AND amount IS NOT NULL
"""


class TourNotFound(Exception):
    pass


async def _read(pool, label: str, method: str, sql: str, *args) -> Any:
    """One read in a transaction of its own (on a shared connection a failed read is a savepoint rollback); None on any
    error, logged with ``label``: the part of the box degrades, never the request."""
    try:
        async with pool.acquire() as conn, conn.transaction():
            return await getattr(conn, method)(sql, *args)
    except Exception as exc:  # noqa: BLE001 — fail soft per part
        logger.warning("aa1181_impact_unreadable", part=label, error=type(exc).__name__)
        return None


def _state(row) -> str:
    """draft (never published), live, paused (Master switched off), retired (source not live)."""
    if row["source_status"] != "active" or row["deleted_at"] is not None:
        return "retired"
    if row["master_status"] is None:
        return "draft"
    if row["master_status"] != "active" or row["master_deleted_at"] is not None:
        return "paused"
    return "live"


def aa_page(state: str, served: Optional[bool]) -> str:
    """What happens to the AA TripPlanner page of the tour on publish: ``appears`` (never published: the first publish
    adds it), ``updates`` (served now: the new text replaces it), ``hidden`` (switched off or deleted: no page)."""
    if state == "draft":
        return "appears"
    if served:
        return "updates"
    return "hidden"


def _iso(v) -> Optional[str]:
    return v.isoformat() if hasattr(v, "isoformat") else v


def tenants_part(rows: Optional[list], visible: Optional[frozenset]) -> dict:
    """The agencies box: counts over every agency, names only for those ``visible`` (None = every tenant)."""
    if rows is None:
        return {"available": False, "count": 0, "own_text": 0, "items": [], "hidden": 0}
    items = [{"tenant_id": r["tenant_id"], "name": r["name"], "slug": r["slug"], "kind": r["kind"],
              "versions": r["versions"], "last_version_at": _iso(r["last_version_at"]), "own_text": bool(r["own_text"])}
             for r in rows if visible is None or r["tenant_id"] in visible]
    return {"available": True, "count": len(rows), "own_text": sum(1 for r in rows if r["own_text"]),
            "items": items, "hidden": len(rows) - len(items)}


def tripplanner_part(state: str, served: Optional[bool], rows: Optional[list], switches: Optional[list],
                     visible: Optional[frozenset]) -> dict:
    """The TripPlanner box: the AA page and the agency sites that show the tour (catalog.v_tenant_tour_v1 rule), each
    with whether TripPlanner answers that site (tp.hosted)."""
    out: dict = {"aa_page": aa_page(state, served), "basis": "cis_catalog"}
    if rows is None or switches is None or served is None:
        return {**out, "available": False, "agency_pages": 0, "agency_pages_live": 0, "items": [], "hidden": 0}
    by_id = {s["tenant_id"]: s for s in switches}
    shown = [r for r in rows if served and r["servable"] and r["in_service"]
             and by_id.get(r["tenant_id"], {}).get("subscribed")]
    live = {r["tenant_id"] for r in shown if by_id[r["tenant_id"]]["hosted"]}
    items = [{"tenant_id": r["tenant_id"], "name": r["name"], "slug": r["slug"], "site_live": r["tenant_id"] in live}
             for r in shown if visible is None or r["tenant_id"] in visible]
    return {**out, "available": True, "agency_pages": len(shown), "agency_pages_live": len(live), "items": items,
            "hidden": len(shown) - len(items)}


def booking_part(plans, priced) -> dict:
    """The Booking box: trip plans keyed on the tour and whether Booking serves a from price. Unavailable when the
    contract views cannot be read."""
    if plans is None:
        return {"available": False, "plans": 0, "sellable": 0, "from_price": None}
    return {"available": True, "plans": int(plans["plans"] or 0), "sellable": int(plans["sellable"] or 0),
            "from_price": None if priced is None else bool(priced)}


async def impact(pool, tour_id: str, *, visible: Optional[frozenset] = None) -> dict:
    """The impact of publishing the tour ``tour_id``. Raises :class:`TourNotFound` for an unknown id; every other read
    fails soft into its part's ``available: false``."""
    async with pool.acquire() as conn:
        row = await conn.fetchrow(_TOUR_SQL, tour_id)
    if row is None:
        raise TourNotFound(tour_id)
    key, state = row["catalog_key"], _state(row)
    served = await _read(pool, "served", "fetchval", _SERVED_SQL, key)
    rows = await _read(pool, "tenants", "fetch", TENANTS_SQL, key)
    switches = None
    if rows is not None:
        switches = (await _read(pool, "tripplanner", "fetch", TRIPPLANNER_SQL, [r["tenant_id"] for r in rows])
                    if rows else [])
    plans = await _read(pool, "booking_plans", "fetchrow", BOOKING_PLANS_SQL, key)
    priced = await _read(pool, "booking_price", "fetchval", BOOKING_PRICE_SQL, key) if plans is not None else None
    return {
        "tour_id": row["tour_id"], "catalog_key": key, "state": state,
        "tenants": tenants_part(rows, visible),
        "tripplanner": tripplanner_part(state, served, rows, switches, visible),
        "booking": booking_part(plans, priced),
    }
