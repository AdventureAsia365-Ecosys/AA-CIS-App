"""AA-941 (card CRM-13a, screen S-01) — Platform › Tenants › Agencies (CRM): the AA admin L1 console of the partner CRM.

Each route mirrors one ``crm.ops.v1`` route and relays it with the signed-in staff member's own WORKFORCE access token
(api/services/crm_console.py). The CRM decides who may do what (cis-admin or crm-platform-admin read, only
crm-platform-admin writes) and returns only L1 data (no trip, pipeline or revenue keys; its ops serializer allow-list).

  GET  /admin/platform/crm/console                                   {can_write} (+ CIS ``environment``)
  GET  /admin/platform/crm/agencies?cursor=&limit=                   agency page        -> GET  /tenants
  POST /admin/platform/crm/agencies                                  create an agency   -> POST /tenants
  GET  /admin/platform/crm/agencies/{tid}                            one agency         -> GET  /tenants/{tid}
  GET  …/agencies/{tid}/usage | entitlements | data-requests | members | jobs
  POST …/agencies/{tid}/lock | unlock | owner-invite | data-requests | owner-recovery
  POST …/agencies/{tid}/owner-invite/withdraw | delete                    (S263, crm.ops.v1 1.8)
  POST …/agencies/{tid}/owner-recovery/{rid}/complete
  POST …/agencies/{tid}/members/{mid}/deactivate
  PUT  …/agencies/{tid}/entitlements-allowed | insights-opt-out
  POST …/agencies/{tid}/jobs/{jid}/retry

Staff policy (api/core/staff_authz.py): GETs tenant.read, writes tenant.write (admin role; the read-only viewer is
refused on every write). AA-1035 R2 close-out (root ADR 0019 d4): the desk roles read their book too (tenant.book.read;
usage and entitlements tenant.book.account.read, customer_success only). Their {tenant_id} reads pass
require_tenant_scope; the agency list is filtered here to the caller's scope (defence in depth: the CRM itself serves
a desk caller only the tenants CIS reports for that identity through tenant.membership.v1 getStaffTenantScope, since
the staff member's own token reaches the CRM and a header CIS added could be forged).
Included in main.py WITHOUT an include prefix (staff_policy reads the route template).
Request bodies are passed on as JSON objects without a CIS model: the CRM validates them (``extra="forbid"``) and its
422/409 codes reach the page as they are. Bodies are never logged (the owner invite carries an e-mail address).
"""
from __future__ import annotations

import os
import uuid
from typing import Any, Optional

from fastapi import APIRouter, Body, Depends, Query, Request
from fastapi.responses import JSONResponse

from api.core import e2e_tenant_writes
from api.core.staff_authz import staff_policy
from api.core.tenant_scope import TENANT_SCOPED, tenant_scope_filter
from api.routers.admin import verify_admin_secret
from api.services import crm_console
from api.services.platform_apps import relay_authorization

router = APIRouter(prefix="/admin/platform/crm", tags=["admin-crm-console"],
                   dependencies=[Depends(verify_admin_secret), Depends(staff_policy)])

_MAX_BODY_KEYS = 20


async def _relay(request: Request, method: str, path: str, *, json: Any = None,
                 params: Optional[dict[str, Any]] = None) -> JSONResponse:
    if isinstance(json, dict) and len(json) > _MAX_BODY_KEYS:
        return JSONResponse({"detail": "body_too_large", "message": "Too many fields."}, status_code=422)
    status, body = await crm_console.crm_ops_call(method, path, relay_authorization(request), json=json,
                                                  params=params)
    return JSONResponse(body, status_code=status)


def _t(tenant_id: uuid.UUID) -> str:
    return f"/tenants/{tenant_id}"


# ── reads ───────────────────────────────────────────────────────────────────────────────────────

@router.get("/console", summary="What the S-01 page may show (can_write) for this staff member")
async def console(request: Request):
    status, body = await crm_console.crm_ops_call("GET", "/console", relay_authorization(request))
    if status == 200:
        # CIS's own environment: the create dialog forces "synthetic" outside prod (the CRM refuses otherwise).
        body = {**body, "environment": os.getenv("ENVIRONMENT", "dev")}
    return JSONResponse(body, status_code=status)


@router.get("/agencies", summary="The CRM agencies (keyset page)")
async def list_agencies(request: Request, cursor: Optional[str] = Query(None, max_length=64),
                        limit: int = Query(50, ge=1, le=200)):
    status, body = await crm_console.crm_ops_call("GET", "/tenants", relay_authorization(request),
                                                  params={"cursor": cursor, "limit": limit})
    if status == 200 and isinstance(body.get("items"), list):
        async with request.app.state.pool.acquire() as conn:
            allowed = await tenant_scope_filter(request, conn)
        if allowed is not None:   # AA-1035: a desk role sees its book only (the CRM filters as well)
            body = {**body, "items": [i for i in body["items"]
                                      if isinstance(i, dict) and str(i.get("tenant_id")) in allowed]}
    return JSONResponse(body, status_code=status)


@router.get("/agencies/{tenant_id}", summary="One CRM agency", dependencies=TENANT_SCOPED)
async def get_agency(request: Request, tenant_id: uuid.UUID):
    return await _relay(request, "GET", _t(tenant_id))


@router.get("/agencies/{tenant_id}/usage", summary="Usage meters of one agency", dependencies=TENANT_SCOPED)
async def get_usage(request: Request, tenant_id: uuid.UUID):
    return await _relay(request, "GET", f"{_t(tenant_id)}/usage")


@router.get("/agencies/{tenant_id}/entitlements", summary="Plan, seats, allowed features, insights opt-out",
            dependencies=TENANT_SCOPED)
async def get_entitlements(request: Request, tenant_id: uuid.UUID):
    return await _relay(request, "GET", f"{_t(tenant_id)}/entitlements")


@router.get("/agencies/{tenant_id}/data-requests", summary="Agency export / deletion requests",
            dependencies=TENANT_SCOPED)
async def get_data_requests(request: Request, tenant_id: uuid.UUID):
    return await _relay(request, "GET", f"{_t(tenant_id)}/data-requests")


@router.get("/agencies/{tenant_id}/members", summary="Member ids, roles, statuses, pending owner recovery",
            dependencies=TENANT_SCOPED)
async def get_members(request: Request, tenant_id: uuid.UUID):
    return await _relay(request, "GET", f"{_t(tenant_id)}/members")


@router.get("/agencies/{tenant_id}/jobs", summary="Failed jobs of one agency (last 7 days)", dependencies=TENANT_SCOPED)
async def get_jobs(request: Request, tenant_id: uuid.UUID):
    return await _relay(request, "GET", f"{_t(tenant_id)}/jobs")


# ── writes (the CRM requires crm-platform-admin and a ticket reference) ──────────────────────────────

@router.post("/agencies", summary="Create a CRM agency (201; an existing id is 409 tenant_exists)")
async def create_agency(request: Request, payload: dict[str, Any] = Body(...)):
    # AA-1467 (A10h-2): the Dev-only E2E owner creates the CRM agency of a synthetic CIS tenant only.
    await e2e_tenant_writes.refuse_e2e_owner_real_crm_tenant(request, payload.get("tenant_id"),
                                                             event="crm_console_e2e_owner_refused")
    return await _relay(request, "POST", "/tenants", json=payload)


@router.post("/agencies/{tenant_id}/lock", summary="Lock an agency", dependencies=TENANT_SCOPED)
async def lock(request: Request, tenant_id: uuid.UUID, payload: dict[str, Any] = Body(...)):
    return await _relay(request, "POST", f"{_t(tenant_id)}/lock", json=payload)


@router.post("/agencies/{tenant_id}/unlock", summary="Unlock an agency", dependencies=TENANT_SCOPED)
async def unlock(request: Request, tenant_id: uuid.UUID, payload: dict[str, Any] = Body(...)):
    return await _relay(request, "POST", f"{_t(tenant_id)}/unlock", json=payload)


@router.post("/agencies/{tenant_id}/owner-invite", summary="Invite the first owner (empty agency only)",
             dependencies=TENANT_SCOPED)
async def owner_invite(request: Request, tenant_id: uuid.UUID, payload: dict[str, Any] = Body(...)):
    # AA-1467 (A10h-2): the Dev-only E2E owner invites the first owner of a synthetic CIS tenant's agency only.
    await e2e_tenant_writes.refuse_e2e_owner_real_crm_tenant(request, tenant_id, event="crm_console_e2e_owner_refused")
    return await _relay(request, "POST", f"{_t(tenant_id)}/owner-invite", json=payload)


@router.post("/agencies/{tenant_id}/owner-invite/withdraw",
             summary="Withdraw the first-owner invitation AA sent (pending, or claimed and not accepted)",
             dependencies=TENANT_SCOPED)
async def owner_invite_withdraw(request: Request, tenant_id: uuid.UUID, payload: dict[str, Any] = Body(...)):
    return await _relay(request, "POST", f"{_t(tenant_id)}/owner-invite/withdraw", json=payload)


@router.post("/agencies/{tenant_id}/delete",
             summary="Delete a synthetic (test) agency without members or travellers (typed name + ticket)",
             dependencies=TENANT_SCOPED)
async def delete_test_agency(request: Request, tenant_id: uuid.UUID, payload: dict[str, Any] = Body(...)):
    return await _relay(request, "POST", f"{_t(tenant_id)}/delete", json=payload)


@router.post("/agencies/{tenant_id}/data-requests", summary="Raise an export / deletion request",
             dependencies=TENANT_SCOPED)
async def raise_data_request(request: Request, tenant_id: uuid.UUID, payload: dict[str, Any] = Body(...)):
    return await _relay(request, "POST", f"{_t(tenant_id)}/data-requests", json=payload)


@router.post("/agencies/{tenant_id}/owner-recovery", summary="Start an owner recovery (14 days)",
             dependencies=TENANT_SCOPED)
async def open_recovery(request: Request, tenant_id: uuid.UUID, payload: dict[str, Any] = Body(...)):
    return await _relay(request, "POST", f"{_t(tenant_id)}/owner-recovery", json=payload)


@router.post("/agencies/{tenant_id}/owner-recovery/{request_id}/complete",
             summary="Complete a due owner recovery",
             dependencies=TENANT_SCOPED)
async def complete_recovery(request: Request, tenant_id: uuid.UUID, request_id: uuid.UUID,
                            payload: Optional[dict[str, Any]] = Body(None)):
    return await _relay(request, "POST", f"{_t(tenant_id)}/owner-recovery/{request_id}/complete", json=payload)


@router.post("/agencies/{tenant_id}/members/{member_id}/deactivate", summary="Disable a member",
             dependencies=TENANT_SCOPED)
async def deactivate_member(request: Request, tenant_id: uuid.UUID, member_id: uuid.UUID,
                            payload: Optional[dict[str, Any]] = Body(None)):
    return await _relay(request, "POST", f"{_t(tenant_id)}/members/{member_id}/deactivate", json=payload)


@router.put("/agencies/{tenant_id}/entitlements-allowed", summary="Allow features (the owner switches on)",
            dependencies=TENANT_SCOPED)
async def put_entitlements_allowed(request: Request, tenant_id: uuid.UUID, payload: dict[str, Any] = Body(...)):
    return await _relay(request, "PUT", f"{_t(tenant_id)}/entitlements-allowed", json=payload)


@router.put("/agencies/{tenant_id}/insights-opt-out", summary="Insights opt-out on the owner's request",
            dependencies=TENANT_SCOPED)
async def put_insights_opt_out(request: Request, tenant_id: uuid.UUID, payload: dict[str, Any] = Body(...)):
    return await _relay(request, "PUT", f"{_t(tenant_id)}/insights-opt-out", json=payload)


@router.post("/agencies/{tenant_id}/jobs/{job_id}/retry", summary="Re-queue one failed job", dependencies=TENANT_SCOPED)
async def retry_job(request: Request, tenant_id: uuid.UUID, job_id: uuid.UUID,
                    payload: dict[str, Any] = Body(...)):
    return await _relay(request, "POST", f"{_t(tenant_id)}/jobs/{job_id}/retry", json=payload)
