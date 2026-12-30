"""AA-1492 — what must never leave CIS on a tour page: the supplier's own name, contacts and net price wording. Pure.

:func:`scan` reads the finished page (generated_content ``aa_*`` / ``seo_*``) and the source cells the catalog serves as
the supplier wrote them (:data:`SOURCE_CELLS`, the raw columns of ``catalog._live_tour``). A finding names the cell and
the kind; the matched text stays in :attr:`Finding.found` for the fingerprint and is never logged or stored.

The wording is narrower than the one of a price cell (services/reference_price/parse.py): in running text "mosquito net"
and "travel agent" are ordinary words, "net rate" and "agent rate" are not.
"""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Iterable, Mapping, NamedTuple, Optional

from services.quality.supplier_names import find_names, supplier_names
from services.reference_price.parse import CODES, SYMBOLS

SUPPLIER, EMAIL, PHONE, LINK, CONTACT, NET, RATES = (
    "supplier_name", "email", "phone", "web_link", "contact_wording", "net_price", "rate_table")
KIND_LABELS = {SUPPLIER: "the supplier's name", EMAIL: "an e-mail address", PHONE: "a phone number", LINK: "a web link",
               CONTACT: "a call to contact the supplier", NET: "net price wording", RATES: "a table of rates"}
PAGE_CELLS = {"aa_name": "Name", "aa_subtitle": "Subtitle", "aa_summary": "Summary", "aa_description": "Description",
              "aa_highlights": "Highlights", "aa_itineraries": "Itinerary", "mobile_card_text": "Mobile card text",
              "seo_title": "SEO title", "seo_meta": "SEO description", "og_tags": "Social tags"}
SOURCE_CELLS = {"inclusions": "Includes", "exclusions": "Excludes", "activities": "Activities",
                "group_size": "Group size", "best_time_to_go": "Best time to go", "duration": "Duration"}

_EMAIL_RE = re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.]+\b")
_LINK_RE = re.compile(r"https?://\S+|\bwww\.\S+|(?<![\w@.])(?:[A-Za-z0-9][A-Za-z0-9-]{1,62}\.)+(?:com|net|org)\b"
                      r"(?:\.[a-z]{2}\b)?", re.I)
# International with +, or a national number that starts with 0 (8 digits or more), or any number behind a phone word.
_PHONE_RE = re.compile(r"(?<![\w.])\+\d(?:[ \t().-]{0,2}\d){7,13}(?!\w)"
                       r"|(?<![\w.,])(?=\(?0(?:\D{0,2}\d){7})\(?0\d{1,4}\)?[ \t.-]{1,2}"
                       r"\d{3,8}(?:[ \t.-]\d{3,4}){0,2}(?!\w)"
                       r"|(?<![\w.,])0\d{8,11}(?!\w)"
                       r"|\b(?:tel|telephone|phone|mobile|hotline|whats\s?app|zalo|viber|fax)\b[^\w\n]{0,4}"
                       r"(?:no\.?|number)?[^\w\n]{0,4}\(?\d(?:[ \t().-]{0,2}\d){5,13}", re.I)
_CONTACT_RE = re.compile(r"\b(?:contact|call|e-?mail|message|write\s+to)\s+(?:us|our\s+(?:office|team|sales|staff)|"
                         r"the\s+(?:operator|supplier))\b|\b(?:whats\s?app|wechat|viber)\b|"
                         r"\b(?:tel|telephone|phone|fax|e-?mail)\s*:", re.I)
# A net price in either order: "USD 40 net", "40 USD (net)", "$40 pp net", "net: USD 40", "Price: net". A net to sleep
# under, to fish or to play with is none.
_SEP = r"[\s\u00a0\u2010-\u2015-]+"
_GAP = r"\s{0,3}"
_CUR = ("(?:" + "|".join(re.escape(s) for s, _ in SYMBOLS)
        + r"|(?<![a-z])(?:" + "|".join(sorted(CODES)) + r"|dollars?|euros?|baht|ringgit|rupees?)(?![a-z]))")
_AMOUNT = r"\d(?:[\d.,]*\d)?(?:\s?[-\u2013/]\s?\d(?:[\d.,]*\d)?)?"
_NET = (r"(?<!mosquito[\s-])(?<!fishing[\s-])(?<!insect[\s-])(?<!bed[\s-])(?<!safety[\s-])(?<!volleyball[\s-])"
        r"(?<!badminton[\s-])\bnet\b(?!\s+(?:fishing|rental|hire|bag))")
_NET_RE = re.compile(
    r"\bnett\b|\bb2b\b"
    rf"|{_NET}\s+(?:price|rate|cost|tariff|per|amount)s?\b"
    rf"|{_NET}{_GAP}[:=(\u2013-]?{_GAP}{_CUR}|{_NET}{_GAP}[:=]{_GAP}\d"
    rf"|(?:{_CUR}{_GAP}{_AMOUNT}|(?<![\w.,]){_AMOUNT}{_GAP}{_CUR})"
    rf"(?:{_GAP}(?:/|per\b)?{_GAP}(?:person|pax|adult|guest|group|pp)\b)?{_GAP}[(\[:=/\u2013-]?{_GAP}{_NET}"
    rf"|\b(?:price|rate|cost|tariff)s?{_GAP}(?:[:=(\u2013-]|\b(?:is|are)\b)?{_GAP}{_NET}"
    r"|\b(?:agents?|agency|trade|wholesale|contract(?:ed)?)(?:['’]s)?\s+(?:net\s+)?(?:rate|price|cost|tariff)s?\b"
    rf"|\bnot{_SEP}(?:to{_SEP}be{_SEP}|for{_SEP})(?:re-?)?publi|\bnon{_SEP}publi|\bdo{_SEP}not{_SEP}(?:re-?)?publish"
    rf"|\binternal{_SEP}(?:use{_SEP})?only\b|\bcommission(?:s|able)?\b|\bfyi{_SEP}only\b", re.I)
# Four or more amounts in a row: the rows of a rate sheet pasted into a text cell ("1 pax 2-3 pax ... 240 180 150 120").
_RATES_RE = re.compile(r"(?<![\d.,:/-])(?:\d{2,4}[ \t|]+){4,}\d{2,4}(?![\d:/-])")
_PATTERNS = ((EMAIL, _EMAIL_RE), (LINK, _LINK_RE), (PHONE, _PHONE_RE), (CONTACT, _CONTACT_RE), (NET, _NET_RE),
             (RATES, _RATES_RE))


class Finding(NamedTuple):
    where: str        # version (the finished page) | source (a public source cell)
    cell: str         # the column
    kind: str
    found: str        # the matched text: never logged, stored or returned

    @property
    def label(self) -> str:
        return PAGE_CELLS.get(self.cell) or SOURCE_CELLS.get(self.cell) or self.cell


def _strings(value: Any) -> Iterable[str]:
    if isinstance(value, Mapping):
        for v in value.values():
            yield from _strings(v)
    elif isinstance(value, (list, tuple)):
        for v in value:
            yield from _strings(v)
    elif value is not None:
        yield str(value)


def cell_text(value: Any) -> str:
    """A column as text; a jsonb column may arrive as its JSON text (no codec on most connections)."""
    if isinstance(value, str) and value[:1] in "[{":
        try:
            value = json.loads(value)
        except ValueError:
            pass
    return "\n".join(_strings(value))


def scan_text(where: str, cell: str, text: str, names: tuple) -> list[Finding]:
    out = [Finding(where, cell, SUPPLIER, m.group(0)) for m in find_names(text, names)]
    for kind, rx in _PATTERNS:
        out += [Finding(where, cell, kind, m.group(0)) for m in rx.finditer(text)]
    return out


def scan(row: Mapping[str, Any], *, provider: Optional[str], short_min: int,
         cells: Optional[Iterable[str]] = None) -> list[Finding]:
    """The findings of a row that carries (some of) the page columns and the source cells, in reading order."""
    names = supplier_names(provider, short_min)
    wanted = set(cells) if cells is not None else None
    out: list[Finding] = []
    for where, columns in (("version", PAGE_CELLS), ("source", SOURCE_CELLS)):
        for cell in columns:
            if wanted is None or cell in wanted:
                out += scan_text(where, cell, cell_text(row.get(cell)), names)
    return out


def places(findings: Iterable[Finding]) -> list[tuple[str, str, str]]:
    """The distinct (where, cell, kind) of the findings, in order."""
    return list(dict.fromkeys((f.where, f.cell, f.kind) for f in findings))


def fingerprint(findings: Iterable[Finding]) -> str:
    """What exactly was found, as a digest: a person's approval covers these findings and no later one."""
    parts = sorted({"|".join((f.where, f.cell, f.kind, " ".join(f.found.lower().split()))) for f in findings})
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()[:32]


def describe(findings: Iterable[Finding]) -> str:
    """"Includes (source): a phone number; Itinerary: the supplier's name"."""
    by_cell: dict[tuple[str, str], list[str]] = {}
    for f in findings:
        kinds = by_cell.setdefault((f.where, f.label), [])
        if KIND_LABELS[f.kind] not in kinds:
            kinds.append(KIND_LABELS[f.kind])
    return "; ".join(f"{label}{' (source)' if where == 'source' else ''}: {', '.join(kinds)}"
                     for (where, label), kinds in by_cell.items())


__all__ = ["Finding", "KIND_LABELS", "PAGE_CELLS", "SOURCE_CELLS", "cell_text", "describe", "fingerprint", "places",
           "scan", "scan_text"]
