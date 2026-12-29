"""AA-1488 (S327) — CIS 583: the three word shares of the import's same-tour check in shared.setting_definition (conftest
replays every migration). Each row has the content-area shape and equals the compiled default; a value stays within its
bounds; a re-run changes nothing. Runs in a transaction that is rolled back; invented values only."""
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
M583 = os.path.join(os.path.dirname(__file__), "..", "..", "api", "migrations",
                    "583_aa1488_near_duplicate_settings.sql")
EXPECTED = {   # key: (default, lowest value)
    "cis.content.upload.near_duplicate_itinerary_min": (0.9, 0.5),
    "cis.content.upload.near_duplicate_name_min": (0.8, 0.5),
    "cis.content.upload.variant_name_min": (0.6, 0.3),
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


@pytest.mark.asyncio
async def test_583_setting_rows_are_the_compiled_defaults(conn):
    assert set(EXPECTED) <= set(P.KEYS)
    for key, (default, lo) in EXPECTED.items():
        row = await conn.fetchrow(
            "SELECT default_value::text AS d, min_value::float8 AS lo, max_value::float8 AS hi, unit, app, area, scope_kind, "
            "approval, evidence_required, env_override, enforced, value_type, label, "
            "shared.setting_guide_complete(guide) AS guided FROM shared.setting_definition WHERE key = $1", key)
        assert row is not None, key
        d = settings.definition(key)
        assert json.loads(row["d"]) == default == d.default_value, key
        assert (row["lo"], row["hi"], row["unit"], row["value_type"]) == (lo, 1, "share", "numeric"), key
        assert (row["app"], row["area"], row["scope_kind"], row["approval"]) == ("cis", "content", "platform", "single")
        assert row["evidence_required"] is False and row["env_override"] is None and row["enforced"] is True, key
        assert row["guided"] is True and row["label"] == d.label, key


@pytest.mark.asyncio
@pytest.mark.parametrize("key", sorted(EXPECTED))
async def test_a_share_must_stay_within_its_bounds(conn, key):
    for value in (str(EXPECTED[key][1] - 0.01), "1.01"):
        with pytest.raises(asyncpg.exceptions.CheckViolationError):
            async with conn.transaction():
                await conn.fetchval(INS, key, value)
    assert await conn.fetchval(INS, key, "0.95") is not None


@pytest.mark.asyncio
async def test_583_registered_and_rerun_changes_nothing(conn):
    registered = "SELECT count(*) AS n FROM shared.schema_versions WHERE version = '583'"
    definitions = "SELECT count(*) AS n FROM shared.setting_definition"
    assert await conn.fetchval(registered) == 1
    body = open(M583, encoding="utf-8").read().replace("BEGIN;", "", 1).rsplit("COMMIT;", 1)[0]
    before = await conn.fetchval(definitions)
    await conn.execute(body)
    assert await conn.fetchval(definitions) == before
    assert await conn.fetchval(registered) == 1
