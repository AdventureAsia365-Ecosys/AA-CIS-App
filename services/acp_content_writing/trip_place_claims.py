"""services.acp_content_writing.trip_place_claims — AA-1169 r5 (S301): two more F17 findings of trip_claims.findings,
and the keyword place the blog writer prompt names.

The S300 agent panel on the 12 arm-B blogs of the W5 T9 re-measure w5-t9-r4 found one clear unsupported trip promise
and a set of borderline place glosses (root docs/audits/2026-12-01-S300-session/aa1169-panel/README.md, r4):

- ``sighting_claims`` (kind ``wildlife_sighting``): a park "home to leopards, elephants and several bird species"
  became "The jeep safari there is the way the route meets them" (t9b-029, both reviewers 'clear'). What a place is
  home to says what lives there, never what the trip shows: a trip or reader subject with a sighting word (see, spot,
  meet, watch, encounter, glimpse, sightings …) whose object is one of those animals (or 'them' right after a sentence
  that names them) is flagged, unless a trip line or Facts line of the seed itself has a sighting of that animal.
- ``geography_claims`` (kind ``place_geography``), three shapes, each read against the seed's moments:
  1. keyword geography: a moment's own action word right before a proximity word and another place ('a Sri Lanka
     safari near Colombo', where the safari is the Yala moment, in another province); the agency keyword carried it;
  2. a route or day start: 'the route starts in Colombo' when Colombo is not the first moment of the seed, 'the day
     begins at X' when X is not the first moment of its day and its own trip line says no start;
  3. a lost seed preposition: the seed says 'lunch near Moron' and never 'at / in Moron'; the blog writes 'you stop
     for lunch at Mörön' (t9b-020, borderline).

Each finding quotes its sentence as "<problem>: '<sentence>'" (the shape sentence_repair.plan parses); title / meta
findings start with "title " / "meta " (warnings for the SEO fit, never blocking). The mode of each kind (CIS 515,
trip_claim_settings.py) is read by trip_claims.findings: enforce, shadow (the seed default, AA-1050 shadow first) or
off. Pure: no LLM, no DB. ``keyword_place`` gives prompts._keyword_place_note what the agency keyword says about a
place (the writer's KEYWORD PLACE line). Guard: tests/unit/test_aa1169_r5_place_claims.py.
"""
from __future__ import annotations

import re
from typing import TYPE_CHECKING, Optional

from services.acp_content_writing.hygiene import content_words, fold, small_number, strip_tags
from services.acp_content_writing.trip_claims import _VISIT_SUBJECT_RE, _negated, _recent
from services.acp_content_writing.trip_facts import (_LABEL_SPLIT_RE, _body_spans, _quoted, moments_named,
                                                     parse_moments)

if TYPE_CHECKING:  # pragma: no cover
    from services.acp_content_writing.trip_facts import Moment, TripFactContext


# ---------------------------------------------------------------- wildlife a place is home to, written as a sighting

# Animal words (singular, accent-folded). A word list like trip_claims._PLACE_HEADS: it only decides which words of a
# 'home to' clause are animals ('home to a monastery and 3,000 people' names none).
_ANIMALS = frozenset((
    "leopard tiger lion elephant rhino rhinoceros bear deer sambar chital muntjac gaur bison buffalo yak takin camel "
    "horse wolf fox jackal dhole hyena boar antelope gazelle ibex markhor marmot otter monkey macaque langur gibbon "
    "orangutan primate loris panda squirrel crocodile alligator gharial turtle tortoise lizard monitor snake python "
    "cobra dolphin whale dugong shark ray fish bird eagle hawk falcon vulture owl crane stork heron egret ibis pelican "
    "flamingo peacock peafowl hornbill kingfisher parrot pheasant duck goose waterfowl reindeer wildlife animal mammal "
    "reptile amphibian butterfly bat").split())
_IRREGULAR = {"wolves": "wolf", "foxes": "fox", "rhinoceroses": "rhinoceros", "geese": "goose", "fish": "fish",
              "deer": "deer", "species": "species", "gazelles": "gazelle", "buffaloes": "buffalo", "butterflies":
              "butterfly", "ibises": "ibis", "finches": "finch"}
# What says a place holds animals ('is home to', 'inhabited by', 'habitat for', 'populations of', 'wildlife includes').
_HOME_TO_RE = re.compile(r"\b(?:home\s+to|inhabited\s+by|habitats?\s+(?:for|of)|populations?\s+of|"
                         r"(?:wildlife|animals|fauna|species)\s+(?:include|includes|including|such\s+as))\b", re.I)
_SIGHT_RE = re.compile(
    r"\b(?:see|sees|seeing|spot|spots|spotting|meet|meets|meeting|watch|watches|watching|observe|observes|observing|"
    r"encounter|encounters|encountering|glimpse|glimpses|catch(?:es)?\s+(?:sight|a\s+glimpse)\s+of|"
    r"(?:come|comes|coming)\s+face\s+to\s+face\s+with|(?:get|gets|getting)\s+close\s+to|"
    r"(?:look|looks|looking|search|searches|searching)\s+for|in\s+search\s+of|track|tracks|tracking|"
    r"sightings?)\b", re.I)
_SIGHT_OBJECT_WORDS = 8
# An animal word that names people or a place ('the reindeer herders', 'an elephant camp') is no animal to sight.
_ANIMAL_PEOPLE_RE = re.compile(r"\b[\w'-]+\s+(?:herders?|herding|breeders?|people|camps?|farms?|farmers?|riders?|"
                               r"keepers?|orphanage|sanctuary|conservation)\b", re.I)
_THEM_RE = re.compile(r"^\s*(?:them|they|those\s+animals|these\s+animals|the\s+animals)\b", re.I)
WILDLIFE_SIGHTING_PROBLEM = ("promises a wildlife sighting ('{phrase}'), but the source only says the place is home "
                             "to it — write what lives there, never what the trip shows or meets")


def _animal(word: str) -> Optional[str]:
    w = fold(word)
    if w in _IRREGULAR:
        w = _IRREGULAR[w]
    for cand in (w, w[:-1] if w.endswith("s") else w, w[:-2] if w.endswith("es") else w):
        if cand in _ANIMALS:
            return cand
    return None


def _animals_in(text: str) -> set[str]:
    return {a for a in (_animal(w) for w in re.findall(r"[A-Za-zÀ-ÿ'-]+", strip_tags(text or ""))) if a}


def home_animals(seed: Optional[str], source: str = "") -> set[str]:
    """The animals a seed or Facts line says a place is home to (the words after `_HOME_TO_RE` in that line)."""
    out: set[str] = set()
    for line in f"{seed or ''}\n{source or ''}".splitlines():
        for m in _HOME_TO_RE.finditer(line):
            out |= _animals_in(line[m.start():])
    return out


def _supported_sightings(ctx: "TripFactContext") -> set[str]:
    """Animals a TRIP line (or a Facts line) of the seed itself sights ('a game drive to spot elephants'); 'wildlife'
    or 'animal' in such a line supports every animal."""
    lines = [ln for m in ctx.moments for ln in m.trip_lines]
    lines += [ln for ln in (ctx.source or "").splitlines() if not ln.lstrip().startswith("- ")]
    out: set[str] = set()
    for line in lines:
        if _SIGHT_RE.search(line):
            out |= _animals_in(line)
    return out


def _sighted(sentence: str, animals: set[str], previous: Optional[str],
             seo: bool = False) -> Optional[tuple[str, set[str]]]:
    """(phrase, animals) of the sighting in `sentence` whose object names one of `animals` (or 'them' after a sentence
    that does), with a trip or reader subject (a title or meta speaks to the reader without one: 'Spot leopards on …')
    and no negation before it; None otherwise."""
    if not seo and not _VISIT_SUBJECT_RE.search(sentence):
        return None
    for m in _SIGHT_RE.finditer(sentence):
        if _negated(sentence, m.start()):
            continue
        if m.group(0).lower().startswith("sighting"):
            obj = sentence[max(0, m.start() - 40):m.end() + 40]
        else:
            obj = " ".join(re.split(r"[;:.!?—–()]", sentence[m.end():], maxsplit=1)[0].split()[:_SIGHT_OBJECT_WORDS])
        obj = _ANIMAL_PEOPLE_RE.sub(" ", obj)
        hit = _animals_in(obj) & animals or (
            _animals_in(previous) & animals if _THEM_RE.match(obj) and previous else set())
        if hit:
            return " ".join([m.group(0)] + re.split(r"[,;:.!?]", sentence[m.end():], maxsplit=1)[0].split()[:2]), hit
    return None


def _homes(moments: list) -> dict[str, set]:
    """animal → the names of the moments whose own block says the place is home to it."""
    out: dict[str, set] = {}
    for mo in moments:
        for a in home_animals("\n".join([mo.location, mo.naming] + mo.lines)):
            out.setdefault(a, set()).add(mo.name)
    return out


def _elsewhere(sentence: str, hit: set[str], moments: list, homes: dict[str, set]) -> bool:
    """The sentence sets the sighting at another stop: it names moments, none of them home to the animals sighted
    ('You will watch for birds near the reservoir' when the park, not the reservoir stop, is home to the birds)."""
    named = {mo.name for mo in moments_named(sentence, moments)}
    where = set().union(*(homes.get(a, set()) for a in hit))
    return bool(named and where) and not named & where


def sighting_claims(text: str, ctx: "TripFactContext", *, seo_title: Optional[str] = None,
                    meta_description: Optional[str] = None) -> list[str]:
    """F17 findings: wildlife the seed says a place is home to, written as what the trip sees or meets (body,
    bullets, FAQ answers; title and meta as 'title ' / 'meta ' findings)."""
    animals = home_animals(ctx.seed, ctx.source) - _supported_sightings(ctx)
    if not animals:
        return []
    from services.acp_content_writing.hygiene import sentence_spans
    spans = sentence_spans(text or "")
    moments, homes = ctx.moments, _homes(ctx.moments)
    out = []
    for sp in _body_spans(text, ctx.cta):
        before = _recent(sp, spans, 1)
        found = _sighted(sp["clean"], animals, before[0] if before else None)
        if found and not _elsewhere(sp["clean"], found[1], moments, homes):
            out.append(_quoted(WILDLIFE_SIGHTING_PROBLEM.format(phrase=found[0]), sp["clean"]))
    for field_name, value in (("title", seo_title), ("meta", meta_description)):
        found = _sighted(value or "", animals, None, seo=True) if value else None
        if found and not _elsewhere(value, found[1], moments, homes):
            out.append(_quoted(f"{field_name} " + WILDLIFE_SIGHTING_PROBLEM.format(phrase=found[0]), value))
    return out


# ---------------------------------------------------------------- place geography: keyword, start, preposition

_NEAR = (r"near|nearby|close\s+to|next\s+to|just\s+outside|outside\s+of|a\s+short\s+(?:drive|walk|ride)\s+from|"
         r"minutes\s+from|within\s+reach\s+of")
_NEAR_RE = re.compile(rf"\b(?:{_NEAR})\b", re.I)
_ACTION_BEFORE_WORDS = 3
# 'travellers searching for a safari near X' quotes the reader's search, not a trip fact (an SEO-talk style issue)
_SEARCH_BEFORE_RE = re.compile(r"\b(?:search(?:es|ing)?|look(?:s|ing)?|query|queries|type|typing)\s+(?:for\s+)?"
                               r"(?:an?\s+|the\s+)?(?:[\w'-]+\s+){0,3}$", re.I)
_PLACE_AFTER_WORDS = 5
_START_RE = re.compile(
    r"\b(?P<subj>route|trip|journey|tour|itinerary|this\s+one|the\s+day|the\s+morning|day\s+(?:\d{1,2}|one|two|"
    r"three|four|five|six|seven|eight|nine|ten))\s+(?:(?:that|which)\s+)?(?:also\s+)?"
    r"(?:starts|begins|sets\s+(?:off|out)|departs|opens)"
    r"\s+(?:in|at|from|with)\s+(?P<obj>[^,;:.!?]+)", re.I)
_START_WORDS_RE = re.compile(r"\b(?:start|starts|begin|begins|first)\b", re.I)
_DAY_SUBJECT_RE = re.compile(r"^(?:the\s+day|the\s+morning|day\s+)", re.I)
GEO_KEYWORD_PROBLEM = ("places the {action} {near} {place}, but the source puts it at its own Location — the "
                       "keyword's place wording never moves a moment")
GEO_START_PROBLEM = ("says the {what} starts at {place}, but the source does not start it there — name the first "
                     "moment the source gives, or leave the start out")
GEO_PREPOSITION_PROBLEM = ("puts the {action} at {place}, but the source says it is near {place} — keep the "
                           "source's own place word")


def _action_words(moment: "Moment") -> set[str]:
    """Content words of a moment label's action part ('Yala National Park — go on a jeep safari' → jeep, safari)."""
    parts = _LABEL_SPLIT_RE.split(moment.trip_lines[0], 1) if moment.trip_lines else []
    return set(content_words(parts[1])) if len(parts) > 1 else set()


def _located_at(moment: "Moment", place: "Moment") -> bool:
    """Is `moment` at or by `place` in the seed: the same moment, or one's Location / Naming / trip lines name the
    other."""
    if moment is place:
        return True
    from services.acp_content_writing.trip_facts import names_moment
    own = " ".join([moment.location, moment.naming] + moment.trip_lines)
    theirs = " ".join([place.location, place.naming])
    return names_moment(own, place) or names_moment(theirs, moment)


def _first_named(text: str, moments: list) -> Optional["Moment"]:
    """The moment `text` names first, read word by word ('Colombo begins in Negombo' → Colombo)."""
    words = text.split()
    for j in range(1, len(words) + 1):
        named = moments_named(" ".join(words[:j]), moments)
        if named:
            return named[0]
    return None


def _keyword_geography(sentence: str, moments: list) -> Optional[str]:
    """A moment's action word (the word right before the proximity word) or a moment's name (in the words before it)
    put near a place where the seed does not put that moment."""
    for m in _NEAR_RE.finditer(sentence):
        place = _first_named(" ".join(sentence[m.end():].split()[:_PLACE_AFTER_WORDS]), moments)
        head = sentence[:m.start()]
        if place is None or _SEARCH_BEFORE_RE.search(head):
            continue
        last = content_words(" ".join(head.split()[-1:]))
        owners = [mo for mo in moments if set(last) & _action_words(mo)]
        owners += moments_named(" ".join(head.split()[-_ACTION_BEFORE_WORDS:]), moments)
        if owners and not any(_located_at(mo, place) for mo in owners):
            action = last[0] if last and set(last) & _action_words(owners[0]) else owners[0].name
            return GEO_KEYWORD_PROBLEM.format(action=action, near=m.group(0).lower(), place=place.name)
    return None


def _first_of_day(moment: "Moment", moments: list, day: Optional[int] = None) -> bool:
    """Is `moment` the first moment of its day (of `day` when the sentence names one: 'Day 3 begins at X' needs X on
    Day 3, first there)?"""
    days = {day} if day is not None else set(moment.days)
    if day is not None and day not in moment.days:
        return False
    same = [mo for mo in moments if days & set(mo.days)] if days else []
    return bool(same) and same[0] is moment


def _start_claim(sentence: str, moments: list) -> Optional[str]:
    for m in _START_RE.finditer(sentence):
        place = _first_named(" ".join(m.group("obj").split()[:_PLACE_AFTER_WORDS]), moments)
        if place is None or _negated(sentence, m.start()):
            continue
        if _DAY_SUBJECT_RE.match(m.group("subj")):
            # the day the sentence names, read only when the seed gives the place's days (else as before: its own day)
            day = small_number(m.group("subj").split()[-1]) if place.days and \
                m.group("subj").lower().startswith("day ") else None
            ok = _first_of_day(place, moments, day) or (
                (day is None or day in place.days) and any(_START_WORDS_RE.search(ln) for ln in place.trip_lines[1:]))
            what = "day"
        else:
            ok, what = place is moments[0], "route"
        if not ok:
            return GEO_START_PROBLEM.format(what=what, place=place.name)
    return None


def _near_only(moment: "Moment") -> list[str]:
    """The name forms of a moment its trip lines give only after 'near' ('Stop for lunch near Moron'), never after
    'at' / 'in'; [] when a trip line places something at or in it."""
    lines = " ".join(moment.trip_lines[1:])
    tokens = sorted(moment.tokens)
    near = [t for t in tokens if re.search(rf"\bnear\s+{re.escape(t)}\b", fold(lines))]
    if not near or any(re.search(rf"\b(?:at|in)\s+{re.escape(t)}\b", fold(lines)) for t in tokens):
        return []
    return near


def _lost_preposition(sentence: str, moments: list) -> Optional[str]:
    low = fold(strip_tags(sentence))
    words = set(content_words(sentence))
    for mo in moments:
        actions = _action_words(mo) & words
        for token in _near_only(mo) if actions else []:
            if re.search(rf"\b(?:at|in)\s+{re.escape(token)}\b", low):
                return GEO_PREPOSITION_PROBLEM.format(action=sorted(actions)[0], place=mo.name)
    return None


def _geography(sentence: str, moments: list, seo: bool) -> Optional[str]:
    problem = _keyword_geography(sentence, moments) or _start_claim(sentence, moments)
    return problem if problem or seo else _lost_preposition(sentence, moments)


def geography_claims(text: str, ctx: "TripFactContext", *, seo_title: Optional[str] = None,
                     meta_description: Optional[str] = None) -> list[str]:
    """F17 findings: a moment moved by a keyword's place wording, a route or day start the seed does not give, a seed
    'near X' written as 'at / in X' (body, bullets, FAQ answers; title and meta as 'title ' / 'meta ' findings, keyword
    and start shapes only)."""
    moments = ctx.moments
    if len(moments) < 2:
        return []
    out = []
    for sp in _body_spans(text, ctx.cta):
        problem = _geography(sp["clean"], moments, seo=False)
        if problem:
            out.append(_quoted(problem, sp["clean"]))
    for field_name, value in (("title", seo_title), ("meta", meta_description)):
        problem = _geography(value, moments, seo=True) if value else None
        if problem:
            out.append(_quoted(f"{field_name} {problem}", value))
    return out


# ---------------------------------------------------------------- the keyword's place, for the writer prompt

_KEYWORD_PLACE_RE = re.compile(rf"\b(?P<prep>{_NEAR}|from|around)\s+(?P<place>.+)$", re.I)
# The keyword's place ends at a connector ('from Kotte to Kumana', 'near Ella and Kandy', 'near Galle in May'). A place
# with a number, a currency or a price / length word is no place ('from 1000 USD', 'from $900', 'from 7 days'), nor a
# pronoun or a vague word ('near me', 'around here').
_PLACE_END_RE = re.compile(r"\s+(?:to|and|or|&|with|without|for|in|on|via|by|under|over|per|at|from|near|during|"
                           r"plus|vs|versus|until|till)\b.*$", re.I)
_NO_PLACE_RE = re.compile(r"[0-9$€£¥₫]|\b(?:usd|eur|gbp|aud|cad|nzd|sgd|vnd|thb|inr|dollars?|euros?|pounds?|budget|"
                          r"cheap|price[sd]?|cost|costs|night|nights|day|days|week|weeks|hours?|minutes?)\b", re.I)
_VAGUE_PLACES = frozenset(("me", "you", "us", "here", "there", "home", "my", "your", "our", "the", "a", "an"))


def _keyword_place_words(raw: str) -> Optional[str]:
    """The place words of a keyword after its proximity / from / around word, or None when they name no place."""
    place = " ".join(_PLACE_END_RE.sub("", " ".join(raw.split())).split())
    if not place or _NO_PLACE_RE.search(place) or fold(place.split()[0]) in _VAGUE_PLACES:
        return None
    return place


def _located_by(place: str, moments: list) -> list:
    """The moments whose own Location / Naming / trip lines name `place` (a seed 'Location: … near X' or a region
    with X no moment of its own)."""
    pat = re.compile(rf"\b{re.escape(fold(place))}\b")
    return [mo for mo in moments if pat.search(fold(" ".join([mo.location, mo.naming] + mo.trip_lines)))]


def keyword_place(keyword: Optional[str], seed: Optional[str]) -> Optional[dict]:
    """What the agency keyword says about a place: {"prep", "place", "moment", "day", "first", "located_day"}.

    A proximity word ('Sri Lanka safari near Colombo') always gives one; 'from' / 'around' only when the place is a
    moment of the seed ('day trips from Kandy'), never a source market or a price ('tours from Australia', 'from
    1000 USD'). "moment" / "day" name the seed moment of that place (None when the place is not on the trip), "first"
    says it is the seed's first moment; when the place is no moment itself, "located" counts the moments whose own
    Location (or Naming / trip) lines name it and "located_day" is that day when there is exactly one. None for any
    other keyword."""
    m = _KEYWORD_PLACE_RE.search((keyword or "").strip())
    moments = parse_moments(seed)
    if not m or not moments:
        return None
    prep = " ".join(m.group("prep").lower().split())
    place = _keyword_place_words(m.group("place"))
    if place is None:
        return None
    named = moments_named(place, moments)
    hit = named[0] if named else None
    if hit is None and prep in ("from", "around"):
        return None
    located = _located_by(place, moments) if hit is None else []
    return {"prep": prep, "place": place, "moment": hit.name if hit else None,
            "day": (hit.days[0] if hit and hit.days else None), "first": hit is moments[0] if hit else False,
            "located": len(located),
            "located_day": located[0].days[0] if len(located) == 1 and located[0].days else None}


__all__ = ["GEO_KEYWORD_PROBLEM", "GEO_PREPOSITION_PROBLEM", "GEO_START_PROBLEM", "WILDLIFE_SIGHTING_PROBLEM",
           "geography_claims", "home_animals", "keyword_place", "sighting_claims"]
