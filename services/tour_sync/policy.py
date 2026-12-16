"""AA-1428 — the settings of the tour sync check (Platform › Settings, area ops; CIS 553). The reader serves the
compiled defaults until the rows exist."""
from __future__ import annotations

from dataclasses import dataclass

TIMEOUT_KEY = "cis.ops.tour_sync_check_timeout_s"        # how long one check may run
QUIET_KEY = "cis.ops.tour_sync_quiet_minutes"            # how long the pipeline must be idle before an automatic run
NIGHTLY_KEY = "cis.ops.tour_sync_nightly_hour_utc"       # from which hour (UTC) the nightly run is due
KEEP_KEY = "cis.ops.tour_sync_keep_days"                 # how long finished runs are kept
MAX_GAP_KEY = "cis.ops.tour_sync_max_gap_hours"          # after how long a run is due even while tour jobs work
UNPROVEN_KEY = "cis.ops.tour_sync_unproven_alert_hours"  # after how long without a verdict Today says so
REASON_KEY = "cis.ops.tour_sync_close_reason_min_chars"  # the shortest reason to close a wave without a passing run
KEYS = (TIMEOUT_KEY, QUIET_KEY, NIGHTLY_KEY, KEEP_KEY, MAX_GAP_KEY, UNPROVEN_KEY, REASON_KEY)      # = Policy's fields


@dataclass(frozen=True)
class Policy:
    timeout_s: int
    quiet_minutes: int
    nightly_hour_utc: int
    keep_days: int
    max_gap_hours: int
    unproven_alert_hours: int
    close_reason_min_chars: int


async def policy() -> Policy:
    """The values in force."""
    from shared import settings

    return Policy(*[int(await settings.aget(k)) for k in KEYS])


__all__ = ["KEYS", "KEEP_KEY", "MAX_GAP_KEY", "NIGHTLY_KEY", "Policy", "QUIET_KEY", "REASON_KEY", "TIMEOUT_KEY",
           "UNPROVEN_KEY", "policy"]
