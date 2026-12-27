"""AA-1482 — the Amadeus code of a place, for the new tour SKU. Never guessed: a place without a code has none.

Two sources, in this order:

  1. the setting cis.content.sku.place_codes: the codes staff confirmed for a place name of a country;
  2. airport_codes.csv next to this file: OurAirports (public domain; airports in Asia with a scheduled service), built
     by scripts/aa1482/airport_codes.py. An IATA location code is the code Amadeus uses for the same airport.

A place takes a code from the file only when its name is the airport's city or the airport's own name, in the same
country (accents, spaces and capitals ignored). There is no "nearest airport" and no similar spelling: those are
guesses. A city with two airports gives two codes, which a person settles in the setting.
"""
from __future__ import annotations

import csv
import re
from functools import lru_cache
from pathlib import Path
from typing import Iterable, Mapping, Optional

from services.places.names import name_norm

FILE = Path(__file__).with_name("airport_codes.csv")
SETTING, AIRPORTS = "setting", "airport_list"
_KIND = re.compile(r"\b(international|domestic|airport|airfield|air base)\b")
_IN_BRACKETS = re.compile(r"\([^)]*\)")


def place_key(name: Optional[str]) -> str:
    """A place name as compared: accents, spaces, capitals and a closing "City" ignored ("Đà Nẵng" = "Da Nang City")."""
    words = name_norm(name).split()
    if len(words) > 1 and words[-1] == "city":
        words = words[:-1]
    return "".join(words)


def _airport_keys(city: str, name: str) -> set[str]:
    own = name_norm(name)
    names = [own, _KIND.sub(" ", own), *_IN_BRACKETS.sub(" ", city).split("/")]
    return {k for k in map(place_key, names) if k}


@lru_cache(maxsize=1)
def airport_index() -> dict[tuple[str, str], frozenset[str]]:
    """(country, place key) -> the codes of the airports with that city or name."""
    out: dict[tuple[str, str], set[str]] = {}
    with FILE.open(encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            for key in _airport_keys(r["city"], r["name"]):
                out.setdefault((r["country"], key), set()).add(r["code"])
    return {k: frozenset(v) for k, v in out.items()}


class PlaceCodes:
    """The two sources together. ``confirmed``: the entries of the setting."""

    def __init__(self, confirmed: Iterable[Mapping] = (), airports: Optional[Mapping] = None):
        self._confirmed = {(c["country"], place_key(c["place"])): c["code"] for c in confirmed}
        self._airports = airport_index() if airports is None else airports

    def find(self, country: str, names: Iterable[Optional[str]]) -> tuple[frozenset[str], Optional[str]]:
        """(the codes of a place known under ``names``, where they come from). Empty when no source has it."""
        keys = [(country, k) for k in map(place_key, names) if k]
        confirmed = frozenset(self._confirmed[k] for k in keys if k in self._confirmed)
        if confirmed:
            return confirmed, SETTING
        found = frozenset().union(*(self._airports.get(k, frozenset()) for k in keys))
        return found, AIRPORTS if found else None


__all__ = ["AIRPORTS", "SETTING", "PlaceCodes", "airport_index", "place_key"]
