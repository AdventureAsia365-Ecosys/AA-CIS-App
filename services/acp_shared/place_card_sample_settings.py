"""AA-1402 part B (S318; CIS migration "place card sample settings") — the policy values of the weekly stratified
sample of place cards (services/acp_shared/place_card_sample.py, job kind ``place_card_sample``) as settings on
Platform › Settings (tech lead S279: a threshold, limit, cap or policy value is a setting, never a code literal or an
env var alone).

``cis.content.place_card_sample.enabled``: the kill switch (the weekly schedule queues nothing and a queued job draws
nothing). ``.size_per_week``: the cards one weekly draw takes. ``.rebuild_error_pct``: the per-stratum exception
threshold (rejected share of a stratum's checked sample cards, in percent). ``.min_n``: the checked cards a stratum
needs before that share counts (and the cards per stratum of a baseline run). ``.window_days``: the look-back of the
verdicts. ``.new_card_days``: a card created within it is in stratum ``new_card``. ``.thin_max_facts``: a card with at
most that many facts is in stratum ``thin_facts``.

A read that fails (a broken definition) falls back to the compiled default of the key, and a key that is not compiled
at all (a checkout without the migration) to :data:`SEED`, so the sampler and the job never stop on a settings read;
values are clamped to the seeded bounds. The seed equals the migration's rows
(tests/unit/test_aa1402_place_card_sample_settings.py).
"""
from __future__ import annotations

from typing import Any

import structlog

from shared import settings

ENABLED = "cis.content.place_card_sample.enabled"
SIZE_PER_WEEK = "cis.content.place_card_sample.size_per_week"
REBUILD_ERROR_PCT = "cis.content.place_card_sample.rebuild_error_pct"
MIN_N = "cis.content.place_card_sample.min_n"
WINDOW_DAYS = "cis.content.place_card_sample.window_days"
NEW_CARD_DAYS = "cis.content.place_card_sample.new_card_days"
THIN_MAX_FACTS = "cis.content.place_card_sample.thin_max_facts"

ALL = (ENABLED, SIZE_PER_WEEK, REBUILD_ERROR_PCT, MIN_N, WINDOW_DAYS, NEW_CARD_DAYS, THIN_MAX_FACTS)
# The migration's seed rows (default, min, max), read only when a key is not compiled: edit only with a migration.
SEED = {ENABLED: (True, None, None), SIZE_PER_WEEK: (10, 1, 100), REBUILD_ERROR_PCT: (3, 0.5, 50),
        MIN_N: (30, 5, 200), WINDOW_DAYS: (182, 28, 730), NEW_CARD_DAYS: (7, 1, 60), THIN_MAX_FACTS: (2, 0, 10)}

logger = structlog.get_logger()
_warned: set[str] = set()


def _definition(key: str) -> tuple[Any, Any, Any]:
    """(default, min, max) of the compiled definition, else of the seed."""
    try:
        d = settings.definition(key)
        return d.default_value, d.min_value, d.max_value
    except Exception:  # noqa: BLE001 — not compiled (a checkout without the migration)
        return SEED[key]


def _read(key: str) -> Any:
    try:
        return settings.get(key)
    except Exception as e:  # noqa: BLE001 — a settings read never stops the sampler or the job
        if key not in _warned:
            _warned.add(key)
            logger.warning("place_card_sample_setting_unreadable", key=key, error=f"{type(e).__name__}: {e}"[:200])
        return _definition(key)[0]


def _bounded(key: str) -> float:
    _default, lo, hi = _definition(key)
    try:
        v = float(_read(key))
    except (TypeError, ValueError):
        v = float(_default)
    if lo is not None:
        v = max(float(lo), v)
    if hi is not None:
        v = min(float(hi), v)
    return v


def enabled() -> bool:
    """The kill switch: the weekly schedule queues the sample and a queued job draws."""
    return bool(_read(ENABLED))


def size_per_week() -> int:
    return int(_bounded(SIZE_PER_WEEK))


def rebuild_error_pct() -> float:
    return _bounded(REBUILD_ERROR_PCT)


def min_n() -> int:
    return int(_bounded(MIN_N))


def window_days() -> int:
    return int(_bounded(WINDOW_DAYS))


def new_card_days() -> int:
    return int(_bounded(NEW_CARD_DAYS))


def thin_max_facts() -> int:
    return int(_bounded(THIN_MAX_FACTS))


def snapshot() -> dict:
    """Every value in force, for a job's result (what the draw and the evaluation used)."""
    return {"size_per_week": size_per_week(), "rebuild_error_pct": rebuild_error_pct(), "min_n": min_n(),
            "window_days": window_days(), "new_card_days": new_card_days(), "thin_max_facts": thin_max_facts()}


__all__ = ["ALL", "ENABLED", "MIN_N", "NEW_CARD_DAYS", "REBUILD_ERROR_PCT", "SEED", "SIZE_PER_WEEK", "THIN_MAX_FACTS",
           "WINDOW_DAYS", "enabled", "min_n", "new_card_days", "rebuild_error_pct", "size_per_week", "snapshot",
           "thin_max_facts", "window_days"]
