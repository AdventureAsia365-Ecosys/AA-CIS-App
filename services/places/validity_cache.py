"""AA-1474 — the content-validity report as the admin reads it: kept for a minute, read once at a time.

Per process. ``clear`` is called after a fix is written, so the next read shows it.
"""
from __future__ import annotations

import asyncio
import time
from typing import Optional

from services.places import validity

KEEP_S = 60.0
_answers: dict = {}
_lock = asyncio.Lock()
_READING = object()   # key of the read under way in _answers; clear() removes it with the answers


def clear() -> None:
    _answers.clear()


def _kept(country: Optional[str]) -> Optional[tuple]:
    hit = _answers.get(country)
    return hit[1:] if hit and time.monotonic() - hit[0] < KEEP_S else None


async def read(pool, country: Optional[str]) -> tuple[dict, list]:
    """(summary, items) of the report. A second caller waits and gets the first one's answer; the connection goes back
    to the pool before the rules run; an answer read before a fix was written is not kept."""
    if (hit := _kept(country)) is not None:
        return hit
    async with _lock:
        if (hit := _kept(country)) is not None:
            return hit
        reading = _answers[_READING] = object()
        async with pool.acquire() as conn:
            loaded = await validity.load(conn, country)
        summary, items = await validity.findings(*loaded)
        if _answers.get(_READING) is reading:
            _answers[country] = (time.monotonic(), summary, items)
        return summary, items
