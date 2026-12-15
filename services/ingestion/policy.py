"""AA-1415 (S313, CIS 545) — the policy values of the multi-tab Upload and of the sheet backfill, read from the platform
settings registry (Platform › Settings; tech lead S279: a threshold or limit is a setting, never a code literal or an
env var alone).

    cis.content.upload.header_scan_rows          rows at the top of a tab searched for the header row
    cis.content.upload.llm_column_map_min_pct    below this share (percent) of a tour tab's columns matching the known
                                                 names, the column mapper asks the LLM to guess them
    cis.content.sheet_backfill.min_match_score   the reconcile score a sheet tour / CIS tour pair needs before the
                                                 backfill fills the CIS tour's empty source fields (the score is the
                                                 request's, so the gate is advisory; the audit row keeps both)

The readers are synchronous (the parser runs in a sync code path): ``settings.get`` reads the reader's last snapshot,
and the compiled defaults when the database was never read (a unit test, the reader not installed). A key the compiled
defaults do not hold yet (a checkout without CIS 545) serves the seeded value the migration seeds; the unit test
tests/unit/test_aa1415_upload_policy.py keeps the two equal.
"""
from __future__ import annotations

from typing import Any

HEADER_SCAN_ROWS_KEY = "cis.content.upload.header_scan_rows"
LLM_COLUMN_MAP_MIN_PCT_KEY = "cis.content.upload.llm_column_map_min_pct"
BACKFILL_MIN_SCORE_KEY = "cis.content.sheet_backfill.min_match_score"
KEYS: tuple[str, ...] = (HEADER_SCAN_ROWS_KEY, LLM_COLUMN_MAP_MIN_PCT_KEY, BACKFILL_MIN_SCORE_KEY)   # CIS 545


def _value(key: str, seeded: Any) -> Any:
    """The value in force; ``seeded`` (the migration's default) when this checkout's compiled defaults lack the key."""
    from shared import settings

    try:
        return settings.get(key)
    except KeyError:
        return seeded


def header_scan_rows() -> int:
    """Rows at the top of each tab searched for the header row (at least 1)."""
    return max(1, int(_value(HEADER_SCAN_ROWS_KEY, 10)))


def llm_column_map_min_ratio() -> float:
    """The share (0..1) of known column names below which the column mapper asks the LLM."""
    return min(1.0, max(0.0, float(_value(LLM_COLUMN_MAP_MIN_PCT_KEY, 30)) / 100.0))


def backfill_min_score() -> float:
    """The reconcile score a pair needs before the sheet backfill writes (0.5..1)."""
    return float(_value(BACKFILL_MIN_SCORE_KEY, 0.95))
