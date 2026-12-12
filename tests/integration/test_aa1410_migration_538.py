"""AA-1410 (S312; CIS 538) — the four settings of the custom-role S1 limits, conftest replays every migration.
Registered once; four rows in area content, platform scope, maker_checker, enforced, with a label and a complete EN + VI
guide, each equal to its compiled default and bounds; the switch defaults to shadow; a re-run changes nothing. Runs in
a transaction that is rolled back."""
import json
import os
import sys

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402

from services.content_generation import s1_custom_role_settings as keys  # noqa: E402
from shared import settings  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
M538 = os.path.join(os.path.dirname(__file__), "..", "..", "api", "migrations",
                    "538_aa1410_s1_custom_role_settings.sql")
ROWS_SQL = ("SELECT key, default_value::text AS d, min_value, max_value, allowed_values::text AS allowed, value_type, "
            "area, scope_kind, approval, enforced, label, shared.setting_guide_complete(guide) AS guided "
            "FROM shared.setting_definition WHERE key = ANY($1::text[]) ORDER BY key")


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


def _num(v):
    return None if v is None else float(v)


@pytest.mark.asyncio
async def test_538_registered_once_with_the_four_settings_equal_to_the_compiled_defaults(conn):
    assert await conn.fetchval("SELECT count(*) FROM shared.schema_versions WHERE version = '538'") == 1
    rows = await conn.fetch(ROWS_SQL, list(keys.ALL))
    assert sorted(r["key"] for r in rows) == sorted(keys.ALL)
    for r in rows:
        d = settings.definition(r["key"])
        assert json.loads(r["d"]) == d.default_value, r["key"]
        assert (_num(r["min_value"]), _num(r["max_value"])) == (_num(d.min_value), _num(d.max_value)), r["key"]
        assert (r["value_type"], r["area"], r["scope_kind"], r["approval"], r["enforced"], r["guided"]) == (
            d.value_type, "content", "platform", "maker_checker", True, True), r["key"]
        assert r["label"]
    switch = next(r for r in rows if r["key"] == keys.AUTO_PUBLISH)
    assert json.loads(switch["d"]) == "shadow" and json.loads(switch["allowed"]) == list(keys.MODES)


@pytest.mark.asyncio
async def test_a_rerun_of_538_changes_nothing(conn):
    before = [tuple(r) for r in await conn.fetch(ROWS_SQL, list(keys.ALL))]
    with open(M538, encoding="utf-8") as f:
        await conn.execute(f.read().replace("BEGIN;", "", 1).rsplit("COMMIT;", 1)[0])
    assert [tuple(r) for r in await conn.fetch(ROWS_SQL, list(keys.ALL))] == before
    assert await conn.fetchval("SELECT count(*) FROM shared.schema_versions WHERE version = '538'") == 1
