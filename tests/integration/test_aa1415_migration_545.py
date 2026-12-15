"""AA-1415 phase 2 (S313) — CIS 545: raw_tours keeps the source cells, tab and rows of each uploaded tour, and four
settings of the multi-tab Upload and the sheet backfill (conftest replays every migration). Registered once; the four
columns are nullable with their shape checks; each setting row has the content-area shape and equals the compiled
default the reader serves; values within their bounds only; a re-run changes nothing. Runs in a transaction that is
rolled back; invented values only."""
import json
import os
import sys

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402
from services.ingestion import policy as P  # noqa: E402
from shared import settings  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
M545 = os.path.join(os.path.dirname(__file__), "..", "..", "api", "migrations",
                    "545_aa1415_raw_tours_source_rows.sql")
EXPECTED = {   # key: (default, min, max, unit, value_type)
    P.HEADER_SCAN_ROWS_KEY: (10, 1, 50, "rows", "int"),
    P.LLM_COLUMN_MAP_MIN_PCT_KEY: (30, 0, 100, "%", "pct"),
    P.BACKFILL_MIN_SCORE_KEY: (0.95, 0.5, 1, "score", "numeric"),
    P.BACKFILL_MAX_ITEMS_KEY: (200, 1, 1000, "tours", "int"),
}
COLUMNS = {"raw_data": "jsonb", "source_tab": "text", "source_row_from": "integer", "source_row_to": "integer"}
INS = ("INSERT INTO shared.setting_value (key, value, version, proposed_by, reason, evidence_ref) "
       "VALUES ($1, $2::jsonb, 1, 'admin:zz-a', 'zz test: a reason of at least twenty characters', NULL) RETURNING id")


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


async def _refused(c, *args):
    with pytest.raises(asyncpg.exceptions.CheckViolationError):
        async with c.transaction():
            await c.fetchval(INS, *args)


@pytest.mark.asyncio
async def test_545_registered_and_the_columns_are_nullable(conn):
    assert await conn.fetchval("SELECT count(*) AS n FROM shared.schema_versions WHERE version = '545'") == 1
    rows = await conn.fetch(
        "SELECT column_name AS name, data_type AS kind, is_nullable AS nullable, column_default AS dflt "
        "FROM information_schema.columns WHERE table_schema = 'silver_aa_internal' AND table_name = 'raw_tours' "
        "AND column_name = ANY($1::text[])", list(COLUMNS))
    assert {r["name"]: r["kind"] for r in rows} == COLUMNS
    assert all(r["nullable"] == "YES" and r["dflt"] is None for r in rows)


@pytest.mark.asyncio
async def test_545_shape_checks(conn):
    """A raw_data that is not an object, an empty tab name and an upside-down row range are refused (the constraints
    are checked on a throwaway table with the same definitions, so no raw_tours fixture row is needed)."""
    defs = await conn.fetch(
        "SELECT conname AS name, pg_get_constraintdef(oid) AS def FROM pg_constraint "
        "WHERE conrelid = 'silver_aa_internal.raw_tours'::regclass AND conname = ANY($1::text[])",
        ["raw_tours_raw_data_chk", "raw_tours_source_tab_chk", "raw_tours_source_rows_chk"])
    assert len(defs) == 3
    await conn.execute("CREATE TEMP TABLE zz_545 (raw_data jsonb, source_tab text, source_row_from integer, "
                       "source_row_to integer)")
    for d in defs:
        await conn.execute(f"ALTER TABLE zz_545 ADD CONSTRAINT {d['name']} {d['def']}")
    ok = "INSERT INTO zz_545 VALUES ($1::jsonb, $2, $3, $4)"
    await conn.execute(ok, json.dumps({"cells": {"NAME": "Zz Valley Walk"}}), "Tour Data", 3, 9)
    await conn.execute(ok, None, None, None, None)
    for bad in ((json.dumps(["a"]), None, None, None), (None, "", None, None), (None, "x" * 101, None, None),
                (None, "Tab", 5, 4), (None, "Tab", 0, 1), (None, "Tab", 2, None)):
        with pytest.raises(asyncpg.exceptions.CheckViolationError):
            async with conn.transaction():
                await conn.execute(ok, *bad)


@pytest.mark.asyncio
async def test_545_setting_rows_are_the_compiled_defaults(conn):
    assert set(EXPECTED) == set(P.KEYS)
    for key, (default, lo, hi, unit, vtype) in EXPECTED.items():
        row = await conn.fetchrow(
            "SELECT default_value::text AS d, min_value::float AS lo, max_value::float AS hi, unit, app, area, "
            "scope_kind, approval, evidence_required, env_override, enforced, value_type, label, "
            "shared.setting_guide_complete(guide) AS guided FROM shared.setting_definition WHERE key = $1", key)
        assert row is not None, key
        d = settings.definition(key)
        assert json.loads(row["d"]) == default == d.default_value, key
        assert (row["lo"], row["hi"], row["unit"], row["value_type"]) == (float(lo), float(hi), unit, vtype), key
        assert (row["app"], row["area"], row["scope_kind"], row["approval"]) == ("cis", "content", "platform", "single")
        assert row["evidence_required"] is False and row["env_override"] is None and row["enforced"] is True, key
        assert row["guided"] is True and row["label"] == d.label, key


@pytest.mark.asyncio
async def test_a_value_must_stay_within_its_bounds(conn):
    await _refused(conn, P.HEADER_SCAN_ROWS_KEY, "0")
    await _refused(conn, P.HEADER_SCAN_ROWS_KEY, "51")
    await _refused(conn, P.LLM_COLUMN_MAP_MIN_PCT_KEY, "101")
    await _refused(conn, P.BACKFILL_MIN_SCORE_KEY, "0.4")
    await _refused(conn, P.BACKFILL_MIN_SCORE_KEY, "1.1")
    await _refused(conn, P.BACKFILL_MAX_ITEMS_KEY, "0")
    await _refused(conn, P.BACKFILL_MAX_ITEMS_KEY, "1001")
    assert await conn.fetchval(INS, P.BACKFILL_MIN_SCORE_KEY, "0.9") is not None


@pytest.mark.asyncio
async def test_545_rerun_changes_nothing(conn):
    body = open(M545, encoding="utf-8").read().replace("BEGIN;", "", 1).rsplit("COMMIT;", 1)[0]
    before = await conn.fetchval("SELECT count(*) AS n FROM shared.setting_definition")
    await conn.execute(body)
    assert await conn.fetchval("SELECT count(*) AS n FROM shared.setting_definition") == before
    assert await conn.fetchval("SELECT count(*) AS n FROM shared.schema_versions WHERE version = '545'") == 1
    assert await conn.fetchval(
        "SELECT count(*) AS n FROM pg_constraint WHERE conrelid = 'silver_aa_internal.raw_tours'::regclass "
        "AND conname = ANY($1::text[])", ["raw_tours_raw_data_chk", "raw_tours_source_tab_chk",
                                           "raw_tours_source_rows_chk"]) == 3
