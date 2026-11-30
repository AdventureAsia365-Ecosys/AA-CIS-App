"""AA-1197 slice 1 (CIS 502) — AI & spend › Spend › Monthly bills: the monthly AWS bill of each ecosystem account
(api/services/aws_bills.py; frontend app/admin/spend/AwsBills.tsx).

  GET  /admin/aws-bills                                 every account with its stored months (latest revision),
                                                        totals and status, and the refresh settings.     spend.read
  GET  /admin/aws-bills/{account_key}/{month}           one bill with its lines (by service, by billing
                                                        entity); ?revision= for an older revision.        spend.read
  GET  /admin/aws-bills/{account_key}/{month}/csv       the CSV of the stored bill (lines + totals + status
                                                        + fetched_at), built on the server, no AWS call.  spend.read
  POST /admin/aws-bills/refresh                         queue job kind aws_bill_refresh now (about 0.04 USD;
                                                        optional months + correction).                  spend.write
  POST /admin/aws-bills/{account_key}/{month}/close     close (freeze) a final month: the built-in admin role
                                                        only, a verified company sign-in, audited.       spend.write

Reads never call AWS. Before CIS 502 is applied every route answers 503 "not migrated". Included in main.py without an
include prefix (staff_policy reads the route template from scope["route"].path).
"""
from __future__ import annotations

from typing import Optional

import structlog
from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from api.core.cognito_session import require_cognito_session
from api.core.staff_authz import staff_policy
from api.core.tenant_scope import principal_of, staff_id_of
from api.routers.admin import verify_admin_secret
from api.services import aws_bills

logger = structlog.get_logger()

router = APIRouter(prefix="/admin/aws-bills", tags=["admin-aws-bills"],
                   dependencies=[Depends(verify_admin_secret), Depends(staff_policy)])

_ACCOUNT = Path(..., pattern=r"^[a-z][a-z0-9_]{0,31}$")
_MONTH = Path(..., pattern=r"^\d{4}-\d{2}$")
CLOSE_NEEDS_ADMIN = "Only an administrator can close a month's AWS bill"
NOT_MIGRATED = "The monthly AWS bills are not set up yet (database migration pending)"


def _month(value: str):
    try:
        return aws_bills.parse_month(value)
    except ValueError:
        raise HTTPException(status_code=422, detail="month must be YYYY-MM")


class AwsBillRefreshBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    months: Optional[list[str]] = Field(None, min_length=1, max_length=24)
    correction: bool = False


@router.get("", summary="Monthly AWS bill per account: stored months, totals, status (no AWS call)")
async def list_bills(request: Request) -> dict:
    try:
        return await aws_bills.list_bills(request.app.state.pool)
    except aws_bills.BillsUnavailable:
        raise HTTPException(status_code=503, detail=NOT_MIGRATED)


@router.post("/refresh", summary="Queue a refresh of the monthly AWS bills from Cost Explorer (about 0.04 USD)")
async def refresh_bills(request: Request, body: Optional[AwsBillRefreshBody] = None) -> dict:
    from services.jobs import aws_bill_refresh_job as job
    from shared.jobs.registry import enqueue

    payload: dict = {"trigger": "manual"}
    if body is not None and body.months:
        for m in body.months:
            _month(m)
        payload.update(months=body.months, correction=body.correction)
    staff = staff_id_of(request)
    job_id, created = await enqueue(request.app.state.pool, job.KIND, payload,
                                    created_by=f"admin:{staff}" if staff else "admin")
    return {"job_id": job_id, "created": created, "kind": job.KIND}


@router.get("/{account_key}/{month}", summary="One month's AWS bill of an account with its lines (no AWS call)")
async def get_bill(request: Request, account_key: str = _ACCOUNT, month: str = _MONTH,
                   revision: Optional[int] = Query(None, ge=1)) -> dict:
    try:
        return await aws_bills.get_bill(request.app.state.pool, account_key, _month(month), revision)
    except LookupError:
        raise HTTPException(status_code=404, detail="no stored bill for this account and month")
    except aws_bills.BillsUnavailable:
        raise HTTPException(status_code=503, detail=NOT_MIGRATED)


@router.get("/{account_key}/{month}/csv", summary="CSV of one stored monthly AWS bill (lines, totals, status)")
async def get_bill_csv(request: Request, account_key: str = _ACCOUNT, month: str = _MONTH,
                       revision: Optional[int] = Query(None, ge=1)) -> Response:
    try:
        bill = await aws_bills.get_bill(request.app.state.pool, account_key, _month(month), revision)
    except LookupError:
        raise HTTPException(status_code=404, detail="no stored bill for this account and month")
    except aws_bills.BillsUnavailable:
        raise HTTPException(status_code=503, detail=NOT_MIGRATED)
    name = f"aws-bill-{account_key}-{bill['month']}-r{bill['revision']}-{bill['status']}.csv"
    return Response(content=aws_bills.bill_csv(bill), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"})


@router.post("/{account_key}/{month}/close", summary="Close (freeze) a final month's AWS bill (administrator, audited)",
             dependencies=[Depends(require_cognito_session)])
async def close_bill(request: Request, account_key: str = _ACCOUNT, month: str = _MONTH) -> dict:
    principal = principal_of(request)
    if principal.role != "admin":
        logger.warning("aws_bill_close_refused", role=principal.role, account_key=account_key)
        raise HTTPException(status_code=403, detail=CLOSE_NEEDS_ADMIN)
    staff = staff_id_of(request)
    actor = f"admin:{staff}" if staff else "admin"
    try:
        return await aws_bills.close_month(request.app.state.pool, account_key, _month(month), actor)
    except LookupError:
        raise HTTPException(status_code=404, detail="no stored bill for this account and month")
    except aws_bills.BillStateConflict as e:
        raise HTTPException(status_code=409, detail={
            "code": f"bill_{e.status}",
            "message": ("this month is already closed" if e.status == "closed"
                        else "only a final month can be closed; this one is still estimated")})
    except aws_bills.BillsUnavailable:
        raise HTTPException(status_code=503, detail=NOT_MIGRATED)
