"""AA-1414 (AA-1315) — photo coverage per country and per Drive source, for Content › Photos › Overview.

* Tours: every live tour of the admin pool by where its cover comes from (services/photos/covers.py, the chain the pool
  serves): its own photos, a photo of its main place, the nearest photo place, any photo of the country, or none. So a
  country with "none" has no photo at all to show, and "country" says which tours borrow a picture.
* Sources: the folders of each photo source by link (a tour, waiting for a person, no tour, a folder of places) and its
  photos (with a place, flagged as another country's and hidden until a person answers).

Read only, database only.
"""
from __future__ import annotations

from typing import Optional

from services.photos import covers
from services.photos import folder_links as FL

NO_COVER = "none"
LEVELS = (*covers.LEVELS, NO_COVER)
SOURCE_NUMBERS = ("folders", "folders_linked", "folders_waiting", "folders_unlinked", "folders_places", "photos",
                  "photos_with_place", "photos_flagged")
# A folder counts while it holds photos. matched: the folders of the source were matched at least once (link rows).
SOURCES_SQL = f"""
    WITH folder AS (
        SELECT l.drive_source_id, count(*) AS folders,
               count(*) FILTER (WHERE l.tour_id IS NOT NULL) AS folders_linked,
               count(*) FILTER (WHERE l.state IN ('review', 'confirm')
                                   OR l.reason = '{FL.R_RENAMED_OTHER_SKU}') AS folders_waiting,
               count(*) FILTER (WHERE l.tour_id IS NULL AND (l.state = 'unlinked' OR l.reason = '{FL.R_NO_TOUR}'))
                   AS folders_unlinked,
               count(*) FILTER (WHERE l.state = 'library' OR (l.state = 'hand' AND l.reason = 'library'))
                   AS folders_places
          FROM shared.photo_folder_link l WHERE l.photos > 0 GROUP BY l.drive_source_id
    ), photo AS (
        SELECT p.drive_source_id, count(*) AS photos, count(p.destination_id) AS photos_with_place,
               count(*) FILTER (WHERE {FL.open_flag("p")}) AS photos_flagged
          FROM shared.place_photo p WHERE p.status NOT IN ('gone', 'rejected') GROUP BY p.drive_source_id
    )
    SELECT s.id::text AS source_id, s.label, s.kind, s.active, c.name AS country,
           f.drive_source_id IS NOT NULL AS matched,
           {", ".join(f"coalesce({'f' if n.startswith('folders') else 'p'}.{n}, 0) AS {n}" for n in SOURCE_NUMBERS)}
      FROM shared.drive_source s
      JOIN shared.countries c ON c.iso2 = s.country_iso2
      LEFT JOIN folder f ON f.drive_source_id = s.id
      LEFT JOIN photo p ON p.drive_source_id = s.id
     WHERE s.kind IN ('auto', 'tour_folders', 'place_library') AND (s.active OR p.photos > 0)
       AND ($1::text IS NULL OR c.name = $1)
     ORDER BY c.name, s.label, s.id"""


def by_country(tours, sources: list[dict]) -> list[dict]:
    """One entry per country with live tours or a photo source: tours per cover level, and its sources. Pure."""
    out: dict[str, dict] = {}

    def entry(country: Optional[str]) -> dict:
        name = country or "?"
        return out.setdefault(name, {"country": name, "tours": {"live": 0, **dict.fromkeys(LEVELS, 0)}, "sources": []})
    for t in tours:
        cell = entry(t["country"])["tours"]
        cell["live"] += 1
        cell[covers.level_of(t) or NO_COVER] += 1
    for s in sources:
        entry(s["country"])["sources"].append(s)
    return [out[c] for c in sorted(out)]


async def report(conn, country: Optional[str] = None) -> dict:
    """{countries: [...], totals}. Reads raw_tours with the AA master pinned, like the pool."""
    from api.routers.v1_tours import _POOL_BASE_CONDITIONS
    from services.places.store import _catalog_fetch

    conditions, args = list(_POOL_BASE_CONDITIONS), []
    if country:
        conditions, args = [*conditions, "rt.country = $1"], [country]
    tours = await _catalog_fetch(conn, covers.coverage_sql(conditions), *args)
    countries = by_country(tours, [dict(r) for r in await conn.fetch(SOURCES_SQL, country)])
    keys = ("live", *LEVELS)
    return {"countries": countries,
            "totals": {"tours": {k: sum(c["tours"][k] for c in countries) for k in keys},
                       **{k: sum(s[k] for c in countries for s in c["sources"]) for k in SOURCE_NUMBERS}}}
