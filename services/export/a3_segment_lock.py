"""AA-1474 — the segment stage of the A3 chains (services/export/handler.py) and of the recompute's catch-up
(services/recompute/segment_catchup.py) runs one tour at a time."""
from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Callable, Optional

A3_SEGMENT_LOCK_CLASS = "a3_segment"   # one platform key, always taken after the tour lock


@asynccontextmanager
async def a3_segment_lock(tour_id: str, should_stop: Optional[Callable[[], bool]] = None, *, on: bool = True,
                          wait: bool = True):
    """AA-1474: the segment stage, one tour at a time. It plans on the Segments other tours already
    have, asks Jev, then writes; two tours planning beside each other would not see each other's new Segments and could
    give one moment two of them. `on=False` (a chain without the tour lock): nothing is taken. `wait=False`:
    TourLockTimeout at once when another tour holds it (the catch-up). The recompute of one tour after an admin's atom
    edit does not take it."""
    from services.acp_contract.a3_atomize import stop_if_asked
    from services.export import handler      # lazy: the handler imports this module
    if not on:
        yield
        return
    async with handler.job_session_lock(
            A3_SEGMENT_LOCK_CLASS, "platform", check_stop=lambda: stop_if_asked(should_stop, tour_id, "segment_lock"),
            poll_seconds=handler.A3_TOUR_LOCK_POLL_SECONDS if wait else 0,
            max_wait_seconds=handler.A3_TOUR_LOCK_MAX_WAIT_SECONDS if wait else 0,
            timeout_error=handler.TourLockTimeout):
        yield
