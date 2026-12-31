# api/routers/admin_pipeline/import_history.py — the imports of Import tours: the history, the report, the undo.
"""AA-1494 routes (GET /upload-history moved here from uploads.py):

  GET  /admin/upload-history                          the imports, newest first, in pages: file, tabs, person, counts
  GET  /admin/upload-history/{batch_id}/report.csv    one line per row of the chosen tabs (import_report.py)
  GET  /admin/upload-history/{batch_id}/undo-preview  what an undo would remove, what stays and why; no write
  POST /admin/upload-history/{batch_id}/undo          the undo (content.write, the right to delete a tour that was never
                                                      published; a published tour always stays, so master.admin is not
                                                      needed), services/ingestion/import_undo.py
"""
import json
from datetime import datetime as _DateTime
from typing import Any, Optional
from uuid import UUID

from fastapi import Header, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from api.routers.admin import verify_admin_secret
from api.routers.admin_pipeline._publish import request_actor
from api.routers.admin_pipeline._shared import logger, router
from services.ingestion import import_report, import_undo

_TENANT = "00000000-0000-0000-0000-000000000001"
PAGE_SIZE = 20
PAGE_SIZE_MAX = 100          # technical-constant: one page of the table

# The stored name carries the upload's own id in front (upload-url); the search reads the name a person sees.
_WHERE = r"""
    WHERE rs.tenant_id = $1::uuid
      AND ($2::text IS NULL OR strpos(lower(regexp_replace(rs.filename, '^[0-9a-f-]{36}_', '')), lower($2)) > 0)
      AND ($3::timestamptz IS NULL OR rs.parsed_at >= $3)
"""
_COUNT_SQL = f"SELECT count(*) FROM silver_aa_internal.raw_sources rs {_WHERE}"
# AA-344: LEFT JOIN, never JOIN: a source of before migration 091, or without a run row, is still listed (counts null).
_LIST_SQL = f"""
    SELECT rs.id::text, rs.filename, rs.file_size_kb, rs.row_count, rs.parsed_at, rs.parse_errors, rs.batch_id::text,
           pr.status,
           pr.ingest_details->>'rows_landed'  AS rows_landed,
           pr.ingest_details->>'rows_dropped' AS rows_dropped,
           (pr.ingest_details->'tabs')::text  AS tabs,
           ((pr.ingest_details->'undo') - 'waiting_rows')::text AS undo,
           COALESCE(jsonb_array_length(NULLIF(pr.ingest_details->'rows', 'null'::jsonb)), 0) > 0 AS recorded,
           u.display_name AS imported_by
      FROM silver_aa_internal.raw_sources rs
      LEFT JOIN shared.pipeline_runs pr ON pr.batch_id = rs.batch_id
      LEFT JOIN shared.admin_users u ON 'admin:' || u.id::text = pr.ingest_details->>'imported_by'
    {_WHERE}
     ORDER BY rs.parsed_at DESC, rs.id
     LIMIT $4 OFFSET $5
"""
_DECIDED_SQL = """
SELECT tour_id::text AS tour_id, source_tab, source_row_from, COALESCE(deleted_by = $2, false) AS undone
  FROM silver_aa_internal.raw_tours WHERE batch_id = $1::uuid
"""


def _count_parse_errors(parse_errors) -> int:
    if not parse_errors:
        return 0
    if isinstance(parse_errors, list):
        return len(parse_errors)
    if isinstance(parse_errors, dict):
        return sum(len(v) if isinstance(v, list) else 1 for v in parse_errors.values())
    try:
        parsed = json.loads(parse_errors)
        return len(parsed) if isinstance(parsed, list) else 0
    except Exception:
        return 0


def _int(value) -> Optional[int]:
    return int(value) if value is not None else None


def _undo_info(row: Any) -> dict:
    """The undo part of one history row: ``state`` (import_undo.py), until when, and what an undo did."""
    details = {"undo": json.loads(row["undo"]) if row.get("undo") else None}
    end = import_undo.until(row["parsed_at"])
    done = details["undo"] or {}
    return {"state": import_undo.state_of(row.get("status"), details, row["parsed_at"],
                                          recorded=bool(row.get("recorded"))),
            "until": end.isoformat() if end else None, "at": done.get("at"), "removed": done.get("removed"),
            "kept": done.get("kept")}


@router.get("/upload-history")
async def get_upload_history(request: Request, page: int = Query(1, ge=1, le=10000),
                             page_size: int = Query(PAGE_SIZE, ge=1, le=PAGE_SIZE_MAX),
                             q: Optional[str] = Query(None, max_length=200), since: Optional[_DateTime] = Query(None),
                             x_admin_secret: str = Header(None)):
    """The imports, newest first. ``row_count`` is the parsed count; ``rows_landed`` / ``rows_dropped`` (AA-344) are
    null for a source of before migration 091. ``tabs`` and ``imported_by`` are null for an import of before AA-1494;
    ``report``: the CSV can be downloaded. ``q`` searches the file name, ``since`` is the earliest import time."""
    verify_admin_secret(x_admin_secret)
    if since is not None and since.tzinfo is None:
        raise HTTPException(status_code=422, detail="since needs a time zone")
    args = (_TENANT, (q or "").strip() or None, since)
    async with request.app.state.pool.acquire() as conn:
        total = await conn.fetchval(_COUNT_SQL, *args)
        rows = [dict(r) for r in await conn.fetch(_LIST_SQL, *args, page_size, (page - 1) * page_size)]
    return {
        "sources": [
            {
                "id":                s["id"],
                "filename":          s["filename"],
                "file_size_kb":      float(s["file_size_kb"]) if s["file_size_kb"] else None,
                "row_count":         s["row_count"],
                "rows_landed":       _int(s["rows_landed"]),
                "rows_dropped":      _int(s["rows_dropped"]),
                "parsed_at":         str(s["parsed_at"]) if s["parsed_at"] else None,
                "parse_error_count": _count_parse_errors(s["parse_errors"]),
                "batch_id":          s["batch_id"],
                "tabs":              json.loads(s["tabs"]) if s["tabs"] else None,
                "imported_by":       s["imported_by"],
                "report":            bool(s["recorded"]),
                "undo":              _undo_info(s),
            }
            for s in rows
        ],
        "total": total, "page": page, "page_size": page_size,
    }


async def _found(conn, batch_id: UUID) -> dict:
    found = await import_undo.load(conn, _TENANT, str(batch_id))
    if found is None:
        raise HTTPException(status_code=404, detail="Import not found")
    return found


def _refused(e: import_undo.UndoRefused) -> HTTPException:
    return HTTPException(status_code=409, detail=e.message, headers={"X-Error-Code": e.code})


@router.get("/upload-history/{batch_id}/report.csv", summary="The report of one import (CSV)")
async def get_import_report(batch_id: UUID, request: Request, x_admin_secret: str = Header(None)):
    """One line per row of the chosen tabs: SKU, name, tab, row, result, reason, tour id. No price, no contact."""
    verify_admin_secret(x_admin_secret)
    async with request.app.state.pool.acquire() as conn:
        found = await _found(conn, batch_id)
        tours = await conn.fetch(_DECIDED_SQL, str(batch_id), import_undo.UNDO_MARK)
    ledger = found["details"].get("rows")
    if not ledger:
        raise HTTPException(status_code=409, detail="This import was made before CIS kept a line per row, so there is "
                                                    "no report.", headers={"X-Error-Code": import_undo.NOT_RECORDED})
    body = import_report.to_csv(
        ledger, decided={(t["source_tab"], t["source_row_from"]): t["tour_id"] for t in tours},
        removed=[t["tour_id"] for t in tours if t["undone"]],
        dropped=(found["details"].get("undo") or {}).get("waiting_rows") or ())
    return Response(content=body, media_type="text/csv; charset=utf-8", headers={
        "Content-Disposition": f'attachment; filename="import-{str(batch_id)[:8]}.csv"', "Cache-Control": "no-store"})


@router.get("/upload-history/{batch_id}/undo-preview", summary="What the undo of one import would do (no write)")
async def preview_import_undo(batch_id: UUID, request: Request, x_admin_secret: str = Header(None)):
    """``remove``: how many tours go; ``kept``: the tours that stay, each with its reason (import_undo.REASONS) and, for
    a replaced tour, the id of the old version; ``waiting``: rows that leave Duplicate Review."""
    verify_admin_secret(x_admin_secret)
    async with request.app.state.pool.acquire() as conn:
        found = await _found(conn, batch_id)
        state = import_undo.state_of(found["status"], found["details"], found["parsed_at"])
        if state != import_undo.OPEN:
            raise _refused(import_undo.UndoRefused(state))
        planned = await import_undo.plan(conn, _TENANT, found)
    return {"batch_id": str(batch_id), "remove": len(planned["remove"]), "kept": planned["kept"],
            "waiting": planned["waiting"]}


class UndoBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    remove: int = Field(ge=0)      # the count of undo-preview the person confirmed


@router.post("/upload-history/{batch_id}/undo", summary="Undo one import: remove its new tours nobody worked on")
async def undo_import(batch_id: UUID, body: UndoBody, request: Request, x_admin_secret: str = Header(None)):
    """Removes the new tours of the import that nobody rewrote, edited or published, takes its undecided rows out of
    Duplicate Review and lets the file be imported again. 409 with a code when it is refused; ``changed`` when the count
    is no longer the confirmed one."""
    verify_admin_secret(x_admin_secret)
    async with request.app.state.pool.acquire() as conn:
        try:
            async with conn.transaction():
                done = await import_undo.undo(conn, _TENANT, str(batch_id), expected=body.remove,
                                              actor=request_actor(request))
        except import_undo.UndoRefused as e:
            raise _refused(e)
    if done is None:
        raise HTTPException(status_code=404, detail="Import not found")
    logger.info("tour_import_undone", batch_id=str(batch_id), removed=done["removed"], kept=len(done["kept"]))
    return done
