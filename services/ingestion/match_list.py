"""AA-1491 — the match list of an import: pairs of a new SKU and an old tour id that a person gives with the file, for
the tours no text rule can pair (a rewritten itinerary, a tour deleted without one). A listed row waits in Duplicate
Review against the tour of its pair, before any likeness test; the list decides nothing else (the person still chooses
Replace, Merge or Create a new tour), and a row without a usable itinerary is skipped as before.

A list with a mistake is refused before anything is written, so a pair is never dropped silently and the row saved as a
second tour. A SKU that is not in the file is only reported (``unused``): one list may serve every tab of a workbook.
"""
from __future__ import annotations

import uuid
from typing import Any, Iterable, Mapping, Optional

from services.ingestion import policy

# An older version answers the id of the live one, as in tour_match.py.
_TOURS_SQL = """
SELECT rt.tour_id::text AS asked, COALESCE(live.tour_id, rt.tour_id)::text AS tour_id,
       rt.source_group_id::text AS source_group_id, rt.src_name, rt.duration, rt.provider,
       live.tour_id IS NOT NULL AS live,
       (SELECT max(k.deleted_at) FROM silver_aa_internal.raw_tours k
         WHERE COALESCE(k.source_group_id, k.tour_id) = COALESCE(rt.source_group_id, rt.tour_id)) AS key_deleted_at
FROM silver_aa_internal.raw_tours rt
LEFT JOIN LATERAL (
    SELECT k.tour_id FROM silver_aa_internal.raw_tours k
     WHERE COALESCE(k.source_group_id, k.tour_id) = COALESCE(rt.source_group_id, rt.tour_id)
       AND k.source_status = 'active' AND k.deleted_at IS NULL
     LIMIT 1) live ON true
WHERE rt.tenant_id = $1::uuid AND rt.tour_id = ANY($2::uuid[])
"""


def sku_of(row: Mapping[str, Any]) -> str:
    from services.content_workspace.sku import normal

    return normal(str(row.get("sku") or ""))


def _pairs(matches: Iterable[Mapping[str, Any]]) -> dict[str, str]:
    """{SKU: tour id}; ValueError names the first line that cannot be used."""
    pairs: dict[str, str] = {}
    for n, m in enumerate(matches, start=1):
        sku = sku_of(m)
        if not sku:
            raise ValueError(f"Match list, line {n}: the SKU is missing.")
        try:
            tour_id = str(uuid.UUID(str(m.get("tour_id") or "").strip()))
        except ValueError:
            raise ValueError(f"Match list, line {n} ({sku}): the tour id is not valid. Copy the full id of the tour.")
        if pairs.setdefault(sku, tour_id) != tour_id:
            raise ValueError(f"Match list, line {n}: {sku} is listed with two different tours.")
    limit = policy.upload_max_tours()
    if len(pairs) > limit:
        raise ValueError(f"The match list has {len(pairs)} pairs. The limit is {limit}, the most tours of one file.")
    return pairs


async def load(conn: Any, tenant_id: str, matches: Optional[Iterable[Mapping[str, Any]]]) -> dict[str, dict]:
    """{SKU: the tour of its pair}. ValueError when a line is wrong or names a tour CIS does not have."""
    pairs = _pairs(matches or [])
    if not pairs:
        return {}
    tours = {r["asked"]: dict(r) for r in await conn.fetch(_TOURS_SQL, tenant_id, sorted(set(pairs.values())))}
    unknown = [sku for sku, tour_id in pairs.items() if tour_id not in tours]
    if unknown:
        raise ValueError(f"Match list: no tour in CIS has the id given for {', '.join(unknown)}. Nothing was imported.")
    return {sku: tours[tour_id] for sku, tour_id in pairs.items()}


def unused(listed: Mapping[str, Any], rows: Iterable[Mapping[str, Any]]) -> list[str]:
    """The listed SKUs that no row of the file has."""
    return sorted(set(listed) - {sku_of(r) for r in rows})


def message(tour: Mapping[str, Any]) -> str:
    text = f"Your match list pairs this row with the tour '{tour['src_name']}' ({tour['duration'] or '?'})"
    if not tour["live"] and tour["key_deleted_at"] is not None:
        return (f"{text}, deleted on {tour['key_deleted_at'].date().isoformat()} — Duplicate Review will offer "
                "Restore or Create a new tour.")
    return f"{text}. Duplicate Review will ask you to decide."
