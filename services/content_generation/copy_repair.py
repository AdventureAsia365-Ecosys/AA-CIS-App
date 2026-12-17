"""AA-1428 slice 3 — repair only the flagged sentences of a live catalogue page: the pure half (no database).

A page is flagged where it names the text it was written from (``source_wording``) or promises a meal the price leaves
out (``meal_promise``). ``plan_page`` finds the exact text of each flagged sentence in its field and takes out by code
the facts that have no value ("Distance: not stated."). ``ask`` sends the rest to the writer in ONE call per tour
(``grounding.repair``). ``settle`` puts an answer in only when every check below holds, sentence by sentence; a refused
one keeps its old text. Everything outside the flagged sentences stays byte for byte as it was, except the white space
around a deleted sentence.

What an answer may not do (``_refusal``): still carry either finding or cause a new one; add a number, a number word, a
proper name, a promise or a forbidden word; grow or shrink out of proportion; delete a sentence that states a fact (only
"the source does not say ..." may go); empty a field, a day's prose or the highlights below their minimum; move the SEO
title or meta out of its band or leave it cut; break the repair contract.

A proper name is read strictly (``_unknown_words``): every word with a capital anywhere in the answer, all-caps ones
included, must be in the old sentence or the source. Only the first word may also be an ordinary sentence opener.

What code cannot judge is a note for the person who reads the proposals before they are applied (``_notes``): a number
or name the sentence lost, and a word opening a sentence that neither the old sentence nor the source has.

The unit is the whole sentence: the two checks quote a piece that can end at a semicolon, and a rewriter needs (and a
deletion must take) the full sentence around it. The database half is ``copy_repair_store``.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field, replace
from typing import Any, Callable, Iterable, Iterator, Optional

from services.content_generation import grounding
from services.content_generation.day_parse import CANONICAL_DAY_RE, canonical_blocks
from services.content_generation.forbidden_words import forbidden_in
from services.content_generation.seo_meta_utils import (SEO_META_MAX, SEO_META_MIN, SEO_TITLE_MAX,
                                                        meta_complete_sentence, meta_cut_signature)
from services.quality import meal_promise, repair_contract, source_wording

FIELDS = source_wording.FIELDS
REPAIRED, PARTLY, UNREPAIRED = "repaired", "partly", "unrepaired"
MODEL = "sonnet-5-5"        # the tech lead's choice (S314); the stage's own route is a smaller model
HIGHLIGHTS_MIN = 3          # technical-constant: graph.validate_node HIGHLIGHTS_TOO_FEW
WORDS_OVER, WORDS_UNDER = 4, 0.2   # an answer may be this many words longer / keep at least this part of the words

COPY_REPAIR_SYSTEM = """You are Adventure Asia's copy editor. A tour page is already live. A few of its sentences name
the text the page was written from ("the source says", "described in the source as") or promise a meal that the price
leaves out. A traveller has never seen that text. Rewrite only the numbered sentences.

1. State the fact itself, in the page's own voice, when the SOURCE gives it: "The source rates the day as moderate."
   becomes "The day is moderate." and "a fort, described in the source as the oldest in the valley" becomes "a fort, the
   oldest in the valley".
2. Never name or hint at the source, the supplier, the operator, a sheet, a brochure, a document or a description.
3. Return an empty string only for a sentence that does nothing but say that something is unknown, not stated or not
   described. A sentence that states any fact is rewritten, never emptied.
4. A meal the bracket says is not included is written as a stop: "lunch stop (not included)". In a fact line such as
   "Meals: breakfast, lunch." keep only the meals that are included. Where a length is given and there is no room for
   the stop, leave the meal out of the sentence.
5. Change nothing else. Keep every other word, number, name and their order. Add no fact, number, name, opinion, promise
   or price. Keep the length close to the original.
6. The words in brackets before a sentence say where it stands, and sometimes how long it must be. Follow them; never
   copy them.

Return strict JSON only."""

WORDING, MEAL = "source_wording", "meal_promise"
_BREAK_RE = re.compile(r"(?<=[.!?])([\"'’”)\]]*)\s+(?=[\"'‘“(]?[A-Z]|\[)")
# Titles, ranks and address words too (AA-1428): a cut after "The house of Gen." leaves half a sentence.
_ABBREVIATION_RE = re.compile(
    r"\b(?:Sts?|Ste|Mts?|Mr|Mrs|Ms|Dr|Prof|Gen|Col|Capt|Maj|Lt|Sgt|Pres|Gov|Rev|Fr|Ft|Ave|Blvd|Rd|No|Jr|Sr|vs|approx|"
    r"incl|e\.g|i\.e|[A-Z])\.$")
_LINE_LEAD_RE = re.compile(r"\s*(?:[-•*]\s+)?")
_DAY_LEAD_RE = re.compile(r"\s*\**Days?\s+\d+[^—:\n]{0,12}(?:—|:)\s*")
_BARE_EMPTY_RE = re.compile(
    r"(?:^|(?<=[.;] ))[ \t]*[A-Z][\w /-]{2,40}:[ \t]*(?:not|none|nothing)\s+(?:stated|specified|given|listed|mentioned)"
    r"(?:\s+(?:in|by)\s+the\s+source)?[ \t]*(?:[.;][ \t]*|$)", re.IGNORECASE)
# what "only says that something is unknown" looks like; with the source as its subject, or "No distance is stated ..."
_UNKNOWN_RE = re.compile(
    r"\b(?:does|do|did)(?:\s+not|n['’]t)\b|\b(?:gives?|states?|lists?|names?|has|provides?|includes?|mentions?)\s+"
    r"(?:no|nothing)\b|\bnot\s+(?:stated|specified|given|listed|mentioned|described|named|known)\b|"
    r"\bis\s+(?:silent|unclear|vague)\b|^No(?:thing)?\b", re.IGNORECASE)
_NUMBER_WORD_RE = re.compile(
    r"\b(?:two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty|thirty|forty|fifty|sixty|seventy|"
    r"eighty|ninety|hundreds?|thousands?|millions?|half|twice|dozens?)\b", re.IGNORECASE)
_PROMISE_RE = re.compile(r"\b(?:is|are|all|fully|also)\s+included\b|\bcomplimentary\b|\bguarante\w+|"
                         r"\bfree\s+of\s+charge\b|\bno\s+extra\b|\bincluded\s+in\s+the\s+price\b", re.IGNORECASE)

_WORD_RE = re.compile(r"[^\W_]+")
# Words a rewritten sentence may open with although neither the old sentence nor the source has them. Plain function
# words, travel nouns and verbs only: nothing that is also (part of) a place or company name ("Golden", "North").
_OPENERS = frozenset("""
    about accommodation activities additional admission afterwards airport alternatively alternatives altitude among
    another any anyone anything approaching arrival arriving ascent back baggage bags because bed beds below besides
    beyond bicycles book bookings both breakfasts bring camping carry check children climb climbing cost costs cross
    cycle cycling cyclists daily departure departures depending descend descent despite dinners distance distances
    domestic dress drinks driving during earlier early either elevation elsewhere enough entrance entry equipment
    everyone everything expect extra fees few first five flight flights follow following food four free further gear
    going grade group groups guests guided guides half hikers hiking hotel hotels how however include included
    including inside instead international its join just keep late later leave leaving lodging luggage lunches many
    meal meals meet much near nearby neither next nights nine none nothing once only onward optional options other
    others otherwise outside overnight participants passengers permits pickup please possible prices private reach
    rest return returning ride riders riding road roads room rooms route routes same second see services set seven
    several short sightseeing since six sleep snacks start starting stay staying steep stops such suggested
    suggestions swim temperatures ten thereafter third three throughout tickets time times timings today together
    tour tours trail trails transfers transport travel travellers trek trekkers trekking under until upon use
    vehicles views visas visitors visits walkers walking walks water weather what where whether who why within
    without yes
    """.split())
_PROMISED_RE = re.compile(r"\bincluded\b|\bcomplimentary\b|\bguarante\w+|\bfree\s+of\s+charge\b", re.IGNORECASE)
_NEGATION_RE = re.compile(r"\b(?:not|no|without|excluded|excluding)\b|n['’]t\b", re.IGNORECASE)


@dataclass(frozen=True)
class Flag:
    """One flagged sentence: ``page[field]`` (its item ``item`` for a list) ``[start:end] == text``."""
    field: str
    item: Optional[int]
    start: int
    end: int
    text: str
    kinds: frozenset
    day: Optional[int] = None
    meals: tuple[str, ...] = ()


@dataclass
class Plan:
    page: dict                                            # the served page after the code fixes
    code_fixed: list[dict] = field(default_factory=list)  # {field, text}: facts with no value, taken out by code
    flags: list[Flag] = field(default_factory=list)       # what the model is asked for, in reading order
    unmapped: list[dict] = field(default_factory=list)    # findings whose text could not be located

    @property
    def found(self) -> int:
        return len(self.code_fixed) + len(self.flags) + len(self.unmapped)


@dataclass
class Settled:
    page: dict
    state: str
    lines: list[dict]          # one per flagged sentence: field, day, before, after, ok, why, notes
    changed: list[str]


@dataclass(frozen=True)
class _Ctx:
    tour: dict
    forbidden: tuple[str, ...]
    parts: tuple[str, ...]     # the source as the number check reads it


# ── where a finding stands ──────────────────────────────────────────────────────────────────────────────────────────


def _squash(text: Any) -> str:
    return " ".join(str(text or "").split())


def _texts(value: Any) -> Iterator[tuple[Optional[int], str]]:
    if isinstance(value, str):
        yield None, value
    elif isinstance(value, list):
        yield from ((i, v) for i, v in enumerate(value) if isinstance(v, str))


def _sentence(text: str, start: int, end: int) -> tuple[int, int]:
    """The whole sentence around ``start``..``end``, within its line, without a bullet or a "Day N —" in front."""
    line_start = text.rfind("\n", 0, start) + 1
    line_end = text.find("\n", end)
    line_end = len(text) if line_end < 0 else line_end
    line = text[line_start:line_end]
    lead = _DAY_LEAD_RE.match(line) or _LINE_LEAD_RE.match(line)
    first, last = line_start + lead.end(), line_start + len(line.rstrip())
    for m in _BREAK_RE.finditer(line):
        if _ABBREVIATION_RE.search(line[:m.start()]):
            continue
        if line_start + m.end() <= start:
            first = max(first, line_start + m.end())
        elif line_start + m.end(1) >= end:
            last = line_start + m.end(1)
            break
    return min(first, start), max(last, end) if text[last:end].strip() else last


def _day_block(text: str, at: int) -> tuple[Optional[int], str]:
    """(day, its block with the heading) of the canonical day around ``at``; (None, the whole text) without one."""
    day, begin, stop = None, 0, len(text)
    for m in CANONICAL_DAY_RE.finditer(text):
        if m.start() > at:
            stop = m.start()
            break
        day, begin = int(m.group(1)), m.start()
    return (None, text) if day is None else (day, text[begin:stop])


def _occurrences(text: str, quote: str) -> Iterator[tuple[int, int]]:
    """Every place of a sentence the checks quote with its white space collapsed."""
    for m in re.finditer(r"\s+".join(re.escape(w) for w in quote.split()), text):
        yield m.span()


def _meal_spans(text: str, hit: dict, tour: dict) -> Iterator[tuple[int, int]]:
    """Where ``text`` makes the promise ``hit``. The same line can be right on another day (its own source gives the
    meal), so a day's line counts only when the check fires on that day alone."""
    for start, end in _occurrences(text, hit["sentence"]):
        if hit["field"] == "itineraries":
            _day, block = _day_block(text, start)
            own = meal_promise.promised_meals(tour, {"itineraries": block})
            if hit["sentence"] not in [h["sentence"] for h in own]:
                continue
        yield start, end


def _found(page: dict, tour: dict) -> Iterator[tuple[str, Optional[int], str, tuple[int, int], str, str]]:
    """(field, item, text, span, kind, meal) of every finding on the page."""
    for name in FIELDS:
        for item, text in _texts(page.get(name)):
            for span in source_wording.spans(text):
                yield name, item, text, span, WORDING, ""
    for hit in meal_promise.promised_meals(tour, page):
        for item, text in _texts(page.get(hit["field"])):
            for span in _meal_spans(text, hit, tour):
                yield hit["field"], item, text, span, MEAL, hit["meal"]


def locate(page: dict, tour: dict) -> list[Flag]:
    """The flagged sentences of a page in reading order, one per sentence whatever it holds."""
    at: dict[tuple, Flag] = {}
    for name, item, text, span, kind, meal in _found(page, tour):
        start, end = _sentence(text, *span)
        key = (FIELDS.index(name), -1 if item is None else item, start)
        day = _day_block(text, start)[0] if name == "itineraries" else None
        old = at.get(key) or Flag(name, item, start, end, text[start:end], frozenset(), day)
        meals = old.meals + ((meal,) if meal and meal not in old.meals else ())
        at[key] = replace(old, kinds=old.kinds | {kind}, meals=meals)
    return [at[k] for k in sorted(at)]


def findings(page: dict, tour: dict) -> list[tuple[str, str, str]]:
    """(kind, field, quoted sentence) as the two checks report them."""
    return ([(WORDING, h["field"], h["sentence"]) for h in source_wording.find(page)]
            + [(MEAL, h["field"], h["sentence"]) for h in meal_promise.promised_meals(tour, page)])


def _overlap(one: str, other: str) -> bool:
    return one in other or other in one


def _unmapped(page: dict, tour: dict, flags: list[Flag]) -> list[dict]:
    return [{"kind": kind, "field": name, "sentence": quote} for kind, name, quote in findings(page, tour)
            if not any(f.field == name and kind in f.kinds and _overlap(quote, _squash(f.text)) for f in flags)]


# ── the code fix ────────────────────────────────────────────────────────────────────────────────────────────────────


def _without_bare_facts(text: str, removed: list[str]) -> str:
    """``text`` without its facts that have no value; a line with nothing else goes with them."""
    def _take(m: re.Match) -> str:
        if source_wording.without_empty_facts(m.group(0)):
            return m.group(0)
        removed.append(m.group(0).strip())
        return ""

    out = []
    for line in text.split("\n"):
        left = _BARE_EMPTY_RE.sub(_take, line)
        if left == line:
            out.append(line)
        elif left.strip():
            out.append(left.rstrip())
    return "\n".join(out)


def _empty_days(text: str) -> int:
    return sum(1 for b in canonical_blocks(text) if not b.body)


def drop_empty_facts(page: dict) -> tuple[dict, list[dict]]:
    """(the page without its facts that have no value, what was taken out). A field or a day that would be left empty
    stays as it is."""
    out, fixed = dict(page), []
    for name in FIELDS:
        value = page.get(name)
        if not isinstance(value, str):
            continue
        removed: list[str] = []
        text = _without_bare_facts(value, removed)
        if removed and text.strip() and _empty_days(text) <= _empty_days(value):
            out[name] = text
            fixed += [{"field": name, "text": t} for t in removed]
    return out, fixed


def plan_page(page: dict, tour: dict) -> Plan:
    """What code fixes, what the model is asked, what cannot be located."""
    fixed_page, code_fixed = drop_empty_facts(page)
    flags = locate(fixed_page, tour)
    return Plan(fixed_page, code_fixed, flags, _unmapped(fixed_page, tour, flags))


# ── the model call ──────────────────────────────────────────────────────────────────────────────────────────────────


def _room(page: dict, flag: Flag) -> str:
    """The length a sentence of the SEO title or meta must keep so the field stays in its band."""
    low, high = {"seo_meta": (SEO_META_MIN, SEO_META_MAX), "seo_title": (1, SEO_TITLE_MAX)}.get(flag.field, (0, 0))
    if not high:
        return ""
    rest = len(page[flag.field]) - len(flag.text)
    return f"; must be {max(1, low - rest)} to {high - rest} characters long"


def _labels(plan: Plan) -> list[str]:
    """What the prompt says in brackets before each sentence. Unique: it is also the key of the answer."""
    out = []
    for n, f in enumerate(plan.flags, start=1):
        where = f.field.replace("_", " ") + (f", day {f.day}" if f.day is not None else "")
        meals = f"; not included in the price: {', '.join(f.meals)}" if f.meals else ""
        stop = "" if f.text.rstrip()[-1:] in ".!?" else "; a phrase with no end stop"
        out.append(f"sentence {n}, {where}{meals}{stop}{_room(plan.page, f)}")
    return out


def prompt_chars(plan: Plan, tour: dict, forbidden: Iterable[str]) -> int:
    asked = [{"field": label, "sentence": f.text} for label, f in zip(_labels(plan), plan.flags)]
    user = grounding._repair_prompt(asked, grounding.source_text(tour), list(forbidden))
    return len(COPY_REPAIR_SYSTEM) + len(user)


def ask(plan: Plan, tour: dict, forbidden: Iterable[str], *, model: Optional[str] = MODEL,
        repair: Optional[Callable[..., dict]] = None) -> dict:
    """One writer call for the flagged sentences: {replies: [text or None per flag], error}. None = no usable answer:
    the call failed, or ``grounding.repair`` kept the sentence (no answer for it, or one with a forbidden word). The
    call is logged under ``s1_flag_fix`` by ``grounding.repair``; the caller binds the tour and reads the cost."""
    if not plan.flags:
        return {"replies": [], "error": ""}
    labels = _labels(plan)
    res = (repair or grounding.repair)(
        {label: f.text for label, f in zip(labels, plan.flags)},
        [{"field": label, "sentence": f.text} for label, f in zip(labels, plan.flags)], tour,
        model_tier=model, forbidden=list(forbidden), system_prompt=COPY_REPAIR_SYSTEM,
        still_unsupported=lambda _s: False, fence=True)
    got = [str(res["generated"].get(label, "")) for label in labels]
    return {"replies": [None if res["error"] or _squash(g) == _squash(f.text) else _squash(g)
                        for g, f in zip(got, plan.flags)], "error": res["error"]}


# ── an answer, checked ──────────────────────────────────────────────────────────────────────────────────────────────


def _fitted(old: str, new: str) -> str:
    """``new`` with the capital and the end stop of the sentence it replaces."""
    new = _squash(new)
    if new and old.rstrip()[-1:] not in ".!?" and new.endswith("."):
        new = new[:-1]
    if new[:1].islower() and old[:1].isupper():
        new = new[0].upper() + new[1:]
    return new


def _cut(text: str, start: int, end: int) -> str:
    """``text`` without ``start``..``end`` and the white space (or the whole line) it leaves behind."""
    line_start = text.rfind("\n", 0, start) + 1
    if _LINE_LEAD_RE.fullmatch(text[line_start:start]) and not text[end:].split("\n", 1)[0].strip():
        after = text.find("\n", end)
        return text[:max(line_start - 1, 0)] if after < 0 else text[:line_start] + text[after + 1:]
    tail = text[end:]
    if tail[:1] in (" ", "\t"):
        return text[:start] + tail.lstrip(" \t")
    return text[:start].rstrip(" \t") + tail


def _first_word(text: str) -> int:
    """Where the first word of ``text`` starts (-1: it has none)."""
    m = _WORD_RE.search(text)
    return m.start() if m else -1


def _unknown_words(old: str, new: str, ctx: _Ctx) -> list[re.Match]:
    """The words of ``new`` with a capital that neither the old sentence nor the source has, whole words compared.
    ``repair_contract.new_names`` passes every word that opens a sentence and every all-caps one; here they count. An
    all-caps word needs a known word with a capital: "US" is not the "us" of the source."""
    known = _WORD_RE.findall("\n".join((old, *ctx.parts)))
    any_case, capital = {w.lower() for w in known}, {w.lower() for w in known if w != w.lower()}
    return [m for m in _WORD_RE.finditer(new) if m[0] != m[0].lower() and m[0] not in repair_contract._COMMON_CAPS
            and m[0].lower() not in (capital if len(m[0]) > 1 and m[0].isupper() else any_case)]


def _added(old: str, new: str, ctx: _Ctx) -> list[str]:
    """The numbers, proper names and number words of ``new`` that neither the old sentence nor the source has."""
    source, first = "\n".join(ctx.parts), _first_word(new)
    names = [m[0] for m in _unknown_words(old, new, ctx)
             if m.start() != first or m[0] != m[0].capitalize() or m[0].lower() not in _OPENERS]
    words = {w.lower() for w in _NUMBER_WORD_RE.findall(new)}
    return list(dict.fromkeys(
        repair_contract.new_numbers(old, new, source) + names
        + sorted(w for w in words if not re.search(rf"\b{w}\b", f"{old}\n{source}", re.IGNORECASE))))


def _promises_more(old: str, new: str) -> bool:
    """True for a promise the sentence did not make: "not included", or silence, must not turn into "is included"."""
    if not _PROMISE_RE.search(new):
        return False
    return not _PROMISED_RE.search(old) or bool(_NEGATION_RE.search(old) and not _NEGATION_RE.search(new))


def _text_refusal(flag: Flag, new: str, ctx: _Ctx) -> str:
    """Why the answer itself is refused ("" = fine). Only the sentence is read here."""
    old = flag.text
    if source_wording.spans(new):
        return "still names the source"
    added = _added(old, new, ctx)
    if added:
        return "adds " + ", ".join(added[:5])
    if forbidden_in(new, ctx.forbidden) - forbidden_in(old, ctx.forbidden):
        return "adds a forbidden word"
    if _promises_more(old, new):
        return "adds a promise"
    size, was = len(new.split()), len(old.split())
    if size > was + WORDS_OVER or size < max(1, WORDS_UNDER * was):
        return f"{size} words for {was}"
    return "; ".join(repair_contract.span_problems(old, new))


def _only_unknown(text: str) -> bool:
    spans = source_wording.spans(text)
    return bool(_UNKNOWN_RE.search(text) and (text.startswith("No") or (spans and spans[0][0] == 0)))


def _deletion_refusal(flag: Flag, now: dict) -> str:
    if flag.meals or not _only_unknown(flag.text):
        return "deletes a sentence that states something"
    value = now.get(flag.field)
    if isinstance(value, list) and len(value) < HIGHLIGHTS_MIN:
        return f"leaves fewer than {HIGHLIGHTS_MIN} highlights"
    if not value or flag.field in ("name", "seo_title"):
        return "leaves the field empty"
    return ""


def _loses_day_prose(was: dict, now: dict) -> bool:
    before = grounding._day_prose_sentences(was.get("itineraries") or "")
    after = grounding._day_prose_sentences(now.get("itineraries") or "")
    return any(n and not after.get(day) for day, n in before.items())


def _seo_problems(page: dict) -> set[str]:
    meta, title = str(page.get("seo_meta") or "").strip(), str(page.get("seo_title") or "").strip()
    checks = {"the meta is out of its band": not SEO_META_MIN <= len(meta) <= SEO_META_MAX,
              "the meta is not a complete sentence": not meta_complete_sentence(meta) or meta_cut_signature(meta),
              "the title is out of its band": not 1 <= len(title) <= SEO_TITLE_MAX}
    return {why for why, bad in checks.items() if bad}


def _promises_here(flag: Flag, new: str, now: dict, ctx: _Ctx) -> bool:
    """True when the text in place of the flagged sentence still promises a meal, read in its field (its day)."""
    for _item, text in _texts(now.get(flag.field)):
        for start, _end in _occurrences(text, new):
            block = _day_block(text, start)[1] if flag.field == "itineraries" else text
            hits = meal_promise.promised_meals(ctx.tour, {flag.field: block})
            if any(_overlap(h["sentence"], new) for h in hits):
                return True
    return False


def _page_refusal(flag: Flag, new: str, was: dict, now: dict, ctx: _Ctx) -> str:
    """Why the page with the answer in it is refused ("" = fine)."""
    worse = set(findings(now, ctx.tour)) - set(findings(was, ctx.tour))
    if worse or (new and _promises_here(flag, new, now, ctx)):
        return "still promises the meal" if flag.meals else "causes a new finding"
    if _loses_day_prose(was, now):
        return "leaves the day without prose"
    seo = _seo_problems(now) - _seo_problems(was)
    if seo:
        return "; ".join(sorted(seo))
    contract = repair_contract.check(was, now, allowed=[flag.field], source="\n".join(ctx.parts))
    return "; ".join(f"{v['invariant']}: {v['detail']}" for v in contract.violations)


def _refusal(flag: Flag, new: str, was: dict, now: dict, ctx: _Ctx) -> str:
    own = _text_refusal(flag, new, ctx) if new else _deletion_refusal(flag, now)
    return own or _page_refusal(flag, new, was, now, ctx)


def _notes(flag: Flag, new: str, ctx: _Ctx) -> list[str]:
    """What the reader of the proposals must look at: code does not refuse it."""
    lost = repair_contract.new_numbers(new, flag.text) + repair_contract.new_names(new, flag.text)
    out = ([] if new else ["deleted"]) + ([f"drops {', '.join(lost)}"] if lost else [])
    opening = [m[0] for m in _unknown_words(flag.text, new, ctx)
               if m.start() == _first_word(new) or repair_contract._sentence_initial(new, m.start())]
    return out + ([f"new first word {', '.join(opening)}"] if opening else [])


class _Draft:
    """The page while answers go in, in reading order: each change moves what stands after it in the same text."""

    def __init__(self, page: dict):
        self.page = page
        self._moved: dict[tuple, int] = {}
        self._gone: dict[str, int] = {}

    def _item(self, flag: Flag) -> Optional[int]:
        return None if flag.item is None else flag.item - self._gone.get(flag.field, 0)

    def with_answer(self, flag: Flag, new: str) -> dict:
        """The page with ``new`` in place of the flagged sentence ("" takes it out). Changes nothing here."""
        value, item = self.page[flag.field], self._item(flag)
        text = value if item is None else value[item]
        move = self._moved.get((flag.field, flag.item), 0)
        start, end = flag.start + move, flag.end + move
        if text[start:end] != flag.text:
            raise ValueError(f"{flag.field}: the flagged sentence is not where the plan found it")
        text = text[:start] + new + text[end:] if new else _cut(text, start, end)
        if item is None:
            return {**self.page, flag.field: text}
        return {**self.page, flag.field: value[:item] + ([text] if text.strip() else []) + value[item + 1:]}

    def accept(self, flag: Flag, page: dict) -> None:
        key, item = (flag.field, flag.item), self._item(flag)
        was, now = self.page[flag.field], page[flag.field]
        if item is not None and len(now) < len(was):
            self._gone[flag.field] = self._gone.get(flag.field, 0) + 1
        else:
            before, after = (was, now) if item is None else (was[item], now[item])
            self._moved[key] = self._moved.get(key, 0) + len(after) - len(before)
        self.page = page


def settle(served: dict, plan: Plan, tour: dict, replies: list[Optional[str]], forbidden: Iterable[str]) -> Settled:
    """``served`` repaired with the code fixes and the answers that pass every check (``replies``: one per
    ``plan.flags``, None = no answer)."""
    if len(replies) != len(plan.flags):
        raise ValueError(f"{len(replies)} answers for {len(plan.flags)} sentences")
    ctx = _Ctx(tour, tuple(forbidden), tuple(grounding.source_number_parts(tour)))
    draft = _Draft(plan.page)
    lines = [{"field": c["field"], "day": None, "before": c["text"], "after": "", "ok": True, "why": "code",
              "notes": []} for c in plan.code_fixed]
    for flag, reply in zip(plan.flags, replies):
        line = {"field": flag.field, "day": flag.day, "before": flag.text, "after": None, "ok": False,
                "why": "no usable answer", "notes": []}
        if reply is not None:
            new = _fitted(flag.text, reply)
            page = draft.with_answer(flag, new)
            why = _refusal(flag, new, draft.page, page, ctx)
            line.update(after=new, ok=not why, why=why, notes=_notes(flag, new, ctx))
            if not why:
                draft.accept(flag, page)
        lines.append(line)
    good = sum(1 for ln in lines if ln["ok"])
    left = findings(draft.page, tour)
    state = UNREPAIRED if not good else PARTLY if left else REPAIRED
    return Settled(draft.page, state, lines, [f for f in FIELDS if draft.page.get(f) != served.get(f)])


def grounding_worse(served: dict, page: dict, tour: dict) -> bool:
    """True when the deterministic grounding check finds more on the repaired page than on the served one."""
    def _count(p: dict) -> int:
        return len(grounding.check_grounding(p, tour, use_jev=False)["violations"])
    return _count(page) > _count(served)


def page_sha(page: dict) -> str:
    """What a person read in the proposals: an APPLY writes exactly this page or nothing."""
    return hashlib.sha256(json.dumps([page.get(f) for f in FIELDS], ensure_ascii=False).encode()).hexdigest()[:20]


__all__ = ["COPY_REPAIR_SYSTEM", "FIELDS", "MODEL", "PARTLY", "REPAIRED", "UNREPAIRED", "Flag", "Plan", "Settled",
           "ask", "drop_empty_facts", "findings", "grounding_worse", "locate", "page_sha", "plan_page", "prompt_chars",
           "settle"]
