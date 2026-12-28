"""AA-1475 — the TripPlanner retention windows and dry-run switches in shared.setting_definition (conftest replays every
migration): each row equals the compiled default, is maker-checker and enforced, keeps its bounds, and a re-run of the
file changes nothing. The TripPlanner role reads them through catalog.v_app_settings_v1 like its other keys
(test_aa1096_migration_415). Runs in a transaction that is rolled back; invented values only."""
import glob
import json
import os
import sys

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402
from shared import settings  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
FILE = glob.glob(os.path.join(os.path.dirname(__file__), "..", "..", "api", "migrations",
                              "*_aa1475_tp_retention_settings.sql"))[0]
PREFIX = "tripplanner.retention."
WINDOWS = {"guest_trip_days": (90, 30, 365), "sent_trip_days": (180, 90, 730),
           "inactive_account_days": (730, 365, 1825), "outbox_redact_days": (90, 30, 365)}
SWITCHES = ("trips_dry_run", "accounts_dry_run")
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
async def test_the_rows_are_the_compiled_defaults(conn):
    rows = {r["key"]: r for r in await conn.fetch(
        "SELECT key, app, area, default_value::text AS d, value_type, min_value::int AS lo, max_value::int AS hi, "
        "scope_kind, impact, approval, env_override, enforced, shared.setting_guide_complete(guide) AS guided "
        "FROM shared.setting_definition WHERE key LIKE 'tripplanner.retention.%'")}
    assert sorted(rows) == sorted(PREFIX + k for k in (*WINDOWS, *SWITCHES))
    for key, row in rows.items():
        assert json.loads(row["d"]) == settings.definition(key).default_value
        assert (row["app"], row["area"], row["scope_kind"], row["impact"], row["approval"]) == (
            "tripplanner", "retention", "platform", "high", "maker_checker")
        assert row["env_override"] is None and row["enforced"] is True and row["guided"] is True
    for name, (default, lo, hi) in WINDOWS.items():
        row = rows[PREFIX + name]
        assert (json.loads(row["d"]), row["lo"], row["hi"], row["value_type"]) == (default, lo, hi, "int")
    for name in SWITCHES:
        assert rows[PREFIX + name]["value_type"] == "bool" and json.loads(rows[PREFIX + name]["d"]) is True


@pytest.mark.asyncio
async def test_a_window_stays_inside_its_bounds_and_a_switch_is_true_or_false(conn):
    for key, bad in (("guest_trip_days", "29"), ("sent_trip_days", "89"), ("inactive_account_days", "364"),
                     ("outbox_redact_days", "366"), ("trips_dry_run", "0")):
        with pytest.raises(asyncpg.exceptions.CheckViolationError):
            async with conn.transaction():
                await conn.fetchval(INS, PREFIX + key, bad)
    assert await conn.fetchval(INS, PREFIX + "accounts_dry_run", "false") is not None


@pytest.mark.asyncio
async def test_rerun_changes_nothing(conn):
    body = open(FILE, encoding="utf-8").read().replace("BEGIN;", "", 1).rsplit("COMMIT;", 1)[0]
    count = "SELECT count(*) AS n FROM shared.setting_definition"
    before = await conn.fetchval(count)
    await conn.execute(body)
    assert await conn.fetchval(count) == before
