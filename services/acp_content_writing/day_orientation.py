"""services.acp_content_writing.day_orientation — AA-1169 r5 (S301): a line that orients the reader by the trip's own
days is not a writer-instruction leak (hygiene.instruction_leaks: F13_leak and the autofix delete).

S234 round 2 counted "This guide covers days three through fourteen…" and a day range equal to the SCOPE span ("The
pacing across days three to fourteen is designed well") as the brief showing through. The S300 agent panel brief allows
a short orientation line, and on the stored W5 T9 drafts the older rule blocked 6 of 12 r4 blogs (7 of 12 in r3) only on
such lines ("This guide follows days 1 to 5 of the … trip, from A to B"; "Days three to five of this journey are
arranged around …"; a FAQ "on days 1 to 4"). The panel found no contract text in any of them. So a sentence ORIENTS BY
DAYS when it names the trip's days (a day number inside the SCOPE span, any when the span is unknown, or a count such
as "the first four days") and ties them to the trip: "of / in this | the | a | our … journey | trip | route | tour" in
the sentence, or the days right after "on / through / follows / covers / traces / to / during". In such a sentence
neither the SCOPE day range nor "this guide / article / post / piece follows | covers | traces" is a leak.

Still leaks: the SCOPE range without that tie (the S234 pacing case), "a sentence on", "in this guide", "what follows
is", the other self-describing verbs, and "this guide follows that sequence so …" (no days). Pure. Guard:
tests/unit/test_aa1169_r5_place_claims.py and the Q0 corpus case aa791-f13l-3.
"""
from __future__ import annotations

import re
from typing import Optional

from services.acp_content_writing.hygiene import _RANGE_SEP, NUM_TOKEN, small_number

_ORIENT_RE = re.compile(
    r"^(?:this|the)\s+(?:guide|post|piece|article|blog\s+post|write-up)\s+(?:follows|covers|traces)$", re.I)
_DAY_RANGE_RE = re.compile(rf"\bdays\s+({NUM_TOKEN}){_RANGE_SEP}({NUM_TOKEN})\b", re.I)
_DAY_NUMBER_RE = re.compile(rf"\bdays?\s+({NUM_TOKEN})\b", re.I)
_DAY_COUNT_RE = re.compile(rf"\b(?:first|last|next|final|opening)\s+{NUM_TOKEN}\s+days\b", re.I)
_TRIP_TIE_RE = re.compile(r"\b(?:of|in)\s+(?:this|the|a|an|our)\s+(?:[\w’'&-]+\s+){0,5}?"
                          r"(?:journey|trip|route|tour|itinerary)\b", re.I)
_DAY_LEAD_RE = re.compile(r"\b(?:on|through|follows|covers|traces|to|during)\s+(?:the\s+)?$", re.I)


def _day_refs(sentence: str, span: Optional[tuple[int, int]]) -> list[re.Match]:
    out = list(_DAY_COUNT_RE.finditer(sentence))
    for m in _DAY_NUMBER_RE.finditer(sentence):
        n = small_number(m.group(1))
        if n is not None and (span is None or span[0] <= n <= span[1]):
            out.append(m)
    return out


def orients_by_days(sentence: str, span: Optional[tuple[int, int]]) -> bool:
    """Does the sentence name the trip's own days and tie them to the trip (module docstring)?"""
    refs = _day_refs(sentence or "", span)
    if not refs:
        return False
    return bool(_TRIP_TIE_RE.search(sentence)) or any(_DAY_LEAD_RE.search(sentence[:m.start()]) for m in refs)


def scope_range_hits(sentence: str, span: Optional[tuple[int, int]]) -> list[str]:
    """A day range in the sentence that is exactly the SCOPE span ('days three through fourteen' on a days 3–14
    piece), the S234 round 2 rule."""
    if not span or span[0] == span[1]:
        return []
    return [m.group(0) for m in _DAY_RANGE_RE.finditer(sentence or "")
            if (small_number(m.group(1)), small_number(m.group(2))) == span]


def not_orientation(sentence: str, hits: list[str], span: Optional[tuple[int, int]]) -> list[str]:
    """The writer-instruction hits of `sentence`: the INSTRUCTION_LEAK_RE `hits` plus the SCOPE range, less the
    orientation wording when the sentence orients by the trip's own days."""
    hits = hits + scope_range_hits(sentence, span)
    if not hits or not orients_by_days(sentence, span):
        return hits
    ranges = set(scope_range_hits(sentence, span))
    return [h for h in hits if h not in ranges and not _ORIENT_RE.match(" ".join(h.split()))]


__all__ = ["not_orientation", "orients_by_days", "scope_range_hits"]
