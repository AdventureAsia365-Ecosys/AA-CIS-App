"""AA-816 / AA-854 step C3 — staff routes take the caller's identity from a verified Cognito Bearer token.

Pure ASGI middleware on the staff paths (``STAFF_PATH_PREFIXES``: /admin, /v1/pipeline, /v1/rules,
/v1/social). Registered in ``api/main.py`` after the rate limiter, so it wraps it: the rate limiter's admin
tracking and every route below see the verified identity, never the client's.

- **Cognito Bearer** (a JWT whose ``iss`` is the WORKFORCE issuer, ``api/core/staff_identity.token_kind``): verified
  by the C2 verifier (WORKFORCE x {cis-admin, breakglass}) and resolved to the active ``shared.admin_users`` row by
  ``(iss, sub)`` (first sign-in binds by email, once). Then ``x-admin-role`` (highest ``cis-*`` group) and
  ``x-admin-user-id`` (``admin_users.id``) are REWRITTEN from the verified principal and whatever the client sent
  under those names is dropped; the ``Authorization`` header is dropped too, so the routes' own guards (which read a
  Bearer as a tenant HS256 JWT) see a plain staff request. The identity is put in the
  ``staff_identity.current_staff`` contextvar and ``scope["state"]["staff_identity"]``; the verified token itself
  goes to ``scope["state"]["staff_access_token"]`` (AA-941: the crm.ops.v1 relays send the staff member's own token
  on; never logged); one ``staff_bearer_verified`` line is logged. Refused: 401 (bad token, unknown / inactive
  user), 403 (no ``cis-*`` group), 503 (verifier, JWKS or directory unavailable). The request never reaches the route.
- **A10b read-only cap** (AA-816, S252, root ADR 0006a A10b; ``api/core/e2e_staff.py``): when the verified identity is
  the Dev-only E2E CIS admin (``identity.e2e_read_only``), every method other than GET / HEAD / OPTIONS is refused
  here with 403 ``{"detail": "e2e_read_only"}`` (logged ``staff_bearer_refused reason=e2e_read_only``) before the route
  runs, except the explicit allow-list ``e2e_staff.E2E_ALLOWED_WRITE_PATHS`` (POST on the two content-quality
  ``…/sentences/apply`` routes, matched in full on the concrete path; the route then accepts only ``cut`` /
  ``manual``; since AA-979, ADR 0006a A10b-1, POST on the two Content studio invitation routes, which then refuse
  any tenant that is not synthetic). ``/auth/verify-admin`` is not a staff path, so sign-in still works.
  **A10d** (AA-1035, S270): the Dev-only E2E customer_success identity also carries ``e2e_read_only`` but not
  ``e2e_allowlisted_writes``, so the allow-list never applies to it: every write is refused 403 ``e2e_read_only``.
- **AA-1157 view as a lower role**: a verified Cognito request that carries ``x-staff-view-as`` (the owner's signed
  view-as token, forwarded by the staff BFF) runs as the target role once ``api/core/staff_view_as.resolve`` accepts
  it (``x-admin-role`` = the view role, capabilities = target ∩ viewer, ``is_owner`` False); the session goes to
  ``scope["state"]["staff_view_as"]`` and the access token is NOT kept (no relay to another app with the owner's
  token). A refused header answers its status (403 not own, 409 ``staff_view_as_ended``) before the route. The header
  on any non-Cognito request (main secret, Preview credential, legacy token) is refused 403
  ``staff_view_as_needs_cognito``. The header is never passed to the routes. Writes of a view are refused by
  ``api/middleware/staff_view_as.py`` (inside the staff audit middleware, so a write that reaches the API is logged;
  the staff BFF refuses writes first and logs them itself).
- **Any other Bearer** (legacy HS256 staff or tenant JWT without ``iss``, a JWT from another issuer such as a
  future EXTERNAL ``cis-portal`` token or the CIS-minted Booking RS256 token, or not a JWT) and **no Bearer**:
  passed through untouched; the route's own guard decides (``/admin/brand-identity`` and ``/admin/atoms`` take
  tenant tokens). C9 caps the Preview credential (below).
- **Main secret + ``x-admin-role`` / ``x-admin-user-id``** (no Cognito Bearer; AA-1111 SA-04, S303): refused here with
  403 ``{"detail": "staff_header_trust_disabled"}`` (logged ``staff_bearer_refused``), so the main secret alone can
  never claim a role or an actor; ``staff_authz._enforce`` refuses it again. The secret alone (no such header) is still
  the machine (``MACHINE_ROUTES``). Header trust comes back only with the legacy login rollback switch
  ``LEGACY_ADMIN_LOGIN_ENABLED`` (``api/core/staff_header_trust.py``).

AA-816 C9 (``api/core/staff_credential.py``): every admin-secret check on a staff path accepts a request whose
Cognito Bearer was verified here, without ``X-Admin-Secret``.

- **Preview credential** (no Cognito Bearer, ``X-Admin-Secret`` is not the main secret but equals the Preview
  secret read from Secrets Manager): ``x-admin-role`` is replaced by ``viewer`` whatever the client sent, or added
  when absent (never the machine principal), ``staff_credential.current_credential`` and
  ``scope["state"]["staff_credential"]`` are set to ``"preview"``, and the admin-secret checks accept it. The
  ``x-admin-user-id`` header is kept (legacy header trust, audited as such). One ``staff_preview_credential``
  line is logged per request.
- Anything else (main secret, wrong secret, no secret): untouched; the route's checks answer as before.
"""
from __future__ import annotations

from typing import Any

import structlog
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from api.core import e2e_staff, staff_credential, staff_header_trust, staff_identity, staff_view_as
from api.core.staff_authz import STAFF_PATH_PREFIXES, _is_valid_secret, main_secrets

logger = structlog.get_logger()

_DROPPED = frozenset({b"authorization", b"x-admin-role", b"x-admin-user-id", staff_view_as.HEADER_BYTES})
# AA-941: scope["state"] key holding the verified Cognito access token (see __call__).
STAFF_ACCESS_TOKEN = "staff_access_token"
# AA-1157: scope["state"] key holding the open "view as a lower role" session (api/core/staff_view_as.StaffViewAs).
STAFF_VIEW_AS = "staff_view_as"
_ROLE = b"x-admin-role"


def is_staff_path(path: str) -> bool:
    return any(path == p or path.startswith(p + "/") for p in STAFF_PATH_PREFIXES)


def _bearer(headers: list[tuple[bytes, bytes]]) -> str | None:
    for name, value in headers:
        if name == b"authorization":
            text = value.decode("latin-1").strip()
            if text[:7].lower() == "bearer " and text[7:].strip():
                return text[7:].strip()
            return None
    return None


def _header(headers: list[tuple[bytes, bytes]], name: bytes) -> str | None:
    for key, value in headers:
        if key == name:
            return value.decode("latin-1")
    return None


async def _is_preview_credential(headers: list[tuple[bytes, bytes]]) -> bool:
    """C9: ``X-Admin-Secret`` is the Preview credential (and not the main secret). A request without the header,
    or with the main secret, never triggers a Secrets Manager read."""
    provided = _header(headers, b"x-admin-secret")
    if not provided or _is_valid_secret(provided):
        return False
    preview = await staff_credential.preview_secret_async()
    return staff_credential.is_preview_secret(provided, preview, main_secrets())


def _claims_identity_with_main_secret(headers: list[tuple[bytes, bytes]]) -> bool:
    """AA-1111 SA-04: the main admin secret plus a role or actor header, while header trust is off (it comes back only
    with the legacy login rollback switch, staff_header_trust.header_trust_enabled)."""
    if not _is_valid_secret(_header(headers, b"x-admin-secret")):
        return False
    if not any(_header(headers, name.encode()) is not None for name in staff_header_trust.IDENTITY_HEADERS):
        return False
    return not staff_header_trust.header_trust_enabled()


def _capped(headers: list[tuple[bytes, bytes]]) -> list:
    kept = [(n, v) for n, v in headers if n != _ROLE]
    kept.append((_ROLE, staff_credential.PREVIEW_ROLE.encode()))
    return kept


def _rewritten(headers: list[tuple[bytes, bytes]], identity: staff_identity.StaffIdentity) -> list:
    kept = [(n, v) for n, v in headers if n not in _DROPPED]
    kept.append((b"x-admin-role", identity.role.encode()))
    kept.append((b"x-admin-user-id", identity.admin_id.encode()))
    return kept


class StaffBearerMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not is_staff_path(scope.get("path", "")):
            await self.app(scope, receive, send)
            return
        headers = list(scope.get("headers") or [])
        token = _bearer(headers)
        view_header = _header(headers, staff_view_as.HEADER_BYTES)
        if token is None or staff_identity.token_kind(token) != staff_identity.AUTH_COGNITO:
            await self._without_cognito(scope, receive, send, headers, view_header)
            return

        method, path = scope.get("method", ""), scope.get("path", "")
        try:
            identity = await staff_identity.authenticate(_pool(scope), token)
        except staff_identity.StaffAuthError as exc:
            logger.warning("staff_bearer_refused", status=exc.status, reason=exc.reason, method=method, path=path)
            extra = {"WWW-Authenticate": "Bearer"} if exc.status == 401 else None
            await JSONResponse({"detail": exc.detail}, status_code=exc.status, headers=extra)(scope, receive, send)
            return

        # AA-1035 A10d: an allow-list belongs to one identity (A10b e2e_allowlisted_writes, AA-1429 A10i
        # e2e_content_team_writes, AA-1110 A10j e2e_add_lock), never to any e2e_read_only.
        if (identity.e2e_read_only and method not in e2e_staff.READ_METHODS
                and not e2e_staff.allows_e2e_write_path(identity, method, path)):
            logger.warning("staff_bearer_refused", status=403, reason=e2e_staff.E2E_READ_ONLY, method=method,
                           path=path, admin_id=identity.admin_id)
            await JSONResponse({"detail": e2e_staff.E2E_READ_ONLY}, status_code=403)(scope, receive, send)
            return

        view: staff_view_as.StaffViewAs | None = None
        if view_header is not None:
            # AA-1157: the owner's read-only "view as a lower role" session; the request runs as the target role.
            try:
                identity, view = await staff_view_as.resolve(_pool(scope), identity, view_header)
            except staff_view_as.StaffViewAsRefused as exc:
                logger.warning("staff_bearer_refused", status=exc.status, reason=f"view_as:{exc.reason}",
                               method=method, path=path, admin_id=identity.admin_id)
                await JSONResponse({"detail": exc.detail}, status_code=exc.status)(scope, receive, send)
                return

        logger.info("staff_bearer_verified", admin_id=identity.admin_id, role=identity.role,
                    client_id=identity.client_id, method=method, path=path,
                    **({"e2e_read_only": True} if identity.e2e_read_only else {}),
                    **({"e2e_owner": True} if identity.e2e_owner else {}),
                    **({"view_as": view.session_id, "viewer_role": view.viewer_role} if view else {}))
        state = dict(scope.get("state") or {})
        state["staff_identity"] = identity
        if view is not None:
            # AA-1157: no relay token in a view (platform_apps.relay_authorization answers None, the CRM relays answer
            # "unavailable"): a lower role's page never calls another app with the owner's own token.
            state[STAFF_VIEW_AS] = view
        else:
            # AA-941: the verified access token itself, for the routes that relay the staff member's own token to
            # another app (crm.ops.v1: api/services/platform_apps.relay_authorization). The Authorization header is
            # dropped below, so without this those relays never had a token (AA-936 jobs card). Never logged.
            state[STAFF_ACCESS_TOKEN] = token
        inner = dict(scope, headers=_rewritten(headers, identity), state=state)
        reset = staff_identity.current_staff.set(identity)
        try:
            await self.app(inner, receive, send)
        finally:
            staff_identity.current_staff.reset(reset)
            _copy_route(inner, scope)

    async def _without_cognito(self, scope: Scope, receive: Receive, send: Send, headers: list,
                               view_header: str | None) -> None:
        """A staff-path request with no Cognito Bearer: the Preview credential is capped at the viewer; a view-as
        header (AA-1157) and, with the main secret, a role / actor header (AA-1111 SA-04) are refused 403; anything
        else goes on untouched (the route's own checks answer)."""
        refusal = None
        if view_header is not None:
            # AA-1157: a view-as session runs only on a verified Cognito session (never the main secret, the
            # Preview credential or a legacy token, which could otherwise claim any role).
            refusal = staff_view_as.NEEDS_COGNITO_DETAIL
        elif await _is_preview_credential(headers):
            await self._preview(scope, receive, send, headers)
            return
        elif _claims_identity_with_main_secret(headers):
            refusal = staff_header_trust.HEADER_TRUST_DISABLED
        if refusal is not None:
            logger.warning("staff_bearer_refused", status=403, reason=refusal,
                           method=scope.get("method", ""), path=scope.get("path", ""))
            await JSONResponse({"detail": refusal}, status_code=403)(scope, receive, send)
            return
        await self.app(scope, receive, send)

    async def _preview(self, scope: Scope, receive: Receive, send: Send, headers: list) -> None:
        """C9: the Preview credential is always the viewer."""
        logger.info("staff_preview_credential", method=scope.get("method", ""), path=scope.get("path", ""),
                    requested_role=_header(headers, _ROLE), role=staff_credential.PREVIEW_ROLE)
        state = dict(scope.get("state") or {})
        state["staff_credential"] = staff_credential.CRED_PREVIEW
        inner = dict(scope, headers=_capped(headers), state=state)
        reset = staff_credential.current_credential.set(staff_credential.CRED_PREVIEW)
        try:
            await self.app(inner, receive, send)
        finally:
            staff_credential.current_credential.reset(reset)
            _copy_route(inner, scope)


def _copy_route(inner: Scope, outer: Scope) -> None:
    """AA-871 — the router writes the matched route into the scope it was given (``inner``, a copy); hand it back so
    the request-id middleware's ``request_completed`` line has the route template for staff calls too."""
    if "route" in inner and "route" not in outer:
        outer["route"] = inner["route"]


def _pool(scope: Scope) -> Any:
    app = scope.get("app")
    return getattr(getattr(app, "state", None), "pool", None)
