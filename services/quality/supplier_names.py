"""AA-1492 — the names a tour's own supplier goes by, from ``raw_tours.provider`` (the sheet's Provider cell). Pure.

The cell is free text: "Lanka Trails Ltd", "Amber Fox DMC (Amber Fox Holding Co.) – agent rate sheet". The names read
from it, longest first:

- the cell as written, and the name before a bracket or a dash;
- a second company name in the brackets (it ends with a business word: "... Tours", "... Co.");
- the short form: the name without its trailing business words ("Amber Fox DMC" → "Amber Fox"), a country behind them
  included ("Mossfen Travel Laos" → "Mossfen").

A short form is kept only when it can be told apart from ordinary words: never only places and business words
("Laos Travel" has none), and a single word needs ``min_chars`` letters (setting
``cis.content.internal_data.supplier_short_name_min_chars``). It matches with its capitals only ("Amber Fox", "AMBER
FOX", never "amber fox"); a full name matches in any case. A venue ("Old Fort Museum") is a place a page may name, so it
counts only when the text repeats the whole cell.
"""
from __future__ import annotations

import re
from typing import NamedTuple, Optional

BUSINESS_WORDS = frozenset("""
travel travels tour tours tourism tourist trip trips trek treks trekking dmc holiday holidays vacation vacations journey
journeys voyage voyages expedition expeditions adventure adventures safari safaris excursion excursions cruise cruises
company co corp corporation inc incorporated ltd limited llc llp plc pte pvt pty sdn bhd jsc pt cv gmbh sa sarl kk group
holding holdings agency agent agents operator operators service services international global worldwide enterprise
enterprises solutions p and & the of
""".split())
GEO_WORDS = frozenset("""
asia asian asean indochina southeast east west north south eastern western northern southern central vietnam vietnamese
viet nam laos lao cambodia cambodian khmer thailand thai myanmar burma malaysia malaysian borneo sabah sarawak indonesia
indonesian bali java jakarta singapore philippines philippine brunei india indian nepal nepali bhutan sri lanka ceylon
maldives bangladesh pakistan china chinese tibet taiwan hong kong macau japan japanese korea korean mongolia mongolian
hanoi saigon bangkok kathmandu himalaya himalayan himalayas mekong
hue danang nang hoi an sapa dalat halong phu quoc luang prabang vientiane siem reap angkor phnom penh
chiang mai rai phuket krabi samui isaan pattaya yangon mandalay bagan inle kuala lumpur penang langkawi melaka
lombok flores komodo sumatra sulawesi yogyakarta ubud manila cebu palawan luzon visayas mindanao boracay
delhi mumbai kolkata chennai goa kerala rajasthan ladakh kashmir sikkim agra jaipur varanasi assam gujarat punjab
pokhara everest annapurna mustang langtang kailash thimphu paro punakha bumthang colombo kandy galle ella jaffna
dhaka lahore karachi islamabad hunza gilgit baltistan karakoram skardu
beijing shanghai guangzhou yunnan sichuan guilin chengdu lhasa taipei ulaanbaatar gobi altai seoul busan jeju
okinawa okinawan hokkaido kyushu honshu shikoku kansai kyoto osaka tokyo nara hiroshima nagasaki sapporo fukuoka
""".split())
PLAIN_WORDS = frozenset("""
nature discovery explore explorer explorers classic royal golden green blue wild local active happy magic magical
paradise heritage culture cultural summit ocean island islands mountain mountains river world plaza century quiet
premium luxury your my our new best great grand luminous beauty beautiful smile star sun sunrise sunset lotus orchid
dragon tiger elephant bamboo
""".split())
VENUE_WORDS = frozenset("""
park museum temple pagoda monastery palace castle fort market garden gardens zoo sanctuary reserve cave caves beach lake
waterfall hotel resort lodge homestay village school foundation center centre
""".split())

_SPLIT_RE = re.compile(r"\s+[–—|-]\s+|\s*[(（,|:;]\s*|\n")
_BRACKET_RE = re.compile(r"[(（]([^()（）]{3,120})[)）]")


class SupplierName(NamedTuple):
    text: str
    short: bool       # a short form: matches only with its capitals


def _words(name: str) -> list[str]:
    return [w for w in (t.strip(".,'’\"&") for t in name.split()) if w]


def _all_in(words: list[str], *sets: frozenset) -> bool:
    return all(any(w.lower() in s for s in sets) for w in words)


def _venue(words: list[str]) -> bool:
    return bool(words) and words[-1].lower() in VENUE_WORDS


def _short_of(name: str, min_chars: int) -> Optional[str]:
    tokens = name.split()
    bare = [t.strip(".,'’\"&").lower() for t in tokens]

    def cut_business(n: int) -> int:
        while n and (not bare[n - 1] or bare[n - 1] in BUSINESS_WORDS):
            n -= 1
        return n

    end = cut_business(len(tokens))
    if 1 < end <= len(tokens) and bare[end - 1] in GEO_WORDS and bare[end - 2] in BUSINESS_WORDS:
        end = cut_business(end - 1)                          # "Mossfen Travel Laos" → "Mossfen"
    words = _words(" ".join(tokens[:end]))
    if not words or end == len(tokens) or _all_in(words, BUSINESS_WORDS, GEO_WORDS, PLAIN_WORDS) or _venue(words):
        return None
    if len(words) == 1 and len(words[0]) < min_chars:
        return None
    return " ".join(tokens[:end]).strip(" .,&")


def supplier_names(provider: Optional[str], min_chars: int) -> tuple[SupplierName, ...]:
    """The names of one Provider cell, longest first; () for an empty one."""
    cell = " ".join((provider or "").split())
    if len(cell) < 3:
        return ()
    full = [cell]
    head = _SPLIT_RE.split(cell, maxsplit=1)[0].strip(" .,")
    for name, needs_business in [(head, False)] + [(m.strip(), True) for m in _BRACKET_RE.findall(cell)]:
        words = _words(name)
        if (len(name) < 3 or _venue(words) or _all_in(words, GEO_WORDS, PLAIN_WORDS)
                or needs_business and (len(words) < 2 or len(words) > 6 or words[-1].lower() not in BUSINESS_WORDS)
                or len(words) == 1 and len(words[0]) < min_chars):
            continue
        full.append(name)
    out = {n.lower(): SupplierName(n, False) for n in full}
    for name in full[1:]:
        short = _short_of(name, min_chars)
        if short:
            out.setdefault(short.lower(), SupplierName(short, True))
    return tuple(sorted(out.values(), key=lambda n: -len(n.text)))


def _pattern(name: SupplierName) -> re.Pattern:
    body = r"\s+".join(re.escape(w) for w in name.text.split())
    return re.compile(rf"(?<!\w){body}(?!\w)", re.I)


def _capitalised(found: str) -> bool:
    return all(not w[0].islower() for w in found.split())


def find_names(text: str, names: tuple[SupplierName, ...]) -> list[re.Match]:
    """Where ``text`` names the supplier: the longest name first, never two matches over the same characters."""
    out: list[re.Match] = []
    for name in names:
        for m in _pattern(name).finditer(text or ""):
            if (not name.short or _capitalised(m.group(0))) and not any(
                    m.start() < o.end() and o.start() < m.end() for o in out):
                out.append(m)
    return sorted(out, key=lambda m: m.start())


__all__ = ["SupplierName", "find_names", "supplier_names"]
