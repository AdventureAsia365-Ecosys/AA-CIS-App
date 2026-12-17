"""AA-1428 (S314) — the lease keeper: renews the leases of the jobs this worker runs from a thread of its own.

Before, every running job renewed its own lease with a coroutine on the worker's event loop. On the night of 16/12/2026
CPU-bound handlers kept that loop (and the half vCPU) busy for longer than the 90 s lease, so the worker's own reaper
re-queued jobs whose handlers were still running, and hours of work were thrown away.

One daemon OS thread with its own event loop and ONE database connection now renews all of them every
`heartbeat_seconds`. It needs the interpreter for a few milliseconds per beat, and Python hands the GIL over every few
milliseconds whatever a handler does, so a busy loop no longer costs a lease.

What it never does:
- renew a job whose handler is gone: the worker holds a lease only while the job's wrapper (Worker._execute_job) is
  alive, and the keeper stops renewing when the worker's loop has not answered for `max_silent_seconds` (the age at
  which the job counts as overdue anyway): a loop that hangs for good loses its jobs;
- outlive the process: a killed or crashed worker takes the thread with it, so its leases expire after `lease_seconds`
  and any worker's reaper re-queues the jobs, as before.

A row another worker's reaper re-queued although the handler still runs here is taken back when nobody claimed it yet
(queue.take_back); otherwise the job is reported `lost` and the worker cancels the handler, as before.
"""
from __future__ import annotations

import asyncio
import threading
import time
from dataclasses import dataclass, field
from typing import Awaitable, Callable, Optional

import structlog

from . import queue

logger = structlog.get_logger()

LOST = "lost"
CANCEL = "cancel"

STATEMENT_TIMEOUT_S = 5.0  # technical-constant: one single-row UPDATE; a slower one must not hold up the other leases
CONNECT_TIMEOUT_S = 10.0   # technical-constant: well inside the 90 s lease, so a failed connect can be tried again
RETRY_SECONDS = 2.0        # technical-constant: pause after a failed beat (reconnect), instead of a whole heartbeat
JOIN_TIMEOUT_S = 2.0       # technical-constant: the shutdown does not wait longer for the (daemon) thread


@dataclass(eq=False)
class Lease:
    """One running job. `ended` (a future of the worker's loop) resolves to LOST or CANCEL when the handler must stop."""

    job: queue.Job
    cap: int                       # the kind's concurrency cap, for a take-back
    max_silent_seconds: float
    ended: asyncio.Future
    claimed_at: Optional[str] = field(init=False)   # the claim's own mark; a later claim of the same row has another one
    lost: bool = field(default=False, init=False)

    def __post_init__(self) -> None:
        self.claimed_at = (self.job.progress or {}).get("attempt_started_at")

    def end(self, why: str) -> None:
        """Runs on the worker's loop."""
        if not self.ended.done():
            self.ended.set_result(why)


class LeaseKeeper:
    """`connect` opens the keeper's connection (called in the keeper's thread and loop, again after an error)."""

    def __init__(self, worker_id: str, connect: Callable[[], Awaitable], *, lease_seconds: int,
                 heartbeat_seconds: float):
        self.worker_id = worker_id
        self.lease_seconds = lease_seconds
        self.heartbeat_seconds = heartbeat_seconds
        self._connect = connect
        self._conn = None
        self._leases: dict[str, Lease] = {}
        self._loop: Optional[asyncio.AbstractEventLoop] = None   # the worker's loop
        self._loop_seen = 0.0         # time.monotonic() of the worker loop's last answer
        self._blocked_logged = False
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

    # ── called on the worker's loop ───────────────────────────────────────────────────────────
    def hold(self, job: queue.Job, *, cap: int, max_silent_seconds: float) -> Lease:
        """Renews the job's lease from now until drop(). Starts the thread at the first job."""
        self._loop = asyncio.get_running_loop()
        self._answered()
        lease = Lease(job, cap, max_silent_seconds, self._loop.create_future())
        self._leases[job.id] = lease
        self.ensure_running()
        return lease

    def drop(self, lease: Lease) -> None:
        """The job's wrapper ended (or is about to release the row): nothing renews it any more."""
        if self._leases.get(lease.job.id) is lease:
            del self._leases[lease.job.id]

    def ensure_running(self) -> None:
        if self._stop.is_set() or (self._thread is not None and self._thread.is_alive()):
            return
        if self._thread is not None:
            logger.error("job_lease_keeper_died", worker_id=self.worker_id)
        self._thread = threading.Thread(target=self._run, name="job-lease-keeper", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(JOIN_TIMEOUT_S)

    def _answered(self) -> None:
        self._loop_seen = time.monotonic()

    # ── the thread ────────────────────────────────────────────────────────────────────────────
    def _run(self) -> None:
        loop = asyncio.new_event_loop()
        logger.info("job_lease_keeper_started", worker_id=self.worker_id, heartbeat_seconds=self.heartbeat_seconds,
                    lease_seconds=self.lease_seconds)
        try:
            pause = self.heartbeat_seconds
            while not self._stop.wait(pause):
                ok = loop.run_until_complete(self._beat())
                pause = self.heartbeat_seconds if ok else min(RETRY_SECONDS, self.heartbeat_seconds)
            loop.run_until_complete(self._disconnect())
        finally:
            loop.close()

    async def _beat(self) -> bool:
        """Renews every lease once. False = something failed: reconnect and try again soon."""
        self._on_worker_loop(self._answered)
        silent = time.monotonic() - self._loop_seen
        self._log_blocked_loop(silent)
        leases = [x for x in list(self._leases.values()) if not x.lost and silent < x.max_silent_seconds]
        if not leases:
            return True
        ok = True
        try:
            if self._conn is None:
                self._conn = await self._connect()
            for lease in leases:
                ok = await self._renew(lease) and ok
        except Exception as e:  # noqa: BLE001 — the keeper never dies of a database error
            logger.warning("job_lease_beat_failed", worker_id=self.worker_id,
                           error=f"{type(e).__name__}: {str(e)[:200]}")
            ok = False
        if not ok:
            await self._disconnect()
        return ok

    async def _renew(self, lease: Lease) -> bool:
        job = lease.job
        try:
            owned, cancel = await queue.heartbeat(self._conn, job.id, self.worker_id, self.lease_seconds)
            if not owned and self._leases.get(job.id) is lease:
                owned = await queue.take_back(self._conn, job, self.worker_id, self.lease_seconds,
                                              claimed_at=lease.claimed_at, cap=lease.cap)
                if owned:
                    logger.warning("job_lease_taken_back", job_id=job.id, kind=job.kind, attempt=job.attempt)
        except asyncio.TimeoutError:      # e.g. a locked row: the other leases still get their turn
            logger.warning("job_lease_beat_timeout", job_id=job.id, kind=job.kind)
            return False
        if not owned:
            lease.lost = True
            self._on_worker_loop(lease.end, LOST)
        elif cancel:
            self._on_worker_loop(lease.end, CANCEL)
        return True

    def _log_blocked_loop(self, silent: float) -> None:
        """One line per stall of the worker's loop longer than the lease: the stalls that cost jobs before AA-1428."""
        if silent < self.lease_seconds:
            self._blocked_logged = False
        elif self._leases and not self._blocked_logged:
            self._blocked_logged = True
            logger.warning("job_worker_loop_blocked", worker_id=self.worker_id, silent_seconds=round(silent),
                           running=len(self._leases))

    def _on_worker_loop(self, fn, *args) -> None:
        try:
            self._loop.call_soon_threadsafe(fn, *args)
        except RuntimeError:      # the worker's loop is closed: the process is ending
            pass

    async def _disconnect(self) -> None:
        conn, self._conn = self._conn, None
        if conn is None:
            return
        if not self._stop.is_set():     # after an error: drop it at once, the next beat opens a new one
            conn.terminate()
            return
        try:
            await conn.close(timeout=JOIN_TIMEOUT_S)
        except Exception:  # noqa: BLE001 — the process is ending anyway
            conn.terminate()


async def connect():
    """The keeper's one connection (the worker's role and DSN), named apart in pg_stat_activity."""
    import asyncpg

    from shared.secrets import get_database_url

    return await asyncpg.connect(get_database_url(), timeout=CONNECT_TIMEOUT_S, command_timeout=STATEMENT_TIMEOUT_S,
                                 server_settings={"application_name": "cis-worker-lease"})
