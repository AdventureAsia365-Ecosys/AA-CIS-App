"""AA-1281 (S306) — CIS 525: the four settings of the weekly golden-subset eval in shared.setting_definition (conftest
replays every migration). Registered; each row equals the compiled default the reader serves; values within their
bounds only; platform scope, single approval, no evidence, enforced; a label and a complete guide; a re-run changes
nothing. Runs in a transaction that is rolled back; invented values only."""
import json
import os
import sys

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402
from services.writer_proof import weekly_settings as ws  # noqa: E402
from shared import settings  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
M525 = os.path.join(os.path.dirname(__file__), "..", "..", "api", "migrations",
                    "525_aa1281_golden_weekly_eval_settings.sql")
INS = ("INSERT INTO shared.setting_value (key, value, version, proposed_by, reason, evidence_ref) "
       "VALUES ($1, $2::jsonb, 1, 'admin:zz-a', 'zz test: a reason of at least twenty characters', NULL) RETURNING id")
ROWS = {ws.ENABLED: ("quality", None, None, None), ws.CAP_USD: ("spend", 0.05, 5.0, "USD"),
        ws.ITEMS_PER_STAGE: ("quality", 3.0, 10.0, "samples"), ws.MARGIN_CLAIMS: ("quality", 0.5, 10.0, "claims")}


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
async def test_525_registered_and_each_row_is_the_compiled_default(conn):
    assert await conn.fetchval("SELECT version AS ok FROM shared.schema_versions WHERE version = '525'") == "525"
    for key, (area, lo, hi, unit) in ROWS.items():
        row = await conn.fetchrow(
            "SELECT default_value::text AS d, min_value::float AS lo, max_value::float AS hi, unit, area, scope_kind, "
            "approval, evidence_required, env_override, enforced, label, "
            "shared.setting_guide_complete(guide) AS guided FROM shared.setting_definition WHERE key = $1", key)
        assert row is not None, key
        d = settings.definition(key)
        assert json.loads(row["d"]) == d.default_value
        assert (row["area"], row["lo"], row["hi"], row["unit"]) == (area, lo, hi, unit)
        assert (row["scope_kind"], row["approval"]) == ("platform", "single")
        assert row["evidence_required"] is False and row["env_override"] is None and row["enforced"] is True
        assert row["guided"] is True and row["label"] == d.label


@pytest.mark.asyncio
async def test_the_defaults_are_the_approved_values(conn):
    assert settings.definition(ws.ENABLED).default_value is True
    assert settings.definition(ws.CAP_USD).default_value == 1
    assert settings.definition(ws.ITEMS_PER_STAGE).default_value == 3
    assert settings.definition(ws.MARGIN_CLAIMS).default_value == 4


@pytest.mark.asyncio
async def test_a_value_must_stay_within_its_bounds(conn):
    await _refused(conn, ws.CAP_USD, "0.01")
    await _refused(conn, ws.CAP_USD, "5.5")
    await _refused(conn, ws.ITEMS_PER_STAGE, "2")
    await _refused(conn, ws.ITEMS_PER_STAGE, "11")
    await _refused(conn, ws.MARGIN_CLAIMS, "0.2")
    await _refused(conn, ws.MARGIN_CLAIMS, "12")
    assert await conn.fetchval(INS, ws.CAP_USD, "2") is not None
    assert await conn.fetchval(INS, ws.ITEMS_PER_STAGE, "5") is not None
    assert await conn.fetchval(INS, ws.MARGIN_CLAIMS, "2.5") is not None
    assert await conn.fetchval(INS, ws.ENABLED, "false") is not None


@pytest.mark.asyncio
async def test_a_rerun_changes_nothing(conn):
    before = await conn.fetch("SELECT key, default_value::text AS d, guide::text AS g FROM shared.setting_definition "
                              "WHERE key = ANY($1::text[]) ORDER BY key", list(ws.ALL))
    with open(M525, encoding="utf-8") as f:
        sql = f.read().replace("BEGIN;", "", 1).rsplit("COMMIT;", 1)[0]
    await conn.execute(sql)
    after = await conn.fetch("SELECT key, default_value::text AS d, guide::text AS g FROM shared.setting_definition "
                             "WHERE key = ANY($1::text[]) ORDER BY key", list(ws.ALL))
    assert [dict(r) for r in before] == [dict(r) for r in after] and len(after) == 4
