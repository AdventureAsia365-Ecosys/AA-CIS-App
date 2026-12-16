"""AA-1428 — every check of the tour sync check, in page order, and what a run counts as the pipeline at work."""
from __future__ import annotations

from services.tour_sync.checks import people, photos, places, text
from services.tour_sync.defs import MUST, Check

CHECKS: tuple[Check, ...] = (*text.CHECKS, *places.CHECKS, *photos.CHECKS, *people.CHECKS)
BY_ID: dict[str, Check] = {c.id: c for c in CHECKS}
MUST_IDS: tuple[str, ...] = tuple(c.id for c in CHECKS if c.severity == MUST)

# The job kinds that change a tour or something made from it. While one is queued or running, a derived row may rightly
# lag. Not here: agency writing, reports, and the check itself.
PIPELINE_KINDS: tuple[str, ...] = (
    "s1_rewrite", "s1_batch_ingest", "llm_batch", "revalidate", "a3_atomize", "recompute", "source_fanout",
    "place_extract", "place_geocode", "place_embed_fill", "place_dedupe", "place_shape", "place_relocate",
    "place_cards_build", "tour_graph_build", "photo_sync", "photo_match", "photo_destination_match",
    "tripplanner_purge", "tour_retirement_fanout")
# A geocode run parked for the next free daily credits waits for hours and changes nothing until then.
QUEUE_OPEN_SQL = """
    SELECT count(*)::int FROM shared.job j
     WHERE j.status IN ('queued', 'running') AND j.kind = ANY($1::text[])
       AND NOT (j.kind = 'place_geocode' AND j.status = 'queued' AND j.run_after > now() + interval '30 minutes')"""


async def queue_open(conn) -> int:
    """Pipeline jobs queued or running now."""
    return int(await conn.fetchval(QUEUE_OPEN_SQL, list(PIPELINE_KINDS)) or 0)


__all__ = ["BY_ID", "CHECKS", "MUST_IDS", "PIPELINE_KINDS", "QUEUE_OPEN_SQL", "queue_open"]
