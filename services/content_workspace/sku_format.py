"""AA-1482 (S322, business owner 24/12/2026) — the tour SKU format from 12/2026: CC-AAA-YYNNN, for example TH-BKK-26001.

CC the country of the day-1 place (ISO2), AAA the Amadeus code of the day-1 place (where the traveller lands or is
picked up), YY the year of the collection, NNN the trip order. Both parts a person may change are settings
(Platform › Settings, area content):

  cis.content.sku.format       json {"pattern": "CC-AAA-YYNNN"}: C, A, Y and N stand for the four parts
  cis.content.sku.year         int, the two-digit year of every new SKU (26)
  cis.content.sku.place_codes  json [{"country", "place", "code"}]: the codes staff confirmed (sku_places.py)

An older SKU (CC-XXX-NNN) stays valid: this module says whether a SKU is in the new format, never that it must be.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Optional

import structlog

logger = structlog.get_logger()

FORMAT_KEY = "cis.content.sku.format"
YEAR_KEY = "cis.content.sku.year"
PLACE_CODES_KEY = "cis.content.sku.place_codes"
KEYS = (FORMAT_KEY, YEAR_KEY, PLACE_CODES_KEY)

_SHAPE = re.compile(r"^CC([-_.]?)AAA([-_.]?)YY([-_.]?)(N{2,5})$")
_CODE = re.compile(r"^[A-Z]{3}$")
_COUNTRY = re.compile(r"^[A-Z]{2}$")
_ORDER_TAIL = re.compile(r"[-_.](\d+)$")
_PLACE_MAX = 200  # technical-constant: request size bound of one place name


@dataclass(frozen=True)
class SkuFormat:
    pattern: str
    year: int

    @property
    def _parts(self) -> tuple[str, str, str, int]:
        m = _SHAPE.match(self.pattern)
        assert m, self.pattern      # format_problem refuses any other pattern
        return m[1], m[2], m[3], len(m[4])

    @property
    def order_digits(self) -> int:
        return self._parts[3]

    def build(self, country: str, code: str, order: int) -> str:
        a, b, c, digits = self._parts
        return f"{country}{a}{code}{b}{self.year:02d}{c}{order:0{digits}d}"

    def matches(self, key: Optional[str]) -> bool:
        """Is this (normalised) SKU in the new format? Any two-digit year counts."""
        a, b, c, digits = self._parts
        return bool(re.fullmatch(rf"[A-Z]{{2}}{re.escape(a)}[A-Z]{{3}}{re.escape(b)}\d{{2}}{re.escape(c)}\d{{{digits}}}",
                                 key or ""))

    def old_order(self, key: Optional[str]) -> Optional[int]:
        """The trip order of an older SKU: the number that ends it after a separator ("LA-ABC-028" -> 28). None when it
        has none, is 0 or does not fit the new format."""
        m = _ORDER_TAIL.search(key or "")
        if not m or len(str(int(m[1]))) > self.order_digits:
            return None
        return int(m[1]) or None


def old_code(key: Optional[str]) -> Optional[str]:
    """The three letters in the middle of an older SKU, shown to the person who decides; never used to decide."""
    parts = re.split(r"[-_.]", key or "")
    return parts[1] if len(parts) == 3 and _CODE.match(parts[1]) else None


def format_problem(value: Any) -> Optional[str]:
    """Why a value of cis.content.sku.format cannot be used, or None."""
    if not isinstance(value, dict) or set(value) != {"pattern"} or not isinstance(value["pattern"], str):
        return 'expected {"pattern": "CC-AAA-YYNNN"}'
    if not _SHAPE.match(value["pattern"]):
        return ("the pattern is CC (country), AAA (place code), YY (year) and 2 to 5 N (trip order), in this order, "
                "with -, _ or . between them")
    return None


def place_codes_problem(value: Any) -> Optional[str]:
    """Why a value of cis.content.sku.place_codes cannot be used, or None. One place has one code."""
    from services.content_workspace.sku_places import place_key

    if not isinstance(value, list):
        return "expected a list of {country, place, code}"
    seen: set[tuple[str, str]] = set()
    for n, item in enumerate(value, start=1):
        if not isinstance(item, dict) or set(item) != {"country", "place", "code"} \
                or not all(isinstance(v, str) for v in item.values()):
            return f"entry {n}: expected country, place and code"
        if not _COUNTRY.match(item["country"]):
            return f"entry {n}: the country is a two-letter code in capitals"
        if not _CODE.match(item["code"]):
            return f"entry {n}: the code is three capital letters"
        key = (item["country"], place_key(item["place"]))
        if not key[1] or len(item["place"]) > _PLACE_MAX:
            return f"entry {n}: the place has no name or is too long"
        if key in seen:
            return f"entry {n}: this place is in the list twice"
        seen.add(key)
    return None


def _seeded(key: str, value: Any, problem: Optional[str]) -> Any:
    """The value in force, or the seeded default when it is malformed (written around the settings API)."""
    if problem is None:
        return value
    from shared import settings

    logger.warning("aa1482_sku_setting_ignored", key=key, problem=problem)
    return settings.definition(key).default_value


async def sku_format() -> SkuFormat:
    """The format in force."""
    from shared import settings

    value = await settings.aget(FORMAT_KEY)
    return SkuFormat(_seeded(FORMAT_KEY, value, format_problem(value))["pattern"], int(await settings.aget(YEAR_KEY)))


async def place_codes() -> list[dict]:
    """The place codes staff confirmed."""
    from shared import settings

    value = await settings.aget(PLACE_CODES_KEY)
    return _seeded(PLACE_CODES_KEY, value, place_codes_problem(value))


__all__ = ["FORMAT_KEY", "KEYS", "PLACE_CODES_KEY", "YEAR_KEY", "SkuFormat", "format_problem", "old_code",
           "place_codes", "place_codes_problem", "sku_format"]
