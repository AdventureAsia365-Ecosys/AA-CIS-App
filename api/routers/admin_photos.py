"""AA-708 — Photos: AA marketing photos synced from the CON board's Google Drive folders.

Admin (`/admin/photos`, behind the admin BFF):
  - GET  /summary                 — per country: photos, matched to a tour / destination, unmatched,
                                     rejected, errors; destinations with a cover; the last sync job.
  - GET  ""                       — photos, filter by country / status / Drive folder.
  - GET  /folders?country=        — Drive folders with photo / unmatched counts and matched tour.
  - GET  /tour-coverage           — photos per active tour; AA-1254 ``?cover=missing``: the live tours without a
                                     cover (the Today tile's list, same set as its count).
  - GET  /destinations?country=&q= — places for the pickers: of a country, or (AA-1414) searched by name in every one.
  - GET  /tours?country=&q=       — active tours for the pickers, with country and length: same two ways.
  - POST /sync                    — enqueue a `photo_sync` job (admin secret).
  - POST /sync/schedule           — AA-844, the daily schedule (ops-probe Lambda, machine caller):
                                     one incremental photo_sync job per country, idempotent per day.
  - POST /destination-match       — AA-671 S257: enqueue a `photo_destination_match` job (DRY RUN by default).
  - POST /{photo_id}/assign       — set tour / destination by hand, or reject (admin secret).
  - GET  /tours/{tour_id}/cover   — AA-1435: the tour's matched photos, its chosen cover, the cover shown now.
  - POST /tours/{tour_id}/cover   — AA-1435: {photo_id | null, expected_photo_id?}: choose the cover (null: the
                                     automatic one again); undo = the previous id with the expected one.
  - GET  /sku-report?country=     — AA-1367: Drive folders matched by tour SKU / by name only / by hand / not at all,
                                     active tours without a SKU, SKUs two tours share (the rename report).
  - GET  /import/template?country= — AA-1367: the photo import sheet (.xlsx, base64) of one country, prefilled.
  - POST /import                  — AA-1367: {file_base64, dry_run: true}: check the sheet (DRY RUN, 0 writes) or
                                     apply it (refused while a row has an error; idempotent).
  - POST /sku-backfill            — AA-1427: {rows: [{country, tour_name, sku, status}], dry_run: true}: set the SKU
                                     of existing tours from a reviewed mapping (only Match rows; DRY RUN by default;
                                     never overwrites a different SKU; one audit row per tour written).
  - /review, /folders/…/decision, /review/places/decision, /match — AA-1414 (CIS 548): which tour each Drive folder
                                     belongs to and which place a photo shows, in api/routers/admin_photo_folders.py.
  - /sources …                    — AA-1413 (CIS 541): the Drive source registry, in api/routers/admin_photo_sources.py.

Public (`/content/photos/{photo_id}?size=large|medium|small|original`): the stable path the catalog views,
the TripPlanner (`cover_image_url`, `og:image`) and the Booking admin use (API Gateway `/content/*`
has no auth). AA-844: it answers a 302 to the photos CDN (`https://img.lumiguides.it.com/<slug>/<file>
?v=<sha256[:12]>`, CloudFront in front of the bucket's photos/ prefix), cacheable for a day; with
PHOTO_CDN_BASE=off it falls back to a 1-hour presigned S3 URL (cacheable 50 min). A rejected photo is
404 here, but a CDN URL handed out before the reject keeps working (the object stays in S3).
AA-995: `medium` is the 960 w file (phone heroes); a photo stored before it exists falls back to the large file until
photo_medium_backfill has rendered it (sync.SIZE_FALLBACK).
"""
from __future__ import annotations

import asyncio
import base64
import uuid
from datetime import datetime, timezone
from typing import Literal, Optional

import asyncpg
import boto3
import structlog
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from api.core.staff_authz import staff_policy
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, ConfigDict, Field

from api.routers.admin import verify_admin_secret
from services.photos.folder_links import open_flag
from services.places.names import name_norm
from services.places.store import MASTER_TENANT_ID
from shared import tour_liveness as _tl

logger = structlog.get_logger()

# S241 (GĐ −1): every route of this router needs the admin secret. Router-level so a new GET can not
# ship open again (the reads here were public until S241). The inline verify_admin_secret() calls in
# the write routes are kept as-is (same check, run twice).
# AA-882 (GĐ3): staff_policy narrows every route listed in api/core/staff_authz.py POLICY by role.
router = APIRouter(prefix="/admin/photos", tags=["admin-photos"],
                   dependencies=[Depends(verify_admin_secret), Depends(staff_policy)])
public_router = APIRouter(prefix="/content/photos", tags=["photos"])

STATUSES = ("matched", "unmatched", "rejected", "error", "gone")   # gone: AA-1413 (CIS 541), no longer in Drive
_s3 = None


def _client():
    global _s3
    if _s3 is None:
        _s3 = boto3.client("s3")
    return _s3


def _uuid(value: Optional[str], field: str) -> Optional[str]:
    if value in (None, ""):
        return None
    try:
        return str(uuid.UUID(str(value)))
    except ValueError:
        raise HTTPException(status_code=422, detail=f"{field} is not a UUID")


def _photo(row) -> dict:
    d = dict(row)
    if d.get("error"):   # rows written before the key moved to a header carried `?key=...`
        import re
        d["error"] = re.sub(r"key=[^&\s'\"]+", "key=***", d["error"])
    for k in ("id", "tour_id", "destination_id"):
        d[k] = str(d[k]) if d.get(k) else None
    for k in ("synced_at", "drive_modified_at", "updated_at"):
        if d.get(k):
            d[k] = d[k].isoformat()
    from services.photos.sync import public_base
    base = f"{public_base()}/content/photos/{d['id']}"
    d["url_small"] = f"{base}?size=small" if d.get("has_file") else None
    d["url_large"] = f"{base}?size=large" if d.get("has_file") else None
    return d


# AA-1127 (C1): the tours a photo coverage figure counts, one per served raw tour (shared/tour_liveness: live Master
# Content of the master tenant $1 + live source), with its country. Base and covered both read it.
SERVED_TOURS_SQL = (
    "SELECT DISTINCT rt.tour_id, rt.country FROM gold_aa_internal.published_tours pt "
    "JOIN silver_aa_internal.raw_tours rt ON rt.tour_id = pt.tour_id AND " + _tl.live_source_sql("rt") + " "
    "WHERE pt.tenant_id = $1::uuid AND " + _tl.live_master_sql("pt"))


# AA-1345: the served tours that have the cover travellers see, counted once each across every country folder. "Has a
# cover" = a position 1 row in shared.v_tour_photos, the row catalog.v_tour.cover_photo_path serves to TripPlanner: a
# matched photo with its rendition (s3_key_large), and for a hand-made tour the cover staff picked (CIS 505), which is
# usually not linked by tour_id. The Overview KPI "Tours with photos" and the My work tile "Live tours without a cover
# photo" both read it (cover_coverage), so the tile's number equals the page's.
HAS_COVER_SQL = "EXISTS (SELECT 1 FROM shared.v_tour_photos v WHERE v.tour_id = s.tour_id AND v.position = 1)"
COVER_COVERAGE_SQL = (
    "WITH served AS (" + SERVED_TOURS_SQL + ") "
    "SELECT count(*) AS live, count(*) FILTER (WHERE " + HAS_COVER_SQL + ") AS covered FROM served s")

# AA-1254 (S309 UAT D1): the list the cover tile opens (Tours tab, ?cover=missing): the served tours WITHOUT that
# cover, from the same served set and the same cover test as COVER_COVERAGE_SQL, so the list's total is the tile's
# count ($1 master tenant, $2 country or NULL). The photo columns are the Tours tab's (matched photos with a small
# file); a tour may have such photos and still no cover (no large rendition yet), which the row then shows.
TOURS_WITHOUT_COVER_SQL = (
    "WITH served AS (" + SERVED_TOURS_SQL + ") "
    "SELECT rt.tour_id::text AS tour_id, rt.src_name, rt.country, rt.duration, TRUE AS published, "
    "count(p.id) AS photos, (array_agg(p.id::text ORDER BY (p.match_source = 'manual') DESC, p.file_name) "
    "FILTER (WHERE p.id IS NOT NULL))[1:4] AS sample "
    "FROM served s JOIN silver_aa_internal.raw_tours rt ON rt.tour_id = s.tour_id "
    "LEFT JOIN shared.place_photo p ON p.tour_id = rt.tour_id AND p.status = 'matched' AND p.s3_key_small IS NOT NULL "
    "WHERE NOT " + HAS_COVER_SQL + " AND ($2::text IS NULL OR s.country = $2) "
    "GROUP BY rt.tour_id, rt.src_name, rt.country, rt.duration "
    "ORDER BY rt.country, count(p.id), rt.src_name")


async def cover_coverage(conn) -> dict:
    """Served (live) tours and how many show travellers a cover photo: {"live": n, "covered": n}."""
    row = await conn.fetchrow(COVER_COVERAGE_SQL, MASTER_TENANT_ID)
    return {"live": int(row["live"] or 0), "covered": int(row["covered"] or 0)}


async def tours_without_cover_summary(conn) -> dict:
    """The My work tile (AA-1345): live tours without a cover photo, out of every live tour. No age: a missing photo is
    backlog, not an item that entered a queue."""
    got = await cover_coverage(conn)
    return {"count": got["live"] - got["covered"], "oldest_at": None, "total": got["live"]}


@router.get("/summary", summary="Photo coverage per country + last sync")
async def summary(request: Request):
    pool = request.app.state.pool
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            "WITH served AS (" + SERVED_TOURS_SQL + ")"
            """
            SELECT country, count(*) AS photos,
                   count(*) FILTER (WHERE tour_id IS NOT NULL AND status = 'matched') AS with_tour,
                   count(*) FILTER (WHERE destination_id IS NOT NULL AND status = 'matched') AS with_destination,
                   count(*) FILTER (WHERE status = 'unmatched') AS unmatched,
                   count(*) FILTER (WHERE status = 'rejected') AS rejected,
                   count(*) FILTER (WHERE status = 'error') AS errors,
                   count(*) FILTER (WHERE status = 'gone') AS gone,
                   count(DISTINCT tour_folder) AS tour_folders,
                   count(DISTINCT tour_id) FILTER (WHERE status = 'matched' AND tour_id IN (SELECT tour_id FROM served))
                       AS tours_covered,
                   count(*) FILTER (WHERE s3_key_small IS NOT NULL) AS with_file,
                   count(*) FILTER (WHERE s3_key_medium IS NOT NULL) AS with_medium,
                   coalesce(sum(bytes) FILTER (WHERE s3_key_small IS NOT NULL), 0) AS source_bytes,
                   count(*) FILTER (WHERE match_source = 'manual') AS manual,
                   max(synced_at) AS last_synced
              FROM shared.place_photo GROUP BY country ORDER BY country""", MASTER_TENANT_ID)
        covers = {r["country"]: (r["n"], r["with_cover"]) for r in await conn.fetch(
            """SELECT country, count(*) AS n, count(cover_image_url) AS with_cover
                 FROM shared.destinations GROUP BY country""")}
        # AA-1127 (C1, S283 UI audit): the base is the served tours (live Master Content + live source, the rule
        # Places and TripPlanner use), not every active raw row (917 against Places' 844); covered counts the same set
        tours = {r["country"]: r["n"] for r in await conn.fetch(
            "SELECT country, count(*) AS n FROM (" + SERVED_TOURS_SQL + ") s GROUP BY country", MASTER_TENANT_ID)}
        job = await conn.fetchrow(
            """SELECT id, status, created_at, finished_at, result, error FROM shared.job
                WHERE kind = 'photo_sync' ORDER BY created_at DESC LIMIT 1""")
        from services.jobs.photo_sync_job import last_scheduled
        scheduled = await last_scheduled(conn)
        coverage = await cover_coverage(conn)
        # AA-1413: the active Drive sources per country (the registry replaced the hard-coded folder list)
        sources = {r["country"]: r["n"] for r in await conn.fetch(
            """SELECT c.name AS country, count(*) AS n FROM shared.drive_source s
                 JOIN shared.countries c ON c.iso2 = s.country_iso2 WHERE s.active GROUP BY c.name""")}
    # S207 redesign: every country with active tours is listed, with or without photos yet.
    by_country = {r["country"]: dict(r) for r in rows}
    empty = {"photos": 0, "with_tour": 0, "with_destination": 0, "unmatched": 0, "rejected": 0, "errors": 0, "gone": 0,
             "tour_folders": 0, "tours_covered": 0, "with_file": 0, "with_medium": 0, "source_bytes": 0, "manual": 0,
             "last_synced": None}
    countries = []
    for c in sorted(set(by_country) | set(tours) | set(sources)):
        d = by_country.get(c) or {"country": c, **empty}
        d["last_synced"] = d["last_synced"].isoformat() if d["last_synced"] else None
        d["source_bytes"] = int(d["source_bytes"] or 0)
        d["destinations"], d["destinations_with_cover"] = covers.get(c, (0, 0))
        d["active_tours"] = tours.get(c, 0)
        d["drive_sources"] = sources.get(c, 0)
        d["has_drive_folder"] = d["drive_sources"] > 0
        countries.append(d)
    keys = ("photos", "with_file", "with_medium", "with_tour", "unmatched", "rejected", "errors", "gone",
            "tours_covered", "active_tours", "source_bytes", "destinations", "destinations_with_cover", "manual",
            "tour_folders")
    totals = {k: sum(int(d[k] or 0) for d in countries) for k in keys}
    # AA-1345: the totals count the cover travellers see (cover_coverage, the My work tile's number): a tour with
    # photos in two country folders counts once, a hand-made tour's picked cover counts, a photo with no rendition not
    totals["tours_covered"], totals["active_tours"] = coverage["covered"], coverage["live"]
    last_job = None
    if job:
        last_job = {"id": str(job["id"]), "status": job["status"], "error": job["error"],
                    "created_at": job["created_at"].isoformat() if job["created_at"] else None,
                    "finished_at": job["finished_at"].isoformat() if job["finished_at"] else None,
                    "result": job["result"]}
    return {"countries": countries, "totals": totals, "last_job": last_job, "last_scheduled": scheduled}


@router.get("", summary="List synced photos")
async def list_photos(request: Request, country: Optional[str] = None, status: Optional[str] = None,
                      folder_path: Optional[str] = None, limit: int = Query(120, ge=1, le=500),
                      offset: int = Query(0, ge=0)):
    if status and status not in STATUSES:
        raise HTTPException(status_code=422, detail=f"status must be one of {STATUSES}")
    pool = request.app.state.pool
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT p.id, p.country, p.folder_path, p.tour_folder, p.file_name, p.place_label, p.tour_id,
                   rt.src_name AS tour_name, p.destination_id, d.name AS destination_name, p.match_source,
                   p.status, p.width, p.height, p.bytes, p.error, p.synced_at, p.drive_file_id,
                   p.tour_match_rule, p.photo_kind,
                   (p.s3_key_small IS NOT NULL) AS has_file, count(*) OVER () AS total
              FROM shared.place_photo p
              LEFT JOIN silver_aa_internal.raw_tours rt ON rt.tour_id = p.tour_id
              LEFT JOIN shared.destinations d ON d.id = p.destination_id
             WHERE ($1::text IS NULL OR p.country = $1) AND ($2::text IS NULL OR p.status = $2)
               AND ($3::text IS NULL OR p.folder_path = $3)
             ORDER BY p.country, p.tour_folder NULLS FIRST, p.file_name
             LIMIT $4 OFFSET $5""", country, status, folder_path, limit, offset)
    total = rows[0]["total"] if rows else 0
    return {"total": total, "photos": [_photo(r) for r in rows]}


def _url(photo_id, size: str = "small") -> str:
    from services.photos.sync import public_base
    return f"{public_base()}/content/photos/{photo_id}?size={size}"


@router.get("/folders", summary="Drive folders with their match and sample photos")
async def folders(request: Request, country: Optional[str] = None):
    rows = await request.app.state.pool.fetch(
        """SELECT p.country, p.folder_path, max(p.tour_folder) AS tour_folder, count(*) AS photos,
                  count(*) FILTER (WHERE p.status = 'unmatched') AS unmatched,
                  count(*) FILTER (WHERE p.status = 'error') AS errors,
                  count(*) FILTER (WHERE p.status = 'matched') AS matched,
                  min(rt.src_name) FILTER (WHERE p.tour_id IS NOT NULL) AS tour_name,
                  min(p.tour_id::text) FILTER (WHERE p.tour_id IS NOT NULL) AS tour_id,
                  count(DISTINCT p.tour_id) AS tours,
                  bool_or(p.match_source = 'manual') AS manual,
                  CASE WHEN bool_or(p.tour_match_rule = 'sku') THEN 'sku'
                       WHEN bool_or(p.tour_match_rule = 'name') THEN 'name' END AS match_rule,
                  (array_agg(p.id::text ORDER BY p.file_name) FILTER (WHERE p.s3_key_small IS NOT NULL))[1:4] AS sample
             FROM shared.place_photo p
             LEFT JOIN silver_aa_internal.raw_tours rt ON rt.tour_id = p.tour_id
            WHERE ($1::text IS NULL OR p.country = $1)
            GROUP BY p.country, p.folder_path ORDER BY p.country, unmatched DESC, p.folder_path""", country)
    out = []
    for r in rows:
        d = dict(r)
        d["sample"] = [_url(i) for i in (d["sample"] or [])]
        out.append(d)
    return {"folders": out}


@router.get("/tour-coverage", summary="Photos per active tour (gaps first)")
async def tour_coverage(request: Request, country: Optional[str] = None, only_missing: bool = False,
                        cover: Optional[Literal["missing"]] = None):
    """Photos per active tour. AA-1254 (S309 UAT D1): ``cover=missing`` lists instead the live tours without the
    cover travellers see, the set the Today tile "Live tours without a cover photo" counts (``only_missing`` does not
    apply then: the list's total is the tile's number)."""
    if cover == "missing":
        rows = await request.app.state.pool.fetch(TOURS_WITHOUT_COVER_SQL, MASTER_TENANT_ID, country or None)
        out = [{**dict(r), "sample": [_url(i) for i in (r["sample"] or [])]} for r in rows]
        return {"tours": out, "with_photos": sum(1 for d in out if d["photos"]), "total": len(out), "cover": "missing"}
    rows = await request.app.state.pool.fetch(
        """SELECT rt.tour_id::text AS tour_id, rt.src_name, rt.country, rt.duration,
                  EXISTS (SELECT 1 FROM gold_aa_internal.published_tours pt WHERE pt.tour_id = rt.tour_id) AS published,
                  count(p.id) AS photos,
                  (array_agg(p.id::text ORDER BY (p.match_source = 'manual') DESC, p.file_name)
                     FILTER (WHERE p.id IS NOT NULL))[1:4] AS sample
             FROM silver_aa_internal.raw_tours rt
             LEFT JOIN shared.place_photo p
                    ON p.tour_id = rt.tour_id AND p.status = 'matched' AND p.s3_key_small IS NOT NULL
            WHERE rt.source_status = 'active' AND rt.deleted_at IS NULL
              AND ($1::text IS NULL OR rt.country = $1)
            GROUP BY rt.tour_id, rt.src_name, rt.country, rt.duration
           HAVING NOT $2 OR count(p.id) = 0
            ORDER BY rt.country, count(p.id), rt.src_name""", country, only_missing)
    out = []
    for r in rows:
        d = dict(r)
        d["sample"] = [_url(i) for i in (d["sample"] or [])]
        out.append(d)
    return {"tours": out, "with_photos": sum(1 for d in out if d["photos"]), "total": len(out)}


PICKER_LIMIT = 50   # technical-constant: the rows a picker shows for a search; the person types more letters
# $1 the country's name (NULL: every country), $2 the words searched (NULL: all of the country), $3 the limit or NULL.
PICK_PLACES_SQL = """
    SELECT d.id::text AS id, d.name, d.country, d.country_iso2 FROM shared.destinations d
     WHERE d.duplicate_of IS NULL AND ($1::text IS NULL OR d.country = $1)
       AND ($2::text IS NULL OR d.name_norm LIKE '%' || $2 || '%' OR lower(d.name) LIKE '%' || $2 || '%')
     ORDER BY (d.name_norm = $2) DESC NULLS LAST, starts_with(d.name_norm, $2) DESC NULLS LAST, d.name LIMIT $3"""
PICK_TOURS_SQL = """
    SELECT rt.tour_id::text AS id, rt.src_name AS name, rt.country, rt.duration, rt.provider AS supplier
      FROM silver_aa_internal.raw_tours rt
     WHERE rt.source_status = 'active' AND rt.deleted_at IS NULL AND ($1::text IS NULL OR rt.country = $1)
       AND ($2::text[] IS NULL OR NOT EXISTS (
             SELECT 1 FROM unnest($2::text[]) AS w(word)
              WHERE strpos(lower(concat_ws(' ', rt.src_name, rt.duration, rt.sku)), w.word) = 0))
     ORDER BY rt.src_name, rt.country, rt.tour_id LIMIT $3"""


def _picker_scope(country: Optional[str], q: Optional[str]) -> tuple[Optional[str], str]:
    words = " ".join((q or "").lower().split())
    if not country and len(words) < 2:
        raise HTTPException(status_code=422, detail="give a country, or at least 2 letters to search every country")
    return country or None, words


@router.get("/destinations", summary="Places of a country, or searched by name in every country (picker)")
async def destinations(request: Request, country: Optional[str] = Query(None, max_length=80),
                       q: Optional[str] = Query(None, max_length=80)):
    where, words = _picker_scope(country, q)
    rows = await request.app.state.pool.fetch(PICK_PLACES_SQL, where, name_norm(words) or None,
                                              PICKER_LIMIT if words else None)
    return {"destinations": [dict(r) for r in rows]}


@router.get("/tours", summary="Active tours of a country, or searched by name in every country (picker)")
async def tours(request: Request, country: Optional[str] = Query(None, max_length=80),
                q: Optional[str] = Query(None, max_length=80)):
    """``q``: every word must be in the tour's name, length or SKU."""
    where, words = _picker_scope(country, q)
    rows = await request.app.state.pool.fetch(PICK_TOURS_SQL, where, words.split() or None,
                                              PICKER_LIMIT if words else None)
    return {"tours": [dict(r) for r in rows]}


class SyncRequest(BaseModel):
    countries: Optional[list[str]] = None   # the active sources of these countries; None = every active source
    source_ids: Optional[list[str]] = None  # AA-1413: these sources (active or not); wins over countries
    limit: Optional[int] = None             # images per source (trial runs; never marks a file gone)
    dry_run: bool = False
    match_destinations: bool = False        # True: also re-match the automatic rows that have a destination


@router.post("/sync", summary="Enqueue photo_sync jobs (one per Drive source)")
async def sync(body: SyncRequest, request: Request, x_admin_secret: str = Header(None),
               x_admin_user_id: Optional[str] = Header(None)):
    verify_admin_secret(x_admin_secret)
    from services.photos.sources import enqueue_source_sync
    pool = request.app.state.pool
    if body.source_ids:
        ids = [_uuid(i, "source_ids") for i in body.source_ids]
        rows = await pool.fetch("""SELECT s.id::text AS id, s.label, c.name AS country FROM shared.drive_source s
                                     JOIN shared.countries c ON c.iso2 = s.country_iso2
                                    WHERE s.id = ANY($1::uuid[]) ORDER BY c.name, s.label""", ids)
    else:
        rows = await pool.fetch("""SELECT s.id::text AS id, s.label, c.name AS country FROM shared.drive_source s
                                     JOIN shared.countries c ON c.iso2 = s.country_iso2
                                    WHERE s.active AND ($1::text[] IS NULL OR c.name = ANY($1::text[]))
                                    ORDER BY c.name, s.label""", body.countries or None)
    if not rows:
        raise HTTPException(status_code=422, detail="no Drive source for those countries: add one in Photos > Sources")
    payload = {"limit": body.limit, "dry_run": body.dry_run, "match_destinations": body.match_destinations}
    jobs = []
    for r in rows:
        job_id, created = await enqueue_source_sync(pool, r["id"], payload, x_admin_user_id)
        jobs.append({"source_id": r["id"], "label": r["label"], "country": r["country"], "job_id": job_id,
                     "created": created})
    return {"job_id": jobs[0]["job_id"], "created": any(j["created"] for j in jobs), "jobs": jobs,
            "folders": sorted({r["country"] for r in rows})}


@router.post("/sync/schedule", summary="Daily: enqueue one photo_sync job per country (scheduler)")
async def sync_schedule(request: Request, x_admin_secret: str = Header(None)):
    """Driven once a day by the ops-probe Lambda (AA-CIS-Infra lambda_src/dfs_balance_check, schedule
    photo_sync_daily, 21:00 UTC). Incremental: unchanged Drive files are not downloaded again."""
    verify_admin_secret(x_admin_secret)
    from datetime import datetime, timezone
    from services.jobs import photo_sync_job
    day = datetime.now(timezone.utc).date().isoformat()
    out = await photo_sync_job.enqueue_scheduled(request.app.state.pool, day=day)
    logger.info("admin_photo_sync_scheduled", day=day, enqueued=len(out["enqueued"]),
                created=sum(1 for e in out["enqueued"] if e["created"]), skipped=out["skipped"])
    return {"day": day, **out}


class MediumBackfillRequest(BaseModel):
    limit: Optional[int] = None     # rows this run (default 1500, max 5000); a new run resumes with the rest
    country: Optional[str] = None   # one country; None = all
    dry_run: bool = False           # count the photos still missing the 960 w file, write nothing


@router.post("/medium-backfill", summary="Enqueue a photo_medium_backfill job (960 w renditions)")
async def medium_backfill(body: MediumBackfillRequest, request: Request, x_admin_secret: str = Header(None),
                          x_admin_user_id: Optional[str] = Header(None)):
    """AA-995: renders the 960 w WebP of the photos stored before it existed, from the files already in S3 (no Drive
    download, no model call). One queued or running backfill at a time: a second call returns that job."""
    verify_admin_secret(x_admin_secret)
    from services.jobs.photo_medium_backfill_job import KIND, MAX_LIMIT
    from shared.jobs.registry import enqueue
    if body.limit is not None and not 1 <= body.limit <= MAX_LIMIT:
        raise HTTPException(status_code=422, detail=f"limit must be from 1 to {MAX_LIMIT}")
    pool = request.app.state.pool
    active = await pool.fetchrow(
        "SELECT id::text AS id, status FROM shared.job WHERE kind = $1 AND status IN ('queued', 'running') "
        "ORDER BY created_at DESC LIMIT 1", KIND)
    if active:
        return {"job_id": active["id"], "created": False, "status": active["status"]}
    payload = {"dry_run": body.dry_run, "country": body.country}
    if body.limit is not None:
        payload["limit"] = body.limit
    job_id, created = await enqueue(pool, KIND, payload, created_by=f"admin:{x_admin_user_id or 'unknown'}")
    return {"job_id": job_id, "created": created, "status": "queued"}


class DestinationMatchRequest(BaseModel):
    dry_run: bool = True            # DRY RUN by default: counts and samples only; false writes destination_id
    country: Optional[str] = None   # one country; None = all
    limit: Optional[int] = None     # rows this run (default and max 5000)
    fill_covers: bool = False       # apply only: also fill empty / job-set shared.destinations covers (TripPlanner)
    version: Literal[1, 2] = 1      # matcher version; 2 adds the same-spot tie-break and nearby_exact (S258)


@router.post("/destination-match", summary="Enqueue a photo_destination_match job (photo -> place of its tour)")
async def destination_match(body: DestinationMatchRequest, request: Request, x_admin_secret: str = Header(None),
                            x_admin_user_id: Optional[str] = Header(None)):
    """AA-671 S257: gives every tour-matched photo without a destination the place of its own tour that its label
    names, when exactly one matches (services/jobs/photo_destination_match_job.py). DRY RUN unless dry_run is false.
    One queued or running job at a time: a second call returns that job."""
    verify_admin_secret(x_admin_secret)
    from services.jobs.photo_destination_match_job import KIND, MAX_LIMIT
    from shared.jobs.registry import enqueue
    if body.limit is not None and not 1 <= body.limit <= MAX_LIMIT:
        raise HTTPException(status_code=422, detail=f"limit must be from 1 to {MAX_LIMIT}")
    payload: dict = {"dry_run": body.dry_run, "country": body.country, "fill_covers": body.fill_covers}
    if body.limit is not None:
        payload["limit"] = body.limit
    if body.version != 1:
        payload["version"] = body.version
    # The check and the insert hold one transaction-scoped advisory lock, so two calls at once queue one job.
    async with request.app.state.pool.acquire() as conn:
        async with conn.transaction():
            await conn.execute("SELECT pg_advisory_xact_lock(hashtext($1))", KIND)
            active = await conn.fetchrow(
                "SELECT id::text AS id, status FROM shared.job WHERE kind = $1 AND status IN ('queued', 'running') "
                "ORDER BY created_at DESC LIMIT 1", KIND)
            if active:
                return {"job_id": active["id"], "created": False, "status": active["status"]}
            job_id, created = await enqueue(conn, KIND, payload,
                                            created_by=f"admin:{x_admin_user_id or 'unknown'}")
    return {"job_id": job_id, "created": created, "status": "queued", "dry_run": body.dry_run}


# A folder without a link row yet (AA-1414 _assign_folder): every photo of the folder, by its path. A photo flagged as
# another country's stays hidden.
FOLDER_ASSIGN_SQL = f"""
    UPDATE shared.place_photo
       SET tour_id = $3::uuid, status = CASE WHEN {open_flag("place_photo")} THEN 'unmatched' ELSE 'matched' END,
           match_source = 'manual', updated_at = now(),
           tour_match_rule = NULL,
           photo_kind = CASE WHEN tour_id IS DISTINCT FROM $3::uuid AND photo_kind IN ('tour_cover', 'body')
                             THEN NULL ELSE photo_kind END,
           sort_order = CASE WHEN tour_id IS DISTINCT FROM $3::uuid AND photo_kind IN ('tour_cover', 'body')
                             THEN NULL ELSE sort_order END,
           destination_id = CASE WHEN tour_id IS DISTINCT FROM $3::uuid
                                      AND destination_match_source IS DISTINCT FROM 'manual'
                                 THEN NULL ELSE destination_id END,
           destination_match_source = CASE WHEN tour_id IS DISTINCT FROM $3::uuid
                                                AND destination_match_source IS DISTINCT FROM 'manual'
                                           THEN NULL ELSE destination_match_source END
     WHERE country = $1 AND folder_path = $2 AND status <> 'rejected' AND status <> 'gone' AND id <> $4::uuid
"""


# AA-1367 (CIS 528): a tour set by hand has no automatic rule. A sheet fact bound to the tour (tour cover, in-article
# photo and its order) is cleared when the tour changes, and a cover role (tour or country) when the photo is rejected
# or brought back from a rejection, so the one-cover-per-tour / per-country indexes can never refuse an assignment.
# sort_order is cleared exactly when photo_kind is (the same rule as FOLDER_ASSIGN_SQL and the sync's UPSERT_SQL).
ASSIGN_SQL = """
    UPDATE shared.place_photo
       SET tour_id = $2::uuid, destination_id = $3::uuid, status = $4,
           destination_match_source = CASE WHEN $3::uuid IS NULL THEN NULL ELSE 'manual' END,
           match_source = 'manual', tour_match_rule = NULL, updated_at = now(),
           photo_kind = CASE WHEN photo_kind IN ('tour_cover', 'country_cover')
                                  AND (status = 'rejected' OR $4 = 'rejected') THEN NULL
                             WHEN photo_kind IN ('tour_cover', 'body') AND tour_id IS DISTINCT FROM $2::uuid THEN NULL
                             ELSE photo_kind END,
           sort_order = CASE WHEN photo_kind IN ('tour_cover', 'country_cover')
                                  AND (status = 'rejected' OR $4 = 'rejected') THEN NULL
                             WHEN photo_kind IN ('tour_cover', 'body') AND tour_id IS DISTINCT FROM $2::uuid THEN NULL
                             ELSE sort_order END
     WHERE id = $1::uuid
"""


class AssignRequest(BaseModel):
    tour_id: Optional[str] = None
    destination_id: Optional[str] = None
    reject: bool = False
    whole_folder: bool = True   # a tour assignment applies to every photo in the same Drive folder
    allow_other_country: bool = False   # AA-1414: a tour or place of another country the tour does not visit


async def _assign_folder(conn, photo: dict, tour_id: str, photo_id: str, actor: str) -> tuple[int, Optional[dict]]:
    """The rest of the photo's folder gets the tour; returns (the other photos changed, the folder's decision). AA-1414:
    a folder with a link row is linked by hand (services/photos/folder_links.py), so the photos added later follow too,
    and a photo a person set to another tour alone stays. Before its source has link rows (no photo_match apply yet)
    only the photos are written; that apply then reads a folder set by hand as a hand link."""
    from services.photos import folder_links as FL
    if photo.get("drive_folder_id"):
        try:
            done = await FL.decide_folder(conn, photo["drive_folder_id"], "link", tour_id=tour_id, actor=actor)
            return done["photos_moved"], done
        except FL.LinkError as e:
            if e.status != 404:
                raise HTTPException(status_code=e.status, detail=e.detail) from None
    res = await conn.execute(FOLDER_ASSIGN_SQL, photo["country"], photo["folder_path"], tour_id, photo_id)
    return int(res.split()[-1]), None


async def _check_country(conn, country: str, tour_id: Optional[str], dest_id: Optional[str], allow: bool) -> None:
    """The tour and the place must exist and be of the photo's country, or of a country the tour goes to (a Laos photo
    on a Vietnam - Laos tour, a Vietnam place on it), unless the person says so (AA-1414)."""
    from services.photos import place_decisions, photo_places, place_match
    from shared import countries

    iso2 = getattr(countries.resolve(country), "iso2", "")
    tour = await conn.fetchrow("SELECT country FROM silver_aa_internal.raw_tours WHERE tour_id = $1::uuid",
                               tour_id) if tour_id else None
    if tour_id and tour is None:
        raise HTTPException(status_code=422, detail="tour not found")
    place = await conn.fetchrow(place_decisions.PLACE_SQL, dest_id) if dest_id else None
    if dest_id and place is None:
        raise HTTPException(status_code=422, detail="destination not found")
    tour_abroad, place_abroad = tour and tour["country"] != country, place and place["country_iso2"] != iso2
    if allow or not (tour_abroad or place_abroad):
        return
    route = (await photo_places.load_routes(conn, [tour_id])).get(tour_id) if tour_id else None
    if tour_abroad and not (route and route.covers(place_match.Foreign(iso2, ""))):
        raise HTTPException(status_code=422, detail="tour not found in this photo's country")
    if place_abroad:
        found = place_match.CatalogPlace(place["id"], place["name"], (place["country_iso2"] or "").strip())
        if not (route and route.covers(place_match.Foreign(found.country_iso2, "", found))):
            raise HTTPException(status_code=422, detail="destination not found in this photo's country")


@router.post("/{photo_id}/assign", summary="Manual tour/destination assignment or reject")
async def assign(photo_id: str, body: AssignRequest, request: Request, x_admin_secret: str = Header(None),
                 x_admin_user_id: Optional[str] = Header(None)):
    verify_admin_secret(x_admin_secret)
    from services.photos.folder_links import lock_folder
    from services.photos.place_decisions import answer_for_photo
    pid = _uuid(photo_id, "photo_id")
    tour_id = _uuid(body.tour_id, "tour_id")
    dest_id = _uuid(body.destination_id, "destination_id")
    if not body.reject and not (tour_id or dest_id):
        raise HTTPException(status_code=422, detail="give tour_id and/or destination_id, or reject")
    pool = request.app.state.pool
    async with pool.acquire() as conn, conn.transaction():   # the photo, its folder and the folder's link together
        photo = await conn.fetchrow(
            "SELECT country, folder_path, status, drive_folder_id FROM shared.place_photo WHERE id = $1::uuid", pid)
        if not photo:
            raise HTTPException(status_code=404, detail="photo not found")
        if photo["status"] == "gone" and not body.reject:
            # AA-1413: the file is no longer in its Drive source; matching it would put it back in the catalogue
            raise HTTPException(status_code=409, detail="This photo is no longer in Google Drive")
        await _check_country(conn, photo["country"], tour_id, dest_id, body.allow_other_country)
        status = "rejected" if body.reject else "matched"
        actor = f"admin:{x_admin_user_id or 'unknown'}"[:64]
        if tour_id and not body.reject and body.whole_folder:
            await lock_folder(conn, photo["drive_folder_id"])     # the link, the question, then the photos: one order
        await answer_for_photo(conn, pid, actor=actor, tour_id=tour_id, destination_id=dest_id, reject=body.reject)
        # A destination given here is a person's choice ('manual', CIS 303): the sync and the destination job never
        # change it. Without one the photo's destination is emptied, and the sync fills it from the (new) tour.
        await conn.execute(ASSIGN_SQL, pid, None if body.reject else tour_id, None if body.reject else dest_id, status)
        folder_count, decision = 1, None
        if tour_id and not body.reject and body.whole_folder:
            # Same tour for the rest of the folder; rejections and hand-set destinations are kept. An automatic
            # destination was matched against the OLD tour: where the tour changes it is emptied, and the next sync
            # (or photo_destination_match run) matches it against the new tour (AA-671 S257 review).
            moved, decision = await _assign_folder(conn, dict(photo), tour_id, pid, actor)
            folder_count += moved
        covers = 0
        if not body.reject and dest_id:
            from services.photos.sync import fill_destination_covers
            covers = await fill_destination_covers(conn)
        if decision:
            from services.photos.folder_links import audit_decision
            await audit_decision(conn, photo["drive_folder_id"], "link", decision, actor)
    return {"id": pid, "status": status, "tour_id": tour_id, "destination_id": dest_id,
            "photos_updated": folder_count if not body.reject else 1, "covers_set": covers}


# ── AA-1435: the cover photo a person chooses for a tour, with undo ─────────────────────────────────────────────

class CoverChoiceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    photo_id: Optional[str] = None            # null: no choice, the automatic cover (first photo by file name)
    # Undo: the choice this call replaces (null = none). When given, a newer choice by someone else is refused (409).
    expected_photo_id: Optional[str] = None


def _cover_error(exc) -> HTTPException:
    return HTTPException(status_code=exc.status, detail={"code": exc.code, "message": exc.message})


@router.get("/tours/{tour_id}/cover", summary="A tour's matched photos, its chosen cover and the cover shown now")
async def tour_cover(tour_id: str, request: Request):
    from services.photos import tour_cover as TC
    from services.photos.sync import public_base
    tid = _uuid(tour_id, "tour_id")
    async with request.app.state.pool.acquire() as conn:
        try:
            return await TC.describe(conn, tid, base=public_base())
        except TC.CoverError as exc:
            raise _cover_error(exc) from None


@router.post("/tours/{tour_id}/cover", summary="Choose a tour's cover photo (or undo a choice)")
async def choose_tour_cover(tour_id: str, body: CoverChoiceRequest, request: Request,
                            x_admin_user_id: Optional[str] = Header(None)):
    """Writes place_photo.photo_kind 'tour_cover' (services/photos/tour_cover.py); shared.v_tour_photos serves it as
    the cover, so TripPlanner, the agency pool and Booking show it. After the commit, best effort: one TripPlanner
    catalogue purge (its pages drop their cached copy) and one tour sync check (AA-1428) that proves it."""
    from services.jobs.tripplanner_purge_job import enqueue_catalog_text
    from services.photos import tour_cover as TC
    from services.photos.sync import public_base
    from services.tour_sync import schedule as sync_schedule
    tid = _uuid(tour_id, "tour_id")
    pid = _uuid(body.photo_id, "photo_id")
    expect = "expected_photo_id" in body.model_fields_set
    expected = _uuid(body.expected_photo_id, "expected_photo_id")
    actor = f"admin:{x_admin_user_id or 'unknown'}"[:64]
    pool = request.app.state.pool
    async with pool.acquire() as conn:
        try:
            async with conn.transaction():
                done = await TC.choose(conn, tid, pid, actor=actor, expect=expect, expected_photo_id=expected)
        except TC.CoverError as exc:
            raise _cover_error(exc) from None
        purge_job = check_job = None
        if done["changed"]:
            purge_job = await enqueue_catalog_text(conn, reason="photos_changed", created_by=actor)
            try:
                async with conn.transaction():
                    check_job, _ = await sync_schedule.queue_now(conn, sync_schedule.AFTER_CHANGE, actor)
            except Exception as exc:   # best effort: the nightly run proves it too
                logger.warning("tour_cover_sync_check_not_queued", tour_id=tid, error=type(exc).__name__)
        view = await TC.describe(conn, tid, base=public_base())
    logger.info("admin_tour_cover_chosen", tour_id=tid, before=done["previous_photo_id"],
                after=done["chosen_photo_id"], undo=expect, actor=actor)
    return {**done, "purge_job_id": purge_job, "sync_check_job_id": check_job, "tour": view}


# ── AA-1367: the rename report and the photo import sheet ───────────────────────────────────────────────────────

_IMPORT_B64_MAX = 7 * 1024 * 1024   # technical-constant: base64 of the 5 MB file limit (services/photos/sheet.py)
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@router.get("/sku-report", summary="Drive folders by match rule (SKU / name / hand / none), tours without a SKU")
async def sku_report(request: Request, country: Optional[str] = Query(None, max_length=80)):
    from services.photos.sku_report import report
    async with request.app.state.pool.acquire() as conn:
        return await report(conn, country)


@router.get("/import/template", summary="The photo import sheet of one country (.xlsx, base64), prefilled")
async def import_template(request: Request, country: str = Query(..., min_length=2, max_length=80)):
    from services.photos import sheet
    from services.photos.policy import import_policy
    async with request.app.state.pool.acquire() as conn:
        rows = await conn.fetch(sheet.TEMPLATE_SQL, country)
    # openpyxl is synchronous: build the workbook off the event loop
    content = await asyncio.to_thread(sheet.template_bytes, list(rows), await import_policy())
    return {"filename": sheet.template_filename(country), "rows": len(rows), "content_type": XLSX,
            "content_base64": base64.b64encode(content).decode("ascii")}


class PhotoImportBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    file_base64: str = Field(min_length=1, max_length=_IMPORT_B64_MAX)
    dry_run: bool = True


@router.post("/import", summary="Check (DRY RUN) or apply a photo import sheet")
async def import_sheet(body: PhotoImportBody, request: Request, x_admin_user_id: Optional[str] = Header(None)):
    """DRY RUN by default: every row checked, nothing written. dry_run false applies the sheet in one transaction,
    refused (422, nothing saved) while any row has an error; rows already as the sheet says are not written again.
    A cover another write took between the check and the import (a concurrent import, the sync) is a 409, nothing
    saved."""
    from services.photos import sheet
    from services.photos.policy import import_policy
    try:
        content = base64.b64decode(body.file_base64, validate=True)
    except ValueError:   # binascii.Error is a ValueError
        raise HTTPException(status_code=400, detail="The file is not valid base64") from None
    if len(content) > sheet.MAX_FILE_BYTES:
        raise HTTPException(status_code=413, detail="The file is larger than 5 MB: split it by country")
    policy = await import_policy()
    try:
        # openpyxl is synchronous: read the workbook off the event loop
        rows = await asyncio.to_thread(sheet.read_rows, content, policy.max_rows)
    except sheet.SheetError as e:
        raise HTTPException(status_code=422, detail=str(e)) from None
    countries = sorted({str(r.get("country")).lower() for r in rows if r.get("country")})
    applied = 0
    try:
        async with request.app.state.pool.acquire() as conn, conn.transaction():
            ctx = await sheet.load_context(conn, countries, policy, datetime.now(timezone.utc).date())
            plan = sheet.plan_rows(rows, ctx)
            summary = plan.summary()
            if not body.dry_run:
                if summary["errors"]:
                    raise HTTPException(status_code=422, detail={
                        "message": f"{summary['errors']} row(s) have errors: fix them and import again "
                                   "(nothing was saved)",
                        "summary": summary, "rows": [r.as_dict() for r in plan.rows]})
                applied = await sheet.apply_plan(conn, plan)
    except asyncpg.UniqueViolationError:
        # The transaction rolled back. The plan was checked against the covers read in this transaction, so only a
        # write made meanwhile (another import, the sync) can get here.
        logger.warning("admin_photo_import_cover_conflict", actor=x_admin_user_id or "unknown")
        raise HTTPException(status_code=409, detail={
            "message": "Another change took one of these cover roles while the import ran: nothing was saved. "
                       "Run the check again, then import."}) from None
    logger.info("admin_photo_import", dry_run=body.dry_run, rows=summary["rows"], changes=summary["changes"],
                errors=summary["errors"], applied=applied, actor=x_admin_user_id or "unknown")
    return {"dry_run": body.dry_run, "applied": applied, "summary": summary, "policy": policy.as_dict(),
            "rows": [r.as_dict() for r in plan.rows]}


# ── AA-1427: tour SKUs from the business owner's folder sheet ────────────────────────────────────────────────────

_SKU_BACKFILL_ROWS_MAX = 5000   # technical-constant: request size bound (the sheet has a few hundred rows)


class SkuBackfillRow(BaseModel):
    model_config = ConfigDict(extra="forbid")
    line: Optional[int] = Field(None, ge=1, le=1_000_000)
    country: str = Field("", max_length=80)
    tour_name: str = Field("", max_length=500)
    sku: str = Field("", max_length=80)
    status: str = Field("", max_length=40)


class SkuBackfillBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rows: list[SkuBackfillRow] = Field(min_length=1, max_length=_SKU_BACKFILL_ROWS_MAX)
    dry_run: bool = True
    include_similar: bool = False   # also write the tours found by a similar (not exact) name
    source: Optional[str] = Field(None, max_length=120)   # what the rows come from, kept in each audit row


@router.post("/sku-backfill", summary="Check (DRY RUN) or apply tour SKUs from a reviewed mapping")
async def sku_backfill(body: SkuBackfillBody, request: Request, x_admin_user_id: Optional[str] = Header(None)):
    """DRY RUN by default: every row gets an outcome (services/photos/sku_backfill.py), nothing written. dry_run false
    writes, in one transaction, the rows whose outcome is ``set`` (and ``set_similar`` with include_similar): an empty
    SKU is filled, a different SKU is never overwritten, one audit row per tour. The same file again changes
    nothing."""
    from services.photos import sku_backfill as SB
    rows = [r.model_dump() for r in body.rows]
    applied = 0
    async with request.app.state.pool.acquire() as conn, conn.transaction():
        plan = SB.plan_rows(rows, await SB.load_tours(conn))
        if not body.dry_run:
            applied = await SB.apply_plan(conn, plan, include_similar=body.include_similar,
                                          actor=x_admin_user_id or "admin", source=body.source)
    summary = plan.summary(body.include_similar)
    logger.info("admin_photo_sku_backfill", dry_run=body.dry_run, include_similar=body.include_similar,
                rows=summary["rows"], to_write=summary["to_write"], applied=applied,
                actor=x_admin_user_id or "unknown")
    return {"dry_run": body.dry_run, "include_similar": body.include_similar, "applied": applied,
            "summary": summary, "rows": [r.as_dict() for r in plan.rows]}


@public_router.get("/{photo_id}", summary="Photo image (redirect to S3)", include_in_schema=False)
async def photo_image(photo_id: str, request: Request,
                      size: str = Query("large", pattern="^(large|medium|small|original)$")):
    from services.photos.sync import SIZE_FALLBACK, cdn_url, photo_bucket
    pid = _uuid(photo_id, "photo_id")
    row = await request.app.state.pool.fetchrow(
        """SELECT s3_key_large, s3_key_medium, s3_key_small, s3_key_original, sha256 FROM shared.place_photo
            WHERE id = $1::uuid AND status <> 'rejected'""", pid)
    key = next((row[f"s3_key_{s}"] for s in SIZE_FALLBACK[size] if row and row[f"s3_key_{s}"]), None)
    if not key:
        raise HTTPException(status_code=404, detail="photo not found")
    target = cdn_url(key, row["sha256"])
    if target:
        # AA-844: the CDN URL does not expire, so the redirect is cached for a day (fewer API hops per
        # image); the cost is that a reject takes up to a day to stop this redirect in browsers.
        return RedirectResponse(target, status_code=302, headers={"Cache-Control": "public, max-age=86400"})
    url = await asyncio.to_thread(_client().generate_presigned_url, "get_object",
                                  Params={"Bucket": photo_bucket(), "Key": key}, ExpiresIn=3600)
    # Below the 3600 s presign expiry, so a cached redirect never points at an expired URL.
    return RedirectResponse(url, status_code=302, headers={"Cache-Control": "public, max-age=3000"})
