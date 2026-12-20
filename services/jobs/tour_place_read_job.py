"""AA-1461 — job kind `tour_place_read_refresh`: keep the stored places of TripPlanner country browse in step.

What it keeps. ``gold_aa_internal.tour_place_read`` (CIS migration of AA-1461, statements in
services/places/read_model.py) holds, per live tour, the rows of ``catalog.v_tour_place`` that resolved to a
destination; TripPlanner reads them through ``catalog.v_tour_place_browse_v1`` (contract catalog.tour_place_browse.v1)
instead of resolving every place on each read (278 ms mean on Dev, C4.3 W52). The view stays the one rule.

How. One run reads the view once over every live tour and the table once, compares them tour by tour (an md5 over
each tour's rows in the view's order) and rewrites ONLY the tours that differ, each in its own transaction (DELETE +
INSERT from the view keyed by that tour). A tour that left the catalogue has rows and no view rows: they are removed.
One refresh per tour, never a full rebuild per change; a run where nothing differs writes nothing.

When. Enqueued (coalesced: one queued job absorbs every later enqueue, shared/jobs/coalesce.py) after each Master
publish (services/export/handler.py) and after each new tour graph (services/jobs/tour_graph_job.py). The graph build
is the end of every place change (atomize, place_extract, geocode, relocate, dedupe, liveness), so the places a tour
resolves to are final when it runs. When a run changed something it enqueues the shared TripPlanner purge
(``catalog_text`` reason ``places_refreshed``), so the public pages drop what they cached from the old rows.

Proof. The tour sync check ``place_read_model_stale`` (services/tour_sync/checks/places.py) counts the stale tours with
the same statement; the root tools/tour-sync check does the same from the CLI. The kind is in
tour_sync.registry.PIPELINE_KINDS, so a check run waits for it.
"""
from __future__ import annotations

from typing import Any, Optional

import asyncpg
import structlog

from services.places.read_model import KIND, refresh_stale
from shared.jobs.coalesce import enqueue_coalesced
from shared.jobs.registry import JobContext, job_kind

logger = structlog.get_logger()

REASONS = ("master_published", "graph_built", "manual")
MAX_ATTEMPTS = 3  # technical-constant: worker retry count of an idempotent $0 DB refresh (same as tour_graph_build)


@job_kind(KIND, concurrency=1, max_attempts=MAX_ATTEMPTS, expected_seconds=300)
async def run(ctx: JobContext) -> Optional[dict]:
    await ctx.progress(step="compare")
    try:
        result = await refresh_stale(ctx.pool)
    except (asyncpg.UndefinedTableError, asyncpg.InsufficientPrivilegeError) as exc:
        # the AA-1461 migration is not applied here: nothing to keep (the code ships after it on Dev)
        logger.warning("tour_place_read_unavailable", error=type(exc).__name__)
        return {"skipped": "read_model_missing"}
    result["coalesced"] = (ctx.payload or {}).get("coalesced", 0)
    if result["refreshed"]:
        from services.jobs.tripplanner_purge_job import enqueue_catalog_text
        result["purge_job"] = await enqueue_catalog_text(ctx.pool, reason="places_refreshed", created_by=KIND)
    logger.info("tour_place_read_refreshed", job_id=ctx.job_id, stale=result["stale"], rows=result["rows"])
    return result


async def enqueue_refresh(db: Any, *, reason: str, created_by: str) -> Optional[str]:
    """Queue the one shared refresh (coalesced). Best-effort: never raises (the change that asked is committed; the tour
    sync check names a tour left stale). Returns the job id (new or the queued one it folded into)."""
    if reason not in REASONS:
        logger.warning("tour_place_read_enqueue_failed", reason=reason, error="unknown_reason")
        return None
    try:
        job_id, _ = await enqueue_coalesced(db, KIND, {"reason": reason}, match={}, created_by=created_by,
                                            max_attempts=MAX_ATTEMPTS)
        return job_id
    except Exception as exc:  # noqa: BLE001 — never fails the caller
        logger.warning("tour_place_read_enqueue_failed", reason=reason, error=type(exc).__name__)
        return None


__all__ = ["KIND", "REASONS", "enqueue_refresh", "run"]
