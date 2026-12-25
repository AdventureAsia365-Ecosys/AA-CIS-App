"""AA-1482 — the old SKUs a tour still answers to (silver_aa_internal.tour_sku_alias).

When a tour moves from an older SKU to one in the new format (sku_format.py), the older one is kept: the photo folders
and the sheets that still carry it keep naming the same tour, and no other tour can take it. Any other change of a SKU
(a typing mistake corrected) keeps nothing, as before.

An old SKU that two tours shared is kept for each of them that moves, so it stays a shared SKU: build_sku_index puts it
in ``duplicates`` and a folder with it goes to a person, whichever tour moved first.
"""
from __future__ import annotations

from typing import Optional

from services.content_workspace.sku_format import sku_format
from services.photos.match import MIN_SKU_LEN

# One row per active tour and old SKU, the shape build_sku_index reads.
ALIAS_ROWS_SQL = """
    SELECT rt.tour_id::text AS tour_id, a.sku_key AS sku
      FROM silver_aa_internal.tour_sku_alias a
      JOIN silver_aa_internal.raw_tours rt ON COALESCE(rt.source_group_id, rt.tour_id) = a.group_key
     WHERE rt.source_status = 'active' AND rt.deleted_at IS NULL"""
IS_ALIAS_SQL = """
    SELECT EXISTS (SELECT 1 FROM silver_aa_internal.tour_sku_alias
                    WHERE sku_key = $1 AND group_key::text = $2) AS is_alias"""
KEEP_SQL = """
    INSERT INTO silver_aa_internal.tour_sku_alias (sku_key, group_key, created_by)
    SELECT $2, COALESCE(rt.source_group_id, rt.tour_id), $3
      FROM silver_aa_internal.raw_tours rt WHERE rt.tour_id = $1::uuid
    ON CONFLICT (sku_key, group_key) DO NOTHING"""


async def alias_rows(conn) -> list[tuple[str, str]]:
    """(tour id, old SKU) of every active tour that has one."""
    return [(r["tour_id"], r["sku"]) for r in await conn.fetch(ALIAS_ROWS_SQL)]


async def is_alias_of(conn, key: str, group_key: Optional[str]) -> bool:
    """Is ``key`` an old SKU of the tour ``group_key``?"""
    return bool(group_key) and bool(await conn.fetchval(IS_ALIAS_SQL, key, str(group_key)))


async def keep_old(conn, tour_id: str, *, old: Optional[str], new: Optional[str], actor: str) -> bool:
    """After a SKU change: keep the old SKU when the tour moved from an older format to the new one."""
    if not old or not new or old == new:
        return False
    if len(old) < MIN_SKU_LEN:
        return False          # too short to be read in a folder name, and the table refuses it
    fmt = await sku_format()
    if fmt.matches(old) or not fmt.matches(new):
        return False
    await conn.execute(KEEP_SQL, tour_id, old, (actor or "admin")[:128])
    return True


__all__ = ["ALIAS_ROWS_SQL", "alias_rows", "is_alias_of", "keep_old"]
