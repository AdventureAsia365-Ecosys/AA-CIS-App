"""AA-1414 (CIS 548) — which tour each Drive photo folder belongs to (shared.photo_folder_link), and the photos whose
place a person must look at (shared.photo_place_review).

Admin (`/admin/photos`, behind the admin BFF; split from admin_photos.py, same prefix and guards):
  - GET  /review?kind=folder                     — the folders a person must look at: candidates without a link
                                                   (``review``), an existing link the matcher would not make itself
                                                   (``confirm``) and a hand-linked folder renamed to another tour's SKU,
                                                   most photos first, each with its candidates and four sample photos.
                                                   ``state=`` lists the folders of one state instead.
  - GET  /review?kind=place | country            — the photo labels a person must look at: an unsure place or a library
                                                   photo without one (place), a photo that seems to show another country
                                                   (country; hidden until somebody answers). One row per label, with
                                                   its photos that are shown on a live tour now (``live``).
                                                   ``counts`` has every kind, whatever is listed.
  - GET  /coverage?country=                      — the live tours of each country by where their cover comes from, and
                                                   the folders and photos of each Drive source
                                                   (services/photos/coverage.py).
  - POST /folders/{drive_folder_id}/decision     — {action, tour_id, version}: link (any active tour, any country),
                                                   library (a folder of places), no_tour, reject_candidate (never offer
                                                   this tour again) or reopen (back to the matcher). The link and the
                                                   folder's photos change together, one audit row; 409 when the folder
                                                   changed since it was read. Later photos follow the folder.
  - POST /review/places/decision                 — {country, kind, label_key, action, destination_id, expected}: accept
                                                   the suggestion, set another place, dismiss (no place / it is right
                                                   here) or reject every photo with the label; one audit row; 409 when
                                                   more photos have the label than the person saw. Later photos with the
                                                   label follow the answer (services/photos/place_decisions.py).
  - POST /match                                  — enqueue a `photo_match` job (DRY RUN by default).
Both decisions need photos.write, the job photos.bulk (api/core/staff_authz.py); the list is a read.
"""
from __future__ import annotations

import json
from typing import Literal, Optional

import structlog
from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Path, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from api.core.staff_authz import staff_policy
from api.routers.admin import verify_admin_secret
from api.routers.admin_photos import _uuid
from services.photos import reject_tag
from services.photos import coverage as photo_coverage
from services.photos import folder_links as FL
from services.photos import photo_places as PP
from services.photos import place_decisions as PD
from services.photos import urls as photo_urls
from services.photos.cdn_state import again_after_deadlock
from shared import countries
from shared import tour_liveness as _tl

logger = structlog.get_logger()

router = APIRouter(prefix="/admin/photos", tags=["admin-photos"],
                   dependencies=[Depends(verify_admin_secret), Depends(staff_policy)])

# The queue: what a person must look at. $1 a state (NULL = the queue), $2 the country's name (NULL = all). A folder
# whose photos are all gone from Drive (photos = 0) asks nothing.
_FROM = """
      FROM shared.photo_folder_link l
      JOIN shared.drive_source s ON s.id = l.drive_source_id
      JOIN shared.countries c ON c.iso2 = s.country_iso2"""
_QUEUE = f"""
     WHERE l.photos > 0 AND ($2::text IS NULL OR c.name = $2)
       AND CASE WHEN $1::text IS NOT NULL THEN l.state = $1
                ELSE l.state IN ('review', 'confirm')
                     OR (l.state = 'hand' AND l.reason = '{FL.R_RENAMED_OTHER_SKU}') END"""
REVIEW_SQL = f"""
    SELECT l.drive_folder_id, l.folder_path, l.folder_name, l.photos, l.state, l.rule, l.score::float AS score,
           l.reason,
           l.candidates::text AS candidates, l.version, l.decided_by, l.decided_at, l.updated_at,
           c.name AS country, s.country_iso2, s.label AS source, l.tour_id::text AS tour_id, rt.src_name AS tour_name,
           rt.duration AS tour_duration, count(*) OVER () AS total,
           EXISTS (SELECT 1 FROM gold_aa_internal.published_tours pt WHERE pt.tour_id = l.tour_id
                    AND {_tl.live_master_sql("pt")}) AS tour_published,
           (SELECT (array_agg(p.id::text ORDER BY p.file_name))[1:4] FROM shared.place_photo p
             WHERE p.drive_folder_id = l.drive_folder_id AND p.s3_key_small IS NOT NULL
               AND p.status NOT IN ('rejected', 'gone')) AS sample
      {_FROM}
      LEFT JOIN silver_aa_internal.raw_tours rt ON rt.tour_id = l.tour_id
      {_QUEUE}
     ORDER BY c.name, l.photos DESC, l.folder_path, l.drive_folder_id
     LIMIT $3 OFFSET $4"""
COUNTS_SQL = f"SELECT count(*) AS folders, coalesce(sum(l.photos), 0) AS photos {_FROM} {_QUEUE}"
# The run an administrator asked for; the automatic recheck after a place build (payload.trigger, AA-1428) is not one.
ACTIVE_JOB_SQL = """SELECT id::text AS id, status FROM shared.job WHERE kind = $1 AND status IN ('queued', 'running')
                       AND NOT payload ? 'trigger'
                     ORDER BY created_at DESC LIMIT 1"""


def _item(row) -> dict:
    d = dict(row)
    d.pop("total", None)
    d["candidates"] = json.loads(d["candidates"] or "[]")
    d["url"] = f"https://drive.google.com/drive/folders/{d['drive_folder_id']}"
    for k in ("decided_at", "updated_at"):
        d[k] = d[k].isoformat() if d.get(k) else None
    tour = {k: d.pop(f"tour_{k}") for k in ("id", "name", "duration", "published")}
    d["tour"] = tour if tour["id"] else None
    return d


# What each list of the review page holds (shared.photo_place_review.kind).
LABEL_KINDS = {"place": (PP.PLACE, PP.NO_PLACE), "country": (PP.WRONG_COUNTRY,)}


@router.get("/review", summary="Photo folders, places and wrong countries a person must look at")
async def review(request: Request, kind: Literal["folder", "place", "country"] = "folder",
                 country: Optional[str] = Query(None, max_length=80),
                 state: Optional[Literal["auto", "hand", "confirm", "review", "unlinked", "library"]] = None,
                 limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0)):
    """``state`` applies to folders only. ``counts``: the open items of each kind for the same country."""
    where = country or None
    async with request.app.state.pool.acquire() as conn:
        if kind == "folder":
            items, total = await _folders(conn, state, where, limit, offset)
        else:
            groups, total = await PD.label_groups(conn, LABEL_KINDS[kind], where, limit, offset)
            items = await photo_urls.with_samples(conn, groups)
        queue = await conn.fetchrow(COUNTS_SQL, None, where)
        counts = {"folder": {"items": queue["folders"], "photos": int(queue["photos"])},
                  **{k: await PD.counts(conn, kinds, where) for k, kinds in LABEL_KINDS.items()}}
    return {"kind": kind, "total": total, "items": items, "counts": counts}


async def _folders(conn, state: Optional[str], country: Optional[str], limit: int, offset: int) -> tuple[list, int]:
    rows = await conn.fetch(REVIEW_SQL, state, country, limit, offset)
    total = rows[0]["total"] if rows else (
        (await conn.fetchrow(COUNTS_SQL, state, country))["folders"] if offset else 0)
    return [_item(r) for r in await photo_urls.with_samples(conn, rows)], total


@router.get("/coverage", summary="Photo coverage per country (tour covers) and per Drive source")
async def coverage(request: Request, country: Optional[str] = Query(None, max_length=80)):
    async with request.app.state.pool.acquire() as conn:
        return await photo_coverage.report(conn, country or None)


class FolderDecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["link", "library", "no_tour", "reject_candidate", "reopen"]
    tour_id: Optional[str] = None    # link: the tour; reject_candidate: the tour that is wrong
    version: int                     # the row the person saw


def _row_out(row: dict) -> dict:
    keys = ("drive_folder_id", "folder_path", "folder_name", "photos", "state", "tour_id", "rule", "score", "reason",
            "candidates", "version")
    return {k: row[k] for k in keys}


@router.post("/folders/{drive_folder_id}/decision", summary="Decide which tour a photo folder belongs to")
async def decide(body: FolderDecisionRequest, request: Request,
                 drive_folder_id: str = Path(pattern="^[A-Za-z0-9_-]{10,200}$"),
                 x_admin_user_id: Optional[str] = Header(None)):
    actor = f"admin:{x_admin_user_id or 'unknown'}"[:64]
    tour_id = _uuid(body.tour_id, "tour_id")
    try:
        async with request.app.state.pool.acquire() as conn, conn.transaction():
            done = await FL.decide_folder(conn, drive_folder_id, body.action, actor=actor, tour_id=tour_id,
                                          version=body.version)
            await FL.audit_decision(conn, drive_folder_id, body.action, done, actor)
    except FL.LinkError as e:
        detail = {"message": e.detail, "folder": _row_out(e.row)} if e.row else e.detail
        raise HTTPException(status_code=e.status, detail=detail) from None
    logger.info("admin_photo_folder_decided", folder_id=drive_folder_id, action=body.action, tour_id=tour_id,
                photos_moved=done["photos_moved"], photos_kept=done["photos_kept"], actor=actor)
    return {"folder": _row_out(done["after"]), "photos_moved": done["photos_moved"],
            "photos_kept": done["photos_kept"]}


class PlaceDecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    country: str = Field(min_length=2, max_length=80)      # the country of the photo source, as the list names it
    kind: Literal["place", "no_place", "wrong_country"]
    label_key: str = Field(min_length=1, max_length=500)
    action: Literal["accept", "set", "dismiss", "reject"]
    destination_id: Optional[str] = None                   # set: the place; accept: the suggestion the person saw
    expected: int = Field(ge=1)                            # the photos the person saw


@router.post("/review/places/decision", summary="Answer which place (or country) the photos of one label show")
async def decide_place(body: PlaceDecisionRequest, request: Request, x_admin_user_id: Optional[str] = Header(None),
                       background: BackgroundTasks = None):
    actor = f"admin:{x_admin_user_id or 'unknown'}"[:64]
    country = countries.resolve(body.country)
    if country is None:
        raise HTTPException(status_code=422, detail="unknown country")
    answer = {"iso2": country.iso2, "kind": body.kind, "label_key": body.label_key, "action": body.action}

    async def decide() -> tuple[dict, list]:
        async with request.app.state.pool.acquire() as conn, conn.transaction():
            done = await PD.decide_label(conn, **answer, expected=body.expected, actor=actor,
                                         destination_id=_uuid(body.destination_id, "destination_id"))
            rejected = done.pop("rejected_ids", [])
            if done["place"]:
                from services.photos.sync import fill_destination_covers
                done["covers_set"] = await fill_destination_covers(conn)
            await PD.audit_label(conn, **answer, done=done, actor=actor)
        return done, rejected
    try:
        done, rejected = await again_after_deadlock(decide)
    except PD.DecisionError as e:
        raise HTTPException(status_code=e.status, detail=e.detail) from None
    if rejected and background is not None:   # AA-1480: after the commit and the answer; never fails the reject
        background.add_task(reject_tag.after_decision, request.app.state.pool, rejected)
    logger.info("admin_photo_place_decided", **answer, photos=done["photos"], left_tour=done["left_tour"], actor=actor)
    return done


class MatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dry_run: bool = True             # DRY RUN by default: the folders that would change, nothing written
    source_id: Optional[str] = None  # one Drive source (active or not)
    country: Optional[str] = None    # or one country; neither = every active source
    # places and flags need linked folders; recheck: the automatic places after the tours' places changed (AA-1428)
    parts: list[Literal["folders", "places", "flags", "recheck"]] = ["folders"]


@router.post("/match", summary="Enqueue a photo_match job (folders to tours, photos to places, wrong countries)")
async def match(body: MatchRequest, request: Request, x_admin_user_id: Optional[str] = Header(None)):
    """DRY RUN unless dry_run is false (services/jobs/photo_match_job.py). One queued or running job at a time: a second
    call returns that job."""
    from services.jobs.photo_match_job import KIND
    from shared.jobs.registry import enqueue

    payload = {"dry_run": body.dry_run, "source_id": _uuid(body.source_id, "source_id"),
               "country": body.country or None, "parts": body.parts}
    # The check and the insert hold one transaction-scoped advisory lock, so two calls at once queue one job.
    async with request.app.state.pool.acquire() as conn, conn.transaction():
        await conn.execute("SELECT pg_advisory_xact_lock(hashtext($1))", KIND)
        active = await conn.fetchrow(ACTIVE_JOB_SQL, KIND)
        if active:
            return {"job_id": active["id"], "created": False, "status": active["status"]}
        job_id, created = await enqueue(conn, KIND, payload, created_by=f"admin:{x_admin_user_id or 'unknown'}")
    return {"job_id": job_id, "created": created, "status": "queued", "dry_run": body.dry_run}
