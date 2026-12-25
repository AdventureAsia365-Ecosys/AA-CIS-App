"""AA-727 — rerun waves as objects (shared.rerun_wave, migration 217).

  POST /admin/waves                 create a wave: expected tour set written BEFORE the run
                                    (explicit tour_ids, or every active raw tour of a country)
  GET  /admin/waves                 list (newest first), optional ?status=
  GET  /admin/waves/{id}/report     4-column report + states + failure class + Jev coverage + cost
  POST /admin/waves/{id}/close      close it (ends the job window). AA-1428: only when no tour job is at work and the
                                    newest tour sync check passed and started after the last one ended, else 409
                                    ``tour_sync_not_clean`` with the failing checks and the jobs; an administrator may
                                    close with a written reason (``close`` on the wave says how it was closed,
                                    services/tour_sync/gate.py), at least cis.ops.tour_sync_close_reason_min_chars long
  POST /admin/waves/{id}/pause      AA-1025 H2: pause it (paused_by the staff actor, migration 349): the bulk job
                                    kinds wait in the queue until a person resumes it
  POST /admin/waves/{id}/resume     AA-1025 H2: resume it; the worker pauses it again while a prod guard circuit
                                    refuses or the app's bulk pause is on (shared/llm_client/capacity.py)
  POST /admin/waves/check           evaluate every open wave; incomplete → one admin bell
                                    (called daily by the ops-probe Lambda, AA-CIS-Infra)

Starting the runs is unchanged (Rewrite page / run-tour-async / s1-batch); the report derives each
tour's state from what the pipeline already writes — see services/waves/report.py.
"""
from __future__ import annotations

from typing import Optional

import asyncpg
import structlog
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from api.core.error_ref import log_exception_ref, public_error
from api.core.staff_authz import OPS_WRITE, StaffPrincipal, staff_policy
from pydantic import BaseModel, Field

from api.routers.admin import verify_admin_secret
from shared import settings as platform_settings
from services.tour_sync import gate, store as tour_sync_store
from services.tour_sync.policy import policy as tour_sync_policy
from services.waves import report as wave_report
from shared.admin_limits import OrdinaryReason

logger = structlog.get_logger()
# AA-882 (GĐ3): staff_policy narrows every route listed in api/core/staff_authz.py POLICY by role.
router = APIRouter(prefix="/admin/waves", tags=["admin-waves"], dependencies=[Depends(staff_policy)])

_STATUSES = ("open", "complete", "incomplete", "closed")

_COUNTRY_TOURS_SQL = """
    SELECT tour_id FROM silver_aa_internal.raw_tours
     WHERE tenant_id = $1::uuid AND source_status = 'active' AND deleted_at IS NULL
       AND lower(country) = lower($2)
     ORDER BY src_name
"""


WAVE_SIZE_SETTING = "cis.spend.rerun_wave_max_tours"


class WaveCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    country: Optional[str] = Field(None, max_length=100)
    # S279 thresholds L1: at most the bound of cis.spend.rerun_wave_max_tours here; the route checks the value in force
    tour_ids: Optional[list[str]] = Field(
        None, max_length=int(platform_settings.definition(WAVE_SIZE_SETTING).max_value))
    notes: Optional[str] = Field(None, max_length=2000)


@router.post("", summary="Create a rerun wave (expected tour set)")
async def create_wave(body: WaveCreate, request: Request, x_admin_secret: str = Header(None),
                      x_admin_user_id: str = Header(None)):
    verify_admin_secret(x_admin_secret)
    pool = request.app.state.pool
    async with pool.acquire() as conn:
        if body.tour_ids:
            ids = list(dict.fromkeys(t.strip() for t in body.tour_ids if t and t.strip()))
            if len(ids) > int(platform_settings.get(WAVE_SIZE_SETTING)):
                raise HTTPException(status_code=422, detail={
                    "error": "too many tours for one wave", "max_tours": int(platform_settings.get(WAVE_SIZE_SETTING)),
                    "setting": WAVE_SIZE_SETTING})
            found = await conn.fetch(
                "SELECT tour_id::text FROM silver_aa_internal.raw_tours WHERE tour_id::text = ANY($1::text[])", ids)
            missing = sorted(set(ids) - {r["tour_id"] for r in found})
            if missing:
                raise HTTPException(status_code=422, detail={"error": "unknown tour_ids", "tour_ids": missing[:20]})
        elif body.country:
            ids = [str(r["tour_id"]) for r in await conn.fetch(
                _COUNTRY_TOURS_SQL, wave_report.MASTER_TENANT_ID, body.country.strip())]
        else:
            raise HTTPException(status_code=422, detail="give tour_ids or a country")
        if not ids:
            raise HTTPException(status_code=422, detail="the expected set is empty")
        row = await conn.fetchrow(
            """
            INSERT INTO shared.rerun_wave (name, country, expected_tour_ids, notes, created_by)
            VALUES ($1, $2, $3::uuid[], $4, $5)
            RETURNING *
            """,
            body.name.strip(), (body.country or "").strip() or None, ids, body.notes,
            f"admin:{x_admin_user_id}" if x_admin_user_id else "admin")
    logger.info("rerun_wave_created", wave_id=str(row["id"]), name=row["name"], expected=len(ids))
    return wave_report._wave_dict(row)


@router.get("", summary="List rerun waves")
async def list_waves(request: Request, status: Optional[str] = Query(None, description="|".join(_STATUSES)),
                     limit: int = Query(50, ge=1, le=200), x_admin_secret: str = Header(None)):
    verify_admin_secret(x_admin_secret)
    if status and status not in _STATUSES:
        raise HTTPException(status_code=422, detail=f"status must be one of {_STATUSES}")
    rows = await request.app.state.pool.fetch(
        "SELECT * FROM shared.rerun_wave WHERE ($1::text IS NULL OR status = $1) "
        "ORDER BY created_at DESC LIMIT $2", status, limit)
    return {"data": await _with_close(request.app.state.pool, [wave_report._wave_dict(r) for r in rows])}


async def _with_close(db, waves: list[dict]) -> list[dict]:
    """AA-1428: ``close`` of each wave: on which run it was closed, or the administrator's reason (None: not closed, or
    closed before CIS 552)."""
    try:
        how = await tour_sync_store.closes(db, [w["id"] for w in waves]) if waves else {}
    except asyncpg.exceptions.UndefinedTableError:
        how = {}
    return [{**w, "close": how.get(w["id"])} for w in waves]


@router.post("/check", summary="Evaluate open waves; bell when one ends incomplete")
async def check_waves(request: Request, x_admin_secret: str = Header(None)):
    verify_admin_secret(x_admin_secret)
    pool = request.app.state.pool
    ids = [str(r["id"]) for r in await pool.fetch("SELECT id FROM shared.rerun_wave WHERE status = 'open'")]
    out = []
    for wave_id in ids:
        try:
            async with pool.acquire() as conn:
                out.append({"wave_id": wave_id, **(await wave_report.check(conn, wave_id) or {})})
        except Exception:      # one bad wave must not hide the others
            # AA-912: DB error text (SQL, schema names) stays in the server log under the ref
            ref = log_exception_ref("rerun_wave_check_failed", wave_id=wave_id)
            out.append({"wave_id": wave_id, "error": public_error("Wave check", ref)})
    return {"checked": len(out), "waves": out}


@router.get("/{wave_id}/report", summary="Wave report (4 columns, states, Jev coverage, cost)")
async def wave_report_endpoint(wave_id: str, request: Request, x_admin_secret: str = Header(None)):
    verify_admin_secret(x_admin_secret)
    async with request.app.state.pool.acquire() as conn:
        rep = await wave_report.report(conn, _uuid(wave_id))
        if rep is None:
            raise HTTPException(status_code=404, detail="wave not found")
        rep["wave"] = (await _with_close(conn, [rep["wave"]]))[0]
    return rep


class WaveClose(BaseModel):
    reason: Optional[str] = Field(None, max_length=gate.REASON_MAX)


async def _written_reason(body: Optional[WaveClose]) -> Optional[str]:
    """The reason of the close, or None; 422 when it is shorter than the setting in force."""
    reason = ((body.reason if body else None) or "").strip()
    if not reason:
        return None
    shortest = (await tour_sync_policy()).close_reason_min_chars
    if len(reason) < shortest:
        raise HTTPException(status_code=422, detail={"error": "reason_too_short", "min_chars": shortest,
                                                     "message": f"Write at least {shortest} characters."})
    return reason


_CLOSE_SQL = """
    UPDATE shared.rerun_wave SET status = 'closed', closed_at = coalesce(closed_at, now())
     WHERE id = $1::uuid RETURNING *
"""


async def _close(conn, wave: dict, reason: Optional[str], actor: str, may_override: bool) -> dict:
    """The close in the caller's transaction: 409 without a passing run, unless an administrator gives a reason."""
    found = await gate.verdict(conn, wave)
    if found.why is not None and not (reason and may_override):
        raise HTTPException(status_code=409, detail={
            **gate.refusal(found), "may_close_with_reason": may_override,
            **({"reason_refused": "only an administrator may close a wave with a reason"} if reason else {})})
    override = reason if found.why is not None else None
    await tour_sync_store.record_close(conn, str(wave["id"]), closed_by=actor, reason=override,
                                       run_id=None if override else found.run_id,
                                       failing=[{"id": f["id"], "n": f["n"]} for f in found.failing])
    if override:
        logger.warning("rerun_wave_closed_with_reason", wave_id=str(wave["id"]), why=found.why, actor=actor,
                       failing=len(found.failing))
    return wave_report._wave_dict(await conn.fetchrow(_CLOSE_SQL, str(wave["id"])))


@router.post("/{wave_id}/close", summary="Close a wave (needs a passing tour sync check, or an administrator's reason)")
async def close_wave(wave_id: str, request: Request, body: Optional[WaveClose] = None,
                     x_admin_secret: str = Header(None), x_admin_user_id: str = Header(None),
                     principal: StaffPrincipal = Depends(staff_policy)):
    verify_admin_secret(x_admin_secret)
    actor = f"admin:{x_admin_user_id}" if x_admin_user_id else "admin"
    reason = await _written_reason(body)
    async with request.app.state.pool.acquire() as conn, conn.transaction():
        row = await conn.fetchrow("SELECT * FROM shared.rerun_wave WHERE id = $1::uuid FOR UPDATE", _uuid(wave_id))
        if row is None:
            raise HTTPException(status_code=404, detail="wave not found")
        if row["status"] == "closed":
            out = wave_report._wave_dict(row)
        else:
            try:
                out = await _close(conn, dict(row), reason, actor, OPS_WRITE in principal.perms)
            except asyncpg.exceptions.UndefinedTableError:
                raise HTTPException(status_code=503, detail="closing a wave needs migration 552") from None
        return (await _with_close(conn, [out]))[0]


class WavePause(BaseModel):
    reason: OrdinaryReason = Field(min_length=3, max_length=500)


_PAUSE_ONE_SQL = """
    UPDATE shared.rerun_wave SET paused_at = coalesce(paused_at, now()), paused_by = $2, pause_reason = $3
     WHERE id = $1::uuid AND status = 'open'
 RETURNING *
"""
_RESUME_ONE_SQL = """
    UPDATE shared.rerun_wave SET paused_at = NULL, paused_by = NULL, pause_reason = NULL
     WHERE id = $1::uuid AND status = 'open'
 RETURNING *
"""
_PAUSE_MISSING = "pausing a wave needs migration 349"


async def _pause_write(request: Request, wave_id: str, sql: str, *args) -> dict:
    try:
        row = await request.app.state.pool.fetchrow(sql, _uuid(wave_id), *args)
    except asyncpg.exceptions.UndefinedColumnError:
        raise HTTPException(status_code=503, detail=_PAUSE_MISSING)
    if row is None:
        raise HTTPException(status_code=409, detail="no open wave with this id (only an open wave can be paused)")
    return wave_report._wave_dict(row)


@router.post("/{wave_id}/pause", summary="Pause an open wave (its bulk jobs wait in the queue)")
async def pause_wave(wave_id: str, body: WavePause, request: Request, x_admin_secret: str = Header(None),
                     x_admin_user_id: str = Header(None)):
    verify_admin_secret(x_admin_secret)
    actor = f"admin:{x_admin_user_id}" if x_admin_user_id else "admin"
    out = await _pause_write(request, wave_id, _PAUSE_ONE_SQL, actor[:128], body.reason.strip())
    logger.info("rerun_wave_paused_by_staff", wave_id=out["id"], actor=actor)
    return out


@router.post("/{wave_id}/resume", summary="Resume a paused wave")
async def resume_wave(wave_id: str, request: Request, x_admin_secret: str = Header(None),
                      x_admin_user_id: str = Header(None)):
    verify_admin_secret(x_admin_secret)
    out = await _pause_write(request, wave_id, _RESUME_ONE_SQL)
    logger.info("rerun_wave_resumed_by_staff", wave_id=out["id"],
                actor=f"admin:{x_admin_user_id}" if x_admin_user_id else "admin")
    return out


def _uuid(value: str) -> str:
    import uuid
    try:
        return str(uuid.UUID(value))
    except ValueError:
        raise HTTPException(status_code=404, detail="wave not found")


__all__ = ["router"]
