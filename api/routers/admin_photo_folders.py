"""AA-1414 (CIS 548) — which tour each Drive photo folder belongs to (shared.photo_folder_link).

Admin (`/admin/photos`, behind the admin BFF; split from admin_photos.py, same prefix and guards):
  - GET  /review?kind=folder                     — the folders a person must look at: candidates without a link
                                                   (``review``), an existing link the matcher would not make itself
                                                   (``confirm``) and a hand-linked folder renamed to another tour's SKU,
                                                   most photos first, each with its candidates and four sample photos.
                                                   ``state=`` lists the folders of one state instead.
  - POST /folders/{drive_folder_id}/decision     — {action, tour_id, version}: link (any active tour, any country),
                                                   library (a folder of places), no_tour, reject_candidate (never offer
                                                   this tour again) or reopen (back to the matcher). The link and the
                                                   folder's photos change together, one audit row; 409 when the folder
                                                   changed since it was read. Later photos follow the folder.
  - POST /match                                  — enqueue a `photo_match` job (DRY RUN by default).
A decision needs photos.write, the job photos.bulk (api/core/staff_authz.py); the list is a read.
"""
from __future__ import annotations

import json
from typing import Literal, Optional

import structlog
from fastapi import APIRouter, Depends, Header, HTTPException, Path, Query, Request
from pydantic import BaseModel, ConfigDict

from api.core.staff_authz import staff_policy
from api.routers.admin import verify_admin_secret
from api.routers.admin_photos import _url, _uuid
from services.photos import folder_links as FL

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
           c.name AS country, s.label AS source, l.tour_id::text AS tour_id, rt.src_name AS tour_name,
           rt.duration AS tour_duration, count(*) OVER () AS total,
           (SELECT (array_agg(p.id::text ORDER BY p.file_name))[1:4] FROM shared.place_photo p
             WHERE p.drive_folder_id = l.drive_folder_id AND p.s3_key_small IS NOT NULL
               AND p.status NOT IN ('rejected', 'gone')) AS sample
      {_FROM}
      LEFT JOIN silver_aa_internal.raw_tours rt ON rt.tour_id = l.tour_id
      {_QUEUE}
     ORDER BY c.name, l.photos DESC, l.folder_path, l.drive_folder_id
     LIMIT $3 OFFSET $4"""
COUNTS_SQL = f"SELECT count(*) AS folders, coalesce(sum(l.photos), 0) AS photos {_FROM} {_QUEUE}"
ACTIVE_JOB_SQL = """SELECT id::text AS id, status FROM shared.job WHERE kind = $1 AND status IN ('queued', 'running')
                     ORDER BY created_at DESC LIMIT 1"""


def _item(row) -> dict:
    d = dict(row)
    d.pop("total", None)
    d["candidates"] = json.loads(d["candidates"] or "[]")
    d["sample"] = [_url(i) for i in (d["sample"] or [])]
    d["url"] = f"https://drive.google.com/drive/folders/{d['drive_folder_id']}"
    for k in ("decided_at", "updated_at"):
        d[k] = d[k].isoformat() if d.get(k) else None
    tour = {k: d.pop(f"tour_{k}") for k in ("id", "name", "duration")}
    d["tour"] = tour if tour["id"] else None
    return d


@router.get("/review", summary="Photo folders a person must look at, with candidate tours")
async def review(request: Request, kind: Literal["folder"] = "folder",
                 country: Optional[str] = Query(None, max_length=80),
                 state: Optional[Literal["auto", "hand", "confirm", "review", "unlinked", "library"]] = None,
                 limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0)):
    async with request.app.state.pool.acquire() as conn:
        rows = await conn.fetch(REVIEW_SQL, state, country or None, limit, offset)
        queue = await conn.fetchrow(COUNTS_SQL, None, country or None)
        total = rows[0]["total"] if rows else (
            (await conn.fetchrow(COUNTS_SQL, state, country or None))["folders"] if offset else 0)
    return {"kind": kind, "total": total, "items": [_item(r) for r in rows],
            "counts": {"folder": {"items": queue["folders"], "photos": int(queue["photos"])}}}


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


class MatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dry_run: bool = True             # DRY RUN by default: the folders that would change, nothing written
    source_id: Optional[str] = None  # one Drive source (active or not)
    country: Optional[str] = None    # or one country; neither = every active source
    parts: list[Literal["folders"]] = ["folders"]


@router.post("/match", summary="Enqueue a photo_match job (photo folders to tours)")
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
