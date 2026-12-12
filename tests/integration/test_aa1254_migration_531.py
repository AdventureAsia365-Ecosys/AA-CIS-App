"""AA-1254 (S308; root ADR 0025, CIS 531) — the nine Today wait-time settings (cis.today.sla_hours_<queue>), conftest
replays every migration. Registered once; nine rows, app cis, area today, int hours 1-720, platform scope, single
approval, no evidence, no env override, enforced, a label and a complete EN + VI guide; the three Keep an eye on queues
get none; each row equals the compiled default when the code PR's compiled_defaults.json carries it; a re-run changes
nothing. Runs in a transaction that is rolled back."""
import json
import os
import sys

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
MIGRATIONS = os.path.join(os.path.dirname(__file__), "..", "..", "api", "migrations")
M531 = os.path.join(MIGRATIONS, "531_aa1254_today_queue_sla_settings.sql")
COMPILED = os.path.join(os.path.dirname(__file__), "..", "..", "shared", "settings", "compiled_defaults.json")
DEFAULTS = {
    "settings_to_approve": 48, "compliance_exceptions_to_approve": 72, "erasure_to_approve": 72,
    "review_waiting": 48, "supply_drafts": 72, "supply_no_description": 168, "aa_content_drafts": 72,
    "compliance_holds": 48, "ops_open_problems": 4,
}
# Keys a later migration adds to the same area (tests/integration/test_aa1406_migration_540.py covers it).
LATER = {"cis.today.sla_hours_content_to_publish"}
ROWS_SQL = (
    "SELECT key, app, area, value_type, unit, min_value, max_value, default_value::text AS d, scope_kind, approval, "
    "evidence_required, env_override, enforced, label, shared.setting_guide_complete(guide) AS guided "
    "FROM shared.setting_definition WHERE key LIKE 'cis.today.%' ORDER BY key")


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


def _body(path: str) -> str:
    return open(path, encoding="utf-8").read().replace("BEGIN;", "", 1).rsplit("COMMIT;", 1)[0]


def _compiled() -> dict:
    with open(COMPILED, encoding="utf-8") as f:
        data = json.load(f)
    rows = data.get("definitions", data) if isinstance(data, dict) else {}
    if isinstance(rows, list):
        return {r.get("key"): r for r in rows if isinstance(r, dict)}
    return rows if isinstance(rows, dict) else {}


@pytest.mark.asyncio
async def test_531_registered_once(conn):
    assert await conn.fetchval("SELECT count(*) AS n FROM shared.schema_versions WHERE version = '531'") == 1


@pytest.mark.asyncio
async def test_531_nine_rows_with_their_shape(conn):
    rows = await conn.fetch(ROWS_SQL)
    got = {r["key"]: r for r in rows if r["key"] not in LATER}
    assert set(got) == {f"cis.today.sla_hours_{q}" for q in DEFAULTS}
    for queue, hours in DEFAULTS.items():
        r = got[f"cis.today.sla_hours_{queue}"]
        assert (r["app"], r["area"], r["value_type"], r["unit"]) == ("cis", "today", "int", "hours"), queue
        assert (float(r["min_value"]), float(r["max_value"])) == (1.0, 720.0), queue
        assert json.loads(r["d"]) == hours, queue
        assert (r["scope_kind"], r["approval"]) == ("platform", "single"), queue
        assert r["evidence_required"] is False and r["env_override"] is None and r["enforced"] is True, queue
        assert r["guided"] is True and r["label"], queue


@pytest.mark.asyncio
async def test_531_watch_queues_have_no_wait_time(conn):
    for queue in ("review_held", "place_cards", "tours_without_cover"):
        assert await conn.fetchval("SELECT count(*) AS n FROM shared.setting_definition WHERE key = $1",
                                   f"cis.today.sla_hours_{queue}") == 0


@pytest.mark.asyncio
async def test_531_rows_equal_the_compiled_defaults_when_compiled(conn):
    compiled = _compiled()
    for r in await conn.fetch(ROWS_SQL):
        entry = compiled.get(r["key"])
        if entry is None:   # the migration-only PR: compiled_defaults.json gains the keys with the code PR
            continue
        assert entry.get("default_value") == json.loads(r["d"]), r["key"]


@pytest.mark.asyncio
async def test_531_rerun_changes_nothing(conn):
    # 531's post-check counts every cis.today.sla_hours_* key (nine): re-run it in the state it left, without the keys
    # of later files (the Infra runner never re-applies a registered file; this rolled-back test does)
    await conn.execute("DELETE FROM shared.setting_definition WHERE key = ANY($1::text[])", sorted(LATER))
    before = [tuple(r) for r in await conn.fetch(ROWS_SQL)]
    await conn.execute(_body(M531))
    assert [tuple(r) for r in await conn.fetch(ROWS_SQL)] == before
    assert await conn.fetchval("SELECT count(*) AS n FROM shared.schema_versions WHERE version = '531'") == 1
