"""AA-1488 — a phrase that names a place we already know joins that place (pure rule; the reads and the write below it).

A new tour spells known places its own way: "Temple of the Tooth in Kandy", "streets of Jaffna", "rock fortress of
Sigiriya". The geocoder does not confirm such a phrase, so the name ended `unknown` and its day had no point. match()
answers the EXISTING destination a phrase names, or nothing. No model call and no geocoder call.

A wrong link is worse than a missing one, so every word of the phrase must be explained; one that is not, ends it:

  the known name     its words in a row (articles ignored), or the same words in another order ("Tooth Relic Temple");
  its town           "<site> in <Town>", "<Town> <site>": the town must be known too and lie within dedupe's town
                     radius of the site (Hanuman Temple in Chunnakkam is not the one in Jaffna);
  a description      "<kind words> of <place>" (streets of, fishing village of, ruins of) or a town word after a
                     settlement ("Jaffna town"). A word that names a site of its own ("Jaffna Public Library",
                     "Kalpitiya Island", "old town of Galle") is no description.

Then the place must fit the tours: on the route of EVERY day that uses the name (guards.on_route), or, when no route
is known, inside the town the phrase itself names. A generic name ("Night Market") needs its town as well. Two places
that both fit: nothing.

The word lists are geomatch's and dedupe's; the few words added here are only how a phrase points at a whole town.
Measured on tests/unit/fixtures/aa1488_known_names.json (wrong links must be 0). name_filter.classify runs first: legs,
lodging and activities are not places.

Used by place_geocode (before the paid call, and again for the names the run could not place once the towns of the same
tour are located) and by POST /admin/places/relocate mode `join_known` for the names that are already `unknown`.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable, Optional

from services.places import dedupe, geomatch, guards, name_filter, store
from services.places.names import is_generic, name_norm

RULE_VERSION = "aa1488.1"

# what a match answers with (the `reason` of the report and of the log)
SAME_NAME, IN_TOWN, REORDERED, DESCRIBED = "same_name", "in_its_town", "same_words", "described"


@dataclass(frozen=True)
class Known:
    """A usable destination (store.known_places)."""
    id: str
    name: str
    lat: float
    lng: float
    locality_norm: str = ""
    settlement: bool = False        # the geocoder answered a town / district, or tours sleep there


@dataclass(frozen=True)
class Match:
    destination_id: str
    name: str
    reason: str


@dataclass(frozen=True)
class _Tok:
    norm: str
    lower: bool


_ARTICLES = frozenset({"the", "a", "an"})
_PARENS = re.compile(r"\([^)]*\)")
_BRACKETS = re.compile(r"[()\[\]]")
_WORD_OR_MARK = re.compile(r"\s-+\s|[,;:/&+–—]|[^\s,;:/&+–—\-()\[\]]+")
_COMMA = ","

# ── how a phrase points at a whole place ───────────────────────────────────────────────────────────────────────────
# "<head> of <town>": the town itself (name_filter's wrapper kinds)
_TOWN_HEADS = frozenset({"village", "town", "hamlet", "city", "settlement", "capital"})
# "<head> of / in <town or island>": all over it, no site of its own ("beach", "market", "temples" are sites)
_ALL_OVER_HEADS = frozenset({"streets", "lanes", "beaches", "waters", "shores", "outskirts", "heart", "centre",
                             "center"})
# "<head> of <place>": the place is that thing
_SAME_THING_HEADS = frozenset({"ruins", "site"})
_SAME_THING_PHRASE = ("rock", "fortress")       # a bare "fortress of <town>" is the town's fort, its own site
_TOWN_TAILS = (("town",), ("city",), ("village",), ("city", "centre"), ("city", "center"), ("town", "centre"),
               ("town", "center"))
_TOWN_KINDS = frozenset({"town", "village"})
_ALL_OVER_KINDS = _TOWN_KINDS | {"island", "old_town"}
# a qualifier that names a part of the town or another town ("old", "upper", "northern"); a size does not
_PART_WORDS = ((dedupe.QUALIFIERS - {"little", "small", "big", "great", "grand"})
               | {first for first, _ in geomatch.PHRASE_KINDS} - {"ancient"})
_TOWN_LINKS = ((), ("in",), ("at",), ("of",), (_COMMA,), (_COMMA, "in"))


def _tokens(text: str) -> list[_Tok]:
    out = []
    for raw in _WORD_OR_MARK.findall(_BRACKETS.sub(" , ", text or "")):
        w = raw.strip()
        norms = name_norm(w).split() or [w]       # a mark or a native-script word stays itself: never explained
        out += [_Tok(n, w[:1].islower()) for n in norms if n not in _ARTICLES]
    while out and out[-1].norm == _COMMA:
        out.pop()
    return out


def _key(name: str) -> tuple[str, ...]:
    return tuple(w for w in name_norm(_PARENS.sub(" ", name)).split() if w not in _ARTICLES)


def _word_set(words: Iterable[str]) -> frozenset:
    """The words that make the name, order and filler ignored; "and" / "to" stay (two places, a leg)."""
    return frozenset(dedupe.SPELLING.get(w, w) for w in words if w not in dedupe.GENERIC or w in ("and", "to"))


def _hard_kinds(k: Known) -> frozenset:
    return dedupe.parse(dedupe.clean_name(k.name)).hard_kinds


def _bare(k: Known) -> bool:
    """A name that may be a town: no word of a site in it."""
    return not (_hard_kinds(k) - _TOWN_KINDS) and not is_generic(k.name)


class Index:
    """The known places of one country, by their words."""

    def __init__(self, places: Iterable[Known]):
        self.by_words: dict[tuple, list[Known]] = {}
        self.by_set: dict[frozenset, list[Known]] = {}
        for p in places:
            key = _key(p.name)
            if not key or geomatch.feature_kind(p.name) == geomatch.LINEAR:
                continue            # a line has no point a route can be measured against
            self.by_words.setdefault(key, []).append(p)
            words = _word_set(key)
            if len(words) > 1:
                self.by_set.setdefault(words, []).append(p)
        self.longest = max((len(k) for k in self.by_words), default=0)

    def spans(self, norms: list[str]) -> list[tuple[int, int, list[Known]]]:
        """The known names inside the phrase, longest only ("Jaffna Fort", not the "Jaffna" in it)."""
        found = [(i, j, self.by_words[tuple(norms[i:j])])
                 for i in range(len(norms)) for j in range(i + 1, min(len(norms), i + self.longest) + 1)
                 if tuple(norms[i:j]) in self.by_words]
        return [s for s in found if not any(o[:2] != s[:2] and o[0] <= s[0] and s[1] <= o[1] for o in found)]


def _description_ok(lead: list[_Tok], places: list[Known]) -> list[Known]:
    """The places a lead such as "the fishing village of" describes as a whole; [] when it names something else."""
    if [t.norm for t in lead] == ["to"]:
        return places                               # "to Negombo"
    if len(lead) < 2 or lead[-1].norm not in ("of", "in"):
        return []
    link, head, mods = lead[-1].norm, lead[-2].norm, lead[:-2]
    phrase = bool(mods) and (mods[-1].norm, head) == _SAME_THING_PHRASE
    if phrase:
        mods = mods[:-1]
    before = [t.norm for t in mods]
    if before and (before[-1], head) in geomatch.PHRASE_KINDS:
        return []                                   # "ancient town of <X>": the quarter, not the town
    for t in mods:
        if t.norm in name_filter._STOP or t.norm in _PART_WORDS or not t.norm.isalpha():
            return []
        if geomatch.KIND_OF_WORD.get(t.norm, "mountain") not in dedupe.NATURAL_BARE:
            return []                               # "temple village of", "market town of"
        if not t.lower and t.norm not in geomatch.GENERIC_WORDS | dedupe.WEAK | dedupe.GENERIC:
            return []                               # a Capitalised word may be a name
    if head in _ALL_OVER_HEADS:
        return [p for p in places if not _hard_kinds(p) - _ALL_OVER_KINDS]
    if link != "of":
        return []                                   # "ruins in <Town>", "village in <Town>": one of its own
    if phrase or head in _SAME_THING_HEADS:
        return places
    return [p for p in places if _bare(p)] if head in _TOWN_HEADS else []


def _described(lead: list[_Tok], tail: list[_Tok], places: list[Known]) -> list[Known]:
    if tail:
        if tuple(t.norm for t in tail) not in _TOWN_TAILS:
            return []
        places = [p for p in places if p.settlement and _bare(p)]
    return _description_ok(lead, places) if lead else places


def _in_town(sites: list[Known], towns: list[Known]) -> list[Known]:
    near = dedupe.RADIUS_KM["town"]
    return [s for s in sites if any(
        s.id != t.id and guards.km(s.lat, s.lng, t.lat, t.lng) <= near
        and s.locality_norm in ("", name_norm(t.name)) for t in towns)]


def _with_town(toks: list[_Tok], index: Index, site: tuple, town: tuple) -> tuple[list[Known], str]:
    """`site` in `town`, both known: "<site> in <Town>" or "<Town> <site>"."""
    towns = [t for t in town[2] if _bare(t)]
    if site[0] < town[0]:
        link, lead, tail = toks[site[1]:town[0]], toks[:site[0]], toks[town[1]:]
        sites = site[2]
    else:
        link, lead, tail = toks[town[1]:site[0]], toks[:town[0]], toks[site[1]:]
        sites = site[2] if not link else []
    link_words = tuple(t.norm for t in link)
    if tail or link_words not in _TOWN_LINKS:
        return [], IN_TOWN
    if link_words in ((), ("of",)):                 # no "in": only a name that says it is a site
        sites = [s for s in sites if _hard_kinds(s) - _TOWN_KINDS]
    return _in_town(_described(lead, [], sites), towns), IN_TOWN


def _reordered(toks: list[_Tok], index: Index, spans: list[tuple]) -> tuple[list[Known], bool]:
    """(places, has a town): the same words in another order, the town behind "in" / "," set apart."""
    whole = index.by_set.get(_word_set(t.norm for t in toks), [])
    if whole:
        return whole, False
    for i, j, places in spans:
        towns = [t for t in places if _bare(t)]
        if not towns or j != len(toks) or i < 2 or toks[i - 1].norm not in ("in", "at", _COMMA):
            continue
        return _in_town(index.by_set.get(_word_set(t.norm for t in toks[:i - 1]), []), towns), True
    return [], False


def _candidates(toks: list[_Tok], index: Index) -> tuple[list[Known], str, bool]:
    """(places the words name, reason, the phrase names their town)."""
    spans = index.spans([t.norm for t in toks])
    if len(spans) == 1:
        i, j, places = spans[0]
        lead, tail = toks[:i], toks[j:]
        got = _described(lead, tail, places)
        if got:
            return got, DESCRIBED if lead or tail else SAME_NAME, False
    elif len(spans) == 2 and spans[0][1] <= spans[1][0]:
        first, second = spans
        for site, town in ((first, second), (second, first)):
            got, reason = _with_town(toks, index, site, town)
            if got:
                return got, reason, True
    got, town = _reordered(toks, index, spans)
    return got, REORDERED, town


def match(name: Optional[str], country: Optional[str], index: Index, routes: Iterable[guards.Route] = (),
          locality: Optional[str] = None) -> Optional[Match]:
    """The known place `name` stands for, or None. `index` holds the usable places of `country`; `routes` are the
    located stops around every day that uses the name (store.route_anchors); `locality` is the town a generic name is
    keyed to."""
    if not name_filter.classify(name, locality).is_place:
        return None
    toks = _tokens(name or "")
    land = tuple(name_norm(country).split())
    if land and len(toks) > len(land) + 1 and tuple(t.norm for t in toks[-len(land):]) == land \
            and toks[-len(land) - 1].norm in (_COMMA, "in"):
        toks = toks[:-len(land) - 1]                # "Sigiriya, Sri Lanka"
    places, reason, town = _candidates(toks, index)
    if not town:
        loc = name_norm(locality)
        places = [p for p in places if not is_generic(p.name) or (loc and p.locality_norm == loc)]
        town = bool(loc) and bool(places) and all(p.locality_norm == loc for p in places)
    used = [r for r in routes or () if guards.has_route((r,))]
    if used:
        places = [p for p in places if all(guards.on_route(p.lat, p.lng, (r,), p.name) for r in used)]
    elif not town:
        return None
    if len({p.id for p in places}) != 1:
        return None
    return Match(places[0].id, places[0].name, reason)


# ── reads and the write ────────────────────────────────────────────────────────────────────────────────────────────

async def match_rows(conn, rows: list[dict], routes: Optional[dict] = None) -> dict[tuple, Match]:
    """{name key: Match} for geo.place_name rows (name_norm, country_norm, locality_norm, display_name, country,
    locality). `routes` = store.route_anchors of those keys when the caller has read them."""
    if not rows:
        return {}
    keys = {(r["name_norm"], r["country_norm"], r["locality_norm"]): r for r in rows}
    indexes: dict[str, list[Known]] = {}
    for d in await store.known_places(conn, sorted({k[1] for k in keys})):
        indexes.setdefault(d["country_norm"], []).append(
            Known(d["id"], d["name"], float(d["lat"]), float(d["lng"]), d["locality_norm"] or "",
                  bool(d["settlement"])))
    built = {c: Index(v) for c, v in indexes.items()}
    if routes is None:
        routes = await store.route_anchors(conn, keys)
    out = {}
    for k, r in keys.items():
        if k[1] in built:
            m = match(r["display_name"], r["country"], built[k[1]], routes.get(k, ()), r.get("locality"))
            if m is not None:
                out[k] = m
    return out


async def join_unknown(conn, *, country: Optional[str] = None, keys: Optional[Iterable[tuple]] = None,
                       only: Optional[dict] = None, write: bool = False) -> list[dict]:
    """The `unknown` names (of one country, or of `keys`) that name a known place, with what they were before. With
    `write` they become resolved (inside the caller's transaction, under store.lock_destinations); `only` = {name key:
    destination id} of the report a person read, and no other pair is written. The caller runs store.relink after."""
    rows = await store.unknown_names(conn, country=country, keys=keys)
    found = await match_rows(conn, rows)
    out = []
    for r in rows:
        key = (r["name_norm"], r["country_norm"], r["locality_norm"])
        m = found.get(key)
        if m is None or (only is not None and only.get(key) != m.destination_id):
            continue
        if write:
            await store.mark_name(conn, key, destination_id=m.destination_id)
        out.append({"key": list(key), "name": r["display_name"], "destination_id": m.destination_id, "to": m.name,
                    "reason": m.reason, "uses": r["uses"],
                    "was": {"status": "unknown", "last_error": r["last_error"], "tries": r["tries"]}})
    return out
