"""AA-1389 (S308; root ADR 0025 decision 6.7, CIS 534) — the three settings of the cross-app counts route
(cis.platform.workqueue.serve_*), conftest replays every migration. Registered once; three rows, app cis, area platform,
platform scope, single approval, no evidence, no env override, enforced, cache 30 s, a label and a complete EN + VI
guide; the switch is bool on, the two limits are int with their bounds; each row equals its compiled default and is
named by the code that reads it; a re-run changes nothing. Runs in a transaction that is rolled back."""
import json
import os
import sys

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402

from api.services import workqueue_counts as wq  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
MIGRATIONS = os.path.join(os.path.dirname(__file__), "..", "..", "api", "migrations")
M534 = os.path.join(MIGRATIONS, "534_aa1389_workqueue_serve_settings.sql")
COMPILED = os.path.join(os.path.dirname(__file__), "..", "..", "shared", "settings", "compiled_defaults.json")
EXPECTED = {
    "cis.platform.workqueue.serve_enabled": ("bool", None, None, True),
    "cis.platform.workqueue.serve_per_minute": ("int", 1.0, 120.0, 30),
    "cis.platform.workqueue.serve_per_client_per_minute": ("int", 10.0, 3000.0, 300),
}
ROWS_SQL = (
    "SELECT key, app, area, value_type, min_value, max_value, default_value::text AS d, scope_kind, approval, "
    "evidence_required, env_override, enforced, cache_s, label, shared.setting_guide_complete(guide) AS guided "
    "FROM shared.setting_definition WHERE key LIKE 'cis.platform.workqueue.serve%' ORDER BY key")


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
    return {r["key"]: r for r in data["definitions"]}


def _num(value):
    return None if value is None else float(value)


@pytest.mark.asyncio
async def test_534_registered_once(conn):
    assert await conn.fetchval("SELECT count(*) AS n FROM shared.schema_versions WHERE version = '534'") == 1


@pytest.mark.asyncio
async def test_534_three_rows_with_their_shape(conn):
    got = {r["key"]: r for r in await conn.fetch(ROWS_SQL)}
    assert set(got) == set(EXPECTED)
    for key, (vtype, low, high, default) in EXPECTED.items():
        r = got[key]
        assert (r["app"], r["area"], r["value_type"]) == ("cis", "platform", vtype), key
        assert (_num(r["min_value"]), _num(r["max_value"])) == (low, high), key
        assert json.loads(r["d"]) == default, key
        assert (r["scope_kind"], r["approval"], r["cache_s"]) == ("platform", "single", 30), key
        assert r["evidence_required"] is False and r["env_override"] is None and r["enforced"] is True, key
        assert r["guided"] is True and r["label"], key


@pytest.mark.asyncio
async def test_534_rows_equal_the_compiled_defaults(conn):
    compiled = _compiled()
    for r in await conn.fetch(ROWS_SQL):
        assert compiled[r["key"]]["default_value"] == json.loads(r["d"]), r["key"]


def test_534_keys_are_the_keys_the_code_reads():
    assert {wq.SERVE_ENABLED, wq.SERVE_PER_MINUTE, wq.SERVE_PER_CLIENT_PER_MINUTE} == set(EXPECTED)


@pytest.mark.asyncio
async def test_534_rerun_changes_nothing(conn):
    before = [tuple(r) for r in await conn.fetch(ROWS_SQL)]
    await conn.execute(_body(M534))
    assert [tuple(r) for r in await conn.fetch(ROWS_SQL)] == before
    assert await conn.fetchval("SELECT count(*) AS n FROM shared.schema_versions WHERE version = '534'") == 1
