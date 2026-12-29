"""AA-1492 (S328) — CIS NEXT_cis: the two settings of the internal data check in shared.setting_definition (conftest
replays every migration). Each row equals the compiled default and refuses a value outside its list or bounds; a re-run
changes nothing. Runs in a transaction that is rolled back."""
import json
import os
import sys

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402
from services.quality import internal_data_policy as P  # noqa: E402
from shared import settings  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
MIGRATION = os.path.join(os.path.dirname(__file__), "..", "..", "api", "migrations",
                         "NEXT_cis_aa1492_internal_data_settings.sql")
INS = ("INSERT INTO shared.setting_value (key, value, version, proposed_by, reason, evidence_ref) "
       "VALUES ($1, $2::jsonb, $3, 'admin:zz-a', 'zz test: a reason of at least twenty characters', NULL) RETURNING id")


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
async def test_the_rows_are_the_compiled_defaults(conn):
    for key, default in P.SEEDED.items():
        row = await conn.fetchrow(
            "SELECT default_value::text AS d, value_type, app, area, scope_kind, approval, enforced, label, "
            "allowed_values::text AS allowed, shared.setting_guide_complete(guide) AS guided "
            "FROM shared.setting_definition WHERE key = $1", key)
        d = settings.definition(key)
        assert json.loads(row["d"]) == default == d.default_value, key
        assert (row["app"], row["area"], row["scope_kind"], row["approval"]) == ("cis", "content", "platform", "single")
        assert row["enforced"] is True and row["guided"] is True and row["label"] == d.label, key
        if key == P.MODE_KEY:
            assert row["value_type"] == "enum" and tuple(json.loads(row["allowed"])) == P.MODES


@pytest.mark.asyncio
async def test_a_value_outside_the_list_or_the_bounds_is_refused(conn):
    for key, value in ((P.MODE_KEY, '"block"'), (P.SHORT_NAME_MIN_KEY, "2"), (P.SHORT_NAME_MIN_KEY, "21")):
        with pytest.raises(asyncpg.exceptions.CheckViolationError):
            async with conn.transaction():
                await conn.fetchval(INS, key, value, 1)
    assert await conn.fetchval(INS, P.MODE_KEY, '"hold"', 1) is not None
    assert await conn.fetchval(INS, P.SHORT_NAME_MIN_KEY, "4", 1) is not None


@pytest.mark.asyncio
async def test_registered_and_a_rerun_changes_nothing(conn):
    registered = "SELECT count(*) AS n FROM shared.schema_versions WHERE version = 'NEXT_cis'"
    definitions = "SELECT count(*) AS n FROM shared.setting_definition"
    assert await conn.fetchval(registered) == 1
    body = open(MIGRATION, encoding="utf-8").read().replace("BEGIN;", "", 1).rsplit("COMMIT;", 1)[0]
    before = await conn.fetchval(definitions)
    await conn.execute(body)
    assert await conn.fetchval(definitions) == before and await conn.fetchval(registered) == 1
