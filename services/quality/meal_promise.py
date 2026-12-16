"""AA-1428 slice 2 — a page that promises a meal the supplier's price leaves out. Pure, $0.

S313: day tours whose exclusions say "Meals or refreshments" went live with "plus lunch" in the meta description. The
source only says where the group stops to eat; the page reads as a paid lunch. ``promised_meals`` reports the sentence
only when all of this holds:

1. the exclusions leave the meal out for the whole tour: an item made of nothing but meals, drinks and the like
   ("Meals", "Lunch & dinner", "Drinks and meals", "Lunch and dinner for the entire trip"). A qualified item never
   counts: "Meals not mentioned in the itinerary", "Extra meals", "Lunch and dinner in <city>", "Meals on the train",
   "Meals & drinks (at restaurants unless otherwise stated)", "Most lunches and dinners";
2. the inclusions do not name the meal, or meals as such;
3. the source does not give the meal itself: the text of that day for the itinerary, the whole source for the other
   fields ("a buffet lunch will be served", "enjoy a rice and curry lunch", "picnic lunch", "Meals: L"). A bare stop
   ("Lunch at a recommended restaurant", "after lunch") gives nothing;
4. the page promises it: "with lunch", "plus lunch", "includes lunch", "lunch is included / provided / served",
   "Meals: lunch". "Lunch stop (not included)", "lunch is at a local restaurant" and a field that says the meal is
   not included are right.

A warning, not a block (``content_generation.copy_guards``): the rule found 2 of 929 live tours, both right. That is
too few to show the precision a hard code needs (D5: 0.70 with the Wilson bound). What a finding does is the setting
``cis.quality_modes.a1_meal_promise``, read by the caller.
"""
from __future__ import annotations

import re
from typing import Any, Iterator, Optional

from services.content_generation.day_parse import canonical_blocks, source_days
from services.quality.s1_facts import field_text, item_lines

MEALS = ("breakfast", "lunch", "dinner")
_WORD = {"breakfast": r"breakfasts?", "lunch": r"lunch(?:es)?", "dinner": r"(?:dinners?|suppers?)"}
_ANY = r"(?:meals?|food)"
_MEAL_WORD = rf"(?:(?:all|any)\s+)?(?:{_ANY}|{'|'.join(_WORD.values())})"
_BESIDE = (r"(?:(?:personal\s+|alcoholic\s+|soft\s+)?(?:drinks?|beverages?|snacks?|refreshments?|water)|"
           r"entrance\s+fees?|(?:other\s+)?personal\s+expenses)")
_AND = r"(?:\s*(?:,|&|/|\+)\s*(?:(?:and|or)\s+)?|\s+(?:and|or)\s+)"
# an exclusion item that leaves meals out for the whole tour
_WHOLE_TOUR_RE = re.compile(
    rf"^(?:{_MEAL_WORD}|{_BESIDE})(?:{_AND}(?:{_MEAL_WORD}|{_BESIDE}))*"
    r"(?:\s+(?:are\s+|is\s+)?not\s+included)?(?:\s+(?:for|during|in|on)\s+(?:the\s+)?(?:entire|whole)\s+(?:trip|tour))?"
    r"[\s.]*$", re.IGNORECASE)
_BOARD_RE = re.compile(rf"\b(?:{_ANY}|(?:full|half)[\s-]board|all[\s-]inclusive)\b", re.IGNORECASE)

_NOT_PAID_RE = re.compile(
    r"\bnot\s+(?:be\s+|yet\s+)?(?:includ|provid|cover|arrang|part\b)|\bexclud|\bown\s+(?:cost|expense|account)|"
    r"\boptional|\bextra\b|\bat\s+(?:an?\s+)?additional|\bpa(?:y|id|yable)\b|\bbrings?\b|\bbuy\b|\bcan\s+be\b|"
    r"\bavailable\b|\bno\s+(?:meals?|lunch|dinner|breakfast)\b", re.IGNORECASE)
# words between "with" and the meal that make it a stop or a time, not a meal ("with a stop for lunch")
_PLAIN = (r"(?:(?!(?:stops?|breaks?|time|for|before|after|until|during|at|to|and|or|no|without|rest)\b)[\w'’-]+\s+)"
          r"{0,4}?")
_STOP_AFTER = r"(?!\s+(?:stops?|breaks?|spots?|time|hours?|venue|options?|place|or\b))"
_GIVING = (r"(?:serv(?:e|es|ed|ing)|provid(?:e|es|ed|ing)|includ(?:e|es|ed|ing)|offer(?:s|ed|ing)?|"
           r"prepar(?:e|es|ed|ing)|host(?:s|ed)?|enjoy(?:s|ed|ing)?|savou?r(?:s|ing)?|"
           r"tast(?:e|es|ing)|shar(?:e|es|ing)|treat(?:s|ed)?|with|hav(?:e|ing)|has|get|eat|try|complimentary|free)")
_KINDS = (r"(?:picnic|packed|boxed|box|buffet|welcome|farewell|set|complimentary|traditional|home-?cooked|barbecue|bbq|"
          r"campfire|gala|curry)")
_SENTENCE_RE = re.compile(r"(?<=[.!?;])\s+|\n+")


def _meal_codes(text: str) -> set[str]:
    """Meals of the code "(B, L, D)" or "Meals: B/L" in a source text."""
    out: set[str] = set()
    for m in re.finditer(r"[(\[]\s*([BLD](?:\s*[,/&+-]?\s*[BLD]){0,2})\s*[)\]]|\b[Mm]eals?[^:\n]{0,20}:\s*"
                         r"([BLD](?:\s*[,/&+-]\s*[BLD]){0,2})\b(?![a-z])", text):
        out |= {{"B": "breakfast", "L": "lunch", "D": "dinner"}[c] for c in (m.group(1) or m.group(2)) if c in "BLD"}
    return out


def excluded_meals(tour: dict) -> dict[str, str]:
    """{meal: the exclusion item} for each meal the source leaves out of the whole tour (rules 1 and 2)."""
    out: dict[str, str] = {}
    for item in item_lines(field_text(tour.get("exclusions"))):
        item = item.strip(" \t*•●■·・-–—.")
        if _WHOLE_TOUR_RE.match(item):
            every = re.search(rf"\b{_ANY}\b", item, re.IGNORECASE)
            for meal in MEALS:
                if every or re.search(rf"\b{_WORD[meal]}\b", item, re.IGNORECASE):
                    out.setdefault(meal, item)
    included = field_text(tour.get("inclusions"))
    if _BOARD_RE.search(included):
        return {}
    return {m: item for m, item in out.items() if not re.search(rf"\b{_WORD[m]}\b", included, re.IGNORECASE)}


def gives_meal(text: str, meal: str) -> bool:
    """True when a source text gives the meal itself (rule 3), not only a stop for it."""
    word = _WORD[meal]
    if meal in _meal_codes(text):
        return True
    for s in _SENTENCE_RE.split(text):
        if not re.search(rf"\b(?:{word}|{_ANY})\b", s, re.IGNORECASE) or _NOT_PAID_RE.search(s):
            continue
        if re.search(rf"\b{_GIVING}\b[^.;\n]{{0,60}}\b{word}\b|\b{word}\b[^.;\n]{{0,40}}\b(?:served|provided|included|"
                     rf"offered|prepared|hosted)\b|\b{_KINDS}\s+(?:[\w-]+\s+)?{word}\b|\b{word}\s+of\b|"
                     rf"\bmeals?\b[^:\n]{{0,20}}:[^\n]*\b{word}\b|\ball\s+meals\b", s, re.IGNORECASE):
            return True
    return bool(re.search(rf"\bmeals?\s+included\s*:?\s*\n[\s•*·-]*(?:[\w,& ]*\b)?{word}\b", text, re.IGNORECASE))


def _promise_re(meals: tuple[str, ...]) -> re.Pattern:
    word = "(?:" + "|".join([_WORD[m] for m in meals] + ([r"meals"] if len(meals) == len(MEALS) else [])) + ")"
    return re.compile(
        rf"\b(?:with|plus|including|includes?)\s+{_PLAIN}(?P<a>{word})\b{_STOP_AFTER}|"
        rf"\b(?P<b>{word})\s+(?:(?:is|are|will\s+be)\s+)?(?:included|provided|served)\b|"
        rf"\bmeals?(?:\s+included)?\s*:\s*[^.;\n]*?\b(?P<c>{word})\b", re.IGNORECASE)


def _meal_of(word: str) -> Optional[str]:
    return next((m for m in MEALS if re.fullmatch(_WORD[m], word, re.IGNORECASE)), None)


def _parts(page: dict, tour: dict) -> Iterator[tuple[str, str, str]]:
    """(field, page text, the source text that may give a meal to it)."""
    source = {f: field_text(tour.get(f)) for f in ("summary", "description", "highlights", "itineraries")}
    whole = "\n".join(source.values())
    for field in ("subtitle", "summary", "description", "highlights", "seo_title", "seo_meta", "mobile_card_text"):
        if page.get(field):
            yield field, field_text(page[field]), whole
    itinerary = page.get("itineraries")
    if not isinstance(itinerary, str) or not itinerary.strip():
        return
    days = {d.day: d.text for d in source_days(source["itineraries"])}
    blocks = canonical_blocks(itinerary)
    if not blocks:
        yield "itineraries", itinerary, whole
    for b in blocks:
        own = "\n".join(days[n] for n in b.days if n in days) if days else ""
        yield "itineraries", f"{b.title}\n{b.body}", own or whole


def promised_meals(tour: Optional[dict], page: Optional[dict]) -> list[dict]:
    """[{"field", "sentence", "meal", "exclusion"}] for each sentence of a page (generated_content field names without
    the ``aa_`` prefix) that promises a meal the source leaves out of the price."""
    excluded = excluded_meals(tour or {})
    if not excluded or not isinstance(page, dict):
        return []
    promise = _promise_re(tuple(m for m in MEALS if m in excluded))
    out = []
    for field, text, source in _parts(page, tour or {}):
        said = [s for s in _SENTENCE_RE.split(text) if _NOT_PAID_RE.search(s)]
        for s in _SENTENCE_RE.split(text):
            m = promise.search(s)
            if not m or s in said:
                continue
            meal = _meal_of(next(g for g in m.groups() if g))
            meals = [meal] if meal else list(excluded)
            if any(re.search(rf"\b(?:{_WORD[x]}|{_ANY})\b", t, re.IGNORECASE) for t in said for x in meals):
                continue        # the field says itself that the meal is not included
            if any(gives_meal(source, x) for x in meals):
                continue
            out.append({"field": field, "sentence": " ".join(s.split()), "meal": meal or "meals",
                        "exclusion": excluded[meals[0]]})
    return out
