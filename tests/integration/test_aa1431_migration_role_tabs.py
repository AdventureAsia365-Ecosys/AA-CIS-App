"""AA-1431 (S315) — CIS NEXT_cis: the setting cis.platform.role_tabs in shared.setting_definition (conftest replays
every migration). Registered once; the row has the settings registry shape (app cis, area platform, json, platform
scope, single approval, no evidence, no env override, enforced, a label and a complete EN + VI guide), equals the
compiled default the reader serves and never lists admin; a value row is accepted; a re-run changes nothing. Runs in a
transaction that is rolled back; invented values only."""
import json
import os
import sys

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402
from api.core import role_tabs  # noqa: E402
from shared import settings  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
MIG = os.path.join(os.path.dirname(__file__), "..", "..", "api", "migrations", "NEXT_cis_aa1431_role_tabs_setting.sql")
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
async def test_registered_and_the_row_is_the_compiled_default(conn):
    assert await conn.fetchval("SELECT count(*) AS n FROM shared.schema_versions WHERE version = 'NEXT_cis'") == 1
    row = await conn.fetchrow(
        "SELECT default_value::text AS d, app, area, scope_kind, approval, evidence_required, env_override, enforced, "
        "value_type, label, shared.setting_guide_complete(guide) AS guided FROM shared.setting_definition "
        "WHERE key = $1", role_tabs.KEY)
    assert row is not None
    d = settings.definition(role_tabs.KEY)
    stored = json.loads(row["d"])
    assert stored == d.default_value and "admin" not in stored
    assert set(stored) == set(role_tabs.NARROWED_ROLES) and role_tabs.value_problem(stored) is None
    assert (row["app"], row["area"], row["scope_kind"], row["approval"], row["value_type"]) == (
        "cis", "platform", "platform", "single", "json")
    assert row["evidence_required"] is False and row["env_override"] is None and row["enforced"] is True
    assert row["guided"] is True and row["label"] == d.label


@pytest.mark.asyncio
async def test_a_value_row_is_accepted(conn):
    assert await conn.fetchval(INS, role_tabs.KEY, json.dumps({"content": ["review"]})) is not None


@pytest.mark.asyncio
async def test_rerun_changes_nothing(conn):
    body = open(MIG, encoding="utf-8").read().replace("BEGIN;", "", 1).rsplit("COMMIT;", 1)[0]
    before = await conn.fetchval("SELECT count(*) AS n FROM shared.setting_definition")
    await conn.execute(body)
    assert await conn.fetchval("SELECT count(*) AS n FROM shared.setting_definition") == before
    assert await conn.fetchval("SELECT count(*) AS n FROM shared.schema_versions WHERE version = 'NEXT_cis'") == 1


@pytest.mark.asyncio
async def test_a_wrong_shape_is_still_refused_by_the_api_not_the_table(conn):
    # The table only checks json; the shape is the settings API's (role_tabs.value_problem), run on propose + approve.
    assert role_tabs.value_problem({"admin": []}) is not None
    with pytest.raises(asyncpg.exceptions.UniqueViolationError):
        async with conn.transaction():
            await conn.fetchval(INS, role_tabs.KEY, "{}")
            await conn.fetchval(INS, role_tabs.KEY, "{}")
