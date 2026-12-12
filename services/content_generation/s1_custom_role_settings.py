"""AA-1410 (S311 wave 1): the setting keys of the custom-role S1 limits and the auto-publish switch (CIS 538).

Key names only, plus the pure rule of which change "loosens" a limit (a money limit needs a second person to raise it,
api/services/settings_registry.py ``_own_refused``). The values live in Platform › Settings (admin, maker_checker,
audited); never a code literal or an env var (tech lead S279).

- :data:`MAX_TOURS` (int, tours a person with a custom role may start per UTC day) and :data:`DAILY_USD` (usd, the
  AI spend of that person's S1 jobs per UTC day) are read by ``s1_daily_cap``.
- :data:`AUTO_PUBLISH` (enum off / shadow / on) is read by ``s1_custom_role_auto``; ``on`` stays locked until the
  three pieces of evidence in :data:`ON_PRECONDITIONS` are named in a reviewed code change.
- :data:`AUTO_PUBLISH_DAILY_MAX` (int) only matters once the switch is ``on``.
"""
from __future__ import annotations

from typing import Any

MAX_TOURS = "cis.content.s1.custom_role_max_tours"
DAILY_USD = "cis.content.s1.custom_role_daily_usd"
AUTO_PUBLISH = "cis.content.s1.custom_role_auto_publish"
AUTO_PUBLISH_DAILY_MAX = "cis.content.s1.custom_role_auto_publish_daily_max"

ALL = (MAX_TOURS, DAILY_USD, AUTO_PUBLISH, AUTO_PUBLISH_DAILY_MAX)

# The switch values in order of how much they let through: off < shadow < on.
MODES = ("off", "shadow", "on")

# Evidence that unlocks 'on' (one reference each, e.g. a decision page link or a PR): the business owner's sign-off of
# Friday decision item 3, the 30-tour baseline audit of auto-published tours, and the PR that refuses Dup Review
# Replace / Update on live tours for custom roles. Empty in AA-1410: 'on' is refused by the settings page and read as
# 'shadow' at runtime. Filling it is a reviewed code change, then a second administrator approves the switch.
ON_PRECONDITIONS: tuple[str, ...] = ()

# Keys whose raise needs a second administrator, whatever cis.settings.two_person_approval says.
SECOND_PERSON_TO_LOOSEN = frozenset(ALL)


def on_unlocked() -> bool:
    """True once all three pieces of evidence are named (never in AA-1410)."""
    return len([p for p in ON_PRECONDITIONS if str(p).strip()]) >= 3


def _rank(value: Any) -> int:
    return MODES.index(value) if value in MODES else len(MODES)   # an unknown value counts as the loosest


def loosens(key: str, before: Any, after: Any) -> bool:
    """Does changing ``key`` from ``before`` (the value in force) to ``after`` let more through? A higher number, or
    the switch moving toward 'on'. An unreadable value counts as loosening (fail closed). Pure."""
    if key not in SECOND_PERSON_TO_LOOSEN:
        return False
    if key == AUTO_PUBLISH:
        return _rank(after) > _rank(before)
    try:
        return float(after) > float(before)
    except (TypeError, ValueError):
        return True


__all__ = ["ALL", "AUTO_PUBLISH", "AUTO_PUBLISH_DAILY_MAX", "DAILY_USD", "MAX_TOURS", "MODES", "ON_PRECONDITIONS",
           "SECOND_PERSON_TO_LOOSEN", "loosens", "on_unlocked"]
