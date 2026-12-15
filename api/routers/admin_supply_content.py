"""AA-835 — /admin/supply-content: the review of the customer content CIS writes for Booking hotels and services.

  GET  /admin/supply-content                                          entities, filter by content_status / type
  GET  /admin/supply-content/status                                   the Booking feed: cursor, lag, last error,
                                                                      draft jobs, LLM cost today
  GET  /admin/supply-content/{entity_id}                              facts (read-only), versions, the open draft,
                                                                      its diff against the published (or last
                                                                      reviewed) version, photos, the Booking path
  POST /admin/supply-content/{entity_id}/versions                     an edit: a new human draft     content.write
  POST /admin/supply-content/{entity_id}/versions/{vid}/publish       approve and publish            review.act
  POST /admin/supply-content/{entity_id}/versions/{vid}/reject        reject a draft                 review.act
  POST /admin/supply-content/{entity_id}/unpublish                    hide it from Booking           review.act
                                                                      (AA-1393: never a custom role without
                                                                      content.publish, 403 approval_required)
  POST /admin/supply-content/{entity_id}/draft                        queue a new LLM draft (paid)   content.write
  POST /admin/supply-content/{entity_id}/versions/{vid}/send          AA-1407 PR 3: send the open    content.write
                                                                      draft for approval (an audit
                                                                      row; 409 checks_not_passed)
  POST /admin/supply-content/{entity_id}/versions/{vid}/withdraw      take the send back (409        content.write
                                                                      not_sent)

Publishing also passes the two-person gate of tour content (AA-1151; ``cis.content.publish_two_person``, Platform ›
Settings, off on Dev by default): with the switch on, a caller without ``content.publish`` gets 403
``two_person_required`` and the author of a human version 403 ``same_person``; an LLM draft has no human author.
Writes need the capability in api/core/staff_authz.py POLICY (content, reviewer and admin hold both; the viewer none,
READ_ONLY_ROLES). Reads are open to every staff role. Publish answers 409 (photo_rights) when a photo of the version
has no usage rights in Booking or is not copied, 409 (outdated) when the facts changed after the version was written.
The rules live in services/supply_content/review.py (also used for ECS-exec evidence runs).
"""
from __future__ import annotations

from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from pydantic import BaseModel, Field

from api.core.staff_authz import staff_policy
from api.routers.admin_pipeline._publish import (enforce_publish_gate, hold_for_approval_of, publish_refusal_of,
                                                 refusal_fields, request_actor)
from api.services import content_publish_gate as publish_gate
from api.routers.admin import verify_admin_secret
from services.acp_shared.audit_log import write_audit_log
from services.content_generation import send_marks
from services.supply_content import review

router = APIRouter(prefix="/admin/supply-content", tags=["admin-supply-content"],
                   dependencies=[Depends(verify_admin_secret), Depends(staff_policy)])

STATUSES = ("draft", "in_review", "published", "stale", "unpublished")
UNPUBLISH_APPROVAL_MESSAGE = ("Your staff role sends content changes for approval: an administrator or a content lead "
                              "takes content off Booking.")


class SupplyPhotoIn(BaseModel):
    media_id: str = Field(..., max_length=64)
    caption: Optional[str] = Field(None, max_length=400)
    alt: Optional[str] = Field(None, max_length=400)


class SupplyContentVersionIn(BaseModel):
    description: str = Field(..., min_length=1, max_length=review.MAX_DESCRIPTION_CHARS)
    highlights: list[str] = Field(default_factory=list, max_length=5)
    good_to_know: list[str] = Field(default_factory=list, max_length=3)
    photos: list[SupplyPhotoIn] = Field(default_factory=list, max_length=review.MAX_LIST)
    based_on_version_id: Optional[UUID] = None


class SupplyReviewNote(BaseModel):
    note: Optional[str] = Field(None, max_length=1000)


def _actor(user_id: Optional[str], role: Optional[str]) -> str:
    return f"staff:{(user_id or role or 'unknown').strip()[:80]}"


def _raise(e: review.ReviewError):
    raise HTTPException(status_code=e.status, detail=e.detail())


@router.get("", summary="Supply content entities")
async def list_supply_content(request: Request,
                              status: Optional[str] = Query(None, pattern="^(" + "|".join(STATUSES) + ")$"),
                              entity_type: Optional[str] = Query(None, pattern="^(hotel|service)$"),
                              has_draft: Optional[bool] = Query(
                                  None, description="true: only entities with an open draft (any content status); "
                                                    "false: only entities without one"),
                              limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0)):
    return await review.list_entities(request.app.state.pool, status=status, entity_type=entity_type,
                                      has_draft=has_draft, limit=limit, offset=offset)


@router.get("/status", summary="The Booking supply feed: cursor, lag, last error, draft jobs, cost today")
async def supply_feed_status(request: Request):
    return await review.feed_status(request.app.state.pool)


@router.get("/{entity_id}", summary="One entity: facts, versions, open draft and its diff, photos")
async def get_supply_content(entity_id: UUID, request: Request):
    """AA-1407: besides the detail, whether the caller's buttons would be refused: ``publish_refusal`` /
    ``publish_refusal_message`` (Publish of the open draft), ``republish_refusal`` (Publish again of the published
    version), ``unpublish_refusal`` / ``unpublish_refusal_message`` (Unpublish). The same gates as the routes; null
    when the call would pass (or there is nothing to publish)."""
    pool = request.app.state.pool
    try:
        detail = await review.get_detail(pool, str(entity_id))
    except review.ReviewError as e:
        _raise(e)
    async with pool.acquire() as conn:
        draft, published = detail.get("current_draft"), detail.get("published")
        republish = await _version_refusal(conn, request, str(entity_id), published)
        unpublish = publish_gate.APPROVAL_REQUIRED if hold_for_approval_of(request) else None
        if draft:
            # AA-1407 PR 3: the open draft's send mark and why Send would be refused now
            draft["sent_for_approval"] = await send_marks.view(conn, send_marks.SUPPLY, draft["id"])
            draft["send_problem"] = await review.send_problem(conn, str(entity_id), str(draft["id"]))
        return {**detail, **refusal_fields(await _version_refusal(conn, request, str(entity_id), draft)),
                "republish_refusal": republish, "unpublish_refusal": unpublish,
                "unpublish_refusal_message": UNPUBLISH_APPROVAL_MESSAGE if unpublish else None}


async def _version_refusal(conn, request: Request, entity_id: str, version: Optional[dict]) -> Optional[str]:
    """The publish route's gate for one version (its editors while the two-person switch is on), or None."""
    if not version:
        return None
    editors = (await review.version_editors(conn, entity_id, str(version["id"]))
               if await publish_gate.switch_on(conn) else [])
    return await publish_refusal_of(conn, request, editors=editors)


@router.post("/{entity_id}/versions", status_code=201, summary="An edit (a new human draft)")
async def create_supply_content_version(entity_id: UUID, body: SupplyContentVersionIn, request: Request,
                                        x_admin_user_id: Optional[str] = Header(None),
                                        x_admin_role: Optional[str] = Header(None)):
    data = body.model_dump()
    data["photos"] = [p.model_dump() for p in body.photos]
    data["based_on_version_id"] = str(body.based_on_version_id) if body.based_on_version_id else None
    async with request.app.state.pool.acquire() as conn:
        try:
            return await review.create_human_version(conn, str(entity_id), data,
                                                     actor=_actor(x_admin_user_id, x_admin_role))
        except review.ReviewError as e:
            _raise(e)


@router.post("/{entity_id}/versions/{version_id}/publish", summary="Approve and publish a version")
async def publish_supply_content(entity_id: UUID, version_id: UUID, request: Request,
                                 body: Optional[SupplyReviewNote] = None,
                                 x_admin_user_id: Optional[str] = Header(None),
                                 x_admin_role: Optional[str] = Header(None)):
    async with request.app.state.pool.acquire() as conn:
        # AA-1151: the two-person rule of tour content applies to supply content too (no extra read while it is off);
        # AA-1393: so does the custom-role rule (a custom role without content.publish never publishes).
        editors = (await review.version_editors(conn, str(entity_id), str(version_id))
                   if await publish_gate.switch_on(conn) else [])
        await enforce_publish_gate(conn, request, editors=editors)
        sent = await send_marks.publish_note(conn, send_marks.SUPPLY, str(version_id))
        try:
            out = await review.publish(conn, str(entity_id), str(version_id),
                                       actor=_actor(x_admin_user_id, x_admin_role), note=body.note if body else None)
        except review.ReviewError as e:
            _raise(e)
        if sent is not None:
            # AA-1407 PR 3: the publish of a sent draft says whether it is the text that was sent
            await write_audit_log(conn, tenant_id=None, actor=request_actor(request),
                                  action="supply_content.sent_draft_published", resource_type=send_marks.RESOURCE,
                                  resource_id=send_marks.resource_id(send_marks.SUPPLY, version_id),
                                  details={"entity_id": str(entity_id), "version_id": str(version_id), **sent})
        return out


@router.post("/{entity_id}/versions/{version_id}/send", summary="Send the open draft for approval (never publishes)")
async def send_supply_content(entity_id: UUID, version_id: UUID, request: Request):
    """AA-1407 PR 3: mark the entity's open draft as sent for approval (one audit row, services/content_generation/
    send_marks.py); an approver finds it on Today. 409 ``checks_not_passed`` (:func:`review.send_problem`); a draft
    already sent and unchanged answers ``already_sent``."""
    actor = request_actor(request)
    async with request.app.state.pool.acquire() as conn:
        async with conn.transaction():
            try:
                problem = await review.send_problem(conn, str(entity_id), str(version_id))
            except review.ReviewError as e:
                _raise(e)
            if problem is not None:
                raise HTTPException(status_code=409, headers={"X-Error-Code": send_marks.CHECKS_NOT_PASSED},
                                    detail=problem)
            out = await send_marks.send(conn, kind=send_marks.SUPPLY, item_id=str(version_id), actor=actor,
                                        details={"entity_id": str(entity_id)})
        mark = await send_marks.view(conn, send_marks.SUPPLY, str(version_id))
    return {"entity_id": str(entity_id), "version_id": str(version_id), "already_sent": out["already_sent"],
            "sent_for_approval": mark}


@router.post("/{entity_id}/versions/{version_id}/withdraw", summary="Take a send for approval back")
async def withdraw_supply_content(entity_id: UUID, version_id: UUID, request: Request):
    """AA-1407 PR 3: one audit row; 409 ``not_sent`` when the version is not sent."""
    actor = request_actor(request)
    async with request.app.state.pool.acquire() as conn:
        async with conn.transaction():
            if not await send_marks.withdraw(conn, kind=send_marks.SUPPLY, item_id=str(version_id), actor=actor,
                                             details={"entity_id": str(entity_id)}):
                raise HTTPException(status_code=409, headers={"X-Error-Code": send_marks.NOT_SENT}, detail={
                    "code": send_marks.NOT_SENT, "message": "This draft was not sent for approval"})
    return {"entity_id": str(entity_id), "version_id": str(version_id), "withdrawn": True, "sent_for_approval": None}


@router.post("/{entity_id}/versions/{version_id}/reject", summary="Reject a draft")
async def reject_supply_content(entity_id: UUID, version_id: UUID, request: Request,
                                body: Optional[SupplyReviewNote] = None,
                                x_admin_user_id: Optional[str] = Header(None),
                                x_admin_role: Optional[str] = Header(None)):
    async with request.app.state.pool.acquire() as conn:
        try:
            return await review.reject(conn, str(entity_id), str(version_id),
                                       actor=_actor(x_admin_user_id, x_admin_role), note=body.note if body else None)
        except review.ReviewError as e:
            _raise(e)


@router.post("/{entity_id}/unpublish", summary="Hide the content from Booking (rows kept)")
async def unpublish_supply_content(entity_id: UUID, request: Request, x_admin_user_id: Optional[str] = Header(None),
                                   x_admin_role: Optional[str] = Header(None)):
    if hold_for_approval_of(request):   # AA-1393: taking content off Booking is a publishing decision too
        raise HTTPException(status_code=403, headers={"X-Error-Code": publish_gate.APPROVAL_REQUIRED},
                            detail={"code": publish_gate.APPROVAL_REQUIRED, "message": UNPUBLISH_APPROVAL_MESSAGE})
    async with request.app.state.pool.acquire() as conn:
        try:
            return await review.unpublish(conn, str(entity_id), actor=_actor(x_admin_user_id, x_admin_role))
        except review.ReviewError as e:
            _raise(e)


@router.post("/{entity_id}/draft", status_code=202, summary="Queue a new LLM draft (paid, capped)")
async def request_supply_content_draft(entity_id: UUID, request: Request,
                                       x_admin_user_id: Optional[str] = Header(None),
                                       x_admin_role: Optional[str] = Header(None)):
    async with request.app.state.pool.acquire() as conn:
        try:
            return await review.request_draft(conn, str(entity_id), actor=_actor(x_admin_user_id, x_admin_role))
        except review.ReviewError as e:
            _raise(e)
