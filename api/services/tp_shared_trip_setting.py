"""AA-1347 — the shape of ``tripplanner.shared_trip.wording``, the words of TripPlanner's shared trip page.

A JSON object of exactly eight one-line texts: ``agency_*`` for an agency's planner (``{agency}`` stands for its name)
and ``own_*`` for Adventure Asia's own. AA-TripPlanner-Web ``backend/shared/settings.py`` applies the same rules when it
reads the value and serves its default for one it refuses, so an administrator must hear about a broken value here, on
the proposal and on the approval (api/services/settings_registry.shape_problem).

    def value_problem(value) -> str | None      why a value breaks the shape (None = fine)
"""
from __future__ import annotations

import re
from typing import Any, Optional

KEY = "tripplanner.shared_trip.wording"
AGENCY_PLACEHOLDER = "{agency}"
AGENCY_PREFIX = "agency_"
# technical-constant: the length each place on the page or in a link preview holds (SHARED_TRIP_TEXTS of TripPlanner;
# no test compares the two repos, so change both together)
MAX_CHARS = {f"{who}_{part}": size for who in ("agency", "own")
             for part, size in (("action", 40), ("note", 200), ("preview_title", 70), ("preview_description", 200))}
_AA_NAME = re.compile(r"adventure\W*asia", re.I)


def _line_problem(name: str, value: Any) -> Optional[str]:
    if not isinstance(value, str) or not value.strip():
        return "must be a text and not empty"
    if len(value) > MAX_CHARS[name] or not value.isprintable():
        return f"must be one line of at most {MAX_CHARS[name]} characters"
    agency = name.startswith(AGENCY_PREFIX)
    rest = value.replace(AGENCY_PLACEHOLDER, "") if agency else value
    if "{" in rest or "}" in rest:
        return f"may hold no placeholder but {AGENCY_PLACEHOLDER}" if agency else "may hold no placeholder"
    if agency and _AA_NAME.search(value):
        return "must not name Adventure Asia: an agency's customers read it"
    return None


def value_problem(value: Any) -> Optional[str]:
    """Why ``value`` is not the eight lines of the shared trip page (None = fine)."""
    if not isinstance(value, dict) or set(value) != set(MAX_CHARS):
        return f"must be an object of exactly these lines: {', '.join(MAX_CHARS)}"
    found = ((name, _line_problem(name, value[name])) for name in MAX_CHARS)
    return next((f"{name} {why}" for name, why in found if why), None)
