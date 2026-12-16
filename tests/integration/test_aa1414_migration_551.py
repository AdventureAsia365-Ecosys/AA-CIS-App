"""AA-1414 (S314) — CIS 551: the four photo place settings in shared.setting_definition (conftest replays every
migration). Each row has the content-area shape (app cis, platform scope, single approval, no evidence, no env override,
enforced, a label and a complete EN + VI guide) and equals the compiled default the reader serves; values within their
bounds only; a re-run changes nothing. Runs in a transaction that is rolled back; invented values only."""
import json
import os
import sys

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402
from services.photos import policy as P  # noqa: E402
from shared import settings  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
M551 = os.path.join(os.path.dirname(__file__), "..", "..", "api", "migrations", "551_aa1414_photo_place_settings.sql")
EXPECTED = {   # key: (default, min, max, type)
    P.PLACE_AUTO_MIN_KEY: (0.9, 0.75, 1, "numeric"),
    P.PLACE_REVIEW_MIN_KEY: (0.8, 0.75, 1, "numeric"),
    P.PLACE_MIN_CHARS_KEY: (5, 4, 12, "int"),
    P.PLACE_MATCH_ON_SYNC_KEY: (False, None, None, "bool"),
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
async def test_551_registered_and_the_rows_are_the_compiled_defaults(conn):
    assert set(EXPECTED) == set(P.PLACE_KEYS)
    assert await conn.fetchval("SELECT count(*) AS n FROM shared.schema_versions WHERE version = '551'") == 1
    for key, (default, lo, hi, value_type) in EXPECTED.items():
        row = await conn.fetchrow(
            "SELECT default_value::text AS d, min_value::float AS lo, max_value::float AS hi, app, area, scope_kind, "
            "approval, evidence_required, env_override, enforced, value_type, label, "
            "shared.setting_guide_complete(guide) AS guided FROM shared.setting_definition WHERE key = $1", key)
        assert row is not None, key
        d = settings.definition(key)
        assert json.loads(row["d"]) == default == d.default_value, key
        assert (row["lo"], row["hi"], row["value_type"]) == (lo, hi, value_type), key
        assert (row["app"], row["area"], row["scope_kind"], row["approval"]) == ("cis", "content", "platform", "single")
        assert row["evidence_required"] is False and row["env_override"] is None and row["enforced"] is True, key
        assert row["guided"] is True and row["label"] == d.label, key


@pytest.mark.asyncio
async def test_values_must_stay_within_their_bounds(conn):
    for key, value in ((P.PLACE_AUTO_MIN_KEY, "0.74"), (P.PLACE_AUTO_MIN_KEY, "1.01"), (P.PLACE_REVIEW_MIN_KEY, "0.74"),
                       (P.PLACE_MIN_CHARS_KEY, "3"), (P.PLACE_MIN_CHARS_KEY, "13")):
        with pytest.raises(asyncpg.exceptions.CheckViolationError):
            async with conn.transaction():
                await conn.fetchval(INS, key, value)
    assert await conn.fetchval(INS, P.PLACE_AUTO_MIN_KEY, "0.95") is not None


@pytest.mark.asyncio
async def test_551_rerun_changes_nothing(conn):
    body = open(M551, encoding="utf-8").read().replace("BEGIN;", "", 1).rsplit("COMMIT;", 1)[0]
    before = await conn.fetchval("SELECT count(*) AS n FROM shared.setting_definition")
    await conn.execute(body)
    assert await conn.fetchval("SELECT count(*) AS n FROM shared.setting_definition") == before
