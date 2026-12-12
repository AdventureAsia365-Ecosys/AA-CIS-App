"""AA-1406 (S312) — CIS 540: the Today wait-time setting of the queue content_to_publish ("Sent for your approval") in
shared.setting_definition (conftest replays every migration). Registered once; the row has the CIS 531 shape (app cis,
area today, int hours 1-720, platform scope, single approval, no evidence, no env override, enforced, a label and a
complete EN + VI guide) and equals the compiled default the reader serves; values within their bounds only; a re-run
changes nothing. Runs in a transaction that is rolled back; invented values only."""
import json
import os
import sys

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402
from api.services import today_settings  # noqa: E402
from shared import settings  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
M540 = os.path.join(os.path.dirname(__file__), "..", "..", "api", "migrations",
                    "540_aa1406_today_content_to_publish_sla.sql")
KEY = today_settings.KEYS["content_to_publish"]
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
async def test_540_registered_and_the_row_is_the_compiled_default(conn):
    assert KEY == "cis.today.sla_hours_content_to_publish"
    assert await conn.fetchval("SELECT count(*) AS n FROM shared.schema_versions WHERE version = '540'") == 1
    row = await conn.fetchrow(
        "SELECT default_value::text AS d, min_value::float AS lo, max_value::float AS hi, unit, app, area, scope_kind, "
        "approval, evidence_required, env_override, enforced, value_type, label, "
        "shared.setting_guide_complete(guide) AS guided FROM shared.setting_definition WHERE key = $1", KEY)
    assert row is not None
    d = settings.definition(KEY)
    assert json.loads(row["d"]) == 48 == d.default_value
    assert (row["lo"], row["hi"], row["unit"], row["value_type"]) == (1.0, 720.0, "hours", "int")
    assert (row["app"], row["area"], row["scope_kind"], row["approval"]) == ("cis", "today", "platform", "single")
    assert row["evidence_required"] is False and row["env_override"] is None and row["enforced"] is True
    assert row["guided"] is True and row["label"] == d.label


@pytest.mark.asyncio
async def test_a_value_must_stay_within_its_bounds(conn):
    await _refused(conn, KEY, "0")
    await _refused(conn, KEY, "721")
    assert await conn.fetchval(INS, KEY, "24") is not None


@pytest.mark.asyncio
async def test_540_rerun_changes_nothing(conn):
    body = open(M540, encoding="utf-8").read().replace("BEGIN;", "", 1).rsplit("COMMIT;", 1)[0]
    before = await conn.fetchval("SELECT count(*) AS n FROM shared.setting_definition")
    await conn.execute(body)
    assert await conn.fetchval("SELECT count(*) AS n FROM shared.setting_definition") == before
    assert await conn.fetchval("SELECT count(*) AS n FROM shared.schema_versions WHERE version = '540'") == 1
