"""AA-1410 — the daily AI limit's usage read on the real tables (services/content_generation/s1_daily_cap.read_usage).

Two people's S1 jobs and their ledger rows: each person reads only their own jobs of today (tours: one per s1_rewrite,
the tour list of an s1_batch_ingest; USD: llm_call_log + dfs_call_log of those jobs). Yesterday's jobs, other kinds and
a job cancelled before it started do not count. Runs in a transaction that is rolled back; invented ids only."""
import os
import sys
from datetime import datetime, timedelta, timezone

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402

from services.content_generation import s1_daily_cap as cap  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
ME = "admin:71410000-0000-4000-8000-0000000000a1"
OTHER = "admin:71410000-0000-4000-8000-0000000000b2"
NOW = datetime.now(timezone.utc)
TODAY = cap.day_start(NOW)


@pytest_asyncio.fixture
async def conn():
    c = await asyncpg.connect(DSN)
    tr = c.transaction()
    await tr.start()
    try:
        yield c
    finally:
        await tr.rollback()
        await c.close()


async def _job(c, kind, by, *, at=None, status="succeeded", started=True, payload="{}"):
    at = at or TODAY + timedelta(minutes=1)
    return await c.fetchval(
        """INSERT INTO shared.job (kind, payload, status, created_by, created_at, started_at)
           VALUES ($1, $2::jsonb, $3, $4, $5, $6) RETURNING id""",
        kind, payload, status, by, at, at if started else None)


async def _llm(c, job_id, cost):
    await c.execute(
        """INSERT INTO shared.llm_call_log (stage, role, model, cost_usd, quality_signal, job_id)
           VALUES ('s1_generate', 'writer', 'probe-model', $1, '{}'::jsonb, $2)""", cost, job_id)


async def _dfs(c, job_id, cost):
    await c.execute(
        """INSERT INTO shared.dfs_call_log (endpoint, cost_usd, cache_hit, fetched_live, job_id)
           VALUES ('probe/endpoint', $1, false, true, $2)""", cost, job_id)


@pytest.mark.asyncio
async def test_read_usage_separates_people_and_days(conn):
    a = await _job(conn, "s1_rewrite", ME)
    await _llm(conn, a, 0.40)
    await _llm(conn, a, 0.10)
    b = await _job(conn, "s1_batch_ingest", ME, payload='{"tour_ids": ["t1", "t2", "t3"]}')
    await _llm(conn, b, 1.00)
    s = await _job(conn, "s1_seo_prefetch", ME)
    await _dfs(conn, s, 0.25)
    # not counted: cancelled before it started, yesterday, another kind, another person
    await _job(conn, "s1_rewrite", ME, status="cancelled", started=False)
    y = await _job(conn, "s1_rewrite", ME, at=TODAY - timedelta(hours=2))
    await _llm(conn, y, 5.0)
    o = await _job(conn, "a3_atomize", ME)
    await _llm(conn, o, 7.0)
    other = await _job(conn, "s1_rewrite", OTHER)
    await _llm(conn, other, 3.0)

    mine = await cap.read_usage(conn, ME, TODAY)
    assert mine.tours_used == 4 and mine.usd_used == pytest.approx(1.75)
    theirs = await cap.read_usage(conn, OTHER, TODAY)
    assert theirs.tours_used == 1 and theirs.usd_used == pytest.approx(3.0)
    nobody = await cap.read_usage(conn, "admin:71410000-0000-4000-8000-0000000000c9", TODAY)
    assert (nobody.tours_used, nobody.usd_used) == (0, 0.0)


# AA-1478: the race test runs on its own frozen day (23:59:30 UTC on the last day of a month, so the next start is the
# next day and month) and its own two people (new ids each run); the wall clock never decides which day counts.
RACE_CLOCK = datetime(2026, 11, 30, 23, 59, 30, tzinfo=timezone.utc)


@pytest.mark.asyncio
async def test_parallel_reservations_of_one_person_queue_only_what_the_limit_allows(monkeypatch):
    """Negative (check-then-act): 9 of 10 tours used, three parallel starts of the same person on three connections of
    a real pool: the per-person advisory lock serializes them, so exactly one job row is written and two are refused
    (409). Another person's start is not blocked by the lock. Committed rows (the lock is released at commit); the
    test deletes its own rows. Its people are new ids of this run and its day is RACE_CLOCK's (AA-1478: the nightly
    random-order run went red when the module-level day and the service's wall-clock day differed)."""
    import asyncio
    import uuid

    from fastapi import HTTPException

    from shared.jobs import queue

    racer, other = f"admin:{uuid.uuid4()}", f"admin:{uuid.uuid4()}"
    key_prefix = f"aa1410-race:{uuid.uuid4().hex}"
    actor_of = {"racer": racer, "other": other}
    day = cap.day_start(RACE_CLOCK)
    monkeypatch.setattr(cap, "is_capped", lambda _r: True)
    monkeypatch.setattr(cap, "verified_actor", lambda r: actor_of[r])

    async def limits():
        return 10, 10.0

    monkeypatch.setattr(cap, "_limits", limits)
    pool = await asyncpg.create_pool(DSN, min_size=1, max_size=5)
    try:
        async with pool.acquire() as c:
            for i in range(9):
                await _job(c, "s1_rewrite", racer, at=day + timedelta(minutes=1), payload='{"n": %d}' % i)

        async def start(who, n):
            async with cap.reserve(pool, who, 1, now=RACE_CLOCK) as (_decision, db):
                await asyncio.sleep(0.05)        # the window the check-then-act race used
                await queue.enqueue(db, "s1_rewrite", {"probe": n}, idempotency_key=f"{key_prefix}:{who}:{n}",
                                    created_by=actor_of[who])

        # gather awaits every start, the refused ones included, before anything is read
        out = await asyncio.gather(*(start("racer", n) for n in range(3)), start("other", 9),
                                   return_exceptions=True)
        assert all(o is None or isinstance(o, HTTPException) for o in out), out
        refused = [o for o in out if isinstance(o, HTTPException)]
        assert len(refused) == 2 and {e.status_code for e in refused} == {409}
        assert out[3] is None                    # the other person passed
        async with pool.acquire() as c:
            assert (await cap.read_usage(c, racer, day)).tours_used == 10
            assert (await cap.read_usage(c, other, day)).tours_used == 1
            queued = await c.fetch("SELECT created_by AS who FROM shared.job WHERE idempotency_key LIKE $1",
                                   key_prefix + ":%")
            assert sorted(r["who"] for r in queued) == sorted([racer, other])
    finally:
        async with pool.acquire() as c:
            await c.execute("DELETE FROM shared.job WHERE created_by = ANY($1::text[])", [racer, other])
        await pool.close()
