"""AA-1197 slice 1 (CIS 502) — AI & spend › Spend › Monthly bills: the monthly AWS bill of each ecosystem account
(api/services/aws_bills.py; frontend app/admin/spend/AwsBills.tsx).

  GET  /admin/aws-bills                                 every account with its stored months (latest revision),
                                                        totals and status, and the refresh settings.     spend.read
  GET  /admin/aws-bills/{account_key}/{month}           one bill with its lines (by service, by billing
                                                        entity); ?revision= for an older revision.        spend.read
  GET  /admin/aws-bills/{account_key}/{month}/csv       the CSV of the stored bill (lines + totals + status
                                                        + fetched_at), built on the server, no AWS call.  spend.read
  GET  /admin/aws-bills/{account_key}/{month}/pdf       the PDF of the stored bill (slice 3, api/services/
                                                        bill_pdf.py). A closed month is sealed (SHA-256 +
                                                        frozen label / account ID, CIS 503) at its close;
                                                        an administrator's download seals it when the close
                                                        could not; every download is compared, a mismatch
                                                        prints a warning on the PDF.                      spend.read
  POST /admin/aws-bills/refresh                         queue job kind aws_bill_refresh now (about 0.04 USD;
                                                        optional months, or backfill_from..backfill_to
                                                        to store every month once). spend.write; with correction
                                                        (re-fetch final / closed months, a closed one
                                                        becomes a new revision): the admin role and a
                                                        verified company sign-in, audited, like close.
  POST /admin/aws-bills/{account_key}/{month}/close     close (freeze) a final month: the built-in admin role
                                                        only, a verified company sign-in, audited.       spend.write
                                                        AA-1277: 409 bill_invoice_pending while a reseller
                                                        invoice proposal of the month is open (the invoice
                                                        routes: api/routers/admin_aws_bill_invoices.py).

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
from api.services import aws_bills, bill_pdf

logger = structlog.get_logger()

router = APIRouter(prefix="/admin/aws-bills", tags=["admin-aws-bills"],
                   dependencies=[Depends(verify_admin_secret), Depends(staff_policy)])

_ACCOUNT = Path(..., pattern=r"^[a-z][a-z0-9_]{0,31}$")
_MONTH = Path(..., pattern=r"^\d{4}-\d{2}$")
CLOSE_NEEDS_ADMIN = "Only an administrator can close or correct a month's AWS bill"
NOT_MIGRATED = "The monthly AWS bills are not set up yet (database migration pending)"
_CLOSE_CONFLICT = {"closed": "this month is already closed",
                   "invoice_pending": "a recorded invoice of this month waits for approval; approve or reject it first"}


def _actor(request: Request) -> str:
    staff = staff_id_of(request)
    return f"admin:{staff}" if staff else "admin"


def _seal_actor(request: Request) -> str:
    """The seal's generated_by: <staff role>:<staff id>."""
    principal, staff = principal_of(request), staff_id_of(request)
    return f"{principal.role}:{staff}" if staff else str(principal.role)


def _require_admin(request: Request, event: str) -> None:
    """Close and correction: the built-in admin role only (spend.write alone, e.g. ai_ops, is not enough)."""
    principal = principal_of(request)
    if principal.role != "admin":
        logger.warning(event, role=principal.role)
        raise HTTPException(status_code=403, detail=CLOSE_NEEDS_ADMIN)


def _backfill_range(body: "AwsBillRefreshBody") -> None:
    """422 unless from..to is a range of 1-24 past or current months."""
    try:
        n = len(aws_bills.backfill_months(aws_bills.parse_month(body.backfill_from or ""),
                                          aws_bills.parse_month(body.backfill_to or "")))
    except ValueError:
        raise HTTPException(status_code=422, detail="backfill needs from <= to, both YYYY-MM")
    if n > 24:
        raise HTTPException(status_code=422, detail="backfill covers at most 24 months")


def _month(value: str):
    try:
        return aws_bills.parse_month(value)
    except ValueError:
        raise HTTPException(status_code=422, detail="month must be YYYY-MM")


class AwsBillRefreshBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    months: Optional[list[str]] = Field(None, min_length=1, max_length=24)
    correction: bool = False
    backfill_from: Optional[str] = Field(None, pattern=r"^\d{4}-\d{2}$")   # store every month from..to once
    backfill_to: Optional[str] = Field(None, pattern=r"^\d{4}-\d{2}$")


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

    actor = _actor(request)
    payload: dict = {"trigger": "manual", "requested_by": actor}
    correction = bool(body is not None and body.correction)
    if correction:
        # A correction can replace what a closed (frozen) month shows: the same gate as closing a month.
        _require_admin(request, "aws_bill_correction_refused")
        require_cognito_session(request)
        if not body.months:
            raise HTTPException(status_code=422, detail="a correction names its months")
    months = [_month(m) for m in (body.months or [])] if body is not None else []
    if months:
        payload.update(months=body.months, correction=correction)
    elif body is not None and (body.backfill_from or body.backfill_to):
        _backfill_range(body)
        payload["backfill"] = {"from": body.backfill_from, "to": body.backfill_to}
    job_id, created = await enqueue(request.app.state.pool, job.KIND, payload, created_by=actor)
    if correction:
        await aws_bills.audit_correction_queued(request.app.state.pool, actor, months, job_id)
    return {"job_id": job_id, "created": created, "kind": job.KIND}


@router.get("/{account_key}/{month}", summary="One month's AWS bill of an account with its lines (no AWS call)")
async def get_bill(request: Request, account_key: str = _ACCOUNT, month: str = _MONTH,
                   revision: Optional[int] = Query(None, ge=1)) -> dict:
    bill = await _bill(request, account_key, month, revision)
    bill["pdf_seal"] = None
    if bill["status"] == "closed":   # rendered and compared on the server, never written here
        _, _, bill["pdf_seal"] = await bill_pdf.document(request.app.state.pool, bill)
    return bill


async def _bill(request: Request, account_key: str, month: str, revision: Optional[int]) -> dict:
    try:
        return await aws_bills.get_bill(request.app.state.pool, account_key, _month(month), revision)
    except LookupError:
        raise HTTPException(status_code=404, detail="no stored bill for this account and month")
    except aws_bills.BillsUnavailable:
        raise HTTPException(status_code=503, detail=NOT_MIGRATED)


@router.get("/{account_key}/{month}/pdf", summary="PDF of one stored monthly AWS bill (a closed month's is sealed)")
async def get_bill_pdf(request: Request, account_key: str = _ACCOUNT, month: str = _MONTH,
                       revision: Optional[int] = Query(None, ge=1)) -> Response:
    bill = await _bill(request, account_key, month, revision)
    # The close seals a month; an administrator's download is the fallback when it could not (no other role writes).
    seal_as = _seal_actor(request) if principal_of(request).role == "admin" else None
    printed, pdf, seal = await bill_pdf.document(request.app.state.pool, bill, seal_as=seal_as)
    if seal["state"] == "mismatch":
        pdf = bill_pdf.render_bill(printed, warning=bill_pdf.mismatch_warning(seal))
    name = f"aws-bill-{account_key}-{bill['month']}-r{bill['revision']}-{bill['status']}.pdf"
    headers = {"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store",
               "X-Pdf-Sha256": bill_pdf.sha256(pdf), "X-Pdf-Seal": seal["state"]}
    return Response(content=pdf, media_type="application/pdf", headers=headers)


@router.get("/{account_key}/{month}/csv", summary="CSV of one stored monthly AWS bill (lines, totals, status)")
async def get_bill_csv(request: Request, account_key: str = _ACCOUNT, month: str = _MONTH,
                       revision: Optional[int] = Query(None, ge=1)) -> Response:
    bill = await _bill(request, account_key, month, revision)
    name = f"aws-bill-{account_key}-{bill['month']}-r{bill['revision']}-{bill['status']}.csv"
    return Response(content=aws_bills.bill_csv(bill), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"})


@router.post("/{account_key}/{month}/close", summary="Close (freeze) a final month's AWS bill (administrator, audited)",
             dependencies=[Depends(require_cognito_session)])
async def close_bill(request: Request, account_key: str = _ACCOUNT, month: str = _MONTH) -> dict:
    _require_admin(request, "aws_bill_close_refused")
    actor = _actor(request)
    try:
        closed = await aws_bills.close_month(request.app.state.pool, account_key, _month(month), actor)
    except LookupError:
        raise HTTPException(status_code=404, detail="no stored bill for this account and month")
    except aws_bills.BillStateConflict as e:
        raise HTTPException(status_code=409, detail={
            "code": f"bill_{e.status}",
            "message": _CLOSE_CONFLICT.get(e.status, "only a final month can be closed; this one is still estimated")})
    except aws_bills.BillsUnavailable:
        raise HTTPException(status_code=503, detail=NOT_MIGRATED)
    closed["pdf_seal"] = await _seal_at_close(request, closed)
    return closed


async def _seal_at_close(request: Request, bill: dict) -> Optional[dict]:
    """Render and seal the PDF of a month just closed (best effort: the close itself is already committed; an
    unresolved account ID is not sealed, an administrator's later download seals it)."""
    try:
        _, _, seal = await bill_pdf.document(request.app.state.pool, bill, seal_as=_seal_actor(request))
        return seal
    except Exception as e:  # noqa: BLE001 — an administrator's download seals it instead
        logger.warning("aws_bill_pdf_seal_at_close_failed", account_key=bill.get("account_key"), error=repr(e)[:200])
        return None
