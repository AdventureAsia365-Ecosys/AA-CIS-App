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
