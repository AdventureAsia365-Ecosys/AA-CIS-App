"""AA-1413 (S313) — CIS 542: the three scale settings of the source-by-source photo sync in shared.setting_definition
(conftest replays every migration). Registered once; each row has the content-area shape (app cis, int, platform
scope, single approval, no evidence, no env override, enforced, a label and a complete EN + VI guide) and equals the
compiled default the reader serves; values within their bounds only; a re-run changes nothing. Runs in a transaction
that is rolled back; invented values only."""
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
M542 = os.path.join(os.path.dirname(__file__), "..", "..", "api", "migrations", "542_aa1413_photo_sync_settings.sql")
EXPECTED = {   # key: (default, min, max, unit)
    P.MAX_PARALLEL_SOURCES_KEY: (2, 1, 6, "sources"),
    P.MAX_NEW_PER_RUN_KEY: (600, 1, 20000, "photos"),
    P.WALK_MAX_DEPTH_KEY: (12, 2, 32, "levels"),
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


async def _refused(c, *args):
    with pytest.raises(asyncpg.exceptions.CheckViolationError):
        async with c.transaction():
            await c.fetchval(INS, *args)


@pytest.mark.asyncio
async def test_542_registered_and_the_rows_are_the_compiled_defaults(conn):
    assert set(EXPECTED) == set(P.SCALE_KEYS)
    assert await conn.fetchval("SELECT count(*) AS n FROM shared.schema_versions WHERE version = '542'") == 1
    for key, (default, lo, hi, unit) in EXPECTED.items():
        row = await conn.fetchrow(
            "SELECT default_value::text AS d, min_value::float AS lo, max_value::float AS hi, unit, app, area, "
            "scope_kind, approval, evidence_required, env_override, enforced, value_type, label, "
            "shared.setting_guide_complete(guide) AS guided FROM shared.setting_definition WHERE key = $1", key)
        assert row is not None, key
        d = settings.definition(key)
        assert json.loads(row["d"]) == default == d.default_value, key
        assert (row["lo"], row["hi"], row["unit"], row["value_type"]) == (float(lo), float(hi), unit, "int"), key
        assert (row["app"], row["area"], row["scope_kind"], row["approval"]) == ("cis", "content", "platform", "single")
        assert row["evidence_required"] is False and row["env_override"] is None and row["enforced"] is True, key
        assert row["guided"] is True and row["label"] == d.label, key


@pytest.mark.asyncio
async def test_a_value_must_stay_within_its_bounds(conn):
    await _refused(conn, P.MAX_PARALLEL_SOURCES_KEY, "7")
    await _refused(conn, P.MAX_NEW_PER_RUN_KEY, "0")
    await _refused(conn, P.WALK_MAX_DEPTH_KEY, "1")
    assert await conn.fetchval(INS, P.MAX_PARALLEL_SOURCES_KEY, "3") is not None


@pytest.mark.asyncio
async def test_542_rerun_changes_nothing(conn):
    body = open(M542, encoding="utf-8").read().replace("BEGIN;", "", 1).rsplit("COMMIT;", 1)[0]
    before = await conn.fetchval("SELECT count(*) AS n FROM shared.setting_definition")
    await conn.execute(body)
    assert await conn.fetchval("SELECT count(*) AS n FROM shared.setting_definition") == before
    assert await conn.fetchval("SELECT count(*) AS n FROM shared.schema_versions WHERE version = '542'") == 1
