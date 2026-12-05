"""AA-1279 (S305, root audit S300 section 7.1 D6) — CIS 524: the six settings of the nightly LLM cost reconciliation in
shared.setting_definition (conftest replays every migration). Registered; each row equals the compiled default the
reader serves; numeric values within their bounds only; platform scope, single approval, no evidence, enforced; a label
and a complete guide; a re-run changes nothing. Runs in a transaction that is rolled back; invented values only."""
import json
import os
import sys

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402
from services.llm_cost import reconcile_settings as rs  # noqa: E402
from shared import settings  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
M524 = os.path.join(os.path.dirname(__file__), "..", "..", "api", "migrations",
                    "524_aa1279_llm_reconcile_settings.sql")
INS = ("INSERT INTO shared.setting_value (key, value, version, proposed_by, reason, evidence_ref) "
       "VALUES ($1, $2::jsonb, 1, 'admin:zz-a', 'zz test: a reason of at least twenty characters', NULL) RETURNING id")
BOUNDS = {rs.TOLERANCE_PCT: (0.0, 100.0, "%"), rs.NOISE_FLOOR_USD: (0.0, 10.0, "USD"),
          rs.RATIO_LIMIT: (1.5, 100.0, "x"), rs.RATIO_FLOOR_USD: (0.0, 10.0, "USD"),
          rs.NIGHTLY_DAYS: (1.0, 31.0, "days"), rs.VIEW_CHANGES: (None, None, None)}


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
async def test_524_registered_and_each_row_is_the_compiled_default(conn):
    assert await conn.fetchval("SELECT version AS ok FROM shared.schema_versions WHERE version = '524'") == "524"
    for key, (lo, hi, unit) in BOUNDS.items():
        row = await conn.fetchrow(
            "SELECT default_value::text AS d, min_value::float AS lo, max_value::float AS hi, unit, area, scope_kind, "
            "approval, evidence_required, env_override, enforced, label, "
            "shared.setting_guide_complete(guide) AS guided FROM shared.setting_definition WHERE key = $1", key)
        assert row is not None, key
        d = settings.definition(key)
        assert json.loads(row["d"]) == d.default_value
        assert (row["lo"], row["hi"], row["unit"]) == (lo, hi, unit)
        assert (row["area"], row["scope_kind"], row["approval"]) == ("spend", "platform", "single")
        assert row["evidence_required"] is False and row["env_override"] is None and row["enforced"] is True
        assert row["guided"] is True and row["label"] == d.label


@pytest.mark.asyncio
async def test_a_value_must_stay_within_its_bounds(conn):
    await _refused(conn, rs.NIGHTLY_DAYS, "0")
    await _refused(conn, rs.NIGHTLY_DAYS, "32")
    await _refused(conn, rs.TOLERANCE_PCT, "101")
    await _refused(conn, rs.NOISE_FLOOR_USD, "11")
    await _refused(conn, rs.RATIO_LIMIT, "1.2")
    await _refused(conn, rs.RATIO_LIMIT, "101")
    await _refused(conn, rs.RATIO_FLOOR_USD, "11")
    assert await conn.fetchval(INS, rs.NIGHTLY_DAYS, "14") is not None
    assert await conn.fetchval(INS, rs.TOLERANCE_PCT, "2.5") is not None
    assert await conn.fetchval(INS, rs.NOISE_FLOOR_USD, "0.002") is not None
    assert await conn.fetchval(INS, rs.RATIO_LIMIT, "3.5") is not None
    assert await conn.fetchval(INS, rs.RATIO_FLOOR_USD, "0.001") is not None
    value = json.dumps({"zz-one": {"changed_on": "2026-01-02", "trust_after_days": 3}})
    assert await conn.fetchval(INS, rs.VIEW_CHANGES, value) is not None


@pytest.mark.asyncio
async def test_rerun_changes_nothing(conn):
    body = open(M524, encoding="utf-8").read().replace("BEGIN;", "", 1).rsplit("COMMIT;", 1)[0]
    before = await conn.fetchval("SELECT count(*) AS n FROM shared.setting_definition")
    await conn.execute(body)
    assert await conn.fetchval("SELECT count(*) AS n FROM shared.setting_definition") == before
