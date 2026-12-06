"""AA-782 — the blog writer A/B script's own SQL on real Postgres (every migration applied): the ledger spend, the run
list, the per-output ledger report, the route / deployment reads and the production blog cost baseline run against the
live column names, and a run's invented ledger rows come back split by output and stage. Rolled back; no model call.
"""
import json
import os
import sys
from contextlib import asynccontextmanager

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402
from scripts.aa782 import blog_writer_ab as ab  # noqa: E402
from services.writer_proof import price  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"


class _Pool:
    """The script's pool interface over one connection (the test's transaction)."""

    def __init__(self, conn):
        self.conn = conn

    @asynccontextmanager
    async def acquire(self):
        yield self.conn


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


async def _row(c, *, eval_run, real_stage, role, usd, stage=ab.STAGE):
    await c.execute(
        "INSERT INTO shared.llm_call_log (stage, role, model, cost_usd, quality_signal, connection_key) "
        "VALUES ($1, $2, 'invented-model', $3, $4::jsonb, 'invented-conn')",
        stage, role, usd, json.dumps({"eval_run": eval_run, "real_stage": real_stage}))


@pytest.mark.asyncio
async def test_every_query_runs_on_the_live_columns(conn):
    await conn.fetch(ab.ROUTE_SQL, ab.ROUTED_STAGE)
    await conn.fetch(ab.DEPLOYS_SQL, "invented-model")
    await conn.fetch(ab.RUNS_SQL, ab.STAGE)
    await conn.fetch(ab.LEDGER_SQL, ab.STAGE, "nothing:%")
    await conn.fetchrow(ab.BASELINE_SQL, ab.PREREG["baseline_days"])
    await conn.fetchrow(price.CATALOG_SQL, "invented-model")
    await conn.fetchrow(price.DEPLOYMENT_SQL, "invented-model", "invented-conn")
    assert await ab.ledger_spend(_Pool(conn)) == 0.0


@pytest.mark.asyncio
async def test_a_run_ledger_splits_by_output_and_stage(conn):
    await _row(conn, eval_run="r1:t9b-006:A:write", real_stage="t9_write", role="writer", usd=0.07)
    await _row(conn, eval_run="r1:t9b-006:B:write", real_stage="t9_write", role="writer", usd=0.02)
    await _row(conn, eval_run="r1:t9b-006:B:panel", real_stage=ab.STAGE, role="judge", usd=0.001)
    await _row(conn, eval_run="r2:t9b-006:A:write", real_stage="t9_write", role="writer", usd=0.5)
    await _row(conn, eval_run="r9:x:A:write", real_stage="t9_write", role="writer", usd=9.0, stage="adhoc_other")
    pool = _Pool(conn)
    rep = await ab.ledger_report(pool, "r1")
    assert rep["total_usd"] == pytest.approx(0.091)
    assert rep["per_stage"]["write:t9_write:writer"]["by_arm"] == {"A": 0.07, "B": 0.02}
    assert rep["per_stage"]["panel:adhoc_aa782:judge"]["calls"] == 1
    assert await ab.ledger_spend(pool) == pytest.approx(0.591)          # every run of the stage, no other stage
    runs = {r["run_id"]: r["usd"] for r in await conn.fetch(ab.RUNS_SQL, ab.STAGE)}
    assert runs == {"r1": pytest.approx(0.091), "r2": pytest.approx(0.5)}
