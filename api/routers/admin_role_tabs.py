"""AA-1431 — Platform › Roles & permissions: the tabs each standard staff role sees in the CIS admin.

  GET /admin/platform/role-tabs   every tab, the narrowed roles, the tabs per role stored (else the default), its
                                  version (the save's optimistic lock) and can_edit
  PUT /admin/platform/role-tabs   an administrator's new tabs per role: one change of the setting
                                  ``cis.platform.role_tabs`` through the settings registry (proposed and approved in
                                  one transaction, single approval, audited before and after; 409 when the version
                                  moved, 422 with the shape problem)

Reads: ``staff.read`` (the route policy; the Roles page's own capability). Writes: ``settings.approve`` (the admin role
only: an approve-class capability no custom role may hold), on a verified company sign-in (Cognito), never a Dev E2E
identity; re-checked here from the verified identity before any DB call. The rules of the value live in
api/core/role_tabs.py. Included without an include prefix (staff_policy reads the route template from
scope["route"].path).
"""
from __future__ import annotations

import json
from typing import Any, Optional

import asyncpg
from fastapi import APIRouter, Body, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from api.core import role_tabs
from api.core.staff_authz import SETTINGS_APPROVE, has_perm, request_staff_identity, staff_policy
from api.routers.admin import verify_admin_secret
from api.services import settings_registry as reg

router = APIRouter(prefix="/admin/platform/role-tabs", tags=["admin-platform"],
                   dependencies=[Depends(verify_admin_secret), Depends(staff_policy)])

NEEDS_COGNITO = "Changing the tabs per role needs a company sign-in (Cognito); password sessions cannot"
REASON = "Tabs per role changed on Platform > Roles & permissions"
_STORED_SQL = (
    "SELECT version, value::text AS value_text FROM shared.setting_value "
    "WHERE key = $1 AND tenant_id IS NULL AND status = 'approved' AND effective_from <= now() "
    "ORDER BY effective_from DESC, version DESC LIMIT 1"
)
_TAB_MAX = 200   # technical-constant: bounds a request body list (the tab catalogue is far smaller)


class RoleTabsBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tabs: dict[str, list[str]] = Field(max_length=len(role_tabs.NARROWED_ROLES))
    base_version: int = Field(ge=0)


def _can_edit(request: Request) -> bool:
    identity = request_staff_identity(request)
    return bool(identity is not None and getattr(identity, "auth", None) == "cognito"
                and getattr(identity, "admin_id", None) and not getattr(identity, "e2e_read_only", False)
                and has_perm(getattr(identity, "role", None), SETTINGS_APPROVE))


def _actor(request: Request) -> str:
    """The verified administrator, or 403 before any DB call (staff_policy checked the role header already)."""
    identity = request_staff_identity(request)
    if identity is None or getattr(identity, "auth", None) != "cognito" or not getattr(identity, "admin_id", None):
        raise HTTPException(status_code=403, detail=NEEDS_COGNITO)
    role = getattr(identity, "role", None)
    if getattr(identity, "e2e_read_only", False) or not has_perm(role, SETTINGS_APPROVE):
        raise HTTPException(status_code=403, detail=f"Role '{role}' lacks the '{SETTINGS_APPROVE}' permission")
    return f"admin:{identity.admin_id}"


def _pool(request: Request) -> Any:
    pool = getattr(request.app.state, "pool", None)
    if pool is None:
        raise HTTPException(status_code=503, detail={"code": "db_not_ready", "message": "The database is not ready"})
    return pool


async def _stored(pool: Any) -> tuple[Optional[dict], int, bool]:
    """(the approved value in force or None, its version or 0, whether the settings tables can be read)."""
    try:
        async with pool.acquire() as conn:
            row = await conn.fetchrow(_STORED_SQL, role_tabs.KEY)
    except (asyncpg.UndefinedTableError, asyncpg.InsufficientPrivilegeError):
        return None, 0, False
    if row is None:
        return None, 0, True
    try:
        value = json.loads(row["value_text"])
    except (TypeError, ValueError):
        value = None
    return (value if role_tabs.value_problem(value) is None else None), int(row["version"]), True


def _view(value: Optional[dict], version: int, available: bool, can_edit: bool) -> dict:
    defaults = role_tabs.default_matrix()
    current = role_tabs.clean(value) if value is not None else defaults
    return {
        "tabs": list(role_tabs.TABS),
        "roles": list(role_tabs.NARROWED_ROLES),
        "matrix": {r: current.get(r, []) for r in role_tabs.NARROWED_ROLES},
        "defaults": {r: defaults.get(r, []) for r in role_tabs.NARROWED_ROLES},
        "version": version,
        "stored": value is not None,
        "available": available,
        "can_edit": can_edit and available,
    }


@router.get("", summary="Tabs per staff role: the tabs each standard role sees (administrators see every tab)")
async def get_role_tabs(request: Request):
    value, version, available = await _stored(_pool(request))
    return _view(value, version, available, _can_edit(request))


@router.put("", summary="Tabs per staff role: save an administrator's change (audited through the settings registry)")
async def put_role_tabs(request: Request, body: RoleTabsBody = Body(...)):
    actor = _actor(request)
    if any(len(v) > _TAB_MAX for v in body.tabs.values()):
        raise HTTPException(status_code=422, detail={"code": "invalid_value", "message": "Too many tabs for a role"})
    problem = role_tabs.value_problem(body.tabs)
    if problem:
        raise HTTPException(status_code=422, detail={"code": "invalid_value", "message": problem})
    # Every narrowed role is stored (a role left out keeps no tab, never "every tab").
    value = {r: [t for t in role_tabs.TABS if t in set(body.tabs.get(r, []))] for r in role_tabs.NARROWED_ROLES}
    pool = _pool(request)
    try:
        await reg.propose(pool, role_tabs.KEY, value=value, reason=REASON, actor=actor,
                          base_version=body.base_version, apply=True, can_approve=True, system_reason=True)
    except reg.SettingsError as e:
        raise HTTPException(status_code=e.status, detail={"code": e.code, "message": e.detail}) from None
    stored, version, available = await _stored(pool)
    return _view(stored, version, available, True)
