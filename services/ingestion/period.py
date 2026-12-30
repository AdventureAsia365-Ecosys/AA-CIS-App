"""AA-1490 — does the Period cell of an imported row lie in the past (the ``period_past`` check of row_checks.py)? Pure.

The check may keep a row from being saved, so a cell that can be read in two ways is not past.
"""
from __future__ import annotations

import re
from datetime import date
from typing import Any, Optional

# technical-constant: a dated period is far shorter; the patterns below take quadratic time on a long run of dots.
MAX_CHARS = 500
_MONTHS = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct",
                                       "nov", "dec"), start=1)}
_YEAR = r"20\d\d"
_DAY = r"\d{1,2}(?i:st|nd|rd|th)?"
# "may" in small letters is the verb more often than the month.
_MONTH = (r"\b(?:(?i:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|june?|july?|aug(?:ust)?|"
          r"sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)|May|MAY)\b")
_MONTH_RE = re.compile(rf"({_MONTH})(?:[\s.,-]*(?:{_DAY}\b)?[\s.,-]*({_YEAR})\b)?")
_NUMERIC_DATE_RE = re.compile(rf"\b(?:(\d{{1,2}})[/.-](\d{{1,2}})[/.-]({_YEAR})|({_YEAR})-(\d{{1,2}})-\d{{1,2}})\b")
_YEAR_RE = re.compile(rf"(?<!\d)({_YEAR})(?:\s?[-/\u2013]\s?(\d\d)(?!\d|[-/]))?(?!\d)")
# One whole date as a person writes it, with or without its year; a day and a month in figures only is "short".
_DATE = (rf"(?<!\d)(?:{_YEAR}-\d{{1,2}}-\d{{1,2}}\b|\d{{1,2}}[/.-]\d{{1,2}}[/.-]{_YEAR}\b|\d{{1,2}}[/.-]{_YEAR}\b"
         rf"|(?:{_DAY}[\s.-]*(?i:of\s+)?)?{_MONTH}(?:[\s.,-]*(?:{_DAY}\b)?[\s.,-]*{_YEAR}\b|\s*{_DAY}\b)?"
         rf"|{_YEAR}\b|(?P<short>\d{{1,2}}[/.]\d{{1,2}})(?![/.]?\d))")
_DATE_RE = re.compile(_DATE)
_FILLER = (r"(?:[\s:.,(-]|\b(?i:the|of|on|in|from|date|early|mid|middle|late|end|beginning|start|season|spring|summer|"
           r"autumn|fall|winter|q[1-4]|(?:mon|tues?|wed(?:nes)?|thu(?:rs)?|fri|sat(?:ur)?|sun)(?:day)?)\b)*")
_START_RE = re.compile(r"\b(?i:from|start(?:s|ing)?|effective|begin(?:s|ning)?|commenc(?:es|ing)|after|as\s+of|"
                       rf"open(?:s|ing)?)\b{_FILLER}{_DATE.replace('?P<short>', '?:')}")
_END_RE = re.compile(r"(?:\b(?i:to|until|till?|through|thru|ends?|ending|expir(?:es|y|ing)|before)\b"
                     rf"|[-\u2013\u2014]){_FILLER}$")
_OPEN_RE = re.compile(r"\byear[\s-]?round\b|\ball\s+(?:the\s+)?year\b|\bonwards?\b|\bany\s?time\b|\bon\s+request\b"
                      r"|\bsince\b|\bpresent\b|(?<!from )\bnow\b|\bongoing\b|\bfurther\s+notice\b"
                      rf"|{_YEAR}\s?\+|[-\u2013\u2014][\s.?\u2026]*$", re.I)
# "(updated 2025)" dates the text, not the tour.
_NOTE_RE = re.compile(r"\b(?i:updated?|revised|edited|checked|printed|published|brochure|version)\b"
                      rf"{_FILLER}{_DATE.replace('?P<short>', '?:')}")


def _starts_without_end(text: str) -> bool:
    """ "From March 2026": a start whose next date, if any, is not its end."""
    for start in _START_RE.finditer(text):
        rest = text[start.end():]
        following = _DATE_RE.search(rest)
        if following is None or not _END_RE.search(rest[:following.start()]):
            return True
    return False


def _month(written: str) -> Optional[int]:
    named = _MONTH_RE.search(written)
    if named:
        return _MONTHS[named[1][:3].lower()]
    numeric = _NUMERIC_DATE_RE.search(written)
    if not numeric:
        return None
    return int(numeric[5]) if numeric[4] else _later_month(numeric[1], numeric[2])


def _later_month(day: str, month: str) -> int:
    """03/09/2026 may be March or September: the later one."""
    return max((n for n in (int(day), int(month)) if n <= 12), default=12)


def _end_years(text: str, years: list[int]) -> Optional[list[int]]:
    """The years of the ranges that end in the year after their start ("October 2025 - April"); None when a range ends
    on a day written in figures without a year, which cannot be read."""
    dates, found = list(_DATE_RE.finditer(text)), []
    for first, last in zip(dates, dates[1:]):
        if not _END_RE.search(text[first.end():last.start()]):
            continue
        if last["short"]:
            return None
        begin, end = _month(first[0]), _month(last[0])
        if begin and end and end < begin and not re.search(_YEAR, last[0]):
            year = re.search(_YEAR, first[0])
            found.append((int(year[0]) if year else max(years)) + 1)
    return found


def period_is_past(text: Any, today: date) -> bool:
    """Does the Period cell name only dates before this month? Never past: a cell without a year, one that says the tour
    runs all year or gives a start and no end, a date of this month, and an unclear or very long cell."""
    text = str(text or "")
    if len(text) > MAX_CHARS:
        return False
    text = _NOTE_RE.sub(" ", text)
    years = [int(m[1]) for m in _YEAR_RE.finditer(text)]
    if not years or _OPEN_RE.search(text) or _starts_without_end(text):
        return False
    years += [int(m[1][:2] + m[2]) for m in _YEAR_RE.finditer(text) if m[2] and int(m[2]) == int(m[1][2:]) + 1]
    wrapped = _end_years(text, years)
    if wrapped is None:
        return False
    last_year = max(years + wrapped)
    if last_year != today.year:
        return last_year < today.year
    months = [_MONTHS[m[1][:3].lower()] for m in _MONTH_RE.finditer(text) if m[2] in (None, str(today.year))]
    for day, month, year, iso_year, iso_month in _NUMERIC_DATE_RE.findall(text):
        if int(year or iso_year) == today.year:
            months.append(int(iso_month) if iso_year else _later_month(day, month))
    return bool(months) and max(months) < today.month
