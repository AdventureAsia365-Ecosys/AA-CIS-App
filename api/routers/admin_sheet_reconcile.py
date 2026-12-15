"""AA-1415 (S314) — GET /admin/sheet-reconcile: the content team's tour sheets next to the tours in CIS (admin page
AA Catalogue › Sheet reconcile, /admin/upload/reconcile).

  GET /admin/sheet-reconcile   counts per country (in the sheets, in CIS, matched, off sale, missing, only in CIS,
                               removal list still active) and one row per tour with its status, reason code, differing
                               fields and the sheet file name / tab / row

Read only. Like the other reads of the Upload pages it has no POLICY entry: every content.read role (staff_authz).
``status`` is ``no_sheet_data`` until sheet records have been published to storage (200, not an error); 503 when they
cannot be read. The page builds its CSV from the same rows. See api/services/sheet_reconcile_view.py.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse

from api.core.staff_authz import staff_policy
from api.services import sheet_reconcile_view

router = APIRouter(prefix="/admin", tags=["admin-sheet-reconcile"], dependencies=[Depends(staff_policy)])


@router.get("/sheet-reconcile", summary="The content team's sheet tours reconciled with the tours in CIS")
async def get_sheet_reconcile(request: Request):
    try:
        view = await sheet_reconcile_view.load_view(request.app.state.pool)
    except sheet_reconcile_view.SheetDataUnavailable as e:
        raise HTTPException(status_code=503, detail=str(e))
    return JSONResponse(view, headers={"Cache-Control": "private, no-store"})
