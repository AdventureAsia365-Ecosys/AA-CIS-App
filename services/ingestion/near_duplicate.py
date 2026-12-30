"""AA-690 A0-2, AA-1488 — a row of an upload whose itinerary is already in CIS (or in another row of the same file).

The exact check (`lower(trim(src_name))`, tour_match.py) misses re-uploads that differ in case, spacing or a stray
character, and the same trip sold under another name. Measured S206 on 761 live raw_tours (same provider + country):
  - name word-set >= 0.8 AND itinerary word-set >= 0.9: 29 pairs, all the same product uploaded twice;
  - name alike but itinerary different (Classic Laos 6 vs 10 days): variants, which are separate products.

The three shares are settings, read once per file (services/ingestion/policy.py ``near_duplicate_limits``).

The outcome (AA-1488, 29/12/2026: replaces the S206 rule that skipped the row): a row whose itinerary word-set reaches
the itinerary share against a tour of the same country goes to **Duplicate Review**, whatever its name, provider or
number of days. A person decides; the row is never dropped and never becomes a second tour without that choice. An empty
country on either side matches any country, as in tour_match.py. A **variant** (same provider, similar name, other
itinerary) is written as a new tour with a note on the Upload preview.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

from services.ingestion.policy import NearDuplicateLimits, near_duplicate_limits

_NAME_STOP = {"tour", "tours", "trip", "days", "day", "the", "and", "of", "to", "in", "a", "with", "for"}

REVIEW_HINT = "Duplicate Review will ask you to decide."
DUPLICATE_MESSAGE = "Same provider, name and itinerary as the existing tour '{name}' ({duration}). " + REVIEW_HINT
SAME_ITINERARY_MESSAGE = ("Same itinerary as the existing tour '{name}' ({duration}, provider: {provider}). "
                          + REVIEW_HINT)
IN_FILE_MESSAGE = "Same itinerary as '{name}' ({duration}), another row of this file. " + REVIEW_HINT
DELETED_DUPLICATE_MESSAGE = ("Same itinerary as the tour '{name}' ({duration}), deleted on {date} — "
                             "Duplicate Review will offer Restore or Create a new tour.")
VARIANT_NOTE = "Similar to the existing tour '{name}' ({duration}) from the same provider — a variant?"


def norm_provider(p: Optional[str]) -> str:
    return re.sub(r"[^a-z0-9]", "", (p or "").lower())


def _name_tokens(s: Optional[str]) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", (s or "").lower())) - _NAME_STOP


def _text_tokens(s: Optional[str]) -> set[str]:
    return set(re.findall(r"[a-z]{3,}", (s or "").lower()))


def _jaccard(a: set, b: set) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


def duration_days(d: Optional[str]) -> Optional[int]:
    m = re.search(r"\d+", str(d or ""))
    return int(m.group()) if m else None


def _country_key(tour: dict) -> str:
    """The country a tour is compared in; "" (any) without one, and for a row that lists several (AA-1490: the saved
    country is only the one of its tab, and the same trip may stand in the tab of the other country)."""
    return "" if tour.get("country_raw_unresolved") else (tour.get("country") or "").strip().lower()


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
            return DELETED_DUPLICATE_MESSAGE.format(name=d.src_name, duration=d.duration or "?", date=when)
        text = IN_FILE_MESSAGE if d.row is not None else DUPLICATE_MESSAGE if d.same_tour else SAME_ITINERARY_MESSAGE
        return text.format(name=d.src_name, duration=d.duration or "?", provider=d.provider or "none")

    def note(self) -> Optional[str]:
        return VARIANT_NOTE.format(name=self.variant.src_name, duration=self.variant.duration or "?") \
            if self.variant else None


def _tokens(tour: dict) -> tuple[set, set]:
    """(name words, itinerary words), computed once per candidate: a long file meets each of them many times."""
    if "_tokens" not in tour:
        tour["_tokens"] = (_name_tokens(tour.get("src_name")), _text_tokens(tour.get("src_itineraries")))
    return tour["_tokens"]


def _compare(row: dict, candidate: dict, same_provider: bool, name_min: float) -> Match:
    (name, itin), (c_name, c_itin) = _tokens(row), _tokens(candidate)
    ns, its = _jaccard(name, c_name), _jaccard(itin, c_itin)
    days, c_days = duration_days(row.get("duration")), duration_days(candidate.get("duration"))
    return Match(str(candidate["tour_id"]) if candidate.get("tour_id") else None, candidate.get("src_name") or "",
                 candidate.get("duration"), round(ns, 2), round(its, 2), deleted_at=candidate.get("key_deleted_at"),
                 source_group_id=candidate.get("source_group_id"), provider=candidate.get("provider"),
                 same_tour=same_provider and ns >= name_min and (days is None or c_days is None or days == c_days),
                 row=candidate.get("row"))


def _rank(m: Match) -> tuple:
    """A live tour wins over a deleted one (AA-986 L2), then the same tour over the same itinerary only."""
    return m.deleted_at is None, m.same_tour, m.name_sim, m.itinerary_sim


def classify(row: dict, candidates: list[dict], limits: Optional[NearDuplicateLimits] = None) -> NearDup:
    """`candidates` = existing tours (src_name, provider, country, duration, src_itineraries, tour_id). A tour of
    another country never counts; one with no country (on either side) does.
    `limits`: the settings in force when None."""
    out, limits = NearDup(), limits or near_duplicate_limits()
    row = {k: row.get(k) for k in _FIELDS}
    country, provider = _country_key(row), norm_provider(row["provider"])
    for c in candidates:
        c_country = _country_key(c)
        if country and c_country and c_country != country:
            continue
        same_provider = bool(provider) and norm_provider(c.get("provider")) == provider
        m = _compare(row, c, same_provider, limits.name)
        if m.itinerary_sim >= limits.itinerary:
            if out.duplicate is None or _rank(m) > _rank(out.duplicate):
                out.duplicate = m
        elif same_provider and country == c_country and m.deleted_at is None and m.name_sim >= limits.variant_name:
            if out.variant is None or (m.name_sim + m.itinerary_sim) > \
                    (out.variant.name_sim + out.variant.itinerary_sim):
                out.variant = m
    if out.duplicate is not None:
        out.variant = None
    return out


_FIELDS = ("tour_id", "src_name", "provider", "country", "duration", "src_itineraries",
           "country_raw_unresolved")

# AA-986 L2 (Q6): trashed rows are candidates too. A trashed row whose key has no live version carries
# key_deleted_at (the re-upload of a deleted tour is staged for Restore / Create a new tour, never silently a new
# tour); a trashed row of a key that is still live is skipped (the live version is the candidate).
# AA-1488: every provider of the row's country ($2, lower case; NULL = every country); an older version of a live key
# answers the id of the live version, the one Duplicate Review shows and replaces.
_CANDIDATES_SQL = """
    SELECT COALESCE(live.tour_id, rt.tour_id)::text AS tour_id, rt.src_name, rt.provider, rt.country, rt.duration,
           rt.src_itineraries, rt.country_raw_unresolved, rt.source_group_id::text AS source_group_id,
           CASE WHEN rt.source_status = 'trashed' OR rt.deleted_at IS NOT NULL
                THEN COALESCE(rt.deleted_at, now()) END AS key_deleted_at
    FROM silver_aa_internal.raw_tours rt
    LEFT JOIN LATERAL (
        SELECT k.tour_id FROM silver_aa_internal.raw_tours k
         WHERE COALESCE(k.source_group_id, k.tour_id) = COALESCE(rt.source_group_id, rt.tour_id)
           AND k.source_status = 'active' AND k.deleted_at IS NULL
         LIMIT 1) live ON true
    WHERE rt.tenant_id = $1::uuid
      AND ($2::text IS NULL OR rt.country IS NULL OR rt.country_raw_unresolved IS NOT NULL
           OR lower(trim(rt.country)) IN ($2, ''))
      AND (NOT (rt.source_status = 'trashed' OR rt.deleted_at IS NOT NULL) OR live.tour_id IS NULL)
"""


class Checker:
    """Per-file helper: reads the limits once, loads each country's existing tours once (``check``), and remembers the
    rows of the file it was given (``accept``) so a copy inside the file is caught too (``in_file``)."""

    def __init__(self, conn, tenant_id: str):
        self.conn, self.tenant_id = conn, str(tenant_id)
        self.limits = near_duplicate_limits()
        self._by_country: dict[str, list[dict]] = {}
        self._in_file: list[dict] = []

    async def check(self, row: dict) -> NearDup:
        """The row against the tours in CIS."""
        c = _country_key(row)
        if c not in self._by_country:
            rows = await self.conn.fetch(_CANDIDATES_SQL, self.tenant_id, c or None)
            self._by_country[c] = [dict(r) for r in rows]
        return classify(row, self._by_country[c], self.limits)

    def in_file(self, row: dict) -> NearDup:
        """The row against the accepted rows of this file (``Match.row`` is the one it matches)."""
        return classify(row, self._in_file, self.limits)

    def accept(self, row: dict) -> None:
        self._in_file.append({**{k: row.get(k) for k in _FIELDS}, "row": row})


__all__ = ["Checker", "NearDup", "classify", "duration_days", "norm_provider"]
