"""services.acp_content_writing.trip_claims — AA-1169 (S300): two F17 trip-fact findings, called by
trip_facts.find_trip_fact_issues (kept here so trip_facts.py stays within its code-health size).

The S300 agent panel on the 12 arm-B blogs of the W5 T9 re-measure (w5-t9-r2) found one clear unsupported trip promise
(a park's background monastic site written as half of the safari day) and brand framing ("private cultural journeys
... this stretch suits that approach", "Lake X Family Trip") read as properties of the trip in 7 samples:

- ``background_visits`` / ``background_in_seo``: a background-only place (named only in a seed's "Place background"
  bullet) written as part of the trip, in the body or FAQ, or named in the title / meta description;
- ``framing_claims``: private / small-group / exclusive / family / suited to children written about this trip when no
  trip line and no Facts line of the seed states it.

Each finding quotes its sentence as "<problem>: '<sentence>'" (the shape sentence_repair.plan parses); title / meta
findings start with "title " / "meta " (warnings for the SEO fit, never blocking). Each kind has a mode (CIS 512,
trip_claim_settings.py): enforce (F17 findings), shadow (the default: recorded in ``TripFactContext.claims["shadow"]``
and logged, never blocking, never repaired) or off. Pure: no LLM, no DB; ``TripFactContext.claims`` pins the settings
for a test or a replay (``PIN_KEYS``). Blogs only. Guard: tests/unit/test_aa1169_trip_fact_checks.py.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Optional

import structlog

from services.acp_content_writing import trip_claim_settings as tcs
from services.acp_content_writing.hygiene import content_words, sentence_spans, split_seed, strip_tags
from services.acp_content_writing.trip_facts import (_background_places, _body_spans, _paragraph_lead, _quoted,
                                                     moments_named)
from services.acp_shared.offered import strip_status_lines

if TYPE_CHECKING:  # pragma: no cover
    from services.acp_content_writing.trip_facts import TripFactContext

PIN_KEYS = ("background_visit", "trip_framing", "descriptor_min", "wildlife_sighting", "place_geography")
SHADOW_KEY = "shadow"        # TripFactContext.claims[SHADOW_KEY]: the shadow-mode findings of the last check
SHADOW_LOG_EVENT = "t9_trip_claim_shadow"
SHADOW_ERROR_EVENT = "t9_trip_claim_shadow_error"  # AA-1169 r5: a shadow kind raised; logged, no finding
logger = structlog.get_logger()


# ---------------------------------------------------------------- background place made part of the day (AA-1169)

# S300 agent panel on w5-t9-r2 (t9b-029, both reviewers 'clear'): the seed's place background says the park CONTAINS
# an ancient monastic site; the blog then wrote "That makes the day a look at two kinds of heritage at once. One is
# protected wild land, and the other is a monastic site from the ancient past." The trip's day is a jeep safari: the
# background fact became an itinerary item. Background may say what a place is or holds (SOURCE FIDELITY), never what
# the trip, the day or the reader does with it. A finding needs both halves in one sentence, or the frame in the
# sentence right before it in the same paragraph (the panel's two-sentence case):
#   - the background-only place, by its name (`_background_places`) or by at least `descriptor_min` words of the
#     bullet that names it which no trip line of the seed uses ('ancient', 'monastic', 'site'), in a sentence that
#     names no moment of the trip (a sentence about a real stop is that stop's, whatever words it shares);
#   - the trip or the reader engaging with it: a subject (you / we / the group / the day / the safari / this trip /
#     Day 4 ...) and an engagement word (visit, see, explore, a look at, take in, stop at, both ...).
# A name inside a relative clause (', which contains …') stays background. Title / meta: naming a background-only place
# at all makes it part of the piece's promise ("title " / "meta " findings: warnings for the SEO fit, never blocking).
_VISIT_SUBJECT_RE = re.compile(
    r"\b(?:you|your|we|our|us|the\s+group|travell?ers|guests|visitors|the\s+(?:day|days|morning|afternoon|evening|"
    r"safari|drive|ride|trip|tour|route|journey|itinerary|stop|visit|walk|stretch|programme|program)|"
    r"(?:this|that|each)\s+(?:day|safari|trip|tour|route|journey|stretch|itinerary|stop|visit|walk)|"
    r"days?\s+(?:\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten))\b", re.I)
_ENGAGE_RE = re.compile(
    r"\b(?:visit(?:s|ed|ing)?|see(?:s|ing)?|explor(?:e|es|ed|ing)|look(?:s|ing)?\s+(?:at|round|around|inside)|"
    r"a\s+look\s+at|tak(?:e|es|ing)\s+in|stop(?:s|ping)?\s+(?:at|by)|discover(?:s|ing)?|experienc(?:e|es|ing)|"
    r"includ(?:e|es|ing)|cover(?:s|ing)?|tour(?:s|ing)?|walk(?:s|ing)?\s+(?:to|through|around|among|into|up)|"
    r"step(?:s|ping)?\s+(?:inside|into)|enter(?:s|ing)?)\b", re.I)
# S300 review: a sentence that says what a place contains or is ('The park also contains the ruins of X', the wording
# the t9_write v11 line asks for) is background, unless the place is the object of a trip / reader engagement verb.
_STATIVE_RE = re.compile(r"\b(?:contains?|holds?|is\s+home\s+to|are\s+home\s+to|lies|lie|stands?|sits?|houses?|"
                         r"is\s+set|has|have)\b", re.I)
# A frame in the sentence BEFORE only counts with a counting set-up ('two kinds of heritage', 'both', 'one is … the
# other'): the panel's case; 'You spend the morning exploring the reserve.' before a background line is not one.
_COUNT_RE = re.compile(r"\b(?:two|three|both|kinds?\s+of|at\s+once|one\s+is|the\s+other|as\s+well\s+as|another)\b",
                       re.I)
_NEGATION_RE = re.compile(r"\b(?:not|never|no|without|cannot|won['’]t|don['’]t|doesn['’]t|isn['’]t|n['’]t)\b", re.I)
_NEGATION_WORDS = 3
# Words that make a background proper noun a place one can be taken to (S300 review: a demonym, a kingdom or a person
# named only in a bullet is no 'place'): in its name ('Ella Gap'), right before it with 'of' ('site of X'), or in an
# apposition or 'is a …' right after it ('Tissa Wewa, an ancient irrigation reservoir').
_PLACE_HEADS = ("site|sites|temple|temples|monastery|monasteries|fort|fortress|castle|citadel|palace|lake|river|park|"
                "village|town|city|island|cave|caves|mountain|mount|hill|hills|falls|waterfall|ruins|reservoir|harbour|"
                "harbor|bay|beach|valley|museum|market|church|cathedral|mosque|shrine|pagoda|stupa|tomb|wetland|lagoon|"
                "forest|gap|peak|pass|gorge|canyon|desert|plateau|garden|gardens|square|bridge|tower|gate|dzong|"
                "lhakhang|vihara|wat|dagoba|sanctuary|reserve|camp|port|rock|springs?|glacier|volcano|crater|"
                "monument|complex|quarter|street")
_PLACE_HEAD_RE = re.compile(rf"\b(?:{_PLACE_HEADS})\b", re.I)
_HEAD_OF_RE = re.compile(rf"\b(?:{_PLACE_HEADS})\s+(?:of|called|named|at)\s+(?:the\s+)?$", re.I)
_AFTER_NAME_RE = re.compile(rf"^\s*(?:,\s*(?:an?|the|one)\b|\s+is\s+(?:an?|the|one)\b)(?:\s+[\w’'-]+){{0,6}}?\s+"
                            rf"(?:{_PLACE_HEADS})\b", re.I)


# What a relative or appositive clause opens on: the background that follows it stays background.
_BACKGROUND_CLAUSE_RE = re.compile(r",\s+(?=(?:which|where|whose|home\s+to|once|now|itself)\b)", re.I)
# Bullet words that never identify the background place on their own (verbs of containment, generic place nouns).
_DESCRIPTOR_STOP = frozenset(content_words(
    "contain contains include includes lie lies located situated within inside near beside part area place places "
    "region known name named also still today home found stand stands sit sits nearby surrounding several many "
    "century centuries year years first later early"))
BACKGROUND_VISIT_PROBLEM = ("makes {place} part of the trip, but the source names it only as place background (the "
                            "trip does not go there) — keep the trip's own moment and cut what makes it a visit")


@dataclass(frozen=True)
class BackgroundPlace:
    key: str                    # folded name tokens ('sithulpawwa')
    display: str                # 'Sithulpawwa'
    descriptors: frozenset      # content words of its bullet(s) that no trip line and no other bullet uses
    bullet_words: frozenset     # every content word of its bullet(s) (read right after the place was named)


def _descriptor_words(text: str) -> set[str]:
    """Content words that can describe a place: no digits ('1988'), at least five letters, not `_DESCRIPTOR_STOP`."""
    return {w for w in content_words(text) if len(w) >= 5 and not any(c.isdigit() for c in w)} - _DESCRIPTOR_STOP


def background_only_places(seed: Optional[str], trip_places: tuple = ()) -> list[BackgroundPlace]:
    """The background-only places of a seed (`_background_places`) with the words that describe them: the content
    words of every background bullet naming the place, minus the words of the seed's trip lines (labels, Location,
    Naming, Source itinerary, Day lines, SCOPE), of the other background bullets, the place's own name and
    `_DESCRIPTOR_STOP` (`descriptors`); and the same words before those two removals (`bullet_words`)."""
    from services.acp_content_writing.hygiene import _has_place, _name_tokens
    places = _background_places(seed, trip_places)
    if not places:
        return []
    own = strip_status_lines(split_seed(seed)[0])
    trip_words = set(content_words("\n".join(ln for ln in own.splitlines() if not ln.lstrip().startswith("- "))))
    bullets = [ln.lstrip()[2:] for ln in own.splitlines() if ln.lstrip().startswith("- ")]
    out = []
    for key, display in places.items():
        words: set[str] = set()
        other: set[str] = set()
        naming = [b for b in bullets if _has_place(_name_tokens(b), key, True)]
        if not any(_is_place(display, b) for b in naming):
            continue
        for b in bullets:
            if b in naming:
                words |= _descriptor_words(b)
            else:
                other |= set(content_words(b))
        words -= set(key.split())
        # a word other bullets use too ('ancient', 'kingdom') describes them as well: it never identifies this place
        out.append(BackgroundPlace(key=key, display=display, descriptors=frozenset(words - trip_words - other),
                                   bullet_words=frozenset(words)))
    return out


def _is_place(display: str, bullet: str) -> bool:
    """Is the background proper noun ``display`` a place in ``bullet`` (`_PLACE_HEADS` in its name, right before it
    with 'of', or in an apposition / 'is a …' right after it)?"""
    if _PLACE_HEAD_RE.search(display):
        return True
    at = bullet.find(display)
    if at < 0:
        return False
    return bool(_HEAD_OF_RE.search(bullet[:at]) or _AFTER_NAME_RE.match(bullet[at + len(display):]))


# The words right after an engagement word, up to a comma / semicolon / colon / dash: its object ('the safari also
# visits Sithulpawwa'; not 'you visit Galle Fort, built by the Portuguese').
_ENGAGE_OBJECT_WORDS = 6
_OBJECT_STOP_RE = re.compile(r"[,;:—–()]")


def _negated(text: str, at: int) -> bool:
    """A negation in the `_NEGATION_WORDS` words before offset ``at`` ('You will not visit X')."""
    return bool(_NEGATION_RE.search(" ".join(text[:at].split()[-_NEGATION_WORDS:])))


def _engaged(sentence: Optional[str]) -> bool:
    """A subject that is the trip or the reader, and a non-negated engagement word, in the sentence's main part
    (before a relative / appositive clause)."""
    main = _BACKGROUND_CLAUSE_RE.split(sentence or "", 1)[0]
    return bool(_VISIT_SUBJECT_RE.search(main)) and any(not _negated(main, m.start())
                                                        for m in _ENGAGE_RE.finditer(main))


def _names_place(text: str, place: BackgroundPlace) -> bool:
    from services.acp_content_writing.hygiene import _has_place, _name_tokens
    return _has_place(_name_tokens(text), place.key, True)


def _object_is(tail: str, place: BackgroundPlace, moments: list) -> bool:
    """The first `_ENGAGE_OBJECT_WORDS` words after an engagement word name the place before any trip moment ('you
    explore Galle Fort near Galle Harbour' is about the fort)."""
    words = _OBJECT_STOP_RE.split(tail, 1)[0].split()[:_ENGAGE_OBJECT_WORDS]
    for j in range(1, len(words) + 1):
        prefix = " ".join(words[:j])
        if moments_named(prefix, moments):
            return False
        if _names_place(prefix, place):
            return True
    return False


def _engaged_object_names(sentence: str, place: BackgroundPlace, moments: list) -> bool:
    """The place is the object of a non-negated engagement word of a trip / reader subject in the main part of the
    sentence."""
    main = _BACKGROUND_CLAUSE_RE.split(sentence, 1)[0]
    if not _VISIT_SUBJECT_RE.search(main):
        return False
    return any(not _negated(main, m.start()) and _object_is(main[m.end():], place, moments)
               for m in _ENGAGE_RE.finditer(main))


_RECENT_SENTENCES = 3


def _recent(sp: dict, spans: list[dict], n: int = _RECENT_SENTENCES) -> list[str]:
    """Up to `n` sentences right before `sp` in its section (paragraph breaks do not stop it, a heading does),
    nearest first: what the reader still has in mind."""
    out: list[str] = []
    for s in reversed([s for s in spans if s["end"] <= sp["start"]]):
        if s["kind"] == "heading" or len(out) >= n:
            break
        out.append(s["clean"])
    return out


def background_visits(text: str, ctx: "TripFactContext", descriptor_min: Optional[int] = None) -> list[dict]:
    """Body or FAQ-answer sentences that make a background-only place part of the trip: [{"span", "place"}].

    1. The place is the object of a non-negated engagement word of a trip or reader subject ('the safari also visits
       X'), named before any trip moment in that object.
    2. Or the sentence names no trip moment, says nothing stative about the place (`_STATIVE_RE`: contains, is home
       to …), carries the place (by its name, or by `descriptor_min` of its descriptor words) and a trip or reader
       frame is in it, or in the sentence right before it in the paragraph with a counting set-up (`_COUNT_RE`: 'That
       makes the day a look at two kinds of heritage at once. One is …, the other is a monastic site …'). When the
       place was named in one of the `_RECENT_SENTENCES` sentences before it in its section, every word of its bullet
       counts (the reader still has it in mind), else only its descriptors.
    A name inside a relative clause (', which contains X') stays background. One finding per sentence."""
    places = background_only_places(ctx.seed, ctx.trip_places)
    if not places:
        return []
    k = tcs.descriptor_min(descriptor_min)  # None = the setting in force (CIS 512)
    spans = sentence_spans(text or "")
    out = []
    for sp in _body_spans(text, ctx.cta, kinds=("prose", "bullet", "faq_a")):
        sentence = sp["clean"]
        lead = _paragraph_lead(text, sp, spans) if sp["kind"] == "prose" else None
        own_frame = _engaged(sentence)
        main = _BACKGROUND_CLAUSE_RE.split(sentence, 1)[0]
        lead_frame = (bool(lead) and _engaged(lead) and not moments_named(lead, ctx.moments)
                      and bool(_COUNT_RE.search(f"{lead} {main}")))
        before = _recent(sp, spans)
        loose = (own_frame or lead_frame) and not moments_named(sentence, ctx.moments) and not _STATIVE_RE.search(main)
        for place in places:
            hit = _engaged_object_names(sentence, place, ctx.moments)
            if not hit and loose:
                recent = any(_names_place(b, place) for b in before)
                words = place.bullet_words if recent else place.descriptors
                hit = _names_place(main, place) or len(_descriptor_words(main) & words) >= k
            if hit:
                out.append({"span": sp, "place": place.display})
                break
    return out


def background_in_seo(ctx: "TripFactContext", seo_title: Optional[str],
                      meta_description: Optional[str]) -> list[str]:
    """'title ' / 'meta ' findings: the title or meta description names a background-only place."""
    places = background_only_places(ctx.seed, ctx.trip_places)
    out = []
    for field_name, value in (("title", seo_title), ("meta", meta_description)):
        if not value:
            continue
        for place in places:
            if _names_place(value, place):
                out.append(_quoted(f"{field_name} names {place.display}, a place the source gives only as background "
                                   "(the trip does not go there) — name the trip's own places", value))
                break
    return out


# ---------------------------------------------------------------- brand framing applied to the trip (AA-1169)

# S300 panel, pattern 1 (borderline in 7 of 12 samples, one 'clear' vote on t9b-013): the brand pack's own framing
# ("private cultural journeys", a family brand) written as a property of THIS trip: "Lake X Family Trip" in a title,
# "our Mongolia family journey", "… designs private cultural journeys, and this stretch suits that approach". The
# brand may describe itself; the trip is private, small-group, exclusive, a family trip or suitable for children only
# when the seed's trip lines or Facts say so (SOURCE FIDELITY: group form and suitability are trip promises). A
# sentence that names the brand is the brand's own line and passes unless it ties the framing to this trip (this /
# these / our / here / the trip …). The brand name itself ('Terra Family Expeditions') is never a match. Addressing
# the brand's travellers ('you and the children', AA-790 FAMILY BRAND rule) is not framing and is not checked here.
_TRIP_NOUNS = (r"trips?|tours?|journeys?|routes?|holidays?|vacations?|adventures?|expeditions?|departures?|"
               r"itinerar(?:y|ies)|cycling|safaris?|guid(?:e|es|ing)|vehicles?|drivers?|travel|getaways?|breaks?|"
               r"experiences?|programmes?|programs?|stretch")
# S300 review: 'family' takes its trip noun right after it and never a host / owner sense ('host families', 'a
# family-run guesthouse', 'family members on the tour'); private / small-group / exclusive may take up to two
# describing words ('private cultural journeys'), never a preposition or article between ('private rooms on the trip').
_GLUE = r"(?:on|in|at|of|the|a|an|with|and|for|to|by|from|or|our|your|their|its)"
_FRAMING_RE = re.compile(
    rf"\b(?P<word>private(?:ly)?|small[- ]group|exclusive)(?:[\s-]+(?!{_GLUE}\b)[a-z’'&]+){{0,2}}?[\s-]+"
    rf"(?:{_TRIP_NOUNS})\b"
    rf"|(?<!same )(?<!host )(?<!local )(?<!herder )(?<!herding )(?<!nomad )(?<!nomadic )(?<!farming )(?<!fishing )"
    rf"(?<!royal )(?<!ruling )\b(?P<word1>family)[\s-]+(?:{_TRIP_NOUNS})\b"
    r"|\b(?P<word2>(?:family|child|children|kid|kids)[- ]friendly)\b"
    r"|\b(?:suitable|ideal|perfect|great|designed|made|built|planned)\s+for\s+(?:young\s+|small\s+)?"
    r"(?P<word3>families|children|kids)\b", re.I)
_FRAMING_SUPPORT = {
    "private": re.compile(r"\bprivate(?:ly)?\b", re.I),
    "small-group": re.compile(r"\bsmall[- ]group\b", re.I),
    "exclusive": re.compile(r"\bexclusive", re.I),
    "family": re.compile(r"\bfamily[- ](?:trip|tour|departure|holiday|friendly)|\bchild(?:ren)?\b|\bkids?\b"
                         r"|\bfamil(?:y|ies)\s+with\b", re.I),
}
_TRIP_TIE_RE = re.compile(r"\b(?:this|these|here|the\s+(?:trip|tour|route|journey|itinerary|stretch|days?))\b", re.I)
# S300 review: the brand speaking of itself in the first person ('We design private journeys …', 'At X, we …') is the
# brand's own line like a sentence that names it.
_BRAND_VOICE_RE = re.compile(r"^\s*(?:at\s+[^,]{1,60},\s*)?(?:we|our\s+(?:team|guides|designers|company|approach))\b",
                             re.I)
TRIP_FRAMING_PROBLEM = ("frames this trip as {word} ('{phrase}'), which the source does not state about the trip "
                        "(the brand pack describes the brand, not this trip) — describe the trip by its own places "
                        "and days, without that label")


def _framing_kind(m: re.Match) -> str:
    w = (m.group("word") or m.group("word1") or m.group("word2") or m.group("word3") or "").lower()
    if w.startswith("private"):
        return "private"
    if w.startswith("small"):
        return "small-group"
    if w.startswith("exclusive"):
        return "exclusive"
    return "family"


def _framing_support_text(ctx: "TripFactContext") -> str:
    """The trip lines of the seed's moments and its Facts: where a group form or suitability is stated. Place
    background is left out ('herder families live by the lake' says nothing about who travels)."""
    background = {b.strip() for m in ctx.moments for b in m.background}
    kept = [ln for ln in (ctx.source or "").splitlines()
            if not (ln.lstrip().startswith("- ") and ln.lstrip()[2:].strip() in background)]
    return "\n".join([ln for m in ctx.moments for ln in m.trip_lines] + kept)


def _brand_blanked(sentence: str, brand_name: Optional[str]) -> tuple[str, bool]:
    """(the sentence with the brand's name blanked, whether it named the brand)."""
    name = (brand_name or "").strip()
    if not name:
        return sentence, False
    blanked, n = re.subn(re.escape(name), " ", sentence, flags=re.I)
    return blanked, n > 0


def _framing_hits(sentence: str, ctx: "TripFactContext", support: str, always_tied: bool) -> list[tuple[str, str]]:
    text, names_brand = _brand_blanked(strip_tags(sentence or ""), ctx.brand_name)
    names_brand = names_brand or bool(_BRAND_VOICE_RE.match(text))
    if names_brand and not always_tied and not _TRIP_TIE_RE.search(text):
        return []
    out = []
    seed_text = _norm_phrase(f"{ctx.seed}\n{ctx.source}")
    for m in _FRAMING_RE.finditer(text):
        kind = _framing_kind(m)
        phrase = " ".join(m.group(0).split())
        # S300 review: a phrase the seed or its Facts already carry word for word is the source's own wording
        if not _FRAMING_SUPPORT[kind].search(support) and _norm_phrase(phrase) not in seed_text:
            out.append((kind, phrase))
    return out


def _norm_phrase(text: str) -> str:
    """Accent-folded lower case words, any run of other characters as one space: the phrase-in-seed comparison."""
    from services.acp_content_writing.hygiene import fold
    return " " + " ".join(re.findall(r"[a-z0-9’']+", fold(strip_tags(text or "")))) + " "


def framing_claims(text: str, ctx: "TripFactContext", *, seo_title: Optional[str] = None,
                   meta_description: Optional[str] = None) -> list[str]:
    """F17 findings for brand framing written as a property of this trip (body, bullets, FAQ answers; title and meta
    as 'title ' / 'meta ' findings)."""
    support = _framing_support_text(ctx)
    out = []
    for sp in _body_spans(text, ctx.cta):
        for kind, phrase in _framing_hits(sp["clean"], ctx, support, always_tied=False)[:1]:
            out.append(_quoted(TRIP_FRAMING_PROBLEM.format(word=_FRAMING_LABEL[kind], phrase=phrase), sp["clean"]))
    for field_name, value in (("title", seo_title), ("meta", meta_description)):
        for kind, phrase in (_framing_hits(value or "", ctx, support, always_tied=True) if value else [])[:1]:
            out.append(_quoted(f"{field_name} " + TRIP_FRAMING_PROBLEM.format(word=_FRAMING_LABEL[kind],
                                                                              phrase=phrase), value))
    return out


_FRAMING_LABEL = {"private": "private", "small-group": "a small-group trip", "exclusive": "exclusive",
                  "family": "a family trip or suited to children"}


def findings(text: str, ctx: "TripFactContext", seo_title: Optional[str] = None,
             meta_description: Optional[str] = None) -> list[str]:
    """AA-1169 (S300 panel) — background-only places made part of the trip and brand framing written as a property
    of the trip, blogs only (like the F17 pace check); r5 (S301): wildlife a place is home to written as a sighting and
    place geography (trip_place_claims). Returns the findings of the kinds in mode ``enforce`` (F17); the ``shadow``
    kinds' findings go to ``ctx.claims["shadow"]`` and one log line with their counts (never blocking, never repaired:
    S300 tech lead, AA-1050 shadow first, until a re-measure shows the precision); ``off`` runs nothing. A shadow
    kind that raises is logged (``SHADOW_ERROR_EVENT``) and counts as no finding."""
    claims = getattr(ctx, "claims", None)
    if claims is None or getattr(ctx, "channel", None) != "blog":
        return []
    claims[SHADOW_KEY] = []
    found: dict[str, list[str]] = {}
    kinds = {kind: mode_of(claims.get(kind)) for kind, (mode_of, _) in _KINDS.items()}
    for kind, (_, run) in _KINDS.items():
        if kinds[kind] == tcs.OFF:
            continue
        try:
            found[kind] = run(text, ctx, seo_title, meta_description)
        except Exception as e:  # noqa: BLE001 — a shadow check never breaks the blocking blog QA; enforce raises
            if kinds[kind] != tcs.SHADOW:
                raise
            logger.warning(SHADOW_ERROR_EVENT, kind=kind, error=type(e).__name__)
            found[kind] = []
    out: list[str] = []
    for kind, items in found.items():
        (out if kinds[kind] == tcs.ENFORCE else claims[SHADOW_KEY]).extend(items)
    if claims[SHADOW_KEY]:
        logger.info(SHADOW_LOG_EVENT, **{kind: len(items) for kind, items in found.items()
                                         if kinds[kind] == tcs.SHADOW})
    return out


def _background_visit_findings(text, ctx, seo_title, meta_description) -> list[str]:
    k = tcs.descriptor_min(ctx.claims.get("descriptor_min"))
    return ([_quoted(BACKGROUND_VISIT_PROBLEM.format(place=hit["place"]), hit["span"]["clean"])
             for hit in background_visits(text, ctx, k)] + background_in_seo(ctx, seo_title, meta_description))


def _framing_findings(text, ctx, seo_title, meta_description) -> list[str]:
    return framing_claims(text, ctx, seo_title=seo_title, meta_description=meta_description)


def _sighting_findings(text, ctx, seo_title, meta_description) -> list[str]:
    from services.acp_content_writing import trip_place_claims  # AA-1169 r5; imports this module
    return trip_place_claims.sighting_claims(text, ctx, seo_title=seo_title, meta_description=meta_description)


def _geography_findings(text, ctx, seo_title, meta_description) -> list[str]:
    from services.acp_content_writing import trip_place_claims  # AA-1169 r5; imports this module
    return trip_place_claims.geography_claims(text, ctx, seo_title=seo_title, meta_description=meta_description)


# kind (the PIN_KEYS name a caller pins) → (its mode reader, its check)
_KINDS = {"background_visit": (tcs.background_visit_mode, _background_visit_findings),
          "trip_framing": (tcs.trip_framing_mode, _framing_findings),
          "wildlife_sighting": (tcs.wildlife_sighting_mode, _sighting_findings),
          "place_geography": (tcs.place_geography_mode, _geography_findings)}


__all__ = ["BackgroundPlace", "PIN_KEYS", "SHADOW_ERROR_EVENT", "SHADOW_KEY", "SHADOW_LOG_EVENT", "background_in_seo",
           "background_only_places", "background_visits", "findings", "framing_claims"]
