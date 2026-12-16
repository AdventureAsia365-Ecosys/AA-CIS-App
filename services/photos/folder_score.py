"""AA-1414 (S314) — which tour a Drive photo folder belongs to: a score over every tour of the source's country, and
what the matcher may do with it on its own. Pure: no database, no settings read, no order dependence.

    score = w_name * name + w_days * length + w_supplier * supplier + w_places * places

* name      1.00 ``exact`` the same text without code, length and "(Guided)"; 0.97-0.98 ``same`` the same distinctive
            words (cycling = bike, trek = hike); 0.92 ``head`` the part before ":" "-" "|" is the whole other name;
            at most 0.90 ``fuzzy`` the word overlap, rare words counting more. The best over every name the tour has had
            (a folder often carries an older title). These tier values belong to SCORER_VERSION.
* length    1 equal, 0.5 not known or one day off, else 0 (services/photos/tour_length.py).
* supplier  1 the same, 0.5 not known, 0 another one. The supplier is a folder above, else the source's supplier hint.
* places    the share of the folder's distinct photo labels that name a place of the tour, full at
            ``places_full_share``; 0.5 when there is too little to compare.

The band of a folder (:func:`decide`): ``auto`` only when the score reaches ``auto_min``, the next tour is at least
``margin_min`` behind and no veto applies (another length, another supplier, a second tour of the same name and length,
a family of tours sharing the name's head, two folders wanting one tour); ``library`` a folder of places; ``unlinked``
no tour, with the reason; ``review`` everything else, with up to three candidates. :func:`settle` then compares the band
with the link the folder has now: an existing link is kept while the matcher does not contradict it.

The thresholds and weights are settings (services/photos/policy.py match_policy). Measured on 324 tour folders on
16/12/2026: 135 of 135 automatic answers right at 0.80 (docs/implementation-notes/AA-1414.md).
"""
from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from functools import lru_cache
from typing import Iterable, Mapping, Optional, Sequence

from services.acp_shared.place_cards import core_key, is_generic_name
from services.photos.match import SkuIndex, find_folder_sku
from services.photos.tour_length import MAX_DAYS_OFF, NUMBER_WORDS, name_days, split_length
from services.places.names import name_norm

SCORER_VERSION = 1

# bands (what the scorer says) and link states (what is stored: shared.photo_folder_link.state)
AUTO, HAND, CONFIRM, REVIEW, UNLINKED, LIBRARY = "auto", "hand", "confirm", "review", "unlinked", "library"
EXACT, SAME, HEAD, FUZZY, NONE = "exact", "same", "head", "fuzzy", "none"
RULE_SKU, RULE_HAND = "sku", "hand"

# reasons (codes; the review page turns them into sentences)
R_PLACE_LIBRARY = "place_library"          # the source is a place library, or the photos sit in the source itself
R_PLACE_FOLDER = "place_folder"            # no length and no code: the name of a place
R_SEVERAL_NAMES = "several_same_name"      # no length, and several tours carry exactly that name
R_NO_TOURS = "no_tours"                    # the country has no active tour
R_BELOW_REVIEW = "below_review_min"
R_NOT_IN_CATALOGUE = "not_in_catalogue"    # a supplier product code, and no tour with a near name
R_NAME_MATCH_OFF = "name_match_off"        # the setting cis.content.photo_sync.name_fallback is off
R_NO_LENGTH = "no_length"
R_LENGTH = "length_differs"
R_SUPPLIER = "other_supplier"
R_CLOSE = "close_second"
R_BELOW_AUTO = "below_auto_min"
R_CLAIMED_HAND = "claimed_by_hand"         # the tour already has a folder a person linked
R_CLAIMED_TWICE = "claimed_twice"          # another folder with a similar name wants the same tour
R_SKU_DUPLICATE, R_SKU_CONFLICT = "sku_duplicate", "sku_conflict"

MAX_CANDIDATES = 3         # technical-constant: the review card and the CHECK of shared.photo_folder_link
MIN_LABELS = 3             # technical-constant: scorer version, fewer distinct labels say nothing about the places


@dataclass(frozen=True)
class MatchPolicy:
    """The settings in force (services/photos/policy.py); the defaults of migration 549."""
    auto_min: float = 0.80
    review_min: float = 0.45
    margin_min: float = 0.08
    code_name_min: float = 0.85
    w_name: float = 0.60
    w_days: float = 0.20
    w_supplier: float = 0.08
    w_places: float = 0.12
    places_full_share: float = 0.60

    def as_dict(self) -> dict:
        return {"auto_min": self.auto_min, "review_min": self.review_min, "margin_min": self.margin_min,
                "code_name_min": self.code_name_min,
                "weights": {"name": self.w_name, "days": self.w_days, "supplier": self.w_supplier,
                            "places": self.w_places}, "places_full_share": self.places_full_share}


@dataclass(frozen=True)
class Tour:
    """An active tour. ``names``: every title it has had, the source name first. ``place_text``: its places as one
    normalised text (:func:`place_text`), "" when they are not known."""
    tour_id: str
    source_key: str
    names: tuple[str, ...]
    days: Optional[int]
    country_iso2: str
    supplier: Optional[str] = None
    sku: Optional[str] = None
    place_text: str = ""

    @property
    def name(self) -> str:
        return self.names[0] if self.names else ""


@dataclass(frozen=True)
class Folder:
    """A Drive folder that holds photos. ``path``: the folder names from the source down to this one."""
    folder_id: str
    path: tuple[str, ...]
    country_iso2: str
    country: str
    files: tuple[str, ...] = ()
    supplier_hint: Optional[str] = None
    place_library: bool = False
    rejected: frozenset[str] = frozenset()       # tours a person said it does not belong to
    current: Optional[str] = None                # the tour it is linked to now (active version)

    @property
    def name(self) -> Optional[str]:
        return self.path[-1] if self.path else None


@dataclass(frozen=True)
class Candidate:
    tour: Tour
    tier: str
    name: float
    days_off: Optional[int]                      # None: one of the two lengths is not known
    supplier: float                              # 1 same, 0.5 not known, 0 another one
    places: Optional[tuple[int, int]]            # (labels found among the tour's places, labels); None: not compared
    score: float

    def as_dict(self) -> dict:
        return {"tour_id": self.tour.tour_id, "name": self.tour.name, "days": self.tour.days,
                "country": self.tour.country_iso2, "score": self.score, "rule": self.tier, "name_score": self.name,
                "days_off": self.days_off, "supplier": {1.0: "same", 0.0: "other"}.get(self.supplier, "unknown"),
                "places": {"found": self.places[0], "of": self.places[1]} if self.places else None}


@dataclass
class Answer:
    """What the scorer says about one folder: the band, its reason and the ranked tours."""
    folder: Folder
    band: str
    reason: Optional[str] = None
    rule: Optional[str] = None
    ranked: list[Candidate] = field(default_factory=list)

    @property
    def winner(self) -> Optional[Candidate]:
        return self.ranked[0] if self.ranked else None


# ── names ─────────────────────────────────────────────────────────────────────────────────────────────────────────
_CODE = re.compile(r"^\s*([A-Za-z]{2,5}\d?)\s*[-–—]\s*(\d{1,3})(?=\D|$)\s*")       # "GB-01 ...", an en dash too
_KIND_NOTE = re.compile(r"\((?:guided|private|small group)\)")
_HEAD = re.compile(r"\s*(?::|—|–|\||\s-\s)\s*")
_SAME_WORD = {w: to for to, words in {
    "cycle": "bike bicycle bicycles biking cycling cycle cyclist", "hike": "hike hikes hiking trek treks trekking walk "
    "walking foot", "tour": "tour tours trip journey", "boat": "boat cruise"}.items() for w in words.split()}
_STOP = frozenset("the a an of and to in on by for with from via at tour day days night nights private guided "
                  "itinerary option full".split())
_ACTIVITY = frozenset({"hike", "cycle"})
_DEMONYMS = frozenset("bhutanese chinese korean sri lankan taiwanese thai lao mongolian vietnamese pakistani".split())
_NEAR_WORD = 0.75          # technical-constant: scorer version, two spellings of one name ("Thakhek" / "Thakeak")


@lru_cache(maxsize=8192)
def product_code(name: str) -> Optional[str]:
    """The supplier's product code a folder name starts with ("GB-01 Old town - 4 hours" -> "GB-1")."""
    m = _CODE.match(name)
    return f"{m.group(1)}-{int(m.group(2))}" if m and m.group(1).isupper() else None


def _uncoded(name: str) -> str:
    return _CODE.sub("", name) if product_code(name) else name


@lru_cache(maxsize=8192)
def _tokens(name: str) -> tuple[str, ...]:
    """The words of a name without its code and length; one word per activity, plurals cut."""
    out = []
    for w in name_norm(split_length(_uncoded(name))[1]).split():
        w = str(NUMBER_WORDS[w]) if w in NUMBER_WORDS else w
        w = _SAME_WORD.get(w, w)
        out.append(w[:-1] if len(w) > 4 and w.endswith("s") and not w.endswith("ss") else w)
    return tuple(out)


@lru_cache(maxsize=8192)
def _plain(name: str) -> str:
    return name_norm(_KIND_NOTE.sub("", split_length(_uncoded(name))[1]))


@lru_cache(maxsize=8192)
def _key(name: str) -> frozenset[str]:
    return frozenset(t for t in _tokens(name) if t not in _STOP)


@lru_cache(maxsize=8192)
def _heads(name: str) -> tuple[str, ...]:
    """The leading parts of a name cut at ":", "|" or a spaced dash ("A: B - C" -> "A", "A – B")."""
    parts = _HEAD.split(_uncoded(name))
    return tuple(" – ".join(parts[:i]) for i in range(1, len(parts)))


class NameIndex:
    """How rare each word is among the candidate tours' names."""

    def __init__(self, tours: Iterable[Tour]):
        self.df: Counter = Counter()
        self.n = 0
        for t in tours:
            self.n += 1
            self.df.update({w for name in t.names for w in _tokens(name)})
        self.n = max(1, self.n)

    def weight(self, word: str) -> float:
        if word in _STOP:
            return 0.08
        if self.n == 1:
            return 1.0
        return 0.25 + math.log((1 + self.n) / (1 + self.df.get(word, 0))) / math.log(1 + self.n)

    def overlap(self, a: str, b: str) -> float:
        """Weighted word overlap of two names, 0..0.97."""
        ua, ub = set(_tokens(a)), set(_tokens(b))
        shared = sum(self.weight(t) for t in sorted(ua & ub))
        used: set[str] = set()
        for t in sorted(ua - ub):
            best = max(((SequenceMatcher(None, t, u).ratio(), u) for u in ub - ua - used if len(u) > 4 and len(t) > 4),
                       default=(0.0, ""))
            if best[0] >= _NEAR_WORD:
                shared += 0.5 * (self.weight(t) + self.weight(best[1])) * best[0]
                used.add(best[1])
        wa, wb = sum(self.weight(t) for t in sorted(ua)), sum(self.weight(t) for t in sorted(ub))
        contained = shared / min(wa, wb)
        telling = sum(1 for t in (ua if wa <= wb else ub) if t not in _STOP)
        contained *= {0: 0.0, 1: 0.55, 2: 0.85}.get(telling, 1.0)       # one shared word is not a name
        return min(0.97, 0.55 * (2 * shared / (wa + wb)) + 0.45 * contained)


def _head_of(name: str, other: str, country_words: frozenset) -> bool:
    """A leading part of ``name`` is the whole of ``other`` (and says more than the country or the activity)."""
    whole = _key(other)
    for h in _heads(name):
        k = _key(h)
        if k == whole and (len(k) >= 2 or any(t not in country_words and t not in _ACTIVITY for t in k)):
            return True
    return False


def name_value(index: NameIndex, folder: str, title: str, country: str = "") -> tuple[float, str]:
    """(value, tier) of a folder name against one title of a tour."""
    if not _tokens(folder) or not _tokens(title):
        return 0.0, NONE
    if _plain(folder) == _plain(title):
        return 1.0, EXACT
    if _tokens(folder) == _tokens(title):
        return 0.98, SAME
    if _key(folder) and _key(folder) == _key(title):
        return 0.97, SAME
    words = frozenset(name_norm(country).split()) | _DEMONYMS
    if _head_of(folder, title, words) or _head_of(title, folder, words):
        return 0.92, HEAD
    return min(0.90, index.overlap(folder, title)), FUZZY


# ── supplier, length, places ──────────────────────────────────────────────────────────────────────────────────────
_LEGAL = re.compile(r"(tours?|travels?|treks?|adventures?|com|www|and|ltd|inc|pvt|the)")


@lru_cache(maxsize=4096)
def _supplier_key(name: str) -> str:
    return _LEGAL.sub("", re.sub(r"[^a-z0-9]", "", name.lower()))


def same_supplier(a: Optional[str], b: Optional[str]) -> bool:
    a, b = _supplier_key(a or ""), _supplier_key(b or "")
    if not a or not b:
        return False
    return a == b or (min(len(a), len(b)) >= 5 and (a in b or b in a))


def folder_supplier(folder: Folder, suppliers: Iterable[str]) -> Optional[str]:
    """The supplier of a folder: the nearest folder above it, from the source down, that names one of the country's
    suppliers, else the source's supplier hint."""
    known = sorted(suppliers)
    for part in folder.path[:-1]:
        for s in known:
            if same_supplier(part, s):
                return s
    return folder.supplier_hint


_PARENT_LENGTH = re.compile(r"\b(\d+)\s*days?\s+tours?\b")


def folder_days(folder: Folder) -> Optional[int]:
    """The length in the folder's name, else in a folder above it ("Short 2 days tours")."""
    days = name_days(folder.name)
    if days is None:
        for part in reversed(folder.path[:-1]):
            m = _PARENT_LENGTH.search(part.lower())
            if m:
                return int(m.group(1))
    return days


_EXT = re.compile(r"\.[a-z0-9]{2,5}$", re.IGNORECASE)
_FILE_WORDS = re.compile(r"\b(\d{3,4}x\d{3,4}|img|image|photo|picture|flickr|copy|website|unsplash|pexels|fill|"
                         r"gravityauto|banner|featured|scaled|wa\d+|fb|thumbnail|overview|stock|getty\w*|"
                         r"shutterstock\w*|istock\w*|hd|wallpaper|feature)\b", re.IGNORECASE)


def file_label(file_name: str) -> str:
    """What a photo's file name says it shows: no extension, counters, sizes, camera ids or web words."""
    s = re.sub(r"[_\-–—+.,()\[\]]+", " ", _EXT.sub("", file_name or ""))
    s = _FILE_WORDS.sub(" ", re.sub(r"(?<=[a-z])(?=[A-Z])", " ", s))
    s = re.sub(r"\b[0-9a-f]{8,}\b|\b\d{3,}\b", " ", s)
    s = re.sub(r"^\s*\d+\s+", " ", re.sub(r"(?<=\D)\d{1,3}(?=\s|$)", " ", s))
    return " ".join(s.split())


def label_keys(folder: Folder) -> frozenset[str]:
    """The distinct place labels of a folder's photos (no generic name, not the country itself)."""
    country = name_norm(folder.country)
    keys = {core_key(file_label(f)) for f in folder.files}
    return frozenset(k for k in keys if len(k) >= 4 and k != country and not is_generic_name(k))


def place_text(places: Iterable[Optional[str]], names: Iterable[str] = ()) -> str:
    """The places of a tour (and its titles) as one padded text to look labels up in; "" when it has no place."""
    found = sorted({name_norm(p) for p in places if p} - {""})
    return f" {' | '.join(found + sorted(name_norm(n) for n in names))} " if found else ""


def _places(labels: frozenset[str], tour: Tour) -> Optional[tuple[int, int]]:
    if len(labels) < MIN_LABELS or not tour.place_text:
        return None
    return sum(1 for k in labels if f" {k} " in tour.place_text), len(labels)


# ── ranking ───────────────────────────────────────────────────────────────────────────────────────────────────────
class TourIndex:
    """The active tours, with the candidate set (and its word rarity) of each country and supplier."""

    def __init__(self, tours: Iterable[Tour]):
        self.tours = {t.tour_id: t for t in sorted(tours, key=lambda t: t.tour_id)}
        self.by_source_key = {t.source_key: t for t in self.tours.values()}
        self.suppliers: dict[str, set[str]] = {}
        for t in self.tours.values():
            if t.supplier:
                self.suppliers.setdefault(t.country_iso2, set()).add(t.supplier)
        self._sets: dict = {}

    def candidates(self, iso2: str, supplier: Optional[str]) -> tuple[list[Tour], NameIndex]:
        """The tours of the country, and the same supplier's tours stored under another country."""
        key = (iso2, supplier)
        if key not in self._sets:
            found = [t for t in self.tours.values()
                     if t.country_iso2 == iso2 or (supplier and same_supplier(supplier, t.supplier))]
            self._sets[key] = (found, NameIndex(found))
        return self._sets[key]


def _length_value(folder_length: Optional[int], tour_length: Optional[int]) -> tuple[Optional[int], float]:
    if folder_length is None or tour_length is None:
        return None, 0.5
    off = abs(folder_length - tour_length)
    if off == 0:
        return 0, 1.0
    return off, 0.5 if off <= MAX_DAYS_OFF and folder_length > 2 else 0.0


def rank(folder: Folder, index: TourIndex, policy: MatchPolicy) -> list[Candidate]:
    """Every candidate tour of the folder, best first (an exact name of a fitting length before any score)."""
    if not folder.name:
        return []
    supplier = folder_supplier(folder, index.suppliers.get(folder.country_iso2, ()))
    tours, names = index.candidates(folder.country_iso2, supplier)
    length, labels = folder_days(folder), label_keys(folder)
    out = []
    for t in tours:
        if t.tour_id in folder.rejected or not t.names:
            continue
        # the first title wins a tie, so the tier does not depend on the order of older titles of equal value
        value, tier = max((name_value(names, folder.name, n, folder.country) for n in t.names), key=lambda x: x[0])
        off, days = _length_value(length, t.days)
        sup = 0.5 if not supplier or not t.supplier else 1.0 if same_supplier(supplier, t.supplier) else 0.0
        places = _places(labels, t)
        share = 0.5 if places is None else min(1.0, places[0] / places[1] / policy.places_full_share)
        score = (policy.w_name * value + policy.w_days * days + policy.w_supplier * sup + policy.w_places * share)
        out.append(Candidate(t, tier, round(value, 2), off, sup, places, round(score, 3)))
    out.sort(key=lambda c: (not (c.tier == EXACT and c.days_off in (0, None)), -c.score, c.tour.tour_id))
    return out


def _family(folder: Folder, best: Candidate, others: Sequence[Candidate]) -> list[Candidate]:
    """The tours of the same length that share the head the best one was found by: "Northern Coast: ..." fits each of
    "Northern Coast" and "Northern Coast in Style"."""
    heads = [_key(h) for h in (*_heads(folder.name or ""), folder.name or "")]
    titles = [_key(x) for n in best.tour.names for x in (n, *_heads(n))]
    own = [h for h in heads if h in titles]
    return [c for c in others if c.days_off == best.days_off and any(h <= _key(c.tour.name) for h in own)]


def _rivals(folder: Folder, ranked: Sequence[Candidate], policy: MatchPolicy) -> list[Candidate]:
    best, rest = ranked[0], ranked[1:]
    close = [c for c in rest if c.score > best.score - policy.margin_min]
    if best.tier == EXACT:      # an exact name of this length is only contested by another one
        return [c for c in close if c.tier == EXACT and c.days_off == best.days_off]
    if best.tier == HEAD:
        close += [c for c in _family(folder, best, rest) if c not in close]
    return close


def _no_length_band(folder: Folder, best: Candidate, rivals: list) -> tuple[Optional[str], Optional[str]]:
    """A folder without a length is a place folder, unless one tour carries exactly its name."""
    coded = product_code(folder.name or "") is not None
    if not coded and best.tier not in (EXACT, SAME):
        return LIBRARY, R_PLACE_FOLDER
    if best.tier != EXACT or rivals:
        return (LIBRARY, R_SEVERAL_NAMES) if not coded and rivals else (REVIEW, R_NO_LENGTH)
    return None, None


def _veto(best: Candidate, rivals: list, policy: MatchPolicy) -> Optional[str]:
    if best.days_off and (best.days_off > MAX_DAYS_OFF or best.tier != EXACT):
        return R_LENGTH
    if best.supplier == 0.0:
        return R_SUPPLIER
    if rivals:
        return R_CLOSE
    return R_BELOW_AUTO if best.score < policy.auto_min else None


def _band(folder: Folder, ranked: list[Candidate], policy: MatchPolicy) -> tuple[str, Optional[str]]:
    if folder.place_library or not folder.name:
        return LIBRARY, R_PLACE_LIBRARY
    if not ranked:
        return UNLINKED, R_NO_TOURS
    best, length = ranked[0], folder_days(folder)
    rivals = _rivals(folder, ranked, policy)
    early = _no_length_band(folder, best, rivals) if length is None else (None, None)
    if early[0] == LIBRARY and early[1] == R_PLACE_FOLDER:
        return early
    if best.score < policy.review_min:
        return UNLINKED, R_BELOW_REVIEW
    if product_code(folder.name) and best.name < policy.code_name_min:
        return UNLINKED, R_NOT_IN_CATALOGUE
    if early[0]:
        return early
    veto = _veto(best, rivals, policy)
    return (REVIEW, veto) if veto else (AUTO, None)


# ── the folders together ──────────────────────────────────────────────────────────────────────────────────────────
def _by_sku(folder: Folder, skus: SkuIndex, index: TourIndex, policy: MatchPolicy) -> Optional[Answer]:
    """The SKU in the folder name decides before any score; a shared SKU or two SKUs go to a person."""
    found = find_folder_sku(folder.name, skus) if not folder.place_library else None
    if found is None or not (found.sku or found.conflict):
        return None
    if found.sku and not found.duplicate and skus.tours[found.sku] in folder.rejected:
        return None
    ranked = {c.tour.tour_id: c for c in rank(folder, index, policy)}
    if found.sku and not found.duplicate:
        tour_id = skus.tours[found.sku]
        hit = ranked.get(tour_id)
        if hit is None:         # the SKU names a tour of another country: no score, the code is the answer
            t = index.tours[tour_id]
            hit = Candidate(t, RULE_SKU, 0.0, None, 0.5, None, 1.0)
        return Answer(folder, AUTO, None, RULE_SKU, [hit])
    ids = skus.duplicates[found.sku] if found.sku else [
        t for k in found.conflict for t in ((skus.tours[k],) if k in skus.tours else skus.duplicates.get(k, ()))]
    named = sorted((ranked[t] for t in set(ids) if t in ranked), key=lambda c: (-c.score, c.tour.tour_id))
    return Answer(folder, REVIEW, R_SKU_DUPLICATE if found.sku else R_SKU_CONFLICT, None, named)


def _claims(answers: list[Answer], taken_by_hand: frozenset[str], wanted_elsewhere: frozenset[str]) -> None:
    """A tour a person gave a folder, or that two similarly named folders want, is not linked by a similar name."""
    weak: dict[str, list[Answer]] = {}
    for a in answers:
        if a.band == AUTO and a.rule in (HEAD, FUZZY) and a.winner:
            weak.setdefault(a.winner.tour.tour_id, []).append(a)
    for tour_id, group in weak.items():
        by_hand = tour_id in taken_by_hand
        if by_hand or len(group) > 1 or tour_id in wanted_elsewhere:
            for a in group:
                a.band, a.reason, a.rule = REVIEW, R_CLAIMED_HAND if by_hand else R_CLAIMED_TWICE, None


def decide(folders: Iterable[Folder], index: TourIndex, skus: SkuIndex, policy: MatchPolicy, *,
           name_match: bool = True, taken_by_hand: Iterable[str] = (),
           wanted_elsewhere: Iterable[str] = ()) -> list[Answer]:
    """The scorer's answer for each folder (folders linked by hand are left out by the caller). ``taken_by_hand``: tours
    a person linked to a folder; ``wanted_elsewhere``: tours another source's folder is linked to by a similar name.
    ``name_match`` False (the setting cis.content.photo_sync.name_fallback): the SKU only."""
    answers = []
    for f in folders:
        found = _by_sku(f, skus, index, policy)
        if found is None and not name_match and f.name and not f.place_library:
            found = Answer(f, UNLINKED, R_NAME_MATCH_OFF)
        if found is None:
            ranked = [] if f.place_library else rank(f, index, policy)
            band, reason = _band(f, ranked, policy)
            found = Answer(f, band, reason, ranked[0].tier if band == AUTO else None, ranked)
        answers.append(found)
    _claims(answers, frozenset(taken_by_hand), frozenset(wanted_elsewhere))
    return answers


@dataclass(frozen=True)
class Settled:
    """The link a folder gets. ``action``: keep | link | switch | confirm | remove | none (against the link it had)."""
    folder: Folder
    state: str
    tour: Optional[Tour]
    rule: Optional[str]
    score: Optional[float]
    reason: Optional[str]
    candidates: tuple[Candidate, ...]
    action: str


def _still_plausible(answer: Answer, policy: MatchPolicy) -> Optional[Candidate]:
    """The tour the folder has now, when the matcher is unsure and does not speak against it: within the margin of the
    best one, its length at most one day off, not another supplier."""
    if answer.band != REVIEW or not answer.winner:
        return None
    now = next((c for c in answer.ranked if c.tour.tour_id == answer.folder.current), None)
    if (now is None or (now.days_off or 0) > MAX_DAYS_OFF or now.supplier == 0.0
            or now.score < answer.winner.score - policy.margin_min):
        return None
    return now


def settle(answer: Answer, policy: MatchPolicy) -> Settled:
    """Compare the answer with the link the folder has (Folder.current): the same tour is kept, another automatic one
    replaces it, an unsure answer keeps a plausible link and asks a person to confirm it, anything else removes it."""
    f, current = answer.folder, answer.folder.current
    top = tuple(answer.ranked[:MAX_CANDIDATES]) if answer.band in (REVIEW, UNLINKED) else ()
    if answer.band == AUTO and answer.winner:
        w = answer.winner
        action = "link" if not current else "keep" if current == w.tour.tour_id else "switch"
        return Settled(f, AUTO, w.tour, answer.rule, w.score, None, (), action)
    now = _still_plausible(answer, policy) if current else None
    if now:
        return Settled(f, CONFIRM, now.tour, now.tier if now.tier != NONE else None, now.score, answer.reason, top,
                       "confirm")
    score = answer.winner.score if answer.winner and answer.band in (REVIEW, UNLINKED) else None
    return Settled(f, answer.band, None, None, score, answer.reason, top, "remove" if current else "none")


def sku_index_of(tours: Mapping[str, Tour]) -> SkuIndex:
    from services.photos.match import build_sku_index
    return build_sku_index((t.tour_id, t.sku) for t in tours.values())
