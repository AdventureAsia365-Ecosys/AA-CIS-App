# api/routers/admin_pipeline/review_assign.py — AA-1368: the Review Queue's reviewer and due date (assign one or many
# rows, the reviewer picker). The decision audit of approve / reject lives in review.py; the rules in
# services/quality/review_assignment.py.
"""AA-1368 routes (both need review.act, staff_authz.POLICY):

  GET  /admin/review-queue/reviewers   the active staff who may review (review.act), the default reviewer first, and
                                       the due date a new assignment gets (setting cis.content.review.due_days)
  POST /admin/review-queue/assign      assign pending rows to one reviewer with a due date: the listed ``review_ids``
                                       (at most 500) or, with ``all_unassigned``, every unassigned pending row of the
                                       page's policy filter. No ``assignee_id`` = the default reviewer; no ``due_date``
                                       = the setting. Closed rows are skipped. One audit row (review.assigned).
"""
from datetime import date, datetime, timezone
from typing import Optional

from fastapi import Header, HTTPException, Request
from pydantic import BaseModel, Field

from api.core.tenant_scope import staff_id_of
from api.routers.admin import verify_admin_secret
from api.routers.admin_pipeline._shared import _is_uuid, logger, router


class AssignBody(BaseModel):
    review_ids: list[str] = Field(default_factory=list, max_length=500)
    all_unassigned: bool = False
    # the page's policy filter for all_unassigned (all | elephant_riding | none)
    policy: Optional[str] = None
    assignee_id: Optional[str] = None
    # the due day (ICT); the deadline is its end. None = today + cis.content.review.due_days
    due_date: Optional[date] = None


@router.get("/review-queue/reviewers", summary="Staff who may review, the default first, and the default due date")
async def admin_review_reviewers(request: Request, x_admin_secret: str = Header(None)):
    verify_admin_secret(x_admin_secret)
    from services.quality import review_assignment as ra

    async with request.app.state.pool.acquire() as conn:
        people = await ra.reviewers(conn)
    now = datetime.now(timezone.utc)
    return {"reviewers": people, "due_days": ra.due_days(), "default_due_at": ra.default_due_at(now).isoformat(),
            "default_choice": ra.default_reviewer_choice()}


async def _unassigned_ids(conn, policy: Optional[str]) -> list[str]:
    from api.routers.admin_pipeline.review import _REVIEW_TENANT_ID, _check_review_queue_filters, _review_queue_where
    from services.quality import review_assignment as ra

    _check_review_queue_filters("pending", "all", None if policy in (None, "all") else policy)
    where, params, _fw, _fp = _review_queue_where(_REVIEW_TENANT_ID, status="pending",
                                                  policy=None if policy == "all" else policy)
    rows = await conn.fetch(f"""
        SELECT rq.id::text AS id FROM silver_aa_internal.review_queue rq
          JOIN silver_aa_internal.raw_tours rt ON rt.tour_id = rq.tour_id
         WHERE {" AND ".join(where)} AND rq.assigned_to IS NULL
         ORDER BY rq.created_at LIMIT {ra.MAX_BULK}
    """, *params)
    return [r["id"] for r in rows]


def _due_at(body: AssignBody, now: datetime) -> datetime:
    from services.quality import review_assignment as ra

    if body.due_date is None:
        return ra.default_due_at(now)
    if body.due_date < ra.ict_day(now):
        raise HTTPException(status_code=422, detail="due_date must be today or later (Vietnam time)")
    return ra.end_of_day(body.due_date)


@router.post("/review-queue/assign", summary="Assign Review Queue rows to a reviewer with a due date")
async def admin_review_assign(body: AssignBody, request: Request, x_admin_secret: str = Header(None)):
    verify_admin_secret(x_admin_secret)
    from services.quality import review_assignment as ra

    if not body.all_unassigned and not body.review_ids:
        raise HTTPException(status_code=422, detail="give review_ids or all_unassigned")
    bad = [i for i in body.review_ids if not _is_uuid(i)]
    if bad:
        raise HTTPException(status_code=422, detail="every review id must be a UUID")
    if body.assignee_id is not None and not _is_uuid(body.assignee_id):
        raise HTTPException(status_code=422, detail="assignee_id must be a UUID")
    now = datetime.now(timezone.utc)
    due_at = _due_at(body, now)
    actor = f"admin:{staff_id_of(request) or 'unknown'}"
    async with request.app.state.pool.acquire() as conn:
        people = await ra.reviewers(conn)
        if body.assignee_id is None:
            who = next((p for p in people if p["is_default"]), None)
            if who is None:
                raise HTTPException(status_code=409, detail="no default reviewer: choose a reviewer")
        else:
            who = next((p for p in people if p["id"] == body.assignee_id), None)
            if who is None:
                raise HTTPException(status_code=422, detail="the reviewer is not an active staff member who may review")
        ids = list(body.review_ids)
        if body.all_unassigned:
            ids = list(dict.fromkeys(ids + await _unassigned_ids(conn, body.policy)))[:ra.MAX_BULK]
        changed = await ra.assign(conn, ids, assignee_id=who["id"], due_at=due_at, actor=actor) if ids else []
    logger.info("review_assigned", count=len(changed), skipped=len(ids) - len(changed), assignee=who["id"])
    return {"assigned": len(changed), "skipped": len(ids) - len(changed), "review_ids": changed,
            "assignee": {"id": who["id"], "name": who["name"]}, "due_at": due_at.isoformat()}
