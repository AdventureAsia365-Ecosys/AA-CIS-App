"""AA-1428 — the modes of the two copy checks of a catalogue tour (A1), one reader for every place that acts on them.

* ``source_wording_mode()``: the page names the text it was written from (``services/quality/source_wording.py``).
  ``enforce`` (default): FORBIDDEN_WORD, one redraft, then a hold; ``shadow``: recorded only; ``off``: not run.
* ``meal_promise_mode()``: the page promises a meal the price leaves out (``services/quality/meal_promise.py``).
  ``redraft`` (default): one redraft, recorded; ``shadow``: recorded only; ``off``: not run. Never a hold.

Both are settings on Platform › Settings (evidence-gated, maker-checker; tech lead S279), so an administrator can turn a
check that misfires to report-only without a deploy. A reader never raises: a setting that cannot be read, or an unknown
value, is the seeded default.
"""
from __future__ import annotations

import structlog

logger = structlog.get_logger()

# The keys, as settings_keys.A1_COPY_CHECKS lists them (tests/unit/quality/test_aa1428_copy_guard_modes.py).
SOURCE_WORDING_KEY = "cis.quality_modes.a1_source_wording"
MEAL_PROMISE_KEY = "cis.quality_modes.a1_meal_promise"
ENFORCE, REDRAFT, SHADOW, OFF = "enforce", "redraft", "shadow", "off"
# setting -> its values, the seeded default first
MODES: dict[str, tuple[str, ...]] = {
    SOURCE_WORDING_KEY: (ENFORCE, SHADOW, OFF),
    MEAL_PROMISE_KEY: (REDRAFT, SHADOW, OFF),
}


def _mode(key: str) -> str:
    try:
        from shared import settings
        raw = str(settings.get(key) or "").strip().lower()
    except Exception as exc:  # a read problem never breaks a run
        logger.warning("copy_guard_mode_unreadable", key=key, error=str(exc)[:200])
        raw = ""
    return raw if raw in MODES[key] else MODES[key][0]


def source_wording_mode() -> str:
    return _mode(SOURCE_WORDING_KEY)


def meal_promise_mode() -> str:
    return _mode(MEAL_PROMISE_KEY)
