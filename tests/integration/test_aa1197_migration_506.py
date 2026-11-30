"""AA-1197 item 4 (S299) — CIS 506: the AWS budget per account, the AWS budget per App and the AWS credits left as
cis.spend.* settings (conftest replays every migration). Each test runs in a transaction that is rolled back; invented
amounts only.

  * registered; each setting row equals the compiled default the reader serves (the old code defaults);
  * the generic json check of the database bounds the budget entries (0-100000) and refuses a value that is not an
    object or list (the account keys, the tag names and the credit entry are checked by the API,
    aws_budget_settings.value_problem);
  * a re-run of the file changes nothing.
"""
import json
import os
import sys

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402
from api.services import aws_budget_settings as keys  # noqa: E402
from shared import settings  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
M506 = os.path.join(os.path.dirname(__file__), "..", "..", "api", "migrations",
                    "506_aa1197_aws_budget_credit_settings.sql")
Refused = asyncpg.exceptions.CheckViolationError
INSERT_VALUE = ("INSERT INTO shared.setting_value (key, value, version, proposed_by, reason, evidence_ref) "
                "VALUES ($1, $2::jsonb, 1, 'admin:zz-a', 'zz test: a reason of at least twenty characters', NULL) "
                "RETURNING id")
EXPECTED = {
    keys.AWS_BUDGETS: ({"infra": 300, "llm_fallback": 100}, 0.0, 100000.0, "USD/month"),
    keys.APP_BUDGETS: ({"cis": 90, "tripplanner": 10, "booking": 25, "crm": 35, "identity": 10, "shared": 120},
                       0.0, 100000.0, "USD/month"),
    keys.CREDITS: ({}, None, None, "USD"),
}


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
async def test_506_registered_and_the_settings_are_the_compiled_defaults(conn):
    assert await conn.fetchval("SELECT version FROM shared.schema_versions WHERE version = '506'") == "506"
    for key, (default, lo, hi, unit) in EXPECTED.items():
        row = await conn.fetchrow(
            "SELECT default_value::text AS d, value_type, min_value::float AS lo, max_value::float AS hi, unit, area, "
            "scope_kind, impact, approval, evidence_required, env_override, enforced, label, "
            "shared.setting_guide_complete(guide) AS guided FROM shared.setting_definition WHERE key = $1", key)
        assert row is not None, key
        d = settings.definition(key)
        assert json.loads(row["d"]) == default == d.default_value, key
        assert (row["value_type"], row["lo"], row["hi"], row["unit"]) == ("json", lo, hi, unit), key
        assert (row["area"], row["scope_kind"], row["impact"], row["approval"]) == ("spend", "platform", "low",
                                                                                    "single"), key
        assert row["evidence_required"] is False and row["env_override"] is None and row["enforced"] is True, key
        assert row["guided"] is True and row["label"] == d.label, key


@pytest.mark.asyncio
async def test_the_database_bounds_the_budget_entries(conn):
    for key in (keys.AWS_BUDGETS, keys.APP_BUDGETS):
        for value in ('"zz"', '20', '{"infra": -1}', '{"infra": 100001}', '{"infra": "a lot"}'):
            with pytest.raises(Refused):
                async with conn.transaction():
                    await conn.fetchval(INSERT_VALUE, key, value)
    assert await conn.fetchval(INSERT_VALUE, keys.AWS_BUDGETS, '{"infra": 320, "llm_fallback": 200}') is not None
    assert await conn.fetchval(INSERT_VALUE, keys.APP_BUDGETS, '{"cis": 95}') is not None


@pytest.mark.asyncio
async def test_the_credit_value_must_be_an_object_or_list(conn):
    for value in ('"zz"', '20'):
        with pytest.raises(Refused):
            async with conn.transaction():
                await conn.fetchval(INSERT_VALUE, keys.CREDITS, value)
    good = '{"llm_fallback": {"usd": 199.5, "expires_on": "2026-12-31"}}'
    assert await conn.fetchval(INSERT_VALUE, keys.CREDITS, good) is not None


@pytest.mark.asyncio
async def test_a_rerun_changes_nothing(conn):
    before = await conn.fetch("SELECT key, md5(row(d.*)::text) AS h FROM shared.setting_definition d "
                              "WHERE key = ANY($1::text[]) ORDER BY key", list(keys.ALL))
    with open(M506, encoding="utf-8") as f:
        body = f.read().replace("BEGIN;", "", 1).rsplit("COMMIT;", 1)[0]
    await conn.execute(body)
    after = await conn.fetch("SELECT key, md5(row(d.*)::text) AS h FROM shared.setting_definition d "
                             "WHERE key = ANY($1::text[]) ORDER BY key", list(keys.ALL))
    assert [tuple(r) for r in before] == [tuple(r) for r in after] and len(after) == 3
