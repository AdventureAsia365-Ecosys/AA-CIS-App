"""AA-1495 — how far a place's point may be from the model's hint before the two disagree (setting
`cis.places.hint_conflict_km`, services/places/policy.py).

Two readers: geomatch.accept refuses a candidate that only the tour's route backs (`hint_conflict`), and
services/places/validity.py lists a place in use whose stored point is that far from its stored hint. The distance says
that one of the two points is wrong, never which one. Pure, but for the SQL text."""
from __future__ import annotations

from typing import Optional

from services.places import geomatch, guards

CONFLICT = "hint_conflict"      # the reason of a refused candidate and of a refused name


def limit_km(name: Optional[str], km: float) -> Optional[float]:
    """The distance for this name: `km`, twice that for a long or area feature (the ratio of the two acceptance radii:
    both points may be right), None for a line, whose point is one spot on it."""
    kind = geomatch.feature_kind(name)
    if kind == geomatch.LINEAR:
        return None
    long = kind == geomatch.AREA or geomatch.radius_km(name or "") > geomatch.ACCEPT_KM
    return km * (geomatch.LONG_FEATURE_KM / geomatch.ACCEPT_KM if long else 1.0)


def over(name: Optional[str], lat, lng, hint_lat, hint_lng, km: Optional[float]) -> Optional[float]:
    """The distance (km) between a point and its hint when it is over the limit, else None (also without a hint)."""
    if km is None or None in (lat, lng, hint_lat, hint_lng):
        return None
    limit = limit_km(name, km)
    gap = guards.km(float(lat), float(lng), float(hint_lat), float(hint_lng))
    return gap if limit is not None and gap > limit else None


# The stored hint of a shared.destinations row `d`, and its distance from the point (NULL without a hint). A first cut
# in SQL: `over` decides.
HINT_COLUMNS = """(d.geocoder_meta #>> '{hint,0}')::float8 AS hint_lat,
           (d.geocoder_meta #>> '{hint,1}')::float8 AS hint_lng"""
GAP_SQL = """(CASE WHEN jsonb_typeof(d.geocoder_meta -> 'hint') = 'array' THEN
           2 * 6371 * asin(least(1, sqrt(
               power(sin(radians(d.lat - (d.geocoder_meta #>> '{hint,0}')::float8) / 2), 2)
               + cos(radians(d.lat)) * cos(radians((d.geocoder_meta #>> '{hint,0}')::float8))
                 * power(sin(radians(d.lng - (d.geocoder_meta #>> '{hint,1}')::float8) / 2), 2)))) END)"""
