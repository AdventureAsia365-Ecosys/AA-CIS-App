"""AA-1488 — the preview and the save of Import tours as a job, on real Postgres with real workbooks and the real queue
(claim, lease, reaper). The answer equals the synchronous route's; nothing is written twice. Invented tours only."""
import json
import os
import sys
from unittest.mock import MagicMock

import asyncpg
import pytest
import pytest_asyncio
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

sys.path.insert(0, os.path.dirname(__file__))
from test_aa1488_import_nothing_lost_pg import imports  # noqa: E402,F401  the fixture
from test_aa1494_import_history_pg import HEADERS, STAFF, _row  # noqa: E402

from api.routers import admin_job_runner  # noqa: E402
from api.routers.admin_pipeline import tour_imports  # noqa: E402
from services.content_workspace import sku  # noqa: E402
from services.ingestion import handler, import_jobs, policy, row_checks  # noqa: E402
from services.jobs import tour_import_job  # noqa: E402
from shared.jobs import queue  # noqa: E402
from shared.jobs.registry import JobContext, Refused  # noqa: E402

WORKER = "zz-worker"
ROWS = 400


@pytest.fixture(autouse=True)
def _short_itineraries(monkeypatch):
    monkeypatch.setattr(row_checks.policy, "itinerary_min_words", lambda: 5)


@pytest_asyncio.fixture(autouse=True)
async def _clean(imports):  # noqa: F811
    for table in ("upload_staging", "raw_tours", "raw_sources"):
        await imports.pool.execute(f"DELETE FROM silver_aa_internal.{table}")
    await imports.pool.execute("DELETE FROM shared.job WHERE kind = $1", import_jobs.KIND)


@pytest_asyncio.fixture
async def http(imports, monkeypatch):  # noqa: F811
    from api.routers import admin
    monkeypatch.setattr(admin, "ADMIN_SECRET", "zz")
    s3 = handler._s3()
    monkeypatch.setattr(tour_imports, "_boto3", MagicMock(client=MagicMock(return_value=s3)))
    monkeypatch.setattr(tour_import_job, "_s3", lambda: s3)
    app = FastAPI()
    from api.routers.admin_pipeline._shared import router
    app.include_router(router)
    app.include_router(admin_job_runner.router)
    app.state.pool = imports.pool
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t", headers=_as("content")) as c:
        yield c


def _as(role):
    return {"x-admin-secret": "zz", "x-admin-role": role, "x-admin-user-id": STAFF}


def _tour(i):
    """The i-th of many invented tours: no word of its name or itinerary stands in another one."""
    own = "".join(chr(ord("a") + int(d)) for d in f"{i:04d}")
    words = " ".join(f"{own}{w}" for w in ("gate", "mill", "ridge", "ford", "orchard", "quay", "tower", "meadow"))
    return _row(i, name=f"{own}velmora {own}weaves", itinerary=words)


def _book(imports, n=3, tab="Laos"):  # noqa: F811
    return imports.workbook({tab: [_tour(i) for i in range(n)]}, HEADERS)


async def _start(http, key, **body):
    r = await http.post("/admin/tour-imports", json={"s3_key": key, **body})
    assert r.status_code == 202, r.text
    return r.json()


async def _claim(pool):
    job = await queue.claim(pool, WORKER, {import_jobs.KIND: 2}, 90)
    assert job is not None
    return job


async def _work(pool):
    """One job, claimed, run and completed as the worker does it."""
    job = await _claim(pool)
    result = await tour_import_job.run(JobContext(pool, job))
    assert await queue.complete(pool, job.id, WORKER, result, 0.0)
    return job


async def _die(pool, job):
    """The worker is gone: the lease runs out and the reaper gives the job back."""
    await pool.execute("UPDATE shared.job SET locked_until = now() - interval '1 second' WHERE id = $1::uuid", job.id)
    assert job.id in (await queue.reap(pool))["requeued"]


async def _state(http, job_id):
    r = await http.get(f"/admin/tour-imports/{job_id}")
    assert r.status_code == 200, r.text
    return r.json()


async def _tours(pool):
    return await pool.fetchval("SELECT count(*) FROM silver_aa_internal.raw_tours")


def _same(answer):
    """The ready rows of a preview carry a new id each time."""
    return {**answer, "tours": [{**t, "tour_id": None} for t in answer.get("tours", [])]}


@pytest.mark.asyncio
async def test_400_rows_answer_as_the_synchronous_route_does(imports, http):  # noqa: F811
    key = _book(imports, ROWS)
    sync = (await http.post("/admin/ingest-s3", json={"s3_key": key, "bucket": "b", "dry_run": True})).json()
    started = await _start(http, key)
    waiting = await _state(http, started["job_id"])
    assert (waiting["status"], waiting["result"], waiting["error"]) == ("queued", None, None)
    await _work(imports.pool)
    done = await _state(http, started["job_id"])
    assert (done["status"], done["dry_run"], done["expired"]) == ("succeeded", True, False)
    assert done["result"]["tours_found"] == ROWS == done["result"]["ready_count"]
    assert _same(done["result"]) == _same(sync) and await _tours(imports.pool) == 0

    save = await _start(http, key, dry_run=False)
    await _work(imports.pool)
    saved = (await _state(http, save["job_id"]))["result"]
    assert (saved["status"], saved["tours_written"], saved["batch_id"]) == ("done", ROWS, save["job_id"])
    assert await _tours(imports.pool) == ROWS
    # the shape of the synchronous save, on another file
    other = await http.post("/admin/ingest-s3", json={"s3_key": imports.workbook(
        {"Laos": [_tour(ROWS + 1)]}, HEADERS), "bucket": "b", "dry_run": False})
    assert set(other.json()) == set(saved)


@pytest.mark.asyncio
async def test_a_double_click_and_a_reload_find_the_same_job(imports, http):  # noqa: F811
    key = _book(imports)
    first, second = await _start(http, key), await _start(http, key)
    assert first["created"] and second == {"job_id": first["job_id"], "created": False}
    assert (await _start(http, key, tabs=["Laos"]))["created"]              # another choice is another job
    await imports.pool.execute("DELETE FROM shared.job WHERE kind = $1 AND id <> $2::uuid", import_jobs.KIND,
                               first["job_id"])
    await _work(imports.pool)
    assert (await _start(http, key))["created"]                             # CIS may have changed: read again


@pytest.mark.asyncio
async def test_a_save_asked_twice_writes_once_and_answers_the_same(imports, http):  # noqa: F811
    key = _book(imports)
    save = await _start(http, key, dry_run=False)
    assert (await _start(http, key, dry_run=False))["job_id"] == save["job_id"]
    await _work(imports.pool)
    again = await _start(http, key, dry_run=False)                          # the page never saw the end
    assert again == {"job_id": save["job_id"], "created": False}
    assert (await _state(http, again["job_id"]))["result"]["tours_written"] == 3
    # the same file uploaded a second time is a new request: the import key refuses it
    copy = await _start(http, imports.again(key), dry_run=False)
    await _work(imports.pool)
    assert (await _state(http, copy["job_id"]))["result"] == {"status": "duplicate", "batch_id": None, "tour_count": 0}
    assert await _tours(imports.pool) == 3
    # an undone import frees the file: the finished save no longer stands
    await imports.pool.execute("UPDATE silver_aa_internal.raw_sources SET file_hash = NULL")
    assert (await _start(http, key, dry_run=False))["created"]


@pytest.mark.asyncio
async def test_a_worker_that_dies_after_the_save_writes_nothing_twice(imports, http):  # noqa: F811
    save = await _start(http, _book(imports), dry_run=False)
    job = await _claim(imports.pool)
    first = await tour_import_job.run(JobContext(imports.pool, job))         # saved, but the job was never completed
    await _die(imports.pool, job)
    await _work(imports.pool)
    state = await _state(http, save["job_id"])
    assert (state["status"], state["result"]) == ("succeeded", first["answer"])
    assert state["result"]["tours_written"] == 3 == await _tours(imports.pool)
    assert await imports.pool.fetchval("SELECT count(*) FROM silver_aa_internal.raw_sources") == 1


@pytest.mark.asyncio
async def test_a_save_without_attempts_left_still_says_it_saved(imports, http):  # noqa: F811
    save = await _start(http, _book(imports), dry_run=False)
    job = await _claim(imports.pool)
    await tour_import_job.run(JobContext(imports.pool, job))
    await imports.pool.execute("UPDATE shared.job SET attempt = max_attempts, "
                               "locked_until = now() - interval '1 second' WHERE id = $1::uuid", job.id)
    assert job.id in (await queue.reap(imports.pool))["failed"]
    state = await _state(http, save["job_id"])
    assert (state["status"], state["error"], state["result"]["tours_written"]) == ("succeeded", None, 3)


@pytest.mark.asyncio
async def test_a_worker_that_dies_during_the_save_leaves_nothing(imports, http, monkeypatch):  # noqa: F811
    save = await _start(http, _book(imports), dry_run=False)
    job = await _claim(imports.pool)
    write = handler._write_ingest_details

    async def dies(*_a, **_k):
        raise asyncpg.PostgresConnectionError("connection lost")

    monkeypatch.setattr(handler, "_write_ingest_details", dies)              # after the tours, before the commit
    with pytest.raises(tour_import_job.ImportFailed):
        await tour_import_job.run(JobContext(imports.pool, job))
    assert await _tours(imports.pool) == 0
    monkeypatch.setattr(handler, "_write_ingest_details", write)
    await _die(imports.pool, job)
    await _work(imports.pool)
    assert (await _state(http, save["job_id"]))["result"]["tours_written"] == 3 == await _tours(imports.pool)
    run = await imports.pool.fetchrow("SELECT status, error_message FROM shared.pipeline_runs "
                                      "WHERE batch_id = $1::uuid", save["job_id"])
    assert (run["status"], run["error_message"]) == ("ingesting", None)      # the state of every finished import


@pytest.mark.asyncio
async def test_a_refusal_ends_the_job_with_its_sentence(imports, http):  # noqa: F811
    started = await _start(http, _book(imports), tabs=["No such tab"])
    job = await _claim(imports.pool)
    with pytest.raises(Refused) as e:
        await tour_import_job.run(JobContext(imports.pool, job))
    assert await queue.fail(imports.pool, job, WORKER, str(e.value), retryable=False, cost_usd=0.0) == "failed"
    state = await _state(http, started["job_id"])
    assert (state["status"], state["error"]["code"], state["result"]) == ("failed", "refused", None)
    assert "No such tab" in state["error"]["message"]


@pytest.mark.asyncio
async def test_an_error_text_never_holds_a_row_of_the_file(imports, http, monkeypatch):  # noqa: F811
    save = await _start(http, _book(imports), dry_run=False)

    async def refused(*_a, **_k):
        error = asyncpg.NotNullViolationError("null value in a column")
        error.detail = "Failing row contains (Orrin weaves, 410 net)"
        raise error

    monkeypatch.setattr(handler, "_save_rows", refused)
    job = await _claim(imports.pool)
    with pytest.raises(tour_import_job.ImportFailed) as e:
        await tour_import_job.run(JobContext(imports.pool, job))
    kept = await imports.pool.fetchval("SELECT error_message FROM shared.pipeline_runs WHERE batch_id = $1::uuid",
                                       save["job_id"])
    assert "410" not in str(e.value) + kept and "null value in a column" in kept


@pytest.mark.asyncio
async def test_the_answer_is_only_for_who_may_import(imports, http):  # noqa: F811
    key = _book(imports)
    started = await _start(http, key)
    await _work(imports.pool)
    path, jobs = f"/admin/tour-imports/{started['job_id']}", f"/admin/job-runner/jobs/{started['job_id']}"
    for role in ("viewer", "ai_ops", "tenant_qa", "support"):
        assert (await http.get(path, headers=_as(role))).status_code == 403, role
        refused = await http.post("/admin/tour-imports", json={"s3_key": key}, headers=_as(role))
        assert refused.status_code == 403, role
    seen = (await http.get(jobs, headers=_as("ai_ops"))).json()["result"]
    assert "answer" not in seen and seen["redacted"] and seen["counts"]["tours_found"] == 3
    assert "410" not in json.dumps(seen)
    assert "answer" in (await http.get(jobs)).json()["result"]
    assert (await http.get("/admin/tour-imports/11111111-1111-4111-8111-111111111111")).status_code == 404


@pytest.mark.asyncio
async def test_a_preview_goes_after_its_hours_and_a_save_stays(imports, http, monkeypatch):  # noqa: F811
    monkeypatch.setattr(policy, "preview_keep_hours", lambda: 2)
    key = _book(imports)
    preview = await _start(http, key)
    await _work(imports.pool)
    save = await _start(http, key, dry_run=False)
    await _work(imports.pool)
    await imports.pool.execute("UPDATE shared.job SET finished_at = now() - interval '3 hours' WHERE kind = $1",
                               import_jobs.KIND)
    old = await _state(http, preview["job_id"])
    assert (old["status"], old["expired"], old["result"]) == ("succeeded", True, None)
    assert await import_jobs.drop_old_previews(imports.pool) == 1
    assert await import_jobs.drop_old_previews(imports.pool) == 0
    kept = await imports.pool.fetchval("SELECT result::text FROM shared.job WHERE id = $1::uuid", preview["job_id"])
    assert "410" not in kept and json.loads(kept)["expired"] is True
    assert (await _state(http, save["job_id"]))["result"]["tours_written"] == 3


@pytest.mark.asyncio
async def test_the_page_sees_the_phase_and_the_rows(imports, http, monkeypatch):  # noqa: F811
    from services.ingestion import import_steps

    monkeypatch.setattr(import_steps, "WRITE_EVERY_S", 0.0)
    started, seen = await _start(http, _book(imports)), []
    job = await _claim(imports.pool)
    ctx = JobContext(imports.pool, job)
    write = ctx.progress

    async def progress(**fields):
        await write(**fields)
        state = await _state(http, started["job_id"])
        seen.append((state["phase"], state["done"], state["total"]))

    ctx.progress = progress
    await tour_import_job.run(ctx)
    assert seen[0] == ("reading", 0, 0) and seen[1:] == [("comparing", i, 3) for i in range(3)]


@pytest.mark.asyncio
async def test_a_file_name_outside_the_inbox_and_a_missing_file_are_refused(imports, http):  # noqa: F811
    from botocore.exceptions import ClientError

    assert (await http.post("/admin/tour-imports", json={"s3_key": "db-schema-dump/x.xlsx"})).status_code == 422
    handler._s3().head_object.side_effect = ClientError({"Error": {"Code": "404"}}, "HeadObject")
    assert (await http.post("/admin/tour-imports", json={"s3_key": "raw-inbox/t/gone.xlsx"})).status_code == 404


@pytest.mark.asyncio
async def test_a_sku_set_through_an_upper_case_id_keeps_the_tour_from_the_undo(imports):  # noqa: F811
    from services.ingestion import import_undo

    await handler.process_file("b", _book(imports, 1))
    tour = await imports.pool.fetchval("SELECT tour_id::text FROM silver_aa_internal.raw_tours")
    batch = await imports.pool.fetchval("SELECT batch_id::text FROM silver_aa_internal.raw_sources")
    await sku.set_one(imports.pool, tour.upper(), "LA-LPQ-26999", reason="A better code", actor=f"admin:{STAFF}")
    audited = await imports.pool.fetchval("SELECT resource_id FROM acp_shared.audit_log "
                                          "WHERE action = 'tour.sku_changed' AND upper(resource_id) = upper($1)", tour)
    assert audited == tour
    async with imports.pool.acquire() as conn:
        found = await import_undo.load(conn, "00000000-0000-0000-0000-000000000001", batch)
        planned = await import_undo.plan(conn, "00000000-0000-0000-0000-000000000001", found)
    assert (planned["remove"], len(planned["kept"])) == ([], 1)
