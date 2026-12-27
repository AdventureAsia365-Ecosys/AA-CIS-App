# api/routers/admin_pipeline/review_batch.py — AA-1410 follow-up (S312): approve the "would have published" rows in one
# click.
"""Routes (prefix /admin, POLICY in api/core/staff_authz.py):

  POST /review-queue/approve-batch   {review_ids}: approve, one by one, the pending Review Queue rows whose held S1 run
                                     the shadow auto-publish switch would have published
                                     (services/content_generation/s1_custom_role_auto.would_publish_sql: the decision
                                     is for the row's own version and nobody edited it since) (content.publish |
                                     review.act, the approve route's own capability).

A batch never approves what a single click could not: each row goes through the one approve route
(review.admin_approve_review: the publish gate and its two-person rule, the approve gate, the policy and human-attest
rules, the live-source claim, the grounding outcome and the reviewer's "sell" audit row). A role whose approval goes to
someone else (a custom role without content.publish; or two-person publishing on and no content.publish) is refused
once, before any row (403, the gate's code and message). A row that is not a current "would have published" row, or
that its approve refuses, answers its code; the others go on. One audit row ``review_queue.batch_approved`` names the
rows and their outcomes. No model call, no notification.
"""
from __future__ import annotations

from typing import Optional

from fastapi import Body, Header, HTTPException, Request
from pydantic import BaseModel, Field

from api.routers.admin import verify_admin_secret
from api.routers.admin_pipeline._publish import MASTER_TENANT_ID, publish_refusal_of, request_actor
from api.routers.admin_pipeline._shared import _is_uuid, logger, router
from api.routers.admin_pipeline.review import _REVIEW_MAX_PAGE_SIZE, admin_approve_review
from api.services import content_publish_gate as gate
from services.acp_shared.audit_log import write_audit_log
from services.content_generation import s1_custom_role_auto as auto

AUDIT_ACTION = "review_queue.batch_approved"
NOT_WOULD_PUBLISH = "not_would_publish"
NOT_WOULD_PUBLISH_MESSAGE = ("This row is not a held run that would have published (or its text changed since): "
                             "open it and approve it on its own")
# A role refused whatever the row (the editors of a row only matter for same_person, decided per row by the approve)
_REFUSED_FOR_EVERY_ROW = (gate.APPROVAL_REQUIRED, gate.TWO_PERSON_REQUIRED)


class ApproveBatchBody(BaseModel):
    # at most one page of the Review Queue (the rows the person ticked on it)
    review_ids: list[str] = Field(min_length=1, max_length=_REVIEW_MAX_PAGE_SIZE)


def _eligible_sql() -> str:
    return ("SELECT rq.id::text AS id FROM silver_aa_internal.review_queue rq "
            f"WHERE rq.id = ANY($1::uuid[]) AND rq.tenant_id = $2::uuid AND {auto.would_publish_sql('rq')}")


def _refusal_of(exc: HTTPException) -> tuple[str, str]:
    """(code, message) of an approve refusal, whatever shape its detail has."""
    detail = exc.detail
    code = (exc.headers or {}).get("X-Error-Code")
    if isinstance(detail, dict):
        return str(detail.get("code") or code or exc.status_code), str(detail.get("message") or detail)
    return str(code or exc.status_code), str(detail)


@router.post("/review-queue/approve-batch")
async def admin_approve_review_batch(request: Request, body: ApproveBatchBody = Body(...),
                                     x_admin_secret: str = Header(None)):
    """Approve the ticked "would have published" rows; ``results`` says, per row, approved or the refusal."""
    verify_admin_secret(x_admin_secret)
    ids = list(dict.fromkeys(i for i in body.review_ids if _is_uuid(i)))
    if not ids:
        raise HTTPException(status_code=422, detail="review_ids holds no Review Queue row id")
    pool = request.app.state.pool
    async with pool.acquire() as conn:
        code = await publish_refusal_of(conn, request)
        if code in _REFUSED_FOR_EVERY_ROW:
            raise HTTPException(status_code=403, headers={"X-Error-Code": code},
                                detail={"code": code, "message": gate.MESSAGES[code]})
        eligible = {r["id"] for r in await conn.fetch(_eligible_sql(), ids, MASTER_TENANT_ID)}
    results: list[dict] = []
    for review_id in ids:
        results.append(await _approve_one(review_id, request, x_admin_secret, eligible))
    approved = [r["review_id"] for r in results if r["approved"]]
    # approved and saved, but the publish to Master after it failed (the approve route answers exported: false)
    not_live = [r["review_id"] for r in results if r["approved"] and not r["exported"]]
    async with pool.acquire() as conn:
        await write_audit_log(conn, tenant_id=MASTER_TENANT_ID, actor=request_actor(request), action=AUDIT_ACTION,
                              resource_type="review_queue", resource_id=f"batch:{len(ids)}",
                              details={"approved": approved, "not_live": not_live, "rule_version": auto.RULE_VERSION,
                                       "refused": {r["review_id"]: r["code"] for r in results if not r["approved"]}})
    logger.info("review_batch_approved", requested=len(ids), approved=len(approved), not_live=len(not_live))
    return {"approved": len(approved), "refused": len(results) - len(approved), "not_live": len(not_live),
            "results": results}


async def _approve_one(review_id: str, request: Request, secret: Optional[str], eligible: set) -> dict:
    if review_id not in eligible:
        return {"review_id": review_id, "approved": False, "exported": False, "code": NOT_WOULD_PUBLISH,
                "message": NOT_WOULD_PUBLISH_MESSAGE}
    try:
        out = await admin_approve_review(review_id, request, None, secret)
    except HTTPException as exc:
        code, message = _refusal_of(exc)
        return {"review_id": review_id, "approved": False, "exported": False, "code": code, "message": message}
    ok = (out or {}).get("status") == "approved"
    return {"review_id": review_id, "approved": ok, "exported": ok and (out or {}).get("exported") is True,
            "code": None if ok else str((out or {}).get("status")), "message": None}
