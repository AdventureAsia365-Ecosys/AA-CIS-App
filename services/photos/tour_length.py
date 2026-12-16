"""AA-1414 (S314) — how long a trip is, read from a Drive folder name or from a tour's duration text. Pure.

Why: the folder match compared names only, so "Laos-Vietnam Explorer - 16 days" was linked to the 12-day tour of the
same name (163 photos of 8 folders were on the wrong tour on 16/12/2026). Folder names write the length in many ways:
"9 days", "Nine Days", "3D2N", "3 Day / 2 Night", "4 hours", "Day Tour to ...".
"""
from __future__ import annotations

import re
from typing import Optional

# How far a folder's length may be from its tour's: staff count a travel day differently; two days apart is another
# tour.
# The one value of the name match (services/photos/match.py) and of the score (services/photos/folder_score.py).
MAX_DAYS_OFF = 1   # technical-constant: what a length in a folder name means, not a threshold to tune

NUMBER_WORDS = {w: i for i, w in enumerate(
    "one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen "
    "eighteen nineteen twenty".split(), 1)}
_NUM = r"\b(\d{1,3}|" + "|".join(NUMBER_WORDS) + r")"
_DAYS_NIGHTS = re.compile(r"\b(\d{1,3})\s?d\s?(\d{1,3})\s?n\b")                  # 3D2N
_DAYS = re.compile(_NUM + r"\s?-?\s?days?\b")
_NIGHTS = re.compile(_NUM + r"\s?-?\s?nights?\b")
_HOURS = re.compile(_NUM + r"\s?-?\s?(?:hours?|hrs?)\b")
_ONE_DAY = re.compile(r"\bday (?:tour|trip|hike|journey|walk|trek)\b|\bnight tour\b|\bhalf[ -]day\b")
_ANY = re.compile(_NUM + r"\s?-?\s?(?:days?|nights?|hours?|hrs?)\b")


def _number(text: str) -> int:
    return NUMBER_WORDS[text] if text in NUMBER_WORDS else int(text)


def split_length(text: Optional[str], *, first: bool = False) -> tuple[Optional[int], str]:
    """(days, the text in lower case without its length phrases). Days is None when the text names no length. A day
    tour, a night tour or a length in hours is 1 day; nights alone are nights + 1. A name that gives two day counts
    ("Two Days in ... - 8 days") means its last one; a duration text (``first``) its first one ("8 days + 2 days
    optional")."""
    s = " ".join((text or "").lower().split())
    days: Optional[int] = None
    both = _DAYS_NIGHTS.search(s)
    if both:
        days = int(both.group(1))
        s = s.replace(both.group(0), " ")
    found = _DAYS.findall(s)
    if days is None and found:
        days = _number(found[0] if first else found[-1])
    if days is None:
        nights = _NIGHTS.search(s)
        if nights and "option" not in s:
            days = _number(nights.group(1)) + 1
    if days is None and (_HOURS.search(s) or _ONE_DAY.search(s)):
        days = 1
    return days or None, " ".join(_ANY.sub(" ", s).split())


def name_days(name: Optional[str]) -> Optional[int]:
    """The length a folder or tour name gives, in days."""
    return split_length(name)[0]


def tour_days(duration: Optional[str], name: Optional[str] = None) -> Optional[int]:
    """A tour's length in days: its duration text, else what its name says."""
    return split_length(duration, first=True)[0] or name_days(name)
