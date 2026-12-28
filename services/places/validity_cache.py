"""AA-1474 — the content-validity report as the admin reads it: kept for a minute, read once at a time.

A read takes about 13 s on Dev, so an answer older than a minute is still given at once while a new one is read in the
background (AA-1314); only an answer older than ``SHOW_S`` makes the caller wait. Per process. ``clear`` is called after
a fix is written, so the next read waits for the report that shows it.
"""
from __future__ import annotations

import asyncio
import time
from typing import Optional

import structlog

from services.places import validity

logger = structlog.get_logger()

KEEP_S = 60.0
SHOW_S = 900.0   # technical-constant: how old an answer may be shown while the next one is read
_answers: dict = {}
_refreshing: dict = {}   # country -> the background read under way
_lock = asyncio.Lock()
_READING = object()   # key of the read under way in _answers; clear() removes it with the answers


def clear() -> None:
    _answers.clear()


def _kept(country: Optional[str], max_age_s: float = KEEP_S) -> Optional[tuple]:
    hit = _answers.get(country)
    return hit[1:] if hit and time.monotonic() - hit[0] < max_age_s else None


async def read(pool, country: Optional[str]) -> tuple[dict, list]:
    """(summary, items) of the report. A second caller waits and gets the first one's answer; the connection goes back
    to the pool before the rules run; an answer read before a fix was written is not kept."""
    if (hit := _kept(country)) is not None:
        return hit
    if (old := _kept(country, SHOW_S)) is not None:
        _refresh_soon(pool, country)
        return old
    return await _read(pool, country)


async def _read(pool, country: Optional[str]) -> tuple[dict, list]:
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


def _refresh_soon(pool, country: Optional[str]) -> None:
    """One background read per country at a time; the dict keeps the task alive until it ends."""
    if country in _refreshing:
        return
    task = asyncio.create_task(_refresh(pool, country), name="places-validity-refresh")
    _refreshing[country] = task
    task.add_done_callback(lambda _t: _refreshing.pop(country, None))


async def _refresh(pool, country: Optional[str]) -> None:
    try:
        await _read(pool, country)
    except Exception as err:  # noqa: BLE001 — the old answer stays; the next read tries again
        logger.warning("places_validity_refresh_failed", country=country, error=type(err).__name__)
