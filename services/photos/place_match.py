"""AA-1414 (S314) — which place a photo's file name shows, among every place of its country, and whether the name
rather belongs to another country. Pure: no database, no settings read, no order dependence.

Asked only for a photo whose own tour has no answer (services/photos/match.py resolve_destination runs first).

:func:`resolve` gives one answer per label, with its band:
* ``auto``    the whole name, the name without its kind words ("Lake Zarn" = "Zarn Lake"), the name written without
              spaces, one place name inside the label (``min_chars`` letters or more), or a near spelling of the whole
              label (``auto_min`` or more);
* ``review``  a person picks: several unrelated places, a route ("Zarn to Velmora"), a short name inside a longer label,
              a near spelling from ``review_min``, or one inside a longer label, or a label that is a part of a name;
* ``none``    no place of the country, a generic name ("Night Market": one in every town), or no name at all.

In a folder of places, the folder's own place is the answer for a label that names none, and it gives way to a more
specific place in the same label ("Stone Garden - Velmora" in the folder "Velmora" is the Stone Garden).

:func:`foreign` looks the label up among the countries' names and the places of every other country. It is asked only
when the photo's own country has no place for the label. Inside a longer label a name of two words or more counts, and
(S316) a one-word name of ``min_chars`` letters or more that is no word of a place name of the photo's own country.
AA-1458: it also knows the place names of the tours' days that have no located place yet (``WorldIndex(named=...)``,
a region the geocoder refuses, a town never located), with the country the tour source gives them; such a name says
only which country the photo belongs to, never which place (no suggestion, no candidate).

The thresholds are settings (services/photos/policy.py place_policy). Measured on 16/12/2026: 148 of 150 sampled
automatic answers right (docs/implementation-notes/AA-1414.md).
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from difflib import SequenceMatcher
from functools import lru_cache
from typing import Iterable, Mapping, Optional, Sequence

from services.acp_shared.place_cards import core_key, is_generic_name, name_forms
from services.photos.folder_score import file_label
from services.places.names import name_norm

AUTO, REVIEW, NONE = "auto", "review", "none"

# rules (how an answer was found) and reasons (why a person is asked, or why there is none); the page words them
R_EXACT, R_CORE, R_COMPACT, R_IN_LABEL, R_FUZZY = "exact", "core", "compact", "name_in_label", "near_spelling"
R_FOLDER = "folder_place"
R_SEVERAL, R_ROUTE, R_SHORT = "several_places", "route", "short_name"
R_SIMILAR, R_PART = "near_spelling", "part_of_name"
R_NO_LABEL, R_GENERIC, R_NO_PLACE = "no_label", "generic_label", "no_place_of_country"
R_COUNTRY, R_PLACE_ABROAD = "country_name", "place_abroad"

MAX_CANDIDATES = 3         # technical-constant: the review card
_MIN_KEY = 4               # technical-constant: a shorter name is never looked for inside a label
_MIN_COMPACT = 5           # technical-constant: names compared without their spaces
_MIN_FUZZY = 6             # technical-constant: one letter decides too much in a shorter word
_MIN_WINDOW = 7            # technical-constant: a near spelling inside a longer label needs a longer name
_WINDOW_RATIO = 0.88       # technical-constant: matcher version, always goes to a person
_MAX_WINDOW_WORDS = 5      # technical-constant: the longest part of a label looked up abroad

_SOLD_AS = {"HK": "CN", "MO": "CN"}     # tours and photos of these go under the other country
_COUNTRY_WORDS = frozenset({"lao", "thai", "lanka", "korea", "russia", "burma"})   # said for the country in file names
# One-word names that say what a photo shows, not where: never looked for inside a label.
_KINDS = frozenset("mountain island beach temple river village waterfall market museum lake cave garden palace mekong "
                   "airport hotel viewpoint city town central north south east west elephant".split()) | {
    "national park", "tea plantation", "old town", "mekong river"}
_ROUTE = re.compile(r"\b(?:to|from)\b")
_PART = re.compile(r"\s+[-–—]\s+|,")


@dataclass(frozen=True)
class PlacePolicy:
    """The settings in force (services/photos/policy.py); the defaults of their migration."""
    auto_min: float = 0.90
    review_min: float = 0.80
    min_chars: int = 5

    def as_dict(self) -> dict:
        return {"place_auto_min": self.auto_min, "place_review_min": self.review_min, "place_min_chars": self.min_chars}


@dataclass(frozen=True)
class CatalogPlace:
    """A usable place. ``aliases``: other names of it (itinerary spellings, places merged into it); they only match a
    whole label. ``destination_id`` empty: a place name of a tour's days with no located place (AA-1458), known to
    :class:`WorldIndex` only."""
    destination_id: str
    name: str
    country_iso2: str
    aliases: tuple[str, ...] = ()


@dataclass(frozen=True)
class PlaceAnswer:
    band: str
    place: Optional[CatalogPlace] = None       # the answer (auto) or the suggestion (review)
    rule: Optional[str] = None
    score: Optional[float] = None
    reason: Optional[str] = None
    label: str = ""                            # the cleaned label that was looked up
    candidates: tuple[CatalogPlace, ...] = ()


@dataclass(frozen=True)
class Foreign:
    """The label names another country, or a place of one. ``countries``: every country it can mean (a border named
    after two countries, a place name that several countries have); ``country_iso2`` is the one a person is shown."""
    country_iso2: str
    reason: str
    place: Optional[CatalogPlace] = None
    candidates: tuple[CatalogPlace, ...] = ()
    countries: frozenset[str] = frozenset()
    names: tuple[str, ...] = ()          # AA-1458: the unlocated tour-day names it matched (normalised), for Route


def _sold_as(iso2: Optional[str]) -> str:
    code = (iso2 or "").strip().upper()
    return _SOLD_AS.get(code, code)


# ── labels ────────────────────────────────────────────────────────────────────────────────────────────────────────
@lru_cache(maxsize=1)
def _country_names() -> tuple[re.Pattern, dict[str, str]]:
    """(any country's own name, name -> iso2). The canonical and ISO names and the words of _COUNTRY_WORDS that stand
    for one; never an adjective or a region ("Khmer temple", "Bali"), never a common word ("turkey", "jordan")."""
    from shared import countries

    words: dict[str, str] = {}
    for c in countries.all_countries():
        for n in (c.name, c.iso_name):
            k = name_norm(n)
            if len(k) >= _MIN_KEY and k not in countries.PROSE_AMBIGUOUS:
                words.setdefault(k, _sold_as(c.iso2))
    words.update(korea="KR", russia="RU", burma="MM")
    alts = "|".join(re.escape(w) for w in sorted(words, key=lambda w: (-len(w), w)))
    return re.compile(rf"\b(?:{alts})\b"), words


@lru_cache(maxsize=1)
def _country_noise() -> re.Pattern:
    words = set(_country_names()[1]) | _COUNTRY_WORDS
    return re.compile(r"\b(?:" + "|".join(re.escape(w) for w in sorted(words, key=lambda w: (-len(w), w))) + r")\b")


@lru_cache(maxsize=16384)
def clean_label(file_name: str) -> str:
    """The place words of a file name: no extension, counters, sizes, camera ids, web words or country names."""
    return " ".join(_country_noise().sub(" ", name_norm(file_label(file_name))).split())


def _named_countries(file_name: str) -> list[str]:
    """The countries whose own name is in a file name, in its order."""
    pattern, words = _country_names()
    return list(dict.fromkeys(words[m.group(0)] for m in pattern.finditer(name_norm(file_label(file_name)))))


def label_key(file_name: str, folder_id: Optional[str], iso2: str) -> str:
    """The label one decision answers: every photo of the country with the same place words. The name of another country
    stays in the key: "Sunset Maldives" and "Sunset Cambodia" are two questions. Words that name no place ("Sunset",
    "IMG_0012") mean something else in every folder, so their key holds the folder too."""
    if any(c != _sold_as(iso2) for c in _named_countries(file_name)):
        return name_norm(file_label(file_name))
    label = clean_label(file_name)
    if len(label) >= 3 and label not in _KINDS and not is_generic_name(label):
        return label
    return folder_key(label, folder_id)


def folder_key(label: str, folder_id: Optional[str]) -> str:
    """The key of a label that names no place: one decision answers it in this folder only."""
    return f"{label or '-'} @ {folder_id or '-'}"


def _ratio(a: str, b: str, floor: float) -> float:
    """SequenceMatcher ratio, 0.0 when it cannot reach ``floor`` (the two upper bounds are cheap)."""
    m = SequenceMatcher(None, a, b)
    return m.ratio() if m.real_quick_ratio() >= floor and m.quick_ratio() >= floor else 0.0


# ── the places of one country ─────────────────────────────────────────────────────────────────────────────────────
class PlaceIndex:
    """The places of a country by the keys a label is compared with."""

    def __init__(self, places: Iterable[CatalogPlace]):
        self.full: dict[str, set[CatalogPlace]] = {}
        self.core: dict[str, set[CatalogPlace]] = {}
        self.compact: dict[str, set[CatalogPlace]] = {}
        inside: set[str] = set()
        for p in places:
            inside |= self._add(p, p.name)
            for alias in p.aliases:
                self._add(p, alias)
        words = _country_names()[1]
        self.keys = sorted((k for k in inside if len(k) >= _MIN_KEY and k not in _KINDS and k not in words
                            and k not in _COUNTRY_WORDS and not is_generic_name(k)), key=lambda k: (-len(k), k))
        self.words = frozenset(w for k in inside for w in k.split())     # every word of a name of the country
        self._by_letter: dict[str, list[str]] = {}
        self._by_word: dict[str, list[str]] = {}
        for k in self.keys:
            self._by_letter.setdefault(k[0], []).append(k)
            self._by_word.setdefault(k.split()[0], []).append(k)

    def _add(self, place: CatalogPlace, name: str) -> set[str]:
        keys = {f for f in {name_norm(name), *name_forms(name)} if len(f) >= 3}
        for f in keys:
            self.full.setdefault(f, set()).add(place)
            self.compact.setdefault(f.replace(" ", ""), set()).add(place)
        if not is_generic_name(name):
            c = core_key(name)
            if len(c) >= _MIN_KEY:
                self.core.setdefault(c, set()).add(place)
                self.compact.setdefault(c.replace(" ", ""), set()).add(place)
                keys.add(c)
        return keys

    def of(self, key: str) -> set[CatalogPlace]:
        return self.full.get(key) or self.core.get(key) or set()

    def inside(self, label: str) -> list[str]:
        """The place names inside a label, the longest first."""
        words, padded = label.split(), f" {label} "
        found = {k for w in set(words) for k in self._by_word.get(w, ()) if f" {k} " in padded}
        return sorted(found, key=lambda k: (-len(k), k))


@lru_cache(maxsize=16384)
def _keys_of(name: str) -> frozenset[str]:
    """Every key a name answers to, with and without its spaces."""
    keys = {name_norm(name), core_key(name), *name_forms(name)}
    return frozenset(keys | {k.replace(" ", "") for k in keys})


def _pick(places: Iterable[CatalogPlace], key: str) -> tuple[CatalogPlace, bool]:
    """(the place whose own name is closest to the key, whether another place is as good an answer). Two rows of one
    name ("Lake Zarn", "Zarn Lake") are one place stored twice: the first id is taken. A key that is only another name
    of several places tells none of them."""
    places = list(places)
    places = [p for p in places if key in _keys_of(p.name)] or places
    ranked = sorted(places, key=lambda p: (-SequenceMatcher(None, key, name_norm(p.name)).ratio(), p.destination_id))
    best = ranked[0]
    top = SequenceMatcher(None, key, name_norm(best.name)).ratio()
    other_name = key not in _keys_of(best.name)
    tie = any(core_key(p.name) != core_key(best.name) and (
              other_name or SequenceMatcher(None, key, name_norm(p.name)).ratio() == top) for p in ranked[1:])
    return best, tie


def _found(places: set[CatalogPlace], key: str, label: str, rule: str, score: float) -> PlaceAnswer:
    place, tie = _pick(places, key)
    if tie:
        return PlaceAnswer(REVIEW, place, rule, 0.75, R_SEVERAL, label, _first(places, key))
    return PlaceAnswer(AUTO, place, rule, score, None, label)


def _first(places: Iterable[CatalogPlace], key: str) -> tuple[CatalogPlace, ...]:
    return tuple(sorted(places, key=lambda p: (-SequenceMatcher(None, key, name_norm(p.name)).ratio(), p.name,
                                               p.destination_id))[:MAX_CANDIDATES])


def _whole(label: str, index: PlaceIndex) -> Optional[PlaceAnswer]:
    """The label IS a place: its whole name, its name without kind words, or written without spaces."""
    if label in index.full:
        return _found(index.full[label], label, label, R_EXACT, 1.0)
    core = core_key(label)
    if len(core) >= _MIN_KEY and core in index.core:
        return _found(index.core[core], label, label, R_CORE, 0.97)
    for k in (label.replace(" ", ""), core.replace(" ", "")):
        if len(k) >= _MIN_COMPACT and k in index.compact:
            return _found(index.compact[k], label, label, R_COMPACT, 0.95)
    return None


def _named(label: str, index: PlaceIndex, folder: Optional[CatalogPlace], policy: PlacePolicy) -> Optional[PlaceAnswer]:
    """One or more place names inside the label."""
    hits = index.inside(label)
    if not hits:
        return None
    top = hits[0]
    rest = [k for k in hits[1:] if f" {k} " not in f" {top} "]
    if folder and rest:            # the folder's own place beside a more specific one: that one is the answer
        others = [k for k in (top, *rest) if folder not in index.of(k)]
        if len(others) == 1:
            top, rest = others[0], []
    place, tie = _pick(index.of(top), top)
    if rest or tie:
        named = [_pick(index.of(k), k)[0] for k in (top, *rest)] if rest else _first(index.of(top), top)
        return PlaceAnswer(REVIEW, place, R_IN_LABEL, 0.75, R_SEVERAL, label,
                           tuple(dict.fromkeys(named))[:MAX_CANDIDATES])
    if _ROUTE.search(label):
        return PlaceAnswer(REVIEW, place, R_IN_LABEL, 0.70, R_ROUTE, label, (place,))
    if len(top) < policy.min_chars:
        return PlaceAnswer(REVIEW, place, R_IN_LABEL, 0.80, R_SHORT, label, (place,))
    return PlaceAnswer(AUTO, place, R_IN_LABEL, 0.90, None, label)


def _windows(label: str, count: int) -> list[str]:
    words = label.split()
    return [" ".join(words[i:i + count]) for i in range(len(words) - count + 1)]


def _near(label: str, index: PlaceIndex, policy: PlacePolicy) -> Optional[PlaceAnswer]:
    """A near spelling of a place: the whole label, else a part of it (always for a person)."""
    core = core_key(label)
    whole = (0.0, "")
    if len(core) >= _MIN_FUZZY:
        whole = max(((_ratio(core, k, policy.review_min), k) for k in index._by_letter.get(core[0], ())
                     if abs(len(k) - len(core)) <= 3), key=lambda x: x[0], default=whole)
    part = (0.0, "")
    if whole[0] < _WINDOW_RATIO:
        sizes: dict[int, list[str]] = {}
        for k in (k for letter in sorted({w[0] for w in label.split()}) for k in index._by_letter.get(letter, ())):
            if len(k) < _MIN_WINDOW:
                continue
            n = k.count(" ") + 1
            for w in sizes.setdefault(n, _windows(label, n)):
                if w[0] == k[0] and abs(len(w) - len(k)) <= 2:
                    r = _ratio(w, k, _WINDOW_RATIO)
                    if r >= _WINDOW_RATIO and r > part[0]:
                        part = (r, k)
    ratio, key = part if part[0] > whole[0] else whole
    if ratio < policy.review_min or not key:
        return None
    place, tie = _pick(index.of(key), key)
    band = AUTO if ratio >= policy.auto_min and not part[0] and not tie else REVIEW
    return PlaceAnswer(band, place, R_FUZZY, round(ratio * 0.95, 3), R_SIMILAR if band == REVIEW else None, label,
                       (place,) if band == REVIEW else ())


def _part_of(label: str, index: PlaceIndex) -> Optional[PlaceAnswer]:
    """The label is only a part of one or more names ("Zarn" of "Zarn Falls"): another place, as often as not."""
    core = core_key(label)
    if len(core) < _MIN_KEY:
        return None
    names = [k for k in index.keys if f" {core} " in f" {k} "]
    if not names:
        return None
    places = list(dict.fromkeys(_pick(index.of(k), k)[0] for k in reversed(names)))      # the shortest name first
    return PlaceAnswer(REVIEW, places[0], None, 0.60, R_PART, label, tuple(places[:MAX_CANDIDATES]))


def resolve(file_name: str, index: PlaceIndex, policy: PlacePolicy,
            folder: Optional[CatalogPlace] = None) -> PlaceAnswer:
    """The place of the country a file name shows. ``folder``: the place the photo's folder is named after (a folder of
    places only)."""
    label = clean_label(file_name)
    if len(label) < 3:
        answer = PlaceAnswer(NONE, reason=R_NO_LABEL, label=label)
    elif label in _KINDS or is_generic_name(label):
        answer = PlaceAnswer(NONE, reason=R_GENERIC, label=label)
    else:
        answer = (_whole(label, index) or _named(label, index, folder, policy) or _near(label, index, policy)
                  or _part_of(label, index) or PlaceAnswer(NONE, reason=R_NO_PLACE, label=label))
    return answer


def names_no_place(answer: PlaceAnswer) -> bool:
    """The label does not clearly name a place of the country: nothing found, or only a near spelling or a part."""
    return answer.band == NONE or (answer.band == REVIEW and answer.reason in (R_SIMILAR, R_PART))


def with_folder(answer: PlaceAnswer, folder: Optional[CatalogPlace]) -> PlaceAnswer:
    """The folder's own place for a label that names none, or that names it among several others."""
    among = answer.reason == R_SEVERAL and folder in answer.candidates
    if folder is None or not (names_no_place(answer) or among):
        return answer
    return PlaceAnswer(AUTO, folder, R_FOLDER, 0.85, None, answer.label)


def folder_place(path: Sequence[str], index: PlaceIndex, policy: PlacePolicy) -> Optional[CatalogPlace]:
    """The place a folder of places is named after: its own name, else the folder above it, and so on."""
    for name in reversed(path):
        answer = resolve(_PART.split(name)[0] + ".jpg", index, policy)
        if answer.band == AUTO:
            return answer.place
    return None


# ── another country ───────────────────────────────────────────────────────────────────────────────────────────────
class WorldIndex:
    """Every usable place by its whole name and its name without kind words, to recognise a label of another country.
    ``single``: the places whose whole name is one word, the only ones a single word of a longer label may name
    ("Crystal Lake" is ``crystal`` in ``by_key``, never a word of "Crystal clear water").
    ``named`` (AA-1458): the place names of the tours' days that have no located place, as places without a
    destination id; a located place of the same key comes first. A key that is an unlocated name of the photo's own
    country is known at home, so it points nowhere abroad; a key that is a located place at home keeps only its located
    places abroad (as without ``named``)."""

    def __init__(self, places: Iterable[CatalogPlace], named: Iterable[CatalogPlace] = ()):
        self.by_key: dict[str, list[CatalogPlace]] = {}
        self.single: dict[str, list[CatalogPlace]] = {}
        self.located_in: dict[str, set[str]] = {}          # key -> the countries (sold as) with a located place
        self.unlocated_in: dict[str, set[str]] = {}        # key -> the countries (sold as) with an unlocated name
        located = sorted(places, key=lambda p: p.destination_id)
        unlocated = sorted((CatalogPlace("", p.name, p.country_iso2) for p in named),
                           key=lambda p: (p.name, p.country_iso2))
        for p in located + unlocated:
            if is_generic_name(p.name):
                continue
            whole = {name_norm(p.name), *name_forms(p.name)}
            for k in whole | {core_key(p.name)}:
                if len(k) >= _MIN_KEY and k not in _KINDS and not is_generic_name(k):
                    self.by_key.setdefault(k, []).append(p)
                    seen = self.located_in if p.destination_id else self.unlocated_in
                    seen.setdefault(k, set()).add(_sold_as(p.country_iso2))
                    if k in whole and " " not in k:
                        self.single.setdefault(k, []).append(p)

    def _abroad(self, found: Iterable[CatalogPlace], key: str, iso2: str) -> list[CatalogPlace]:
        home = _sold_as(iso2)
        if home in self.unlocated_in.get(key, ()):
            return []
        out = [p for p in found if _sold_as(p.country_iso2) != home]
        return [p for p in out if p.destination_id] if home in self.located_in.get(key, ()) else out

    def abroad(self, key: str, iso2: str) -> list[CatalogPlace]:
        return self._abroad(self.by_key.get(key, ()), key, iso2)

    def abroad_single(self, word: str, iso2: str) -> list[CatalogPlace]:
        return self._abroad(self.single.get(word, ()), word, iso2)


def _one_word_abroad(label: str, iso2: str, world: WorldIndex, own: PlaceIndex, min_chars: int) -> list[CatalogPlace]:
    """A one-word place name of another country inside a longer label ("Velmora Airport", "... - Ostrik"): at least
    ``min_chars`` letters, no kind or generic word, no word of a name of the photo's own country (that word may mean
    the place at home), and only a place whose whole name is that word (``WorldIndex.single``)."""
    for w in label.split():
        if len(w) < min_chars or w in _KINDS or is_generic_name(w) or w in own.words:
            continue
        found = world.abroad_single(w, iso2)
        if found:
            return found
    return []


def _places_abroad(label: str, iso2: str, world: WorldIndex, own: Optional[PlaceIndex] = None,
                   policy: Optional[PlacePolicy] = None) -> list[CatalogPlace]:
    if len(label) < _MIN_KEY or label in _KINDS or is_generic_name(label):
        return []
    whole = world.abroad(label, iso2) or world.abroad(core_key(label), iso2)
    if whole:
        return whole
    count = len(label.split())
    for n in range(min(count, _MAX_WINDOW_WORDS), 1, -1):          # the longest name inside the label
        found = [p for w in _windows(label, n) for p in world.abroad(w, iso2)]
        if found:
            return found
    if own is not None and policy is not None:
        return _one_word_abroad(label, iso2, world, own, policy.min_chars)
    return []


def foreign(file_name: str, iso2: str, world: WorldIndex, own: Optional[PlaceIndex] = None,
            policy: Optional[PlacePolicy] = None) -> Optional[Foreign]:
    """The other country a file name points to, or None. A country's own name beats a place name. With ``own`` (the
    places of the photo's country) and ``policy``, a one-word name inside a longer label counts too."""
    named = _named_countries(file_name)
    if _sold_as(iso2) in named:              # "... Laos", "Laos Vietnam border": a photo of Laos can be right here
        return None
    places = _places_abroad(clean_label(file_name), iso2, world, own, policy)
    countries = frozenset([*named, *(_sold_as(p.country_iso2) for p in places)])
    located = [p for p in places if p.destination_id]          # AA-1458: a name of a tour's day is never suggested
    names = tuple(sorted({name_norm(p.name) for p in places if not p.destination_id}))     # ... but Route sees it
    if named:
        there = [p for p in located if _sold_as(p.country_iso2) == named[0]]
        return Foreign(named[0], R_COUNTRY, there[0] if there else None, tuple(there[:MAX_CANDIDATES]), countries,
                       names)
    if not places:
        return None
    head = located[0] if located else places[0]
    return Foreign(_sold_as(head.country_iso2), R_PLACE_ABROAD, located[0] if located else None,
                   tuple(located[:MAX_CANDIDATES]), countries, names)


@dataclass(frozen=True)
class Route:
    """Where the photo's tour goes: the countries and places of its days, and its titles and place names as one text."""
    countries: frozenset[str] = frozenset()
    place_ids: frozenset[str] = frozenset()
    place_names: frozenset[str] = frozenset()
    text: str = ""

    def covers(self, found: Foreign) -> bool:
        """The tour goes there, so the photo is right: one of the countries the label can mean, or the place, is on
        its days or in its title."""
        there = {_sold_as(c) for c in (found.country_iso2, *found.countries)}
        if there & self.countries:
            return True
        if any(p.destination_id in self.place_ids or name_norm(p.name) in self.place_names
               for p in (found.place, *found.candidates) if p) or any(n in self.place_names for n in found.names):
            return True
        pattern, words = _country_names()
        return any(words[m.group(0)] in there for m in pattern.finditer(self.text))


def route_of(places: Iterable[Mapping], titles: Iterable[Optional[str]], iso2: Optional[str]) -> Route:
    """``places``: rows {destination_id, name, country_iso2} of the tour's days; ``iso2`` the tour's own country."""
    rows = list(places)
    names = frozenset(name_norm(r["name"]) for r in rows if r["name"])
    return Route(frozenset(_sold_as(c) for c in (iso2, *(r["country_iso2"] for r in rows)) if c),
                 frozenset(r["destination_id"] for r in rows if r["destination_id"]), names,
                 " | ".join([*(name_norm(t) for t in titles if t), *sorted(names)]))
