"""AA-1110 (S326) — the setting cis.staff.delegate_roles in shared.setting_definition (conftest replays every migration):
the row equals the compiled default, names no administrator or custom role, accepts an ordinary list and refuses an
administrator role; a re-run changes nothing. Runs in a transaction that is rolled back; invented values only."""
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
KEY = "cis.staff.delegate_roles"
NEVER = {"cis:admin", "booking:admin", "crm:platform_admin"}
MIG = glob.glob(os.path.join(os.path.dirname(__file__), "..", "..", "api", "migrations",
                             "*_aa1110_staff_delegate_roles_setting.sql"))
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
async def test_the_row_is_the_compiled_default_and_names_no_admin_role(conn):
    row = await conn.fetchrow(
        "SELECT default_value::text AS d, allowed_values::text AS a, value_type, approval, impact, env_override, "
        "enforced, shared.setting_guide_complete(guide) AS guided FROM shared.setting_definition WHERE key = $1", KEY)
    d = settings.definition(KEY)
    default, allowed = json.loads(row["d"]), json.loads(row["a"])
    assert default == d.default_value and allowed == list(d.allowed_values)
    assert set(default) <= set(allowed) and not NEVER & set(allowed)
    assert not any(":custom_" in v for v in allowed)
    assert (row["value_type"], row["approval"], row["impact"]) == ("list", "maker_checker", "high")
    assert row["env_override"] is None and row["enforced"] is True and row["guided"] is True


@pytest.mark.asyncio
async def test_an_ordinary_list_is_accepted(conn):
    assert await conn.fetchval(INS, KEY, json.dumps(["cis:content", "crm:support"])) is not None


@pytest.mark.asyncio
@pytest.mark.parametrize("role", ["cis:admin", "booking:admin", "crm:platform_admin", "cis:custom_zz_role"])
async def test_an_administrator_or_custom_role_is_refused(conn, role):
    with pytest.raises(asyncpg.PostgresError):
        await conn.fetchval(INS, KEY, json.dumps(["cis:content", role]))


@pytest.mark.asyncio
async def test_rerun_changes_nothing(conn):
    assert len(MIG) == 1
    with open(MIG[0], encoding="utf-8") as f:
        body = f.read().replace("BEGIN;", "", 1).rsplit("COMMIT;", 1)[0]
    before = await conn.fetchval("SELECT count(*) AS n FROM shared.setting_definition")
    await conn.execute(body)
    assert await conn.fetchval("SELECT count(*) AS n FROM shared.setting_definition") == before
