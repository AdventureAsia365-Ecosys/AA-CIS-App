"""AA-1209 — CIS 527 on a real Postgres (conftest replays every migration): shared.llm_call_daily has the External
Spend tree's counts, sums and last call time, with constant defaults (a row written without them gets 0 / NULL), and a
re-run of 527 changes nothing. Runs in a transaction that is rolled back; invented values only."""
import os
import sys
from datetime import date

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
M527 = os.path.join(os.path.dirname(__file__), "..", "..", "api", "migrations",
                    "527_aa1209_llm_call_daily_tree_counts.sql")
DAY = date(2021, 2, 3)   # far outside every sliding window; rolled back anyway
COLUMNS = {
    "ok_calls": ("bigint", "NO"),
    "ok_eligible_calls": ("bigint", "NO"),
    "truncated_calls": ("bigint", "NO"),
    "atoms_extracted_sum": ("numeric", "NO"),
    "atoms_extracted_count": ("bigint", "NO"),
    "output_len_chars_sum": ("numeric", "NO"),
    "output_len_chars_count": ("bigint", "NO"),
    "last_call_at": ("timestamp with time zone", "YES"),
}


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


@pytest.mark.asyncio
async def test_527_registered(conn):
    assert await conn.fetchval("SELECT count(*) FROM shared.schema_versions WHERE version = '527'") == 1


@pytest.mark.asyncio
async def test_columns_types_and_nullability(conn):
    rows = await conn.fetch(
        "SELECT column_name, data_type, is_nullable FROM information_schema.columns "
        "WHERE table_schema = 'shared' AND table_name = 'llm_call_daily' AND column_name = ANY($1::text[])",
        list(COLUMNS))
    assert {r["column_name"]: (r["data_type"], r["is_nullable"]) for r in rows} == COLUMNS


@pytest.mark.asyncio
async def test_a_row_written_without_the_columns_gets_zero_and_null(conn):
    await conn.execute(
        """INSERT INTO shared.llm_call_daily (day, app, tenant_id, stage, role, model, provider, account, is_shadow,
                                              calls, fallback_calls, tokens_in, tokens_out, cost_usd)
           VALUES ($1, 'cis', NULL, 'probe_527', 'writer', 'probe-model', 'probe', NULL, false, 3, 0, 10, 20, 0.5)""",
        DAY)
    row = await conn.fetchrow("SELECT * FROM shared.llm_call_daily WHERE day = $1 AND stage = 'probe_527'", DAY)
    assert [row[c] for c in COLUMNS if c != "last_call_at"] == [0] * 7
    assert row["last_call_at"] is None


@pytest.mark.asyncio
async def test_rerun_of_527_changes_nothing(conn):
    with open(M527, encoding="utf-8") as f:
        sql = f.read()
    # The file has its own BEGIN/COMMIT: strip them so the re-run stays inside the test's rolled-back transaction.
    await conn.execute(sql.replace("BEGIN;", "").replace("COMMIT;", ""))
    assert await conn.fetchval("SELECT count(*) FROM shared.schema_versions WHERE version = '527'") == 1
