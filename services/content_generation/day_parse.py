"""AA-925 (Q-2) — the one place a tour's duration and day markers are read.

A leaf module: it imports nothing from prompts, graph or seo_meta_utils (they import it), so the day
oracle (services/quality/day_oracle.py) and the writer path can share one parser without a cycle.

Before AA-925 there were two duration readers that disagreed: `prompts._estimate_day_count` took the first
integer ("3 hours" → 3 days, so a 3-hour ride was split into Day 1–4 by the even-split fallback; "13 Nights
14 days" → 13) and `seo_meta_utils.tour_days` read days/nights but not "7D/6N", weeks or sub-day forms.
Both are now thin wrappers over `parse_duration` (lesson: one value computed on two code paths must use
one function).

* `parse_duration(text)` → `Duration(days, nights, sub_day, hours, ambiguous, range)`.
* `source_day_markers(text)` → `[(day_from, day_to, line_idx)]` — the source "Day N" lines with ranges
  expanded ("Days 1–3:" → (1, 3)); the marker regex is the one `parse_source_day_word_counts` splits on.
  A "Day 3 Notes" / "Day Three Hiking Notes" / "Day 3 Schedule" line under day 3 is no new marker (AA-1428).
* `source_day_blocks(text)` → `[(day_from, day_to, block_text)]`, one per marker, and `source_days(text)` →
  `[SourceDay(day, text, range)]`: one entry per source day with EVERY block of that day in source order (AA-1428).
* `trusted_day_ranges(text, markers, duration)` → `{first: last}` — the subset of those ranges the day gap check
  and the v1/T2 per-day length list count (a separator after the range end, cut at the next marker and the duration).
* `output_days(text)` → `[(n, title, first_sentence)]` — the canonical "Day N — Title" blocks of a written
  itinerary in order, duplicates kept, a ranged block expanded to each day it covers.
* `canonical_blocks(text)` → `[CanonicalBlock(first, last, title, body)]` — the canonical blocks themselves, the one
  reader every written-itinerary parser builds on (itinerary_utils, output_days, places.validity, the SQL twin
  catalog._tour_day_text from CIS 289).
* `written_day_numbers(value)` → `[day, ...]` — the days a written itinerary's headings cover, in any form a writer or
  a code step leaves (see below): the ONE day reader of every day-COUNT check on written text that is not S1's
  canonical page (T2 final contract, the T2 orchestrator's slot check, the repair contract's days_kept).
  `written_itinerary_text(value)` is its value -> text step (a writer-JSON day list becomes canonical blocks).
* `written_day_word_counts(value)` → `{day: body_word_count}` — the same days as `written_day_numbers` (one entry
  per day, a repeated day keeps its last block), each with its block's body word count: the written side of the
  day gap check (`graph.itinerary_day_gap`) on a T2 tenant rewrite, whose text T3 / the linear orchestrator check
  after the dash fix.

AA-1049 (S273) — why two written-day readers. `output_days` / `canonical_blocks` read ONLY the canonical "Day N —
Title" heading: that is S1's storage contract (the SQL twin reads the same form), so an S1 page in any other form is
correctly a page with no day blocks. A T2 version is never in that form when stored: the AA-778 dash fix
(t2_dashes.fix_t2_dashes) rewrites every marker to "Day N: Title" (or "Day N · Title" when a title has its own colon).
The T2 final contract read days with `output_days` while the linear orchestrator's slot check read them with
`source_day_markers`, so the S273 paid trial stored a 12-day version that passed the slot check (12 days) and the
contract found 0 days (T2_DAY_COUNT_VS_MASTER, needs_review); on main every T2 version recorded that finding.
`written_day_numbers` is now the one reader both (and the repair contract) call: every line-initial "Day N" marker
(`source_day_markers`: the canonical em dash, ":", "·", "|", a markdown "## " or "**" prefix, spelled-out numbers,
ranges and day lists expanded) plus any canonical block that line reader missed.

AA-990 (S253) — ONE ranged-heading rule. A heading "Day A-B" (hyphen, en dash or "to"; "Day" or "Days") covers every
day A..B when A < B <= A + 14 (`day_range`); otherwise (backwards "Day 15-12", a span over two weeks) it is the single
day A. Source markers (`source_day_markers`) and written headings (`CANONICAL_DAY_RE`) apply the same rule, so a
ranged day is never folded into the day before and a day count counts A..B as present. Before, the written-side
readers only knew "Day N —": "Day 12-15 — Beach leisure" was folded into Day 11 (and validate's dash normaliser
rewrote it to "Day 12 — 15 — Beach leisure", which read as Day 12 alone): Sri Lanka b45db4c8 lost days 13-15.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

# AA-353 / S207 (moved from prompts.py, which re-exports them): line-anchored "Day N" markers, a leading
# bullet allowed, spelled-out numbers, ranges ("Days 1–3:"). Group 1 = the (first) day, group 2 = a range end.
# AA-990 N3 (S252): a leading quote is allowed too. Spreadsheet sources carry the cell's opening quote on the line
# ('"Day 5 / -Stage 4- ...'): Japan "TRANS-TOHOKU Bike Tour" (12 days) read as Days 1-4, Day 4's block swallowed
# Days 5-12, so the writer v2 day plan asked for 4 days, validate compared 4 with 4 and the day oracle filed
# "12 DAYS vs 4 markers" as a source contradiction; the 4-day page was published. Quotes only: an opening bracket
# would turn a source note ("(Day 14 optional extension available)") into a phantom day the v2 plan then asks for.
_NUM_WORDS = {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
    "sixteen seventeen eighteen nineteen twenty twenty-one twenty-two twenty-three twenty-four "
    "twenty-five twenty-six twenty-seven twenty-eight twenty-nine thirty".split())}
# AA-1488 (S328): a title glued to its number ("Day 3Kayaking the river") is a marker too, when it starts with a capital
# and two small letters: that day was read as the end of the day before and the writer dropped it. "Day 3D" stays out.
_NUM_END = r"(?:\b|(?<=\d)(?-i:(?=[A-Z][a-z]{2})))"
_DAY_MARKER_RE = re.compile(
    r"^[\s►▶•*#>\-–—·|\"'“”‘’„«»]*days?\s*#?\s*(\d{1,3}|" + "|".join(sorted(_NUM_WORDS, key=len, reverse=True))
    + r")" + _NUM_END + r"(?:\s*(?:[-–—]|to\b)\s*(\d{1,3})" + _NUM_END + r")?[*\s]*[:\-–—|.]?\s*",
    re.IGNORECASE)
# "Day 1 - 3 hours drive to Paro" is day 1 with a 3-hour drive, not days 1–3.
_RANGE_UNIT_RE = re.compile(r"^\s*(?:hours?|hrs?|h\b|km|kms|kilomet|miles?|mins?|minutes?|nights?|days?|m\b|ft\b|"
                            r"metres?|meters?|people|pax|persons?)", re.IGNORECASE)
# AA-990 review (S253): "Day 2 - 4-hour trek" / "Day 2 - 10-km walk" — a number joined to a word by a hyphen is a
# quantity, not a range end.
_JOINED_WORD_RE = re.compile(r"^[-–][^\W\d_]")
_MAX_RANGE_SPAN = 14


def _quantity_follows(rest: str) -> bool:
    """True when the text after a would-be range end makes that number a quantity ("3 hours", "4-hour")."""
    return bool(_RANGE_UNIT_RE.match(rest) or _JOINED_WORD_RE.match(rest))


def day_range(first: int, last: Optional[int]) -> tuple[int, int]:
    """AA-990 (S253): the days a heading "Day {first}-{last}" covers — (first, last) when first < last <= first + 14,
    else (first, first): a backwards range ("Day 15-12") or one spanning more than two weeks is read as the single
    day `first` (the day-count checks then report whatever that leaves missing), never a silent fold."""
    if last is not None and first < last <= first + _MAX_RANGE_SPAN:
        return first, last
    return first, first


# AA-990 (S253): the canonical heading of a WRITTEN itinerary ("Day N — Title", graph._process_itineraries /
# s1_writer_v2.serialize_days), with an optional range "Day 12-15 — Title" / "Days 12–15 — " / "Day 12 to 15 — ".
# The em dash is not a range separator here: it is the title separator. Group 1 = first day, group 2 = range end
# (validate with `day_range`), group 3 = title. SQL twin: catalog._tour_day_text (CIS 289) — keep them identical.
CANONICAL_HEAD = r"Days?\s+(\d+)(?:[ \t]*(?:[-–]|to)[ \t]*(\d{1,3}))?\s+—"
CANONICAL_DAY_RE = re.compile(r"^" + CANONICAL_HEAD + r"\s*(.*)$", re.MULTILINE)
# the same heading without groups, for splitters and normalisers (lookaheads)
CANONICAL_HEAD_NC = r"Days?\s+\d+(?:[ \t]*(?:[-–]|to)[ \t]*\d{1,3})?\s+—"


def _day_num(token: str) -> int:
    t = (token or "").lower()
    return int(t) if t.isdigit() else _NUM_WORDS.get(t, 0)


@dataclass(frozen=True)
class Duration:
    days: Optional[int] = None
    nights: Optional[int] = None
    sub_day: bool = False          # "3 hours", "half day": shorter than one day
    hours: Optional[float] = None
    ambiguous: bool = False        # "10–12 days": a range, not one number
    range: Optional[tuple[int, int]] = None

    @property
    def day_count(self) -> Optional[int]:
        """Days this duration states: days, else nights + 1, else 1 for a sub-day tour, else the low end of
        a range; None when nothing usable was found."""
        if self.days:
            return self.days
        if self.nights:
            return self.nights + 1
        if self.sub_day:
            return 1
        if self.range:
            return self.range[0]
        return None

    @property
    def exact_days(self) -> Optional[int]:
        """A day count the oracle can compare against: None for a range or a sub-day tour."""
        return None if (self.ambiguous or self.sub_day) else self.day_count


_NUM = r"(\d{1,3}|" + "|".join(sorted((w for w in _NUM_WORDS if w != "zero"), key=len, reverse=True)) + r")"
_RANGE_DAYS_RE = re.compile(r"\b(\d{1,3})\s*(?:-|–|—|to)\s*(\d{1,3})\s*(?:-\s*)?days?\b", re.IGNORECASE)
_DAYS_RE = re.compile(_NUM + r"\s*(?:-\s*)?days?\b", re.IGNORECASE)
_NIGHTS_RE = re.compile(_NUM + r"\s*(?:-\s*)?nights?\b", re.IGNORECASE)
_DN_RE = re.compile(r"\b(\d{1,3})\s*d\s*/?\s*(\d{1,3})\s*n\b", re.IGNORECASE)        # 7D/6N, 7D6N
_D_ONLY_RE = re.compile(r"\b(\d{1,3})\s*d\b(?!\s*/?\s*\d)", re.IGNORECASE)            # 7D
_WEEKS_RE = re.compile(_NUM + r"\s*(?:-\s*)?weeks?\b", re.IGNORECASE)
_HOURS_RE = re.compile(r"\b(\d{1,2}(?:[.,]\d)?)\s*(?:-\s*)?(?:hours?|hrs?|h)\b", re.IGNORECASE)
_HALF_DAY_RE = re.compile(r"\bhalf[\s-]?day\b", re.IGNORECASE)
_FULL_DAY_RE = re.compile(r"\b(?:full[\s-]?day|day[\s-](?:trip|tour|excursion))\b", re.IGNORECASE)


def _n(token: str) -> int:
    return _day_num(token)


def parse_duration(text) -> Duration:
    """Read a free-text duration ("14 days/13 nights", "13 Nights 14 days", "7D/6N", "2 weeks", "half day",
    "full day", "3 hours", "1 day", "10–12 days"). An empty/unknown value → Duration() (day_count None)."""
    s = " ".join(str(text or "").split())
    if not s:
        return Duration()
    m = _RANGE_DAYS_RE.search(s)
    if m and int(m.group(2)) > int(m.group(1)):
        lo, hi = int(m.group(1)), int(m.group(2))
        nm = _NIGHTS_RE.search(s)
        return Duration(nights=_n(nm.group(1)) if nm else None, ambiguous=True, range=(lo, hi))
    m = _DN_RE.search(s)
    if m:
        return Duration(days=int(m.group(1)), nights=int(m.group(2)))
    days_m, nights_m = _DAYS_RE.search(s), _NIGHTS_RE.search(s)
    days = _n(days_m.group(1)) if days_m else None
    nights = _n(nights_m.group(1)) if nights_m else None
    if days or nights:
        return Duration(days=days or None, nights=nights or None)
    m = _WEEKS_RE.search(s)
    if m and _n(m.group(1)):
        return Duration(days=_n(m.group(1)) * 7)
    m = _D_ONLY_RE.search(s)
    if m and int(m.group(1)):
        return Duration(days=int(m.group(1)))
    if _HALF_DAY_RE.search(s):
        return Duration(sub_day=True, hours=4.0)
    m = _HOURS_RE.search(s)
    if m:
        hours = float(m.group(1).replace(",", "."))
        if hours < 24:
            return Duration(sub_day=True, hours=hours)
        return Duration(days=max(1, round(hours / 24)))
    if _FULL_DAY_RE.search(s):
        return Duration(days=1)
    return Duration()


def marker_match(line: str):
    """The `_DAY_MARKER_RE` match of a stripped source line whose day is > 0, else None."""
    m = _DAY_MARKER_RE.match((line or "").strip())
    return m if m and _day_num(m.group(1)) > 0 else None


# AA-1428: the label of a part of a day: "Day 3 Schedule", "Day Three Notes:", "Day 3 - Hiking Notes".
_DAY_PART_RE = re.compile(r"(?:schedule|(?:[^\W\d_]+[ \t]+)?notes?)\b", re.IGNORECASE)


def source_day_markers(text: str) -> list[tuple[int, int, int]]:
    """(day_from, day_to, line_idx) for every source line that starts with a "Day N" marker; a range
    "Days 1–3" gives (1, 3), a single day (n, n). A "range" followed by a unit ("Day 1 - 3 hours …", "Day 2 -
    4-hour trek") or one that runs backwards / spans more than two weeks is read as a single day.

    AA-1428: a part label ("Day 3 Schedule", "Day Three Hiking Notes") right under the same day's marker is a line of
    that day's block, not a marker; with no day-3 marker just before it, it is the marker of day 3 as before."""
    out: list[tuple[int, int, int]] = []
    for idx, line in enumerate((text or "").splitlines()):
        stripped = line.strip()
        m = marker_match(stripped)
        if not m:
            continue
        first = _day_num(m.group(1))
        last = first
        if m.group(2):
            if not _quantity_follows(stripped[m.end(2):]):
                last = day_range(first, int(m.group(2)))[1]
        else:
            # S248 (S1-first step 1): a list of consecutive days ("Day 05 & 06:", "Day 11, 12 & 13:") is a range
            # too; before, days 6, 12 and 13 of such a source read as missing and the oracle charged the writer
            # with DAY_OUTPUT_EXTRA (golden s1-004).
            lst = _DAY_LIST_RE.match(stripped[m.end(1):])
            if lst and not _quantity_follows(stripped[m.end(1) + lst.end():]):
                nums = [first] + [int(n) for n in re.findall(r"\d{1,3}", lst.group(0))]
                if all(b == a + 1 for a, b in zip(nums, nums[1:])) and nums[-1] <= first + _MAX_RANGE_SPAN:
                    last = nums[-1]
        if out and out[-1][:2] == (first, last) and _DAY_PART_RE.match(stripped[m.end():]):
            continue
        out.append((first, last, idx))
    return out


_DAY_LIST_RE = re.compile(r"(?:\s*(?:,|&|\band\b)\s*\d{1,3}\b)+", re.IGNORECASE)
# what may follow the end of a source range heading the day checks trust: nothing, or a heading separator
# (":", "|", ".", a dash followed by a space) — "Days 12-15: Beach", "Day 12 - 15 – Beach", "**Days 12-15**"
_RANGE_HEAD_END_RE = re.compile(r"[*\s]*(?:$|[:|.]|[-–—](?:\s|$))")


def _range_heading_ends(stripped: str) -> bool:
    """False when a "Day A - B" line goes on as a title ("Day 3 - 5 temples of Hue"), so B may not be a range end."""
    m = marker_match(stripped)
    return m is not None and not (m.group(2) and not _RANGE_HEAD_END_RE.match(stripped[m.end(2):]))


def trusted_day_ranges(text: str, markers: list[tuple[int, int, int]], duration=None) -> dict[int, int]:
    """AA-990 review (S253): {first: last} for the source range markers the day checks may count as every day they
    cover (`itinerary_day_gap` — a hard block on writer v2 — and the v1/T2 PER-DAY SOURCE LENGTH list). Stricter
    than `source_day_markers` (which feeds the shadow day oracle and the v2 day plan unchanged), because a range
    read from a title that starts with a number ("Day 3 - 5 temples of Hue in one day") would hold a correct page
    and push the writer to invent days. A range counts when:
    * a heading separator (or the line end) follows the range end — "Days 12-15: Beach", "Day 12-15 — Beach";
      a day list ("Day 11, 12 & 13:") is explicit and needs none;
    * and it is cut at the next marker's day minus 1 (when that marker starts later) and at the tour's exact
      day count (`parse_duration(duration).exact_days`), when known.
    A range cut down to its first day is left out (the day is in `day_word_counts` already)."""
    lines = (text or "").splitlines()
    cap = parse_duration(duration).exact_days if duration else None
    out: dict[int, int] = {}
    for i, (first, last, idx) in enumerate(markers):
        if last <= first or idx >= len(lines):
            continue
        if not _range_heading_ends(lines[idx].strip()):
            continue
        nxt = markers[i + 1][0] if i + 1 < len(markers) else None
        if nxt is not None and nxt > first:
            last = min(last, nxt - 1)
        if cap:
            last = min(last, cap)
        if last > first:
            out[first] = last
    return out


def source_day_blocks(itineraries: str) -> list[tuple[int, int, str]]:
    """(first day, last day, block text) per source "Day N" marker (``source_day_markers``), line breaks KEPT (the
    fact lines of a day are lines) and the marker prefix stripped from the first line.
    `prompts.parse_source_day_word_counts` joins a block into one line instead."""
    lines = (itineraries or "").splitlines()
    markers = source_day_markers(itineraries or "")
    out = []
    for i, (first, last, idx) in enumerate(markers):
        end = markers[i + 1][2] if i + 1 < len(markers) else len(lines)
        block = list(lines[idx:end])
        block[0] = _DAY_MARKER_RE.sub("", block[0].strip(), count=1)
        out.append((first, last, "\n".join(x.rstrip() for x in block).strip()))
    return out


@dataclass(frozen=True)
class SourceDay:
    day: int
    text: str                                # every block of the day, in source order
    range: Optional[tuple[int, int]] = None  # set when the day's only text is the block it shares with days A..B


def _day_texts(itineraries: str) -> dict[int, list[tuple[str, tuple[int, int]]]]:
    """{day: [(text, the (first, last) days of the block it comes from), ...]} in source order, for ``source_days``;
    a day whose blocks are all empty has one ("", span) entry."""
    lines = (itineraries or "").splitlines()
    markers = source_day_markers(itineraries or "")
    own = {first for first, _last, _idx in markers}
    found: dict[int, dict[str, tuple[str, tuple[int, int]]]] = {}
    for (first, last, idx), (_f, _l, text) in zip(markers, source_day_blocks(itineraries or "")):
        heading = lines[idx].strip()
        days = list(range(first, last + 1))
        if last > first and not _range_heading_ends(heading):
            days = [n for n in days if n == first or n not in own]
        whole = "\n".join([heading, *text.split("\n")[1:]]) if text[:1].islower() else text
        key = " ".join(text.split()).casefold()
        for n in days:
            later = any(found.get(n, {}))      # the day has text already ("" is the key of an empty block)
            found.setdefault(n, {}).setdefault(key, (whole if later else text, (first, last)))
    return {n: [v for k, v in day.items() if k] or [day[""]] for n, day in found.items()}


def source_days(itineraries: str) -> list[SourceDay]:
    """AA-1428: one entry per day the source's "Day N" markers cover, in day order, with the text of EVERY block of
    that day joined in source order. Before, the first block of a repeated day won, so a source with "Day 3 Itinerary"
    twice in a row gave day 3 an empty block and the page lost the day.

    * The same block pasted twice (spacing and case ignored) counts once, an empty block adds nothing.
    * A later block that is prose ("Day 3 is short and easy ...") keeps its "Day 3", the subject of its sentence.
    * A range block ("Days 4–5") is the text of each of its days. ``range`` is kept only while no day of it has any
      other text: otherwise its days can be told apart and each stands alone.
    * "Day 3 - 5 temples of Hue" reads as days 3-5 but may be day 3 alone (``_range_heading_ends``): it adds nothing
      to a day that has a heading of its own."""
    texts = _day_texts(itineraries)
    out = []
    for n in sorted(texts):
        first, last = texts[n][0][1]
        shared = last > first and all(texts.get(d) == texts[n][:1] for d in range(first, last + 1))
        out.append(SourceDay(n, "\n".join(text for text, _span in texts[n]), (first, last) if shared else None))
    return out


_SENT_END_RE = re.compile(r"(?<=[.!?])\s")


@dataclass(frozen=True)
class CanonicalBlock:
    first: int
    last: int           # == first unless the heading is a valid range ("Day 12-15 —")
    title: str
    body: str

    @property
    def days(self) -> range:
        return range(self.first, self.last + 1)

    @property
    def ranged(self) -> bool:
        return self.last > self.first


def canonical_blocks(text: str) -> list[CanonicalBlock]:
    """The canonical "Day N — Title\\nBody" blocks of a written itinerary in order, duplicates kept; a heading
    "Day A-B —" gives one block covering A..B (`day_range`). [] when the text has no canonical heading."""
    text = text or ""
    matches = list(CANONICAL_DAY_RE.finditer(text))
    out = []
    for i, m in enumerate(matches):
        first = int(m.group(1))
        last = day_range(first, int(m.group(2)) if m.group(2) else None)[1]
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        out.append(CanonicalBlock(first, last, m.group(3).strip(), text[m.end():end].strip()))
    return out


def output_days(text: str) -> list[tuple[int, str, str]]:
    """(day, title, first_sentence) of each canonical "Day N — Title\\nBody" block of a written itinerary,
    in order, duplicates kept (parse_canonical_itinerary_days keys by day and would hide a duplicate). AA-990: a
    ranged block ("Day 12-15 — Beach") gives one entry per day it covers, so the day oracle sees 12..15 present."""
    out = []
    for b in canonical_blocks(text):
        first = _SENT_END_RE.split(b.body, maxsplit=1)[0].strip() if b.body else ""
        out.extend((n, b.title, first) for n in b.days)
    return out


def written_itinerary_text(value) -> str:
    """AA-1049 (S273): an itinerary value as text with its "Day N" headings. A writer-JSON list of day objects
    ({"day", "title", "body"} from the T2/S1 writer contract, or "description" as normalize_generated reads it)
    becomes canonical "Day N — Title\nBody" blocks; any other list or dict is its values joined by newlines (a day
    object stringified with ``str()`` would read as no day at all); a string is returned as is."""
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, (list, tuple)) and any(isinstance(v, dict) and "day" in v for v in value):
        return "\n\n".join(
            f"Day {v.get('day')} — {v.get('title') or ''}\n{v.get('body') or v.get('description') or ''}"
            for v in value if isinstance(v, dict))
    if isinstance(value, (list, tuple)):
        return "\n".join(written_itinerary_text(v) for v in value)
    if isinstance(value, dict):
        return "\n".join(written_itinerary_text(v) for v in value.values())
    return str(value)


def written_day_numbers(value) -> list[int]:
    """AA-1049 (S273): the days a written itinerary's "Day N" headings cover, in order, duplicates kept — THE day
    reader of the T2 final contract (``final_contract._day_numbers``), the T2 orchestrator's Master slot check
    (``t2_orchestrator.day_slots``) and the repair contract's days_kept (``repair_contract.day_headings``), so those
    checks can never disagree on how many days a text has. Reads every line-initial day marker
    (``source_day_markers``: "Day N — Title", the dash-fixed T2 forms "Day N: Title" / "Day N · Title", "**Day 3**",
    "## Day 3", spelled-out numbers, a range or list heading "Days 11–15 — Trek" / "Day 11, 12 & 13" expanded to each
    day), then any canonical block (``canonical_blocks``) the line reader missed. ``value`` may be a string or a
    writer-JSON day list (``written_itinerary_text``)."""
    t = written_itinerary_text(value)
    days = [d for first, last, _idx in source_day_markers(t) for d in range(first, last + 1)]
    seen = set(days)
    days += [d for d, _title, _first in output_days(t) if d not in seen]
    return days


def written_day_word_counts(value) -> dict[int, int]:
    """AA-1049 (S273 review): {day: body word count} of a written itinerary in any written form — the days
    ``written_day_numbers`` reads (the same set, by construction), each with the word count of its block's body: the
    lines after the "Day N" marker line up to the next marker (the heading's own title is not counted, as
    ``itinerary_utils.generated_day_word_counts`` counts a canonical block), then any canonical block
    (``canonical_blocks``) the line reader missed. A ranged marker gives each day it covers the block's count; a
    repeated day keeps its LAST block (dict semantics, as ``parse_canonical_itinerary_days``). On a canonical text
    whose bodies hold no line-initial "Day N" it equals ``generated_day_word_counts``.

    The written side of ``graph.itinerary_day_gap`` on a T2 tenant rewrite: T3 (main) and the linear orchestrator run
    validate on the dash-fixed "Day N: Title" text, which the canonical reader reads as no day at all (a phantom
    ITINERARY_DAY_COUNT_MISMATCH, ITINERARY_STILL_COMPRESSED skipped)."""
    t = written_itinerary_text(value)
    lines = t.splitlines()
    markers = source_day_markers(t)
    out: dict[int, int] = {}
    for i, (first, last, idx) in enumerate(markers):
        end = markers[i + 1][2] if i + 1 < len(markers) else len(lines)
        words = len(" ".join(lines[idx + 1:end]).split())
        for d in range(first, last + 1):
            out[d] = words
    for b in canonical_blocks(t):
        for d in b.days:
            out.setdefault(d, len(b.body.split()))
    return out
