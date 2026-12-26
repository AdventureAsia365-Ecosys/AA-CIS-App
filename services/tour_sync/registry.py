"""AA-1428 — every check of the tour sync check, in page order, and what a run counts as the pipeline at work."""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from services.tour_sync.checks import people, photos, places, text
from services.tour_sync.defs import MUST, Check
from shared.llm_client.capacity import BULK, held_kinds

CHECKS: tuple[Check, ...] = (*text.CHECKS, *places.CHECKS, *photos.CHECKS, *people.CHECKS)
BY_ID: dict[str, Check] = {c.id: c for c in CHECKS}
MUST_IDS: tuple[str, ...] = tuple(c.id for c in CHECKS if c.severity == MUST)

# The job kinds that change a tour or something made from it. While one is queued or running, a derived row may rightly
# lag. Not here: agency writing, reports, and the check itself.
PIPELINE_KINDS: tuple[str, ...] = (
    "s1_rewrite", "s1_batch_ingest", "llm_batch", "revalidate", "a3_atomize", "recompute", "source_fanout",
    "place_extract", "place_geocode", "place_embed_fill", "place_dedupe", "place_shape", "place_relocate",
    "place_cards_build", "tour_graph_build", "photo_sync", "photo_match", "photo_destination_match",
    "tripplanner_purge", "tour_retirement_fanout", "tour_place_read_refresh")
# What an open job means for the proof:
#   open     queued or running: a derived row may be on its way
#   parked   a place job that used up the free daily credits put itself off to the next day: it waits for hours and
#            changes nothing until then (services/places/enqueue.next_credit_reset)
#   paused   a queued bulk job while an open wave is paused (AA-1025 H2): it waits for a person, perhaps for days. Not
#            when the hourly database time cap paused it (AA-1474): that holds only the wave's own items, for an hour at
#            most, so the job is about to move the tour
# Only ``open`` ones keep a check from proving anything. A parked or paused job moves nothing meanwhile, so what differs
# then really differs.
PARKED_KINDS: tuple[str, ...] = ("place_geocode", "place_relocate")
PAUSED_KINDS: tuple[str, ...] = tuple(sorted(held_kinds((BULK,), PIPELINE_KINDS)))
OPEN, PARKED, PAUSED = "open", "parked", "paused"
JOBS_SQL = """
    SELECT x.state, x.kind, count(*)::int AS n, (array_agg(x.id::text ORDER BY x.created_at, x.id))[1:5] AS job_ids
      FROM (SELECT j.id, j.kind, j.created_at,
                   CASE WHEN j.status = 'queued' AND j.kind = ANY($2::text[])
                             AND j.run_after > now() + interval '30 minutes' THEN 'parked'
                        WHEN j.status = 'queued' AND j.kind = ANY($3::text[])
                             AND EXISTS (SELECT 1 FROM shared.rerun_wave w
                                          WHERE w.status = 'open' AND w.paused_at IS NOT NULL
                                            AND w.paused_by IS DISTINCT FROM 'db_time') THEN 'paused'
                        ELSE 'open' END AS state
              FROM shared.job j WHERE j.status IN ('queued', 'running') AND j.kind = ANY($1::text[])) x
     GROUP BY x.state, x.kind ORDER BY x.state, x.kind"""
LAST_WORK_SQL = """
    SELECT j.finished_at FROM shared.job j WHERE j.finished_at IS NOT NULL AND j.kind = ANY($1::text[])
     ORDER BY j.finished_at DESC LIMIT 1"""


async def pipeline_jobs(conn) -> list[dict]:
    """The pipeline jobs queued or running now: [{state, kind, n, job_ids (the oldest five)}]."""
    return [dict(r) for r in await conn.fetch(JOBS_SQL, list(PIPELINE_KINDS), list(PARKED_KINDS), list(PAUSED_KINDS))]


async def queue_open(conn) -> int:
    """Pipeline jobs at work now (neither parked nor paused)."""
    return sum(j["n"] for j in await pipeline_jobs(conn) if j["state"] == OPEN)


async def last_work(conn) -> Optional[datetime]:
    """When a pipeline job last ended, whatever wave or person it belonged to."""
    return await conn.fetchval(LAST_WORK_SQL, list(PIPELINE_KINDS))


__all__ = ["BY_ID", "CHECKS", "JOBS_SQL", "LAST_WORK_SQL", "MUST_IDS", "OPEN", "PARKED", "PARKED_KINDS", "PAUSED",
           "PAUSED_KINDS", "PIPELINE_KINDS", "last_work", "pipeline_jobs", "queue_open"]
