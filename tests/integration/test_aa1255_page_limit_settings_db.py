"""AA-1255 (S322) — CIS NEXT_cis: the sixteen limits of the CIS admin pages in shared.setting_definition (conftest replays
every migration). Each row equals the compiled default the API falls back to; a value stays within its bounds, so the floors
of the reasons and the ceiling of a view-as session hold in the database too; a re-run changes nothing. Runs in a
transaction that is rolled back; invented values only."""
import json
import os
import sys

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402
from shared import admin_limits as L  # noqa: E402
from shared import settings  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
MIGRATION = os.path.join(os.path.dirname(__file__), "..", "..", "api", "migrations",
                         "NEXT_cis_aa1255_admin_page_limit_settings.sql")
EXPECTED = {   # key: (default, min, max, value_type, area)
    L.REASON_MIN_KEY: (3, 3, 100, "int", "platform"),
    L.REASON_HIGH_IMPACT_MIN_KEY: (20, 20, 200, "int", "platform"),
    L.VIEW_AS_MAX_MINUTES_KEY: (60, 5, 60, "int", "tenant"),
    L.VIEW_AS_DEFAULT_MINUTES_KEY: (30, 5, 60, "int", "tenant"),
    L.ALERT_RECIPIENTS_MAX_KEY: (10, 1, 50, "int", "ops"),
    L.ALERT_ADDS_PER_DAY_KEY: (10, 1, 50, "int", "ops"),
    L.USAGE_ERROR_RED_PCT_KEY: (5, 0, 100, "pct", "ops"),
    L.CRM_PASS_MAX_MINUTES_KEY: (120, 10, 1440, "int", "ops"),
    L.DEMAND_AGE_MAX_DAYS_KEY: (30, 1, 365, "int", "seo"),
    "cis.delivery.workflow_failure_red_pct": (0, 0, 100, "pct", "delivery"),
    L.BATCH_CAP_MAX_USD_KEY: (100, 1, 500, "usd", "spend"),
    L.CONNECTION_ALERT_PCT_KEY: (80, 1, 100, "pct", "spend"),
    L.PROVIDER_ERROR_WARN_PCT_KEY: (5, 0, 100, "pct", "ops"),
    L.PROVIDER_ERROR_RED_PCT_KEY: (50, 1, 100, "pct", "ops"),
    L.QUOTA_WARN_PCT_KEY: (70, 0, 100, "pct", "tenant"),
    L.QUOTA_RED_PCT_KEY: (90, 1, 100, "pct", "tenant"),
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
async def test_setting_rows_are_the_compiled_defaults(conn):
    assert set(L.KEYS) <= set(EXPECTED)
    for key, (default, lo, hi, value_type, area) in EXPECTED.items():
        row = await conn.fetchrow(
            "SELECT default_value::text AS d, min_value::int AS lo, max_value::int AS hi, app, area, scope_kind, "
            "approval, evidence_required, env_override, enforced, value_type, label, "
            "shared.setting_guide_complete(guide) AS guided FROM shared.setting_definition WHERE key = $1", key)
        assert row is not None, key
        d = settings.definition(key)
        assert json.loads(row["d"]) == default == d.default_value, key
        assert (row["lo"], row["hi"], row["value_type"]) == (lo, hi, value_type), key
        assert (row["app"], row["area"], row["scope_kind"], row["approval"]) == (
            "cis", area, "platform", "maker_checker" if area == "spend" else "single")
        assert row["evidence_required"] is False and row["env_override"] is None and row["enforced"] is True, key
        assert row["guided"] is True and row["label"] == d.label, key


@pytest.mark.asyncio
@pytest.mark.parametrize("key", sorted(EXPECTED))
async def test_a_limit_must_stay_within_its_bounds(conn, key):
    _default, lo, hi, _type, _area = EXPECTED[key]
    for value in (str(lo - 1), str(hi + 1)):
        with pytest.raises(asyncpg.exceptions.CheckViolationError):
            async with conn.transaction():
                await conn.fetchval(INS, key, value)
    assert await conn.fetchval(INS, key, str(hi)) is not None


@pytest.mark.asyncio
async def test_registered_and_rerun_changes_nothing(conn):
    registered = "SELECT count(*) AS n FROM shared.schema_versions WHERE version = 'NEXT_cis'"
    definitions = "SELECT count(*) AS n FROM shared.setting_definition"
    assert await conn.fetchval(registered) == 1
    body = open(MIGRATION, encoding="utf-8").read().replace("BEGIN;", "", 1).rsplit("COMMIT;", 1)[0]
    before = await conn.fetchval(definitions)
    await conn.execute(body)
    assert await conn.fetchval(definitions) == before
    assert await conn.fetchval(registered) == 1
