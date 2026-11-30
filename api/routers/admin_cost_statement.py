"""AA-1197 slice 3 — AI & spend › Spend › Statement: the monthly cost statement of the whole system
(api/services/cost_statement.py; frontend app/admin/spend/CostStatement.tsx).

  GET /admin/cost-statement/{month}        the statement as JSON: each AWS account's stored bill (latest revision),
                                           the vendor rows of the system's own ledgers, the fixed plans, totals per
                                           basis and the grand total, what was left out and why.        spend.read
  GET /admin/cost-statement/{month}/csv    the same as CSV (no AWS account ID in the file).              spend.read
  GET /admin/cost-statement/{month}/pdf    the same as PDF (api/services/bill_pdf.render_statement).     spend.read

Never calls AWS or a vendor. A future month is 422. Included in main.py without an include prefix (staff_policy reads
the route template from scope["route"].path).
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Path, Request, Response

from api.core.staff_authz import staff_policy
from api.routers.admin import verify_admin_secret
from api.services import aws_bills, bill_pdf, cost_statement

router = APIRouter(prefix="/admin/cost-statement", tags=["admin-cost-statement"],
                   dependencies=[Depends(verify_admin_secret), Depends(staff_policy)])

_MONTH = Path(..., pattern=r"^\d{4}-\d{2}$")


async def _statement(request: Request, month: str) -> dict:
    try:
        first = aws_bills.parse_month(month)
    except ValueError:
        raise HTTPException(status_code=422, detail="month must be YYYY-MM")
    try:
        return await cost_statement.statement(request.app.state.pool, first)
    except ValueError:
        raise HTTPException(status_code=422, detail="a future month has no statement")


def _file(content: bytes | str, media_type: str, name: str) -> Response:
    return Response(content=content, media_type=media_type,
                    headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"})


@router.get("/{month}", summary="Monthly cost statement: AWS bills + system ledger vendors + fixed plans (JSON)")
async def get_statement(request: Request, month: str = _MONTH) -> dict:
    return await _statement(request, month)


@router.get("/{month}/csv", summary="Monthly cost statement as CSV")
async def get_statement_csv(request: Request, month: str = _MONTH) -> Response:
    st = await _statement(request, month)
    return _file(cost_statement.statement_csv(st), "text/csv; charset=utf-8", f"cost-statement-{st['month']}.csv")


@router.get("/{month}/pdf", summary="Monthly cost statement as PDF")
async def get_statement_pdf(request: Request, month: str = _MONTH) -> Response:
    st = await _statement(request, month)
    return _file(bill_pdf.render_statement(st), "application/pdf", f"cost-statement-{st['month']}.pdf")
