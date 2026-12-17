"""AA-1428 — "Remove this sentence" on the Review Queue, by code only: what a cut takes out, what it leaves behind, and
where else the same sentence, figure or name stands. Pure: no model call, no database, nothing is written. The page
shows the plan as before / after; the person ticks, and the existing draft save stores the result.

What is cut
-----------
The whole sentence around the checked words (``sentence_text.whole``): the checker stops at "St. Mary", and cutting its
piece would leave "The church of St.". A paragraph of one sentence goes with the blank line it leaves. No list knows
every title, so what is left in front of a cut and ends in a short word with a stop is shown as a possible half sentence
(``half``), unless the page or the source has that word without the stop ("Hue"). So is a sentence that keeps one mark
of a pair of quotes or brackets.

What is never cut (``problem``)
-------------------------------
``policy`` elephant riding (its own finding answers it), ``fact_line`` ("Meals: ...", "Overnight: ..."), ``title`` (a
name or a heading is edited, not cut), ``only_sentence`` (the field would be empty), ``day_prose`` (the day would keep
no text), ``highlights_min``, ``seo_meta`` (too short, or no longer a sentence). Each is read on the page with every
other ticked cut already in it, so two cuts that are fine alone cannot empty a day together.

What needs a second look (``sensitive``)
----------------------------------------
Permit, visa, insurance, age, health, safety, "not included", "not allowed", fee and cancellation text: the page asks
twice, and such a sentence elsewhere is never ticked beforehand. This reads words, so an unusual wording can still be
missed: a copy with a "not", "only", "must" or "minimum" in it is not ticked beforehand either (``_CONDITION_RE``).

Other places
------------
``same``: the same sentence (spacing and case aside), ticked. ``fact``: the same figure with the same noun ("12 km" is
not "12 rooms", "14 stone bridges" is "14 bridges"), the same year, or the same name; never ticked, the same year can be
another fact. A figure counts also when the source has it: the usual doubtful sentence has nothing the source lacks. A
name the source has (a town) can stand in every day, so its places are not listed; ``known`` names it, and the page says
so. This finds words, not meaning: "130 years old" is not found from "built in 1893", so the page always asks the person
to read the other fields too, and never says that every place was found.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Iterable, Mapping, Optional

from services.content_generation import copy_repair, grounding
from services.content_generation.seo_meta_utils import SEO_META_MIN, meta_complete_sentence
from services.quality import elephant_policy, repair_contract, review_days, sentence_text

TARGET, SAME, FACT = "target", "same", "fact"
HEADING = review_days.HEADING
TITLES = frozenset({"aa_name", "seo_title"})
LIST_FIELD, ITINERARY = "aa_highlights", "aa_itineraries"

# Words that make a sentence a condition of the trip, not a description. A wide net on purpose: a match costs one more
# click, a miss removes a condition in one. Numbers are read with what they count ("under 10 minutes" is no age limit).
_N = (r"(?:\d{1,2}|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|"
      r"seventeen|eighteen|twenty(?:-one)?|sixty(?:-five)?|seventy(?:-five)?|eighty)\b")
_NOT = r"(?:\b(?:not|never|cannot)|n['’]t)\s+(?:\w+\s+){0,2}"
_CHILD = r"\b(?:child(?:ren)?|kids?|infants?|minors?|toddlers?|bab(?:y|ies)|teenagers?)\b"
_LEAST = r"\b(?:min(?:imum)?|max(?:imum)?)\b"
_LIMIT = (rf"(?:at\s+least|over|under|above|below|from|up\s+to|minimum|between\s+{_N}\s+and|"
          rf"(?:older|younger|more|less)\s+than)\s+{_N}")
_WHO = (r"\b(?:child(?:ren)?|kids?|infants?|minors?|teen\w*|adults?|travell?ers?|guests?|visitors?|participants?|"
        r"riders?|hikers?|trekkers?|passengers?|persons?|people|anyone|everyone|those|you)\b")
_NO_AGE = (r"(?!\s*[-–]?\s*(?:%|°|k?m|kms|km/h|kilomet\w+|met(?:er|re)s?|miles?|f(?:oo|ee)?t|steps?|stairs?|hours?|"
           r"hrs?|min(?:ute)?s?|days?|nights?|weeks?|months?|kgs?|kilos?|degrees?|percent|countries|nations|species|"
           r"rooms?|tables?|villages?|temples?|boats?|islands?|people|guests|travell?ers|others)(?!\w))")
_AGE = (
    rf"\bage\s+limits?\b|(?<!stone )(?<!iron )(?<!bronze )\bage[ds]?\s+(?:\w+\s+){{0,3}}{_N}|"
    rf"\b{_LIMIT}\s+years?\s+(?:old|of\s+age)\b|\bunder\s+{_N}\s+years?\b|"
    rf"{_WHO}[^.!?]{{0,40}}?\b{_LIMIT}{_NO_AGE}|{_WHO}\s+must\s+be\s+{_N}{_NO_AGE}|"
    rf"\b{_N}(?:\s+years?(?:\s+(?:old|of\s+age))?)?\s+(?:or|and)\s+"
    r"(?:over|older|above|up|upwards|under|younger|below)\b|"
    rf"{_LEAST}\.?\s+(?:\w+\s+){{0,2}}(?:age|weight|height)\b|"
    rf"\b(?:age|weight|height)\s*[:(–-]?\s*(?:\w+\s+){{0,2}}{_LEAST}|"
    rf"{_CHILD}[^.!?]{{0,40}}?(?:\b(?:not|never|cannot)\b|n['’]t\b)|"
    rf"(?:\b(?:not|never)\b|n['’]t\b)[^.!?]{{0,40}}?{_CHILD}|"
    r"\b(?:height|weight)\s+limits?\b|\b(?:under|over)[-–\s]\d{1,2}['’]?s\b|\b\d{1,2}[-\s]year[-\s]olds\b|"
    r"\badults?[-\s]only\b|\bno\s+(?:children|kids|infants|minors)\b|"
    r"\baccompanied\s+by\s+(?:an?\s+)?(?:adult|parent|guardian)")
_BODY = (
    r"\bhealth\b|\bmedic(?:al|ation)\w*|\bpregnan\w+|\ballerg\w+|\bvaccin\w+|\bfitness\b|"
    r"\b(?:must|should|need\s+to)\s+be\s+(?:\w+\s+){0,2}fit\b|\bphysically\s+fit\b|\baltitude\s+sickness\b|"
    r"\bacclimati\w+|\bdoctors?\b|\basthma\w*|\bdiabet\w+|\bepilep\w+|\bvertigo\b|\bmobility\b|\bwheelchairs?\b|"
    r"\bdisabilit\w+|\binjur\w+|\billness\w*|\bunsuitable\b|"
    r"\b(?:heart|back|knee|joint|lung|breathing|respiratory|pre-?existing)\s+"
    r"(?:conditions?|problems?|issues?|disease|trouble|pain)\b|"
    rf"{_NOT}(?:suitable|recommended|advis(?:ed|able)|appropriate)\b")

SENSITIVE = {
    "permit": r"\bpermits?\b|\bpermission\b|\bvisas?\b|\bpassports?\b|\blicen[cs]es?\b",
    "insurance": r"\b(?:un)?insur\w+",
    "health": f"{_AGE}|{_BODY}",
    "safety": r"\bsafe(?:ty|ly)?\b|\bunsafe\b|\bdanger\w*|\bhazard\w*|\brisks?\b|\bwarning\b|\bcaution\b|"
              r"\b(?:able|how)\s+to\s+swim\b|\b(?:must|cannot|can['’]t)\s+swim\b|\bswimmers?\b|"
              r"\bswimming\s+(?:ability|skills?)\b|"
              r"\bemergenc\w+|\bslippery\b|\bhelmets?\b|\bharness\w*|\bseat\s?belts?\b|\blife\s?(?:jackets?|vests?)\b",
    "not_included": rf"{_NOT}(?:included?|includes|cover(?:ed|s)?|provided?|provides|supplied)\b|"
                    rf"{_NOT}(?:part\s+of|in)\s+(?:the|your|this)\s+(?:\w+\s+)?(?:price|package|rate|cost)\b|"
                    rf"{_NOT}part\s+of\s+(?:the|your|this|our)\s+(?:\w+\s+)?"
                    r"(?:tours?|trips?|program(?:me)?|itinerary)\b|"
                    r"\b(?:is|are)\s+(?:an?\s+)?extra\b"
                    r"(?![-\s]+(?:large|big|long|wide|soft|special|quiet|careful|comfortable))|"
                    r"\b(?:pay|buy|cover|bring|arrange|book|purchase)(?:s|ing)?\s+(?:for\s+)?"
                    r"(?:your|their|his|her)\s+own\b|"
                    r"\bexclud\w+|\bown\s+(?:cost|expense|account)\b|\bno\s+(?:meals?|breakfast|lunch|dinner|drinks)\b|"
                    r"\b(?:breakfast|lunch|dinner|meals?|drinks)\s+(?:is|are)\s+on\s+your\s+own\b|"
                    r"\bpay(?:s|ing)?\s+for\b|\bpayable\b|"
                    r"\b(?:pay(?:s|ing)?|paid)\s+(?:\w+\s+){0,3}(?:locally|directly|separately|extra|in\s+cash|"
                    r"on\s+(?:site|arrival|board|the\s+(?:spot|day)))\b|"
                    r"\bself[-\s]?(?:paid|pay|funded|financed)\b|"
                    r"\bsettl(?:e[sd]?|ing)\s+(?:the\s+|their\s+|your\s+)?(?:bill|account|balance|payment|costs?)\b"
                    r"[^.!?]{0,60}?\b(?:themselves|yourself|yourselves|himself|herself|directly|separately)\b",
    "rule": rf"{_NOT}(?:allowed|permitted|accepted|admitted)\b|\bprohibited\b|"
            r"\bforbidden\b(?!\s+(?:purple\s+)?(?:city|palace))",
    "fee": r"\bfees?\b|\bsurcharges?\b|\bsupplements?\b|\bdeposits?\b|"
           r"\b(?:extra|additional)\s+(?:cost|charge|payment)s?\b|\bcosts?\s+extra\b|\bgratuit(?:y|ies)\b|"
           r"\b(?:pay(?:s|ing)?|paid)\s+(?:half|full|the)\s+(?:price|fare|rate)\b",
    "cancellation": r"\bcancel\w*|\b(?:non)?refund\w*|\bno[- ]shows?\b|\brebook\w*|\breschedul\w+|"
                    r"\bdays?['’]?\s+notice\b",
}
_SENSITIVE_RE = {code: re.compile(p, re.IGNORECASE) for code, p in SENSITIVE.items()}
# A copy with one of these may be a condition in words no list above has: the person ticks it, the plan does not.
_CONDITION_RE = re.compile(r"\b(?:not?|never|none|nor|cannot|without|unless|except|only|must|required?|minimum|maximum|"
                           r"at\s+(?:least|most))\b|n['’]t\b", re.IGNORECASE)

# Numbers in words: "fifteen", "twenty-five", "a hundred and twenty", "two thousand". "One" alone is no number here.
_ONES_WORDS = "one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen " \
               "seventeen eighteen nineteen".split()
_TENS_WORDS = "twenty thirty forty fifty sixty seventy eighty ninety".split()
_WORD_VALUE = {"a": 1, "an": 1, **{w: n for n, w in enumerate(_ONES_WORDS, start=1)},
               **{w: 10 * n for n, w in enumerate(_TENS_WORDS, start=2)}}
_SMALL = rf"(?:(?:{'|'.join(_TENS_WORDS)})(?:[-\s](?:{'|'.join(_ONES_WORDS[:9])}))?|{'|'.join(_ONES_WORDS[1:])})"
_HUNDREDS = rf"(?:an?|one|{_SMALL})\s+hundred(?:\s+(?:and\s+)?(?:one|{_SMALL}))?"
_THOUSANDS = rf"(?:an?|one|{_HUNDREDS}|{_SMALL})\s+thousand(?:\s+(?:and\s+)?(?:{_HUNDREDS}|one|{_SMALL}))?"
_NUMBER_WORD_RE = re.compile(rf"\b(?:{_THOUSANDS}|{_HUNDREDS}|{_SMALL})\b", re.IGNORECASE)
_FIGURE_RE = re.compile(r"(?<![\w.,:/])(\d{1,2}:\d{2}|\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)(?![:/]\d)")
_COUNTED_RE = re.compile(r"\s*[-–]?\s*([A-Za-zÀ-ỹ°%]+)")
COUNTED_WORDS = 3       # technical-constant: "14 old stone bridges", how far behind a number its noun is looked for
_ALONE_RE = re.compile(r"^(?:1\d{3}|20\d{2}|\d{1,2}:\d{2})$")       # a year, a time of day: no noun needed
_UNITS = {"kilometre": "km", "kilometer": "km", "metre": "m", "meter": "m", "hr": "hour", "h": "hour", "min": "minute",
          "mile": "mile", "mi": "mile", "foot": "ft", "feet": "ft"}
_NOT_A_NOUN = frozenset("and or to of in on at the a an by from with for is are was were it as".split())
_HALF_RE = re.compile(r"(?:^|\s)([A-Z][a-z]{1,4})\.$")       # "The house of Gen.", also "We walk in Hue."
_LEAD_RE = re.compile(r"[ \t\-•*]*(?:\(?\d{1,2}[.)][ \t]*)?")      # a bullet or a list number: no text of its own
_PAIRS = {"“": "”", "‘": "’", "(": ")", "[": "]"}
_BLANK_LINE_END_RE = re.compile(r"(?:^|\n)[ \t\r]*\n[ \t\r]*$")


class SentenceGone(LookupError):
    """The sentence is not in the text any more."""


@dataclass(frozen=True)
class Slot:
    """One text box of the review page: a field, one highlight, the text before day 1, a day's title or its text."""
    field: str
    text: str
    day_index: Optional[int] = None
    day: Optional[int] = None
    item: Optional[int] = None
    part: Optional[str] = None

    @property
    def key(self) -> str:
        return ":".join("" if v is None else str(v) for v in (self.field, self.day_index, self.item, self.part))

    @property
    def is_title(self) -> bool:
        return self.part == HEADING or self.field in TITLES

    def place(self) -> dict:
        return {"field": self.field, "day_index": self.day_index, "day": self.day, "item": self.item, "part": self.part}


@dataclass(frozen=True)
class Hit:
    slot: Slot
    start: int
    end: int
    match: str
    shared: tuple[str, ...] = ()

    @property
    def id(self) -> str:
        return f"{self.slot.key}:{self.start}"

    @property
    def text(self) -> str:
        return self.slot.text[self.start:self.end]


# ── the page ────────────────────────────────────────────────────────────────────────────────────────────────────


def slots_of(fields: Mapping[str, Any]) -> list[Slot]:
    """The text boxes of a page in reading order."""
    out: list[Slot] = []
    for name in review_days.TEXT_FIELDS:
        value = fields.get(name)
        if name == LIST_FIELD:
            out += [Slot(name, str(v), item=i) for i, v in enumerate(review_days._as_list(value))]
        elif name == ITINERARY:
            preamble, days = review_days.split_days(value if isinstance(value, str) else "")
            if preamble.strip():
                out.append(Slot(name, preamble.strip()))
            for d in days:
                out += [Slot(name, d.title, d.index, d.first, part=HEADING), Slot(name, d.body, d.index, d.first)]
        elif isinstance(value, str) and value:
            out.append(Slot(name, value))
    return out


def cut(text: str, start: int, end: int) -> tuple[str, int]:
    """(``text`` without ``start``..``end``, where the cut was). A line with nothing else goes whole, with its
    bullet or number and the blank line it would leave; inside a line one space stays between the neighbours."""
    head, tail = text[:start], text[end:]
    line = head[head.rfind("\n") + 1:]
    if _LEAD_RE.fullmatch(line) and not tail.split("\n", 1)[0].strip():
        head, tail = head[:len(head) - len(line)], tail.partition("\n")[2]
        if not head or _BLANK_LINE_END_RE.search(head):
            tail = tail.lstrip("\r\n")
        if not tail.strip():
            head, tail = head.rstrip(), ""
        return head + tail, len(head)
    head, tail = head.rstrip(" \t"), tail.lstrip(" \t")
    join = " " if head and tail and not head.endswith("\n") and tail[0] not in "\r\n" else ""
    return head + join + tail, len(head + join)


def _cut_all(text: str, spans: Iterable[tuple[int, int]]) -> tuple[str, list[int]]:
    """Every span cut, last first, so the offsets of the earlier ones hold: (text, where each cut was, in order)."""
    places: list[int] = []
    for start, end in sorted(spans, reverse=True):
        before = len(text)
        text, at = cut(text, start, end)
        places = [at] + [p - (before - len(text)) for p in places]
    return text, places


def _touches(spans: Iterable[tuple], start: int, end: int) -> bool:
    return any(s[0] < end and start < s[1] for s in spans)


def _on_fact_line(text: str, start: int, end: int) -> bool:
    at = text.rfind("\n", 0, start) + 1
    stop = text.find("\n", end)
    line = text[at:len(text) if stop < 0 else stop]
    return grounding._is_fact_line(line) or _touches(
        [(at + s, at + e) for s, e, _kind, _value in review_days.fact_clauses(line)], start, end)


def _prose(text: str) -> int:
    return sum(grounding._day_prose_sentences(text).values())


def _left_problem(slot: Slot, after: str, highlights: int, has_days: bool) -> Optional[str]:
    """Why the slot may not be left as ``after`` (``highlights``: how many the list would keep)."""
    empty = not re.search(r"[^\W\d_]", after)
    if slot.field == LIST_FIELD:
        return "highlights_min" if highlights < copy_repair.HIGHLIGHTS_MIN else None
    if slot.day_index is not None:
        return "day_prose" if _prose(slot.text) and not _prose(after) else None
    if empty and not (slot.field == ITINERARY and has_days):     # the text before day 1 may go, a field may not
        return "only_sentence"
    if slot.field == "seo_meta" and (len(after) < SEO_META_MIN or not meta_complete_sentence(after)):
        return "seo_meta"
    return None


class Page:
    """A page while cuts are tried on it. ``accepted`` holds the cuts that stand, per text box."""

    def __init__(self, fields: Mapping[str, Any], country: Optional[str]):
        self.slots, self.country = slots_of(fields), country
        self.words = ""                      # text that tells a word from an abbreviation (``plan``: the source too)
        self.accepted: dict[str, list[Hit]] = {}
        self._has_days = any(s.day_index is not None for s in self.slots)

    def slot(self, place: Mapping[str, Any]) -> Optional[Slot]:
        want = (place.get("field"), place.get("day_index"), place.get("item"))
        return next((s for s in self.slots if s.part is None and (s.field, s.day_index, s.item) == want), None)

    def target(self, place: Mapping[str, Any], sentence: str) -> Hit:
        """The whole sentence at ``place``, where it stands on its own first (``sentence_text.places``). A highlight
        that IS the sentence wins over one that only holds its words, also when the list moved meanwhile."""
        slot = self.slot(place)
        if place.get("field") == LIST_FIELD and (slot is None or slot.text.strip() != sentence.strip()):
            slot = next((s for s in self.slots if s.field == LIST_FIELD and s.text.strip() == sentence.strip()), slot)
        found = sentence_text.places(slot.text, sentence)[0] if slot is not None else []
        if not found:
            raise SentenceGone("This sentence is not in the text any more")
        return Hit(slot, *sentence_text.whole(slot.text, found[0], found[0] + len(sentence)), TARGET)

    def _after(self, slot: Slot, more: Optional[Hit] = None) -> tuple[str, list[int]]:
        hits = self.accepted.get(slot.key, []) + ([more] if more else [])
        return _cut_all(slot.text, [(h.start, h.end) for h in hits])

    def _highlights_left(self, more: Hit) -> int:
        items = [s for s in self.slots if s.field == LIST_FIELD]
        return sum(1 for s in items if self._after(s, more if s.key == more.slot.key else None)[0].strip())

    def problem(self, hit: Hit) -> Optional[str]:
        """Why this cut is refused with the accepted ones in place, or None."""
        slot = hit.slot
        if slot.is_title:
            return "title"
        if _touches(elephant_policy.riding_spans(slot.text, self.country), hit.start, hit.end):
            return "policy"
        if _on_fact_line(slot.text, hit.start, hit.end):
            return "fact_line"
        left = self._highlights_left(hit) if slot.field == LIST_FIELD else 0
        return _left_problem(slot, self._after(slot, hit)[0], left, self._has_days)

    def accept(self, hit: Hit) -> None:
        self.accepted.setdefault(hit.slot.key, []).append(hit)

    def results(self) -> list[dict]:
        """Each changed text box: before, after, the sentences that now point at something that is gone (``leaning``)
        and what may be left of a sentence that was cut in two (``half``)."""
        out = []
        for slot in self.slots:
            if slot.key not in self.accepted:
                continue
            after, places = self._after(slot)
            out.append({**slot.place(), "before": slot.text, "after": after, "leaning": _leaning(after, places),
                        "half": self._halves(slot)})
        return out

    def _halves(self, slot: Slot) -> list[str]:
        """What may be half of something after the cuts: what stays beside one when the words on its edge end like an
        abbreviation no list knows ("Hon."), and what keeps one mark of a pair of quotes or brackets."""
        hits, spans = self.accepted[slot.key], sentence_text.sentences(slot.text)
        stay = [s for s in spans if not _touches([(h.start, h.end) for h in hits], *s)]
        out = []
        for h in hits:
            before = next((s for s in stay if s[1] <= h.start and not slot.text[s[1]:h.start].strip(" \t")), None)
            after = next((s for s in stay if s[0] >= h.end and not slot.text[h.end:s[0]].strip(" \t")), None)
            if before and self._cut_short(slot.text[slice(*before)]):
                out.append(slot.text[slice(*before)])
            if after and self._cut_short(h.text):
                out.append(slot.text[slice(*after)])
        marks = _single_marks(slot.text, [(h.start, h.end) for h in hits])
        out += [slot.text[s:e] for s, e in stay if any(s <= m < e for m in marks)]
        return list(dict.fromkeys(out))

    def _cut_short(self, sentence: str) -> bool:
        last = _HALF_RE.search(sentence)
        text = "\n".join([*(s.text for s in self.slots), self.words]) if last else ""
        return bool(last) and not re.search(rf"\b{last.group(1)}\b(?!\.)", text)


def _pairs(text: str) -> list[tuple[int, int]]:
    """(open, close) of each pair of quotes and brackets. A straight quote opens after a space; a ’ inside or at the
    end of a word is an apostrophe while no ‘ is open."""
    out: list[tuple[int, int]] = []
    waiting: list[tuple[str, int]] = []
    for i, ch in enumerate(text):
        before, after = text[i - 1:i], text[i + 1:i + 2]
        if ch in _PAIRS or (ch == '"' and (not before or before.isspace() or before in _PAIRS)):
            waiting.append((_PAIRS.get(ch, ch), i))
        elif ch in "”’)]\"" and not (ch == "’" and after.isalnum()):
            at = next((k for k in range(len(waiting) - 1, -1, -1) if waiting[k][0] == ch), None)
            if at is not None:
                out.append((waiting[at][1], i))
                del waiting[at:]
    return out


def _single_marks(text: str, spans: list[tuple[int, int]]) -> list[int]:
    """Where a quote or bracket stays alone, because a cut takes the other one of its pair."""
    def gone(at: int) -> bool:
        return any(s <= at < e for s, e in spans)
    return [b if gone(a) else a for a, b in _pairs(text) if gone(a) != gone(b)]


def _leaning(after: str, places: list[int]) -> list[dict]:
    """The sentence right after each cut when it opens with "It", "There", "From there" ...: the person edits it."""
    spans, out = sentence_text.sentences(after), []
    for at in places:
        nxt = next(((s, e) for s, e in spans if s >= at), None)
        if nxt and sentence_text.leans_back(after[slice(*nxt)]) and not any(o["start"] == nxt[0] for o in out):
            out.append({"start": nxt[0], "end": nxt[1], "text": after[slice(*nxt)]})
    return out


# ── the same thing elsewhere ────────────────────────────────────────────────────────────────────────────────────


def _noun(word: Optional[str]) -> Optional[str]:
    w = (word or "").lower()
    if not w or w in _NOT_A_NOUN:
        return None
    w = w[:-1] if len(w) > 2 and w.endswith("s") else w
    return _UNITS.get(w, w)


def _counted(text: str, at: int) -> list[tuple[str, int]]:
    """(noun, where it ends) of the words behind a number, up to the first that is no noun; a unit stands alone."""
    out: list[tuple[str, int]] = []
    while len(out) < COUNTED_WORDS and (m := _COUNTED_RE.match(text, at)) and (noun := _noun(m.group(1))):
        out.append((noun, m.end()))
        at = m.end()
        if noun in _UNITS.values():
            break
    return out


def _in_digits(m: re.Match) -> str:
    """A number in words as digits: "two thousand five hundred" is 2500."""
    total = part = 0
    for w in re.findall(r"[a-z]+", m.group(0).lower()):
        if w == "hundred":
            part *= 100
        elif w == "thousand":
            total, part = part * 1000, 0
        else:
            part += _WORD_VALUE.get(w, 0)           # "and" counts nothing
    return str(total + part)


def figures(text: str) -> dict[tuple[str, Optional[str]], str]:
    """{(number, a noun or unit behind it): the words} of a text: "14 stone bridges" counts stone and bridges. A year, a
    time and a number with nothing behind it have no noun. A number in words counts (``_NUMBER_WORD_RE``)."""
    out: dict[tuple[str, Optional[str]], str] = {}
    plain = _NUMBER_WORD_RE.sub(_in_digits, grounding._GLUED_RE.sub(" ", text or ""))
    for m in _FIGURE_RE.finditer(plain):
        number, nouns = m.group(1).replace(",", ""), _counted(plain, m.end())
        if not nouns or (_ALONE_RE.match(number) and nouns[0][0] not in _UNITS.values()):
            out[(number, None)] = number
        else:
            out.update({(number, noun): plain[m.start():end] for noun, end in nouns})
    return out


@dataclass(frozen=True)
class Facts:
    """What may tie another sentence to this one: its figures and its names, the ones the source has apart."""
    figures: Mapping[tuple[str, Optional[str]], str]
    names: tuple[str, ...]
    known: tuple[str, ...]


def _opener(sentence: str) -> Optional[str]:
    """The first word of a sentence when it has a capital."""
    m = re.match(r"\W*([A-Z][\w'’-]*)", sentence)
    return m.group(1) if m else None


def _opening_name(sentence: str, rest: list[str], source: str) -> Optional[str]:
    """The first word of ``sentence`` when it is a name. It has a capital anyway, so it is one when it is a name inside
    another sentence, or opens another one and neither the page nor the source has it as a common word."""
    word = _opener(sentence)
    if not word or any(word in repair_contract.new_names("", s) for s in rest):
        return word
    if word not in map(_opener, rest) or not repair_contract.new_names("", f"a {word}", source):
        return None
    return None if re.search(rf"\b{re.escape(word.lower())}\b", "\n".join([sentence, *rest])) else word


def facts_of(sentence: str, source: Mapping[str, Any], rest: Iterable[str] = ()) -> Facts:
    """``rest``: the other sentences, which tell whether the first word of ``sentence`` is a name. The tour's own name
    and country tie nothing together."""
    text = grounding.source_text(dict(source or {}))
    opener = _opening_name(sentence, list(rest), text)
    first = [opener] if opener else []
    names = list(dict.fromkeys([*first, *repair_contract.new_names("", sentence)]))
    own = f"{(source or {}).get('name') or ''} {(source or {}).get('country') or ''}"
    new = [n for n in names if repair_contract.new_names("", f"a {n}", text)]
    known = [n for n in names if n not in new and repair_contract.new_names("", f"a {n}", own)]
    return Facts(figures(sentence), tuple(new), tuple(known))


def _named(names: Iterable[str], sentence: str) -> list[str]:
    return [n for n in names if re.search(rf"(?<!\w){re.escape(n)}(?!\w)", sentence)]


def _shared(sentence: str, facts: Facts) -> tuple[str, ...]:
    here = figures(sentence)
    numbers = {key[0]: words for key, words in facts.figures.items() if key in here}      # the longest words per number
    return tuple([*numbers.values(), *_named(facts.names, sentence)])


def others(page: Page, target: Hit, source: Mapping[str, Any]) -> tuple[list[Hit], list[str]]:
    """(every other place with the same sentence, figure or name; the names that also stand elsewhere but are not
    listed, because the source has them)."""
    rest = [(slot, start, end) for slot in page.slots
            for start, end in ([(0, len(slot.text))] if slot.is_title else sentence_text.sentences(slot.text))
            if not (slot.key == target.slot.key and start < target.end and target.start < end)]
    texts = [slot.text[s:e] for slot, s, e in rest if not slot.is_title]
    facts, same, out = facts_of(target.text, source, texts), sentence_text.same_key(target.text), []
    known: dict[str, None] = {}
    for slot, start, end in rest:
        text = slot.text[start:end]
        if sentence_text.same_key(text) == same:
            out.append(Hit(slot, start, end, SAME))
            continue
        if shared := _shared(text, facts):
            out.append(Hit(slot, start, end, FACT, shared))
        known.update(dict.fromkeys(_named(facts.known, text)))
    return out, list(known)


def sensitive(sentence: str) -> list[str]:
    return [code for code, rx in _SENSITIVE_RE.items() if rx.search(sentence)]


def _plain(sentence: str) -> bool:
    """May a copy of this sentence be ticked beforehand? Not when it can be a condition of the trip."""
    return not sensitive(sentence) and not _CONDITION_RE.search(sentence)


# ── the plan ────────────────────────────────────────────────────────────────────────────────────────────────────


def plan(fields: Mapping[str, Any], source: Mapping[str, Any], place: Mapping[str, Any], sentence: str,
         take: Optional[Iterable[str]] = None) -> dict:
    """What removing ``sentence`` at ``place`` does to the page ``fields`` (the text in the editor, unsaved edits
    included): {changes, results, known}. ``take``: the ids ticked (None: the sentence and its plain copies, or
    nothing at all when the sentence itself cannot be cut).

    A change: its place, ``old``, ``match``, ``shared``, ``sensitive``, ``ticked``, ``problem`` (why it cannot be cut).
    A result: one changed text box with ``before`` / ``after``, the ``leaning`` sentences, possible ``half`` ones.
    ``known``: names that also stand elsewhere and are not listed, because the source has them. Raises SentenceGone."""
    page = Page(fields, source.get("country"))
    page.words = grounding.source_text(dict(source or {}))
    target = page.target(place, sentence)
    more, known = others(page, target, source)
    hits = [target, *more]
    if take is not None:
        wanted = set(take)
    elif page.problem(target) is not None:      # the sentence itself cannot go: nothing else goes with it
        wanted = set()
    else:
        wanted = {h.id for h in hits if h.match == TARGET or (h.match == SAME and _plain(h.text))}
    ticked = set()
    for h in hits:
        if h.id in wanted and page.problem(h) is None:
            page.accept(h)
            ticked.add(h.id)
    changes = [{"id": h.id, **h.slot.place(), "start": h.start, "end": h.end, "old": h.text, "match": h.match,
                "shared": list(h.shared), "sensitive": sensitive(h.text), "ticked": h.id in ticked,
                "problem": None if h.id in ticked else page.problem(h)} for h in hits]
    return {"changes": changes, "results": page.results(), "known": known}


def cut_problem(page: Page, finding: Mapping[str, Any], sentence: str) -> Optional[str]:
    """Why the sentence of a finding cannot be removed at all (the button says it before a click), or None."""
    try:
        return page.problem(page.target(finding, sentence))
    except SentenceGone:
        return None


__all__ = ["FACT", "SAME", "SENSITIVE", "TARGET", "Facts", "Page", "SentenceGone", "cut", "cut_problem", "facts_of",
           "figures", "others", "plan", "sensitive", "slots_of"]
