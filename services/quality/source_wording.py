"""AA-1428 slice 2 — pipeline wording in customer copy: a page that names the text it was written from. Pure, $0.

S314: 261 of the 929 live tours do it ("The source gives April to June as the best time to go", "described in the
source as the oldest temple"). A traveller does not know what "the source" is; the page states the fact itself. The
writer prompt says so since s1_generate v5 (``s1_writer_v2.w_system_prompt`` rule 10); this is the check behind it.
Validate (``content_generation.copy_guards``, A1 only), the meta call's checks, the S1 final contract and the Review
Queue read it, under the code FORBIDDEN_WORD: words that may never reach a reader.

Refused (``find``):

* the source as a document: "in / per / according to the source", "the source says / rates / gives ...", "the source
  does not state ...", "the source's note lists ...";
* the same for a fact sheet, brochure, overview or tour description, and, with fewer verbs, for the supplier, operator,
  provider or vendor: those also name people who do things ("the operator provides helmets" is copy);
* a fact line with no value ("Distance: not stated"). ``without_empty_facts`` takes such a fact out of a source line
  that code copies into the page (``s1_writer_v2.source_fact_lines``), so code never writes what this refuses.

Not refused: the source of something ("the source of the Mekong", "a hot spring source", "no water source") and what a
page that speaks of one says about it ("the source has a small shrine"), the operator's office, a named operator, "the
itinerary lists" (the reader holds the itinerary), "birds listed include", a thing the traveller does not get
("Meals: not provided", "Lunch: not included").

What a finding does is the setting ``cis.quality_modes.a1_source_wording``, read by the callers (``copy_guard_modes``).
"""
from __future__ import annotations

import re
from typing import Any, Iterator, Optional

# The page fields a reader sees. ``seo_keywords_used`` and other metadata are never scanned (lesson S218).
FIELDS = ("name", "subtitle", "summary", "description", "highlights", "itineraries", "mobile_card_text", "seo_title",
          "seo_meta")

_TEXT = (r"(?:text|itinerary|programme|program|notes?|sheet|page|document|description|details?|data|material|"
         r"information|listing|file)")
# "the source", "the supplied source text"; never "the water source" (the word before it is not in the list)
_SRC = rf"\b(?:the|this)\s+(?:(?:tour|original|supplied|supplier['’]s|operator['’]s)\s+)?source(?:\s+{_TEXT})?\b"
_PAPER = (r"\bthe\s+(?:fact\s+sheet|brochure|overview|tour\s+description|"
          rf"(?:supplier|operator|provider)['’]s\s+{_TEXT})\b")
_WHO = r"\bthe\s+(?:tour\s+|local\s+)?(?:supplier|operator|provider|vendor)\b(?!['’])"

# What only a text does. With the source as its subject it is always pipeline wording.
_WRITES = (r"(?:says?|said|states?|stated|describes?|described|mentions?|mentioned|specif(?:y|ies|ied)|indicates?|"
           r"indicated|calls?|called|labels?|lists?|listed|notes?|noted|names?|named|rates?|rated|grades?|graded|"
           r"suggests?|suggested|recommends?|recommended|advises?|advised|credits?|credited|adds?|added|quotes?|quoted|"
           r"stresses|stressed|compares?|compared|presents?|presented|explains?|explained|warns?|warned|highlights?|"
           r"highlighted|refers?|referred|regards?|considers?|claims?|claimed|is\s+(?:silent|unclear|vague))\b")
# What a spring or a river head does too ("the source gives the village its water", "the source has been sacred").
_GIVES = (r"(?:gives?|gave|provides?|provided|includes?|included|shows?|showed|puts?|places?|placed|offers?|offered|"
          r"contains?|contained|counts?|counted|marks?|marked|assigns?|assigned|separates?|separated|"
          r"has|had|have)\b(?!\s+(?:been|rise|life|birth|way|off|(?:the\s+|its\s+|an?\s+|\w+\s+){0,2}(?:name|river|"
          r"stream|lake|water|pool|town|village|valley|fields?|springs?(?!\s+(?:and|or|to)\s+(?:summer|fall|autumn)))"
          r"\b))")
_PAPER_SAYS = r"(?:says?|states?|describes?|mentions?|lists?|specifies|calls?|notes|gives?\s+(?:no|about|around|\d+)\b)"
_WHO_SAYS = r"(?:says?|said|states?|stated|specif(?:y|ies|ied))\b"
_ADVERB = r"(?:\s+(?:also|only|itself|simply|further|highly|here|specifically|explicitly|generally|then|even))?"
_NOT = r"(?:does|do|did)(?:\s+not|n['’]t)"

# "Distance: not stated" at the start of a text, a line or a sentence. Never "not provided": the traveller does not get
# it.
_EMPTY_FACT = (r"(?:^|(?<=\n)|(?<=[.;] ))[ \t]*[A-Z][\w /-]{2,40}:[ \t]*(?:not|none|nothing)\s+"
               r"(?:stated|specified|given|listed|mentioned)\b")
_ALWAYS = tuple(re.compile(p, re.IGNORECASE) for p in (
    rf"\b(?:according\s+to|as\s+per|per|based\s+on)\s+{_SRC}(?!\s+of\b)(?!['’])",
    rf"{_SRC}(?:\s+{_NOT})?{_ADVERB}\s+{_WRITES}",
    rf"{_SRC}['’]s\s+(?:own\s+)?(?:\w+\s+)?(?:{_TEXT}|list|words?|wording|order|figures?|term)\b",
    rf"\b(?:according\s+to|as\s+per|per|based\s+on)\s+(?:{_PAPER}|{_WHO.replace('|operator', '')})",
    rf"\baccording\s+to\s+{_WHO}\s*,",
    rf"{_PAPER}(?:\s+{_NOT})?{_ADVERB}\s+{_PAPER_SAYS}",
    rf"\b(?:described|stated|listed|named|mentioned|given)\s+(?:in|by|on)\s+{_PAPER}",
    rf"{_WHO}(?:\s+{_NOT})?{_ADVERB}\s+{_WHO_SAYS}",
    rf"\b(?:described|stated|listed|mentioned)\s+by\s+{_WHO}",
    r"\bthis\s+sheet\b",
    _EMPTY_FACT,
))
_EMPTY_FACT_CLAUSE_RE = re.compile(_EMPTY_FACT + r"(?:(?![.;](?:\s|$))[^\n])*[.;]?[ \t]*", re.IGNORECASE)
_SOURCE_GIVES_RE = re.compile(rf"{_SRC}(?:\s+{_NOT})?{_ADVERB}\s+{_GIVES}", re.IGNORECASE)
_IN_SOURCE_RE = re.compile(rf"\b(in|by|from)\s+{_SRC}(?!['’])(?!\s+(?:of|region|area|pools?|waters?|springs?|lakes?|"
                           r"river|glacier|stream|valley)\b)", re.IGNORECASE)
# The text speaks of a source that is a place: "the source of the river", "the trail climbs to the source".
_PLACE_RE = re.compile(r"\bsource\s+of\b|\b(?:to|at|near|above|below|around|towards?|reach(?:es|ing)?|visits?|beside|"
                       r"past)\s+the\s+source\b(?!['’])", re.IGNORECASE)
_WATER_RE = re.compile(r"\b(?:springs?|river|stream|glacier|lakes?|geyser|onsen|waterfall|creek|brook|water|bath\w*|"
                       r"swim\w*|dip|drink\w*|thermal)\b", re.IGNORECASE)
# Words that make "in the source" a citation, also in a sentence about water ("options in the source are a river walk").
_CITED_RE = re.compile(
    r"\b(?:described|named|mentioned|listed|noted|given|stated|suggested|recommended|recounted|dated|presented|counted|"
    r"rated|graded|quoted|highlighted|called|specified|shown|marked|known|options?|suggestions?|activit(?:y|ies)|"
    r"ideas|sights?|dishes|snacks|birds?|wildlife|fauna|address|details?)\b[^.;:!?\n]*$", re.IGNORECASE)
_SENTENCE_END_RE = re.compile(r"[.!?;](?=\s)|\n")


def without_empty_facts(line: str) -> str:
    """``line`` without its facts that have no value ("Overnight: Ostley. Distance: not stated." keeps the first); ''
    when nothing is left."""
    return _EMPTY_FACT_CLAUSE_RE.sub("", line or "").strip()


def _sentence_span(text: str, start: int, end: int) -> tuple[int, int]:
    """The sentence (or line) of ``text`` around ``start``..``end``."""
    first = 0
    for m in _SENTENCE_END_RE.finditer(text, 0, start):
        first = m.end()
    after = _SENTENCE_END_RE.search(text, end)
    last = after.end() if after else len(text)
    return first + len(text[first:last]) - len(text[first:last].lstrip()), last


def _cites_source(text: str, m: re.Match) -> bool:
    """ "in the source" cites a text when something before it is cited ("described in the source"); without such a
    word, only "in", in a sentence and a text where no source is a place."""
    first, last = _sentence_span(text, m.start(), m.end())
    if _CITED_RE.search(text[first:m.start()]):
        return True
    return m.group(1).lower() == "in" and not _WATER_RE.search(text[first:last]) and not _PLACE_RE.search(text)


def spans(text: str) -> list[tuple[int, int]]:
    """(start, end) of each piece of pipeline wording in ``text``, in order, overlaps merged."""
    if not text:
        return []
    found = [m.span() for rx in _ALWAYS for m in rx.finditer(text)]
    if not _PLACE_RE.search(text):
        found += [m.span() for m in _SOURCE_GIVES_RE.finditer(text)]
    found += [m.span() for m in _IN_SOURCE_RE.finditer(text) if _cites_source(text, m)]
    out: list[tuple[int, int]] = []
    for start, end in sorted(found):
        if out and start < out[-1][1]:
            out[-1] = (out[-1][0], max(end, out[-1][1]))
        else:
            out.append((start, end))
    return out


def _texts(value: Any) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _texts(item)
    elif isinstance(value, dict):
        for item in value.values():
            yield from _texts(item)


def sentences(value: Any) -> list[str]:
    """The distinct sentences of a field (a text, or a list of texts) that hold pipeline wording, in reading order."""
    out: list[str] = []
    for text in _texts(value):
        for start, end in spans(text):
            first, last = _sentence_span(text, start, end)
            quote = " ".join(text[first:last].split())
            if quote not in out:
                out.append(quote)
    return out


def find(page: Optional[dict]) -> list[dict]:
    """[{"field", "sentence"}] for every sentence of a page that names the text it was written from. ``page`` has the
    generated_content field names, with or without the ``aa_`` prefix."""
    page = page or {}
    return [{"field": f, "sentence": s} for f in FIELDS for key in (f, f"aa_{f}") if page.get(key)
            for s in sentences(page[key])]
