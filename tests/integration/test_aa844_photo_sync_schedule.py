"""AA-844 — the daily photo_sync schedule against real Postgres (lesson S229/S231: new SQL needs a
real-DB test).

- enqueue_scheduled creates one job per ACTIVE Drive source (AA-1413, CIS 541: shared.drive_source, the seven seeded
  sources plus an invented second Sri Lanka source; both Sri Lanka sources run the same day) with key photo_sync:<source_id>:<day>, in one transaction; a
  second call the same day skips the sources whose job is still queued, or creates nothing (created=False) once they
  finished; a queued manual job of one source skips that source only; a job of the old folder-list payload skips
  the whole run.
- LAST_SCHEDULED_SQL runs (DISTINCT ON + ORDER BY on the same expression) and last_scheduled()
  returns the expected shape; a failed job (no result -> errors NULL) is not all_ok.
Each test cleans its own photo_sync rows (the shared test DB has no other photo_sync jobs).
"""
import json
import os
import sys

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402
from services.jobs import photo_sync_job  # noqa: E402  (registers the kind)

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
DAY = "2026-10-21"
ZZ_SOURCE = "zz844secondlibrary01"   # invented Drive id


async def _sources(p):
    return [dict(r) for r in await p.fetch(photo_sync_job.ACTIVE_SOURCES_SQL)]


@pytest_asyncio.fixture
async def pool():
    p = await asyncpg.create_pool(DSN, min_size=1, max_size=4)
    await p.execute("DELETE FROM shared.job WHERE kind = 'photo_sync'")
    # a second source of one country (the seed has one per country): both must run the same night
    await p.execute("""INSERT INTO shared.drive_source (country_iso2, drive_id, label, kind, created_by)
                       VALUES ('LK', $1, 'Zz Sri Lanka library', 'place_library', 'admin:zz844')
                       ON CONFLICT (drive_id) DO NOTHING""", ZZ_SOURCE)
    yield p
    await p.execute("DELETE FROM shared.job WHERE kind = 'photo_sync'")
    await p.execute("DELETE FROM shared.drive_source WHERE drive_id = $1", ZZ_SOURCE)
    await p.close()


async def _finish_all(pool, *, errors=0, fail_source=None):
    """Mark every scheduled job as the worker would: succeeded with totals, or failed (no result)."""
    rows = await pool.fetch("SELECT id, payload FROM shared.job WHERE kind = 'photo_sync'")
    for r in rows:
        payload = r["payload"] if isinstance(r["payload"], dict) else json.loads(r["payload"])
        if payload.get("source_id") == fail_source:
            await pool.execute("UPDATE shared.job SET status = 'failed', finished_at = now(), error = 'x' "
                               "WHERE id = $1", r["id"])
        else:
            result = {"trigger": "schedule", "totals": {"images": 3, "errors": errors}}
            await pool.execute("UPDATE shared.job SET status = 'succeeded', finished_at = now(), "
                               "result = $2::jsonb WHERE id = $1", r["id"], json.dumps(result))


@pytest.mark.asyncio
async def test_first_call_enqueues_one_job_per_active_source(pool):
    sources = await _sources(pool)
    assert len(sources) >= 8 and sum(1 for s in sources if s["country"] == "Sri Lanka") == 2
    out = await photo_sync_job.enqueue_scheduled(pool, day=DAY)
    assert out["skipped"] is None
    assert [e["source_id"] for e in out["enqueued"]] == [s["id"] for s in sources]
    assert all(e["created"] for e in out["enqueued"])
    rows = await pool.fetch("SELECT idempotency_key, created_by, payload, status FROM shared.job "
                            "WHERE kind = 'photo_sync' ORDER BY idempotency_key")
    assert sorted(r["idempotency_key"] for r in rows) == sorted(f"photo_sync:{s['id']}:{DAY}" for s in sources)
    assert {r["created_by"] for r in rows} == {"scheduler:photo-sync"}
    assert {r["status"] for r in rows} == {"queued"}
    for r in rows:
        payload = r["payload"] if isinstance(r["payload"], dict) else json.loads(r["payload"])
        assert payload["trigger"] == "schedule" and payload["match_destinations"] is False and payload["source_id"]


@pytest.mark.asyncio
async def test_second_call_same_day_adds_nothing(pool):
    sources = await _sources(pool)
    await photo_sync_job.enqueue_scheduled(pool, day=DAY)
    # Still queued: every source is skipped by the busy check.
    again = await photo_sync_job.enqueue_scheduled(pool, day=DAY)
    assert again["enqueued"] == [] and len(again["busy"]) == len(sources) and "already have" in again["skipped"]
    # Finished: the idempotency keys hold, nothing new.
    await _finish_all(pool)
    third = await photo_sync_job.enqueue_scheduled(pool, day=DAY)
    assert third["skipped"] is None and not any(e["created"] for e in third["enqueued"])
    assert await pool.fetchval("SELECT count(*) FROM shared.job WHERE kind = 'photo_sync'") == len(sources)


@pytest.mark.asyncio
async def test_an_active_manual_job_skips_only_its_source(pool):
    from shared.jobs.registry import enqueue

    sources = await _sources(pool)
    await enqueue(pool, "photo_sync", {"source_id": sources[0]["id"], "trigger": "manual"}, created_by="admin:test")
    out = await photo_sync_job.enqueue_scheduled(pool, day=DAY)
    assert [b["source_id"] for b in out["busy"]] == [sources[0]["id"]]
    assert len(out["enqueued"]) == len(sources) - 1


@pytest.mark.asyncio
async def test_a_job_of_the_old_folder_list_skips_the_run(pool):
    from shared.jobs.registry import enqueue

    await enqueue(pool, "photo_sync", {"folders": [{"country": "Zzland", "folder_id": "zz-old"}]},
                  created_by="admin:test")
    out = await photo_sync_job.enqueue_scheduled(pool, day=DAY)
    assert out["enqueued"] == [] and "folder list" in out["skipped"]


@pytest.mark.asyncio
async def test_last_scheduled_shape_and_all_ok(pool):
    async with pool.acquire() as conn:
        assert await photo_sync_job.last_scheduled(conn) is None

    await photo_sync_job.enqueue_scheduled(pool, day=DAY)
    await _finish_all(pool)
    async with pool.acquire() as conn:
        got = await photo_sync_job.last_scheduled(conn)
    assert set(got) == {"day", "countries", "all_ok", "run"}
    assert got["run"]["sources"] == len(got["countries"]) and got["run"]["finished_at"]
    assert got["run"]["images"] == 3 * len(got["countries"]) and got["run"]["folders_seen"] is None
    assert [c["source_id"] for c in got["countries"]] == [s["id"] for s in await _sources(pool)]
    assert all(c["status"] == "succeeded" and c["errors"] == 0 and c["job_id"] for c in got["countries"])
    assert got["all_ok"] is True


@pytest.mark.asyncio
async def test_last_scheduled_failed_job_or_errors_is_not_ok(pool):
    await photo_sync_job.enqueue_scheduled(pool, day=DAY)
    await _finish_all(pool, fail_source=(await _sources(pool))[0]["id"])
    async with pool.acquire() as conn:
        got = await photo_sync_job.last_scheduled(conn)
    first = got["countries"][0]
    assert first["status"] == "failed" and first["errors"] is None
    assert got["all_ok"] is False

    await pool.execute("DELETE FROM shared.job WHERE kind = 'photo_sync'")
    await photo_sync_job.enqueue_scheduled(pool, day=DAY)
    await _finish_all(pool, errors=2)
    async with pool.acquire() as conn:
        got = await photo_sync_job.last_scheduled(conn)
    assert all(c["errors"] == 2 for c in got["countries"]) and got["all_ok"] is False


@pytest.mark.asyncio
async def test_last_scheduled_ignores_manual_jobs(pool):
    from shared.jobs.registry import enqueue

    await enqueue(pool, "photo_sync", {"source_id": (await _sources(pool))[0]["id"]}, created_by="admin:test")
    async with pool.acquire() as conn:
        assert await photo_sync_job.last_scheduled(conn) is None


@pytest.mark.asyncio
async def test_last_scheduled_still_reads_rows_with_the_old_principal(pool):
    # AA-1200: scheduled rows written before the rename carry "scheduler:aa-844" for up to 8 days.
    await photo_sync_job.enqueue_scheduled(pool, day=DAY, created_by=photo_sync_job.LEGACY_SCHEDULE_CREATED_BY)
    await _finish_all(pool)
    async with pool.acquire() as conn:
        got = await photo_sync_job.last_scheduled(conn)
    assert got is not None and got["all_ok"] is True
