"""AA-1368 (S308; CIS 533) — the Review Queue's reviewer and due date columns and their five settings, conftest
replays every migration. Registered once; the four nullable columns, the CHECK (reviewer and due date set together)
and the partial index; the five settings in area content, single approval, enforced, with a label and a complete
EN + VI guide, each equal to the compiled default; a re-run changes nothing. Runs in a transaction that is rolled
back. Invented names only."""
import json
import os
import sys
import uuid

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402

from services.quality import review_settings as rs  # noqa: E402
from shared import settings  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
M533 = os.path.join(os.path.dirname(__file__), "..", "..", "api", "migrations", "533_aa1368_review_assignment.sql")
MASTER = "00000000-0000-0000-0000-000000000001"
BATCH_ID = "00000000-0000-0000-0000-000000000002"
ROWS_SQL = ("SELECT key, default_value::text AS d, area, approval, enforced, label, "
            "shared.setting_guide_complete(guide) AS guided FROM shared.setting_definition "
            "WHERE key = ANY($1::text[]) ORDER BY key")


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


async def _review_row(conn) -> str:
    tour = uuid.uuid4()
    await conn.execute(
        "INSERT INTO silver_aa_internal.raw_tours (tour_id, tenant_id, batch_id, src_name, country, duration, "
        "src_itineraries) VALUES ($1, $2, $3, 'Quillmere Ridge 3D', 'Thailand', '3 days', 'Day 1: Arrive in "
        "Quillmere.')", tour, MASTER, BATCH_ID)
    gc = await conn.fetchval(
        "INSERT INTO silver_aa_internal.generated_content (tour_id, tenant_id, version_num, aa_name, aa_summary, "
        "aa_highlights, status) VALUES ($1, $2, 1, 'Quillmere Ridge', 'Three days in the hills', '[]'::jsonb, "
        "'hitl'::content_status_enum) RETURNING id", tour, MASTER)
    return str(await conn.fetchval(
        "INSERT INTO silver_aa_internal.review_queue (tour_id, generated_content_id, tenant_id, failure_summary, "
        "score_overall, review_status) VALUES ($1, $2, $3, 'LOW_SCORE', 4.0, 'pending') RETURNING id",
        tour, gc, MASTER))


@pytest.mark.asyncio
async def test_533_registered_once_with_its_columns_check_and_index(conn):
    assert await conn.fetchval("SELECT count(*) FROM shared.schema_versions WHERE version = '533'") == 1
    cols = {r["column_name"]: (r["data_type"], r["is_nullable"]) for r in await conn.fetch(
        "SELECT column_name, data_type, is_nullable FROM information_schema.columns "
        "WHERE table_schema = 'silver_aa_internal' AND table_name = 'review_queue' "
        "AND column_name IN ('assigned_to', 'assigned_by', 'assigned_at', 'due_at')")}
    assert cols == {"assigned_to": ("uuid", "YES"), "assigned_by": ("text", "YES"),
                    "assigned_at": ("timestamp with time zone", "YES"), "due_at": ("timestamp with time zone", "YES")}
    assert await conn.fetchval("SELECT to_regclass('silver_aa_internal.idx_review_queue_assignee_pending') "
                               "IS NOT NULL")
    rid = await _review_row(conn)
    with pytest.raises(asyncpg.exceptions.CheckViolationError):
        async with conn.transaction():
            await conn.execute("UPDATE silver_aa_internal.review_queue SET assigned_to = $2::uuid WHERE id = $1::uuid",
                               rid, str(uuid.uuid4()))
    await conn.execute("UPDATE silver_aa_internal.review_queue SET assigned_to = $2::uuid, due_at = now(), "
                       "assigned_by = 'system:auto_assign', assigned_at = now() WHERE id = $1::uuid",
                       rid, str(uuid.uuid4()))


@pytest.mark.asyncio
async def test_533_five_settings_with_their_shape_equal_the_compiled_defaults(conn):
    rows = {r["key"]: r for r in await conn.fetch(ROWS_SQL, list(rs.ALL))}
    assert set(rows) == set(rs.ALL)
    for key, r in rows.items():
        assert json.loads(r["d"]) == settings.definition(key).default_value == rs.SEED[key][0], key
        assert (r["area"], r["approval"], r["enforced"], r["guided"]) == ("content", "single", True, True), key
        assert r["label"], key


@pytest.mark.asyncio
async def test_a_rerun_of_533_changes_nothing(conn):
    before = [tuple(r) for r in await conn.fetch(ROWS_SQL, list(rs.ALL))]
    with open(M533, encoding="utf-8") as f:
        await conn.execute(f.read().replace("BEGIN;", "", 1).rsplit("COMMIT;", 1)[0])
    assert [tuple(r) for r in await conn.fetch(ROWS_SQL, list(rs.ALL))] == before
    assert await conn.fetchval("SELECT count(*) FROM shared.schema_versions WHERE version = '533'") == 1
