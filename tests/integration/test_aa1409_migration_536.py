"""AA-1409 (S311; CIS 536) — the setting cis.content.review.expire_live_days, conftest replays every migration.
Registered once; one row in area content, int days 0-90, default 0, single approval, enforced, with a label and a
complete EN + VI guide, equal to the compiled default; a re-run changes nothing. Runs in a transaction that is rolled
back."""
import json
import os
import sys

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402

from services.quality import review_settings as rs  # noqa: E402
from shared import settings  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
M536 = os.path.join(os.path.dirname(__file__), "..", "..", "api", "migrations",
                    "536_aa1409_review_expire_live_setting.sql")
ROW_SQL = ("SELECT key, default_value::text AS d, min_value, max_value, value_type, unit, area, approval, enforced, "
           "label, shared.setting_guide_complete(guide) AS guided FROM shared.setting_definition WHERE key = $1")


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
async def test_536_registered_once_with_the_expire_setting_equal_to_the_compiled_default(conn):
    assert await conn.fetchval("SELECT count(*) FROM shared.schema_versions WHERE version = '536'") == 1
    r = await conn.fetchrow(ROW_SQL, rs.EXPIRE_LIVE_DAYS)
    assert json.loads(r["d"]) == settings.definition(rs.EXPIRE_LIVE_DAYS).default_value == 0
    assert (int(r["min_value"]), int(r["max_value"])) == (0, 90)
    assert (r["value_type"], r["unit"], r["area"], r["approval"], r["enforced"], r["guided"]) == (
        "int", "days", "content", "single", True, True)
    assert r["label"]


@pytest.mark.asyncio
async def test_a_rerun_of_536_changes_nothing(conn):
    before = tuple(await conn.fetchrow(ROW_SQL, rs.EXPIRE_LIVE_DAYS))
    with open(M536, encoding="utf-8") as f:
        await conn.execute(f.read().replace("BEGIN;", "", 1).rsplit("COMMIT;", 1)[0])
    assert tuple(await conn.fetchrow(ROW_SQL, rs.EXPIRE_LIVE_DAYS)) == before
    assert await conn.fetchval("SELECT count(*) FROM shared.schema_versions WHERE version = '536'") == 1
