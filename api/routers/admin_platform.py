"""AA-883 (S241 GĐ2) + AA-816 C6 — Platform › People & access: the staff directory.

  GET   /admin/platform/staff                       every CIS staff account (shared.admin_users) + counts + viewer
  GET   /admin/platform/staff/{staff_id}            one account
  POST  /admin/platform/staff                       create (C6)
  PATCH /admin/platform/staff/{staff_id}/roles      CIS role, Booking grant and/or CRM roles (C6, AA-1031), or a
                                                    preset (AA-1155 T14: a shared.staff_role_preset code)
  POST  /admin/platform/staff/{staff_id}/disable    (C6)
  POST  /admin/platform/staff/{staff_id}/enable     (C6)
  POST  /admin/platform/staff/{staff_id}/sign-out   "reset": end every session, re-enable if disabled (C6)
  POST  /admin/platform/staff/{staff_id}/sync       retry the Cognito half after a 502 saved_cognito_pending (C6)
  POST  /admin/platform/staff/{staff_id}/reset-sign-in   AA-1373: authenticator off + signed out everywhere, for a
                                                    person who lost it (another owner, reason, audited; root ADR 0006e)
  POST  /admin/platform/staff/{staff_id}/invite     queue another invitation e-mail (S242; rate-limited, 429)
  PUT   /admin/platform/staff/{staff_id}/business-owner   set / clear the business-owner marker (AA-1155, owners only,
                                                    audited before and after)
  GET   /admin/platform/roles                       every app's staff roles: CIS built-in + custom, Booking built-in +
                                                    custom, the CRM staff groups, TripPlanner (AA-1155: the Staff
                                                    page pickers and the read-only Roles & permissions page)
  The CIS role editor and the preset editor (AA-1155 T13 / T14): api/routers/admin_platform_roles.py.

AA-1155 (spec tasks T9 / T10): the CIS role and the Booking role of a write may be a custom role code
(``custom_<name>``); every row carries ``custom_role`` (+ its ``custom_role_label``) and ``is_business_owner``.
``role`` stays the row's built-in role column (a custom holder's ``based_on``); the UI shows the custom role.

Invitation e-mail (S242, api/services/staff_invite.py): the create queues one by default (``send_invite``), in the
same transaction as the row; the worker sends it through SES. Every row carries ``last_invited_at`` (SES accepted),
``last_invite_requested_at``, ``last_invite_not_sent_at`` and the derived ``invite_status`` (sent / queued /
not_sent / null), all read from acp_shared.audit_log (no column).

Reads (AA-883): admin only, staff_policy staff.read (api/core/staff_authz.py POLICY); the BFF has the same rule
(frontend/lib/rbac.ts API_READ_RULES "platform"), the page is behind PAGE_RULES /admin/platform. password_hash and
the Cognito identity values are never selected; ``linked`` only says whether a Cognito identity is bound.

AA-1110 (root ADR 0006a A16): create, disable, enable, sync and invite are ``staff.add_lock``: an owner, or the business
owner (admin_users.is_business_owner) inside the limits of api/services/staff_delegate.py. Every other write stays
``staff.write``.

Writes (C6): staff.write = an owner (admin_users.is_owner) on a verified Cognito session (the staff bearer
middleware); a legacy password session, a forged x-admin-role or the machine gets 403 from staff_policy. The work
is in api/services/staff_directory.py (DB first, then Cognito; guards; audit). A Cognito failure after the DB
change answers 502 ``{"status": "saved_cognito_pending", ...}`` with the saved row; the owner retries with
``/sync`` (idempotent), or re-POSTs the same create.

CRM roles (AA-1031, shared.staff_crm_grant, migration 330): every row carries ``crm_roles`` (a list, in
staff_directory.CRM_ROLES order) and the list says ``crm_roles_available``. Before 330 is applied the reads use the
SELECT without the CRM column (``crm_roles`` is then ``[]`` and ``crm_roles_available`` false) and a write that sends
CRM roles answers 503.

The router is included without an include prefix (staff_policy reads the route template from
scope["route"].path, see staff_authz._route_template).
"""
from __future__ import annotations

import uuid
from typing import Any, Literal, Optional, Union

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from typing_extensions import Annotated

from api.core import e2e_staff, staff_roles, staff_view_as
from api.core.staff_authz import STAFF_ROLES, request_staff_identity, staff_policy
from api.core.staff_read_only import request_session_read_only
from api.routers.admin import verify_admin_secret
from api.services import (
    staff_custom_roles, staff_delegate, staff_directory, staff_invite, staff_presets, staff_sign_in_reset,
)
from api.services.staff_directory import CognitoDirectory, StaffDirectoryError, WriteResult, get_cognito

router = APIRouter(prefix="/admin/platform", tags=["admin-platform"],
                   dependencies=[Depends(verify_admin_secret), Depends(staff_policy)])

# The only fields a staff row returns. Selected explicitly (never `*`): password_hash, cognito_iss and cognito_sub
# stay out (``linked`` is derived in SQL).
STAFF_COLUMNS: tuple[str, ...] = (
    "id", "username", "role", "is_active", "created_at", "updated_at",
    "email", "display_name", "is_owner", "last_login_at", "linked", "booking_role", "crm_roles", "breakglass",
    "last_invited_at", "last_invite_requested_at", "last_invite_not_sent_at", "invite_status",
    "custom_role", "custom_role_label", "is_business_owner",   # AA-1155 (CIS 462)
)
_TIME_COLUMNS: tuple[str, ...] = (
    "created_at", "updated_at", "last_login_at", "last_invited_at", "last_invite_requested_at",
    "last_invite_not_sent_at",
)

_SELECT = (
    "SELECT u.id::text AS id, u.username, u.role::text AS role, u.is_active, u.created_at, u.updated_at, "
    "u.email, u.display_name, u.is_owner, u.last_login_at, (u.cognito_sub IS NOT NULL) AS linked, "
    "u.custom_role, sr.label AS custom_role_label, u.is_business_owner, "
    "g.role AS booking_role, " + staff_invite.SELECT_INVITE_COLUMNS + " "
    "FROM shared.admin_users u "
    "LEFT JOIN shared.staff_app_grant g ON g.admin_user_id = u.id AND g.app = 'booking' "
    "LEFT JOIN shared.staff_role sr ON sr.code = u.custom_role"
)
# AA-1031: the same SELECT with the CRM roles (migration 330), used once shared.staff_crm_grant exists.
_CRM_COLUMN = (
    "(SELECT coalesce(array_agg(c.role ORDER BY c.role), ARRAY[]::text[]) FROM shared.staff_crm_grant c "
    "WHERE c.admin_user_id = u.id) AS crm_roles, "
)
_SELECT_WITH_CRM = _SELECT.replace("g.role AS booking_role, ", "g.role AS booking_role, " + _CRM_COLUMN, 1)

# AA-1035 R2: staff_directory.CIS_ROLES / BOOKING_ROLES (root ADR 0019 d3; reviewer is no longer assignable).
# AA-1155: or a custom role code (staff_roles.CUSTOM_CODE_RE; the writer checks it is an active role).
CustomRoleCode = Annotated[str, StringConstraints(pattern=staff_roles.CUSTOM_CODE_RE.pattern)]
CisRole = Union[Literal["admin", "content_lead", "content", "tenant_qa", "customer_success", "support", "finance",
                        "ai_ops"], CustomRoleCode]
# AA-1150: content_creator is retired (staff_directory.RETIRED_BOOKING_ROLES): never granted again, Sync removes it.
BookingRole = Union[Literal["admin", "sales", "contracting", "finance"], CustomRoleCode]
CrmRole = Literal["platform_admin", "ops", "support"]
# AA-1155 T14: a preset is the code of a shared.staff_role_preset row (CIS 465); the writer checks it exists, is active
# and applies its rules (api/services/staff_presets.py).
Preset = Annotated[str, StringConstraints(pattern=staff_presets.PRESET_CODE_RE.pattern)]


async def _select_sql(conn: Any) -> tuple[str, bool]:
    """The staff SELECT for this database and whether it reads the CRM roles (AA-1031, migration 330 applied)."""
    available = await staff_directory.crm_grants_available(conn)
    return (_SELECT_WITH_CRM if available else _SELECT), available


def _staff_row(row: Any) -> dict:
    d = dict(row)
    out = {k: d.get(k) for k in STAFF_COLUMNS}
    out["invite_status"] = staff_invite.invite_status(out["last_invited_at"], out["last_invite_requested_at"],
                                                      out["last_invite_not_sent_at"])
    for key in _TIME_COLUMNS:
        value = out[key]
        out[key] = value.isoformat() if value is not None else None
    for key in ("is_active", "is_owner", "linked", "is_business_owner"):
        out[key] = bool(out[key])
    out["crm_roles"] = list(staff_directory.require_crm_roles(out["crm_roles"] or []))
    out["breakglass"] = staff_directory.is_breakglass(out["username"], out["email"])
    return out


def _viewer(request: Request) -> dict:
    """Who is looking, for the UI only (the backend re-checks every write): may this session write? ``can_add_lock``
    (AA-1110): the business owner without the owner flag, who gets the add / lock controls only; also the Dev-only E2E
    business owner (A10j), whose five writes are on its allow-list although its session is otherwise read-only."""
    identity = request_staff_identity(request)
    cognito = identity is not None and getattr(identity, "auth", None) == "cognito"
    is_owner = bool(cognito and getattr(identity, "is_owner", False))
    may_write = not request_session_read_only(request)
    marker = getattr(identity, "is_business_owner", False) and may_write
    add_lock = bool(cognito and not is_owner and getattr(identity, "role", None) == "admin"
                    and (marker or e2e_staff.has_add_lock(identity)))
    return {
        "auth": "cognito" if cognito else "legacy",
        "is_owner": is_owner,
        # AA-1215: an owner's view-as session (or any read-only session) is never offered a staff write.
        "can_write": is_owner and may_write,
        "can_add_lock": add_lock,
        "admin_id": getattr(identity, "admin_id", None) if cognito else None,
    }


@router.get("/staff", summary="CIS staff accounts")
async def list_staff(request: Request):
    pool = request.app.state.pool
    async with pool.acquire() as conn:
        select, crm_available = await _select_sql(conn)
        rows = await conn.fetch(select + " ORDER BY u.is_active DESC, u.role, lower(u.username)")
        viewer = _viewer(request)
        if viewer["can_add_lock"]:   # AA-1110: the roles she may hand out (the setting in force, re-read on a write)
            viewer["delegate_roles"] = staff_delegate.roles_by_app(await staff_delegate.delegate_roles(conn))
    staff = [_staff_row(r) for r in rows]
    by_role = {role: 0 for role in STAFF_ROLES}
    for s in staff:
        if s["is_active"]:
            by_role[s["role"]] = by_role.get(s["role"], 0) + 1
    return {
        "staff": staff,
        "total": len(staff),
        "active": sum(1 for s in staff if s["is_active"]),
        "active_by_role": by_role,
        "crm_roles_available": crm_available,
        "viewer": viewer,
    }


def _uuid_or_404(staff_id: str) -> uuid.UUID:
    try:
        return uuid.UUID(staff_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="Staff account not found") from None


async def _read_one(pool: Any, sid: uuid.UUID) -> Optional[dict]:
    async with pool.acquire() as conn:
        select, _ = await _select_sql(conn)
        row = await conn.fetchrow(select + " WHERE u.id = $1", sid)
    return _staff_row(row) if row is not None else None


@router.get("/staff/{staff_id}", summary="One CIS staff account")
async def get_staff(staff_id: str, request: Request):
    row = await _read_one(request.app.state.pool, _uuid_or_404(staff_id))
    if row is None:
        raise HTTPException(status_code=404, detail="Staff account not found")
    return row


# ── Writes (AA-816 C6) ─────────────────────────────────────────────────────────────────────────────

class CreateStaffBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(..., max_length=254)
    display_name: str = Field(..., max_length=staff_directory.MAX_DISPLAY_NAME_LEN)
    role: CisRole
    booking_role: Optional[BookingRole] = None
    # AA-1031: CRM staff roles (a set; empty or missing = none).
    crm_roles: Optional[list[CrmRole]] = Field(default=None, max_length=3)
    # S242: queue the invitation e-mail with the create (the Add staff dialog's checkbox, on by default).
    send_invite: bool = True


class ChangeRolesBody(BaseModel):
    """Only the fields sent are changed; ``"booking_role": null`` removes the Booking grant, ``"crm_roles": []``
    (or null) removes every CRM role. ``"preset": <code>`` is sent alone and applies the roles of that preset
    (AA-1155 T14: a row of shared.staff_role_preset, edited on the Staff page; GET /admin/platform/presets lists
    them). An additive-only preset keeps a role that already has its rights and never replaces another one (409
    preset_would_replace); an unknown or archived preset is 400 ``preset``."""
    model_config = ConfigDict(extra="forbid")
    role: Optional[CisRole] = None
    booking_role: Optional[BookingRole] = None
    crm_roles: Optional[list[CrmRole]] = Field(default=None, max_length=3)
    preset: Optional[Preset] = None


def _actor_id(request: Request) -> str:
    identity = request_staff_identity(request)
    admin_id = getattr(identity, "admin_id", None)
    if not admin_id:   # staff_policy already refused non-Cognito callers; never write without a verified actor
        raise HTTPException(status_code=403, detail="Only a platform owner can change staff accounts")
    return admin_id


_PENDING_DETAIL = ("Saved in CIS, but Cognito did not finish ({step}: {code}). The account may not sign in "
                   "correctly until you retry.")


async def _respond(request: Request, result: WriteResult, ok_status: int = 200) -> JSONResponse:
    staff = await _read_one(request.app.state.pool, uuid.UUID(result.staff_id))
    body = {
        "status": result.status,
        "operation": result.operation,
        "cognito": result.cognito,
        "steps": result.steps,
        "staff": staff,
    }
    if result.invite is not None:
        body["invite"] = result.invite
        body["invite_job_id"] = result.invite_job_id
    if result.pending:
        body.update({
            "detail": _PENDING_DETAIL.format(step=result.failed_step, code=result.error_code),
            "failed_step": result.failed_step,
            "error_code": result.error_code,
            "retry": f"/admin/platform/staff/{result.staff_id}/sync",
        })
        return JSONResponse(body, status_code=502)
    return JSONResponse(body, status_code=ok_status)


def _refused(exc: StaffDirectoryError) -> HTTPException:
    return HTTPException(status_code=exc.status, detail=exc.detail, headers=exc.headers)


@router.post("/staff", summary="Create a staff account (DB, then Cognito)")
async def create_staff(body: CreateStaffBody, request: Request,
                       cognito: CognitoDirectory = Depends(get_cognito)):
    try:
        result = await staff_directory.create_staff(
            request.app.state.pool, cognito, actor_id=_actor_id(request), email=body.email,
            display_name=body.display_name, role=body.role, booking_role=body.booking_role,
            crm_roles=body.crm_roles, send_invite=body.send_invite)
    except StaffDirectoryError as exc:
        raise _refused(exc) from None
    return await _respond(request, result, ok_status=201 if result.created else 200)


@router.patch("/staff/{staff_id}/roles", summary="Change the CIS role, the Booking grant and/or the CRM roles")
async def change_staff_roles(staff_id: str, body: ChangeRolesBody, request: Request,
                             cognito: CognitoDirectory = Depends(get_cognito)):
    sid = _uuid_or_404(staff_id)
    sent = body.model_fields_set
    if "role" in sent and body.role is None:
        raise HTTPException(status_code=400, detail="The CIS role cannot be removed; pick a role")
    kwargs: dict[str, Any] = {}
    if "role" in sent:
        kwargs["role"] = body.role
    if "booking_role" in sent:
        kwargs["booking_role"] = body.booking_role
    if "crm_roles" in sent:
        kwargs["crm_roles"] = body.crm_roles or []
    if "preset" in sent and body.preset is not None:
        kwargs["preset"] = body.preset
    try:
        result = await staff_directory.change_roles(
            request.app.state.pool, cognito, actor_id=_actor_id(request), staff_id=str(sid), **kwargs)
    except StaffDirectoryError as exc:
        raise _refused(exc) from None
    return await _respond(request, result)


async def _simple(request: Request, cognito: CognitoDirectory, staff_id: str, op: Any) -> JSONResponse:
    sid = _uuid_or_404(staff_id)
    try:
        result = await op(request.app.state.pool, cognito, actor_id=_actor_id(request), staff_id=str(sid))
    except StaffDirectoryError as exc:
        raise _refused(exc) from None
    return await _respond(request, result)


@router.post("/staff/{staff_id}/disable", summary="Disable (DB, AdminDisableUser, global sign-out)")
async def disable_staff(staff_id: str, request: Request, cognito: CognitoDirectory = Depends(get_cognito)):
    return await _simple(request, cognito, staff_id, staff_directory.disable_staff)


@router.post("/staff/{staff_id}/enable", summary="Enable (DB, AdminEnableUser)")
async def enable_staff(staff_id: str, request: Request, cognito: CognitoDirectory = Depends(get_cognito)):
    return await _simple(request, cognito, staff_id, staff_directory.enable_staff)


@router.post("/staff/{staff_id}/sign-out", summary="Reset: end every session, re-enable if disabled")
async def sign_out_staff(staff_id: str, request: Request, cognito: CognitoDirectory = Depends(get_cognito)):
    return await _simple(request, cognito, staff_id, staff_directory.sign_out_staff)


@router.post("/staff/{staff_id}/sync", summary="Retry: make Cognito match the directory row")
async def sync_staff(staff_id: str, request: Request, cognito: CognitoDirectory = Depends(get_cognito)):
    return await _simple(request, cognito, staff_id, staff_directory.sync_staff)


class ResetSignInBody(BaseModel):
    """AA-1373: why (at least cis.platform.reason_high_impact_min_chars characters once cleaned; the service checks)."""
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(..., max_length=2000)


async def _reset_response(request: Request, result: staff_sign_in_reset.ResetResult) -> JSONResponse:
    body: dict[str, Any] = {
        "status": "ok", "operation": staff_sign_in_reset.OPERATION, "steps": result.steps, "notice": result.notice,
        "staff": await _read_one(request.app.state.pool, uuid.UUID(result.staff_id)),
    }
    if result.outcome == staff_sign_in_reset.OUTCOME_NOT_CONFIGURED:
        body.update(status="reset_not_configured", detail=staff_sign_in_reset.NOT_CONFIGURED_DETAIL)
        return JSONResponse(body, status_code=503)
    if result.outcome == staff_sign_in_reset.OUTCOME_FAILED:
        body.update(status="reset_failed", failed_step=result.failed_step, error_code=result.error_code,
                    detail=staff_sign_in_reset.FAILED_DETAIL.format(step=result.failed_step, code=result.error_code,
                                                                     done=", ".join(result.steps) or "none"))
        return JSONResponse(body, status_code=502)
    return JSONResponse(body, status_code=200)


@router.post("/staff/{staff_id}/reset-sign-in",
             summary="Reset a person's sign-in: authenticator off, signed out everywhere (another owner)")  # AA-1373
async def reset_staff_sign_in(staff_id: str, body: ResetSignInBody, request: Request,
                              cognito: CognitoDirectory = Depends(get_cognito)):
    sid = _uuid_or_404(staff_id)
    try:
        result = await staff_sign_in_reset.reset_sign_in(request.app.state.pool, cognito, actor_id=_actor_id(request),
                                                         staff_id=str(sid), reason=body.reason)
    except StaffDirectoryError as exc:
        raise _refused(exc) from None
    return await _reset_response(request, result)


@router.post("/staff/{staff_id}/invite", status_code=202,
             summary="S242 — queue another invitation e-mail (active rows; 1 per 10 min, 5 per day)")
async def resend_staff_invite(staff_id: str, request: Request):
    sid = _uuid_or_404(staff_id)
    try:
        result = await staff_directory.resend_invite(request.app.state.pool, actor_id=_actor_id(request),
                                                     staff_id=str(sid))
    except StaffDirectoryError as exc:
        raise _refused(exc) from None
    return await _respond(request, result, ok_status=202)


# ── AA-816 (S242 C7) — directory health: the latest staff_directory_reconcile report ─────────────────
# Report only (services/staff_reconcile.py): WORKFORCE users vs these rows, group/role drift, cutover
# readiness. A separate path segment (staff-directory), so no /staff/{staff_id} route can shadow it.

class BusinessOwnerBody(BaseModel):
    """AA-1155 (R3.3): ``true`` makes this account the business owner (at most one), ``false`` clears it."""
    model_config = ConfigDict(extra="forbid")
    value: bool


@router.put("/staff/{staff_id}/business-owner", summary="Set or clear the business-owner marker (owners only, audited)")
async def set_business_owner(staff_id: str, body: BusinessOwnerBody, request: Request):
    sid = _uuid_or_404(staff_id)
    try:
        result = await staff_custom_roles.set_business_owner(request.app.state.pool, actor_id=_actor_id(request),
                                                          staff_id=str(sid), value=body.value)
    except StaffDirectoryError as exc:
        raise _refused(exc) from None
    return await _respond(request, result)


@router.get("/roles", summary="Every app's staff roles: built-in and custom (read-only)")
async def list_roles(request: Request):
    """AA-1155 (R5.3, R5.4): generated from code (built-in roles) and the tables (custom roles); no person, no E2E
    identity. Feeds the Staff page pickers and the Roles & permissions page."""
    async with request.app.state.pool.acquire() as conn:
        out = await staff_roles.roles_catalogue(conn)
    # AA-1157: may this session start a read-only "view as" on a CIS role (an owner on a Cognito session, admin)?
    out["can_view_as"] = staff_view_as.may_start(request_staff_identity(request))
    return out


@router.get("/staff-directory/health", summary="Latest staff directory reconcile report (read-only)")
async def staff_directory_health(request: Request):
    from services.jobs import staff_reconcile_job

    return await staff_reconcile_job.health(request.app.state.pool)


@router.post("/staff-directory/reconcile", summary="Run the staff directory reconcile now (report only)")
async def staff_directory_reconcile(request: Request):
    from services.jobs import staff_reconcile_job

    requested_by = request.headers.get("x-admin-user-id") or None
    job_id, created = await staff_reconcile_job.enqueue_manual(request.app.state.pool, requested_by=requested_by)
    return {"kind": staff_reconcile_job.KIND, "job_id": job_id, "created": created}
