"""AA-1415 (S313, CIS 546; S314, CIS 547) — the policy values of the multi-tab Upload, of the sheet backfill and of the
sheet reconcile, read from the platform settings registry (Platform › Settings; tech lead S279: a threshold or limit is
a setting, never a code literal or an env var alone).

    cis.content.upload.header_scan_rows          rows at the top of a tab searched for the header row
    cis.content.upload.llm_column_map_min_pct    below this share (percent) of a tour tab's columns matching the known
                                                 names, the column mapper asks the LLM to guess them
    cis.content.sheet_backfill.min_match_score   the reconcile score a sheet tour / CIS tour pair needs before the
                                                 backfill fills the CIS tour's empty source fields (the score is the
                                                 request's, so the gate is advisory; the audit row keeps both)
    cis.content.sheet_backfill.max_items         the most items one sheet backfill request may carry (a larger body is
                                                 refused with 422, so one call never row-locks and rewrites the whole
                                                 catalogue or outlasts the request timeout)
    cis.content.sheet_reconcile.min_score        the lowest match score at which the Sheet reconcile page reads a
                                                 sheet tour and a CIS tour as the same tour; below it the sheet tour
                                                 is missing (CIS 547). A pair is sure from min_match_score up
    cis.content.upload.max_file_mb               the largest file, in MB, Import tours takes (AA-1307, CIS 570)
    cis.content.upload.default_tours             tours per file the preview checks when nobody changes the number
    cis.content.upload.max_tours                 the most tours a person may ask for, and the most one file may save;
                                                 services/ingestion/upload_limits.py holds the refusals of the three

The readers are synchronous (the parser runs in a sync code path): ``settings.get`` reads the reader's last snapshot,
and the compiled defaults when the database was never read (a unit test, the reader not installed). A key the compiled
defaults do not hold yet (a checkout without the seed migration) serves its ``SEEDED`` value, the default the migration
seeds; tests/unit/test_aa1415_upload_policy.py keeps ``SEEDED`` equal to the seed rows and to compiled_defaults.json.
"""
from __future__ import annotations

from typing import Any

HEADER_SCAN_ROWS_KEY = "cis.content.upload.header_scan_rows"
LLM_COLUMN_MAP_MIN_PCT_KEY = "cis.content.upload.llm_column_map_min_pct"
BACKFILL_MIN_SCORE_KEY = "cis.content.sheet_backfill.min_match_score"
BACKFILL_MAX_ITEMS_KEY = "cis.content.sheet_backfill.max_items"
RECONCILE_MIN_SCORE_KEY = "cis.content.sheet_reconcile.min_score"
MAX_FILE_MB_KEY = "cis.content.upload.max_file_mb"
DEFAULT_TOURS_KEY = "cis.content.upload.default_tours"
MAX_TOURS_KEY = "cis.content.upload.max_tours"
# The default_value of each key's seed row (served only before the compiled defaults hold the key).
SEEDED: dict[str, Any] = {
    HEADER_SCAN_ROWS_KEY: 10,
    LLM_COLUMN_MAP_MIN_PCT_KEY: 30,
    BACKFILL_MIN_SCORE_KEY: 0.95,
    BACKFILL_MAX_ITEMS_KEY: 200,
    RECONCILE_MIN_SCORE_KEY: 0.75,
    MAX_FILE_MB_KEY: 50,
    DEFAULT_TOURS_KEY: 50,
    MAX_TOURS_KEY: 500,
}
KEYS: tuple[str, ...] = tuple(SEEDED)   # CIS 546, CIS 547, CIS 570


def _value(key: str) -> Any:
    """The value in force; the key's ``SEEDED`` value when this checkout's compiled defaults lack the key."""
    from shared import settings

    try:
        return settings.get(key)
    except KeyError:
        return SEEDED[key]


def header_scan_rows() -> int:
    """Rows at the top of each tab searched for the header row (at least 1)."""
    return max(1, int(_value(HEADER_SCAN_ROWS_KEY)))


def llm_column_map_min_ratio() -> float:
    """The share (0..1) of known column names below which the column mapper asks the LLM."""
    return min(1.0, max(0.0, float(_value(LLM_COLUMN_MAP_MIN_PCT_KEY)) / 100.0))


def backfill_min_score() -> float:
    """The reconcile score a pair needs before the sheet backfill writes (0.5..1)."""
    return float(_value(BACKFILL_MIN_SCORE_KEY))


def backfill_max_items() -> int:
    """The most items one sheet backfill request may carry (at least 1)."""
    return max(1, int(_value(BACKFILL_MAX_ITEMS_KEY)))


def reconcile_min_score() -> float:
    """The lowest match score at which a sheet tour and a CIS tour are the same tour (0.5..1)."""
    return float(_value(RECONCILE_MIN_SCORE_KEY))


def upload_max_file_mb() -> int:
    """The largest file Import tours takes, in MB (at least 1)."""
    return max(1, int(_value(MAX_FILE_MB_KEY)))


def upload_max_tours() -> int:
    """The most tours a person may ask for per file, and the most one file may save (at least 1)."""
    return max(1, int(_value(MAX_TOURS_KEY)))


def upload_default_tours() -> int:
    """Tours per file the preview checks when nobody changes the number (at least 1, never above the most allowed)."""
    return min(upload_max_tours(), max(1, int(_value(DEFAULT_TOURS_KEY))))
