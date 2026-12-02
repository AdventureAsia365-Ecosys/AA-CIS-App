"""AA-1169 r8 (S302) — CIS 519: the prompt version t9_write v14 (conftest replays every migration). Registered; the
prompt row equals the manifest entry when the code PR's manifest is in the tree; a re-run changes nothing. Runs in a
transaction that is rolled back. Rows are read by column name (S247: a cis_app session reads named columns)."""
import os
import sys

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402
from shared.llm_client import prompt_registry  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
MIGRATIONS = os.path.join(os.path.dirname(__file__), "..", "..", "api", "migrations")
M519 = os.path.join(MIGRATIONS, "519_aa1169_t9_write_v14.sql")
ROW_519 = ("t9_write", "v14", "7ca7e1e8b8c8082b3efef45442b88598ba1a3224a39040f928f759c02e07f95b",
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
async def test_519_registered():
    c = await asyncpg.connect(DSN)
    try:
        assert await c.fetchval("SELECT version AS ok FROM shared.schema_versions WHERE version = '519'") == "519"
    finally:
        await c.close()


@pytest.mark.asyncio
async def test_519_registers_the_prompt_row(conn):
    stage, version, sha, path = ROW_519
    row = await conn.fetchrow(
        "SELECT prompt_sha256 AS sha, source_path AS path, created_by AS by FROM shared.prompt_version "
        "WHERE stage = $1 AND version = $2", stage, version)
    assert row is not None
    assert (row["sha"], row["path"], row["by"]) == (sha, path, "migration-519")
    # the code PR adds the manifest entry; before it lands the row stands alone
    entry = next((e for e in prompt_registry.load_manifest().get(stage, []) if e["version"] == version), None)
    assert entry is None or (entry["prompt_sha256"], entry["source_path"]) == (sha, path)
    v13 = await conn.fetchval(
        "SELECT prompt_sha256 AS sha FROM shared.prompt_version WHERE stage = 't9_write' AND version = 'v13'")
    assert v13 is not None and v13 != sha


@pytest.mark.asyncio
async def test_519_rerun_changes_nothing(conn):
    p = await conn.fetchval("SELECT count(*) AS n FROM shared.prompt_version")
    await conn.execute(_body(M519))
    assert await conn.fetchval("SELECT count(*) AS n FROM shared.prompt_version") == p
