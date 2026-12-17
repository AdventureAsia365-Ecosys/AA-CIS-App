"""AA-1375 / AA-1376 / AA-1377 (S305; business owner request of 04/12/2026, tech lead approved option A of the S304
Review Queue decision) — the Review Queue's per-day view of a tour's CURRENT text: its itinerary days, the findings of
each day with exact character spans, and the structural checks a human-edited version must pass to go to Master.

Pure: no DB, no LLM, no I/O. The routes are api/routers/admin_pipeline/review_days.py; the publish gate that reads
:func:`publish_check` is services/quality/human_attest.py.

Days
----
:func:`split_days` reads the itinerary with the canonical heading regex of the S1 storage contract
(``day_parse.CANONICAL_DAY_RE``, the regex ``itinerary_utils.parse_canonical_itinerary_days`` and the A3 atomizer read),
so "Day 4-5 — Title" is one day block covering days 4 and 5. The text is cut into pieces that concatenate back to the
exact original: ``preamble`` + for each day ``heading`` + ``lead`` + ``body`` + ``trail``. A day's ``body`` is editable,
so is the title of its heading after the locked prefix ``Day N — `` (``heading_prefix``; :func:`edited_heading`: the
day number and the heading form stay as they are), and so is the ``preamble`` (:data:`PREAMBLE`): the text before the
first heading, which is the WHOLE itinerary when no canonical heading can be read (legacy or non-v2 text) or the
itinerary is empty, so such a tour can still be fixed by hand. :func:`join_days` puts edited pieces back, so an
unedited tour reassembles byte for byte.

Source fact lines
-----------------
Each day carries ``source_facts``: the spans of its fact clauses ("Meals: breakfast, lunch.", "Overnight: Velmora",
"Distance: 12 km") that state a fact of the same source day (:func:`_source_facts`). A clause is matched on its own,
wherever it sits in a line (the writer puts "Overnight: hotel. Meals: breakfast, lunch." on one line), case, spacing
and the end stop aside, "Accommodation" / "Hotel" / "Overnight" as one fact, meals by their SET. The editor marks them
as copied from the source; they are not findings.

Findings
--------
``{day, day_index, field, item, start, end, code, severity, message, part}``. ``day`` is the day number (the first day
of a ranged block), ``day_index`` the block's index in :func:`split_days`, ``start`` / ``end`` character offsets
(Python code points) inside that day's ``body`` for the itinerary (inside its ``heading`` when ``part`` is
"heading": a forbidden word or a riding phrase in a heading title), inside the field text otherwise (inside item
``item`` for the highlights list). An itinerary finding with ``day_index`` None and a span is in the ``preamble``. A
finding with no place in the text (a missing source day, an empty field) has ``start`` = ``end`` = None. ``severity``:

* ``block`` — a structural or hard-block problem; the human-attest publish refuses the version (422) until it is fixed:
  empty day, a source day missing, days out of order or repeated, a day heading that is not readable, broken markup,
  the column lengths (SEO title / meta band) and the other hard-block codes of the validator recomputed on the text
  (META_TOO_SHORT, META_INCOMPLETE_SENTENCE, BRAND_SEO_META_VIOLATION, MISSING_FIELD).
* ``confirm`` — the person publishing ticks a confirmation: elephant riding (display only, never stored; always a tick,
  the business owner's policy) and, when ``confirmable`` (the setting ``cis.content.human_attest_confirm_codes``,
  services/quality/human_attest_settings.py, resolved by the caller) lists them, forbidden words and a meal or clock
  line the source does not back (the deterministic part of the brand audit's meal check; Jev is not asked). A
  confirmable code the setting leaves out is a ``block``.
* ``warning`` — shown, never checked at publish: the sentences the source check (Jev / grounding) marked as not in the
  source on an earlier run, read from what is stored (``unsupported`` input), never asked again here. Each carries a
  ``check``: the sentence, the closest passage of the source and the reviewer's answer (AA-1428,
  services/quality/sentence_source.cards). A sentence a reviewer kept is not a finding: it is in ``kept``.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, replace
from typing import Any, Iterable, Mapping, Optional

from services.content_generation.day_parse import CANONICAL_DAY_RE, day_range
from services.quality import sentence_source, sentence_text

BLOCK, CONFIRM, WARNING = "block", "confirm", "warning"

# Finding codes of this module (the validator's codes keep their names).
EMPTY_DAY = "EMPTY_DAY"
DAY_MISSING = "DAY_MISSING"
DAY_ORDER = "DAY_ORDER"
DAY_HEADING_UNREADABLE = "DAY_HEADING_UNREADABLE"
BROKEN_MARKUP = "BROKEN_MARKUP"
ELEPHANT_RIDING = "ELEPHANT_RIDING"
MEAL_CLAIM_UNBACKED = "MEAL_CLAIM_UNBACKED"
CLOCK_TIME_UNBACKED = "CLOCK_TIME_UNBACKED"
FORBIDDEN_WORD = "FORBIDDEN_WORD"

# The fields a reviewer reads, in reading order (tour_draft.DRAFT_FIELDS minus the metadata ones).
TEXT_FIELDS = ("aa_name", "aa_subtitle", "aa_summary", "aa_description", "aa_highlights", "aa_itineraries",
               "mobile_card_text", "seo_title", "seo_meta")
# validate_node's required fields (graph.py "Required fields"), as generated_content columns.
REQUIRED_FIELDS = ("aa_name", "aa_subtitle", "aa_summary", "aa_highlights", "aa_itineraries", "seo_title", "seo_meta")
# Every code that may be a tick at publish (the bound of the publish body's confirmation list). Which of them is a tick
# and which a block is policy: ELEPHANT_RIDING is always a tick (the business owner's elephant policy keeps the tour as
# it is with a person's confirmation: never a block, never skipped); the other three follow the setting
# cis.content.human_attest_confirm_codes (:func:`_policy_severity`). The structural codes (EMPTY_DAY, DAY_MISSING,
# DAY_ORDER, DAY_HEADING_UNREADABLE, BROKEN_MARKUP, MISSING_FIELD, the SEO column codes) are invariants of the S1
# storage contract and of the page, not policy: always a block.
CONFIRM_CODES = (FORBIDDEN_WORD, ELEPHANT_RIDING, MEAL_CLAIM_UNBACKED, CLOCK_TIME_UNBACKED)
# The edit key of the preamble in :func:`join_days` (day indexes start at 0).
PREAMBLE = -1
# ``part`` of a finding inside a day heading (its offsets are inside ``Day.heading``); None everywhere else.
HEADING = "heading"

# A line that starts like a day heading ("Day 3", "Days 4-5") but is not the canonical "Day N — Title" form.
_DAYISH_LINE_RE = re.compile(r"^[ \t]*Days?\s+\d+\b[^\n]*$", re.MULTILINE | re.IGNORECASE)
# Markup: a tag, and a "<" that opens a tag which never closes.
_TAG_RE = re.compile(r"<(/?)([A-Za-z][A-Za-z0-9-]*)\b[^<>]*?(/?)>")
_UNCLOSED_TAG_RE = re.compile(r"<(/?)[A-Za-z][^<>]*(?=<|$)")
_VOID_TAGS = frozenset({"br", "hr", "img", "input", "meta", "link", "wbr", "source", "area", "col", "embed", "track"})


@dataclass(frozen=True)
class Day:
    """One canonical day block of an itinerary; ``heading + lead + body + trail`` is its exact slice of the text.
    ``prefix`` is the locked start of the heading ("Day 4-5 — "); the rest of the heading is the editable title."""
    index: int
    first: int
    last: int
    title: str
    heading: str
    lead: str
    body: str
    trail: str
    prefix: str = ""

    def view(self) -> dict:
        return {"index": self.index, "day": self.first, "last_day": self.last, "title": self.title,
                "heading": self.heading, "heading_prefix": self.prefix, "lead": self.lead, "body": self.body,
                "trail": self.trail}


def split_days(text: Optional[str]) -> tuple[str, list[Day]]:
    """(preamble, days) of an itinerary; ``join_days(preamble, days)`` is ``text`` again. No canonical heading:
    (text, [])."""
    text = text or ""
    matches = list(CANONICAL_DAY_RE.finditer(text))
    if not matches:
        return text, []
    days = []
    for i, m in enumerate(matches):
        first = int(m.group(1))
        last = day_range(first, int(m.group(2)) if m.group(2) else None)[1]
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        seg = text[m.end():end]
        stripped = seg.strip()
        if stripped:
            lead_n = len(seg) - len(seg.lstrip())
            trail_n = len(seg) - len(seg.rstrip())
            lead, body, trail = seg[:lead_n], seg[lead_n:len(seg) - trail_n], seg[len(seg) - trail_n:]
        else:
            lead, body, trail = seg, "", ""
        days.append(Day(i, first, last, m.group(3).strip(), text[m.start():m.end()], lead, body, trail,
                        text[m.start():m.start(3)]))
    return text[:matches[0].start()], days


def edited_heading(day: Day, title: Optional[str]) -> str:
    """``day``'s heading with a new title after its locked prefix ("Day 4-5 — "): one line, spacing collapsed. An empty
    title keeps the stored heading (a heading with no title would read the next line as its title)."""
    clean = " ".join((title or "").split())
    if not clean:
        return day.heading
    rest = day.heading[len(day.prefix):]
    return day.prefix + clean + rest[len(rest.rstrip()):]


def join_days(preamble: str, days: Iterable[Day], edits: Optional[Mapping[int, str]] = None,
              titles: Optional[Mapping[int, str]] = None) -> str:
    """The itinerary with ``edits`` ({day index: new body}, :data:`PREAMBLE`: new preamble) and ``titles`` ({day
    index: new title}, :func:`edited_heading`) put back. An edited piece is trimmed; a day whose stored body was empty
    gets its body on the line under the heading, keeping the blank lines that followed; an edited preamble keeps a
    blank line before the first heading (with no day it is the whole text)."""
    edits = edits or {}
    titles = titles or {}
    days = [replace(d, heading=edited_heading(d, titles[d.index])) if d.index in titles else d for d in days]
    if PREAMBLE in edits:
        new = (edits[PREAMBLE] or "").strip()
        preamble = new + ("\n\n" if new and days else "")
    out = [preamble]
    for d in days:
        if d.index not in edits:
            out.append(d.heading + d.lead + d.body + d.trail)
            continue
        new = (edits[d.index] or "").strip()
        if d.body or not new:
            out.append(d.heading + d.lead + new + d.trail)
        else:   # the stored body was empty: lead holds the whitespace up to the next heading
            out.append(d.heading + "\n" + new + (d.lead if "\n" in d.lead else ("\n\n" if d.lead else "")))
    return "".join(out)


def day_diff(before: Optional[str], after: Optional[str]) -> list[dict]:
    """[{day, before, after}] for each day block whose body or heading changed between two itineraries (keyed by the
    day number of the block; a day only on one side has None on the other); a changed heading adds
    ``heading_before`` / ``heading_after``. The audit row of a save keeps it (AA-1376)."""
    _p, b_days = split_days(before)
    _q, a_days = split_days(after)
    b = {d.first: d for d in b_days}
    a = {d.first: d for d in a_days}
    out = []
    for n in sorted(set(b) | set(a)):
        x, y = b.get(n), a.get(n)
        bb, ab = (x.body if x else None), (y.body if y else None)
        bh, ah = (x.heading if x else None), (y.heading if y else None)
        if bb != ab or (x and y and bh != ah):
            entry = {"day": n, "before": bb, "after": ab}
            if x and y and bh != ah:
                entry.update(heading_before=bh, heading_after=ah)
            out.append(entry)
    return out


# ── findings ──────────────────────────────────────────────────────────────────────────────────────


def _finding(code: str, severity: str, message: str, *, field: str, day: Optional[Day] = None,
             day_num: Optional[int] = None, item: Optional[int] = None, start: Optional[int] = None,
             end: Optional[int] = None, part: Optional[str] = None) -> dict:
    return {"day": day.first if day is not None else day_num, "day_index": day.index if day is not None else None,
            "field": field, "item": item, "start": start, "end": end, "code": code, "severity": severity,
            "message": message, "part": part}


def _word_re(word: str) -> re.Pattern:
    # forbidden_words._word_re's whole-word rule (plus a plural "s"), case-blind on the original text so the offsets
    # are the text's own (lowercasing can change the length of a non-ASCII string)
    return re.compile(r"(?<![a-z0-9])" + re.escape(word.lower()) + r"s?(?![a-z0-9])", re.IGNORECASE)


def _as_list(value: Any) -> list:
    if isinstance(value, list):
        return value
    if isinstance(value, str) and value.strip():
        import json
        try:
            parsed = json.loads(value)
        except ValueError:
            return [value]
        return parsed if isinstance(parsed, list) else [value]
    return []


def _locations(content: Mapping[str, Any], days: list[Day], preamble: str = ""):
    """(field, day, item, text) for every piece of reader text: the itinerary preamble (day None), each day body,
    each highlight, each other field."""
    for field in TEXT_FIELDS:
        if field == "aa_itineraries":
            if preamble.strip():
                yield field, None, None, preamble
            for d in days:
                yield field, d, None, d.body
            continue
        value = content.get(field)
        if field == "aa_highlights":
            for i, v in enumerate(_as_list(value)):
                yield field, None, i, str(v)
            continue
        if isinstance(value, str):
            yield field, None, None, value


def _scanned(content: Mapping[str, Any], days: list[Day], preamble: str):
    """:func:`_locations` (part None) and each day heading (part "heading", the offsets inside ``Day.heading``): a
    forbidden word or a riding phrase in a heading is found, highlighted and fixed in the heading's title."""
    for field, d, item, text in _locations(content, days, preamble):
        yield field, d, item, text, None
    for d in days:
        yield "aa_itineraries", d, None, d.heading, HEADING


def _policy_severity(code: str, confirmable: frozenset) -> str:
    """A tick when the setting lists the code (lowercase), else a block."""
    return CONFIRM if code.lower() in confirmable else BLOCK


def _forbidden_findings(content, days, preamble: str, words: list[str], confirmable: frozenset) -> list[dict]:
    """The forbidden words, and (AA-1428, while its setting is enforce) the words that name the text the page was
    written from."""
    from services.quality import copy_guard_modes as modes
    from services.quality import source_wording
    out = []
    names_source = modes.source_wording_mode() == modes.ENFORCE
    sev = _policy_severity(FORBIDDEN_WORD, confirmable)
    for field, d, item, text, part in _scanned(content, days, preamble):
        for w in words:
            for m in _word_re(w).finditer(text):
                out.append(_finding(FORBIDDEN_WORD, sev, f"Forbidden word: '{m.group(0)}'", field=field, day=d,
                                    item=item, start=m.start(), end=m.end(), part=part))
        for start, end in source_wording.spans(text) if names_source else ():
            out.append(_finding(FORBIDDEN_WORD, sev,
                                f"Names the source text: '{text[start:end]}'. State the fact itself", field=field,
                                day=d, item=item, start=start, end=end, part=part))
    return out


def _riding_findings(content, days, preamble: str, country: Optional[str]) -> list[dict]:
    from services.quality import elephant_policy, policy_reword
    out = []
    # always a tick, never a block: AA-1404 (S311 scope change) the writer rewords the passage so the tour no longer
    # offers riding (the message is the hint of cis.content.review.policy_reword_hint, its English line: the finding
    # messages are English); a person with publish rights may still confirm the text as it is
    hint = None
    for field, d, item, text, part in _scanned(content, days, preamble):
        for s, e, words in elephant_policy.riding_spans(text, country):
            hint = hint or policy_reword.hint_for("en")
            out.append(_finding(ELEPHANT_RIDING, CONFIRM, f"Elephant riding: '{words}'. {hint}",
                                field=field, day=d, item=item, start=s, end=e, part=part))
    return out


def _meal_findings(days: list[Day], itinerary: str, source: Mapping[str, Any], confirmable: frozenset) -> list[dict]:
    """The deterministic part of the brand audit's meal check (brand_audit_node.meal_time_claims_supported): a clock
    time the source does not have, and a meal claim that is not a copy of the same source day's meal line. Jev is not
    asked (it would clear some of these): the person publishing confirms them instead."""
    from services.content_generation import brand_audit_node as ba
    from services.content_generation import grounding as g
    out = []
    clock_sev = _policy_severity(CLOCK_TIME_UNBACKED, confirmable)
    meal_sev = _policy_severity(MEAL_CLAIM_UNBACKED, confirmable)
    src_clocks = {ba._norm_clock(m.group(0)) for m in ba.ITIN_CLOCK_TIME.finditer(g.source_text(dict(source)))}
    blocks = ba.source_day_meal_blocks(dict(source), itinerary) if days else {}
    for d in days:
        for m in ba.ITIN_CLOCK_TIME.finditer(d.body):
            if ba._norm_clock(m.group(0)) not in src_clocks:
                out.append(_finding(CLOCK_TIME_UNBACKED, clock_sev, f"Clock time '{m.group(0)}' is not in the source",
                                    field="aa_itineraries", day=d, start=m.start(), end=m.end()))
        pos = 0
        for line in d.body.splitlines(keepends=True):
            for c in g._SENT_SPLIT_RE.split(line):
                s = c.strip()
                if s and ba.ITIN_MEAL_INVENTED.search(s) and not ba.source_backed_meal_line(s, blocks.get(d.first)):
                    at = d.body.find(s, pos)
                    out.append(_finding(MEAL_CLAIM_UNBACKED, meal_sev,
                                        "Meal line the source day does not state", field="aa_itineraries", day=d,
                                        start=at if at >= 0 else None, end=at + len(s) if at >= 0 else None))
            pos += len(line)
    return out


def _markup_findings(content, days, preamble: str) -> list[dict]:
    out = []
    for field, d, item, text in _locations(content, days, preamble):
        if "<" not in text:
            continue
        stack: list[tuple[str, int, int]] = []
        for m in _TAG_RE.finditer(text):
            closing, name, selfclose = m.group(1), m.group(2).lower(), m.group(3)
            if name in _VOID_TAGS or selfclose:
                continue
            if not closing:
                stack.append((name, m.start(), m.end()))
            elif stack and stack[-1][0] == name:
                stack.pop()
            else:
                out.append(_finding(BROKEN_MARKUP, BLOCK, f"Closing tag </{name}> has no opening tag", field=field,
                                    day=d, item=item, start=m.start(), end=m.end()))
        for name, s, e in stack:
            out.append(_finding(BROKEN_MARKUP, BLOCK, f"Tag <{name}> is never closed", field=field, day=d,
                                item=item, start=s, end=e))
        for m in _UNCLOSED_TAG_RE.finditer(text):
            out.append(_finding(BROKEN_MARKUP, BLOCK, "A tag is not closed with '>'", field=field, day=d, item=item,
                                start=m.start(), end=m.end()))
    return out


def _no_heading_findings(itinerary: str) -> list[dict]:
    """An itinerary with text but no canonical heading: each line that looks like a heading, marked in the
    whole-itinerary editor (the preamble), or one finding without a place when no line does."""
    out = [_finding(DAY_HEADING_UNREADABLE, BLOCK,
                    "This line looks like a day heading but cannot be read as one (write 'Day N — Title' on its own "
                    "line)", field="aa_itineraries", start=m.start(), end=m.end())
           for m in _DAYISH_LINE_RE.finditer(itinerary)]
    return out or [_finding(DAY_HEADING_UNREADABLE, BLOCK,
                            "No day heading can be read: each day starts with a line like 'Day 1 — Title'",
                            field="aa_itineraries")]


def _structure_findings(preamble: str, days: list[Day], itinerary: str, source: Mapping[str, Any]) -> list[dict]:
    from services.content_generation.graph import itinerary_day_gap
    if itinerary.strip() and not days:
        return _no_heading_findings(itinerary)
    out = []
    previous_last = 0
    for d in days:
        if not d.body.strip():
            out.append(_finding(EMPTY_DAY, BLOCK, f"Day {d.first} has no text", field="aa_itineraries", day=d))
        if d.first <= previous_last:
            out.append(_finding(DAY_ORDER, BLOCK,
                                f"Day {d.first} comes after day {previous_last}: days are out of order or repeated",
                                field="aa_itineraries", day=d))
        previous_last = max(previous_last, d.last)
        for m in _DAYISH_LINE_RE.finditer(d.body):
            out.append(_finding(DAY_HEADING_UNREADABLE, BLOCK,
                                "This line looks like a day heading but cannot be read as one (write 'Day N — Title' "
                                "on its own line, or reword the line)", field="aa_itineraries", day=d,
                                start=m.start(), end=m.end()))
    for m in _DAYISH_LINE_RE.finditer(preamble):
        out.append(_finding(DAY_HEADING_UNREADABLE, BLOCK, "A day heading before the first day cannot be read",
                            field="aa_itineraries", start=m.start(), end=m.end()))
    gap = itinerary_day_gap({"itineraries": source.get("itineraries"), "duration": source.get("duration")},
                            itinerary)
    if gap is not None:
        n_source = len(gap.get("source_days") or gap["source_day_words"])
        for n in gap["missing"]:
            out.append(_finding(DAY_MISSING, BLOCK, f"Day {n} of the source is missing ({n_source} source days)",
                                field="aa_itineraries", day_num=n))
        for d in gap["denied"]:
            out.append(_finding(DAY_MISSING, BLOCK, f"Day {d['day']} says the source has no details "
                                f"(\"{d['quote']}\"), but the source describes that day",
                                field="aa_itineraries",
                                day=next(x for x in days if x.first <= d["day"] <= x.last)))
    return out


def _field_findings(content: Mapping[str, Any]) -> list[dict]:
    """The validator's hard-block field codes, re-measured on the text (the conditions of
    admin_pipeline._shared._derive_field_failures, without needing a stored code first)."""
    from services.content_generation.seo_meta_utils import (
        SEO_META_FORBIDDEN, SEO_META_MAX, SEO_META_MIN, SEO_TITLE_MAX, meta_complete_sentence,
    )
    out = []
    for f in REQUIRED_FIELDS:
        value = content.get(f)
        empty = not _as_list(value) if f == "aa_highlights" else not (value or "").strip()
        if empty:
            out.append(_finding("MISSING_FIELD", BLOCK, "This field is empty", field=f))
    title = content.get("seo_title") or ""
    meta = content.get("seo_meta") or ""
    if len(title) > SEO_TITLE_MAX:
        out.append(_finding("SEO_TITLE_TOO_LONG", BLOCK,
                            f"SEO title is {len(title)} characters (at most {SEO_TITLE_MAX})",
                            field="seo_title", start=SEO_TITLE_MAX, end=len(title)))
    if len(meta) > SEO_META_MAX:
        out.append(_finding("SEO_META_TOO_LONG", BLOCK, f"SEO meta is {len(meta)} characters (at most {SEO_META_MAX})",
                            field="seo_meta", start=SEO_META_MAX, end=len(meta)))
    if meta.strip() and len(meta) < SEO_META_MIN:
        out.append(_finding("META_TOO_SHORT", BLOCK, f"SEO meta is {len(meta)} characters (at least {SEO_META_MIN})",
                            field="seo_meta"))
    if meta.strip() and not meta_complete_sentence(meta):
        out.append(_finding("META_INCOMPLETE_SENTENCE", BLOCK, "SEO meta does not end in a complete sentence",
                            field="seo_meta"))
    norm = meta.lower().replace("-", " ")
    for term in SEO_META_FORBIDDEN:
        at = norm.find(term)
        if at >= 0:
            out.append(_finding("BRAND_SEO_META_VIOLATION", BLOCK, f"SEO meta has an off-brand word: '{term}'",
                                field="seo_meta", start=at, end=at + len(term)))
    return out


def _locate_sentence(content, days: list[Day], u: Mapping[str, Any]) -> Optional[dict]:
    """The place of a stored source-check sentence in the current text, or None when it is no longer there (the
    reviewer already rewrote it). The place is the WHOLE sentence: the checked piece can stop at "St.". The same words can
    also be part of a longer sentence or highlight, which nobody doubted: where they stand on their own comes first."""
    sentence = (u.get("sentence") or "").strip()
    field = u.get("field") or ""
    col = field if field.startswith("aa_") else f"aa_{field}"
    if col == "aa_itineraries":
        wanted = u.get("day")
        texts = [(wanted is not None and not d.first <= int(wanted) <= d.last, d.body, {"day": d}) for d in days]
    else:
        texts = [(item is not None and text.strip() != sentence, text, {"item": item})      # a highlight is one unit
                 for f, _d, item, text in _locations(content, days) if f == col]
    best = None
    for n, (other, text, place) in enumerate(texts):
        found, own = sentence_text.places(text, sentence)
        if found and (best is None or (not own, other, n) < best[0]):
            best = (not own, other, n), text, found[0], place
    if best is None:
        return None
    _rank, text, at, place = best
    start, end = sentence_text.whole(text, at, at + len(sentence))
    return {**_finding(u.get("code") or "UNSUPPORTED_CLAIM", WARNING,
                       u.get("message") or "The source does not support this sentence", field=col, start=start, end=end,
                       **place), "check": {"sentence": text[start:end]}}


# A fact clause of a day ("Overnight: Velmora lodge", "Meals: breakfast, lunch.") anywhere in a line: the writer puts
# several on one line ("Overnight: hotel. Meals: breakfast, lunch.") or after the day's prose, and a source puts its
# label after its prose too. The labels of the S1 fact-line reader (s1_writer_v2._FACT_LINE_RE), each mapped to the
# fact it states: "Accommodation", "Hotel", "Lodge" and "Overnight" state the same fact (where the night is spent).
_FACT_KIND = {"meal": "meals", "meals": "meals", "overnight": "stay", "accommodation": "stay", "hotel": "stay",
              "lodge": "stay", "distance": "distance", "driving": "drive", "drive": "drive", "walking": "walk",
              "walk": "walk", "trekking": "trek", "trek": "trek", "hiking": "trek", "cycling": "ride",
              "biking": "ride", "ride": "ride", "altitude": "altitude", "elevation": "altitude", "ascent": "ascent",
              "descent": "descent", "level": "grade", "grade": "grade"}
_FACT_LABEL = (r"(?<![\w-])(?P<label>" + "|".join(sorted(_FACT_KIND, key=len, reverse=True)) + r")"
               r"(?:\s+(?:time|distance|included|provided|duration|level|grade|gain))?\s*:[ \t]*")
_FACT_LABEL_RE = re.compile(_FACT_LABEL, re.IGNORECASE)
# the end of a clause's value: a sentence stop (a "." not inside a number such as "12.5 km") or ";". A stop is not
# the end when the value goes on in lower case or with a number ("approx. 6 hours", "ca. 40 km", "3 hrs. by car"), or
# after an abbreviation that always starts a longer value ("St. Regis lodge", "Mt. Kelvar hut"): read as an end, the
# clause value is only the word before the stop and a value that differs from the source would be marked as copied.
_CLAUSE_END_RE = re.compile(r"\.(?!\d)|;")
_VALUE_GOES_ON_RE = re.compile(r"\s+[a-z0-9(]")
_LEADING_ABBREVIATIONS = frozenset({"approx", "appr", "ca", "circa", "est", "st", "ste", "mt", "mts", "ft", "pt",
                                    "mr", "mrs", "ms", "dr", "no", "nr", "vs"})
_WORD_BEFORE_RE = re.compile(r"([A-Za-z]+)$")
_LEADING_WORDS_RE = re.compile(r"^(?:(?:at|in|the)\s+)+")


def _clause_stop(line: str, start: int, limit: int) -> Optional[re.Match]:
    """The stop that ends the clause value starting at ``start`` (None: the value runs to ``limit``); a "." that an
    abbreviation or a lower-case / numeric continuation follows is skipped."""
    for stop in _CLAUSE_END_RE.finditer(line, start, limit):
        if stop.group() == ";":
            return stop
        after = line[stop.end():limit]
        if _VALUE_GOES_ON_RE.match(after):
            continue
        word = _WORD_BEFORE_RE.search(line, start, stop.start())
        if word and word.group(1).lower() in _LEADING_ABBREVIATIONS and after.strip():
            continue
        return stop
    return None


def fact_clauses(line: str) -> list[tuple[int, int, str, str]]:
    """(start, end, fact kind, value) of each "Label: value" clause of one line; ``line[start:end]`` is the clause with
    its stop ("Overnight: hotel."), a clause ends at its sentence stop, at the next label or at the end of the line."""
    labels = list(_FACT_LABEL_RE.finditer(line))
    out = []
    for i, m in enumerate(labels):
        limit = labels[i + 1].start() if i + 1 < len(labels) else len(line)
        stop = _clause_stop(line, m.end(), limit)
        value_end = stop.start() if stop else limit
        value = line[m.end():value_end].strip()
        if not value:
            continue
        end = stop.end() if stop else m.end() + len(line[m.end():value_end].rstrip())
        out.append((m.start(), end, _FACT_KIND[m.group("label").lower()], value))
    return out


def _fact_value(kind: str, value: str):
    """The comparable form of a clause value: the meal SET for meals (None when it cannot be read as a plain list),
    else the words, case and spacing aside, without a leading "at" / "in" / "the"."""
    from services.content_generation import brand_audit_node as ba
    if kind == "meals":
        if not ba._is_bare_meal_list(value):
            return None
        meals = ba.page_meal_set(value)
        return frozenset(meals) if meals else None
    words = " ".join(re.sub(r"[,;]+", " ", value.lower()).split()).strip(" .")
    return _LEADING_WORDS_RE.sub("", words) or None


def _stated_facts(texts: list[str]) -> set:
    """{(fact kind, comparable value)} the source day texts covering one day block state: each "Label: value" clause
    and the meal set of each day's meal list (and, for a ranged block, the union of its days' meals)."""
    from services.content_generation import brand_audit_node as ba
    meal_sets = [ba._source_day_meals(t) for t in texts]
    known = {frozenset(m) for m in meal_sets if m}
    if len(meal_sets) > 1 and any(meal_sets):
        known.add(frozenset(set().union(*meal_sets)))    # a ranged day may sum its source days' meals
    stated = {("meals", m) for m in known}
    for t in texts:
        for line in t.splitlines():
            for _s, _e, kind, value in fact_clauses(line):
                v = _fact_value(kind, value)
                if kind != "meals" and v is not None:
                    stated.add((kind, v))
    return stated


def _source_facts(days: list[Day], source: Mapping[str, Any], itinerary: str) -> dict[int, list[dict]]:
    """{day index: [{start, end}]} of the fact clauses of a day body that state a fact of a covering source day: a
    "Label: value" clause (several may share a line) whose value is the source day's value for the same fact (case,
    spacing and the end stop aside; "Accommodation" / "Overnight" alike) or, for meals, the same meal SET as the source
    day's meal list (``brand_audit_node._source_day_meals``: "Meals: breakfast, lunch." = "Meals: Breakfast, Lunch" =
    "(B, L)"). The span is the clause itself, not its whole line."""
    from services.content_generation import brand_audit_node as ba

    blocks = ba.source_day_meal_blocks(dict(source), itinerary) if days else {}
    out: dict[int, list[dict]] = {}
    for d in days:
        texts = [blocks[n] for n in range(d.first, d.last + 1) if blocks.get(n)]
        if not texts:
            continue
        stated = _stated_facts(texts)
        pos = 0
        for line in d.body.splitlines(keepends=True):
            for s, e, kind, value in fact_clauses(line):
                if (kind, _fact_value(kind, value)) in stated:
                    out.setdefault(d.index, []).append({"start": pos + s, "end": pos + e})
            pos += len(line)
    return out


def findings(content: Mapping[str, Any], *, source: Mapping[str, Any], confirmable: Iterable[str],
             forbidden_words: Iterable[str] = (), country: Optional[str] = None,
             unsupported: Iterable[Mapping[str, Any]] = ()) -> dict:
    """The per-day view of ``content`` (generated_content columns) against its raw ``source`` (grounding.tour_from_row
    shape). ``confirmable``: the lowercase codes a tick may clear (the setting cis.content.human_attest_confirm_codes,
    resolved by the caller; a confirmable code left out is a block); ``forbidden_words``: the AA list and the brand's
    own; ``unsupported``: the stored source-check sentences ({field, day, sentence, code, message} and the answer keys
    of sentence_answers.doubtful). Returns {preamble, days: [view + counts + source_facts], findings, kept, counts}."""
    itinerary = content.get("aa_itineraries") or ""
    if not isinstance(itinerary, str):
        itinerary = str(itinerary)
    preamble, days = split_days(itinerary)
    words = list(dict.fromkeys(w.lower().strip() for w in forbidden_words if w and w.strip()))
    allowed = frozenset(str(c).lower() for c in (confirmable or ()))
    out: list[dict] = []
    out += _structure_findings(preamble, days, itinerary, source)
    out += _field_findings(content)
    out += _markup_findings(content, days, preamble)
    out += _forbidden_findings(content, days, preamble, words, allowed)
    out += _riding_findings(content, days, preamble, country or source.get("country"))
    out += _meal_findings(days, itinerary, source, allowed)
    located = [(f, u) for u in unsupported if (f := _locate_sentence(content, days, u)) is not None]
    doubtful, kept = sentence_source.cards(located, source, [f for f in out if f["code"] == ELEPHANT_RIDING])
    out += doubtful
    counts: dict[int, int] = {}
    for f in out:
        if f["day_index"] is not None:
            counts[f["day_index"]] = counts.get(f["day_index"], 0) + 1
    facts = _source_facts(days, source, itinerary)
    return {
        "preamble": preamble,
        "days": [{**d.view(), "findings": counts.get(d.index, 0), "source_facts": facts.get(d.index, [])}
                 for d in days],
        "findings": out,
        "kept": kept,
        "counts": {s: sum(1 for f in out if f["severity"] == s) for s in (BLOCK, CONFIRM, WARNING)},
    }


def publish_check(content: Mapping[str, Any], *, source: Mapping[str, Any], confirmable: Iterable[str],
                  forbidden_words: Iterable[str] = (), country: Optional[str] = None,
                  confirmed: Iterable[str] = ()) -> dict:
    """The structural gate of a human-edited version: {"blockers": [block findings], "unconfirmed": [confirm findings
    whose code is not in ``confirmed``], "confirm_codes": the codes present}. Publishable when both lists are empty.
    ``confirmable`` as in :func:`findings`. No source-check sentence is read: Jev is not asked at publish."""
    view = findings(content, source=source, confirmable=confirmable, forbidden_words=forbidden_words,
                    country=country)
    ok = set(confirmed or ())
    blockers = [f for f in view["findings"] if f["severity"] == BLOCK]
    confirm = [f for f in view["findings"] if f["severity"] == CONFIRM]
    return {"blockers": blockers, "unconfirmed": [f for f in confirm if f["code"] not in ok],
            "confirm_codes": sorted({f["code"] for f in confirm})}
