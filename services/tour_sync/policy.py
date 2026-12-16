"""AA-1428 — the settings of the tour sync check (Platform › Settings, area ops; CIS 553). The reader serves the
compiled defaults until the rows exist."""
from __future__ import annotations

from dataclasses import dataclass

TIMEOUT_KEY = "cis.ops.tour_sync_check_timeout_s"        # how long one check may run
QUIET_KEY = "cis.ops.tour_sync_quiet_minutes"            # how long the pipeline must be idle before an automatic run
NIGHTLY_KEY = "cis.ops.tour_sync_nightly_hour_utc"       # from which hour (UTC) the nightly run is due
KEEP_KEY = "cis.ops.tour_sync_keep_days"                 # how long finished runs are kept
KEYS = (TIMEOUT_KEY, QUIET_KEY, NIGHTLY_KEY, KEEP_KEY)


@dataclass(frozen=True)
class Policy:
    timeout_s: int
    quiet_minutes: int
    nightly_hour_utc: int
    keep_days: int


async def policy() -> Policy:
    """The values in force."""
    from shared import settings

    return Policy(*[int(await settings.aget(k)) for k in KEYS])


__all__ = ["KEYS", "KEEP_KEY", "NIGHTLY_KEY", "Policy", "QUIET_KEY", "TIMEOUT_KEY", "policy"]
