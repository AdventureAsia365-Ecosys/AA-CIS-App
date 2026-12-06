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
A read that fails (a key not compiled yet, a broken definition) falls back to the compiled default of the key, so the
sampler and the job never stop on a settings read; values are clamped to the seeded bounds.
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

logger = structlog.get_logger()
_warned: set[str] = set()


def _read(key: str) -> Any:
    try:
        return settings.get(key)
    except Exception as e:  # noqa: BLE001 — a settings read never stops the sampler or the job
        if key not in _warned:
            _warned.add(key)
            logger.warning("golden_weekly_setting_unreadable", key=key, error=f"{type(e).__name__}: {e}"[:200])
        return settings.definition(key).default_value


def _bounded(key: str, value: Any) -> float:
    d = settings.definition(key)
    v = float(value)
    if d.min_value is not None:
        v = max(float(d.min_value), v)
    if d.max_value is not None:
        v = min(float(d.max_value), v)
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


def margin_claims() -> float:
    """The non-inferiority margin, flagged claims per sample."""
    return _bounded(MARGIN_CLAIMS, _read(MARGIN_CLAIMS))


__all__ = ["ALL", "CAP_USD", "ENABLED", "ITEMS_PER_STAGE", "MARGIN_CLAIMS", "cap_usd", "enabled", "items_per_stage",
           "margin_claims"]
