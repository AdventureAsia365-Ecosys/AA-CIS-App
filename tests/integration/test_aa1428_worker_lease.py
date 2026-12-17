"""AA-1428 — leases against a real Postgres: the keeper thread, the take-back and the reaper's rules.

Evidence: the night of 16/12/2026 the worker's own reaper re-queued jobs whose handlers were still running, because
CPU-bound handlers starved the heartbeat on the shared event loop past the lease.
"""
import asyncio
import os
import signal
import sys
import time

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402
from shared.jobs import lease, queue, registry  # noqa: E402
from shared.jobs.worker import Worker, serve  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
WORKER_IDS = ("aa1428-a", "aa1428-b")


async def _connect():
    return await asyncpg.connect(DSN, command_timeout=5)


@pytest_asyncio.fixture
async def pool():
    p = await asyncpg.create_pool(DSN, min_size=1, max_size=6)
    await p.execute("DELETE FROM shared.job")
    yield p
    await p.execute("DELETE FROM shared.job")
    await p.execute("DELETE FROM shared.job_worker WHERE worker_id = ANY($1::text[])", list(WORKER_IDS))
    await p.close()


@pytest.fixture
def kinds(monkeypatch):
    monkeypatch.delenv("JOB_WORKER_TASK_REVISION", raising=False)
    monkeypatch.delenv("ECS_CONTAINER_METADATA_URI_V4", raising=False)
    monkeypatch.setattr(registry, "_KINDS", {})
    seen = {"runs": 0}

    @registry.job_kind("block_job", max_attempts=3)
    async def block_job(ctx):
        seen["runs"] += 1
        seen["pid"] = os.getpid()
        time.sleep(2.5)                 # the worker's loop is blocked for 2.5 x the lease
        return {"ok": True}

    @registry.job_kind("slow_job", max_attempts=3)
    async def slow_job(ctx):
        seen["runs"] += 1
        await asyncio.sleep(60)

    return seen


def _worker(pool, worker_id="aa1428-a", **kw):
    kw.setdefault("lease_connect", _connect)
    return Worker(pool, worker_id=worker_id, poll_seconds=0.1, heartbeat_seconds=0.2, lease_seconds=1,
                  reap_every_seconds=0.1, **kw)


async def _row(db, job_id):
    return await db.fetchrow("SELECT status, attempt, locked_by, locked_until, error, progress, "
                             "locked_until > now() AS live FROM shared.job WHERE id = $1::uuid", job_id)


async def _until(pool, job_id, statuses, timeout=10.0):
    row = None
    for _ in range(int(timeout / 0.05)):
        row = await _row(pool, job_id)
        if row["status"] in statuses:
            return row
        await asyncio.sleep(0.05)
    raise AssertionError(f"job {job_id} never reached {statuses}: {dict(row) if row else None}")


REAPER = """
import asyncio, sys, time
import asyncpg
from shared.jobs import queue

async def main(dsn, seconds):
    conn = await asyncpg.connect(dsn)
    end, n = time.monotonic() + seconds, 0
    print("ready", flush=True)
    while time.monotonic() < end:
        n += len((await queue.reap(conn))["requeued"])
        await asyncio.sleep(0.05)
    print(n, flush=True)

asyncio.run(main(sys.argv[1], float(sys.argv[2])))
"""


async def _other_workers_reaper(seconds):
    """Another worker's reaper in its own process: this test's event loop is the one that gets blocked."""
    root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    proc = await asyncio.create_subprocess_exec(
        sys.executable, "-c", REAPER, DSN, str(seconds), cwd=root, env={**os.environ, "PYTHONPATH": root},
        stdout=asyncio.subprocess.PIPE)
    assert (await proc.stdout.readline()).strip() == b"ready"
    return proc


async def _reaped(proc) -> int:
    out, _ = await asyncio.wait_for(proc.communicate(), 20)
    return int(out.strip())


# ── the keeper ──────────────────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
@pytest.mark.parametrize("keeper, reaped", [(True, 0), (False, 1)])
async def test_a_blocked_loop_keeps_its_lease_only_with_the_keeper(pool, kinds, keeper, reaped):
    """The second case is the old heartbeat: it shows that the blocked loop really outlasts the lease here."""
    job_id, _ = await registry.enqueue(pool, "block_job", {})
    other = await _other_workers_reaper(4)
    worker = _worker(pool, lease_connect=_connect if keeper else None)
    job = await queue.claim(pool, worker.worker_id, {"block_job": 1}, worker.lease_seconds)
    await worker._execute_job(job)
    assert await _reaped(other) == reaped
    row = await _row(pool, job_id)
    if keeper:
        assert row["status"] == "succeeded" and row["attempt"] == 1 and kinds["runs"] == 1
    else:
        assert row["status"] == "queued"        # 2.5 s of work thrown away
    worker.leases.stop()


@pytest.mark.asyncio
async def test_a_dead_worker_is_found_after_one_lease(pool, kinds):
    """The keeper lives and dies with the process; a job nobody holds any more is reaped after the lease."""
    job_id, _ = await registry.enqueue(pool, "slow_job", {})
    worker = _worker(pool)
    runner = asyncio.create_task(worker.run())
    await _until(pool, job_id, ("running",))
    await asyncio.sleep(1.5)
    assert (await _row(pool, job_id))["live"]               # held: renewed past the first lease
    worker.leases.stop()                                    # the process is gone, without a release
    await asyncio.sleep(1.3)
    assert (await queue.reap(pool))["requeued"] == [job_id]
    assert (await _row(pool, job_id))["error"] == queue.LEASE_EXPIRED_REQUEUED
    worker._stopping.set()
    for t in list(worker._running.values()):
        t.cancel()
    await runner


@pytest.mark.asyncio
async def test_cancel_and_shutdown_still_work_with_the_keeper(pool, kinds):
    first, _ = await registry.enqueue(pool, "slow_job", {})
    worker = _worker(pool, grace_seconds=1.5)
    served = asyncio.create_task(serve(worker, signals=(signal.SIGTERM,)))
    await _until(pool, first, ("running",))
    await queue.request_cancel(pool, first)
    row = await _until(pool, first, ("cancelled",))
    assert row["error"] == "cancelled by admin"

    second, _ = await registry.enqueue(pool, "slow_job", {})
    await _until(pool, second, ("running",))
    os.kill(os.getpid(), signal.SIGTERM)                    # the grace window (1.5 s) is longer than the lease
    await asyncio.sleep(1.3)
    assert (await _row(pool, second))["live"]               # renewed while draining
    await asyncio.wait_for(served, 10)
    row = await _row(pool, second)
    assert row["status"] == "queued" and row["attempt"] == 0 and row["locked_by"] is None
    assert not worker.leases._thread.is_alive()
    assert not await pool.fetchval("SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND granted")


# ── the take-back ───────────────────────────────────────────────────────────────────────────────

async def _lost(pool, kind="k", **kw):
    """A job claimed by worker a whose row another worker's reaper re-queued: (job, claimed_at)."""
    await queue.enqueue(pool, kind, {}, **kw)
    job = await queue.claim(pool, "aa1428-a", {kind: 5}, 60)
    await pool.execute("UPDATE shared.job SET locked_until = now() - interval '1 second' WHERE id = $1::uuid", job.id)
    assert (await queue.reap(pool))["requeued"] == [job.id]
    return job, job.progress["attempt_started_at"]


async def _take_back(pool, job, claimed_at, cap=1):
    async with pool.acquire() as conn:
        return await lease.take_back(conn, job, "aa1428-a", 60, claimed_at=claimed_at, cap=cap)


@pytest.mark.asyncio
async def test_a_requeued_row_nobody_claimed_is_taken_back(pool):
    job, at = await _lost(pool)
    assert await _take_back(pool, job, at) is True
    row = await _row(pool, job.id)
    assert row["status"] == "running" and row["locked_by"] == "aa1428-a" and row["attempt"] == 1 and row["live"]
    assert row["error"] is None and "lease_taken_back_at" in row["progress"]
    assert await lease.heartbeat(pool, job.id, "aa1428-a", 60) == (True, False)
    assert await queue.complete(pool, job.id, "aa1428-a", {"ok": 1}, None)


@pytest.mark.asyncio
async def test_a_row_another_worker_claimed_is_lost(pool):
    job, at = await _lost(pool)
    other = await queue.claim(pool, "aa1428-b", {"k": 1}, 60)
    assert other.id == job.id and other.attempt == 2
    assert await _take_back(pool, job, at, cap=5) is False
    assert (await _row(pool, job.id))["locked_by"] == "aa1428-b"


@pytest.mark.asyncio
async def test_only_the_same_attempt_is_taken_back(pool):
    """Worker b claimed and released the row since: queued again, the reaper's error still on it, attempt back to 1."""
    job, at = await _lost(pool)
    await queue.claim(pool, "aa1428-b", {"k": 1}, 60)
    assert await queue.release(pool, job.id, "aa1428-b", None) == "queued"
    row = await _row(pool, job.id)
    assert row["attempt"] == job.attempt and row["error"] == queue.LEASE_EXPIRED_REQUEUED
    assert await _take_back(pool, job, at) is False
    # a row this worker released itself is not taken back either (the attempt went down)
    again = await queue.claim(pool, "aa1428-a", {"k": 1}, 60)
    await queue.release(pool, again.id, "aa1428-a", None)
    assert await _take_back(pool, again, again.progress["attempt_started_at"]) is False
    # nor a job that failed into its retry, nor one with no claim mark
    again = await queue.claim(pool, "aa1428-a", {"k": 1}, 60)
    assert await queue.fail(pool, again, "aa1428-a", "boom", retryable=True, cost_usd=None) == "queued"
    assert await _take_back(pool, again, again.progress["attempt_started_at"]) is False
    assert await _take_back(pool, again, None) is False


@pytest.mark.asyncio
async def test_a_take_back_never_passes_the_kind_cap(pool):
    job, at = await _lost(pool)
    await queue.enqueue(pool, "k", {})
    await pool.execute("UPDATE shared.job SET run_after = now() - interval '1 hour' WHERE id <> $1::uuid", job.id)
    assert (await queue.claim(pool, "aa1428-b", {"k": 1}, 60)).id != job.id
    assert await _take_back(pool, job, at, cap=1) is False
    assert (await _row(pool, job.id))["status"] == "queued"
    assert await _take_back(pool, job, at, cap=2) is True


@pytest.mark.asyncio
@pytest.mark.parametrize("round_no", [1, 2, 3, 4, 5, 6])
async def test_take_back_races_another_workers_claim_one_wins(pool, round_no):
    job, at = await _lost(pool)
    back, claimed = await asyncio.gather(_take_back(pool, job, at),
                                         queue.claim(pool, "aa1428-b", {"k": 1}, 60))
    assert back is (claimed is None)
    row = await _row(pool, job.id)
    assert row["status"] == "running" and row["locked_by"] == ("aa1428-a" if back else "aa1428-b")
    assert row["attempt"] == (1 if back else 2)


@pytest.mark.asyncio
async def test_the_running_handler_goes_on_after_a_take_back(pool, kinds):
    job_id, _ = await registry.enqueue(pool, "slow_job", {})
    worker = _worker(pool, grace_seconds=0.1)
    job = await queue.claim(pool, worker.worker_id, {"slow_job": 1}, worker.lease_seconds)
    running = asyncio.create_task(worker._execute_job(job))
    worker._running[job.id] = running
    await asyncio.sleep(0.1)
    await pool.execute("UPDATE shared.job SET locked_until = now() - interval '1 second' WHERE id = $1::uuid", job_id)
    assert (await queue.reap(pool))["requeued"] == [job_id]
    row = await _until(pool, job_id, ("running",), timeout=3)
    assert row["attempt"] == 1 and row["locked_by"] == "aa1428-a" and not running.done()
    await worker.shutdown()
    worker.leases.stop()
    assert (await _row(pool, job_id))["status"] == "queued"


# ── a worker never reaps or re-claims the job it is running ─────────────────────────────────────

@pytest.mark.asyncio
async def test_the_reaper_and_the_claim_leave_this_workers_running_jobs_alone(pool):
    await queue.enqueue(pool, "k", {}, max_attempts=1)
    await queue.enqueue(pool, "k", {})
    last = await queue.claim(pool, "aa1428-a", {"k": 5}, 60)
    more = await queue.claim(pool, "aa1428-a", {"k": 5}, 60)
    await pool.execute("UPDATE shared.job SET locked_until = now() - interval '1 second'")
    running = [last.id, more.id]
    assert await queue.reap(pool, worker_id="aa1428-a", running=running) == {"requeued": [], "failed": []}
    # a row of the same ids that another worker holds is reaped as always; so is one this worker no longer runs
    out = await queue.reap(pool, worker_id="aa1428-b", running=running)
    assert {*out["requeued"], *out["failed"]} == set(running)
    assert await queue.claim(pool, "aa1428-a", {"k": 5}, 60, exclude=running) is None
    assert (await queue.claim(pool, "aa1428-b", {"k": 5}, 60)).attempt == 2
