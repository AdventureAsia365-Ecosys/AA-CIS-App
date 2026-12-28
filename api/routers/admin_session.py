"""AA-1127 C3 — the staff session's own access hint for the admin shell.

  GET /admin/session   {role, read_only, reason, content_publish, tabs}: may this session change data at all, does its
                       tour content publish go through, and which admin tabs does its role see? (UI hint, $0, no DB
                       read since AA-1429; the tabs come from the settings reader's 30 s snapshot)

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
session, for the list pages that show Approve / Make current per row: ``publishes`` (holds content.publish) or
``approval_required`` (AA-1429: a staff role without content.publish that holds review.act or content.write,
built-in or custom, and any custom role without content.publish as since AA-1393, whatever the switch). No DB read:
since AA-1429 the two-person switch no longer changes the session-level answer (``two_person_required`` stays in the
contract, never returned for a staff session). null for any other session (its pages hide the buttons by capability).
``same_person`` is per item and never decided here: the item payloads carry ``publish_refusal``. A display hint only:
the routes decide.

AA-1431: ``tabs`` is the tab list of this session's role (api/core/role_tabs.py, setting ``cis.platform.role_tabs``;
an owner's view-as session gets the view role's list), null when the role is not narrowed (admin, a custom role).
AA-1110: the business owner gets every tab but those of ``cis.platform.business_owner_hidden_tabs``. The
admin shell hides every menu entry, bottom-bar item and palette result outside it; the BFF page gate refuses the page.

Every staff role may call it (capability notifications.read, the shell-level read every role holds). The router is
included without an include prefix (staff_policy reads the route template from scope["route"].path).
"""
from __future__ import annotations

from typing import Literal, Optional

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from api.core import role_tabs, staff_roles
from api.core.staff_authz import (CONTENT_PUBLISH, CONTENT_WRITE, READ_ONLY_ROLES, REVIEW_ACT, StaffPrincipal,
                                  staff_policy)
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
    tabs: Optional[list[str]] = None


def content_publish_mode(principal: StaffPrincipal) -> Optional[ContentPublish]:
    """AA-1407: the session-level answer of gate.refusal without an author (pure). AA-1429: a staff role without
    content.publish sends for approval whatever the switch, so no switch read is needed. A role that can write tour
    content (content.write) or act on reviews (review.act) is told who approves, so the hint keeps matching the gate
    for any role added later; a role that does neither never reaches a publish button and gets null."""
    perms = set(principal.perms)
    if not gate.needs_approval(perms, machine=principal.kind == "machine"):
        return "publishes" if CONTENT_PUBLISH in perms else None
    if staff_roles.is_custom_code(principal.role) or perms & {REVIEW_ACT, CONTENT_WRITE}:   # custom: as since AA-1393
        return "approval_required"
    return None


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
    tabs = (role_tabs.tabs_for(principal.role, await role_tabs.session_matrix(principal))
            if principal.kind != "machine" else None)
    return session_hint(principal).model_copy(update={"content_publish": content_publish_mode(principal), "tabs": tabs})
