"""AA-1413 (CIS 541) — Content > Photos > Sources: the Google Drive sources of the photo sync (shared.drive_source).

Admin (`/admin/photos`, behind the admin BFF; split from admin_photos.py, same prefix and guards):
  - GET   /sources                   — every source with its last walk, counts (photos in Drive, distinct md5, skipped
                                        by reason, deferred), last error, photos stored / gone / in error, latest job.
  - POST  /sources/preview           — {link}: a read-only walk of a pasted Drive link: can the reader key open it,
                                        depth, folders / photos / sheets, skipped by reason, child folders, the folders
                                        inside it that are already sources (not entered: they keep their files), a
                                        suggested kind and country. Writes nothing.
  - POST  /sources                   — add a source {link, country_iso2, label, kind, supplier_hint}. No deploy.
  - PATCH /sources/{source_id}       — change label / kind / country / supplier hint, or turn it off (never deleted).
  - POST  /sources/{source_id}/sync  — Sync now: one photo_sync job for that source (a second click returns it).
Writes need photos.bulk (api/core/staff_authz.py); the list is a read. Every add and change writes one
acp_shared.audit_log row in the same transaction (actor admin:<id>, before / after of the changed columns).
"""
from __future__ import annotations

import asyncio
from typing import Literal, Optional

import asyncpg
import structlog
from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from api.core.staff_authz import staff_policy
from api.routers.admin import verify_admin_secret
from api.routers.admin_photos import _uuid
from services.acp_shared.audit_log import PlatformAuditAction, write_audit_log
from services.photos.sources import (SOURCE_KINDS, SOURCES_SQL, enqueue_source_sync, source_row, suggest_country,
                                     suggest_kind)

logger = structlog.get_logger()

router = APIRouter(prefix="/admin/photos", tags=["admin-photos"],
                   dependencies=[Depends(verify_admin_secret), Depends(staff_policy)])

# technical-constant: the Preview walk answers inside the API Gateway's 29 s; a bigger tree answers what it read with
# complete = false (the sync itself has no such budget)
PREVIEW_WALK_SECONDS = 20
PREVIEW_CHILDREN_SHOWN = 200   # technical-constant: child folders listed by a Preview (the counts stay complete)
AUDIT_RESOURCE = "drive_source"
# the columns a person sets (POST / PATCH); the audit row keeps their values before and after
EDITABLE = ("country_iso2", "label", "kind", "supplier_hint", "active")


def _actor(x_admin_user_id: Optional[str]) -> str:
    return f"admin:{x_admin_user_id or 'unknown'}"[:64]

@router.get("/sources", summary="Drive sources of the photo sync, with their last walk and counts")
async def list_sources(request: Request):
    rows = await request.app.state.pool.fetch(SOURCES_SQL, None)
    out = [source_row(r) for r in rows]
    return {"sources": out, "total": len(out), "active": sum(1 for d in out if d["active"]), "kinds": SOURCE_KINDS}


class SourcePreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    link: str = Field(min_length=10, max_length=500)


def _drive_client():
    from services.photos.drive import DriveClient, load_credentials
    try:
        return DriveClient(load_credentials())
    except Exception:  # noqa: BLE001 — the secret is unreadable: say so, never the reason (it may name the secret)
        raise HTTPException(status_code=503, detail="The Google Drive reader key is not available") from None


@router.post("/sources/preview", summary="Read-only walk of a pasted Drive link (nothing is saved)")
async def preview_source(body: SourcePreviewRequest, request: Request):
    """Can the reader key open the link, and what is in it: depth, folders, photos (distinct by md5), sheets, skipped
    items by reason, the child folders, a suggested kind and country. Writes nothing; a tree too big to read in
    PREVIEW_WALK_SECONDS answers what it read (complete false)."""
    from services.photos.drive import DriveError, WalkResult, parse_drive_link, walk_tree
    from services.photos.policy import scale_policy
    drive_id = parse_drive_link(body.link)
    if not drive_id:
        raise HTTPException(status_code=422, detail="This is not a Google Drive link or id")
    client = _drive_client()
    pool = request.app.state.pool
    try:
        try:
            item = await client.get_file(drive_id)
            if item.is_shortcut and item.shortcut_target:
                item = await client.get_file(item.shortcut_target)
        except DriveError as e:
            if e.status in (403, 404):
                return {"drive_id": drive_id, "readable": False, "reason": "not_shared",
                        "message": "The reader key cannot open this link. In Google Drive, set its sharing to "
                                   "\"Anyone with the link: Viewer\", then preview again."}
            raise HTTPException(status_code=502, detail=f"Google Drive did not answer: {e}") from None
        existing = await pool.fetchrow(
            "SELECT id::text AS id, label FROM shared.drive_source WHERE drive_id = $1", item.id)
        out = {"drive_id": item.id, "readable": True, "name": item.name, "mime_type": item.mime_type,
               "is_folder": item.is_folder, "existing": dict(existing) if existing else None}
        async with pool.acquire() as conn:
            out["suggested_country_iso2"] = await suggest_country(conn, item.name)
        if not item.is_folder:
            is_sheet = item.mime_type in ("application/vnd.google-apps.spreadsheet",
                                          "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
            return {**out, "suggested_kind": "sheets" if is_sheet else None, "complete": True,
                    "message": None if is_sheet else "Only a folder or a spreadsheet can be a source."}
        scale = await scale_policy()
        registered = {r["drive_id"]: dict(r) for r in await pool.fetch(
            "SELECT drive_id, id::text AS id, label FROM shared.drive_source WHERE drive_id <> $1", item.id)}
        walked = WalkResult()
        try:
            await asyncio.wait_for(walk_tree(client, item.id, max_depth=scale.walk_max_depth, result=walked,
                                             other_sources=registered),
                                   timeout=PREVIEW_WALK_SECONDS)
        except asyncio.TimeoutError:
            walked.complete = False
        except DriveError as e:
            raise HTTPException(status_code=502, detail=f"Google Drive did not answer: {e}") from None
    finally:
        await client.aclose()
    known = {r["drive_id"]: r["id"] for r in await pool.fetch(
        "SELECT drive_id, id::text AS id FROM shared.drive_source WHERE drive_id = ANY($1::text[])",
        [ch["id"] for ch in walked.children])}
    children = [{**ch, "source_id": known.get(ch["id"])} for ch in walked.children[:PREVIEW_CHILDREN_SHOWN]]
    # folders inside the link that are already sources: not entered, their files stay with them (say so on screen)
    nested = [{"drive_id": n["id"], "path": n["path"], "source_id": registered[n["id"]]["id"],
               "label": registered[n["id"]]["label"]} for n in walked.nested_sources if n["id"] in registered]
    return {**out, **walked.counts(), "suggested_kind": suggest_kind(walked), "children": children,
            "children_total": len(walked.children), "walk_max_depth": scale.walk_max_depth,
            "sheet_files": walked.sheets[:PREVIEW_CHILDREN_SHOWN], "nested_sources": nested}


class SourceCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    link: str = Field(min_length=10, max_length=500)
    country_iso2: str = Field(pattern="^[A-Za-z]{2}$")
    label: str = Field(min_length=1, max_length=200)
    kind: Literal["auto", "tour_folders", "place_library", "sheets", "root"] = "auto"
    supplier_hint: Optional[str] = Field(default=None, max_length=200)
    active: bool = True


@router.post("/sources", summary="Add a Drive source (no deploy)")
async def create_source(body: SourceCreateRequest, request: Request, x_admin_user_id: Optional[str] = Header(None)):
    from services.photos.drive import parse_drive_link
    drive_id = parse_drive_link(body.link)
    if not drive_id:
        raise HTTPException(status_code=422, detail="This is not a Google Drive link or id")
    pool = request.app.state.pool
    iso2 = body.country_iso2.upper()
    if not await pool.fetchval("SELECT 1 FROM shared.countries WHERE iso2 = $1", iso2):
        raise HTTPException(status_code=422, detail="Unknown country code")
    actor = _actor(x_admin_user_id)
    values = {"country_iso2": iso2, "label": body.label.strip(), "kind": body.kind,
              "supplier_hint": (body.supplier_hint or "").strip() or None, "active": body.active}
    try:
        async with pool.acquire() as conn:
            async with conn.transaction():
                sid = await conn.fetchval(
                    """INSERT INTO shared.drive_source
                           (country_iso2, drive_id, label, kind, supplier_hint, active, created_by)
                       VALUES ($1, $2, $3, $4, $5, $6, $7) RETURNING id::text""",
                    iso2, drive_id, values["label"], body.kind, values["supplier_hint"], body.active, actor)
                # last in the transaction: the audit trigger holds a transaction lock (QRY-4)
                await write_audit_log(conn, tenant_id=None, actor=actor, action=PlatformAuditAction.PHOTO_SOURCE_ADDED,
                                      resource_type=AUDIT_RESOURCE, resource_id=sid,
                                      details={"drive_id": drive_id, "before": None, "after": values})
    except asyncpg.UniqueViolationError:
        existing = await pool.fetchrow("SELECT id::text AS id, label FROM shared.drive_source WHERE drive_id = $1",
                                       drive_id)
        raise HTTPException(status_code=409, detail={
            "message": f"This Drive folder is already a source: {existing['label'] if existing else drive_id}",
            "source_id": existing["id"] if existing else None}) from None
    except asyncpg.CheckViolationError:
        raise HTTPException(status_code=422, detail="The source does not pass the registry checks "
                                                    "(label, Drive id or supplier hint)") from None
    logger.info("admin_photo_source_added", source_id=sid, country=iso2, kind=body.kind, actor=actor)
    return source_row(await pool.fetchrow(SOURCES_SQL, sid))


class SourceUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: Optional[str] = Field(default=None, min_length=1, max_length=200)
    kind: Optional[Literal["auto", "tour_folders", "place_library", "sheets", "root"]] = None
    country_iso2: Optional[str] = Field(default=None, pattern="^[A-Za-z]{2}$")
    supplier_hint: Optional[str] = Field(default=None, max_length=200)   # "" clears it
    active: Optional[bool] = None


@router.patch("/sources/{source_id}", summary="Change a Drive source, or deactivate it")
async def update_source(source_id: str, body: SourceUpdateRequest, request: Request,
                        x_admin_user_id: Optional[str] = Header(None)):
    sid = _uuid(source_id, "source_id")
    fields = body.model_dump(exclude_unset=True)
    if not fields:
        raise HTTPException(status_code=422, detail="Nothing to change")
    pool = request.app.state.pool
    if "country_iso2" in fields:
        fields["country_iso2"] = fields["country_iso2"].upper()
        if not await pool.fetchval("SELECT 1 FROM shared.countries WHERE iso2 = $1", fields["country_iso2"]):
            raise HTTPException(status_code=422, detail="Unknown country code")
    if "supplier_hint" in fields:
        fields["supplier_hint"] = (fields["supplier_hint"] or "").strip() or None
    if "label" in fields:
        fields["label"] = fields["label"].strip()
    if any(k in fields and fields[k] is None for k in ("active", "kind", "label", "country_iso2")):
        raise HTTPException(status_code=422, detail="active and kind cannot be empty")
    cols = [c for c in EDITABLE if c in fields]          # names from the model, never from the request text
    sets = ", ".join(f"{c} = ${i}" for i, c in enumerate(cols, 2))
    actor = _actor(x_admin_user_id)
    try:
        async with pool.acquire() as conn:
            async with conn.transaction():
                old = await conn.fetchrow(
                    f"SELECT {', '.join(EDITABLE)} FROM shared.drive_source WHERE id = $1::uuid FOR UPDATE", sid)
                if old is None:
                    raise HTTPException(status_code=404, detail="source not found")
                await conn.execute(f"UPDATE shared.drive_source SET {sets}, updated_at = now() WHERE id = $1::uuid",
                                   sid, *[fields[c] for c in cols])
                changed = [c for c in cols if old[c] != fields[c]]
                if changed:
                    # a country change moves every photo of the source on its next sync; turning it off stops the
                    # nightly sync: who and the values before stay on record
                    await write_audit_log(conn, tenant_id=None, actor=actor,
                                          action=PlatformAuditAction.PHOTO_SOURCE_CHANGED,
                                          resource_type=AUDIT_RESOURCE, resource_id=sid,
                                          details={"before": {c: old[c] for c in changed},
                                                   "after": {c: fields[c] for c in changed}})
    except asyncpg.CheckViolationError:
        raise HTTPException(status_code=422, detail="The change does not pass the registry checks") from None
    logger.info("admin_photo_source_changed", source_id=sid, fields=sorted(cols), actor=actor)
    return source_row(await pool.fetchrow(SOURCES_SQL, sid))


class SourceSyncRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dry_run: bool = False
    match_destinations: bool = False


@router.post("/sources/{source_id}/sync", summary="Sync now: one photo_sync job for this source")
async def sync_source(source_id: str, request: Request, body: Optional[SourceSyncRequest] = None,
                      x_admin_user_id: Optional[str] = Header(None)):
    sid = _uuid(source_id, "source_id")
    pool = request.app.state.pool
    row = await pool.fetchrow("SELECT label, kind FROM shared.drive_source WHERE id = $1::uuid", sid)
    if not row:
        raise HTTPException(status_code=404, detail="source not found")
    body = body or SourceSyncRequest()
    job_id, created = await enqueue_source_sync(
        pool, sid, {"dry_run": body.dry_run, "match_destinations": body.match_destinations}, x_admin_user_id)
    return {"job_id": job_id, "created": created, "source_id": sid, "label": row["label"]}
