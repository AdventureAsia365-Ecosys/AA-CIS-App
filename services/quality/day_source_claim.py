"""AA-1428 — a written day that says the source has no details, while the source describes that day. Pure, $0, no LLM.

S313: a tour went live with one sentence as its whole day 3: the supplier gives no schedule for the day. The source
describes day 3 (its heading stood twice in a row and the day plan kept the empty first block: fixed in
``day_parse.source_days``). Whatever loses a day's text next, such a page has lost the day: the check reads the two
texts, not the cause.

``denied_days(source_itinerary, written_itinerary)`` is the third input of ``day_gap.itinerary_day_gap``, so validate,
the final day guard, the S1 final contract and the reviewer's day checks refuse the page for the same reason, with the
code of a lost source day (ITINERARY_DAY_COUNT_MISMATCH).

What counts as saying so (``denies_source``): a clause that says the source / supplier / itinerary gives no details,
description, information, schedule, text ... and stops there or goes on with the whole day ("for this day", "of the
route"), or that the day's details are not given. Not this check:

* a day that writes what the source says and adds "gives no further detail", or that only lacks the hours ("no hourly
  schedule"): the day reached the page;
* one missing item, named before the noun ("no meal details") or after it ("no details of the hut", "no information on
  meals"), or a place or time the details are missing at ("no information is available at the trailhead");
* a page that only mentions the source ("described in the source as ..."), or whose own sentence goes on from "the
  itinerary" ("the itinerary climbs to a summit that is empty at dawn"): wording, not a lost day.

A day whose source block says nothing (``describes_day``: empty, a part label such as "Itinerary", a placeholder such
as "TBA" or "No details provided") is never refused, nor is a source with fewer than two day markers: it has no block
per day to compare with.

Imports only the leaf module day_parse, so scripts/aa1428/day_source_claim_report.py can load both from an archive on
an image that does not have them yet."""
from __future__ import annotations

import re
from typing import Optional

from services.content_generation.day_parse import (_DAY_MARKER_RE, _NUM_WORDS, canonical_blocks, source_day_markers,
                                                   source_days)

_S = r"['’]s"
_N = rf"(?:\d{{1,3}}|{'|'.join(sorted(_NUM_WORDS, key=len, reverse=True))})\b"
# the whole day: "this day", "the final day of the trek", "day 3", "days 3 and 4"; never "the day's lunch", "day hike"
_DAYS = (rf"(?:(?:this|the|that|each|every|these|those|both)\s+(?:(?:final|last|first|second|third|whole|entire|full)"
         rf"\s+)?days?\b(?:\s+{_N})?|days?\s+{_N}(?:\s*(?:[-–]|to\b|and\b|&)\s*(?:day\s+)?{_N})?)"
         rf"(?!{_S}|-)(?:\s+of\s+(?:the|this|our|your)\s+(?:[\w'’]+(?:-\w+)*\s+){{0,3}}?"
         r"(?:tour|trip|trek|trail|hike|walk|ride|journey|route|programme|program|itinerary|expedition|adventure|"
         r"loop|circuit|crossing|traverse|stay)\b)?")
_ROUTE = (r"(?:route|walk|trek|trail|hike|ride|stage|programme|program|schedule|plan|itinerary|activities)\b"
          rf"(?!{_S}|-)")
_FOR_DAY = (rf"(?:\s+(?:for|of|on|about|regarding)\s+"
            rf"(?:{_DAYS}|(?:this|the|that|its)\s+(?:day{_S}\s+)?{_ROUTE})){{0,2}}")
_WHO = (r"(?:source|supplier|operator|provider|itinerary|programme|program|brochure|document|sheet|tour description|"
        r"original)\b")
# the source as the subject of its own verb: "the supplier's text for day 3 (gives)"; nothing else may stand between
_SOURCE = (rf"(?:(?:\b(?:the|this|our|its)\s+|(?:^|(?<=[.;:(\n—–])|(?<=[.;:] ))"
           rf"(?=\w))(?:(?:tour|trip|source|original|supplied|local|day{_S}|"
           rf"supplier{_S}|operator{_S})\s+){{0,2}}{_WHO}(?:{_S})?(?:\s+(?:text|itinerary|programme|program|entry|"
           r"section|page|notes?|document|sheet|description|schedule|plan|data|provided|supplied|itself|also|only|"
           rf"simply|here)\b){{0,3}}(?:\s+for\s+(?:this|the)\s+(?:tour|trip))?(?:\s+(?:for|of|on)\s+{_DAYS})?)")
_WHAT = (r"(?:details?|information|info|descriptions?|schedule|itinerary|programme|program|plan|text|specifics|"
         r"content)\b")
# the words that may stand before _WHAT and still mean the whole day ("no daily schedule", "any route details"). A
# word outside the list names one item ("no meal details") or more of what is there ("no further details").
_HOURS = r"(?:hourly|timed|detailed|specific|full|exact)"
_KIND = (r"(?:(?:any|the|a|an|its|route|trail|trek|trekking|hiking|walking|riding|tour|day|daily|day-by-day|"
         rf"{_HOURS}|written|separate|itinerary|activity|programme|program|schedule|and|or)\s+){{0,4}}")
_THINGS = rf"{_KIND}{_WHAT}(?:(?:\s*,|\s+(?:and|or|nor))\s+(?:no\s+)?{_KIND}{_WHAT}){{0,3}}"
_GIVES = r"(?:gives?|provides?|states?|lists?|has|have|includes?|contains?|offers?|supplies|supply|holds?|sets? out)"
_GIVEN = r"(?:given|provided|stated|supplied|listed|specified|described|set out|available)"
_NOT = r"(?:does|do|did)(?:\s+not|n['’]t)"
_IS = r"(?:is|are|was|were)"
_IN_SOURCE = rf"(?:\s+(?:here|yet))?(?:\s+(?:by|in|from)\s+{_SOURCE})?"
# the clause ends after the denial, with nothing but "beyond the title" in between
_END = (r"(?:\s+(?:beyond|other than|apart from|except(?:\s+for)?)\s+(?:the|a|its)\s+(?:day\s+)?"
        r"(?:title|heading|name))?(?=\s*(?:$|[.;:,!?()\n\"”’—–]|\s-\s|\b(?:and|but|so|or|because|while|although|"
        r"though)\b))")
# where a clause without the source as its subject may start: "At the hut no information is available" is the hut's
_START = (r"(?:^|[.;:(!?\n—–]\s*|\bthere\s+(?:is|are|was|were)\s+|\bday(?:\s+\d+)?,?\s+|"
          r"\b(?=no\s[^.,;\n]{0,80}\bdays?\b))")

_DENIALS = tuple(re.compile(p, re.IGNORECASE) for p in (
    # "The supplier gives no daily schedule for this day", "the source text for day 3 has no details"
    rf"{_SOURCE}\s+{_GIVES}\s+no\s+{_THINGS}{_FOR_DAY}{_END}",
    # "The source does not describe this day", "the itinerary doesn't give any route details"
    rf"{_SOURCE}\s+{_NOT}\s+(?:describe|detail|cover|outline|specify)\s+{_DAYS}{_END}",
    rf"{_SOURCE}\s+{_NOT}\s+(?:give|provide|state|list|include|contain|offer|supply|have|specify|set out)\s+"
    rf"{_THINGS}{_FOR_DAY}{_END}",
    rf"{_SOURCE}\s+is\s+(?:blank|empty|silent){_FOR_DAY}{_END}",
    # "No details are given for this day", "no text in the source"
    rf"{_START}no\s+{_THINGS}{_FOR_DAY}(?:\s+{_IS})?\s+{_GIVEN}{_IN_SOURCE}{_FOR_DAY}{_END}",
    rf"\bno\s+{_THINGS}{_FOR_DAY}\s+in\s+{_SOURCE}{_FOR_DAY}{_END}",
    # "Details of this day are not given", "The day is not described in the source"
    rf"{_START}{_THINGS}{_FOR_DAY}(?:\s+{_IS})?\s+not\s+(?:yet\s+)?{_GIVEN}{_IN_SOURCE}{_FOR_DAY}{_END}",
    rf"\b{_DAYS}\s+{_IS}\s+not\s+(?:described|detailed|outlined|specified|set out|covered(?=\s+(?:by|in)\s+"
    rf"{_SOURCE})){_IN_SOURCE}{_END}",
))
_HOURS_RE = re.compile(rf"\b{_HOURS}\b", re.IGNORECASE)

# what a source block may hold and still say nothing about its day: a placeholder, a meal or night line, and labels or
# the small words around them ("Detailed itinerary", "Details to be confirmed by the operator")
_PLACEHOLDER_RE = re.compile(
    r"\b(?:t\.?b\.?[acd]\b\.?|n/a|to\s+(?:be\s+)?(?:confirm(?:ed)?|advised?|announced?|decided?|determined|provided|"
    r"added|updated|follow)|coming\s+soon|(?:no|not|none)(?:\s+(?:yet|details?|information|info|description|available|"
    r"provided|given|specified|applicable|supplied|stated|known|confirmed)){1,3}|pending|unknown)(?!\w)", re.IGNORECASE)
_LOGISTICS_RE = re.compile(
    r"^[\s*•·–-]*(?:meals?(?:\s+included)?|accommodation|overnight|hotel|lodging)[*\s]*[:–-].*$",
    re.IGNORECASE | re.MULTILINE)
_EMPTY_WORDS = frozenset(
    "itinerary schedule programme program plan overview notes note details detail hiking trekking summary information "
    "info description daily detailed full trek tour hike highlights activities "
    "a an and are as at be been by for from in is of on or our still that the this to was were will with yet later "
    "day days available operator supplier source provider".split())


def denies_source(text: str) -> Optional[str]:
    """The words of ``text`` that say the source has no details for the day, else None."""
    for pattern in _DENIALS:
        m = pattern.search(text or "")
        if m:
            return " ".join(m.group(0).strip(" .;:,!?(\n—–").split())
    return None


def _says_something(text: str) -> bool:
    """True when ``text`` holds a word or figure besides denials, placeholders, meal / night lines and labels."""
    for pattern in (*_DENIALS, _LOGISTICS_RE, _PLACEHOLDER_RE):
        text = pattern.sub(" ", text)
    return any(w not in _EMPTY_WORDS for w in re.findall(r"\w+", text.casefold()))


def describes_day(text: str) -> bool:
    """True when a source block says anything about its day: not for a blank block, part labels ("Itinerary", "Day 2
    Hiking Notes:"), or a placeholder ("TBA", "Details to be confirmed", "No details provided")."""
    return _says_something("\n".join(_DAY_MARKER_RE.sub("", line.strip(), count=1)
                                     for line in (text or "").splitlines()))


def _denies_day(title: str, body: str) -> Optional[str]:
    """``denies_source`` for one written day. A day that is written and only lacks the hours ("The supplier gives no
    hourly schedule") reached the page; with nothing else in its body it did not."""
    quote = denies_source(f"{title}\n{body}")
    return None if quote and _HOURS_RE.search(quote) and _says_something(body) else quote


def denied_days(source_itinerary: str, written_itinerary: str) -> list[dict]:
    """[{"day", "quote"}] for each written "Day N — Title" block that says the source has no details while the source
    block of that day is not empty. A written range is reported for each of its days the source describes."""
    if len(source_day_markers(source_itinerary or "")) < 2:
        return []
    described = {d.day for d in source_days(source_itinerary) if describes_day(d.text)}
    out = []
    for block in canonical_blocks(written_itinerary or ""):
        quote = _denies_day(block.title, block.body)
        if quote:
            out.extend({"day": n, "quote": quote} for n in block.days if n in described)
    return out
