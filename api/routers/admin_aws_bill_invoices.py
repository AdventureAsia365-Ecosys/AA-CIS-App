"""AA-1277 (S301, CIS 514) — the reseller invoice of a month's AWS bill (AI & spend › Spend › Monthly bills, the bill
drawer's Invoice panel; logic in api/services/aws_bill_invoices.py).

  GET  /admin/aws-bills/{account_key}/{month}/invoices                      every invoice of the month (no PDF
                                                                            bytes), the one the bill links, the
                                                                            Cost Explorer estimate        spend.read
  GET  /admin/aws-bills/{account_key}/{month}/invoices/{invoice_id}/pdf     the stored PDF as JSON + base64 (the
                                                                            API Gateway is not binary safe) spend.read
  POST /admin/aws-bills/{account_key}/{month}/invoices                      record an invoice (number, date, amount
                                                                            USD, PDF): an open proposal   spend.write
  POST /admin/aws-bills/{account_key}/{month}/invoices/{invoice_id}/approve the maker-checker approval: the invoice
                                                                            becomes the month's figure    spend.write
  POST /admin/aws-bills/{account_key}/{month}/invoices/{invoice_id}/reject  reject (a note), or withdraw one's own
                                                                                                          spend.write
Every write: the built-in admin role and a verified company sign-in (Cognito), like closing a month (AA-1197); the
actor is ``admin:<staff id>``; each write is audited in its transaction. Included in main.py without an include prefix
(staff_policy reads the route template from scope["route"].path).
"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Path, Request
from pydantic import BaseModel, ConfigDict, Field

from api.core.cognito_session import require_cognito_session
from api.core.staff_authz import staff_policy
from api.routers.admin import verify_admin_secret
from api.routers.admin_aws_bills import _ACCOUNT, _MONTH, _actor, _month, _require_admin
from api.services import aws_bill_invoices as invoices

router = APIRouter(prefix="/admin/aws-bills", tags=["admin-aws-bills"],
                   dependencies=[Depends(verify_admin_secret), Depends(staff_policy)])

_INVOICE = Path(..., ge=1, le=2**62)


class AwsBillInvoiceBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    invoice_number: str = Field(..., max_length=200)
    invoice_date: str = Field(..., max_length=10)
    amount_usd: str | float = Field(...)
    pdf_base64: str = Field(..., max_length=7_200_000)
    pdf_filename: Optional[str] = Field(None, max_length=400)
    note: Optional[str] = Field(None, max_length=2000)


class AwsBillInvoiceDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    note: Optional[str] = Field(None, max_length=2000)


def _http(e: invoices.InvoiceRefused) -> HTTPException:
    return HTTPException(status_code=e.status, detail={"code": e.code, "message": e.detail})


def _writer(request: Request, event: str) -> str:
    _require_admin(request, event)
    return _actor(request)


@router.get("/{account_key}/{month}/invoices", summary="Reseller invoices of one account's month (no PDF bytes)")
async def list_invoices(request: Request, account_key: str = _ACCOUNT, month: str = _MONTH) -> dict:
    try:
        return await invoices.list_invoices(request.app.state.pool, account_key, _month(month), _actor(request))
    except invoices.InvoiceRefused as e:
        raise _http(e)


@router.get("/{account_key}/{month}/invoices/{invoice_id}/pdf",
            summary="The stored PDF of one reseller invoice, as base64 in JSON")
async def invoice_pdf(request: Request, account_key: str = _ACCOUNT, month: str = _MONTH,
                      invoice_id: int = _INVOICE) -> dict:
    try:
        return await invoices.invoice_pdf(request.app.state.pool, account_key, _month(month), invoice_id)
    except invoices.InvoiceRefused as e:
        raise _http(e)


@router.post("/{account_key}/{month}/invoices", summary="Record a reseller invoice for a month (administrator)",
             dependencies=[Depends(require_cognito_session)])
async def propose_invoice(request: Request, body: AwsBillInvoiceBody, account_key: str = _ACCOUNT,
                          month: str = _MONTH) -> dict:
    actor = _writer(request, "aws_bill_invoice_propose_refused")
    try:
        return await invoices.propose(request.app.state.pool, account_key, _month(month), body.model_dump(), actor)
    except invoices.InvoiceRefused as e:
        raise _http(e)


@router.post("/{account_key}/{month}/invoices/{invoice_id}/approve",
             summary="Approve a recorded invoice: it becomes the month's official figure (administrator)",
             dependencies=[Depends(require_cognito_session)])
async def approve_invoice(request: Request, account_key: str = _ACCOUNT, month: str = _MONTH,
                          invoice_id: int = _INVOICE, body: Optional[AwsBillInvoiceDecision] = None) -> dict:
    actor = _writer(request, "aws_bill_invoice_decide_refused")
    try:
        return await invoices.decide(request.app.state.pool, account_key, _month(month), invoice_id, actor, True,
                                     body.note if body else None)
    except invoices.InvoiceRefused as e:
        raise _http(e)


@router.post("/{account_key}/{month}/invoices/{invoice_id}/reject",
             summary="Reject a recorded invoice (a note), or withdraw one's own (administrator)",
             dependencies=[Depends(require_cognito_session)])
async def reject_invoice(request: Request, account_key: str = _ACCOUNT, month: str = _MONTH,
                         invoice_id: int = _INVOICE, body: Optional[AwsBillInvoiceDecision] = None) -> dict:
    actor = _writer(request, "aws_bill_invoice_decide_refused")
    try:
        return await invoices.decide(request.app.state.pool, account_key, _month(month), invoice_id, actor, False,
                                     body.note if body else None)
    except invoices.InvoiceRefused as e:
        raise _http(e)
