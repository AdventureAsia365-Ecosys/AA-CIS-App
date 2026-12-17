"""AA-1428 (S314) — CIS 552: shared.tour_sync_run and shared.rerun_wave_close (conftest replays every migration). Each
test runs in one transaction that is rolled back.

  * registered; both tables exist without rows; the file seeds no setting and a re-run changes nothing;
  * a run cannot say passed with work in the queue, nor failed without a failing check;
  * a wave is closed once, on a run or with a written reason, never on both or neither, and the row goes with its wave;
  * cis_app writes both and removes old runs.
"""
import os
import pathlib
import sys
import uuid

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
M552 = pathlib.Path(__file__).resolve().parents[2] / "api" / "migrations" / "552_aa1428_tour_sync_run.sql"
RUN = """INSERT INTO shared.tour_sync_run (trigger, started_at, status, queue_open, failing, checks)
         VALUES ($1, now(), $2, $3, $4, $5::jsonb) RETURNING run_id"""
CLOSE = """INSERT INTO shared.rerun_wave_close (wave_id, closed_by, run_id, override_reason)
           VALUES ($1::uuid, 'admin:zz', $2::uuid, $3)"""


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


async def _refused(c, sql, *args, exc=asyncpg.CheckViolationError):
    with pytest.raises(exc):
        async with c.transaction():
            await c.execute(sql, *args)


async def _wave(c) -> str:
    return str(await c.fetchval("INSERT INTO shared.rerun_wave (name, expected_tour_ids) VALUES ('zz1428', $1::uuid[]) "
                                "RETURNING id", [uuid.uuid4()]))


@pytest.mark.asyncio
async def test_552_registered_empty_and_a_rerun_changes_nothing(conn):
    body = M552.read_text(encoding="utf-8")
    assert body.startswith("-- migrate: expand") and "setting_definition" not in body
    await conn.execute(body.replace("BEGIN;", "", 1).rsplit("COMMIT;", 1)[0])
    assert await conn.fetchval("SELECT count(*) AS n FROM shared.schema_versions WHERE version = '552'") == 1
    for table in ("tour_sync_run", "rerun_wave_close"):
        assert await conn.fetchval(f"SELECT count(*) AS n FROM shared.{table}") == 0


@pytest.mark.asyncio
async def test_a_run_says_what_its_numbers_say(conn):
    for ok in (("schedule", "passed", 0, 0, "[]"), ("after_change", "failed", 0, 2, "[{}]"),
               ("manual", "not_ready", 3, 0, "[]"), ("manual", "failed", 3, 1, "[]")):
        assert await conn.fetchval(RUN, *ok)
    for bad in (("wave", "passed", 0, 0, "[]"), ("manual", "fine", 0, 0, "[]"), ("manual", "passed", 1, 0, "[]"),
                ("manual", "passed", 0, 1, "[]"), ("manual", "failed", 0, 0, "[]"), ("manual", "passed", 0, 0, "{}")):
        await _refused(conn, RUN, *bad)


@pytest.mark.asyncio
async def test_a_wave_is_closed_once_on_a_run_or_a_reason(conn):
    run = await conn.fetchval(RUN, "manual", "passed", 0, 0, "[]")
    wave, other = await _wave(conn), await _wave(conn)
    await _refused(conn, CLOSE, wave, None, None)
    await _refused(conn, CLOSE, wave, run, "closed although the run passed")
    await _refused(conn, CLOSE, wave, None, "  short  ")
    await conn.execute(CLOSE, wave, run, None)
    await conn.execute(CLOSE, other, None, "the two rows left are old photo folders")
    await _refused(conn, CLOSE, wave, run, None, exc=asyncpg.UniqueViolationError)
    await conn.execute("DELETE FROM shared.tour_sync_run WHERE run_id = $1", run)          # runs expire first
    assert await conn.fetchval("SELECT count(*) AS n FROM shared.rerun_wave_close") == 2
    await conn.execute("DELETE FROM shared.rerun_wave WHERE id = $1::uuid", wave)
    assert await conn.fetchval("SELECT count(*) AS n FROM shared.rerun_wave_close") == 1


@pytest.mark.asyncio
async def test_cis_app_may_write_both_and_remove_old_runs(conn):
    wave = await _wave(conn)
    await conn.execute("GRANT USAGE ON SCHEMA shared TO cis_app")
    await conn.execute("SET LOCAL ROLE cis_app")
    run = await conn.fetchval(RUN, "manual", "passed", 0, 0, "[]")
    await conn.execute(CLOSE, wave, run, None)
    await conn.execute("DELETE FROM shared.tour_sync_run WHERE started_at < now() + interval '1 day'")
