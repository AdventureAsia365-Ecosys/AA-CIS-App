"""AA-1307 (S322) — the limits of Import tours are settings, answered by GET /admin/upload-limits and enforced by the API:
a file above the size limit is a 413 before it is read, a number of tours above the limit and a save of a longer file are
a 422 that names the limit and writes nothing. A direct call (no page) meets the same refusals."""
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException

from api.routers import admin_pipeline
from services.ingestion import policy as P
from services.ingestion import upload_limits as U

MB = 1024 * 1024
VALUES = {P.MAX_FILE_MB_KEY: 50, P.DEFAULT_TOURS_KEY: 50, P.MAX_TOURS_KEY: 500}


@pytest.fixture
def values(monkeypatch):
    from shared import settings
    now = dict(VALUES)
    monkeypatch.setattr(settings, "get", lambda key, *a, **kw: now[key])
    monkeypatch.setattr(admin_pipeline, "verify_admin_secret", lambda *a, **k: None)
    return now


def _s3(size):
    s3 = MagicMock()
    s3.head_object.return_value = {"ContentLength": size}
    s3.generate_presigned_url.return_value = "https://bucket.example/put"
    return s3


async def _ingest(s3, **body):
    request = MagicMock()
    with patch.object(admin_pipeline, "_boto3") as boto:
        boto.client.return_value = s3
        return await admin_pipeline.ingest_s3(
            admin_pipeline.IngestS3Request(s3_key="raw-inbox/x/file.xlsx", bucket="b", **body), request, x_admin_secret="x")


@pytest.mark.asyncio
async def test_the_page_gets_the_values_in_force_in_one_answer(values):
    assert await admin_pipeline.get_upload_limits(x_admin_secret="x") == {
        "max_file_mb": 50, "default_tours": 50, "max_tours": 500}
    values.update({P.MAX_FILE_MB_KEY: 20, P.MAX_TOURS_KEY: 30})
    # The number the page fills in never exceeds the most a person may ask for.
    assert await admin_pipeline.get_upload_limits(x_admin_secret="x") == {
        "max_file_mb": 20, "default_tours": 30, "max_tours": 30}


@pytest.mark.asyncio
@pytest.mark.parametrize("dry_run", [True, False])
async def test_a_stored_file_above_the_limit_is_a_413_before_it_is_read(values, dry_run):
    s3 = _s3(50 * MB + 1)
    with patch("services.ingestion.handler.process_file", new=AsyncMock()) as save, pytest.raises(HTTPException) as e:
        await _ingest(s3, dry_run=dry_run)
    assert e.value.status_code == 413
    assert "50.1 MB" in e.value.detail and "The limit is 50 MB per file" in e.value.detail
    s3.download_fileobj.assert_not_called()
    save.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("dry_run", [True, False])
@pytest.mark.parametrize("asked", [0, -5, 501])
async def test_a_number_of_tours_outside_the_limit_is_a_422(values, dry_run, asked):
    s3 = _s3(1)
    with patch("services.ingestion.handler.process_file", new=AsyncMock()) as save, pytest.raises(HTTPException) as e:
        await _ingest(s3, dry_run=dry_run, max_tours=asked)
    assert e.value.status_code == 422
    assert e.value.detail == f"You asked for {asked} tours per file. Choose a number from 1 to 500."
    s3.download_fileobj.assert_not_called()
    save.assert_not_called()


@pytest.mark.asyncio
async def test_a_changed_setting_changes_the_refusal(values):
    values[P.MAX_FILE_MB_KEY] = 80
    values[P.MAX_TOURS_KEY] = 600
    done = {"status": "done", "source_id": "aa130700-0000-4000-8000-000000000001", "tours_staged": 0, "staged_ids": [],
            "rows_parsed": 3, "rows_dropped": 1, "rows_failed": 0}
    conn = AsyncMock()
    conn.fetch.return_value = [{"tour_id": "1"}, {"tour_id": "2"}]
    pool = MagicMock()
    pool.acquire.return_value.__aenter__.return_value = conn
    request = MagicMock()
    request.app.state.pool = pool
    with patch.object(admin_pipeline, "_boto3") as boto, \
         patch("services.ingestion.handler.process_file", new=AsyncMock(return_value=done)):
        boto.client.return_value = _s3(62 * MB)
        out = await admin_pipeline.ingest_s3(
            admin_pipeline.IngestS3Request(s3_key="k.xlsx", bucket="b", max_tours=501), request, x_admin_secret="x")
    assert (out["rows_parsed"], out["tours_written"], out["rows_dropped"], out["rows_failed"]) == (3, 2, 1, 0)


@pytest.mark.asyncio
async def test_a_known_size_above_the_limit_gets_no_upload_url(values):
    s3 = _s3(0)
    with patch.object(admin_pipeline, "_boto3") as boto:
        boto.client.return_value = s3
        with pytest.raises(HTTPException) as e:
            await admin_pipeline.get_upload_url(
                admin_pipeline.UploadUrlRequest(filename="a.xlsx", size_bytes=51 * MB), x_admin_secret="x")
        assert e.value.status_code == 413
        s3.generate_presigned_url.assert_not_called()
        # At the limit, and for a caller that sends no size: an upload URL (the stored file is checked before it is read).
        for size in (50 * MB, None):
            ok = await admin_pipeline.get_upload_url(
                admin_pipeline.UploadUrlRequest(filename="a.xlsx", size_bytes=size), x_admin_secret="x")
            assert ok.upload_url


def test_no_number_asked_means_the_highest_one(values):
    assert U.tours_to_check(None) == 500
    values[P.MAX_TOURS_KEY] = 200
    assert U.tours_to_check(None) == 200


@pytest.mark.asyncio
async def test_a_save_of_a_longer_file_writes_nothing(values, monkeypatch):
    """process_file itself refuses (every caller of it, not only the route), after the parse and before the first write."""
    from services.ingestion import handler
    values[P.MAX_TOURS_KEY] = 2
    conn = AsyncMock()
    conn.fetchrow.return_value = None
    connect = AsyncMock(return_value=conn)
    monkeypatch.setattr(handler, "get_database_url", lambda: "postgresql://unused")
    monkeypatch.setattr(handler.asyncpg, "connect", connect)
    monkeypatch.setattr(handler, "_s3", lambda: MagicMock())
    parser = MagicMock()
    parser.parse.return_value = [{"src_name": n} for n in ("Lantern Walk", "Reed Boat Day", "Salt Hill Ride")]
    monkeypatch.setattr(handler, "ExcelParser", lambda *a, **k: parser)
    with pytest.raises(U.TooManyTours, match="This file has 3 tours. The limit is 2 tours per file, so nothing was saved"):
        await handler.process_file("b", "raw-inbox/x/file.xlsx")
    assert connect.await_count == 1        # the duplicate-file check only
    conn.execute.assert_not_called()


@pytest.mark.asyncio
async def test_process_file_refuses_a_large_file_before_it_downloads_it(values, monkeypatch):
    """Every caller of process_file meets the size limit, not only the route."""
    from services.ingestion import handler
    s3, connect = _s3(50 * MB + 1), AsyncMock()
    monkeypatch.setattr(handler, "_s3", lambda: s3)
    monkeypatch.setattr(handler, "get_database_url", lambda: "postgresql://unused")
    monkeypatch.setattr(handler.asyncpg, "connect", connect)
    with pytest.raises(U.FileTooLarge, match="The limit is 50 MB per file"):
        await handler.process_file("b", "raw-inbox/x/file.xlsx")
    s3.download_fileobj.assert_not_called()
    connect.assert_not_called()


@pytest.mark.asyncio
async def test_process_file_asks_s3_for_the_size_once(values, monkeypatch):
    """The size it checked is the size it stores: one HEAD, as before the limit."""
    from services.ingestion import handler
    s3, conn, repo = _s3(2048), AsyncMock(), AsyncMock()
    conn.fetchrow.return_value = None
    conn.transaction = MagicMock()
    monkeypatch.setattr(handler, "_s3", lambda: s3)
    monkeypatch.setattr(handler, "get_database_url", lambda: "postgresql://unused")
    monkeypatch.setattr(handler.asyncpg, "connect", AsyncMock(return_value=conn))
    monkeypatch.setattr(handler, "RawSourceRepository", lambda *a: repo)
    parser = MagicMock()
    parser.parse.return_value = []
    monkeypatch.setattr(handler, "ExcelParser", lambda *a, **k: parser)
    await handler.process_file("b", "raw-inbox/x/file.xlsx")
    assert s3.head_object.call_count == 1
    assert repo.insert.await_args.args[0]["file_size_kb"] == 2.0


@pytest.mark.asyncio
async def test_a_file_that_grew_after_the_route_checked_it_is_still_a_413(values):
    grown = AsyncMock(side_effect=U.FileTooLarge("This file is 60 MB. The limit is 50 MB per file."))
    with patch("services.ingestion.handler.process_file", new=grown), pytest.raises(HTTPException) as e:
        await _ingest(_s3(1))
    assert (e.value.status_code, e.value.detail) == (413, "This file is 60 MB. The limit is 50 MB per file.")
