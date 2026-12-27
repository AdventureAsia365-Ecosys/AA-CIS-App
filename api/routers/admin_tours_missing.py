"""AA-1316 — GET /admin/tours-missing-data: which live tours miss data, by country, most gaps first.

  GET /admin/tours-missing-data?country=&item=&page=&page_size=   content.read
      the count of every missing-data item in the scope, the countries, and one page of the tours

Role-gated like the tour workspace it links to (GET /admin/tour-workspace/{key}): no POLICY entry, so ``staff_policy``
asks ``content.read``; the reference price items only for a caller with ``reference_price.read``. Read only. The rules
and the assembly: api/services/tours_missing.py.
"""
from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from api.core.staff_authz import staff_policy
from api.routers.admin import verify_admin_secret
from api.routers.admin_tour_workspace import reads_reference_price
from api.schemas.tours_missing import ToursMissingResponse
from api.services import tours_missing as TM

router = APIRouter(prefix="/admin/tours-missing-data", tags=["admin-tours-missing"],
                   dependencies=[Depends(verify_admin_secret)])


@router.get("", response_model=ToursMissingResponse,
            summary="Live tours that miss data: counts per country and item, then the tours, most gaps first")
async def get_tours_missing(request: Request, country: Optional[str] = Query(None, max_length=80),
                            item: Optional[str] = Query(None, max_length=64),
                            # technical-constant: request bounds; a page past the end answers the last page, and the
                            # page_size bound equals MAX_PAGE_SIZE of frontend/lib/toursMissing.ts (the CSV asks for it)
                            page: int = Query(1, ge=1, le=10000), page_size: int = Query(50, ge=1, le=200),
                            principal: Any = Depends(staff_policy)) -> dict:
    state = request.app.state
    try:
        report = await TM.report(state.pool, getattr(state, "redis", None))
        return TM.view(report, reference_price_read=reads_reference_price(principal), country=country or None,
                       item=item or None, page=page, page_size=page_size)
    except TM.ReportUnavailable as e:
        raise HTTPException(status_code=503, detail=str(e)) from None
    except TM.UnknownItem:
        raise HTTPException(status_code=422, detail="item is not a missing-data item you can filter by") from None
