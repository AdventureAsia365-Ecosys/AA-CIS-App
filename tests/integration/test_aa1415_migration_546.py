"""AA-1415 phase 2 (S313) — CIS 546: the four settings of the multi-tab Upload and the sheet backfill in
shared.setting_definition (conftest replays every migration). Registered once; each row has the content-area shape (app
cis, platform scope, single approval, no evidence, no env override, enforced, a label and a complete EN + VI guide) and
equals the compiled default the reader serves; values within their bounds only; a re-run changes nothing. Runs in a
transaction that is rolled back; invented values only."""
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
M546 = os.path.join(os.path.dirname(__file__), "..", "..", "api", "migrations",
                    "546_aa1415_upload_backfill_settings.sql")
EXPECTED = {   # key: (default, min, max, unit, value_type)
    P.HEADER_SCAN_ROWS_KEY: (10, 1, 50, "rows", "int"),
    P.LLM_COLUMN_MAP_MIN_PCT_KEY: (30, 0, 100, "%", "pct"),
    P.BACKFILL_MIN_SCORE_KEY: (0.95, 0.5, 1, "score", "numeric"),
    P.BACKFILL_MAX_ITEMS_KEY: (200, 1, 1000, "tours", "int"),
}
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
async def test_546_setting_rows_are_the_compiled_defaults(conn):
    assert set(EXPECTED) == set(P.KEYS) - {P.RECONCILE_MIN_SCORE_KEY}   # CIS 547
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
async def test_546_registered_and_rerun_changes_nothing(conn):
    assert await conn.fetchval("SELECT count(*) AS n FROM shared.schema_versions WHERE version = '546'") == 1
    body = open(M546, encoding="utf-8").read().replace("BEGIN;", "", 1).rsplit("COMMIT;", 1)[0]
    before = await conn.fetchval("SELECT count(*) AS n FROM shared.setting_definition")
    await conn.execute(body)
    assert await conn.fetchval("SELECT count(*) AS n FROM shared.setting_definition") == before
    assert await conn.fetchval("SELECT count(*) AS n FROM shared.schema_versions WHERE version = '546'") == 1
