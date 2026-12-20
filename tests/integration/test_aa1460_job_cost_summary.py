"""AA-1460 (C4.3 W52) — the Jobs page summary reads the ledger once (JOB_COST_SUMMARY_SQL) instead of summing
JOB_COST_SQL per job row. On a real Postgres it must give exactly the counts and costs of the per-row statement it
replaces (kept here as the reference): jobs with and without a cost stamp, with several ledger rows, with none, a job
just inside the 30-day window and one just outside it whose ledger rows fall inside it, and ledger rows of no job."""
import os
import sys

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402
from api.routers.admin_job_runner import JOB_COST_SUMMARY_SQL  # noqa: E402
from shared.jobs import queue  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
STAGE = "adhoc_aa1460"

REF_SUMMARY_SQL = (
    "SELECT kind, status, count(*)::int AS n, "
    f"coalesce(sum({queue.JOB_COST_SQL}), 0)::float AS cost_usd "
    "FROM shared.job j WHERE created_at >= now() - interval '30 days' GROUP BY kind, status")

# (kind, status, days ago the job was created, handler cost, stamped llm part or None, ledger costs)
JOBS = [
    ("aa1460_write", "succeeded", 1, 0.0, 0.3, (0.1, 0.2)),
    ("aa1460_write", "succeeded", 2, 0.05, 0.0, (0.25,)),
    ("aa1460_write", "failed", 3, 0.0, None, (0.4, 0.01, 0.02)),
    ("aa1460_write", "cancelled", 0, 0.0, 0.0, (0.07,)),
    ("aa1460_fetch", "succeeded", 5, 0.12, None, ()),
    ("aa1460_fetch", "queued", 0, 0.0, None, ()),
    ("aa1460_fetch", "succeeded", 29.9, 0.0, 0.5, (0.5,)),
    ("aa1460_fetch", "succeeded", 30.1, 0.0, 0.0, (0.9,)),   # outside the window, its ledger rows are inside it
    ("aa1460_old", "cancelled", 45, 0.3, None, (1.0,)),
]


@pytest_asyncio.fixture
async def pool():
    p = await asyncpg.create_pool(DSN, min_size=1, max_size=2)
    await p.execute("DELETE FROM shared.job")
    yield p
    await p.execute("DELETE FROM shared.job")
    await p.execute("DELETE FROM shared.llm_call_log WHERE stage = $1", STAGE)
    await p.close()


async def _seed(pool) -> None:
    for kind, status, days, handler, stamped, ledger in JOBS:
        progress = '{}' if stamped is None else f'{{"cost_stamp": {{"llm_usd": {stamped}}}}}'
        job_id = await pool.fetchval(
            "INSERT INTO shared.job (kind, status, cost_usd, progress, created_by, created_at) "
            "VALUES ($1, $2, $3, $4::jsonb, 'test-aa1460', now() - make_interval(secs => $5 * 86400)) RETURNING id",
            kind, status, handler + (stamped or 0.0), progress, days)
        for i, cost in enumerate(ledger):
            # a call of the job runs after the job was created (the ledger row is newer than the job row)
            await pool.execute(
                "INSERT INTO shared.llm_call_log (stage, role, model, cost_usd, quality_signal, job_id, created_at) "
                "VALUES ($1, 'writer', 'model-aa1460', $2, '{}'::jsonb, $3, "
                "now() - make_interval(secs => $4 * 86400) + make_interval(secs => 60 * ($5 + 1)))",
                STAGE, cost, job_id, days, i)
    # ledger rows of no job never count
    await pool.execute(
        "INSERT INTO shared.llm_call_log (stage, role, model, cost_usd, quality_signal) "
        "VALUES ($1, 'writer', 'model-aa1460', 5.0, '{}'::jsonb)", STAGE)


def _by_key(rows) -> dict:
    return {(r["kind"], r["status"]): (r["n"], round(r["cost_usd"], 6)) for r in rows}


@pytest.mark.integration
@pytest.mark.asyncio
async def test_summary_matches_the_per_row_sum(pool):
    await _seed(pool)
    new = _by_key(await pool.fetch(JOB_COST_SUMMARY_SQL))
    assert new == _by_key(await pool.fetch(REF_SUMMARY_SQL))
    assert new[("aa1460_write", "succeeded")] == (2, round(0.0 + 0.3 + 0.05 + 0.25, 6))
    assert new[("aa1460_write", "failed")] == (1, round(0.43, 6))   # no stamp: the column is the handler part
    assert new[("aa1460_fetch", "succeeded")] == (2, round(0.12 + 0.5, 6))  # the 30.1-day-old job is left out
    assert ("aa1460_old", "cancelled") not in new


@pytest.mark.integration
@pytest.mark.asyncio
async def test_summary_route_reads_the_new_statement(pool):
    from unittest.mock import MagicMock

    from api.routers import admin_job_runner

    await _seed(pool)
    request = MagicMock()
    request.app.state.pool = pool
    body = await admin_job_runner.summary(request)
    got = {(c["kind"], c["status"]): (c["n"], round(c["cost_usd"], 6)) for c in body["counts"]}
    assert got == _by_key(await pool.fetch(REF_SUMMARY_SQL))
