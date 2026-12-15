"""AA-1428 — a written day that says the source has no details, while the source describes that day. Pure, $0, no LLM.

S313: a tour went live with one sentence as its whole day 3: the supplier gives no schedule for the day. The source
describes day 3 (its heading stood twice in a row and the day plan kept the empty first block: fixed in
``day_parse.source_days``). Whatever loses a day's text next, such a page has lost the day: the check reads the two
texts, not the cause.

``denied_days(source_itinerary, written_itinerary)`` is the third input of ``day_gap.itinerary_day_gap``, so validate,
the final day guard, the S1 final contract and the reviewer's day checks refuse the page for the same reason, with the
code of a lost source day (ITINERARY_DAY_COUNT_MISMATCH).

What counts as saying so (``denies_source``): a sentence that says the source / supplier / itinerary gives no details,
description, information, schedule, text ... for the day, or that the day's details are not given. Not this check:

* a day that writes what the source says and adds "gives no further detail": the day reached the page;
* one missing item ("gives no distance", "no meal details", "does not state the hotel");
* a page that only mentions the source ("described in the source as ..."): wording, not a lost day.

A day whose source block is empty or holds only a part label ("Itinerary", "Schedule") is never refused, nor is a
source with fewer than two day markers: it has no block per day to compare with.

Imports only the leaf module day_parse, so scripts/aa1428/day_source_claim_report.py can load both from an archive on
an image that does not have them yet."""
from __future__ import annotations

import re
from typing import Optional

from services.content_generation.day_parse import (_DAY_MARKER_RE, canonical_blocks, source_day_markers,
                                                   source_days)

_WHO = (r"(?:source|supplier|operator|provider|itinerary|programme|program|brochure|document|sheet|tour description|"
        r"original(?: text)?)")
_WHAT = r"(?:details?|information|info|descriptions?|schedule|itinerary|programme|program|plan|text|specifics|content)"
# the words that may stand before _WHAT and still mean the whole day ("no daily schedule", "any route details"). A
# word outside the list names one item ("no meal details") or more of what is there ("no further details").
_KIND = (r"(?:(?:any|the|a|an|its|route|trail|trek|trekking|hiking|walking|riding|tour|day|daily|day-by-day|hourly|"
         r"timed|detailed|specific|full|exact|written|separate|itinerary|activity|programme|program|schedule|and|or)"
         r"\s+){0,4}")
_GIVES = r"(?:gives?|provides?|states?|lists?|has|have|includes?|contains?|offers?|supplies|supply|holds?|sets? out)"
_GIVEN = r"(?:given|provided|stated|supplied|listed|specified|described|set out|available)"
_DAY = r"(?:this|the|that|each|final|last|first)\s+day\b"
_GAP = r"[^.;\n]{0,60}?"   # words between the parts, inside one clause

_DENIALS = tuple(re.compile(p, re.IGNORECASE) for p in (
    # "The supplier gives no daily schedule for this day", "the source text for day 3 has no details"
    rf"\b{_WHO}\b{_GAP}\b{_GIVES}\s+no\s+{_KIND}{_WHAT}\b",
    # "The source does not describe this day", "the itinerary doesn't give any route details"
    rf"\b{_WHO}\b{_GAP}\b(?:does|do|did)(?:\s+not|n['’]t)\s+(?:describe|detail|cover|outline|specify)\s+"
    rf"(?:{_DAY}|it\b)",
    rf"\b{_WHO}\b{_GAP}\b(?:does|do|did)(?:\s+not|n['’]t)\s+(?:give|provide|state|list|include|contain|offer|supply|"
    rf"have|specify|set out)\s+{_KIND}{_WHAT}\b",
    rf"\b{_WHO}\b{_GAP}\bis\s+(?:blank|empty|silent)\b",
    # "No details are given for this day", "no text in the source"
    rf"\bno\s+{_KIND}{_WHAT}\s+(?:(?:for|of|on|about)\s+{_GAP})?(?:(?:is|are|was|were)\s+)?{_GIVEN}\b",
    rf"\bno\s+{_KIND}{_WHAT}\s+{_GAP}\bin\s+the\s+{_WHO}\b",
    # "Details of this day are not given", "The day is not described in the source"
    rf"(?:^|[.;:,(\n])\s*{_KIND}{_WHAT}\s+(?:(?:for|of|on|about)\s+{_GAP})?(?:is|are|was|were)\s+not\s+{_GIVEN}\b",
    rf"\b{_DAY}\s+(?:is|was)\s+not\s+(?:described|detailed|covered|outlined|specified|set out)\b",
))
# a source block made of these words only says nothing about its day
_LABEL_WORDS = frozenset("itinerary schedule programme program plan overview notes note details hiking "
                         "trekking summary".split())


def denies_source(text: str) -> Optional[str]:
    """The words of ``text`` that say the source has no details for the day, else None."""
    for pattern in _DENIALS:
        m = pattern.search(text or "")
        if m:
            return " ".join(m.group(0).strip(" .;:,(\n").split())
    return None


def describes_day(text: str) -> bool:
    """True when a source block holds any word or figure besides part labels ("Itinerary", "Day 2 Hiking Notes:")."""
    lines = (_DAY_MARKER_RE.sub("", line.strip(), count=1) for line in (text or "").splitlines())
    return any(w not in _LABEL_WORDS for line in lines for w in re.findall(r"\w+", line.casefold()))


def denied_days(source_itinerary: str, written_itinerary: str) -> list[dict]:
    """[{"day", "quote"}] for each written "Day N — Title" block that says the source has no details while the source
    block of that day is not empty. A written range is reported for each of its days the source describes."""
    if len(source_day_markers(source_itinerary or "")) < 2:
        return []
    described = {d.day for d in source_days(source_itinerary) if describes_day(d.text)}
    out = []
    for block in canonical_blocks(written_itinerary or ""):
        quote = denies_source(f"{block.title}\n{block.body}")
        if quote:
            out.extend({"day": n, "quote": quote} for n in block.days if n in described)
    return out
