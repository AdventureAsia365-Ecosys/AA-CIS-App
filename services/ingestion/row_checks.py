"""AA-1490 — what an imported row must be before it becomes a tour, checked once per row for the Upload preview and the
save (``RowPlacer`` in services/ingestion/upload_preview.py calls :meth:`RowChecks.run` for both). Pure after
:func:`load`; no model and no database.

Two outcomes:

  needs an itinerary   the itinerary is empty, a placeholder sentence or shorter than
                       ``cis.content.upload.itinerary_min_words`` words (:func:`itinerary_problem`). Decided before any
                       likeness test: short texts look alike and would fill Duplicate Review with each other
  findings             :data:`CHECKS`, one :class:`Finding` per check that applies. A check named in
                       ``cis.content.upload.blocking_checks`` skips the row; any other one is shown and the row goes on.
                       ``cell_too_long`` always skips: the database refuses such a row

A finding names the check and the cells, never the text it found (a contact, a price or a supplier's name stays out of
the answer, the log and ``ingest_details``). The contact, net price and supplier name detectors are the ones of the
publish check (services/quality/internal_data.py, AA-1492); the elephant rule is services/quality/elephant_policy.py.
Nothing here changes a row.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Mapping, Optional

from services.ingestion import policy
from services.quality import elephant_policy
from services.quality.internal_data import CONTACT, EMAIL, LINK, NET, PHONE, RATES, SOURCE_CELLS, cell_text, scan_text
from services.quality.supplier_names import find_names, supplier_names
from services.reference_price.parse import is_net_price

EMPTY_ITINERARY, NEEDS_ITINERARY = "empty_itinerary", "needs_itinerary"
CELL_TOO_LONG = "cell_too_long"
SKU_FORMAT, SKU_COUNTRY, COUNTRY_FROM_TAB = "sku_format", "sku_country", "country_from_tab"
UNAVAILABLE, PERIOD_PAST, NOT_A_TOUR = "unavailable", "period_past", "not_a_tour"
NET_PRICE, CONTACT_DETAILS, SUPPLIER_NAME = "net_price", "contact", "supplier_name"
WEB_SCRAPS, ELEPHANT = "web_scraps", "elephant"
# The checks an administrator may set to block (the allowed values of the setting, CIS NEXT_cis).
CONFIGURABLE = (SKU_FORMAT, SKU_COUNTRY, UNAVAILABLE, PERIOD_PAST, NET_PRICE, CONTACT_DETAILS, SUPPLIER_NAME,
                WEB_SCRAPS, NOT_A_TOUR, ELEPHANT)
CHECKS = (CELL_TOO_LONG, *CONFIGURABLE, COUNTRY_FROM_TAB)

# technical-constant: the varchar lengths of silver_aa_internal.raw_tours (compared with the catalog by
# tests/integration/test_aa1490_import_checks_pg.py); every other text column has no length.
COLUMN_LIMITS = {"provider": 255, "src_name": 500, "src_subtitle": 500, "best_time_to_go": 500}
CELL_LABELS = {"sku": "SKU", "country": "Country", "provider": "Provider", "src_name": "Name",
               "src_subtitle": "Subtitle", "src_summary": "Summary", "src_description": "Description",
               "src_highlights": "Highlights", "src_itineraries": "Itinerary", "feature": "Feature", "period": "Period",
               "price_raw": "Price", **SOURCE_CELLS}
TEXT_CELLS = ("src_name", "src_subtitle", "src_summary", "src_description", "src_highlights", "src_itineraries",
              "feature")
PUBLIC_CELLS = tuple(SOURCE_CELLS)
_STATUS_CELLS = ("src_name", "src_subtitle", "period", "duration", "price_raw", "best_time_to_go")
_ELEPHANT_CELL = {"name": "src_name", "subtitle": "src_subtitle", "summary": "src_summary",
                  "description": "src_description", "highlights": "src_highlights", "itineraries": "src_itineraries",
                  "price": "price_raw"}

# "Not available in July" is a season, not a tour that is off sale.
_UNAVAILABLE_RE = re.compile(
    r"\bunavailable\b(?!\s+(?:in|on|during|from|between|for|if)\b)"
    r"|\bno\s+longer\s+(?:available|offered|operat|runn|sold)"
    r"|\b(?:temporarily|currently)\s+(?:not\s+available|closed|suspended)\b|\bdiscontinued\b"
    r"|\btour\s+(?:is\s+)?(?:suspended|cancell?ed)\b", re.I)
_SCRAPS_RE = re.compile(
    r"</?(?:p|br|div|span|a|li|ul|ol|strong|em|h[1-6]|img|table|tr|td|script|style)(?:\s[^>]{0,200})?/?>"
    r"|&(?:nbsp|amp|quot|lt|gt|#\d{2,5});|\bread\s+more\b(?!\s+about)|\bshow\s+(?:more|less)\b(?=\s*(?:$|[\n.»>]))"
    r"|\bbook\s+now\b|\bclick\s+here\b|\bopens\s+in\s+a\s+new\s+(?:tab|window)\b|\badd\s+to\s+(?:cart|wish\s?list)\b"
    r"|\(\d+\s+reviews?\)|\bvia\s+tripadvisor\b|\b(?:cookie|privacy)\s+policy\b|\baccept\s+(?:all\s+)?cookies\b"
    r"|\bskip\s+to\s+content\b", re.I | re.M)
# A hotel night, a ticket or a transfer, read from the name; a name that also says what the traveller does is a tour.
_STAY_RE = re.compile(r"\b(?:hotel|resort|lodge|homestay|hostel|villa|guest\s?house)s?\b(?:\s*\([^)]*\))?\W*$"
                      r"|\bfull\s+board\s+stay\b", re.I)
_SERVICE_RE = re.compile(r"\b(?:tickets?|admission|entrance\s+fees?|transfers?|rentals?|fast[\s-]?track|sim\s+cards?|"
                         r"airport\s+(?:lounge|shuttle|pick-?\s?up|drop-?\s?off)|visa\s+service)\b", re.I)
_TOUR_WORD_RE = re.compile(r"\b(?:tours?|trips?|treks?|trekking|hik(?:e|es|ing)|walk(?:s|ing)?|cycling|biking|kayaking|"
                           r"explor\w*|adventures?|experiences?|trails?|safaris?|cruises?|journeys?|days?|nights?|"
                           r"packages?|expeditions?)\b", re.I)
_MONTHS = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct",
                                       "nov", "dec"), start=1)}
_YEAR = r"20\d\d"
# "may" in small letters is the verb more often than the month.
_MONTH_RE = re.compile(r"\b((?i:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|june?|july?|aug(?:ust)?|"
                       r"sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)|May|MAY)\b"
                       rf"(?:[\s.,-]*(?:\d{{1,2}}(?:st|nd|rd|th)?\b)?[\s.,-]*({_YEAR})\b)?")
_NUMERIC_DATE_RE = re.compile(rf"\b(?:(\d{{1,2}})[/.-](\d{{1,2}})[/.-]({_YEAR})|({_YEAR})-(\d{{1,2}})-\d{{1,2}})\b")
_YEAR_RE = re.compile(rf"(?<!\d)({_YEAR})(?:\s?[-/\u2013]\s?(\d\d)(?!\d|[-/]))?(?!\d)")
_OPEN_PERIOD_RE = re.compile(r"\byear[\s-]?round\b|\ball\s+(?:the\s+)?year\b|\bonwards?\b|\bany\s?time\b"
                             r"|\bon\s+request\b", re.I)
_ELEPHANT_NAME_RE = re.compile(r"\belephants?\b", re.I)
# Written without spaces (Thai, Lao, Khmer, Chinese, Japanese): about two characters a word.
_UNSPACED_RE = re.compile(r"[\u0e00-\u0eff\u1780-\u17ff\u3040-\u30ff\u4e00-\u9fff]{2}")


@dataclass(frozen=True)
class Finding:
    check: str
    blocking: bool
    cells: tuple[str, ...]
    message: str

    def as_dict(self) -> dict:
        return {"check": self.check, "blocking": self.blocking, "cells": list(self.cells), "message": self.message}


def _named(cells: Any) -> str:
    return ", ".join(CELL_LABELS.get(c, c) for c in cells)


def itinerary_words(row: Mapping[str, Any]) -> int:
    text = str(row.get("src_itineraries") or "")
    return max(len(text.split()), len(_UNSPACED_RE.findall(text)))


def itinerary_problem(row: Mapping[str, Any], min_words: Optional[int] = None) -> Optional[str]:
    """``empty_itinerary``, ``needs_itinerary`` (too short, a placeholder) or None. ``min_words``: the setting when
    None."""
    words = itinerary_words(row)
    if not words:
        return EMPTY_ITINERARY
    return NEEDS_ITINERARY if words < (policy.itinerary_min_words() if min_words is None else min_words) else None


def period_is_past(text: Any, today: date) -> bool:
    """Does the Period cell name only dates before this month? A cell without a year, or one that also says the tour
    runs all year, is never past. A date of this month counts as not past, and an unclear cell too."""
    text = str(text or "")
    if _OPEN_PERIOD_RE.search(text):
        return False
    years = [int(m[1]) for m in _YEAR_RE.finditer(text)]
    years += [int(m[1][:2] + m[2]) for m in _YEAR_RE.finditer(text) if m[2] and int(m[2]) == int(m[1][2:]) + 1]
    if not years or max(years) != today.year:
        return bool(years) and max(years) < today.year
    months = [_MONTHS[m[1][:3].lower()] for m in _MONTH_RE.finditer(text) if m[2] in (None, str(today.year))]
    for day, month, year, iso_year, iso_month in _NUMERIC_DATE_RE.findall(text):
        if int(year or iso_year) == today.year:       # 03/09/2026 may be March or September: the later one
            either = [n for n in (int(day or 0), int(month or 0)) if n <= 12]
            months.append(int(iso_month) if iso_year else max(either, default=12))
    return bool(months) and max(months) < today.month


def _not_a_tour(name: Any) -> bool:
    name = str(name or "")
    return bool(_STAY_RE.search(name) or _SERVICE_RE.search(name)) and not _TOUR_WORD_RE.search(name)


@dataclass
class RowChecks:
    """The checks of one file, with the settings read once (:func:`load`)."""
    min_words: int
    blocking: frozenset[str]
    sku_format: Any                       # services/content_workspace/sku_format.py SkuFormat
    short_name_min: int
    today: date = field(default_factory=date.today)

    def run(self, row: Mapping[str, Any]) -> list[Finding]:
        """Every finding of a row, in the order of :data:`CHECKS`."""
        found: dict[str, tuple[tuple[str, ...], str]] = {}

        def add(check: str, cells: Any, message: str) -> None:
            if cells:
                found[check] = (tuple(cells), message)

        self._add_columns(row, add)
        self._add_texts(row, add)
        self._add_elephant(row, add)
        return [Finding(c, c == CELL_TOO_LONG or c in self.blocking, *found[c]) for c in CHECKS if c in found]

    def _add_columns(self, row: Mapping[str, Any], add: Any) -> None:
        from services.content_workspace.sku import normal
        from shared import countries

        sizes = {c: len(str(row.get(c) or "")) for c in COLUMN_LIMITS}
        long = [c for c, n in sizes.items() if n > COLUMN_LIMITS[c]]
        add(CELL_TOO_LONG, long, "Too long to save: " + "; ".join(
            f"{CELL_LABELS[c]} has {sizes[c]} characters, the limit is {COLUMN_LIMITS[c]}" for c in long) + ".")
        sku, country = normal(row.get("sku")), countries.resolve(row.get("country"))
        if sku and not self.sku_format.matches(sku):
            add(SKU_FORMAT, ["sku"], "The SKU is not in the format of new SKUs, for example "
                                     f"{self.sku_format.build('TH', 'BKK', 1)}.")
        elif sku and country is not None and sku[:2] not in {country.iso2, *(
                c.iso2 for c in countries.resolve_parts(row.get("country_raw_unresolved")))}:
            add(SKU_COUNTRY, ["sku", "country"], f"The SKU starts with {sku[:2]}, but the country is {country.name}.")
        if row.get("country") and row.get("country_raw_unresolved"):
            add(COUNTRY_FROM_TAB, ["country"], f"The row lists several countries. {row['country']} is saved, the "
                                               "country of its tab; the full text is kept.")
        add(UNAVAILABLE, [c for c in _STATUS_CELLS if _UNAVAILABLE_RE.search(cell_text(row.get(c)))],
            "The row says this tour is not available.")
        if period_is_past(row.get("period"), self.today):
            add(PERIOD_PAST, ["period"], "Every date in the period is in the past.")
        if _not_a_tour(row.get("src_name")):
            add(NOT_A_TOUR, ["src_name"], "The name reads like a hotel, a ticket, a rental or a transfer, not a tour.")

    def _add_texts(self, row: Mapping[str, Any], add: Any) -> None:
        names = supplier_names(row.get("provider"), self.short_name_min)
        texts = {c: cell_text(row.get(c)) for c in (*TEXT_CELLS, *PUBLIC_CELLS)}
        kinds = {c: {f.kind for f in scan_text("source", c, t, ())} if t else set() for c, t in texts.items()}
        net = ["price_raw"] if is_net_price(row.get("price_raw")) else []
        net += [c for c, k in kinds.items() if NET in k or (RATES in k and c in PUBLIC_CELLS)]
        add(NET_PRICE, net, f"Net or agent price wording in: {_named(net)}.")
        contact = [c for c in PUBLIC_CELLS if kinds[c] & {EMAIL, PHONE, LINK, CONTACT}]
        add(CONTACT_DETAILS, contact, f"A contact or a web link in a column travellers see: {_named(contact)}.")
        named = [c for c, t in texts.items() if t and find_names(t, names)]
        add(SUPPLIER_NAME, named, f"The supplier's own name is in: {_named(named)}.")
        scraps = [c for c, t in texts.items() if _SCRAPS_RE.search(t)]
        add(WEB_SCRAPS, scraps, f"Leftovers of a web page (buttons, tags, review counts) in: {_named(scraps)}.")

    def _add_elephant(self, row: Mapping[str, Any], add: Any) -> None:
        """The policy keeps a riding tour as it is and sends it to a person; a name with an elephant and no itinerary to
        read cannot be judged, so a person must."""
        source = elephant_policy.raw_source_from_row(row)
        riding = [_ELEPHANT_CELL.get(h["field"], h["field"]) for h in elephant_policy.scan(source=source)]
        said = [f"Elephant riding is mentioned in: {_named(riding)}. A person reviews this tour; its text is not "
                "changed."] if riding else []
        if _ELEPHANT_NAME_RE.search(str(row.get("src_name") or "")) and itinerary_problem(row, self.min_words):
            riding += [c for c in ("src_name", "src_itineraries") if c not in riding]
            said.append("The name has an elephant and the itinerary is too short to tell whether riding is part of the "
                        "tour. A person must check it.")
        add(ELEPHANT, riding, " ".join(said))


async def load() -> RowChecks:
    """The checks with the settings in force, for one file."""
    from services.content_workspace.sku_format import sku_format
    from services.quality import internal_data_policy

    fmt = await sku_format()       # refreshes the settings snapshot when a pool is installed
    return RowChecks(policy.itinerary_min_words(), policy.blocking_checks(), fmt,
                     internal_data_policy.short_name_min_chars())


__all__ = ["CELL_TOO_LONG", "CHECKS", "COLUMN_LIMITS", "CONFIGURABLE", "Finding", "RowChecks", "itinerary_problem",
           "itinerary_words", "load", "period_is_past"]
