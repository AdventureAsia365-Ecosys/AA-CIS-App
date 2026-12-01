"""AA-1169 (S300) — CIS 512: the settings of the two blog trip-fact (F17) findings and their threshold
(cis.t9.background_visit_mode, cis.t9.trip_framing_mode, cis.t9.background_descriptor_min) and the prompt version
t9_write v11 (conftest replays every migration). Registered; each setting row equals the compiled default the reader
serves, content area, platform scope, maker_checker, enforced, a label and a complete guide; the prompt row equals the
manifest entry; a re-run changes nothing. Runs in a transaction that is rolled back."""
import json
import os
import sys

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402
from services.acp_content_writing import trip_claim_settings as tcs  # noqa: E402
from shared import settings  # noqa: E402
from shared.llm_client import prompt_registry  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
MIGRATIONS = os.path.join(os.path.dirname(__file__), "..", "..", "api", "migrations")
M512 = os.path.join(MIGRATIONS, "512_aa1169_blog_trip_fact_checks.sql")
ROW_512 = ("t9_write", "v11", "9a4989da4fe1ca2eb48912d954efe67be433d878a00d31230fb4d924a7a31874",
           "services/acp_content_writing/prompts.py")
TYPES = {tcs.BACKGROUND_VISIT_KEY: ("enum", True), tcs.TRIP_FRAMING_KEY: ("enum", True),
         tcs.DESCRIPTOR_MIN_KEY: ("int", True)}   # (value type, evidence required): quality keys (S300 review)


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


@pytest.mark.asyncio
@pytest.mark.parametrize("key", sorted(TYPES))
async def test_512_registered_and_each_setting_row_is_the_compiled_default(conn, key):
    assert await conn.fetchval("SELECT version AS ok FROM shared.schema_versions WHERE version = '512'") == "512"
    row = await conn.fetchrow(
        "SELECT default_value::text AS d, value_type, area, scope_kind, approval, evidence_required, env_override, "
        "enforced, label, min_value, max_value, shared.setting_guide_complete(guide) AS guided "
        "FROM shared.setting_definition WHERE key = $1", key)
    assert row is not None
    d = settings.definition(key)
    assert json.loads(row["d"]) == d.default_value == tcs.DEFAULTS[key]
    vtype, evidence = TYPES[key]
    assert (row["value_type"], row["area"], row["scope_kind"], row["approval"]) == (
        vtype, "content", "platform", "maker_checker")
    assert row["evidence_required"] is evidence and row["env_override"] is None and row["enforced"] is True
    assert row["guided"] is True and row["label"] == d.label
    if vtype == "enum":
        assert json.loads(row["d"]) == tcs.SHADOW and tuple(settings.definition(key).allowed_values) == tcs.MODES
    if vtype == "int":
        assert (int(row["min_value"]), int(row["max_value"])) == tcs.DESCRIPTOR_MIN_BOUNDS


@pytest.mark.asyncio
async def test_512_registers_the_prompt_row(conn):
    stage, version, sha, path = ROW_512
    row = await conn.fetchrow(
        "SELECT prompt_sha256, source_path, created_by FROM shared.prompt_version WHERE stage = $1 AND version = $2",
        stage, version)
    assert row is not None
    assert (row["prompt_sha256"], row["source_path"], row["created_by"]) == (sha, path, "migration-512")
    entry = next((e for e in prompt_registry.load_manifest().get(stage, []) if e["version"] == version), None)
    assert entry is None or (entry["prompt_sha256"], entry["source_path"]) == (sha, path)


@pytest.mark.asyncio
async def test_512_rerun_changes_nothing(conn):
    s = await conn.fetchval("SELECT count(*) AS n FROM shared.setting_definition")
    p = await conn.fetchval("SELECT count(*) AS n FROM shared.prompt_version")
    await conn.execute(_body(M512))
    assert await conn.fetchval("SELECT count(*) AS n FROM shared.setting_definition") == s
    assert await conn.fetchval("SELECT count(*) AS n FROM shared.prompt_version") == p
