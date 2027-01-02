"""AA-1495 — the place pipeline's values of the platform settings registry (Platform > Settings):

    cis.places.relookup_max_names          the names one confirmed relookup puts back in the lookup queue
    cis.places.relookup_max_tours          the tours one relookup request may list
    cis.places.town_search_enabled         a town the normal search misses is searched once more among towns only
    cis.places.partial_route_hint_enabled  a town far from a partly located route is accepted when the map search
                                           and the model agree on its point (flagged `partial_route`)

A key this checkout's compiled defaults lack serves its ``SEEDED`` value, the default its migration seeds;
tests/unit/test_aa1495_relookup.py keeps the two equal."""
from __future__ import annotations

from typing import Any

RELOOKUP_MAX_NAMES_KEY = "cis.places.relookup_max_names"
RELOOKUP_MAX_TOURS_KEY = "cis.places.relookup_max_tours"
TOWN_SEARCH_KEY = "cis.places.town_search_enabled"
PARTIAL_ROUTE_KEY = "cis.places.partial_route_hint_enabled"
SEEDED: dict[str, Any] = {
    RELOOKUP_MAX_NAMES_KEY: 400,
    RELOOKUP_MAX_TOURS_KEY: 100,
    TOWN_SEARCH_KEY: True,
    PARTIAL_ROUTE_KEY: True,
}


async def _value(key: str) -> Any:
    from shared import settings

    try:
        return await settings.aget(key)
    except KeyError:
        return SEEDED[key]


async def relookup_max_names() -> int:
    return int(await _value(RELOOKUP_MAX_NAMES_KEY))


async def relookup_max_tours() -> int:
    return int(await _value(RELOOKUP_MAX_TOURS_KEY))


async def town_search_enabled() -> bool:
    return bool(await _value(TOWN_SEARCH_KEY))


async def partial_route_hint_enabled() -> bool:
    return bool(await _value(PARTIAL_ROUTE_KEY))
