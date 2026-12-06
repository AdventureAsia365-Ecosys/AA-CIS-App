"""AA-1281 (S306; CIS 525) — the policy values of the weekly golden-subset eval (services/writer_proof/weekly.py) as
settings on Platform › Settings (tech lead S279: a threshold, limit, cap or policy value is a setting, never a code
literal or an env var alone).

``cis.quality.golden_weekly_enabled``: the api's ops metrics sampler queues the weekly run (job golden_weekly_eval)
once per ISO week. ``cis.spend.golden_weekly_cap_usd``: the most USD every weekly run of one ISO week may spend
together (shared.llm_call_log, stage golden_weekly_eval); the tech lead approved 1 USD a week on 06/12/2026.
``cis.quality.golden_weekly_items_per_stage``: the fixed golden samples per writer (the first ones of the writer's
list in weekly_plan.json). ``cis.quality.golden_weekly_margin_claims``: the non-inferiority margin, flagged claims per
sample.

The keys equal the CIS 525 seed (tests/integration/test_aa1281_migration_525.py and the settings-lint reader check).
A read that fails (a broken definition) falls back to the compiled default of the key, and a key that is not compiled
at all (a checkout without CIS 525) to the CIS 525 seed in :data:`SEED`, so the sampler and the job never stop on a
settings read; values are clamped to the seeded bounds. The seed is never the value in force once CIS 525 is compiled
(tests/unit/writer_proof/test_aa1281_weekly.py keeps it equal to the compiled definitions).
"""
from __future__ import annotations

from typing import Any

import structlog

from shared import settings

ENABLED = "cis.quality.golden_weekly_enabled"
CAP_USD = "cis.spend.golden_weekly_cap_usd"
ITEMS_PER_STAGE = "cis.quality.golden_weekly_items_per_stage"
MARGIN_CLAIMS = "cis.quality.golden_weekly_margin_claims"

ALL = (ENABLED, CAP_USD, ITEMS_PER_STAGE, MARGIN_CLAIMS)
# The CIS 525 seed rows (default, min, max), read only when a key is not compiled: never edit one without its migration.
SEED = {ENABLED: (True, None, None), CAP_USD: (1, 0.05, 5), ITEMS_PER_STAGE: (3, 3, 10), MARGIN_CLAIMS: (4, 0.5, 10)}

logger = structlog.get_logger()
_warned: set[str] = set()


def _definition(key: str) -> tuple[Any, Any, Any]:
    """(default, min, max) of the compiled definition, else of the CIS 525 seed."""
    try:
        d = settings.definition(key)
        return d.default_value, d.min_value, d.max_value
    except Exception:  # noqa: BLE001 — not compiled (a checkout without CIS 525)
        return SEED[key]


def _read(key: str) -> Any:
    try:
        return settings.get(key)
    except Exception as e:  # noqa: BLE001 — a settings read never stops the sampler or the job
        if key not in _warned:
            _warned.add(key)
            logger.warning("golden_weekly_setting_unreadable", key=key, error=f"{type(e).__name__}: {e}"[:200])
        return _definition(key)[0]


def _bounded(key: str, value: Any) -> float:
    _default, lo, hi = _definition(key)
    v = float(value)
    if lo is not None:
        v = max(float(lo), v)
    if hi is not None:
        v = min(float(hi), v)
    return v


def enabled() -> bool:
    """Whether the weekly schedule queues the run."""
    return bool(_read(ENABLED))


def cap_usd() -> float:
    """The most USD every weekly run of one ISO week may spend together."""
    return _bounded(CAP_USD, _read(CAP_USD))


def items_per_stage() -> int:
    """The fixed golden samples each writer runs."""
    return int(_bounded(ITEMS_PER_STAGE, _read(ITEMS_PER_STAGE)))


def items_floor() -> int:
    """The fewest samples per writer the setting allows: also the fewest paired samples a verdict needs."""
    return int(_definition(ITEMS_PER_STAGE)[1] or 1)


def margin_claims() -> float:
    """The non-inferiority margin, flagged claims per sample."""
    return _bounded(MARGIN_CLAIMS, _read(MARGIN_CLAIMS))


__all__ = ["ALL", "CAP_USD", "ENABLED", "ITEMS_PER_STAGE", "MARGIN_CLAIMS", "SEED", "cap_usd", "enabled",
           "items_floor", "items_per_stage", "margin_claims"]
