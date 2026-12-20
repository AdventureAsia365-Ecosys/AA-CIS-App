"""AA-712 — `tour_graph_build` job kind (platform, debounced): stops / nodes / edges / legs /
junctions of every live source as one new geo.graph_build, swapped in as current in one transaction
(services/places/pipeline.build_tour_graph; ADR 0003 §3 versioned swap). No model, no external call.

Payload: {"reason"?, "junction_km"?, "coalesced"?}. Enqueued (debounced) by place_extract,
place_geocode and liveness changes (status / trash / restore / set-active). Refuses to replace the
current build when no live source is visible (RLS or a reset) — TripPlanner's guard, kept.
Suspect and duplicate destinations are left out of the build.
"""
from __future__ import annotations

from typing import Optional

from services.jobs.tour_place_read_job import enqueue_refresh as enqueue_place_read
from services.jobs.tripplanner_purge_job import enqueue_catalog_text
from services.photos.place_recheck import enqueue_after_places
from services.places.enqueue import GRAPH_KIND
from services.places.graph import DEFAULT_JUNCTION_KM
from services.places.pipeline import build_tour_graph
from shared.jobs.registry import JobContext, job_kind

KIND = GRAPH_KIND


@job_kind(KIND, concurrency=1, max_attempts=3, expected_seconds=600, background=True)
async def run(ctx: JobContext) -> Optional[dict]:
    p = ctx.payload or {}
    junction_km = float(p.get("junction_km") or DEFAULT_JUNCTION_KM)
    await ctx.progress(step="graph")
    result = await build_tour_graph(ctx.pool, junction_km=junction_km, job_id=ctx.job_id)
    result["coalesced"] = p.get("coalesced", 0)
    if result.get("status") == "ok":
        # AA-1428: the end of the place jobs: the photo places follow the new tour places, and the trip pages drop their
        # cache. Both are one shared, debounced, $0 job and best effort.
        result["photo_recheck_job"] = await enqueue_after_places(ctx.pool, reason=KIND)
        result["purge_job"] = await enqueue_catalog_text(ctx.pool, reason="graph_built", created_by=KIND)
        # AA-1461: the places each tour resolves to are final now: the stored browse places follow (one shared job)
        result["place_read_job"] = await enqueue_place_read(ctx.pool, reason="graph_built", created_by=KIND)
    return result
