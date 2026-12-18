"""AA-1428 (S314) — the tour sync check for staff (services/tour_sync/).

  GET  /admin/tour-sync       ops.read   the newest run: every check with its sentence, result, repair and examples
  POST /admin/tour-sync/run   ops.write  queue a run now (one queued or running: a second call returns that job)

Read by the section Tour sync of Platform › Overview › Data coverage. Nothing here repairs anything."""
from __future__ import annotations

from typing import Optional

import asyncpg
from fastapi import APIRouter, Depends, Header, HTTPException, Request

from api.core.staff_authz import staff_policy
from api.routers.admin import verify_admin_secret
from api.schemas.tour_sync import TourSyncAnswer, TourSyncQueued
from services.tour_sync import registry, schedule, store
from services.tour_sync.defs import TOUR

router = APIRouter(prefix="/admin/tour-sync", tags=["admin-tour-sync"],
                   dependencies=[Depends(verify_admin_secret), Depends(staff_policy)])

NEEDS_552 = "the tour sync check needs migration 552"
NAMES_SQL = """SELECT pt.tour_id::text AS tour_id, pt.aa_name FROM gold_aa_internal.published_tours pt
                WHERE pt.tour_id::text = ANY($1::text[])"""


async def _names(conn, run: Optional[dict]) -> dict[str, str]:
    """The titles of the tours named as examples."""
    ids = sorted({e for c in (run or {}).get("checks", ()) for e in c["examples"]
                  if c["id"] in registry.BY_ID and registry.BY_ID[c["id"]].example == TOUR})
    return {r["tour_id"]: r["aa_name"] for r in await conn.fetch(NAMES_SQL, ids)} if ids else {}


def _row(check, result: Optional[dict], names: dict[str, str]) -> dict:
    """One check of the registry with what the newest run found (``not_run`` before its first run)."""
    got = result or {"state": "not_run", "n": None, "examples": []}
    return {"id": check.id, "dataset": check.dataset, "severity": check.severity, "en": check.en, "vi": check.vi,
            "state": got["state"], "n": got["n"], "older": got.get("older"), "example_kind": check.example,
            "examples": [{"id": e, "name": names.get(e)} for e in got["examples"]],
            "repair": {"kind": check.repair.kind, "how": check.repair.how, "en": check.repair.en,
                       "vi": check.repair.vi}}


@router.get("", response_model=TourSyncAnswer, summary="Tour sync: is everything made from the live tours in step?")
async def tour_sync(request: Request) -> dict:
    async with request.app.state.pool.acquire() as conn:
        try:
            run, overrides = await store.latest(conn), await store.overrides(conn)
        except asyncpg.UndefinedTableError:
            raise HTTPException(status_code=503, detail=NEEDS_552) from None
        names = await _names(conn, run)
        job = await schedule.active_job(conn)
    results = {c["id"]: c for c in (run or {}).get("checks", ())}
    return {"run": None if run is None else {k: v for k, v in run.items() if k != "checks"},
            "active_job_id": job, "closed_with_reason": overrides,
            "checks": [_row(c, results.get(c.id), names) for c in registry.CHECKS]}


@router.post("/run", response_model=TourSyncQueued, summary="Queue a tour sync check now")
async def run_now(request: Request, x_admin_user_id: Optional[str] = Header(None)) -> dict:
    from shared.jobs.registry import enqueue

    actor = f"admin:{x_admin_user_id}" if x_admin_user_id else "admin"
    async with request.app.state.pool.acquire() as conn, conn.transaction():
        await conn.execute("SELECT pg_advisory_xact_lock(hashtext($1))", schedule.KIND)
        job = await schedule.active_job(conn)
        if job:
            return {"job_id": job, "created": False}
        job_id, created = await enqueue(conn, schedule.KIND, {"trigger": schedule.MANUAL, "requested_by": actor[:128]},
                                        created_by=actor[:128])
    return {"job_id": job_id, "created": created}
