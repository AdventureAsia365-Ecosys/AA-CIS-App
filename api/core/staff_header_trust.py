"""AA-1111 SA-04 (S303): no header trust for the main admin secret.

Before, whoever held the main ``X-Admin-Secret`` could claim any staff role (``x-admin-role``) and any actor
(``x-admin-user-id``) from anywhere that reached the API (ADR 0006 phase 1, S295 security audit finding SA-04). A
verified Cognito request has those headers rewritten by the staff bearer middleware, and the Preview credential gets
``x-admin-role`` capped at the viewer there; anything else that sends them with the main secret on a staff path is now
refused 403 ``staff_header_trust_disabled``:

- by the staff bearer middleware (``api/middleware/staff_bearer.py``), before the rate limiter, the audit middleware and
  the route;
- again by ``staff_authz._enforce`` through :func:`checked` (defence in depth for a router reached without it).

The main secret alone (no such header) is still the machine (``staff_authz.MACHINE_ROUTES``). Header trust comes back
only with the legacy login rollback switch ``LEGACY_ADMIN_LOGIN_ENABLED`` (:func:`header_trust_enabled`), because a
legacy BFF password session is exactly "secret + x-admin-role". Not an admin setting on purpose: a page that turns
header trust back on would be the hole itself. Tests: ``tests/unit/test_aa1111_header_trust.py`` (marker
``real_header_trust``; the conftests keep header trust on for the older staff-route tests).
"""
from __future__ import annotations

from typing import Any, Optional

import structlog
from fastapi import HTTPException

logger = structlog.get_logger()

# The identity headers a main-secret caller used to set itself.
IDENTITY_HEADERS: tuple[str, ...] = ("x-admin-role", "x-admin-user-id")
HEADER_TRUST_DISABLED = "staff_header_trust_disabled"


def header_trust_enabled() -> bool:
    """True only while the legacy login rollback switch is on (``LEGACY_ADMIN_LOGIN_ENABLED``, read per call). Off by
    default: the api task definition has not set it since AA-816 S2."""
    from api.core.staff_identity import legacy_login_enabled

    return legacy_login_enabled()


def claims_identity_by_header(headers: Any) -> bool:
    """The request names a role or an actor in a header (a Starlette Headers or any mapping with lower-case keys)."""
    return any(headers.get(name) is not None for name in IDENTITY_HEADERS)


def refusal(request: Any, principal: Any) -> Optional[str]:
    """For ``staff_authz._enforce`` (after the secret check): HEADER_TRUST_DISABLED when the request names a role or an
    actor that no verified principal set (no Cognito session, not the Preview credential) and header trust is off;
    None otherwise. ``principal``: the StaffPrincipal of the request."""
    from api.core.staff_credential import principal_verified

    if header_trust_enabled() or getattr(principal, "auth", None) == "cognito" or principal_verified():
        return None
    return HEADER_TRUST_DISABLED if claims_identity_by_header(request.headers) else None


def checked(request: Any, principal: Any) -> Any:
    """``principal`` unchanged, or 403 HEADER_TRUST_DISABLED (logged ``staff_policy_denied``) per :func:`refusal`."""
    reason = refusal(request, principal)
    if reason is not None:
        logger.warning("staff_policy_denied", method=request.method, path=request.url.path, reason=reason,
                       kind=getattr(principal, "kind", None))
        raise HTTPException(status_code=403, detail=reason)
    return principal
