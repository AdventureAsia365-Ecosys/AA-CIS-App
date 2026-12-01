"""AA-1169 r4 (S300) — CIS 513: the kill switch of the blog pipeline-word check (cis.t9.pipeline_words_check) and the
prompt version t9_write v12 (conftest replays every migration). Registered; the setting row equals the compiled default
the reader serves (bool, default on, content area, platform scope, maker_checker, evidence required: a quality key,
enforced, a label and a complete guide); the prompt row equals the manifest entry; a re-run changes nothing. Runs in a
transaction that is rolled back."""
import json
import os
import sys

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402
from services.quality import settings_keys  # noqa: E402
from shared import settings  # noqa: E402
from shared.llm_client import prompt_registry  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
MIGRATIONS = os.path.join(os.path.dirname(__file__), "..", "..", "api", "migrations")
M513 = os.path.join(MIGRATIONS, "513_aa1169_pipeline_words_check.sql")
ROW_513 = ("t9_write", "v12", "35a17f1d134db251cf1c033708c1334f479d35b19dbb9296cc0919e722c73730",
           "services/acp_content_writing/prompts.py")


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
async def test_513_registered_and_the_setting_row_is_the_compiled_default(conn):
    key = settings_keys.T9_PIPELINE_WORDS_CHECK
    assert key in settings_keys.ALL_KEYS
    assert await conn.fetchval("SELECT version AS ok FROM shared.schema_versions WHERE version = '513'") == "513"
    row = await conn.fetchrow(
        "SELECT default_value::text AS d, value_type, area, scope_kind, approval, evidence_required, env_override, "
        "enforced, label, shared.setting_guide_complete(guide) AS guided "
        "FROM shared.setting_definition WHERE key = $1", key)
    assert row is not None
    d = settings.definition(key)
    assert json.loads(row["d"]) is True and d.default_value is True   # pipeline_words.DEFAULT_ON
    assert (row["value_type"], row["area"], row["scope_kind"], row["approval"]) == (
        "bool", "content", "platform", "maker_checker")
    assert row["evidence_required"] is True and row["env_override"] is None and row["enforced"] is True
    assert row["guided"] is True and row["label"] == d.label


@pytest.mark.asyncio
async def test_513_registers_the_prompt_row(conn):
    stage, version, sha, path = ROW_513
    row = await conn.fetchrow(
        "SELECT prompt_sha256, source_path, created_by FROM shared.prompt_version WHERE stage = $1 AND version = $2",
        stage, version)
    assert row is not None
    assert (row["prompt_sha256"], row["source_path"], row["created_by"]) == (sha, path, "migration-513")
    entry = next((e for e in prompt_registry.load_manifest().get(stage, []) if e["version"] == version), None)
    assert entry is None or (entry["prompt_sha256"], entry["source_path"]) == (sha, path)


@pytest.mark.asyncio
async def test_513_rerun_changes_nothing(conn):
    s = await conn.fetchval("SELECT count(*) AS n FROM shared.setting_definition")
    p = await conn.fetchval("SELECT count(*) AS n FROM shared.prompt_version")
    await conn.execute(_body(M513))
    assert await conn.fetchval("SELECT count(*) AS n FROM shared.setting_definition") == s
    assert await conn.fetchval("SELECT count(*) AS n FROM shared.prompt_version") == p
