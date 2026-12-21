"""AA-1402 part B (S318) — CIS NEXT_cis: the seven settings of the weekly place card sample in
shared.setting_definition (conftest replays every migration). Registered; each row equals the compiled default the
reader serves; values within their bounds only; platform scope, single approval, no evidence, enforced; a label and a
complete guide; a re-run changes nothing. Runs in a transaction that is rolled back; invented values only."""
import json
import os
import sys

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402
from services.acp_shared import place_card_sample_settings as ps  # noqa: E402
from shared import settings  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
MIG = os.path.join(os.path.dirname(__file__), "..", "..", "api", "migrations",
                   "NEXT_cis_aa1402_place_card_sample_settings.sql")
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
async def test_registered_and_each_row_is_the_compiled_default(conn):
    assert await conn.fetchval(
        "SELECT version AS ok FROM shared.schema_versions WHERE version = 'NEXT_cis'") == "NEXT_cis"
    for key in ps.ALL:
        row = await conn.fetchrow(
            "SELECT default_value::text AS d, min_value::float AS lo, max_value::float AS hi, area, scope_kind, "
            "approval, evidence_required, env_override, enforced, label, "
            "shared.setting_guide_complete(guide) AS guided FROM shared.setting_definition WHERE key = $1", key)
        assert row is not None, key
        d = settings.definition(key)
        default, lo, hi = ps.SEED[key]
        assert json.loads(row["d"]) == d.default_value == default
        assert (row["lo"], row["hi"]) == (None if lo is None else float(lo), None if hi is None else float(hi))
        assert (row["area"], row["scope_kind"], row["approval"]) == ("content", "platform", "single")
        assert row["evidence_required"] is False and row["env_override"] is None and row["enforced"] is True
        assert row["guided"] is True and row["label"] == d.label


@pytest.mark.asyncio
async def test_a_value_must_stay_within_its_bounds(conn):
    await _refused(conn, ps.SIZE_PER_WEEK, "0")
    await _refused(conn, ps.SIZE_PER_WEEK, "101")
    await _refused(conn, ps.REBUILD_ERROR_PCT, "0.1")
    await _refused(conn, ps.MIN_N, "201")
    await _refused(conn, ps.WINDOW_DAYS, "7")
    assert await conn.fetchval(INS, ps.SIZE_PER_WEEK, "20") is not None
    assert await conn.fetchval(INS, ps.REBUILD_ERROR_PCT, "5") is not None


@pytest.mark.asyncio
async def test_a_rerun_changes_nothing(conn):
    before = await conn.fetchval("SELECT count(*) AS n FROM shared.setting_definition")
    with open(MIG, encoding="utf-8") as f:
        sql = f.read()
    await conn.execute(sql.replace("BEGIN;", "", 1).rsplit("COMMIT;", 1)[0])
    assert await conn.fetchval("SELECT count(*) AS n FROM shared.setting_definition") == before
