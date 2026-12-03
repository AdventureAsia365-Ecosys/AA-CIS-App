"""POST /auth/staff-security — the CIS API side of the self-service Security page (AA-1366; root ADR 0006d).

Called only by the CIS frontend server (BFF routes under ``/api/auth/security/*``) with the staff member's step-up
access token in the body, like ``/auth/verify-admin``. Rules: :mod:`api.core.staff_security`.

- ``{"token": ..., "event": "check"}`` -> 200 ``{"admin_id", "email", "display_name", "allowed", "reason"}``; no row.
- ``{"token": ..., "event": "<event>", "outcome": "ok|refused|failed|rolled_back", "detail": {...}}`` -> 200
  ``{"recorded": true, "admin_id"}`` after one ``acp_shared.audit_log`` row ``staff.security.<event>``.
- 401 / 403 / 503 as ``/auth/verify-admin`` for the token (no administrator MFA check here, by design); 403
  ``step_up_required`` when the token lacks the self-service scope (the everyday session token); 422 for an unknown
  event or outcome.
"""
from __future__ import annotations

from typing import Any, Literal, Optional

import asyncpg
import structlog
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from api.core import staff_identity, staff_security

logger = structlog.get_logger()

router = APIRouter(tags=["auth"])


class StaffSecurityRequest(BaseModel):
    token: str = Field(min_length=1, max_length=8192)
    event: str = Field(min_length=1, max_length=40)
    outcome: Optional[Literal["ok", "refused", "failed", "rolled_back"]] = None
    detail: Optional[dict[str, Any]] = None


class StaffSecurityResponse(BaseModel):
    admin_id: str
    recorded: bool = False
    email: Optional[str] = None
    display_name: Optional[str] = None
    allowed: Optional[bool] = None
    reason: Optional[str] = None


def get_security_pool(request: Request) -> asyncpg.Pool:
    """The app pool set at startup (overridable in tests, like api.main.get_pool)."""
    pool = getattr(request.app.state, "pool", None)
    if pool is None:
        raise HTTPException(status_code=503, detail="DB not ready")
    return pool


@router.post("/auth/staff-security", response_model=StaffSecurityResponse,
             summary="Security page: who am I / record one sign-in settings change (BFF only)")
async def staff_security_event(body: StaffSecurityRequest, db: asyncpg.Pool = Depends(get_security_pool)):
    if staff_identity.token_kind(body.token) != staff_identity.AUTH_COGNITO:
        raise HTTPException(status_code=401, detail="Invalid staff token")
    event = body.event
    if event != staff_security.CHECK and event not in staff_security.EVENTS:
        raise HTTPException(status_code=422, detail="unknown_event")
    if event != staff_security.CHECK and body.outcome is None:
        raise HTTPException(status_code=422, detail="outcome_required")
    try:
        if event == staff_security.CHECK:
            found = await staff_security.check(db, body.token)
            return StaffSecurityResponse(admin_id=found.admin_id, email=found.email, display_name=found.display_name,
                                         allowed=found.allowed, reason=found.reason)
        admin_id = await staff_security.record(db, body.token, event, body.outcome, body.detail)
    except staff_identity.StaffAuthError as exc:
        logger.warning("staff_security_refused", status=exc.status, reason=exc.reason, security_event=event)
        raise HTTPException(status_code=exc.status, detail=exc.detail) from None
    return StaffSecurityResponse(admin_id=admin_id, recorded=True)
