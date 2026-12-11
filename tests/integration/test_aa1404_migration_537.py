"""AA-1404 (S311 scope change; CIS 537) — the settings cis.content.review.policy_assignee and
cis.content.review.policy_reword_hint, conftest replays every migration. Registered once; one enum row in area content
(content_writer | platform_owner | none, default content_writer) and one json row (the hint, EN + VI), single approval,
enforced, with a label and a complete EN + VI guide, equal to the compiled default; a re-run changes nothing. Runs in a
transaction that is rolled back."""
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
M537 = os.path.join(os.path.dirname(__file__), "..", "..", "api", "migrations",
                    "537_aa1404_policy_reword_assignee.sql")
ROW_SQL = ("SELECT key, default_value::text AS d, allowed_values::text AS allowed, value_type, area, approval, "
           "enforced, label, shared.setting_guide_complete(guide) AS guided "
           "FROM shared.setting_definition WHERE key = $1")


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
async def test_537_registered_once_with_the_policy_assignee_equal_to_the_compiled_default(conn):
    assert await conn.fetchval("SELECT count(*) FROM shared.schema_versions WHERE version = '537'") == 1
    r = await conn.fetchrow(ROW_SQL, rs.POLICY_ASSIGNEE)
    assert json.loads(r["d"]) == settings.definition(rs.POLICY_ASSIGNEE).default_value == "content_writer"
    assert tuple(json.loads(r["allowed"])) == rs.POLICY_ASSIGNEE_CHOICES
    assert (r["value_type"], r["area"], r["approval"], r["enforced"], r["guided"]) == (
        "enum", "content", "single", True, True)
    assert r["label"]


@pytest.mark.asyncio
async def test_537_registers_the_reword_hint_equal_to_the_compiled_default(conn):
    r = await conn.fetchrow(ROW_SQL, rs.POLICY_REWORD_HINT)
    assert json.loads(r["d"]) == settings.definition(rs.POLICY_REWORD_HINT).default_value == rs.POLICY_HINT_SEED
    assert (r["value_type"], r["area"], r["approval"], r["enforced"], r["guided"]) == (
        "json", "content", "single", True, True)
    assert r["label"] and r["allowed"] is None


@pytest.mark.asyncio
async def test_the_content_preset_the_setting_names_exists(conn):
    role = await conn.fetchval("SELECT cis_role FROM shared.staff_role_preset WHERE code = $1", rs.CONTENT_PRESET)
    assert role == "custom_content_writer"


@pytest.mark.asyncio
async def test_a_rerun_of_537_changes_nothing(conn):
    keys = (rs.POLICY_ASSIGNEE, rs.POLICY_REWORD_HINT)
    before = [tuple(await conn.fetchrow(ROW_SQL, k)) for k in keys]
    with open(M537, encoding="utf-8") as f:
        await conn.execute(f.read().replace("BEGIN;", "", 1).rsplit("COMMIT;", 1)[0])
    assert [tuple(await conn.fetchrow(ROW_SQL, k)) for k in keys] == before
    assert await conn.fetchval("SELECT count(*) FROM shared.schema_versions WHERE version = '537'") == 1
