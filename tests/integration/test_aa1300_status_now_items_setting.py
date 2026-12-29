"""AA-1300 — cis.ops.status_now_items in shared.setting_definition (conftest replays every migration): the row equals the
compiled default, is maker-checker and enforced, keeps its bounds, and a re-run of the file changes nothing. Runs in a
transaction that is rolled back; invented values only."""
import glob
import json
import os
import sys

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402
from shared import settings  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
FILE = glob.glob(os.path.join(os.path.dirname(__file__), "..", "..", "api", "migrations",
                              "*_aa1300_status_now_items_setting.sql"))[0]
KEY = "cis.ops.status_now_items"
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


@pytest.mark.asyncio
async def test_the_row_is_the_compiled_default(conn):
    row = await conn.fetchrow(
        "SELECT app, area, default_value::text AS d, value_type, min_value::int AS lo, max_value::int AS hi, scope_kind, "
        "approval, env_override, enforced, shared.setting_guide_complete(guide) AS guided "
        "FROM shared.setting_definition WHERE key = $1", KEY)
    assert json.loads(row["d"]) == settings.definition(KEY).default_value == 3
    assert (row["app"], row["area"], row["value_type"], row["lo"], row["hi"]) == ("cis", "ops", "int", 1, 20)
    assert (row["scope_kind"], row["approval"], row["env_override"]) == ("platform", "maker_checker", None)
    assert row["enforced"] is True and row["guided"] is True


@pytest.mark.asyncio
async def test_a_value_stays_between_1_and_20(conn):
    for bad in ("0", "21"):
        with pytest.raises(asyncpg.exceptions.CheckViolationError):
            async with conn.transaction():
                await conn.fetchval(INS, KEY, bad)
    assert await conn.fetchval(INS, KEY, "20") is not None


@pytest.mark.asyncio
async def test_rerun_changes_nothing(conn):
    body = open(FILE, encoding="utf-8").read().replace("BEGIN;", "", 1).rsplit("COMMIT;", 1)[0]
    count = "SELECT count(*) AS n FROM shared.setting_definition"
    before = await conn.fetchval(count)
    await conn.execute(body)
    assert await conn.fetchval(count) == before
