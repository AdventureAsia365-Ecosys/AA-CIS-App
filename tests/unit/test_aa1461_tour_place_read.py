"""AA-1461 (S317) — the stored browse places: job tour_place_read_refresh, its enqueue hooks and its tour sync check.

No database: fakes only (the SQL is proven in tests/integration/test_aa1461_tour_place_read_db.py)."""
import inspect
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import asyncpg
import pytest

from services.jobs import tour_graph_job, tour_place_read_job as job
from services.places import read_model
from services.tour_sync import readers, registry
from services.tour_sync.defs import MUST
from shared.llm_client.capacity import KIND_LINES


class _Conn:
    def __init__(self, stale, rows=3):
        self.stale, self.rows, self.calls = stale, rows, []

    async def execute(self, sql, *args):
        self.calls.append((sql, args))
        return f"INSERT 0 {self.rows}" if sql == read_model.INSERT_SQL else "OK"

    async def fetch(self, sql, *args):
        self.calls.append((sql, args))
        return [{"tour_id": t} for t in self.stale]

    @asynccontextmanager
    async def transaction(self):
        yield


class _Pool:
    def __init__(self, conn):
        self.conn = conn

    @asynccontextmanager
    async def acquire(self, timeout=None):
        yield self.conn


def _ctx(pool, payload=None):
    return SimpleNamespace(pool=pool, payload=payload or {}, job_id="j1", progress=AsyncMock())


@pytest.mark.asyncio
async def test_refresh_rewrites_each_stale_tour_once_and_nothing_else():
    conn = _Conn(["t1", "t2"])
    out = await read_model.refresh_stale(_Pool(conn))
    assert out == {"stale": 2, "refreshed": 2, "rows": 6}
    deletes = [a for s, a in conn.calls if s == read_model.DELETE_SQL]
    inserts = [a for s, a in conn.calls if s == read_model.INSERT_SQL]
    assert deletes == inserts == [("t1",), ("t2",)]
    # every read of the view runs with the catalog readers' setting
    assert sum(1 for s, _ in conn.calls if s == read_model.NO_TENANT_SQL) == 3


@pytest.mark.asyncio
async def test_run_purges_trip_pages_only_when_something_changed():
    with patch("services.jobs.tripplanner_purge_job.enqueue_catalog_text", AsyncMock(return_value="p1")) as purge:
        out = await job.run(_ctx(_Pool(_Conn([])), {"coalesced": 2}))
        assert out["refreshed"] == 0 and out["coalesced"] == 2 and "purge_job" not in out
        purge.assert_not_awaited()
        out = await job.run(_ctx(_Pool(_Conn(["t1"]))))
        assert out["purge_job"] == "p1"
        purge.assert_awaited_once()
        assert purge.await_args.kwargs["reason"] == "places_refreshed"


@pytest.mark.asyncio
async def test_run_without_the_migration_skips():
    with patch.object(job, "refresh_stale", AsyncMock(side_effect=asyncpg.UndefinedTableError("missing"))):
        assert await job.run(_ctx(_Pool(_Conn([])))) == {"skipped": "read_model_missing"}


@pytest.mark.asyncio
async def test_enqueue_is_coalesced_and_never_raises():
    with patch.object(job, "enqueue_coalesced", AsyncMock(return_value=("j9", True))) as enq:
        assert await job.enqueue_refresh(object(), reason="graph_built", created_by="x") == "j9"
        args, kw = enq.await_args
        assert args[1] == job.KIND and args[2] == {"reason": "graph_built"} and kw["match"] == {}
    with patch.object(job, "enqueue_coalesced", AsyncMock(side_effect=RuntimeError("db down"))):
        assert await job.enqueue_refresh(object(), reason="graph_built", created_by="x") is None
    assert await job.enqueue_refresh(object(), reason="nope", created_by="x") is None


def test_hooks_publish_and_graph_build_queue_the_refresh():
    from services.export import handler
    assert 'enqueue_refresh(conn, reason="master_published"' in inspect.getsource(handler._purge_trip_pages)
    assert 'enqueue_place_read(ctx.pool, reason="graph_built"' in inspect.getsource(tour_graph_job.run)
    assert "places_refreshed" in __import__("services.jobs.tripplanner_purge_job",
                                            fromlist=["x"]).CATALOG_TEXT_REASONS


def test_registered_and_counted_as_pipeline_work():
    from shared.jobs.registry import kinds
    from shared.jobs.worker import load_kinds
    load_kinds()
    assert job.KIND in kinds() and not kinds()[job.KIND].background
    assert job.KIND in KIND_LINES and KIND_LINES[job.KIND] is None
    assert job.KIND in registry.PIPELINE_KINDS


def test_the_check_is_must_be_zero_and_uses_the_jobs_statement():
    check = registry.BY_ID["place_read_model_stale"]
    assert check.severity == MUST and check.dataset == "places" and check.needs_empty_queue
    assert read_model.STALE_CTE in check.sql and check.repair.how == job.KIND
    assert "gold_aa_internal.tour_place_read" in readers.TABLES
    assert readers.CHECKED["services/places/read_model.py"] == ("place_read_model_stale",)
