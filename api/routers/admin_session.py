"""AA-1127 C3 — the staff session's own access hint for the admin shell.

  GET /admin/session   {role, read_only, reason, content_publish}: may this session change data at all, and does its
                       tour content publish go through? (UI hint, $0; one settings read for one case, below)

Before this route only the AI gateway page knew that a session is read-only (its own GET /admin/ai-gateway/access),
so every other page showed run and paid buttons to the Dev E2E admin, whose role cookie says "admin" but whose every
write the server refuses (403 ``e2e_read_only``, api/core/staff_identity.py). The admin shell reads this once per
session (react-query, 5 min) and hands the answer to the kit (``ReadOnlyProvider`` in app/_kit/core/ReadOnly.tsx);
pages hide their write controls with ``useReadOnly()`` / ``WriteOnly``. It is a hint: the server still refuses every
write it must (staff_authz.denial_reason), whatever the page shows.

``read_only`` is true for a read-only role (staff_authz.READ_ONLY_ROLES, the viewer) and for a Dev-only E2E
identity (``e2e_read_only``), the A10b identity included: its few allow-listed writes (e2e_staff.E2E_ALLOWED_WRITES)
are page-specific and the pages that offer them do not read this hint. ``reason`` says which ("role" | "e2e" |
"view_as" | null); AA-1157: "view_as" for an owner's read-only "view as a lower role" session.

AA-1407: ``content_publish`` is how the content publish gate (api/services/content_publish_gate.py) treats this
session, for the list pages that show Approve / Make current per row: ``publishes``, ``approval_required`` (a custom
role without content.publish, whatever the switch; no DB read) or ``two_person_required`` (no content.publish while
cis.content.publish_two_person is on: the one case that reads the switch, in the caller's pool). null for a session
that holds neither content.publish nor review.act (its pages hide the buttons by capability). ``same_person`` is per
item and never decided here: the item payloads carry ``publish_refusal``. A display hint only: the routes decide.

Every staff role may call it (capability notifications.read, the shell-level read every role holds). The router is
included without an include prefix (staff_policy reads the route template from scope["route"].path).
"""
from __future__ import annotations

from typing import Literal, Optional

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from api.core import staff_roles
from api.core.staff_authz import CONTENT_PUBLISH, READ_ONLY_ROLES, REVIEW_ACT, StaffPrincipal, staff_policy
from api.routers.admin import verify_admin_secret
from api.services import content_publish_gate as gate

router = APIRouter(prefix="/admin/session", tags=["admin-session"],
                   dependencies=[Depends(verify_admin_secret), Depends(staff_policy)])


ContentPublish = Literal["publishes", "approval_required", "two_person_required"]


class SessionHint(BaseModel):
    role: Optional[str] = None
    read_only: bool
    reason: Optional[Literal["role", "e2e", "view_as"]] = None
    content_publish: Optional[ContentPublish] = None


def content_publish_needs_switch(principal: StaffPrincipal) -> bool:
    """Does this caller's mode depend on cis.content.publish_two_person (review.act without content.publish, not a
    custom role)? Only then does the route read the switch."""
    perms = set(principal.perms)
    return (REVIEW_ACT in perms and CONTENT_PUBLISH not in perms
            and not staff_roles.is_custom_code(principal.role))


def content_publish_mode(principal: StaffPrincipal, switch: bool = False) -> Optional[ContentPublish]:
    """AA-1407: the session-level answer of gate.refusal without an author (pure). ``switch`` is read by the caller
    only when :func:`content_publish_needs_switch`."""
    perms = set(principal.perms)
    if gate.needs_approval(perms, staff_roles.is_custom_code(principal.role)):
        return "approval_required"
    if CONTENT_PUBLISH in perms:
        return "publishes"
    if REVIEW_ACT not in perms:
        return None
    return "two_person_required" if switch else "publishes"


def session_hint(principal: StaffPrincipal) -> SessionHint:
    """The hint for one caller (pure; tests/unit/test_aa1127_session_hint.py)."""
    if principal.view_as_session:
        # AA-1157: an owner's "view as a lower role" session (the role is the view role): every write is refused.
        return SessionHint(role=principal.role, read_only=True, reason="view_as")
    if principal.role in READ_ONLY_ROLES:
        return SessionHint(role=principal.role, read_only=True, reason="role")
    if principal.e2e_read_only:
        return SessionHint(role=principal.role, read_only=True, reason="e2e")
    return SessionHint(role=principal.role, read_only=False)


@router.get("", response_model=SessionHint,
            summary="This staff session: may it change data at all? (admin shell hint, $0)")
async def get_session(request: Request, principal: StaffPrincipal = Depends(staff_policy)) -> SessionHint:
    switch = False
    if content_publish_needs_switch(principal):
        async with request.app.state.pool.acquire() as conn:
            switch = await gate.switch_on(conn)
    return session_hint(principal).model_copy(update={"content_publish": content_publish_mode(principal, switch)})
