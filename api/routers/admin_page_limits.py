"""AA-1255 — ``GET /admin/page-limits``: the limits in force the CIS admin forms show and check before they send.

One read for every page: the two least reason lengths, the view-as minutes, and the size of one call of the review
assign, the claim accept and the AI batch, and the highest cost cap of a batch. The policy values are settings (shared/admin_limits.py); the call sizes are
the constants of the modules that enforce them, sent so that no page keeps a copy. The API checks every one of them
again. Numbers only, no database read, no secret: every signed-in staff role may read it (staff_authz.POLICY asks for the
capability every role holds).
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Header

from api.core import view_as
from api.core.staff_authz import staff_policy
from api.routers.admin import verify_admin_secret
from services.ground_truth import review as claim_review
from services.llm_batch import consumers
from services.quality import review_assignment
from shared import admin_limits

router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(staff_policy)])


def page_limits() -> dict:
    return {
        "reason": {"min": admin_limits.reason_min(), "high_impact_min": admin_limits.high_impact_reason_min()},
        "view_as": {"min_minutes": view_as.MIN_MINUTES, "default_minutes": admin_limits.view_as_default_minutes(),
                    "max_minutes": admin_limits.view_as_max_minutes()},
        "review": {"assign_max": review_assignment.MAX_BULK, "claim_accept_max": claim_review.MAX_BULK},
        "ai_batch": {"max_tours": consumers.MAX_TOURS, "max_cap_usd": admin_limits.batch_cap_max_usd()},
    }


@router.get("/page-limits", summary="The limits in force the admin forms show (reason lengths, view-as minutes, "
                                    "call sizes)")
async def get_page_limits(x_admin_secret: str = Header(None)) -> dict:
    verify_admin_secret(x_admin_secret)
    return page_limits()
