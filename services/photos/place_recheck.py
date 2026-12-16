"""AA-1428 (S314 tour sync) — the automatic photo places follow the tours after their places were built again.

A photo of a tour gets its place from that tour's places (services/photos/match.py) or from the places of its country
(services/photos/photo_places.py). When the tour's text changed and its places were built again, the photo kept the old
place: the sync keeps a place it has, and nothing looked again. `recheck` does, for every tour photo at once ($0, no
Drive, no S3, no model):

    keep    the place is still one of the tour's places, or the same rules still give it from the file name (a photo
            named after a town shows that town, also when the tour no longer stops there)
    move    the rules now give another place (the old one was merged, or the tour names another)
    clear   nothing confirms the old place any more: the photo stays on its tour, without a place
    place   a tour photo without a place whose file name is now one of its tour's places
    wait    the new place would come from the search of the whole country, and this run may not use it: the photo stays
            as it is and is counted

The run the system queues by itself gives a photo a place of the whole country only while the setting
``cis.photos.place_match_on_sync`` is on, like the photo_sync; off, it moves a photo only to a place of its own tour.
The run an administrator starts uses both.

Never touched: a place a person set, a rejected or hidden photo, a photo without a tour, and a tour whose places are not
known (a build that is still to come). Only sources whose folders are linked are read, as in the photo_match job; a
photo that would need a question is left to that job's ``places`` part.

After it the stored place covers are brought in line (sync.fill_destination_covers: a cover set by a person is never
touched). Runs as the part ``recheck`` of the photo_match job: queued by tour_graph_build (the end of the place jobs)
and by a photo_sync that wrote, one queued job for all (`enqueue_after_places`).
"""
from __future__ import annotations

import asyncio
from collections import Counter
from dataclasses import dataclass
from typing import Any, Mapping, Optional

import structlog

from services.photos import photo_places as PP
from services.photos.match import MATCHED, place_label, resolve_destination

logger = structlog.get_logger()

PART = "recheck"
TRIGGER = "after_places"                # payload.trigger of the automatic run
KEEP, MOVE, CLEAR, PLACE, WAIT = "keep", "move", "clear", "place", "wait"
CHANGES_MAX = 200                       # technical-constant: keeps shared.job.result readable; the counts are complete

SOURCES_SQL = """
    SELECT s.id::text AS source_id FROM shared.drive_source s
     WHERE EXISTS (SELECT 1 FROM shared.photo_folder_link l WHERE l.drive_source_id = s.id) ORDER BY s.id"""
# Only while the photo is still as it was read: a person's choice or another run wins.
MOVE_SQL = """
    UPDATE shared.place_photo p
       SET destination_id = x.place, destination_match_source = CASE WHEN x.place IS NULL THEN NULL ELSE 'auto' END,
           updated_at = now()
      FROM unnest($1::uuid[], $2::uuid[], $3::uuid[], $4::uuid[]) AS x(id, old, place, tour_id)
     WHERE p.id = x.id AND p.destination_id = x.old AND p.destination_match_source = 'auto'
       AND p.tour_id = x.tour_id AND p.status = 'matched'
    RETURNING p.id::text AS id"""


@dataclass(frozen=True)
class Known:
    """What the photos are compared with."""
    world: PP.World
    places: Mapping[str, Mapping]        # tour -> {destination id -> match.Place}
    nearby: Mapping[str, list]           # label key -> places of that name


@dataclass(frozen=True)
class Answer:
    photo: Mapping[str, Any]
    action: str
    place: Optional[str] = None
    plan: Optional[PP.PhotoPlan] = None  # PLACE: written by photo_places.apply_plans (it closes an open question too)


def waits_for_places(photo: Mapping, own: Mapping[str, list]) -> bool:
    """The tour has no known place now: nothing to compare with."""
    return not own.get(photo["tour_id"] or "")


def place_left(photo: Mapping, own: Mapping[str, list]) -> bool:
    """An automatic place that is not one of the tour's places."""
    return (photo["status"] == "matched" and photo["destination_match_source"] == "auto"
            and photo["destination_id"] not in {d for d, _ in own[photo["tour_id"]]})


def to_check(photos: list[dict], own: Mapping[str, list]) -> list[dict]:
    """The tour photos that need an answer. Pure."""
    out = []
    for p in photos:
        if not p["tour_id"] or waits_for_places(p, own):
            continue
        if not p["destination_id"] or place_left(p, own):
            out.append(p)
    return out


def _near(label: Optional[str], nearby: Mapping[str, list]) -> list:
    from services.photos.match import label_keys
    return [n for k in sorted(label_keys(label)) for n in nearby.get(k, [])] if label else []


def answer_left(photo: Mapping, known: Known, country_wide: bool = True) -> Answer:
    """Keep, move or clear an automatic place that left the tour. ``country_wide`` False: a place that only the search
    of the whole country gives waits. Pure."""
    tour, label = photo["tour_id"], place_label(photo["file_name"])
    hit = resolve_destination(label, known.world.tour_places.get(tour, ()), known.places.get(tour, {}),
                              _near(label, known.nearby))
    if hit.outcome == MATCHED and hit.destination_id == photo["destination_id"]:
        return Answer(photo, KEEP)
    plan = PP.plan_photo({**photo, "destination_id": None}, known.world, (PP.PLACES,))
    place = plan.place.destination_id if plan.action == PP.AUTO and plan.place else None
    if place == photo["destination_id"]:
        return Answer(photo, KEEP)
    if place and not country_wide and plan.rule != PP.R_TOUR_PLACE:
        return Answer(photo, WAIT, place)
    return Answer(photo, MOVE if place else CLEAR, place)


def answer_unplaced(photo: Mapping, known: Known) -> Optional[Answer]:
    """Place a photo its tour names now; anything else is for the ``places`` part. Pure."""
    plan = PP.plan_photo(photo, known.world, (PP.PLACES,))
    if plan.action == PP.AUTO and plan.rule == PP.R_TOUR_PLACE and plan.place:
        return Answer(photo, PLACE, plan.place.destination_id, plan)
    return None


def answers(photos: list[dict], known: Known, country_wide: bool = True) -> list[Answer]:
    found = [answer_left(p, known, country_wide) if p["destination_id"] else answer_unplaced(p, known) for p in photos]
    return [a for a in found if a is not None]


async def _load(conn) -> tuple[list[dict], Optional[Known]]:
    from services.photos.destinations import nearby_by_key, tour_candidates, tour_places

    sources = [r["source_id"] for r in await conn.fetch(SOURCES_SQL)]
    photos = [dict(r) for r in await conn.fetch(PP.PHOTOS_SQL, sources)]
    own = await tour_candidates(conn, {p["tour_id"] for p in photos if p["tour_id"]})
    photos = to_check(photos, own)
    if not photos:
        return [], None
    world = await PP.load_world(conn, photos)
    left = [p for p in photos if p["destination_id"]]
    labels = {place_label(p["file_name"]) for p in left}
    return photos, Known(world, await tour_places(conn, {p["tour_id"] for p in left}),
                         await nearby_by_key(conn, [x for x in labels if x]))


async def _write(conn, found: list[Answer], world: PP.World) -> dict:
    moved = [a for a in found if a.action in (MOVE, CLEAR)]
    placed = [a.plan for a in found if a.action == PLACE]
    async with conn.transaction():
        await conn.execute(PP.LOCK_SQL)
        done = await conn.fetch(MOVE_SQL, [a.photo["id"] for a in moved], [a.photo["destination_id"] for a in moved],
                                [a.place for a in moved], [a.photo["tour_id"] for a in moved]) if moved else []
        written = (await PP.apply_plans(conn, placed, world))["placed"] if placed else 0
    return {"changed": len(done), "placed": written}


async def recheck(conn, *, dry_run: bool, country_wide: bool = True) -> dict:
    """One run over every tour photo (``country_wide``: answer_left). Returns counts, the changes (a sample) and, when
    applied, what was written."""
    from services.photos.sync import fill_destination_covers

    photos, known = await _load(conn)
    # CPU work: off the event loop
    found = await asyncio.to_thread(answers, photos, known, country_wide) if known else []
    counts = Counter(a.action for a in found)
    changes = [a for a in found if a.action != KEEP]
    out: dict[str, Any] = {
        "checked": len(photos), "country_wide": country_wide,
        **{k: counts.get(k, 0) for k in (KEEP, MOVE, CLEAR, PLACE, WAIT)},
        "changes": [{"photo_id": a.photo["id"], "tour_id": a.photo["tour_id"], "file": a.photo["file_name"],
                     "action": a.action, "from": a.photo["destination_id"], "to": a.place}
                    for a in changes[:CHANGES_MAX]]}
    if not dry_run:
        writes = [a for a in changes if a.action != WAIT]
        out["written"] = await _write(conn, writes, known.world) if known and writes else {"changed": 0, "placed": 0}
        out["covers_changed"] = await fill_destination_covers(conn)
    return out


async def enqueue_after_places(db, *, reason: str, created_by: str = "system:tour_sync") -> Optional[str]:
    """Queue the one shared automatic run (best effort: a place or photo job never fails on it). The job id."""
    from services.jobs.photo_match_job import KIND
    from shared.jobs.coalesce import enqueue_coalesced
    try:
        job_id, _ = await enqueue_coalesced(
            db, KIND, {"parts": [PART], "dry_run": False, "trigger": TRIGGER, "reason": reason},
            match={"trigger": TRIGGER}, created_by=created_by)
        return job_id
    except Exception as exc:  # noqa: BLE001
        logger.warning("photo_recheck_enqueue_failed", reason=reason, error=type(exc).__name__)
        return None


__all__ = ["PART", "TRIGGER", "Answer", "Known", "answers", "enqueue_after_places", "place_left", "recheck",
           "to_check"]
