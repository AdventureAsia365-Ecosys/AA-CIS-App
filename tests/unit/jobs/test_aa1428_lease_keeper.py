"""AA-1428 — the lease keeper thread (shared/jobs/lease.py) without a database.

The night of 16/12/2026: handlers that kept the worker's event loop busy for longer than the lease lost their jobs to
the worker's own reaper. These tests run the keeper against an in-memory row with the real clock (short leases). The
SQL (heartbeat, take_back, reap, claim) runs on Postgres in tests/integration/test_aa1428_worker_lease.py.
"""
from __future__ import annotations

import asyncio
import threading
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from structlog.testing import capture_logs

from shared.jobs import lease as lease_mod
from shared.jobs import queue, registry
from shared.jobs.lease import CANCEL, LOST, LeaseKeeper
from shared.jobs.worker import Worker

JOB_ID = "00000000-0000-0000-0000-000000001428"


class Row:
    """What heartbeat() / take_back() would answer, and when the keeper asked."""

    def __init__(self):
        self.beats: list[float] = []
        self.answer = (True, False)
        self.fail_next = 0
        self.connects = 0
        self.terminated = 0
        self.threads: set[str] = set()

    async def connect(self):
        self.connects += 1
        return SimpleNamespace(close=AsyncMock(), terminate=self._terminate)

    def _terminate(self):
        self.terminated += 1

    async def heartbeat(self, conn, job_id, worker_id, lease_seconds):
        self.threads.add(threading.current_thread().name)
        if self.fail_next:
            self.fail_next -= 1
            raise ConnectionError("connection is closed")
        self.beats.append(time.monotonic())
        return self.answer


@pytest.fixture
def row(monkeypatch):
    r = Row()
    monkeypatch.setattr(lease_mod, "heartbeat", r.heartbeat)
    monkeypatch.setattr(lease_mod, "take_back", AsyncMock(return_value=False))
    monkeypatch.setattr(lease_mod, "RETRY_SECONDS", 0.02)
    return r


def _job(kind="busy_job"):
    return queue.Job(id=JOB_ID, kind=kind, payload={}, status="running", attempt=1, max_attempts=3,
                     progress={"attempt_started_at": "2026-12-16T15:21:06+00:00"}, cost_usd=0.0)


def _pool():
    pool = MagicMock()
    pool.fetchval = AsyncMock(return_value=0.0)
    return pool


def _keeper(row, *, lease_seconds=1, heartbeat_seconds=0.05):
    return LeaseKeeper("w", row.connect, lease_seconds=lease_seconds, heartbeat_seconds=heartbeat_seconds)


def _kind(*, cap=1, overdue_s=60):
    """A kind whose running job counts as overdue after `overdue_s` (the setting's factor is 2)."""
    return registry.JobKind("busy_job", AsyncMock(), concurrency=cap, expected_seconds=overdue_s / 2)


def _gaps(beats):
    return [b - a for a, b in zip(beats, beats[1:])]


# ── the bug ─────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_the_lease_is_renewed_while_a_handler_blocks_the_worker_loop(row, monkeypatch):
    """A handler that holds the event loop for longer than the lease keeps its job."""
    monkeypatch.setattr(registry, "_KINDS", {})
    blocked = {}

    @registry.job_kind("busy_job", expected_seconds=600)
    async def busy_job(ctx):
        blocked["from"] = time.monotonic()
        while time.monotonic() - blocked["from"] < 1.5:      # CPU-bound, on the worker's loop, 1.5 x the lease
            sum(range(1000))
        blocked["to"] = time.monotonic()
        return {"ok": True}

    w = Worker(_pool(), worker_id="w", lease_seconds=1, heartbeat_seconds=0.1, lease_connect=row.connect)
    complete = AsyncMock(return_value=True)
    with patch.object(queue, "complete", complete), patch.object(queue, "worker_stopped", AsyncMock()), \
            patch.object(w, "_flush_ops_events", AsyncMock()), capture_logs() as logs:
        await w._execute_job(_job())
        await w.shutdown()
        w.leases.stop()
    complete.assert_awaited_once()
    during = [b for b in row.beats if blocked["from"] <= b <= blocked["to"]]
    assert len(during) >= 3 and max(_gaps([blocked["from"], *during, blocked["to"]])) < 1.0
    assert row.threads == {"job-lease-keeper"} and row.connects == 1        # one connection, its own thread
    assert not [e for e in logs if e["event"] == "job_lease_lost"]
    assert len([e for e in logs if e["event"] == "job_worker_loop_blocked"]) == 1      # the stall is one log line


# ── never renew a job whose handler is gone ─────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_a_job_is_not_renewed_after_its_wrapper_ended(row, monkeypatch):
    monkeypatch.setattr(registry, "_KINDS", {})

    @registry.job_kind("busy_job")
    async def failing(ctx):
        await asyncio.sleep(0.15)
        raise RuntimeError("boom")

    w = Worker(_pool(), worker_id="w", heartbeat_seconds=0.05, lease_connect=row.connect)
    # the wrapper itself breaks: the row stays `running`, as after a lost database
    with patch.object(queue, "fail", AsyncMock(side_effect=ConnectionError("db gone"))):
        with pytest.raises(ConnectionError):
            await w._execute_job(_job())
    await asyncio.sleep(0.1)
    n = len(row.beats)
    assert n >= 1
    await asyncio.sleep(0.2)
    assert len(row.beats) == n          # its lease now runs out and a reaper takes the row
    w.leases.stop()


@pytest.mark.asyncio
async def test_a_loop_that_never_answers_again_loses_its_jobs(row):
    keeper = _keeper(row)
    held = keeper.hold(_job(), _kind(cap=1, overdue_s=0.3))
    started = time.monotonic()
    time.sleep(0.8)                     # the worker's loop hangs: nothing answers the keeper
    assert row.beats and max(row.beats) - started < 0.5
    n = len(row.beats)
    await asyncio.sleep(0.15)           # it answers again: renewed again
    assert len(row.beats) > n
    keeper.drop(held)
    keeper.stop()


# ── lost / cancel reach the handler ─────────────────────────────────────────────────────────────

@pytest.mark.asyncio
@pytest.mark.parametrize("answer, why", [((False, False), LOST), ((True, True), CANCEL)])
async def test_the_loop_heartbeat_reports_the_same(row, answer, why):
    row.answer = answer
    beat = lease_mod.LoopHeartbeat(_pool(), "w", lease_seconds=1, heartbeat_seconds=0.02)
    handler = asyncio.create_task(asyncio.sleep(30))
    assert await asyncio.wait_for(beat.watch(beat.hold(_job(), _kind()), handler), 1) == why
    handler.cancel()


@pytest.mark.asyncio
@pytest.mark.parametrize("answer, why", [((False, False), LOST), ((True, True), CANCEL)])
async def test_lost_and_cancel_wake_the_wrapper_at_once(row, answer, why):
    keeper = _keeper(row)
    held = keeper.hold(_job(), _kind(cap=1, overdue_s=60))
    row.answer = answer
    assert await asyncio.wait_for(held.ended, 1) == why
    keeper.stop()


@pytest.mark.asyncio
async def test_a_lost_job_is_tried_back_once_with_its_own_claim(row):
    row.answer = (False, False)
    lease_mod.take_back.return_value = True
    keeper = _keeper(row)
    job = _job()
    held = keeper.hold(job, _kind(cap=2, overdue_s=60))
    await asyncio.sleep(0.12)
    args, kw = lease_mod.take_back.await_args
    assert args[1:] == (job, "w", 1)
    assert kw == {"claimed_at": "2026-12-16T15:21:06+00:00", "cap": 2}
    assert not held.ended.done()        # taken back: the handler goes on
    lease_mod.take_back.return_value = False
    assert await asyncio.wait_for(held.ended, 1) == LOST
    n = lease_mod.take_back.await_count
    await asyncio.sleep(0.12)
    assert lease_mod.take_back.await_count == n     # a lost job is not asked about again
    keeper.stop()


@pytest.mark.asyncio
async def test_an_admin_cancel_stops_the_handler_and_marks_the_row(row, monkeypatch):
    monkeypatch.setattr(registry, "_KINDS", {})
    seen = {}

    @registry.job_kind("busy_job")
    async def long_job(ctx):
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            seen["cancelled"] = True
            raise

    row.answer = (True, True)
    w = Worker(_pool(), worker_id="w", heartbeat_seconds=0.05, lease_connect=row.connect)
    with patch.object(queue, "mark_cancelled", AsyncMock()) as mark, \
            patch("shared.jobs.worker.run_terminal_hook", AsyncMock()) as hook:
        await asyncio.wait_for(w._execute_job(_job()), 2)
    assert seen == {"cancelled": True}
    mark.assert_awaited_once()
    hook.assert_awaited_once()
    w.leases.stop()


# ── the thread itself ───────────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_a_database_error_reconnects_soon(row):
    row.fail_next = 1
    keeper = _keeper(row)
    held = keeper.hold(_job(), _kind(cap=1, overdue_s=60))
    await asyncio.sleep(0.2)
    assert row.connects == 2 and row.terminated == 1 and row.beats
    assert not held.ended.done()        # an unreachable database is not a lost lease
    keeper.stop()


@pytest.mark.asyncio
async def test_stop_ends_the_thread_and_a_dead_thread_is_started_again(row):
    keeper = _keeper(row)
    keeper.hold(_job(), _kind(cap=1, overdue_s=60))
    first = keeper._thread
    assert first.is_alive() and first.daemon
    keeper.ensure_running()
    assert keeper._thread is first      # one thread per worker
    keeper._thread = threading.Thread(target=lambda: None)      # never started: not alive
    with capture_logs() as logs:
        keeper.ensure_running()
    assert keeper._thread.is_alive() and [e["event"] for e in logs][0] == "job_lease_keeper_died"
    second = keeper._thread
    keeper.stop()
    assert not second.is_alive()
    keeper.ensure_running()
    assert keeper._thread is second     # stopped is stopped
    first.join(1)


def test_a_worker_without_a_lease_connection_keeps_its_old_heartbeat():
    """The in-API dev worker (api/main.py): no thread, each job renews from the loop over the pool."""
    assert isinstance(Worker(MagicMock(), worker_id="w").leases, lease_mod.LoopHeartbeat)


def test_the_service_worker_uses_the_keeper():
    import inspect

    from shared.jobs import worker
    assert "lease_connect=lease.connect" in inspect.getsource(worker._main)


@pytest.mark.asyncio
async def test_the_keeper_opens_one_named_connection_with_short_timeouts(monkeypatch):
    import asyncpg
    opened = AsyncMock()
    monkeypatch.setattr(asyncpg, "connect", opened)
    monkeypatch.setattr("shared.secrets.get_database_url", lambda: "postgresql://x:y@127.0.0.1:1/z")
    await lease_mod.connect()
    kw = opened.await_args.kwargs
    assert kw["server_settings"] == {"application_name": "cis-worker-lease"}
    assert kw["command_timeout"] < 20 and kw["timeout"] < 20         # well inside the heartbeat interval
