"""AA-1428 — "Remove this sentence" on the Review Queue, by code only: what a cut takes out, what it leaves behind, and
where else the same sentence, figure or name stands. Pure: no model call, no database, nothing is written. The page
shows the plan as before / after; the person ticks, and the existing draft save stores the result.

What is cut
-----------
The whole sentence around the checked words (``sentence_text.whole``): the checker stops at "St. Mary", and cutting its
piece would leave "The church of St.". A paragraph of one sentence goes with the blank line it leaves.

What is never cut (``problem``)
-------------------------------
``policy`` elephant riding (its own finding answers it), ``fact_line`` ("Meals: ...", "Overnight: ..."), ``title`` (a
name or a heading is edited, not cut), ``only_sentence`` (the field would be empty), ``day_prose`` (the day would keep
no text), ``highlights_min``, ``seo_meta`` (too short, or no longer a sentence). Each is read on the page with every
other ticked cut already in it, so two cuts that are fine alone cannot empty a day together.

What needs a second look (``sensitive``)
----------------------------------------
Permit, visa, insurance, age, health, safety, "not included", fee and cancellation text: the page asks twice, and such a
sentence elsewhere is never ticked beforehand. This reads words, so an unusual wording can still be missed.

Other places
------------
``same``: the same sentence (spacing and case aside), ticked. ``fact``: the same figure with the same noun ("12 km" is
not "12 rooms"), the same year, or the same name, and only one the source does not have; never ticked, the same year can
be another fact. This finds words, not meaning: "130 years old" is not found from "built in 1893", so the page always
asks the person to read the other fields too, and never says that every place was found.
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
_NOT = r"(?:\b(?:not|never)|n['’]t)\s+(?:\w+\s+){0,2}"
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
              r"\bemergenc\w+|\bslippery\b|\bhelmets?\b|\bharness\w*|\bseat\s?belts?\b|\blife\s?(?:jackets?|vests?)\b",
    "not_included": rf"{_NOT}(?:included?|includes|cover(?:ed|s)?)\b|"
                    rf"{_NOT}(?:part\s+of|in)\s+(?:the|your|this)\s+(?:\w+\s+)?(?:price|package|rate|cost)\b|"
                    r"\bexclud\w+|\bown\s+(?:cost|expense|account)\b|\bno\s+(?:meals?|breakfast|lunch|dinner|drinks)\b|"
                    r"\b(?:breakfast|lunch|dinner|meals?|drinks)\s+(?:is|are)\s+on\s+your\s+own\b|"
                    r"\bpay(?:s|ing)?\s+for\b|\bpayable\b|"
                    r"\b(?:pay(?:s|ing)?|paid)\s+(?:\w+\s+){0,3}(?:locally|directly|separately|extra|in\s+cash|"
                    r"on\s+(?:site|arrival|the\s+(?:spot|day)))\b",
    "fee": r"\bfees?\b|\bsurcharges?\b|\bsupplements?\b|\bdeposits?\b|"
           r"\b(?:extra|additional)\s+(?:cost|charge|payment)s?\b|\bcosts?\s+extra\b|\bgratuit(?:y|ies)\b",
    "cancellation": r"\bcancel\w*|\b(?:non)?refund\w*|\bno[- ]shows?\b|\brebook\w*|\breschedul\w+|"
                    r"\bdays?['’]?\s+notice\b",
}
_SENSITIVE_RE = {code: re.compile(p, re.IGNORECASE) for code, p in SENSITIVE.items()}

_NUMBER_WORDS = {w: str(n) for n, w in enumerate(
    "two three four five six seven eight nine ten eleven twelve".split(), start=2)}
_NUMBER_WORD_RE = re.compile(r"\b(" + "|".join(_NUMBER_WORDS) + r")\b", re.IGNORECASE)
_FIGURE_RE = re.compile(r"(?<![\w.,])(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)\s*[-–]?\s*([A-Za-zÀ-ỹ°%]+)?")
_YEAR_RE = re.compile(r"^(?:1\d{3}|20\d{2})$")
_UNITS = {"kilometre": "km", "kilometer": "km", "metre": "m", "meter": "m", "hr": "hour", "h": "hour", "min": "minute",
          "mile": "mile", "mi": "mile", "foot": "ft", "feet": "ft"}
_NOT_A_NOUN = frozenset("and or to of in on at the a an by from with for is are was were it as".split())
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
    """(``text`` without ``start``..``end``, where the cut was). A line with nothing else goes whole, with the
    blank line it would leave; inside a line one space stays between the neighbours."""
    head, tail = text[:start], text[end:]
    line = head[head.rfind("\n") + 1:]
    if not line.strip(" \t-•*") and not tail.split("\n", 1)[0].strip():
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
        self.accepted: dict[str, list[Hit]] = {}
        self._has_days = any(s.day_index is not None for s in self.slots)

    def slot(self, place: Mapping[str, Any]) -> Optional[Slot]:
        want = (place.get("field"), place.get("day_index"), place.get("item"))
        return next((s for s in self.slots if s.part is None and (s.field, s.day_index, s.item) == want), None)

    def target(self, place: Mapping[str, Any], sentence: str) -> Hit:
        slot = self.slot(place)
        at = slot.text.find(sentence) if slot is not None and sentence.strip() else -1
        if at < 0:
            raise SentenceGone("This sentence is not in the text any more")
        return Hit(slot, *sentence_text.whole(slot.text, at, at + len(sentence)), TARGET)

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
        """Each changed text box: before, after, and the sentences that now point at something that is gone."""
        out = []
        for slot in self.slots:
            if slot.key not in self.accepted:
                continue
            after, places = self._after(slot)
            out.append({**slot.place(), "before": slot.text, "after": after, "leaning": _leaning(after, places)})
        return out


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


def figures(text: str) -> dict[tuple[str, Optional[str]], str]:
    """{(number, its noun or unit): the words} of a text; a year has no noun. Number words up to twelve count."""
    out: dict[tuple[str, Optional[str]], str] = {}
    plain = _NUMBER_WORD_RE.sub(lambda m: _NUMBER_WORDS[m.group(1).lower()], grounding._GLUED_RE.sub(" ", text or ""))
    for m in _FIGURE_RE.finditer(plain):
        number, noun = m.group(1).replace(",", ""), _noun(m.group(2))
        if _YEAR_RE.match(number) and (noun is None or noun not in _UNITS.values()):
            out[(number, None)] = number
        elif noun:
            out[(number, noun)] = m.group(0).strip()
    return out


def facts_of(sentence: str, source: Mapping[str, Any]) -> tuple[dict, list[str]]:
    """(figures, names) of a sentence that the source does not have: what may tie another sentence to it."""
    text = grounding.source_text(dict(source or {}))
    known = figures(text)
    return ({k: v for k, v in figures(sentence).items() if k not in known},
            repair_contract.new_names("", sentence, text))


def _shared(sentence: str, facts: tuple[dict, list[str]]) -> tuple[str, ...]:
    numbers, names = facts
    here = figures(sentence)
    return tuple([words for key, words in numbers.items() if key in here]
                 + [n for n in names if re.search(rf"(?<!\w){re.escape(n)}(?!\w)", sentence)])


def others(page: Page, target: Hit, source: Mapping[str, Any]) -> list[Hit]:
    """Every other place with the same sentence, or with a figure or name of it the source does not have."""
    facts, same, out = facts_of(target.text, source), sentence_text.same_key(target.text), []
    for slot in page.slots:
        spans = [(0, len(slot.text))] if slot.is_title else sentence_text.sentences(slot.text)
        for start, end in spans:
            if slot.key == target.slot.key and start < target.end and target.start < end:
                continue
            text = slot.text[start:end]
            if sentence_text.same_key(text) == same:
                out.append(Hit(slot, start, end, SAME))
            elif shared := _shared(text, facts):
                out.append(Hit(slot, start, end, FACT, shared))
    return out


def sensitive(sentence: str) -> list[str]:
    return [code for code, rx in _SENSITIVE_RE.items() if rx.search(sentence)]


# ── the plan ────────────────────────────────────────────────────────────────────────────────────────────────────


def plan(fields: Mapping[str, Any], source: Mapping[str, Any], place: Mapping[str, Any], sentence: str,
         take: Optional[Iterable[str]] = None) -> dict:
    """What removing ``sentence`` at ``place`` does to the page ``fields`` (the text in the editor, unsaved edits
    included): {changes, results}. ``take``: the ids ticked (None: the sentence itself and its plain copies).

    A change: its place, ``old``, ``match``, ``shared``, ``sensitive``, ``ticked``, ``problem`` (why it cannot be cut).
    A result: one changed text box with ``before`` / ``after`` and the ``leaning`` sentences. Raises SentenceGone."""
    page = Page(fields, source.get("country"))
    target = page.target(place, sentence)
    hits = [target, *others(page, target, source)]
    wanted = set(take) if take is not None else {
        h.id for h in hits if h.match == TARGET or (h.match == SAME and not sensitive(h.text))}
    ticked = set()
    for h in hits:
        if h.id in wanted and page.problem(h) is None:
            page.accept(h)
            ticked.add(h.id)
    changes = [{"id": h.id, **h.slot.place(), "start": h.start, "end": h.end, "old": h.text, "match": h.match,
                "shared": list(h.shared), "sensitive": sensitive(h.text), "ticked": h.id in ticked,
                "problem": None if h.id in ticked else page.problem(h)} for h in hits]
    return {"changes": changes, "results": page.results()}


def cut_problem(page: Page, finding: Mapping[str, Any], sentence: str) -> Optional[str]:
    """Why the sentence of a finding cannot be removed at all (the button says it before a click), or None."""
    try:
        return page.problem(page.target(finding, sentence))
    except SentenceGone:
        return None


__all__ = ["FACT", "SAME", "SENSITIVE", "TARGET", "Page", "SentenceGone", "cut", "cut_problem", "facts_of", "figures",
           "others", "plan", "sensitive", "slots_of"]
