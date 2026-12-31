"""AA-1488 (S329) — the setting for how long an import preview is kept, one row of shared.setting_definition (conftest
replays every migration): it equals the compiled default, a value stays within its bounds, a re-run changes nothing.
Runs in a transaction that is rolled back; invented values only."""
import glob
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
MIGRATION = glob.glob(os.path.join(os.path.dirname(__file__), "..", "..", "api", "migrations",
                                   "*_aa1488_preview_keep_setting.sql"))[0]
VERSION = os.path.basename(MIGRATION).split("_aa1488_")[0]      # the number is given at ship
KEY = "cis.content.upload.preview_keep_hours"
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
async def test_the_setting_row_is_the_compiled_default(conn):
    assert KEY in P.KEYS
    row = await conn.fetchrow(
        "SELECT default_value::text AS d, min_value::int AS lo, max_value::int AS hi, unit, app, area, scope_kind, "
        "approval, evidence_required, env_override, enforced, value_type, label, "
        "shared.setting_guide_complete(guide) AS guided "
        "FROM shared.setting_definition WHERE key = $1", KEY)
    d = settings.definition(KEY)
    assert json.loads(row["d"]) == 24 == d.default_value == P.SEEDED[KEY]
    assert (row["lo"], row["hi"], row["unit"], row["value_type"]) == (1, 168, "hours", "int")
    assert (row["app"], row["area"], row["scope_kind"], row["approval"]) == ("cis", "content", "platform", "single")
    assert row["evidence_required"] is False and row["env_override"] is None and row["enforced"] is True
    assert row["guided"] is True and row["label"] == d.label


@pytest.mark.asyncio
async def test_the_hours_stay_within_their_bounds(conn):
    for value in ("0", "169"):
        with pytest.raises(asyncpg.exceptions.CheckViolationError):
            async with conn.transaction():
                await conn.fetchval(INS, KEY, value)
    assert await conn.fetchval(INS, KEY, "1") is not None


@pytest.mark.asyncio
async def test_registered_and_rerun_changes_nothing(conn):
    registered = f"SELECT count(*) AS n FROM shared.schema_versions WHERE version = '{VERSION}'"
    definitions = "SELECT count(*) AS n FROM shared.setting_definition"
    assert await conn.fetchval(registered) == 1
    body = open(MIGRATION, encoding="utf-8").read().replace("BEGIN;", "", 1).rsplit("COMMIT;", 1)[0]
    before = await conn.fetchval(definitions)
    await conn.execute(body)
    assert await conn.fetchval(definitions) == before
    assert await conn.fetchval(registered) == 1
