"""AA-1488 — where a running import is, for the page that waits for it: the phase and how many rows are done.

The parser, the model gates and the row placer report to a :class:`Steps`; the job writes it to its progress
(services/jobs/tour_import_job.py). ``Steps()`` reports to nobody (the S3 trigger, the old synchronous route)."""
from __future__ import annotations

import time
from typing import Any, Awaitable, Callable, Optional

READING, CHECKING, COMPARING, SAVING = "reading", "checking", "comparing", "saving"
PHASES = (READING, CHECKING, COMPARING, SAVING)
WRITE_EVERY_S = 1.0          # technical-constant: one progress write a second at most, whatever the number of rows


class Steps:
    def __init__(self, write: Optional[Callable[..., Awaitable[Any]]] = None) -> None:
        self._write = write
        self._phase: Optional[str] = None
        self._written_at = 0.0

    async def at(self, phase: str, done: int = 0, total: int = 0) -> None:
        """A new phase is written at once, a row count at most every WRITE_EVERY_S."""
        now = time.monotonic()
        if self._write is None or (phase == self._phase and now - self._written_at < WRITE_EVERY_S):
            return
        self._phase, self._written_at = phase, now
        await self._write(phase=phase, done=done, total=total)
