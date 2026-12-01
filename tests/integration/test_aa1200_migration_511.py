"""AA-1200 (S300, UI/UX audit M12a) — CIS 511: the TripPlanner planner search floors (English / default 0.35 and
Vietnamese 0.30) in shared.setting_definition
(conftest replays every migration). Registered; the row equals the compiled default and the TripPlanner code default
(AA-TripPlanner-Web backend/tests/test_s279_settings.py); a number of 0..0.9 only; platform scope, single
approval, low impact, no env override, enforced; a label and a complete guide; the TripPlanner role reads it through
catalog.v_app_settings_v1 like its other keys (tested for every key in test_aa1096_migration_415); a re-run changes
nothing. Runs in a transaction that is rolled back; invented values only."""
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
M511 = os.path.join(os.path.dirname(__file__), "..", "..", "api", "migrations",
                    "511_aa1200_tp_search_min_similarity.sql")
KEY = "tripplanner.search.min_similarity"
KEYS = {KEY: 0.35, "tripplanner.search.min_similarity_vi": 0.3}     # English / default and the Vietnamese planner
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
@pytest.mark.parametrize("key", sorted(KEYS))
async def test_511_registered_and_the_rows_are_the_compiled_defaults(conn, key):
    assert await conn.fetchval("SELECT version AS ok FROM shared.schema_versions WHERE version = '511'") == "511"
    row = await conn.fetchrow(
        "SELECT app, default_value::text AS d, value_type, unit, min_value::float8 AS lo, max_value::float8 AS hi, "
        "area, scope_kind, impact, approval, evidence_required, env_override, enforced, label, "
        "shared.setting_guide_complete(guide) AS guided FROM shared.setting_definition WHERE key = $1", key)
    assert row is not None
    d = settings.definition(key)
    assert json.loads(row["d"]) == KEYS[key] == d.default_value
    assert (row["app"], row["value_type"], row["unit"], row["lo"], row["hi"]) == ("tripplanner", "numeric", "score", 0,
                                                                                   0.9)
    assert (row["area"], row["scope_kind"], row["impact"], row["approval"]) == ("search", "platform", "low", "single")
    assert row["evidence_required"] is False and row["env_override"] is None and row["enforced"] is True
    assert row["guided"] is True and row["label"] == d.label


@pytest.mark.asyncio
async def test_a_value_must_be_a_number_inside_the_bounds(conn):
    for bad in ('"0.3"', "-0.1", "0.95", "true"):
        with pytest.raises(asyncpg.exceptions.CheckViolationError):
            async with conn.transaction():
                await conn.fetchval(INS, KEY, bad)
    assert await conn.fetchval(INS, KEY, "0.35") is not None


@pytest.mark.asyncio
async def test_rerun_changes_nothing(conn):
    body = open(M511, encoding="utf-8").read().replace("BEGIN;", "", 1).rsplit("COMMIT;", 1)[0]
    before = await conn.fetchval("SELECT count(*) AS n FROM shared.setting_definition")
    await conn.execute(body)
    assert await conn.fetchval("SELECT count(*) AS n FROM shared.setting_definition") == before
