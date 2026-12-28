"""AA-1181 (S299) slice (c) — the catalog place picker of the hand-made tour editor: the places a day card offers come
from the destinations CIS already owns (shared.destinations, ~8k rows, cis_app holds SELECT), not from free text.

What a day card stores does not change: ``manual_facts.days[].places`` stays a list of names, rendered into the
``Places:`` line of ``src_itineraries`` that every reader (S1, atomize, the place matching) parses. A picked place is
stored under its catalog name, so the tour text and the catalog agree. A destination is told apart by its normalised
name (``services.places.names.name_norm``, the identity key of shared.destinations: "Hội An" == "Hoi-An" == "hoi an"),
so a name typed before the picker existed is recognised when it equals a catalog place.

A name that matches no catalog place is a *typed* place: allowed while the setting
``cis.content.manual_tour.typed_places`` is on (the catalog grows from the pipeline, so a new village may not be in it
yet), flagged in the editor and listed by the required list (a hint; a required item when the setting is off).

Every read fails soft: when the destinations cannot be read the picker says so and nothing is flagged or refused.
"""
from __future__ import annotations

from typing import Iterable, Optional

import structlog

from services.places import geomatch, name_filter
from services.places.names import name_norm

logger = structlog.get_logger()

# The catalog key of a destination row: its normalised name, or the lower-cased name for an old row the backfill has
# not normalised yet. Merged rows (duplicate_of set) are not offered and not recognised: their keeper is.
_KEY = "COALESCE(d.name_norm, lower(d.name))"
_SEARCH_SQL = f"""
    SELECT d.id::text AS id, d.name, d.country, d.country_iso2::text AS country_iso2,
           d.geo_precision, d.geocoder_meta ->> 'result_type' AS result_type
      FROM shared.destinations d
     WHERE d.duplicate_of IS NULL AND {_KEY} LIKE $1
     ORDER BY ({_KEY} = $2) DESC, ({_KEY} LIKE $3) DESC, COALESCE(d.country_iso2::text = $4, false) DESC,
              lower(d.name), d.id
     LIMIT $5
"""
_KNOWN_SQL = f"""
    SELECT DISTINCT ON ({_KEY}) {_KEY} AS key, d.name
      FROM shared.destinations d
     WHERE d.duplicate_of IS NULL AND {_KEY} = ANY($1::text[])
     ORDER BY {_KEY}, d.id
"""


def key(name: Optional[str]) -> str:
    """The catalog key of a place name ('' for no name)."""
    return name_norm(name)


async def _fetch(pool, sql: str, *args) -> Optional[list]:
    """Rows, or None when the destinations cannot be read (any error; the picker degrades)."""
    if pool is None:
        return None
    try:
        # A transaction of its own: on a shared connection a failed read is a savepoint rollback (suppliers.py rule).
        async with pool.acquire() as conn, conn.transaction():
            return await conn.fetch(sql, *args)
    except Exception as exc:  # noqa: BLE001 — degrade to "the catalog cannot be read"
        logger.warning("aa1181_places_unreadable", error=type(exc).__name__)
        return None


def kind_of(name: str, precision: Optional[str], result_type: Optional[str]) -> str:
    """'route' | 'area' | 'place': what a catalog row is, as a label for the picker (AA-1314). Nothing is hidden or
    refused on it. A row stored as a line, a travel leg ("A to B") or a linear feature (river, road, trail) is a route;
    a row stored as an area or an area feature (national park, delta) is an area."""
    feature = geomatch.feature_kind(name, result_type)
    if (precision == "line" or feature == geomatch.LINEAR
            or name_filter.classify(name).cause == name_filter.ROUTE_SEGMENT):
        return "route"
    return "area" if precision == "area" or feature == geomatch.AREA else "place"


async def search(pool, query: str, *, country: Optional[str], limit: int) -> Optional[list[dict]]:
    """Catalog places whose name contains the query (accent-, case- and punctuation-blind): the exact name first, then
    names that start with it, then the tour's country (a place of another country stays offered: a tour may cross a
    border), then by name. Each with its :func:`kind_of`. [] for a blank query; None when the catalog cannot be read."""
    q = key(query)
    if not q:
        return []
    cc = (country or "").strip().upper() or None
    rows = await _fetch(pool, _SEARCH_SQL, f"%{q}%", q, f"{q}%", cc, limit)
    if rows is None:
        return None
    return [{"id": r["id"], "name": r["name"], "country": r["country"],
             "country_iso2": (r["country_iso2"] or "").strip() or None,
             "kind": kind_of(r["name"], r["geo_precision"], r["result_type"])} for r in rows]


async def known(pool, names: Iterable[Optional[str]]) -> Optional[dict[str, str]]:
    """{catalog key: catalog name} of the given names that are catalog places; None when the catalog cannot be read."""
    wanted = sorted({k for k in (key(n) for n in names) if k})
    if not wanted:
        return {}
    rows = await _fetch(pool, _KNOWN_SQL, wanted)
    return None if rows is None else {r["key"]: r["name"] for r in rows}


def day_places(facts: dict) -> list[str]:
    """Every place name of the stored form's day cards, in order."""
    return [p for d in facts.get("days") or [] for p in d.get("places") or []]


def typed(facts: dict, catalog: Optional[dict[str, str]]) -> tuple[list[int], list[str]]:
    """(the day numbers that hold a typed place, the typed names in order, once each) of a stored form, given the
    :func:`known` answer for its places. Nothing is typed when the catalog could not be read (None)."""
    if catalog is None:
        return [], []
    days, names, seen = [], [], set()
    for i, d in enumerate(facts.get("days") or []):
        odd = [p for p in d.get("places") or [] if key(p) not in catalog]
        if odd:
            days.append(i + 1)
        for p in odd:
            if p.lower() not in seen:
                seen.add(p.lower())
                names.append(p)
    return days, names


__all__ = ["day_places", "key", "kind_of", "known", "search", "typed"]
