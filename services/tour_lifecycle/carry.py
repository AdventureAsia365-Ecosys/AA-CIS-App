"""AA-1493: what belongs to the TOUR, not to one version of it, moves to the version that goes live (service.supersede,
service.set_active): the supplier link and the photos. The SKU has its own rule (sku_rules.py).

- **Supplier.** ``raw_tours.supplier_id`` is copied when the Provider of the two versions is the same company
  (``same_company``) and the new live version has none. Another company: the version stays without a supplier, so the
  report of unlinked tours lists it (services/content_workspace/store.unlinked_report) and a person links it.
- **Photos.** Every photo of the key's superseded versions moves with its role: the chosen cover, the in-article ones,
  and how it was matched (a hand-set photo stays hand-set). One cover per tour (CIS 541's unique index): the live
  version's own cover wins, else the one of the version just replaced, else of the newest older version.

After the commit ``effects.match_photos`` queues the photo match of the tour's country: the folder links follow the new
version, and a folder the automatic match gave to the tour is judged again on the new name and SKU.
"""
from __future__ import annotations

from typing import Any, Iterable, Optional

from services.content_workspace.suppliers import normalize
from services.ingestion.tour_match import same_provider

_VERSIONS_SQL = """
    SELECT tour_id::text AS tour_id, provider, supplier_id::text AS supplier_id, country_iso2::text AS country_iso2
      FROM silver_aa_internal.raw_tours WHERE tour_id = ANY($1::uuid[])"""
_SUPPLIER_SQL = "UPDATE silver_aa_internal.raw_tours SET supplier_id = $2::uuid WHERE tour_id = $1::uuid"

# $1 the version that goes live, $2 the version(s) it just replaced.
_PHOTOS_SQL = """
    WITH older AS (
        SELECT o.tour_id, o.tour_id = ANY($2::uuid[]) AS just_replaced, o.source_version
          FROM silver_aa_internal.raw_tours o
          JOIN silver_aa_internal.raw_tours n ON n.source_group_id = o.source_group_id
         WHERE n.tour_id = $1::uuid AND o.tour_id <> n.tour_id
           AND o.source_status = 'superseded' AND o.deleted_at IS NULL
    ), cover AS (
        SELECT p.id FROM shared.place_photo p JOIN older o ON o.tour_id = p.tour_id
         WHERE p.photo_kind = 'tour_cover' AND p.status <> 'rejected'
           AND NOT EXISTS (SELECT 1 FROM shared.place_photo own WHERE own.tour_id = $1::uuid
                              AND own.photo_kind = 'tour_cover' AND own.status <> 'rejected')
         ORDER BY o.just_replaced DESC, o.source_version DESC, p.id LIMIT 1
    )
    UPDATE shared.place_photo p
       SET tour_id = $1::uuid, updated_at = now(),
           photo_kind = CASE WHEN p.photo_kind = 'tour_cover' AND p.id NOT IN (SELECT id FROM cover) THEN NULL
                             ELSE p.photo_kind END,
           sort_order = CASE WHEN p.photo_kind = 'tour_cover' AND p.id NOT IN (SELECT id FROM cover) THEN NULL
                             ELSE p.sort_order END
      FROM older o
     WHERE p.tour_id = o.tour_id
    RETURNING p.photo_kind"""


def same_company(a: Optional[str], b: Optional[str]) -> bool:
    """Two Provider texts name one company: equal as the upload match compares them, or equal without accents,
    punctuation and company-form words ("Lumen Travel Co., Ltd" = "Lumen Travel")."""
    return same_provider(a, b) or (normalize(a) != "" and normalize(a) == normalize(b))


async def _supplier(conn, new: dict, old: dict) -> str:
    """none (the replaced version had no supplier) | own | carried | not_linked (another company)."""
    if new["supplier_id"]:
        return "own"
    if not old["supplier_id"]:
        return "none"
    if not same_company(old["provider"], new["provider"]):
        return "not_linked"
    await conn.execute(_SUPPLIER_SQL, new["tour_id"], old["supplier_id"])
    return "carried"


async def carry(conn, out: Any, replaced: Iterable[str]) -> None:
    """Move what belongs to the tour from the version(s) an action just superseded to ``out.tour_id``, in the action's
    transaction. ``out.extra``: ``carried`` (what moved, for the answer) and ``photo_countries`` (after the commit)."""
    replaced = list(replaced)
    if not replaced:
        return
    rows = {r["tour_id"]: dict(r) for r in await conn.fetch(_VERSIONS_SQL, [out.tour_id, *replaced])}
    new, old = rows.get(out.tour_id), rows.get(replaced[0])
    if not new or not old:
        return
    supplier = await _supplier(conn, new, old)
    kinds = [r["photo_kind"] for r in await conn.fetch(_PHOTOS_SQL, out.tour_id, replaced)]
    out.extra["carried"] = {"supplier": supplier, "photos": len(kinds), "cover": "tour_cover" in kinds}
    out.extra["photo_countries"] = sorted({r["country_iso2"] for r in rows.values() if r["country_iso2"]})


__all__ = ["carry", "same_company"]
