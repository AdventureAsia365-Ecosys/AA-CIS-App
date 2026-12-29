"""One agency's own publishable text of one served tour (AA-1486, catalog.http.v1 1.8 ``getTenantTourText``).

The hosted tour page of the partner CRM (``/trip/<tour id>?f=<form key>``) shows the agency's text when the agency has
one. "Publishable" and "which version" are the planner's rule (``services/tenant_account/publishable_text.py``: the view
of CIS 404 under the policy of CIS 521) and the fields read as in ``catalog.v_tenant_tour_v1``. One difference: the
agency needs no TripPlanner subscription, because this page is not the planner.

Read as ``cis_app`` on the main pool in one statement (one snapshot): the tenant pool cannot read another agency's
versions, shared.tenants or the settings, and the view is TripPlanner's only. No version, status, score, check result or
price leaves this module.

A 404 carries one reason, checked in this order:

* ``tenant_not_in_service``: no such tenant, the internal one, or an account that is not trial / active / past_due;
* ``tour_not_served``: the catalogue key is retired, paused, a synthetic test tour, or was never served;
* ``no_agency_text``: the tour is served and the agency has no publishable text of it (or neither it nor AA names it).
  AA's text is never the answer.
"""
from __future__ import annotations

import asyncio
import json
import uuid
from typing import Any, Optional

import asyncpg

from services.aa_content.reader import iso_utc
from services.acp_content_writing.ai_marking import version_mark
from services.catalog_http import reader
from services.content_generation.day_parse import written_itinerary_text
from services.tenant_account.agency_approval_settings import T2_REQUIRES_AGENCY_APPROVAL
from services.tenant_account.publishable_text import AGENCY_IN_SERVICE_SQL, APPROVAL_CTE, SERVED_CTES

TENANT_NOT_IN_SERVICE = "tenant_not_in_service"
TOUR_NOT_SERVED = "tour_not_served"
NO_AGENCY_TEXT = "no_agency_text"

# The Dev naming rule of catalog._live_tour (CIS 516): a synthetic test tour is live in v_tour_liveness, never in the
# catalogue. On published_tours aliased pt and raw_tours aliased rt.
SYNTHETIC_TOUR_SQL = (r"(COALESCE(pt.aa_name, '') || E'\n' || COALESCE(rt.src_name, '')) "
                      r"~* '\msynthetic\M|(^|\n)\s*e2e\M'")

# $1 tenant id, $2 the catalogue key, $3 the setting key. Always one row. A blank field is NULL and a blank title is
# AA's, as in the view; jsonb goes out as text, so the read does not depend on a codec of the pool.
TENANT_TEXT_SQL = f"""
WITH page AS (SELECT $2::text AS source_key),
{APPROVAL_CTE},
{SERVED_CTES},
live AS (
    SELECT l.tour_id, pt.aa_name, rt.country, rt.duration
      FROM gold_aa_internal.v_tour_liveness l
      JOIN silver_aa_internal.raw_tours rt ON rt.tour_id = l.tour_id
      JOIN gold_aa_internal.published_tours pt ON pt.tour_id = l.tour_id
     WHERE l.source_id = $2::text AND l.state = 'served'
       AND NOT {SYNTHETIC_TOUR_SQL}
)
SELECT agency.in_service,
       live.tour_id::text AS tour_id,
       (v.id IS NOT NULL) AS has_text,
       COALESCE(NULLIF(btrim(v.rewritten_content ->> 'name'), ''), live.aa_name::text) AS title,
       NULLIF(btrim(v.rewritten_content ->> 'subtitle'), '') AS subtitle,
       NULLIF(btrim(v.rewritten_content ->> 'summary'), '') AS summary,
       (v.rewritten_content -> 'highlights')::text AS highlights,
       (v.rewritten_content -> 'itineraries')::text AS itineraries,
       NULLIF(btrim(v.rewritten_content ->> 'seo_title'), '') AS seo_title,
       NULLIF(btrim(v.rewritten_content ->> 'seo_meta'), '') AS seo_meta,
       live.country::text AS country,
       live.duration::text AS duration,
       v.edit_source,
       v.created_at
  FROM (SELECT EXISTS (SELECT 1 FROM shared.tenants t
                        WHERE t.tenant_id = $1::uuid AND {AGENCY_IN_SERVICE_SQL}) AS in_service) agency
  LEFT JOIN live ON true
  LEFT JOIN served s ON true
  LEFT JOIN gold_aa_internal.tenant_tour_versions v ON v.id = s.id AND v.tenant_id = $1::uuid
"""


class NoTenantText(Exception):  # noqa: N818 - reads as an outcome
    """Nothing to show for this agency and tour; ``reason`` is one of the contract's three."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def _highlights(raw: Optional[str]) -> list[str]:
    value = json.loads(raw) if raw else None
    return [item for item in value if isinstance(item, str)] if isinstance(value, list) else []


def _itinerary(raw: Optional[str]) -> Optional[str]:
    """The stored itinerary as the view renders it: a string as is, a writer-JSON day list as "Day N" blocks, a list of
    strings joined by lines, anything else null."""
    value = json.loads(raw) if raw else None
    if isinstance(value, list):
        days = [v for v in value if isinstance(v, dict)]
        if any("day" in v for v in days):
            value = [{**v, "day": "" if v.get("day") is None else v["day"]} for v in days]
        else:
            value = [v for v in value if isinstance(v, str)]
    elif not isinstance(value, str):
        return None
    return written_itinerary_text(value).strip(" ") or None


async def read(pool: Any, tenant_id: str, source_id: str) -> dict:
    """The contract ``TenantTourText``. :class:`NoTenantText` when there is none,
    :class:`~services.catalog_http.reader.CatalogUnavailable` when the main pool cannot answer."""
    try:
        tenant = str(uuid.UUID(tenant_id))
    except ValueError as exc:
        raise NoTenantText(TENANT_NOT_IN_SERVICE) from exc
    if pool is None:
        raise reader.CatalogUnavailable("main pool not configured")
    try:
        row = await asyncio.wait_for(
            pool.fetchrow(TENANT_TEXT_SQL, tenant, source_id, T2_REQUIRES_AGENCY_APPROVAL),
            timeout=reader.ACQUIRE_TIMEOUT_S)
    except (*reader.POOL_ERRORS, asyncpg.PostgresError) as exc:
        raise reader.CatalogUnavailable(f"tenant text: {type(exc).__name__}") from exc
    if not row["in_service"]:
        raise NoTenantText(TENANT_NOT_IN_SERVICE)
    if row["tour_id"] is None:
        raise NoTenantText(TOUR_NOT_SERVED)
    if not row["has_text"] or not (row["title"] or "").strip():   # a page needs a title: the agency's, else AA's
        raise NoTenantText(NO_AGENCY_TEXT)
    return {
        "tenant_id": tenant,
        "source_id": source_id,
        "tour_id": row["tour_id"],
        "title": row["title"],
        "subtitle": row["subtitle"],
        "summary": row["summary"],
        "highlights": _highlights(row["highlights"]),
        "itinerary_text": _itinerary(row["itineraries"]),
        "seo_title": row["seo_title"],
        "seo_meta": row["seo_meta"],
        "country": row["country"],
        "duration": row["duration"],
        "text_updated_at": iso_utc(row["created_at"]),
        "ai": version_mark(row["edit_source"], row["created_at"]),
    }


__all__ = ["NO_AGENCY_TEXT", "NoTenantText", "TENANT_NOT_IN_SERVICE", "TENANT_TEXT_SQL", "TOUR_NOT_SERVED", "read"]
