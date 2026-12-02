"""services.acp_content_writing.trip_claim_settings — AA-1169 (S300): the modes of the two blog F17 trip-fact findings
the S300 agent panel on the W5 T9 re-measure (w5-t9-r2) asked for, and the threshold one of them uses.

- ``cis.t9.background_visit_mode``: a background-only place of the seed (named only in a "Place background" bullet)
  written as part of the trip: "That makes the day a look at two kinds of heritage at once ... a monastic site"
  (trip_claims.background_visits / background_in_seo).
- ``cis.t9.trip_framing_mode``: the brand's framing written as a property of this trip ("Lake X Family Trip", "this
  stretch suits that approach") when the seed's trip lines and Facts do not state it (trip_claims.framing_claims).
- ``cis.t9.background_descriptor_min`` (int 1..5, default 2): how many describing words of the background bullet (words
  no trip line uses) a sentence must carry to be read as that place when it does not name it.

The modes follow the quality detector modes (cis.quality_detectors.*): ``enforce`` (an F17 finding: blocking, sent to
the sentence repair), ``shadow`` (the default, S300 tech lead / AA-1050 "shadow first": recorded on the trip-fact
context and logged, never blocking, never repaired, until the w5-t9-r3 measurement shows the precision) and ``off``
(not run). AA-1169 r5 (CIS 515, S301) adds two more modes, same values, seed ``shadow``:
``cis.t9.wildlife_sighting_mode`` and ``cis.t9.place_geography_mode`` (trip_place_claims.py). A detector "warn" has no
F17 form (an F17 body finding always blocks), hence ``off`` in its place. All are quality keys
(settings_keys.ALL_KEYS: evidence-gated, maker-checker, in settings_fp and the change-control gates lock; CIS 512). The
readers never raise: an unreadable or unknown value is the seed default. A caller that pins a value (a test, a $0
replay) passes it; ``None`` reads the setting in force.
"""
from __future__ import annotations

from typing import Optional

import structlog

from services.quality import settings_keys

logger = structlog.get_logger()

ENFORCE, SHADOW, OFF = "enforce", "shadow", "off"
MODES = (ENFORCE, SHADOW, OFF)
BACKGROUND_VISIT_KEY = settings_keys.T9_BACKGROUND_VISIT_MODE
TRIP_FRAMING_KEY = settings_keys.T9_TRIP_FRAMING_MODE
DESCRIPTOR_MIN_KEY = settings_keys.T9_BACKGROUND_DESCRIPTOR_MIN
WILDLIFE_SIGHTING_KEY = settings_keys.T9_WILDLIFE_SIGHTING_MODE  # AA-1169 r5 (CIS 515)
PLACE_GEOGRAPHY_KEY = settings_keys.T9_PLACE_GEOGRAPHY_MODE      # AA-1169 r5 (CIS 515)
DEFAULTS = {BACKGROUND_VISIT_KEY: SHADOW, TRIP_FRAMING_KEY: SHADOW, DESCRIPTOR_MIN_KEY: 2,
            WILDLIFE_SIGHTING_KEY: SHADOW, PLACE_GEOGRAPHY_KEY: SHADOW}
DESCRIPTOR_MIN_BOUNDS = (1, 5)


def _read(key: str):
    try:
        from shared import settings
        value = settings.get(key)
        return DEFAULTS[key] if value is None else value
    except Exception as exc:  # a read problem never breaks a gate
        logger.warning("trip_claim_setting_unreadable", key=key, error=str(exc)[:200])
        return DEFAULTS[key]


def _mode(key: str, pinned: Optional[str]) -> str:
    raw = str(pinned if pinned is not None else _read(key)).strip().lower()
    return raw if raw in MODES else DEFAULTS[key]


def background_visit_mode(pinned: Optional[str] = None) -> str:
    return _mode(BACKGROUND_VISIT_KEY, pinned)


def trip_framing_mode(pinned: Optional[str] = None) -> str:
    return _mode(TRIP_FRAMING_KEY, pinned)


def wildlife_sighting_mode(pinned: Optional[str] = None) -> str:
    return _mode(WILDLIFE_SIGHTING_KEY, pinned)


def place_geography_mode(pinned: Optional[str] = None) -> str:
    return _mode(PLACE_GEOGRAPHY_KEY, pinned)


def descriptor_min(pinned: Optional[int] = None) -> int:
    raw = pinned if pinned is not None else _read(DESCRIPTOR_MIN_KEY)
    try:
        value = int(raw)
    except (TypeError, ValueError):
        value = DEFAULTS[DESCRIPTOR_MIN_KEY]
    lo, hi = DESCRIPTOR_MIN_BOUNDS
    return min(hi, max(lo, value))


__all__ = ["BACKGROUND_VISIT_KEY", "DEFAULTS", "DESCRIPTOR_MIN_BOUNDS", "DESCRIPTOR_MIN_KEY", "ENFORCE", "MODES", "OFF",
           "PLACE_GEOGRAPHY_KEY", "SHADOW", "TRIP_FRAMING_KEY", "WILDLIFE_SIGHTING_KEY", "background_visit_mode",
           "descriptor_min", "place_geography_mode", "trip_framing_mode", "wildlife_sighting_mode"]
