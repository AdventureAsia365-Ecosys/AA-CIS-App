# api/routers/admin_pipeline/rewrite_runs.py — AA-1305: a tour rewrite run lives on the server (start, read, stop).
# The run itself: services/content_generation/s1_rewrite_run.py. One tour alone keeps POST /admin/run-tour-async.

from typing import Annotated, Literal, Optional
from uuid import UUID

from fastapi import Header, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from api.routers.admin import verify_admin_secret
from api.routers.admin_pipeline._publish import hold_for_approval_of, request_actor
from api.routers.admin_pipeline._shared import _MASTER_TENANT_ID, TourRunRequest, router
from services.content_generation import s1_daily_cap, s1_rewrite_run
from shared import settings as _run_settings
from shared.jobs import run_slots

# The most the setting may ever be (its definition); the value in force is checked in the route.
_TOURS_BOUND = int(_run_settings.definition(s1_rewrite_run.MAX_TOURS_SETTING).max_value)


class RewriteRunStart(BaseModel):
    client_key: UUID = Field(description="Made by the page once per start; sending it again returns the same run")
    tour_ids: Annotated[list[UUID], Field(min_length=1, max_length=_TOURS_BOUND)]
    seo_mode: Literal["standard", "aggressive", "minimal"] = "standard"
    brand_identity_id: Optional[UUID] = None
    brand_name: Optional[str] = Field(None, max_length=200)


def _may_stop_any(request: Request) -> bool:
    """A person may stop their own run; whoever publishes without approval (and the machine) may stop any run."""
    return not hold_for_approval_of(request)


async def _run_out(request: Request, run_id: str) -> dict:
    found = await s1_rewrite_run.views(request.app.state.pool, [run_id], actor=request_actor(request),
                                       may_stop_any=_may_stop_any(request))
    if not found:
        raise HTTPException(status_code=404, detail={"code": "run_not_found", "message": "This run was not found."})
    return found[0]


def _run_payload(body: RewriteRunStart, request: Request, actor: str) -> dict:
    """What every tour's job carries: the same payload run-tour-async writes (the approval rule and who started it
    come from the verified caller, never from the body)."""
    req = TourRunRequest(tour_id="", batch_id="", tenant_id=_MASTER_TENANT_ID, seo_mode=body.seo_mode,
                         brand_name=body.brand_name,
                         brand_identity_id=str(body.brand_identity_id) if body.brand_identity_id else None)
    return {**req.model_dump(exclude={"review_id", "reason_code", "tour_id", "batch_id"}),
            "hold_for_approval": hold_for_approval_of(request), "started_by": actor}


@router.post("/s1/runs", summary="Start a tour rewrite run (every tour is queued on the server, all or none)")
async def start_rewrite_run(body: RewriteRunStart, request: Request, x_admin_secret: str = Header(None)):
    """AA-1305: queues every chosen tour in one transaction and answers 202 with the run. The same ``client_key`` again
    returns the run that exists (``created`` false). 422 ``too_many_tours`` over the setting; 409 ``tours_refused`` with
    the reason of each tour (``in_progress``, ``locked``, ``not_available``); 409 ``daily_ai_limit`` as on every S1
    path. A refused run queues nothing."""
    verify_admin_secret(x_admin_secret)
    pool, actor = request.app.state.pool, request_actor(request)
    run = s1_rewrite_run.RunRequest(
        client_key=str(body.client_key), tour_ids=tuple(dict.fromkeys(str(t) for t in body.tour_ids)), actor=actor,
        base=_run_payload(body, request, actor))
    try:
        # A retry of a start that went through is answered before the limits: its own tours already used them.
        created = not await s1_rewrite_run.existing(pool, run)
        if created:
            s1_rewrite_run.check_size(len(run.tour_ids), (await s1_rewrite_run.limits())["max_tours"])
            async with s1_daily_cap.reserve(pool, request, len(run.tour_ids)) as (_decision, db):
                created = await s1_rewrite_run.start(db, run, fallback_batch=_MASTER_TENANT_ID)
    except s1_rewrite_run.RunRefused as e:
        raise HTTPException(status_code=e.status, headers={"X-Error-Code": e.detail["code"]}, detail=e.detail) from None
    return JSONResponse(status_code=202, content={"created": created, "run": await _run_out(request, run.run_id)})


@router.get("/s1/runs", summary="The rewrite runs of the page (going, newest, own newest) and the limits in force")
async def list_rewrite_runs(request: Request, x_admin_secret: str = Header(None)):
    verify_admin_secret(x_admin_secret)
    return {"limits": await s1_rewrite_run.limits(),
            "runs": await s1_rewrite_run.current(request.app.state.pool, actor=request_actor(request),
                                                 may_stop_any=_may_stop_any(request))}


@router.post("/s1/runs/{run_id}/stop", summary="Stop a rewrite run: waiting tours are cancelled, running ones finish")
async def stop_rewrite_run(run_id: UUID, request: Request, x_admin_secret: str = Header(None)):
    verify_admin_secret(x_admin_secret)
    run = await _run_out(request, str(run_id))
    if not (run["mine"] or _may_stop_any(request)):
        raise HTTPException(status_code=403, headers={"X-Error-Code": "not_your_run"}, detail={
            "code": "not_your_run", "message": "Only the person who started this run, or a content lead, may stop it."})
    stopped = await run_slots.stop_waiting(request.app.state.pool, str(run_id))
    s1_rewrite_run.logger.info("s1_rewrite_run_stopped", run_id=str(run_id), stopped=stopped,
                               actor=request_actor(request))
    return {"stopped": stopped, "run": await _run_out(request, str(run_id))}
