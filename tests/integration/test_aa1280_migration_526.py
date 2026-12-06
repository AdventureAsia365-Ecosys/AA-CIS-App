"""AA-1280 (S306) — CIS 526: TripPlanner's own share of each connection budget it can call (seed 5 USD) and its
connection-share stop on by default. conftest replays the file (no connection has a total there, so it seeds nothing
and edits the setting); this module writes invented connections with totals in a transaction that is rolled back,
re-runs the body and checks:

  * a share row (app tripplanner, version 1, 5 USD) on every Bedrock connection TripPlanner holds credentials for
    (task_role; assume_role with BEDROCK_ACCT_PRIMARY or BEDROCK_ACCT_PAYER) that has a total, and the CIS remainder
    lowered by it (CIS 455's trigger);
  * none on another kind, on a connection without a total, where TripPlanner already has a row (an admin's value is
    kept), or where the remainder would fall below CIS's month-to-date spend (the seed never stops CIS);
  * the setting's default is true and equals the compiled default (description and guide too), approval unchanged;
  * a re-run changes nothing.
Invented connection keys, stages and amounts only.
"""
import json
import os
import pathlib
import sys

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402
from shared import settings  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
M526 = os.path.join(os.path.dirname(__file__), "..", "..", "api", "migrations",
                    "526_aa1280_tripplanner_connection_shares.sql")
KEY = "tripplanner.spend.connection_share_enforce"
# key: (kind, auth_mode, account_id_env, total USD or None, CIS spend this month)
CONNECTIONS = {
    "zz-task": ("bedrock", "task_role", None, 40, 0),
    "zz-sat-primary": ("bedrock", "assume_role", "BEDROCK_ACCT_PRIMARY", 100, 10),
    "zz-sat-payer": ("bedrock", "assume_role", "BEDROCK_ACCT_PAYER", 100, 0),
    "zz-sat-busy": ("bedrock", "assume_role", "BEDROCK_ACCT_PAYER", 20, 18),     # 20 - 5 < 18: skipped
    "zz-no-total": ("bedrock", "task_role", None, None, 0),
    "zz-mock": ("mock", "none", None, 50, 0),
}


def _body() -> str:
    return pathlib.Path(M526).read_text(encoding="utf-8").replace("BEGIN;", "", 1).rsplit("COMMIT;", 1)[0]


@pytest_asyncio.fixture
async def conn():
    c = await asyncpg.connect(DSN)
    tr = c.transaction()
    await tr.start()
    try:
        for key, (kind, auth, env, total, spent) in CONNECTIONS.items():
            await c.execute(
                "INSERT INTO shared.llm_provider_connection (connection_key, kind, auth_mode, label, account_id_env, "
                "region, data_scope, enabled, updated_by) VALUES ($1, $2, $3, $1, $4, 'us-west-1', 'aws_only', false, "
                "'test')",
                key, kind, auth, env)
            if total is not None:
                await c.execute(
                    "INSERT INTO shared.llm_connection_budget (connection_key, app, budget_usd, version, reason, actor) "
                    "VALUES ($1, NULL, $2, 1, 'invented total for the AA-1280 test', 'test')", key, total)
            if spent:
                await c.execute(
                    "INSERT INTO shared.llm_call_log (stage, role, model, account, app, cost_usd, status, "
                    "quality_signal) VALUES ('adhoc_zz_aa1280', 'writer', 'zz-writer', $1, NULL, $2, 'ok', '{}')",
                    key, spent)
        yield c
    finally:
        await tr.rollback()
        await c.close()


async def _shares(c) -> dict:
    rows = await c.fetch("SELECT connection_key, budget_usd::float AS usd, version, actor FROM "
                         "shared.llm_connection_budget_current WHERE app = 'tripplanner' AND connection_key LIKE 'zz-%'")
    return {r["connection_key"]: (r["usd"], r["version"], r["actor"]) for r in rows}


async def _cis(c, key: str) -> float:
    return float(await c.fetchval("SELECT monthly_budget_usd AS ok FROM shared.llm_provider_connection "
                                  "WHERE connection_key = $1", key))


@pytest.mark.asyncio
async def test_526_registered_and_the_setting_is_on_by_default(conn):
    assert await conn.fetchval("SELECT version AS ok FROM shared.schema_versions WHERE version = '526'") == "526"
    r = await conn.fetchrow("SELECT default_value::text AS d, description, guide::text AS g, approval, impact, "
                            "shared.setting_guide_complete(guide) AS guided FROM shared.setting_definition "
                            "WHERE key = $1", KEY)
    d = settings.definition(KEY)
    assert json.loads(r["d"]) is True and d.default_value is True
    assert r["description"] == d.description and json.loads(r["g"]) == settings.guide(KEY) and r["guided"] is True
    assert (r["approval"], r["impact"]) == ("maker_checker", "high")
    assert "fail closed" in d.description


@pytest.mark.asyncio
async def test_the_seed_gives_tripplanner_a_share_where_it_can_call(conn):
    await conn.execute(_body())
    shares = await _shares(conn)
    assert sorted(shares) == ["zz-sat-payer", "zz-sat-primary", "zz-task"]
    assert set(shares.values()) == {(5.0, 1, "migration-526-aa1280")}
    assert await _cis(conn, "zz-sat-primary") == 95.0 and await _cis(conn, "zz-task") == 35.0
    assert await _cis(conn, "zz-sat-busy") == 20.0                    # skipped: CIS already spent 18
    assert await _cis(conn, "zz-mock") == 50.0


@pytest.mark.asyncio
async def test_an_admin_share_is_kept_and_a_rerun_changes_nothing(conn):
    await conn.execute(
        "INSERT INTO shared.llm_connection_budget (connection_key, app, budget_usd, version, reason, actor) "
        "VALUES ('zz-task', 'tripplanner', 2, 1, 'an admin share set before the seed ran', 'admin:zz')")
    await conn.execute(_body())
    first = await _shares(conn)
    assert first["zz-task"] == (2.0, 1, "admin:zz")
    sql = "SELECT key, default_value::text AS d, guide::text AS g FROM shared.setting_definition ORDER BY key"
    before = [tuple(r) for r in await conn.fetch(sql)]
    await conn.execute(_body())
    assert await _shares(conn) == first
    assert [tuple(r) for r in await conn.fetch(sql)] == before
    assert await conn.fetchval("SELECT count(*) AS ok FROM shared.llm_connection_budget "
                               "WHERE app = 'tripplanner' AND connection_key LIKE 'zz-%'") == 3
