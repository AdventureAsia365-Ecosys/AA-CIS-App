"""AA-842 (CIS 535) — the three AI gateway tracing settings (cis.llm.tracing_*), conftest replays every migration.
Registered once; three rows, app cis, area ai, platform scope, maker-checker, no evidence, no env override, enforced,
cache 30 s, a label and a complete EN + VI guide; each row equals the compiled default; a re-run changes nothing.
Runs in a transaction that is rolled back."""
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
M535 = os.path.join(MIGRATIONS, "535_aa842_llm_tracing_settings.sql")
COMPILED = os.path.join(os.path.dirname(__file__), "..", "..", "shared", "settings", "compiled_defaults.json")
SHAPE = {
    "cis.llm.tracing_enabled": ("bool", None, None, False),
    "cis.llm.tracing_stages": ("list", None, None, ["s1_*", "ops_assist"]),
    "cis.llm.tracing_sample_pct": ("pct", 0.0, 100.0, 100),
}
ROWS_SQL = (
    "SELECT key, app, area, value_type, min_value, max_value, default_value::text AS d, scope_kind, approval, "
    "evidence_required, env_override, enforced, cache_s, label, shared.setting_guide_complete(guide) AS guided "
    "FROM shared.setting_definition WHERE key LIKE 'cis.llm.tracing%' ORDER BY key")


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


def _num(v):
    return None if v is None else float(v)


@pytest.mark.asyncio
async def test_535_registered_once(conn):
    assert await conn.fetchval("SELECT count(*) AS n FROM shared.schema_versions WHERE version = '535'") == 1


@pytest.mark.asyncio
async def test_535_three_rows_with_their_shape(conn):
    got = {r["key"]: r for r in await conn.fetch(ROWS_SQL)}
    assert set(got) == set(SHAPE)
    for key, (vtype, lo, hi, default) in SHAPE.items():
        r = got[key]
        assert (r["app"], r["area"], r["value_type"]) == ("cis", "ai", vtype), key
        assert (_num(r["min_value"]), _num(r["max_value"])) == (lo, hi), key
        assert json.loads(r["d"]) == default, key
        assert (r["scope_kind"], r["approval"], r["cache_s"]) == ("platform", "maker_checker", 30), key
        assert r["evidence_required"] is False and r["env_override"] is None and r["enforced"] is True, key
        assert r["guided"] is True and r["label"], key


@pytest.mark.asyncio
async def test_535_no_value_row_is_seeded(conn):
    n = await conn.fetchval(
        "SELECT count(*) AS n FROM shared.setting_value WHERE key LIKE 'cis.llm.tracing%'")
    assert n == 0


@pytest.mark.asyncio
async def test_535_rows_equal_the_compiled_defaults(conn):
    with open(COMPILED, encoding="utf-8") as f:
        compiled = {d["key"]: d for d in json.load(f)["definitions"]}
    for r in await conn.fetch(ROWS_SQL):
        assert compiled[r["key"]]["default_value"] == json.loads(r["d"]), r["key"]


@pytest.mark.asyncio
async def test_535_rerun_changes_nothing(conn):
    before = [tuple(r) for r in await conn.fetch(ROWS_SQL)]
    await conn.execute(_body(M535))
    assert [tuple(r) for r in await conn.fetch(ROWS_SQL)] == before
    assert await conn.fetchval("SELECT count(*) AS n FROM shared.schema_versions WHERE version = '535'") == 1
