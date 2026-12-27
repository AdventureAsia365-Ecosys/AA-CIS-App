"""AA-1367 (S308) — the rename report of the photo folders: per country, how many Drive tour folders the sync matched by
the tour SKU, by the tour name only (still to rename), by hand, or not at all, and which active tours have no SKU (their
folder can only match by name or by hand). Read by GET /admin/photos/sku-report (Content › Photos › Import sheet).

It reads what the last sync wrote (shared.place_photo.tour_match_rule, CIS 528), so a folder renamed in Drive moves to
"by SKU" after the next sync. A folder that starts with a SKU two active tours share is reported as sku_duplicate (the
sync never matches it).

AA-1427 (S313): the SKU may also end the folder name (match.find_folder_sku); a folder whose name starts and ends with
two different SKUs is reported as sku_conflict (never matched).
"""
from __future__ import annotations

from typing import Optional

from services.content_workspace.sku_alias import alias_rows
from services.photos.match import SKU_CONFLICT, SKU_DUPLICATE, build_sku_index, find_folder_sku, sku_key

LIST_MAX = 500   # technical-constant: rows of each list in one answer (the counts are complete)

FOLDERS_SQL = """
    SELECT p.country, p.folder_path, max(p.tour_folder) AS tour_folder, count(*) AS photos,
           CASE WHEN bool_or(p.match_source = 'manual') THEN 'manual'
                WHEN bool_or(p.tour_match_rule = 'sku') THEN 'sku'
                WHEN bool_or(p.tour_match_rule = 'name') THEN 'name'
                ELSE 'unmatched' END AS rule,
           min(rt.src_name) AS tour_name, min(rt.sku) AS tour_sku
      FROM shared.place_photo p
      LEFT JOIN silver_aa_internal.raw_tours rt ON rt.tour_id = p.tour_id
     WHERE p.status <> 'rejected' AND p.status <> 'gone' AND p.tour_folder IS NOT NULL
       AND ($1::text IS NULL OR p.country = $1)
     GROUP BY p.country, p.folder_path
     ORDER BY p.country, p.folder_path"""
TOURS_SQL = """SELECT rt.tour_id::text AS tour_id, rt.country, rt.src_name, rt.sku
                 FROM silver_aa_internal.raw_tours rt
                WHERE rt.source_status = 'active' AND rt.deleted_at IS NULL
                ORDER BY rt.country, rt.src_name"""
RULES = ("sku", "name", "manual", "unmatched", SKU_DUPLICATE, SKU_CONFLICT)


def build(folder_rows, tour_rows, country: Optional[str] = None, aliases=()) -> dict:
    """Pure: the report from the folder rows (FOLDERS_SQL) and every active tour (TOURS_SQL; the SKU index is global,
    the tour counts are per country); ``aliases``: (tour id, old SKU) rows (AA-1482)."""
    tours = [dict(r) for r in tour_rows]
    index = build_sku_index([*((t["tour_id"], t["sku"]) for t in tours), *aliases])
    per: dict[str, dict] = {}

    def bucket(c: str) -> dict:
        return per.setdefault(c, {"country": c, "tours": 0, "tours_with_sku": 0, "tours_without_sku": 0,
                                  **{f"folders_{r}": 0 for r in RULES}})

    no_sku = []
    for t in tours:
        if country and t["country"] != country:
            continue
        b = bucket(t["country"] or "?")
        b["tours"] += 1
        if sku_key(t["sku"]):
            b["tours_with_sku"] += 1
        else:
            b["tours_without_sku"] += 1
            no_sku.append({"tour_id": t["tour_id"], "name": t["src_name"], "country": t["country"]})
    to_rename = []
    for r in folder_rows:
        d = dict(r)
        found = find_folder_sku(d["tour_folder"], index)
        rule = d["rule"]
        if rule != "manual" and found.conflict:
            rule = SKU_CONFLICT
        elif rule != "manual" and found.duplicate:
            rule = SKU_DUPLICATE
        bucket(d["country"])[f"folders_{rule}"] += 1
        if rule in ("name", "unmatched", SKU_DUPLICATE, SKU_CONFLICT):
            to_rename.append({"country": d["country"], "folder_path": d["folder_path"], "folder": d["tour_folder"],
                              "photos": int(d["photos"]), "rule": rule, "tour_name": d["tour_name"],
                              "tour_sku": sku_key(d["tour_sku"]) or None, "folder_sku": found.sku,
                              "folder_skus": list(found.conflict)})
    duplicates = [{"sku": k, "tours": len(v)} for k, v in sorted(index.duplicates.items())]
    return {"countries": sorted(per.values(), key=lambda b: b["country"]),
            "folders_to_rename": to_rename[:LIST_MAX], "folders_to_rename_total": len(to_rename),
            "tours_without_sku": no_sku[:LIST_MAX], "tours_without_sku_total": len(no_sku),
            "duplicate_skus": duplicates}


async def report(conn, country: Optional[str] = None) -> dict:
    return build(await conn.fetch(FOLDERS_SQL, country), await conn.fetch(TOURS_SQL), country,
                 await alias_rows(conn))
