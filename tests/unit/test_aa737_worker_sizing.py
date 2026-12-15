"""AA-1425 (S313 lessons guard; lesson AA-737): more job slots also means more executor threads and DB links.

LangGraph runs its sync nodes on the loop's default executor, sized from the CPU count (6 threads on the worker task),
and every running job holds a pool connection: raising ``JOB_WORKER_MAX_PARALLEL`` alone was capped by both without a
word. ``worker._main`` derives them from the slots; here its start runs up to the pool (a fake that stops it).
"""
from __future__ import annotations

import asyncio
from unittest.mock import MagicMock

import asyncpg
import pytest

from shared.jobs import lanes, worker


class _Started(Exception):
    pass


@pytest.mark.parametrize("max_parallel", [1, 8, 20])
def test_executor_threads_and_db_pool_grow_with_the_slots(monkeypatch, max_parallel):
    seen: dict = {}

    async def create_pool(dsn, **kw):
        seen["pool_max"] = kw["max_size"]
        raise _Started

    monkeypatch.setenv("JOB_WORKER_MAX_PARALLEL", str(max_parallel))
    monkeypatch.setattr(worker, "load_kinds", MagicMock())
    monkeypatch.setattr("shared.secrets.get_database_url", lambda: "postgresql://x:y@127.0.0.1:1/z")
    monkeypatch.setattr(asyncpg, "create_pool", create_pool)

    async def start():
        loop = asyncio.get_running_loop()
        monkeypatch.setattr(loop, "set_default_executor", lambda ex: seen.update(threads=ex._max_workers))
        await worker._main()

    with pytest.raises(_Started):
        asyncio.run(start())
    slots = max_parallel + lanes.monitor_slots_bound()
    assert seen["threads"] >= slots, f"{seen['threads']} threads for {slots} slots: a job waits for a thread"
    assert seen["pool_max"] >= slots + 2, f"{seen['pool_max']} connections for {slots} slots"
