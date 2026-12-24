"""AA-1352: the PII detectors of the gateway scrub that the CRM port (:mod:`shared.llm_client.pii_patterns`) does not
have: personal names, postal addresses, and more passport / national id forms.

``pii_patterns`` stays a byte-faithful port of the CRM's F3 pass 2 (its docstring: a change there the CRM did not make
is a drift). Everything this module adds is CIS-only and runs AFTER the port in
:func:`shared.llm_client.free_text_scrub.scrub_text`, on text whose e-mails, phones and F3 matches are already bracket
labels (``[email]`` ...), so a label is never matched again.

What is found (kind, the scrub's label):

- ``NAME`` (``[name]``): a person's name after an honorific (``Mr``, ``Mrs``, ``Ms``, ``Mx``, ``Dr``, ``Mme``, ``Mlle``,
  ``Herr``, ``Frau``; upper-case ``MR`` / ``MRS`` too; not upper-case ``MS``, a ship prefix: "MS Nordwind"), unless the
  name run or the word after it is a place noun ("Dr. Sun Yat-sen Memorial", "Mr. Bean statue", "Ms. Thu's homestay"),
  after a traveller / contact field label
  (``Traveller name:``, ``Lead guest:``, ``Contact person:``, ``Booked by:``, ``Họ tên:`` ...; a bare ``Name:`` is left
  alone, it names tours and hotels as often as people), the value of a JSON-like name key
  (``"traveller_name": "..."``), and an airline-style ``SURNAME/GIVEN MR`` record. Words are taken while they start
  with a capital (or are an initial), at most four.
  ``Miss`` and ``Sir`` are left out on purpose: "Don't Miss Lantern Bay" is a heading, not a person;
- ``ADDRESS`` (``[address]``): the rest of the field after a personal address label (``Home address:``, ``Postal
  address:``, ``Billing address:``, ``Địa chỉ nhà:`` ...), the value of an address JSON key (``home_address``,
  ``address_line1`` ...), and a street address with a house number (``Apt 4, 88 Harbour Road, Easton 2041``, ``số 12
  ngõ 34 phố Hoa``) ONLY in a personal context: an apartment / flat prefix, a delivery or residence lead-in right before
  it ("ship the vouchers to", "lives at", "her home address is", "giao vé tới", "nhà ở"), or a traveller / contact
  field label earlier on the same line. A bare street address is a hotel, a restaurant or a tour stop ("La Siesta
  Hotel, 94 Lantern Street", "Hike the 12 Apostles Way"), never redacted. A street name with no house number ("Pub
  Street") is a place, and so is a number that a ``Day`` / ``Night`` / ``Room`` ... word owns ("Day 5 Harbour Road") or
  that counts hours, days, miles ... ("3 Hour Drive"); ``St`` before a capitalised word is Saint ("2 St. Petersburg");
- ``NATIONAL_ID`` (``[national_id]``): a US SSN shape (``123-45-6789``), a UK NI number, a Singapore NRIC / FIN, and an
  id with letters after an id cue (``ID card no: X1234567Z``, ``NRIC``, ``Aadhaar``, ``căn cước`` ...);
- ``PASSPORT`` (``[passport]``): a passport number after a cue even when spaced or with ``is`` (``Passport number is
  AB 123 4567``), and the machine-readable zone of a passport (``P<UTO...``). A cue token that is an amount or a
  measure ("Passport: 1 200 000 VND") is not an id.

Pure: no I/O, no logging of values; :func:`find` returns spans only. The trap set
(``tests/fixtures/aa1352_pii_traps.json``) holds the cases each detector must catch and the clean tour texts every
detector must leave alone.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable, Optional

KINDS = ("NAME", "ADDRESS", "NATIONAL_ID", "PASSPORT")
LABELS = {"NAME": "[name]", "ADDRESS": "[address]", "NATIONAL_ID": "[national_id]", "PASSPORT": "[passport]"}
# Highest priority first: an overlap keeps the earlier kind (an address line that holds a name stays one address).
_PRIORITY = {"PASSPORT": 0, "NATIONAL_ID": 1, "ADDRESS": 2, "NAME": 3}
# The most words a name match takes: a given name, two middle names, a family name.
MAX_NAME_WORDS = 4  # technical-constant: the shape of a personal name, not a policy value


@dataclass(frozen=True)
class Span:
    start: int
    end: int
    kind: str


# ── names ───────────────────────────────────────────────────────────────────────────────────────────────────────────

# Case-sensitive on purpose: "mr" in running text is not an honorific, and "Dr" only before a capital.
_HONORIFIC = re.compile(r"(?<![\w.])(?:Mr|Mrs|Ms|Mx|Dr|Mme|Mlle|Herr|Frau|MR|MRS|MSTR)\.?[ \t]+(?=\S)")
_NAME_LABEL = re.compile(
    r"(?i:\b(?:full[ _]name|name of (?:the )?(?:guest|traveller|traveler|passenger|client|customer)"
    r"|travell?er(?:'s)?[ _]name|guest(?:'s)?[ _]name|passenger(?:'s)?[ _]name|pax[ _]name|lead[ _](?:guest|passenger"
    r"|travell?er|name)|contact[ _](?:name|person)|customer[ _]name|client[ _]name|booked[ _]by|booking[ _]name"
    r"|booker[ _]name|first[ _]name|last[ _]name|surname|given[ _]names?|family[ _]name|card ?holder(?:[ _]name)?"
    r"|emergency[ _]contact))"
    r"|\b(?:[Hh]ọ (?:và )?tên|[Tt]ên khách(?: hàng)?|[Nn]gười liên hệ)",
)
_LABEL_SEP = re.compile(r"[\"']?[ \t]*[:=\-][ \t]*[\"']?[ \t]*")
_NAME_KEY_VALUE = re.compile(
    r"(?i)[\"'](?:travell?er|guest|passenger|pax|contact|customer|client|lead|full|first|last|given|family|sur|booker"
    r"|holder|emergency_contact)_?name[\"'][ \t]*:[ \t]*[\"']([^\"'\n]{1,80})[\"']"
)
_PNR_NAME = re.compile(
    r"\b[A-Z]{2,}(?:[ -][A-Z]{2,})?/[A-Z]{2,}(?:[ -][A-Z]{2,})*[ ]?(?:MR|MRS|MS|MSTR|MISS|CHD|INF)\b"
)
_NAME_WORD = re.compile(r"(?:[^\W\d_]\.|[^\W\d_][^\W\d_'’-]*(?:['’-][^\W\d_]+)*)")
# A name run (or the word right after it) holding one of these names a place after a person, not the person:
# "Dr. Sun Yat-sen Memorial", "Mr. Bean statue", "Ms. Thu's homestay". Lower case; a possessive 's is dropped first.
_PLACE_NOUNS = frozenset({
    "memorial", "hall", "museum", "statue", "temple", "pagoda", "shrine", "church", "cathedral", "mosque", "tomb",
    "mausoleum", "monument", "palace", "citadel", "fort", "tower", "bridge", "street", "road", "avenue", "lane", "park",
    "garden", "gardens", "square", "market", "homestay", "house", "guesthouse", "hotel", "resort", "lodge", "inn",
    "villa", "restaurant", "cafe", "café", "bar", "bistro", "kitchen", "shop", "store", "bakery", "farm", "village",
    "school", "library", "gallery", "theatre", "theater", "stadium", "station", "pier", "spa", "beach", "island", "bay",
    "lake", "cave", "falls", "trail", "centre", "center"})
# Capitalised words that open a field value that is not a name ("Booked by: The agency desk"); first word only.
_NOT_NAME = frozenset({"The", "A", "An", "Our", "Your", "This", "Tour", "Hotel", "Day", "Trip", "N/A", "None", "Not",
                       "Unknown", "TBA", "TBC", "And", "Or"})


def _name_words(text: str, pos: int) -> int:
    """End of the run of name words starting at ``pos`` (``pos`` when the first word is not a name word). Words are
    separated by single spaces or tabs; a lower-case word, a digit or punctuation ends the run."""
    end, count, i = pos, 0, pos
    while count < MAX_NAME_WORDS:
        m = _NAME_WORD.match(text, i)
        if not m:
            break
        word = m.group(0)
        if not word[0].isupper() or (count == 0 and word in _NOT_NAME):
            break
        end, count = m.end(), count + 1
        nxt = i = m.end()
        while nxt < len(text) and text[nxt] in " \t":
            nxt += 1
        if nxt == i or nxt - i > 2:
            break
        i = nxt
    return end


_NEXT_WORD = re.compile(r"[ \t]+([^\W\d_][\w'’-]*)")


def _bare(word: str) -> str:
    word = word.lower()
    for tail in ("'s", "’s"):
        if word.endswith(tail):
            return word[: -len(tail)]
    return word


def _names_a_place(text: str, start: int, end: int) -> bool:
    """True when the name run ``text[start:end]`` or the word right after it is a place noun."""
    words = [_bare(w) for w in text[start:end].split()]
    nxt = _NEXT_WORD.match(text, end)
    if nxt:
        words.append(_bare(nxt.group(1)))
    return any(w in _PLACE_NOUNS for w in words)


# "Dr" is also the street type Drive: "88 Marine Dr Singapore", "the hotel on East Coast Dr Sydney". A "Dr" right after
# a house number and capitalised words, or after capitalised words that follow a lower-case word mid-sentence, ends a
# street name, so the capitalised word after it is a city, not a doctor's name. A sentence-initial word ("Meet Dr Lena")
# or a title ("Prof Dr Lena") before it keeps the title reading.
_CAP_WORD = r"[^\W\d_a-z][\w'’-]*"
_DRIVE_AFTER_HOUSE = re.compile(r"(?<![\w.,/:#-])\d{1,5}[A-Za-z]?(?:/\d{1,4}[A-Za-z]?)?,?[ \t]+(?:" + _CAP_WORD
                                + r"[ \t]+){1,4}$")
_DRIVE_MID_SENTENCE = re.compile(r"\b[a-z][\w'’-]*,?[ \t]+(?:" + _CAP_WORD + r"[ \t]+){0,2}(" + _CAP_WORD
                                 + r")[ \t]+$")
_TITLES_BEFORE_DR = frozenset({"Prof", "Professor", "Assoc", "Associate", "Sir", "Lady", "Rev", "Reverend", "Captain",
                               "Capt", "Hon", "Mr", "Mrs", "Ms", "Mx"})
_DRIVE_REACH = 80  # technical-constant: how far back on the line the street words before "Dr" are read


def _street_drive(text: str, m: re.Match[str]) -> bool:
    """True when the honorific match ``m`` is the street type "Dr" (Drive), not the title Doctor."""
    if not text.startswith("Dr", m.start()):
        return False
    line_start = text.rfind("\n", 0, m.start()) + 1
    before = text[max(line_start, m.start() - _DRIVE_REACH):m.start()]
    if _DRIVE_AFTER_HOUSE.search(before):
        return True
    mid = _DRIVE_MID_SENTENCE.search(before)
    return bool(mid and mid.group(1).rstrip(".") not in _TITLES_BEFORE_DR)


def _names(text: str) -> list[Span]:
    out: list[Span] = []
    for m in _HONORIFIC.finditer(text):
        if _street_drive(text, m):
            continue
        end = _name_words(text, m.end())
        if end > m.end() and not _names_a_place(text, m.end(), end):
            out.append(Span(m.end(), end, "NAME"))
    for m in _NAME_LABEL.finditer(text):
        sep = _LABEL_SEP.match(text, m.end())
        if not sep:
            continue
        start = sep.end()
        title = _HONORIFIC.match(text, start)          # "Contact person: Dr. Lena Okafor"
        start = title.end() if title else start
        end = _name_words(text, start)
        if end > start:
            out.append(Span(start, end, "NAME"))
    for m in _NAME_KEY_VALUE.finditer(text):
        value = m.group(1)
        if any(c.isalpha() for c in value) and not value.startswith("["):
            out.append(Span(m.start(1), m.end(1), "NAME"))
    out += [Span(m.start(), m.end(), "NAME") for m in _PNR_NAME.finditer(text)]
    return out


# ── addresses ───────────────────────────────────────────────────────────────────────────────────────────────────────

_ADDRESS_LABEL = re.compile(
    r"(?i:\b(?:home|postal|mailing|billing|residential|permanent|street|delivery|shipping|correspondence|private"
    r"|current) address)"
    r"|\b[Đđ]ịa chỉ (?:nhà|thường trú|tạm trú|liên hệ|nhận hàng)|\b[Nn]ơi ở(?: hiện (?:nay|tại))?"
)
_ADDRESS_KEY_VALUE = re.compile(
    r"(?i)[\"'](?:(?:home|postal|mailing|billing|street|residential|permanent|shipping)_?address|address_?line_?\d)"
    r"[\"'][ \t]*:[ \t]*[\"']([^\"'\n]{3,160})[\"']"
)
_FIELD_END = re.compile(r"[\n;|]|$")
_STREET_TYPES = (r"Street|St(?!\.?[ \t]+[^\W\d_a-z])|Road|Rd|Avenue|Ave|Lane|Ln|Boulevard|Blvd|Drive|Dr"
                 r"|Court|Ct|Way|Place|Terrace|Crescent"
                 r"|Close|Parade|Highway|Hwy|Strasse|Straße|Rue|Calle|Jalan|Soi|Thanon")
_CAP = r"[^\W\d_a-z][\w'’-]*"
# The words that own a number in a tour text ("Day 5 Harbour Road" is a day, not a house number).
_NUMBER_OWNERS = ("Day", "day", "DAY", "Days", "days", "Night", "night", "Nights", "nights", "Stop", "stop", "Room",
                  "room", "Km", "km", "KM", "Route", "route", "No", "no", "Gate", "gate", "Pier", "pier", "Bus", "bus",
                  "Platform", "Terminal", "Level", "level", "Floor", "floor", "Step", "step", "Option", "Hole", "Top",
                  "top", "Ward", "ward", "District", "district")
_OWNER_BEFORE = "".join(f"(?<!{w} )" for w in _NUMBER_OWNERS)
# A number that counts something is not a house number ("3 Hour Drive", "4 Day Road Trip", "12 Apostles Way").
_COUNTED = (r"(?!(?i:hours?|hrs?|minutes?|mins?|days?|nights?|weeks?|months?|years?|miles?|kms?|meters?|metres?"
            r"|lakes|apostles|people|persons?|pax|guests?|stars?|islands|rooms)\b)")
_TAIL = (r"(?:,[ \t]*" + _CAP + r"(?:[ \t]+" + _CAP + r"){0,2}){0,3}"
         r"(?:,?[ \t]+(?:[A-Z]{2,3}[ \t]+)?\d{4,6}(?:-\d{4})?(?!\d)"
         r"|,?[ \t]+[A-Z]{1,2}\d[A-Z\d]?[ \t]?\d[A-Z]{2}\b)?")
_STREET = re.compile(
    r"(?:\b(?P<unit>Apt|Apartment|Unit|Flat|Suite)\.?[ \t]*\w{1,5},?[ \t]+)?"
    + _OWNER_BEFORE
    + r"(?<![\w.,/:#-])\d{1,5}[A-Za-z]?(?:/\d{1,4}[A-Za-z]?)?,?[ \t]+" + _COUNTED + r"(?:" + _CAP + r"[ \t]+){1,4}"
    r"(?:" + _STREET_TYPES + r")\b\.?" + _TAIL
)
_VN_STREET_WORD = r"(?:đường|Đường|phố|Phố|ngõ|Ngõ|ngách|Ngách|hẻm|Hẻm|kiệt|Kiệt)"
_VN_ADMIN = (r"(?:phường|Phường|quận|Quận|huyện|Huyện|xã|Xã|thị trấn|Thị trấn|tỉnh|Tỉnh|thành phố|Thành phố"
             r"|TP\.?|P\.|Q\.)")
_VN_STREET = re.compile(
    r"(?:\b[Ss]ố(?:[ \t]+nhà)?[ \t]*)?(?<![\w.,/:#-])\d{1,4}[A-Za-z]?(?:/\d{1,4}[A-Za-z]?)*,?[ \t]+"
    r"(?:" + _VN_STREET_WORD + r"[ \t]+\d{0,4}[ \t]*)+"
    r"(?:[^\W\d_][\w'’-]*(?:[ \t]+[^\W\d_][\w'’-]*){0,3})?"
    r"(?:,[ \t]*" + _VN_ADMIN + r"[ \t]*[\w'’ \t-]{1,30}?(?=,|\.|\n|$)){0,3}"
)


# What makes a street address personal (see the module docstring): a lead-in right before it, ...
_PERSONAL_LEADIN = re.compile(
    r"(?:(?i:\b(?:ship|send|deliver|post|mail|courier|forward)\w*\b[^\n.;:!?]{0,40}?\bto"
    r"|\b(?:lives?|living|resides?|residing)[ \t]+(?:at|in|on)"
    r"|\b(?:my|his|her|their|our|the guest's|the client's|the customer's)[ \t]+(?:home[ \t]+|postal[ \t]+"
    r"|mailing[ \t]+|own[ \t]+)?address(?:[ \t]+is)?)"
    r"|\b[Gg](?:iao|ửi)(?:[ \t]+[^\W\d_]+){0,3}?[ \t]+(?:tới|đến|về)"
    r"|\b(?:[Ss]ống|[Cc]ư trú|[Nn]hà(?: riêng)?)[ \t]+(?:ở|tại))[ \t,:]*$"
)
_LEADIN_REACH = 80  # technical-constant: how far back on the line a lead-in may start
_PERSONAL_UNITS = frozenset({"Apt", "Apartment", "Flat"})


def _personal(text: str, m: re.Match[str]) -> bool:
    """... an apartment / flat prefix in the match, or a traveller / contact field label earlier on the line."""
    if m.groupdict().get("unit") in _PERSONAL_UNITS:
        return True
    line_start = text.rfind("\n", 0, m.start()) + 1
    before = text[line_start:m.start()]
    return bool(_PERSONAL_LEADIN.search(before[-_LEADIN_REACH:]) or _NAME_LABEL.search(before))


def _addresses(text: str) -> list[Span]:
    out: list[Span] = []
    for m in _ADDRESS_LABEL.finditer(text):
        sep = _LABEL_SEP.match(text, m.end())
        if not sep:
            continue
        end = _FIELD_END.search(text, sep.end()).start()
        value_end = len(text[sep.end():end].rstrip(" \t.,\"'"))
        if value_end > 0:
            out.append(Span(sep.end(), sep.end() + value_end, "ADDRESS"))
    for m in _ADDRESS_KEY_VALUE.finditer(text):
        if not m.group(1).startswith("["):
            out.append(Span(m.start(1), m.end(1), "ADDRESS"))
    for rx in (_STREET, _VN_STREET):
        for m in rx.finditer(text):
            value = m.group(0).rstrip(" \t,")
            if any(c.isalpha() for c in value) and _personal(text, m):
                out.append(Span(m.start(), m.start() + len(value), "ADDRESS"))
    return out


# ── national ids and passports ──────────────────────────────────────────────────────────────────────────────────────

_SSN = re.compile(r"(?<![\w-])\d{3}-\d{2}-\d{4}(?![\w-])")
_UK_NINO = re.compile(
    r"(?<![A-Za-z0-9])[A-CEGHJ-PR-TW-Z][A-CEGHJ-NPR-TW-Z][ ]?\d{2}[ ]?\d{2}[ ]?\d{2}[ ]?[A-D](?![A-Za-z0-9])"
)
_NRIC = re.compile(r"(?<![A-Za-z0-9])[STFGM]\d{7}[A-Z](?![A-Za-z0-9])")
# An upper-case token of letters and digits, single spaces or dashes inside (the scoped (?i:) keeps cues case-free).
_ID_TOKEN = r"([A-Z0-9](?:[A-Z0-9]|[ -](?=[A-Z0-9])){4,19})(?![A-Za-z0-9])"
_CUE_TAIL = r"(?:[ \t]+(?i:no\.?|number|num|#|nr\.?|số))?[ \t]*(?:(?i:is|was)[ \t]+|[:#.\-][ \t]*)?"
_ID_AFTER_CUE = re.compile(
    r"(?i:\b(?:id card|national id|identity card|identity number|id number|id no|personal id|nric|fin|aadhaar|aadhar"
    r"|mykad|ktp|nik|dni|nie|cccd|cmnd)|\b[Cc]ăn cước(?: công dân)?|\b[Cc]hứng minh(?: nhân dân| thư)?)\b"
    + _CUE_TAIL + _ID_TOKEN
)
_PASSPORT_AFTER_CUE = re.compile(r"(?i:\b(?:passport|ho chieu)|\b[Hh]ộ chiếu)\b" + _CUE_TAIL + _ID_TOKEN)
_MRZ = re.compile(r"\bP<[A-Z]{3}[A-Z<]{10,}|(?<![A-Z0-9<])[A-Z0-9<]{9}\d[A-Z]{3}\d{6}\d[MFX<]\d{6}\d[A-Z0-9<]*")
_MIN_ID_DIGITS = 5  # technical-constant: a cue token with fewer digits is a word ("ID card copy"), not a number
# A number with a currency or a unit next to it is an amount or a measure, never an id ("passport: 1 200 000 VND").
_UNIT_WORDS = frozenset({"VND", "USD", "EUR", "AUD", "SGD", "THB", "GBP", "JPY", "DONG", "KM", "KG"})
_UNIT_AFTER = re.compile(r"[ \t]*(?:(?i:vnd|usd|us\$|eur|aud|sgd|thb|gbp|jpy|dong|đồng|km|kg|steps|pages|years|months"
                         r"|days|people|pax)\b|[đ₫$€£%])")
_UNIT_BEFORE = re.compile(r"(?:(?i:vnd|usd|eur|aud|sgd|thb|gbp)|[$€£₫])[ \t]*$")


def is_amount(text: str, start: int, end: int) -> bool:
    """True when the number ``text[start:end]`` is an amount or a measure: a currency or unit word inside it, or a
    currency / unit right before or after it."""
    if any(w.upper() in _UNIT_WORDS for w in re.split(r"[ \t-]+", text[start:end])):
        return True
    return bool(_UNIT_AFTER.match(text, end) or _UNIT_BEFORE.search(text[max(0, start - 6):start]))


def _after_cue(rx: re.Pattern[str], kind: str, text: str) -> Iterable[Span]:
    for m in rx.finditer(text):
        token = m.group(1).rstrip(" -")
        end = m.start(1) + len(token)
        if sum(c.isdigit() for c in token) >= _MIN_ID_DIGITS and not is_amount(text, m.start(1), end):
            yield Span(m.start(1), end, kind)


def _ids(text: str) -> list[Span]:
    out = [Span(m.start(), m.end(), "NATIONAL_ID") for rx in (_SSN, _UK_NINO, _NRIC) for m in rx.finditer(text)]
    out += _after_cue(_ID_AFTER_CUE, "NATIONAL_ID", text)
    out += _after_cue(_PASSPORT_AFTER_CUE, "PASSPORT", text)
    out += [Span(m.start(), m.end(), "PASSPORT") for m in _MRZ.finditer(text)]
    return out


# ── all together ────────────────────────────────────────────────────────────────────────────────────────────────────

_BRACKET_LABEL = re.compile(r"\[[a-z_]{2,20}\]|\[Filtered\]")


def find(text: str, kinds: Optional[Iterable[str]] = None) -> list[Span]:
    """Every match of the ``kinds`` (default: all), non-overlapping, sorted by position. A span that would swallow a
    bracket label of an earlier pass (``[email]``) is cut before it, so the label stays readable."""
    if not text:
        return []
    want = set(KINDS if kinds is None else kinds)
    spans: list[Span] = []
    if "NAME" in want:
        spans += _names(text)
    if "ADDRESS" in want:
        spans += _addresses(text)
    if want & {"NATIONAL_ID", "PASSPORT"}:
        spans += [s for s in _ids(text) if s.kind in want]
    return _resolve(_trim_labels(text, spans))


def _trim_labels(text: str, spans: list[Span]) -> list[Span]:
    out = []
    for s in spans:
        end = s.end
        for lab in _BRACKET_LABEL.finditer(text, s.start, s.end):
            end = lab.start()
            break
        value = text[s.start:end].rstrip(" \t,;:-")
        if value and any(c.isalnum() for c in value):
            out.append(Span(s.start, s.start + len(value), s.kind))
    return out


def _resolve(spans: list[Span]) -> list[Span]:
    spans = sorted(spans, key=lambda s: (_PRIORITY[s.kind], -(s.end - s.start), s.start))
    chosen: list[Span] = []
    for s in spans:
        if all(s.end <= c.start or s.start >= c.end for c in chosen):
            chosen.append(s)
    return sorted(chosen, key=lambda s: s.start)


__all__ = ["KINDS", "LABELS", "MAX_NAME_WORDS", "Span", "find", "is_amount"]
