"""AA-1436 slice 1 — GET /admin/tour-workspace/{key}: the read-only tour workspace (one page per tour).

  GET /admin/tour-workspace/{key}   summary, days, places, photos, prices, supplier, channels, history and the
                                    "missing data" list of one tour; ``key`` is the catalog key (or a source tour
                                    id). Capability: content.read

Role-gated like the tour editor's reads: no POLICY entry, so ``staff_policy`` asks ``content.read`` (OPEN_READ,
api/core/staff_authz.py), as for GET /admin/tours/{tour_id}/detail. The reference price
is returned only to a caller with ``reference_price.read`` (the Reference prices page's readers); agency names only
for the tenants the caller's scope reaches (api/core/tenant_scope.py), as in the content workspace impact box.
Nothing here writes: the page's edit buttons open the existing editors. Assembly: api/services/tour_workspace.py.
"""
from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Request

from api.core.staff_authz import REFERENCE_PRICE_READ, staff_policy
from api.core.tenant_scope import tenant_scope_filter
from api.routers.admin import verify_admin_secret
from api.services import tour_workspace as TW

router = APIRouter(prefix="/admin/tour-workspace", tags=["admin-tour-workspace"],
                   dependencies=[Depends(verify_admin_secret)])


def reads_reference_price(principal: Optional[Any]) -> bool:
    """The machine (no principal, or a machine principal) and every role holding ``reference_price.read``."""
    if principal is None or getattr(principal, "is_machine", False):
        return True
    return REFERENCE_PRICE_READ in principal.perms


@router.get("/{key}", summary="The read-only workspace of one tour (by catalog key) with its missing data")
async def get_tour_workspace(key: str, request: Request, principal: Any = Depends(staff_policy)) -> dict:
    from services.photos.sync import public_base

    pool = request.app.state.pool
    try:
        async with pool.acquire() as conn:
            visible = await tenant_scope_filter(request, conn)
    except Exception:  # noqa: BLE001 — scope unreadable: counts only, no agency names
        visible = frozenset()
    try:
        return await TW.build_workspace(pool, key, reference_price_read=reads_reference_price(principal),
                                        visible=visible, photo_base=public_base())
    except TW.TourNotFound:
        raise HTTPException(status_code=404, detail="Tour not found") from None
