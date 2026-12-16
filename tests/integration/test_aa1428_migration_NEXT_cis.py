"""AA-1428 slice 2 (S314) — CIS NEXT_cis: the prompt version s1_generate v5 (conftest replays every migration).
Registered; the prompt row equals the manifest entry when the code PR's manifest is in the tree; a re-run changes
nothing. Runs in a transaction that is rolled back. Rows are read by column name (S247)."""
import os
import sys

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402
from shared.llm_client import prompt_registry  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
MIGRATION = os.path.join(os.path.dirname(__file__), "..", "..", "api", "migrations",
                         "NEXT_cis_aa1428_s1_generate_v5.sql")
VERSION = "NEXT_cis"
ROW = ("s1_generate", "v5", "32aada3460c420ed8db65e3af2e5b84c430574737e9647ca80bb6eb60fce309b",
       "services/content_generation/s1_writer_v2.py")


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
async def test_the_version_and_the_prompt_row_are_registered(conn):
    assert await conn.fetchval("SELECT count(*) AS n FROM shared.schema_versions WHERE version = $1", VERSION) == 1
    stage, version, sha, path = ROW
    row = await conn.fetchrow(
        "SELECT prompt_sha256 AS sha, source_path AS path, created_by AS by FROM shared.prompt_version "
        "WHERE stage = $1 AND version = $2", stage, version)
    assert row is not None
    assert (row["sha"], row["path"], row["by"]) == (sha, path, f"migration-{VERSION}")
    # the code PR adds the manifest entry; before it lands the row stands alone
    entry = next((e for e in prompt_registry.load_manifest().get(stage, []) if e["version"] == version), None)
    assert entry is None or (entry["prompt_sha256"], entry["source_path"]) == (sha, path)


@pytest.mark.asyncio
async def test_a_rerun_changes_nothing(conn):
    with open(MIGRATION, encoding="utf-8") as fh:
        body = fh.read().replace("BEGIN;", "", 1).rsplit("COMMIT;", 1)[0]
    before = await conn.fetchval("SELECT count(*) AS n FROM shared.prompt_version")
    await conn.execute(body)
    assert await conn.fetchval("SELECT count(*) AS n FROM shared.prompt_version") == before
