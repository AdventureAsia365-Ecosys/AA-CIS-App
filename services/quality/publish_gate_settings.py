"""AA-1468 (S320; CIS migration "cheap publish gate settings") — the policy values of the cheap publish gate as settings
on Platform › Settings (tech lead S279: a threshold, limit, cap or policy value is a setting, never a code literal or an
env var alone).

``cis.content.s1.auto_publish_sample_pct``: the share of each auto-published wave that waits in the Review Queue for a
person instead of going live (services/quality/publish_sample.py; a stratified draw per country, at least one tour per
country while the share is above 0). Every tour of the pilot agency waits whatever the share.

``cis.quality.day_oracle_enforce_precision_floor`` and ``cis.quality.day_oracle_enforce_min_labels`` (decision D6 b):
a day-oracle code in ``enforce`` mode acts only when the tech lead labelled at least ``min_labels`` of its samples and
at least ``precision_floor`` of them were right (services/quality/day_oracle_gate.py). Agent pre-labels never count.

A read that fails (a broken definition) falls back to the compiled default of the key, and a key that is not compiled
at all (a checkout without the migration) to :data:`SEED`, so the S1 routing never stops on a settings read; values
are clamped to the seeded bounds. The seed equals the migration's rows
(tests/unit/test_aa1468_publish_gate_settings.py).
"""
from __future__ import annotations

from typing import Any

import structlog

from shared import settings

SAMPLE_PCT = "cis.content.s1.auto_publish_sample_pct"
PRECISION_FLOOR = "cis.quality.day_oracle_enforce_precision_floor"
MIN_LABELS = "cis.quality.day_oracle_enforce_min_labels"

ALL = (SAMPLE_PCT, PRECISION_FLOOR, MIN_LABELS)
# The migration's seed rows (default, min, max), read only when a key is not compiled: edit only with a migration.
SEED = {SAMPLE_PCT: (5, 0, 100), PRECISION_FLOOR: (0.7, 0.5, 1), MIN_LABELS: (30, 10, 500)}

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
    except Exception as e:  # noqa: BLE001 — a settings read never stops the S1 routing
        if key not in _warned:
            _warned.add(key)
            logger.warning("publish_gate_setting_unreadable", key=key, error=f"{type(e).__name__}: {e}"[:200])
        return _definition(key)[0]


def _bounded(key: str) -> float:
    default, lo, hi = _definition(key)
    try:
        v = float(_read(key))
    except (TypeError, ValueError):
        v = float(default)
    if lo is not None:
        v = max(float(lo), v)
    if hi is not None:
        v = min(float(hi), v)
    return v


def sample_pct() -> float:
    """The share (0..100 %) of an auto-published wave held for a person."""
    return _bounded(SAMPLE_PCT)


def precision_floor() -> float:
    """The lowest tech-lead-labelled precision (0..1) at which a day-oracle code may enforce."""
    return _bounded(PRECISION_FLOOR)


def min_labels() -> int:
    """The tech-lead labels a day-oracle code needs before its precision counts."""
    return int(_bounded(MIN_LABELS))


__all__ = ["ALL", "MIN_LABELS", "PRECISION_FLOOR", "SAMPLE_PCT", "SEED", "min_labels", "precision_floor", "sample_pct"]
