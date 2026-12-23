"""AA-1468 (S320) — CIS NEXT_cis: the three settings of the cheap publish gate in shared.setting_definition (conftest
replays every migration). Registered; each row equals the compiled default the reader serves; values within their
bounds only; platform scope, maker_checker approval with evidence required, enforced, a complete guide; a re-run changes nothing. Rolled back."""
import json
import os
import sys

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402
from services.quality import publish_gate_settings as ps  # noqa: E402
from shared import settings  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
MIG = os.path.join(os.path.dirname(__file__), "..", "..", "api", "migrations",
                   "NEXT_cis_aa1468_publish_gate_settings.sql")
INS = ("INSERT INTO shared.setting_value (key, value, version, proposed_by, reason, evidence_ref) "
       "VALUES ($1, $2::jsonb, 1, 'admin:zz-a', 'zz test: a reason of at least twenty characters', $3) RETURNING id")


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


async def _refused(c, key, value, evidence="zz-replay-run-1"):
    with pytest.raises(asyncpg.exceptions.CheckViolationError):
        async with c.transaction():
            await c.fetchval(INS, key, value, evidence)


@pytest.mark.asyncio
async def test_registered_and_each_row_is_the_compiled_default(conn):
    assert await conn.fetchval(
        "SELECT version AS ok FROM shared.schema_versions WHERE version = 'NEXT_cis'") == "NEXT_cis"
    for key in ps.ALL:
        row = await conn.fetchrow(
            "SELECT default_value::text AS d, min_value::float AS lo, max_value::float AS hi, scope_kind, approval, "
            "evidence_required, env_override, enforced, label, shared.setting_guide_complete(guide) AS guided "
            "FROM shared.setting_definition WHERE key = $1", key)
        assert row is not None, key
        d = settings.definition(key)
        default, lo, hi = ps.SEED[key]
        assert float(json.loads(row["d"])) == float(d.default_value) == float(default)
        assert (row["lo"], row["hi"]) == (float(lo), float(hi))
        assert (row["scope_kind"], row["approval"]) == ("platform", "maker_checker")
        assert row["evidence_required"] is True and row["env_override"] is None and row["enforced"] is True
        assert row["guided"] is True and row["label"] == d.label


@pytest.mark.asyncio
async def test_a_value_must_stay_within_its_bounds(conn):
    await _refused(conn, ps.SAMPLE_PCT, "101")
    await _refused(conn, ps.PRECISION_FLOOR, "0.4")
    await _refused(conn, ps.MIN_LABELS, "5")
    await _refused(conn, ps.PRECISION_FLOOR, "0.6", None)   # a change without its evidence reference
    assert await conn.fetchval(INS, ps.SAMPLE_PCT, "0", "zz-replay-run-1") is not None
    assert await conn.fetchval(INS, ps.PRECISION_FLOOR, "0.8", "zz-replay-run-1") is not None


@pytest.mark.asyncio
async def test_a_rerun_changes_nothing(conn):
    before = await conn.fetchval("SELECT count(*) AS n FROM shared.setting_definition")
    with open(MIG, encoding="utf-8") as f:
        sql = f.read()
    await conn.execute(sql.replace("BEGIN;", "", 1).rsplit("COMMIT;", 1)[0])
    assert await conn.fetchval("SELECT count(*) AS n FROM shared.setting_definition") == before


@pytest.mark.asyncio
async def test_the_meal_promise_setting_no_longer_says_it_never_holds(conn):
    key = "cis.quality_modes.a1_meal_promise"
    row = await conn.fetchrow("SELECT description, guide, default_value::text AS d FROM shared.setting_definition "
                              "WHERE key = $1", key)
    d = settings.definition(key)
    assert row["description"] == d.description and "never holds" not in row["description"]
    assert "held for a person" in json.loads(row["guide"])["en"]["what"]
    assert json.loads(row["d"]) == "redraft"
