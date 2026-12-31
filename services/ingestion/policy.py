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
    cis.content.upload.near_duplicate_itinerary_min   the share of common itinerary words (0.5 to 1) from which two
                                                 itineraries are the same text: the gate between rows of one file
                                                 and for a route line (AA-1488, CIS 583, as the next two); against
                                                 CIS the lower review_itinerary_min holds the row
    cis.content.upload.near_duplicate_name_min   the share of common name words from which such a row reads as the same
                                                 tour, not only the same itinerary (the message), and from which a
                                                 tour of another country is compared at all (AA-1491)
    cis.content.upload.variant_name_min          the share of common name words from which a new tour carries the note
                                                 "a variant?" of a tour of the same provider
    cis.content.upload.review_itinerary_min      the lower share of common itinerary words from which an imported row
                                                 waits in Duplicate Review beside a tour in CIS (AA-1491, as the next
                                                 three)
    cis.content.upload.review_contained_min      the share of the shorter of two itineraries that must stand in
                                                 the longer one for the row to wait as a shorter or longer copy
    cis.content.upload.low_likeness              below this share the two itineraries of a waiting row read as two
                                                 different tours: Duplicate Review says so and offers Create a new tour
    cis.content.upload.much_shorter_share        Duplicate Review warns when the new itinerary has fewer words than this
                                                 share of the old one
    cis.content.upload.itinerary_min_words       the fewest words an itinerary needs; a row below it is not saved and is
                                                 listed as "Needs an itinerary" (AA-1490, CIS 586, as the next one)
    cis.content.upload.blocking_checks           the row checks that skip a row; the others only show
                                                 (services/ingestion/row_checks.py)
    cis.content.upload.max_file_mb               the largest file, in MB, Import tours takes (AA-1307, CIS 570)
    cis.content.upload.undo_days                 the days after an import in which it can be undone; 0 = never
                                                 (AA-1494, CIS 588)
    cis.content.upload.preview_keep_hours        the hours a finished import preview, net prices included, can be opened
                                                 again (AA-1488, CIS NEXT_cis)
    cis.content.upload.default_tours             no effect since AA-1488 (the preview checks every tour of the file)
    cis.content.upload.max_tours                 the most tours a person may ask for, and the most one file may save;
                                                 services/ingestion/upload_limits.py holds the refusals of the three

The readers are synchronous (the parser runs in a sync code path): ``settings.get`` reads the reader's last snapshot,
and the compiled defaults when the database was never read (a unit test, the reader not installed). A key the compiled
defaults do not hold yet (a checkout without the seed migration) serves its ``SEEDED`` value, the default the migration
seeds; tests/unit/test_aa1415_upload_policy.py keeps ``SEEDED`` equal to the seed rows and to compiled_defaults.json.
"""
from __future__ import annotations

from typing import Any, NamedTuple

HEADER_SCAN_ROWS_KEY = "cis.content.upload.header_scan_rows"
LLM_COLUMN_MAP_MIN_PCT_KEY = "cis.content.upload.llm_column_map_min_pct"
BACKFILL_MIN_SCORE_KEY = "cis.content.sheet_backfill.min_match_score"
BACKFILL_MAX_ITEMS_KEY = "cis.content.sheet_backfill.max_items"
RECONCILE_MIN_SCORE_KEY = "cis.content.sheet_reconcile.min_score"
MAX_FILE_MB_KEY = "cis.content.upload.max_file_mb"
DEFAULT_TOURS_KEY = "cis.content.upload.default_tours"
MAX_TOURS_KEY = "cis.content.upload.max_tours"
NEAR_ITINERARY_MIN_KEY = "cis.content.upload.near_duplicate_itinerary_min"
NEAR_NAME_MIN_KEY = "cis.content.upload.near_duplicate_name_min"
VARIANT_NAME_MIN_KEY = "cis.content.upload.variant_name_min"
ITINERARY_MIN_WORDS_KEY = "cis.content.upload.itinerary_min_words"
BLOCKING_CHECKS_KEY = "cis.content.upload.blocking_checks"
REVIEW_ITINERARY_MIN_KEY = "cis.content.upload.review_itinerary_min"
REVIEW_CONTAINED_MIN_KEY = "cis.content.upload.review_contained_min"
LOW_LIKENESS_KEY = "cis.content.upload.low_likeness"
MUCH_SHORTER_KEY = "cis.content.upload.much_shorter_share"
UNDO_DAYS_KEY = "cis.content.upload.undo_days"
PREVIEW_KEEP_HOURS_KEY = "cis.content.upload.preview_keep_hours"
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
    NEAR_ITINERARY_MIN_KEY: 0.9,
    NEAR_NAME_MIN_KEY: 0.8,
    VARIANT_NAME_MIN_KEY: 0.6,
    ITINERARY_MIN_WORDS_KEY: 25,
    BLOCKING_CHECKS_KEY: ["unavailable", "period_past"],
    REVIEW_ITINERARY_MIN_KEY: 0.8,
    REVIEW_CONTAINED_MIN_KEY: 0.7,
    LOW_LIKENESS_KEY: 0.5,
    MUCH_SHORTER_KEY: 0.8,
    UNDO_DAYS_KEY: 30,
    PREVIEW_KEEP_HOURS_KEY: 24,
}
KEYS: tuple[str, ...] = tuple(SEEDED)   # CIS 546, CIS 547, CIS 570, CIS 583, CIS 586, CIS 587, CIS 588, CIS NEXT_cis


class NearDuplicateLimits(NamedTuple):
    """The word shares (0..1) of services/ingestion/near_duplicate.py."""
    itinerary: float
    name: float
    variant_name: float
    review: float
    contained: float
    low: float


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


def near_duplicate_limits() -> NearDuplicateLimits:
    """The word shares in force; a file reads them once."""
    return NearDuplicateLimits(*(float(_value(k)) for k in (
        NEAR_ITINERARY_MIN_KEY, NEAR_NAME_MIN_KEY, VARIANT_NAME_MIN_KEY, REVIEW_ITINERARY_MIN_KEY,
        REVIEW_CONTAINED_MIN_KEY, LOW_LIKENESS_KEY)))


def much_shorter_share() -> float:
    """Below this share of the old itinerary's words the new one is much shorter."""
    return float(_value(MUCH_SHORTER_KEY))


def itinerary_min_words() -> int:
    """The fewest words of an itinerary; 0 or 1 = only an empty one is missing."""
    return max(0, int(_value(ITINERARY_MIN_WORDS_KEY)))


def blocking_checks() -> frozenset[str]:
    """The row checks that skip a row instead of only showing."""
    return frozenset(str(c) for c in _value(BLOCKING_CHECKS_KEY))


def undo_days() -> int:
    """The days after an import in which it can be undone; 0 = undo is off."""
    return max(0, int(_value(UNDO_DAYS_KEY)))


def preview_keep_hours() -> int:
    """The hours after which a finished import preview is dropped (at least 1)."""
    return max(1, int(_value(PREVIEW_KEEP_HOURS_KEY)))


def upload_max_file_mb() -> int:
    """The largest file Import tours takes, in MB (at least 1)."""
    return max(1, int(_value(MAX_FILE_MB_KEY)))


def upload_max_tours() -> int:
    """The most tours a person may ask for per file, and the most one file may save (at least 1)."""
    return max(1, int(_value(MAX_TOURS_KEY)))


def upload_default_tours() -> int:
    """No effect since AA-1488: the preview checks every tour (GET /admin/upload-limits still answers the key)."""
    return min(upload_max_tours(), max(1, int(_value(DEFAULT_TOURS_KEY))))
