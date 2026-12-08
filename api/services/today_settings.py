"""AA-1254 (S308; CIS 531) — the time each My work / Today queue may wait before Today shows its items as late, as
settings on Platform › Settings (root ADR 0025 decision 2 rule 5; tech lead S279: a threshold is a setting, never a
code literal).

An item's due time is when it entered its queue plus the queue's allowed hours. Only Today's bands and due chips read
these values: no count, list page or approval rule does. The three Keep an eye on queues have no key (a watch row is
never late): :func:`sla_hours` answers None for them.

The keys equal the CIS 531 seed (tests/integration/test_aa1254_migration_531.py and the settings-lint reader check). A
read that fails falls back to the compiled default, so Today never fails on a settings read; a key that is not compiled
(a checkout without CIS 531) answers None, and the queue shows without a due time (never a made-up one).
"""
from __future__ import annotations

from typing import Optional

import structlog

from shared import settings

PREFIX = "cis.today.sla_hours_"
QUEUES: tuple[str, ...] = (
    "settings_to_approve", "compliance_exceptions_to_approve", "erasure_to_approve", "review_waiting",
    "supply_drafts", "supply_no_description", "aa_content_drafts", "compliance_holds", "ops_open_problems",
)
KEYS: dict[str, str] = {q: PREFIX + q for q in QUEUES}
# Named literally for the settings-lint reader check (every enforced compiled key is named by code).
_NAMED = (
    "cis.today.sla_hours_settings_to_approve", "cis.today.sla_hours_compliance_exceptions_to_approve",
    "cis.today.sla_hours_erasure_to_approve", "cis.today.sla_hours_review_waiting", "cis.today.sla_hours_supply_drafts",
    "cis.today.sla_hours_supply_no_description", "cis.today.sla_hours_aa_content_drafts",
    "cis.today.sla_hours_compliance_holds", "cis.today.sla_hours_ops_open_problems",
)
assert set(_NAMED) == set(KEYS.values())  # noqa: S101 - import-time guard: the literal list is the generated one

logger = structlog.get_logger()
_warned: set[str] = set()


def _default(key: str) -> Optional[int]:
    try:
        return int(settings.definition(key).default_value)
    except Exception:  # noqa: BLE001 — not compiled (a checkout without CIS 531)
        return None


async def sla_hours(queue: str) -> Optional[int]:
    """The hours an item of ``queue`` may wait, or None (a watch queue, or the key is not compiled)."""
    key = KEYS.get(queue)
    if key is None:
        return None
    try:
        value = await settings.aget(key)
    except Exception as e:  # noqa: BLE001 — a settings read never fails Today
        if key not in _warned:
            _warned.add(key)
            logger.warning("today_setting_unreadable", key=key, error=f"{type(e).__name__}: {e}"[:200])
        return _default(key)
    try:
        hours = int(value)
    except (TypeError, ValueError):
        return _default(key)
    return hours if hours > 0 else _default(key)


async def all_sla_hours() -> dict[str, Optional[int]]:
    """Every counted queue's allowed hours (one read each, from the reader's cached snapshot)."""
    return {q: await sla_hours(q) for q in QUEUES}
