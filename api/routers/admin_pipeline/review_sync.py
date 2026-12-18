# api/routers/admin_pipeline/review_sync.py — AA-1302 (S315): the Review Queue's "updating TripPlanner / Booking /
# agencies" line.
"""Routes (prefix /admin, POLICY in api/core/staff_authz.py: an unlisted GET, content.read):

  GET /review-queue/sync   {state, published, since, run}: how many tours approved from the Review Queue the tour sync
                           check (services/tour_sync/, AA-1428) has not proved in step yet (services/quality/review_tabs
                           .sync). ``state``: ``in_step`` (nothing waits), ``updating`` (no run passed since),
                           ``not_in_step`` (a run after them found data out of step), ``unknown`` (no check tables).

Read only; no model call, nothing written.
"""
from __future__ import annotations

from fastapi import Header, Request

from api.routers.admin import verify_admin_secret
from api.routers.admin_pipeline._shared import router
from api.routers.admin_pipeline.review import _REVIEW_TENANT_ID
from services.quality import review_tabs


@router.get("/review-queue/sync", summary="Tours approved in the Review Queue that the tour sync check has not proved")
async def admin_review_queue_sync(request: Request, x_admin_secret: str = Header(None)) -> dict:
    verify_admin_secret(x_admin_secret)
    async with request.app.state.pool.acquire() as conn:
        return await review_tabs.sync(conn, _REVIEW_TENANT_ID)
