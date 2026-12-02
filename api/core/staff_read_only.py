"""AA-1215 — one rule for "may this staff session change nothing at all?".

A read-only role (staff_authz.READ_ONLY_ROLES), an owner's "view as a lower role" session (AA-1157) or a Dev-only E2E
identity (``e2e_read_only``; its few allow-listed drill writes are page-specific, see admin_session.session_hint).
Every ``viewer`` / ``can_*`` hint a list route returns for the UI folds it in, so a page never offers a write the API
refuses: staff_authz._write_refusal refuses those writes whatever the page shows.
"""
from __future__ import annotations

from fastapi import Request

from api.core.staff_authz import READ_ONLY_ROLES, StaffPrincipal, principal_from_role, request_staff_identity


def session_read_only(principal: StaffPrincipal) -> bool:
    """True when the session may not change data at all (the admin shell's GET /admin/session says the same)."""
    return bool(principal.role in READ_ONLY_ROLES or principal.view_as_session or principal.e2e_read_only)


def request_session_read_only(request: Request) -> bool:
    """session_read_only() for the caller of ``request`` (its x-admin-role and verified identity), for a list route that
    does not take the principal as a parameter."""
    return session_read_only(principal_from_role(request.headers.get("x-admin-role"), request_staff_identity(request)))
