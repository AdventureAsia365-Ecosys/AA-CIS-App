"""AA-690 A0-2, AA-1488 — a row of an upload whose itinerary is already in CIS (or in another row of the same file).

The exact check (`lower(trim(src_name))`, tour_match.py) misses re-uploads that differ in case, spacing or a stray
character, and the same trip sold under another name. Measured S206 on 761 live raw_tours (same provider + country):
  - name word-set >= 0.8 AND itinerary word-set >= 0.9: 29 pairs, all the same product uploaded twice;
  - name alike but itinerary different (Classic Laos 6 vs 10 days): variants, which are separate products.

The shares are settings, read once per file (services/ingestion/policy.py ``near_duplicate_limits``).

The outcome (AA-1488, 29/12/2026: replaces the S206 rule that skipped the row): a row whose itinerary word-set reaches
the itinerary share against a tour of the same country goes to **Duplicate Review**, whatever its name, provider or
number of days. A person decides; the row is never dropped and never becomes a second tour without that choice. An empty
country on either side matches any country, as in tour_match.py. A **variant** (same provider, similar name, other
itinerary) is written as a new tour with a note on the Upload preview.

AA-1491 (30/12/2026): against the tours in CIS three more signs hold a row, measured on the 1,222 rows of the staff
workbook (docs/implementation-notes/AA-1491.md). They are not used between two rows of one file, where they would hold
97 more rows that are versions of one supplier's trips:
  - the **review band**: the itinerary word share reaches the lower share ``review``;
  - a **copy in another length**: the share ``contained`` of the shorter itinerary (its words and its passages of
    PASSAGE_WORDS words) stands in the longer one. This one also finds a tour of the same name in another country (a
    trip that crosses a border is filed under either);
  - the **route**: the tour in CIS has no usable itinerary, but the same route line (subtitle) and number of days.
Among several tours the one with the best text wins, then the same number of days, then a live one (``fit``).
"""
from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from functools import lru_cache
from typing import NamedTuple, Optional

from services.content_generation.day_parse import parse_duration
from services.ingestion import policy
from services.ingestion.policy import NearDuplicateLimits, near_duplicate_limits
from services.ingestion.row_checks import itinerary_words

_NAME_STOP = {"tour", "tours", "trip", "days", "day", "the", "and", "of", "to", "in", "a", "with", "for"}

PASSAGE_WORDS = 4        # words in a row that make one passage

REVIEW_HINT = "Duplicate Review will ask you to decide."
DUPLICATE_MESSAGE = "Same provider, name and itinerary as the existing tour '{name}' ({duration}). " + REVIEW_HINT
SAME_ITINERARY_MESSAGE = ("{how} the existing tour '{name}' ({duration}, provider: {provider}). "
                          + REVIEW_HINT)
IN_FILE_MESSAGE = "Same itinerary as '{name}' ({duration}), another row of this file. " + REVIEW_HINT
DELETED_DUPLICATE_MESSAGE = ("{how} the tour '{name}' ({duration}), deleted on {date} — "
                             "Duplicate Review will offer Restore or Create a new tour.")
SAME, PART, ALIKE, ROUTE = "same", "part", "alike", "route"      # how a row and a tour are alike (Match.how)
_HOW = {SAME: "Same itinerary as", PART: "One itinerary is a shorter copy of the other: this row and",
        ALIKE: "Nearly the same itinerary as", ROUTE: "Same route and number of days as"}
VARIANT_NOTE = "Similar to the existing tour '{name}' ({duration}) from the same provider — a variant?"


def norm_provider(p: Optional[str]) -> str:
    return re.sub(r"[^a-z0-9]", "", (p or "").lower())


def _name_tokens(s: Optional[str]) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", (s or "").lower())) - _NAME_STOP


def _text_tokens(s: Optional[str]) -> set[str]:
    return set(re.findall(r"[a-z]{3,}", (s or "").lower()))


def _jaccard(a: set, b: set) -> float:
    if not a or not b:
        return 0.0
    common = len(a & b)
    return common / (len(a) + len(b) - common)


def duration_days(d: Optional[str]) -> Optional[int]:
    """The days of a duration as staff write it. A trip shorter than a day ("Half day", "4 Hours") counts as one day, as
    the rewritten tour does; before AA-1488 "4 Hours" was read as 4 days. A bare number is a number of days."""
    return _days_of(str(d or "").strip())


@lru_cache(maxsize=4096)      # technical-constant: a catalogue has a few hundred spellings, a file asks for each pair
def _days_of(text: str) -> Optional[int]:
    days = parse_duration(text).day_count
    return days if days else int(text) if text.isdecimal() else None


def _country_key(tour: dict) -> str:
    """The country a tour is compared in; "" (any) without one, and for a row that lists several (AA-1490: the saved
    country is only the one of its tab, and the same trip may stand in the tab of the other country)."""
    return "" if tour.get("country_raw_unresolved") else (tour.get("country") or "").strip().lower()


class Likeness(NamedTuple):
    """How alike two itineraries are (0..1)."""
    words: float               # the share of common words
    contained: float = 0.0     # the share of the shorter one that stands in the longer one; 0 below the setting


def _passages(s: Optional[str]) -> set[tuple]:
    words = re.findall(r"\w+", (s or "").lower())
    return {tuple(words[i:i + PASSAGE_WORDS]) for i in range(len(words) - PASSAGE_WORDS + 1)}


def _long_enough(tour: dict) -> bool:
    """A placeholder or a line of a few words stands in many itineraries: it proves nothing. Counted once per tour."""
    return _words_of(tour, "_itinerary_count", "src_itineraries",
                     lambda text: itinerary_words({"src_itineraries": text})) >= max(1, policy.itinerary_min_words())


def _share_of_shorter(a: set, b: set) -> float:
    return len(a & b) / min(len(a), len(b)) if a and b else 0.0


def _contained(a: dict, b: dict, least: float) -> float:
    """The passages are only cut for a pair whose words already fit: few pairs of a file get that far."""
    words = _share_of_shorter(_itinerary_words_of(a), _itinerary_words_of(b))
    if words < least or not (_long_enough(a) and _long_enough(b)):
        return 0.0
    share = min(words, _share_of_shorter(_passages(a.get("src_itineraries")), _passages(b.get("src_itineraries"))))
    return share if share >= least else 0.0


def likeness(row: dict, tour: dict, limits: NearDuplicateLimits) -> Likeness:
    """Two tours (``src_itineraries``) compared: the ranking of matches and Duplicate Review read the same numbers."""
    words = _jaccard(_itinerary_words_of(row), _itinerary_words_of(tour))
    return Likeness(round(words, 2), round(_contained(row, tour, limits.contained), 2))


def same_days(row: dict, tour: dict) -> bool:
    days = duration_days(row.get("duration"))
    return days is not None and days == duration_days(tour.get("duration"))


def _route(row: dict, tour: dict) -> float:
    """The likeness of the route lines, for a tour without a usable itinerary and with the same number of days."""
    if _long_enough(tour) or not same_days(row, tour):
        return 0.0
    return round(_jaccard(_name_tokens(row.get("src_subtitle")), _name_tokens(tour.get("src_subtitle"))), 2)


def fit(like: Likeness, live: bool, limits: NearDuplicateLimits, route: float = 0.0) -> tuple:
    """How well the text of a tour fits a row, to rank tours: first a live tour whose whole text is alike (it wins over
    a deleted one, AA-986 L2), then the better text. A share from ``itinerary`` up is the same text, and one below
    ``low`` is only chance, so neither decides between two tours; the number of days does then."""
    whole = max(like.words, route)
    text = min(max(whole, like.contained), limits.itinerary)
    return live and whole >= limits.review, text if text >= limits.low else 0.0


@dataclass
class Match:
    tour_id: Optional[str]
    src_name: str
    duration: Optional[str]
    name_sim: float
    itinerary_sim: float
    # AA-986 L2 (Q6): set when the matched tour's key was deleted at S0/A0 (no live version, this one trashed).
    deleted_at: Optional[object] = None
    source_group_id: Optional[str] = None
    provider: Optional[str] = None
    same_tour: bool = True            # same provider and similar name too; False = the itinerary only
    row: Optional[dict] = None        # AA-1488: the other row of the same file (it has no tour id yet)
    how: str = SAME                   # AA-1491: SAME, PART, ALIKE or ROUTE
    fit: tuple = ()                   # fit(): compared with the fit of a tour of the same name
    order: tuple = ()                 # the whole rank among the tours that hold the row

    @property
    def same_text(self) -> bool:
        """The same tour with the same itinerary, not a shorter copy or a similar text."""
        return self.same_tour and self.how == SAME


@dataclass
class NearDup:
    duplicate: Optional[Match] = None
    variant: Optional[Match] = None

    def message(self) -> Optional[str]:
        d = self.duplicate
        if not d:
            return None
        if d.deleted_at is not None:
            when = getattr(d.deleted_at, "date", lambda: d.deleted_at)()
            return DELETED_DUPLICATE_MESSAGE.format(how=_HOW[d.how], name=d.src_name, duration=d.duration or "?",
                                                    date=when)
        text = IN_FILE_MESSAGE if d.row is not None else DUPLICATE_MESSAGE if d.same_text else SAME_ITINERARY_MESSAGE
        return text.format(how=_HOW[d.how], name=d.src_name, duration=d.duration or "?", provider=d.provider or "none")

    def note(self) -> Optional[str]:
        return VARIANT_NOTE.format(name=self.variant.src_name, duration=self.variant.duration or "?") \
            if self.variant else None


def _words_of(tour: dict, key: str, field: str, words):
    """Computed once per tour: a long file meets each of them many times."""
    if key not in tour:
        tour[key] = words(tour.get(field))
    return tour[key]


def _name_words_of(tour: dict) -> set:
    return _words_of(tour, "_name_words", "src_name", _name_tokens)


def _itinerary_words_of(tour: dict) -> set:
    return _words_of(tour, "_itinerary_words", "src_itineraries", _text_tokens)


def _how(like: Likeness, route: float, limits: NearDuplicateLimits) -> Optional[str]:
    """Which sign holds the row for a person, the strongest first; None = none."""
    if like.words >= limits.itinerary:
        return SAME
    if route >= limits.itinerary:
        return ROUTE
    if like.contained:
        return PART
    return ALIKE if like.words >= limits.review else None


def _compare(row: dict, candidate: dict, same_provider: bool, limits: NearDuplicateLimits, in_file: bool,
             abroad: bool) -> Match:
    """``in_file``: only the same-itinerary share counts. ``abroad``: a tour of another country, same name: only a
    copy."""
    ns = round(_jaccard(_name_words_of(row), _name_words_of(candidate)), 2)
    if in_file:
        like, route = Likeness(round(_jaccard(_itinerary_words_of(row), _itinerary_words_of(candidate)), 2)), 0.0
    else:
        like, route = likeness(row, candidate, limits), 0.0 if abroad else _route(row, candidate)
    how = None if abroad and not like.contained else _how(like, route, limits)
    if in_file and how != SAME:
        how = None
    days, c_days = duration_days(row.get("duration")), duration_days(candidate.get("duration"))
    deleted_at = candidate.get("key_deleted_at")
    live = deleted_at is None and candidate.get("live", True)
    m = Match(str(candidate["tour_id"]) if candidate.get("tour_id") else None, candidate.get("src_name") or "",
              candidate.get("duration"), ns, like.words, deleted_at=deleted_at,
              source_group_id=candidate.get("source_group_id"), provider=candidate.get("provider"),
              same_tour=same_provider and ns >= limits.name and (days is None or c_days is None or days == c_days),
              row=candidate.get("row"), how=how or "", fit=fit(like, live, limits, route))
    m.order = (*m.fit, same_days(row, candidate), live, m.same_tour, ns, like.words)
    return m


def classify(row: dict, candidates: list[dict], limits: Optional[NearDuplicateLimits] = None,
             in_file: bool = False) -> NearDup:
    """`candidates` = existing tours (src_name, provider, country, duration, src_itineraries, src_subtitle, tour_id). A
    tour of another country counts only when it has the row's name and one itinerary is a copy of the other; one with no
    country (on either side) counts as one of the same country.
    `limits`: the settings in force when None. `in_file`: the candidates are the other rows of the file."""
    out, limits = NearDup(), limits or near_duplicate_limits()
    row = {k: row.get(k) for k in _FIELDS}
    country, provider = _country_key(row), norm_provider(row["provider"])
    for c in candidates:
        c_country = _country_key(c)
        abroad = bool(country and c_country and c_country != country)
        if abroad and (in_file or _jaccard(_name_words_of(row), _name_words_of(c)) < limits.name):
            continue
        same_provider = bool(provider) and norm_provider(c.get("provider")) == provider
        m = _compare(row, c, same_provider, limits, in_file, abroad)
        if m.how:
            if out.duplicate is None or m.order > out.duplicate.order:
                out.duplicate = m
        elif same_provider and country == c_country and m.deleted_at is None and m.name_sim >= limits.variant_name:
            if out.variant is None or (m.name_sim + m.itinerary_sim) > \
                    (out.variant.name_sim + out.variant.itinerary_sim):
                out.variant = m
    if out.duplicate is not None:
        out.variant = None
    return out


_FIELDS = ("tour_id", "src_name", "provider", "country", "duration", "src_itineraries",
           "country_raw_unresolved", "src_subtitle")

# AA-986 L2 (Q6): trashed rows are candidates too. A trashed row whose key has no live version carries
# key_deleted_at (the re-upload of a deleted tour is staged for Restore / Create a new tour, never silently a new
# tour); a trashed row of a key that is still live is skipped (the live version is the candidate).
# AA-1494: a tour an import undo took away (tour_lifecycle UNDO_MARK) is no candidate: the undone file is new again.
# AA-1488: every provider; an older version of a live key answers the id of the live version, the one Duplicate Review
# shows and replaces. AA-1491: every country, read once per file (a workbook of many tabs needs them all anyway).
_CANDIDATES_SQL = """
    SELECT COALESCE(live.tour_id, rt.tour_id)::text AS tour_id, rt.src_name, rt.provider, rt.country, rt.duration,
           rt.src_itineraries, rt.src_subtitle, rt.country_raw_unresolved, rt.source_group_id::text AS source_group_id,
           live.tour_id IS NOT NULL AS live,
           CASE WHEN rt.source_status = 'trashed' OR rt.deleted_at IS NOT NULL
                THEN COALESCE(rt.deleted_at, now()) END AS key_deleted_at
    FROM silver_aa_internal.raw_tours rt
    LEFT JOIN LATERAL (
        SELECT k.tour_id FROM silver_aa_internal.raw_tours k
         WHERE COALESCE(k.source_group_id, k.tour_id) = COALESCE(rt.source_group_id, rt.tour_id)
           AND k.source_status = 'active' AND k.deleted_at IS NULL
         LIMIT 1) live ON true
    WHERE rt.tenant_id = $1::uuid
      AND (NOT (rt.source_status = 'trashed' OR rt.deleted_at IS NOT NULL) OR live.tour_id IS NULL)
      AND NOT (rt.source_status = 'trashed' AND rt.deleted_by IS NOT DISTINCT FROM 'import_undo')
"""


class Checker:
    """Per-file helper: reads the limits and the existing tours once (``check``), and remembers the rows of the file it
    was given (``accept``) so a copy inside the file is caught too (``in_file``)."""

    def __init__(self, conn, tenant_id: str):
        self.conn, self.tenant_id = conn, str(tenant_id)
        self.limits = near_duplicate_limits()
        self._tours: Optional[list[dict]] = None
        self._in_file: list[dict] = []

    async def check(self, row: dict) -> NearDup:
        """The row against the tours in CIS."""
        if self._tours is None:
            self._tours = [dict(r) for r in await self.conn.fetch(_CANDIDATES_SQL, self.tenant_id)]
        # AA-1488: off the event loop, some hundred thousand comparisons for a long file
        return await asyncio.to_thread(classify, row, self._tours, self.limits)

    def in_file(self, row: dict) -> NearDup:
        """The row against the accepted rows of this file (``Match.row`` is the one it matches)."""
        return classify(row, self._in_file, self.limits, in_file=True)

    def accept(self, row: dict) -> None:
        self._in_file.append({**{k: row.get(k) for k in _FIELDS}, "row": row})


__all__ = ["Checker", "Likeness", "NearDup", "classify", "duration_days", "fit", "likeness", "norm_provider",
           "same_days"]
