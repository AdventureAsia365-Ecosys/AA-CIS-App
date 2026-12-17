"""AA-1428 — the sentences of a tour text as a person reads them, for the Review Queue's source check.

The checker cuts a text with ``grounding._SENT_SPLIT_RE``, which stops at "St. Mary": a piece can be half a sentence.
What a person is shown (and what a later cut takes out) is the whole sentence around it, so this module reads sentences
with the abbreviation rule of ``copy_repair``. Pure: no I/O."""
from __future__ import annotations

import re

from services.content_generation import copy_repair

# A sentence that leans on the one before it: what "It" or "There" means can change although its own words do not.
_LEANING_RE = re.compile(
    r"^[\"'‘“(]*(?:(?:from|after|before|behind|beside|near|above|below)\s+)?"
    r"(?:it|its|this|that|these|those|they|them|their|there|here|he|she|his|her|both|such)\b",
    re.IGNORECASE)


def squash(text: object) -> str:
    """The text with its white space collapsed."""
    return " ".join(str(text or "").split())


def same_key(text: object) -> str:
    """The form two copies of one sentence share: spacing, case and the end stop aside."""
    return squash(text).casefold().rstrip(" .!")


def whole(text: str, start: int, end: int) -> tuple[int, int]:
    """The whole sentence around ``start``..``end``, within its line."""
    return copy_repair._sentence(text, start, end)


def sentences(text: str) -> list[tuple[int, int]]:
    """(start, end) of every sentence of ``text``, line by line, without a bullet or a "Day N —" in front."""
    out: list[tuple[int, int]] = []
    at = 0
    for line in (text or "").split("\n"):
        lead = copy_repair._DAY_LEAD_RE.match(line) or copy_repair._LINE_LEAD_RE.match(line)
        start, last = lead.end(), len(line.rstrip())
        for m in copy_repair._BREAK_RE.finditer(line):
            if m.start() < start or copy_repair._ABBREVIATION_RE.search(line[:m.start()]):
                continue
            out.append((at + start, at + m.end(1)))
            start = m.end()
        if last > start:
            out.append((at + start, at + last))
        at += len(line) + 1
    return out


def leans_back(sentence: str) -> bool:
    """Does the sentence open with a word that points at the one before it ("It", "There", "From there")?"""
    return bool(_LEANING_RE.match((sentence or "").strip()))
