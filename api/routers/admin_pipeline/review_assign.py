# api/routers/admin_pipeline/review_assign.py — AA-1368: the Review Queue's reviewer and due date (assign one or many
# rows, the reviewer picker). The decision audit of approve / reject lives in review.py; the rules in
# services/quality/review_assignment.py.
"""AA-1368 routes (both need review.act, staff_authz.POLICY):

  GET  /admin/review-queue/reviewers   the active staff who may review (review.act), the default reviewer first, and
                                       the due date a new assignment gets (setting cis.content.review.due_days)
  POST /admin/review-queue/assign      assign pending rows to one reviewer with a due date: the listed ``review_ids``
                                       (at most 500) or, with ``all_unassigned``, the unassigned pending rows of the
                                       page's view (its policy, country, score band and tour filters; the oldest 500
                                       per call, ``remaining`` says how many are left; the ``all`` view leaves the
                                       policy reviews out, AA-1404). No ``assignee_id`` = the
                                       default reviewer; no ``due_date`` = the setting (a picked day: today to a year
                                       ahead, ICT). Closed rows are skipped. One audit row (review.assigned).
"""
import datetime
from typing import Optional

from fastapi import Header, HTTPException, Request
from pydantic import BaseModel, Field

from api.core.tenant_scope import staff_id_of
from api.routers.admin import verify_admin_secret
from api.routers.admin_pipeline._shared import _is_uuid, logger, router


class AssignBody(BaseModel):
    review_ids: list[str] = Field(default_factory=list, max_length=500)
    all_unassigned: bool = False
    # the page's view for all_unassigned, the same filters as GET /admin/review-queue: policy (all |
    # elephant_riding | none), country, score band (all | critical | low | ok), tour
    policy: Optional[str] = None
    country: Optional[str] = None
    score: str = "all"
    tour_id: Optional[str] = None
    assignee_id: Optional[str] = None
    # the due day (ICT); the deadline is its end. None = today + cis.content.review.due_days
    due_date: Optional[datetime.date] = None


@router.get("/review-queue/reviewers", summary="Staff who may review, the default first, and the default due date")
async def admin_review_reviewers(request: Request, x_admin_secret: str = Header(None)):
    verify_admin_secret(x_admin_secret)
    from services.quality import review_assignment as ra

    async with request.app.state.pool.acquire() as conn:
        people = await ra.reviewers(conn)
    now = ra.utc_now()
    return {"reviewers": people, "due_days": ra.due_days(), "default_due_at": ra.default_due_at(now).isoformat(),
            "default_choice": ra.default_reviewer_choice()}


async def _unassigned_ids(conn, body: AssignBody) -> tuple[list[str], int]:
    """The unassigned pending rows of the page's view (the list route's WHERE, with ``assignee=none``): the oldest
    :data:`MAX_BULK` ids, and how many there are in all.

    AA-1404 (S311): the ``all`` view leaves the elephant-riding policy reviews out (``policy=none``): the daily pass
    routes them to the person who rewords them (services/quality/policy_reword.py). A policy row is assigned in bulk only from the ``elephant_riding``
    view, or by naming its ``review_ids``."""
    from api.routers.admin_pipeline.review import (
        _REVIEW_TENANT_ID, NO_POLICY_FILTER, _check_review_queue_filters, _review_queue_where,
    )
    from services.quality import review_assignment as ra

    policy = NO_POLICY_FILTER if body.policy in (None, "all") else body.policy
    _check_review_queue_filters("pending", body.score, policy)
    where, params, _fw, _fp = _review_queue_where(_REVIEW_TENANT_ID, status="pending", country=body.country or None,
                                                  score=body.score, tour_id=body.tour_id or None, policy=policy,
                                                  assignee="none")
    rows = await conn.fetch(f"""
        SELECT rq.id::text AS id, count(*) OVER () AS total FROM silver_aa_internal.review_queue rq
          JOIN silver_aa_internal.raw_tours rt ON rt.tour_id = rq.tour_id
         WHERE {" AND ".join(where)}
         ORDER BY rq.created_at LIMIT {ra.MAX_BULK}
    """, *params)
    return [r["id"] for r in rows], int(rows[0]["total"]) if rows else 0


def _due_at(body: AssignBody, now: datetime.datetime) -> datetime.datetime:
    from services.quality import review_assignment as ra

    if body.due_date is None:
        return ra.default_due_at(now)
    if body.due_date < ra.ict_day(now):
        raise HTTPException(status_code=422, detail="due_date must be today or later (Vietnam time)")
    if body.due_date > ra.latest_due_day(now):
        raise HTTPException(status_code=422, detail=f"due_date must be at most {ra.MAX_DUE_AHEAD_DAYS} days ahead")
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
    now = ra.utc_now()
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
        ids, in_view = list(body.review_ids), 0
        if body.all_unassigned:
            view_ids, in_view = await _unassigned_ids(conn, body)
            ids = list(dict.fromkeys(ids + view_ids))[:ra.MAX_BULK]
        changed = await ra.assign(conn, ids, assignee_id=who["id"], due_at=due_at, actor=actor) if ids else []
    remaining = max(0, in_view - len(changed))
    logger.info("review_assigned", count=len(changed), skipped=len(ids) - len(changed), remaining=remaining,
                assignee=who["id"])
    return {"assigned": len(changed), "skipped": len(ids) - len(changed), "review_ids": changed,
            # all_unassigned: the unassigned rows of the view this call did not reach (over the 500 cap)
            "remaining": remaining,
            "assignee": {"id": who["id"], "name": who["name"]}, "due_at": due_at.isoformat()}
