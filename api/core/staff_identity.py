"""Cognito staff identity for the CIS API (AA-816 / AA-854 step C3, root ADR 0006 §3, §8, §9).

Turns a verified WORKFORCE access token into the CIS staff member behind it. Used by two callers:

- ``POST /auth/verify-admin`` (``api/main.py``) when the token carries an ``iss`` (legacy HS256 staff tokens
  have none), with ``touch_login=True`` so ``last_login_at`` is kept;
- ``api/middleware/staff_bearer.py`` for a Bearer token on the staff paths (``STAFF_PATH_PREFIXES``).

Rules
-----
1. **Path by the unverified ``iss``** (:func:`token_kind`): a JWT whose ``iss`` is the configured WORKFORCE
   issuer is a Cognito staff token and goes through the C2 verifier (``api/core/identity_config.py``:
   WORKFORCE x {cis-admin, breakglass}); a JWT without ``iss`` is a legacy HS256 token (staff or tenant) and
   is left to the existing checks; a JWT with any OTHER ``iss`` (a future EXTERNAL ``cis-portal`` token, the
   CIS-minted Booking RS256 token) is "other": the bearer middleware lets it through to the route's own
   guard, and ``/auth/verify-admin`` refuses it (401). When the verifier can not be built (bad env override),
   every ``iss``-bearing token is treated as staff so the caller answers 503 (fail closed).
2. **A ``cis-*`` group is required.** The pre token trigger is not client-aware, so a user with only
   ``booking-*`` groups still gets a cis-admin token: no CIS group -> 403.
3. **Role = the highest ``cis-*`` group** (:data:`GROUP_ROLES`, same order as the WORKFORCE group precedence
   10-39, AA-1035). The DB role is not used for authorisation (ADR 0006 phase 1: "staff routes authorise from
   ``cognito:groups``"); a difference is logged as ``staff_role_drift`` (the C7 reconcile job reports it).
4. **Row by ``(cognito_iss, cognito_sub)``** (ADR 0006 §9). When no row is bound yet, the first sign-in binds
   the token identity to the ACTIVE row whose ``lower(email)`` equals the token's ``email`` and whose identity
   is still empty, once (``UPDATE … WHERE cognito_sub IS NULL``; a row bound to another identity is never
   re-bound). The email claim is trusted here because the WORKFORCE pre token trigger only issues tokens to
   ``@adventure.asia`` addresses with ``email_verified`` and app clients cannot write ``email``. The trigger
   adds ``email`` but not ``email_verified`` to the access token (ADR 0006 §6 asks APIs to check it), so as
   defence in depth the link is refused when the token says ``email_verified`` is false; absent = trusted
   on the trigger's check.
5. Unknown identity, an inactive row, or a row bound to another identity -> 401.
5a. **Preview cap (AA-911 decision D-1, root ADR 0006a A11).** A token from the Preview-only ``cis-admin-preview``
   client (the fixed Preview host, which ran unmerged PR code; retired with Vercel in S272, so the client id is empty by
   default and this cap applies only to a client set through ``COGNITO_CIS_ADMIN_PREVIEW_CLIENT_ID``) resolves to
   the **viewer** role and ``is_owner = False`` whatever ``cis-*`` group the user holds (``preview = True`` on the
   identity, ``staff_identity_preview_capped`` logged). The bearer middleware then rewrites ``x-admin-role`` to
   ``viewer`` and ``staff_authz`` refuses every write (``READ_ONLY_ROLES``); ``/auth/verify-admin`` returns
   ``viewer`` to the BFF. The row lookup and first-sign-in link are the same as on Production (the identity is
   Cognito's, not the preview code's); only the session is capped.
5b. **Dev-only E2E CIS admin (AA-816 A10b, S252, root ADR 0006a A10b; api/core/e2e_staff.py).** When the row bound to
   this ``(iss, sub)`` (or the token's ``email``) is ``e2e-cis-admin@e2e-mail.lumiguides.it.com``: if the API's
   ``ENVIRONMENT`` is not exactly ``dev`` the token is refused, 403 ``e2e_not_allowed_here`` (logged
   ``staff_identity_refused``); else the identity carries ``e2e_read_only = True`` (``staff_identity_e2e_read_only``
   logged once per cache load). The bearer middleware then refuses every non-GET/HEAD/OPTIONS on the staff paths with
   403 ``e2e_read_only`` except the allow-list (content-quality sentence apply; since AA-979 A10b-1 the two Content
   studio invitation routes, which then require a synthetic tenant), and ``staff_authz`` refuses the same
   writes again by route template. ``/auth/verify-admin`` still returns role ``admin`` (it only reads, plus
   ``last_login_at``), so the BFF opens the admin pages.
5c. **Dev-only E2E customer_success (AA-1035 A10d, S270, root ADR 0006a A10d).** The same rule for
   ``e2e-cis-cs@e2e-mail.lumiguides.it.com`` (403 ``e2e_not_allowed_here`` outside dev, else ``e2e_read_only``), but
   the identity never carries ``e2e_allowlisted_writes``: that second flag is True for the A10b address only, and
   every A10b exception (the write allow-list, the route-level A10b-1 / A10b-2 checks, the sentence modes,
   ``docs.owner_read``) keys on it. So every write of an A10d session is refused 403 ``e2e_read_only``.
5d. **Custom roles (AA-1155 T8, root ADR 0006a A14; api/core/staff_roles.py).** A token whose only CIS group is
   ``cis-custom`` (a built-in ``cis-*`` group outranks it, like any precedence) resolves to the row's
   ``admin_users.custom_role``: role = that code (``custom_<name>``), capabilities = the role's rows the code knows.
   Fail closed for these holders only: no custom role on the row, an unknown or archived role, no usable capability,
   or a read error -> 403 ``custom_role_unavailable`` (logged ``staff_identity_refused``). The role and its
   capabilities are cached with the row. Built-in holders never read the role tables.
5e. **Dev-only E2E A10f / A10g (AA-1155, root ADR 0006a A10f / A10g).** ``e2e-cis-content-lead@`` (content_lead) and
   ``e2e-custom-maker@`` (a custom role) follow 5c: refused outside ``ENVIRONMENT`` dev, else ``e2e_read_only``
   (no write allow-list).
5e-1. **Dev-only E2E A10i (AA-1429, S315, root ADR 0006a A10i).** ``e2e-cis-content@`` (the built-in ``content``
   role) follows 5c, and when BOTH the row and the token name that address, with role ``content`` and no custom role,
   the identity also carries ``e2e_content_team_writes``: the one flag that opens its own two-route allow-list (save a
   synthetic tour's wording draft, send it for approval; api/core/e2e_staff.E2E_CONTENT_TEAM_WRITES).
5e-2. **Dev-only E2E business owner (AA-1110, S326, root ADR 0006a A10j).** ``e2e-business-owner@`` follows 5c (refused
   outside dev, else ``e2e_read_only``). When the row OR the token names it, both must, in exactly its shape: token
   groups exactly cis-admin, an ``admin`` row without a custom role, the owner flag or the business-owner marker; else
   403 ``e2e_business_owner_scope``. The identity then carries ``e2e_add_lock``: the one flag that passes
   ``staff.add_lock`` and opens its five routes (api/core/e2e_staff.E2E_ADD_LOCK_WRITES). ``is_business_owner`` stays
   False.
5f. **Dev-only E2E owner (AA-1176, S288, root ADR 0006a A10h; api/core/e2e_staff.py).** When the row or the token's
   ``email`` is ``e2e-owner@e2e-mail.lumiguides.it.com`` (or a value that lower-cases to it): if ``ENVIRONMENT`` is not
   exactly ``dev`` the token is refused, 403 ``e2e_not_allowed_here``; else it is refused 403 ``e2e_owner_scope``
   unless the row AND the token are both exactly that address (ASCII), the token's groups are exactly cis-admin +
   booking-admin, the resolved role is ``admin`` (not custom), and the row is an ``admin`` without a custom role. It
   is NOT read-only: ``e2e_read_only`` stays False and ``is_owner`` is the row's (the preview cap still wins); the
   identity carries ``e2e_owner = True`` (``staff_identity_e2e_owner`` logged once per cache load), which exempts it
   from the administrator MFA switch (api/core/staff_mfa.py) and holds it to its D5 limits on the Staff page.
5g. **Pilot fence (AA-1054, S297, root ADR 0006a; api/core/pilot_fence.py).** While the platform setting
   ``cis.platform.pilot_e2e_fence`` is on, a row or token whose address is of the E2E mailbox domain (every Dev-only
   E2E identity, A10 ... A10h, and any look-alike) is refused 403 ``e2e_pilot_fence`` (logged
   ``staff_identity_refused``) before rules 5b-5f; while the switch cannot be read in this process (no settings
   snapshot yet, or the stored value refused) the same identities get 403 ``e2e_pilot_fence_unknown`` (fail closed).
   Real staff never read the switch.
6. Rows are cached for :data:`STAFF_STATE_TTL_S` keyed by ``(iss, sub)`` (misses too), like the legacy
   verify-admin cache, so a deactivation takes effect within that TTL (plus the BFF's own verify cache).

Errors are :class:`StaffAuthError` with the HTTP status to answer: 401 bad token / unknown or inactive user,
403 no CIS group, 503 verifier, JWKS or directory unavailable (never a 500).

``last_login_at`` is bookkeeping: a failed write is logged (``staff_identity_touch_failed``) and never turns a
successful sign-in into an error.

``LEGACY_ADMIN_LOGIN_ENABLED`` (:func:`legacy_login_enabled`) gates only the HS256 path of ``/auth/verify-admin``
(decision D3); ``/auth/admin-login`` and ``/auth/booking-token`` stay for Booking (they never call it). **AA-816 S2:
off by default on the API.** Only an explicit ``1``/``true``/``yes``/``on`` turns the HS256 path back on (the
rollback: that value on the api task definition, or a revert); unset, empty or a typo keeps it off (fail closed).
The BFF parses the same name the same way (``frontend/lib/staffSession.ts``).
"""
from __future__ import annotations

import hashlib
import os
import time
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any, Iterable, Optional

import asyncpg
import jwt
import structlog

from api.core import e2e_staff, identity_config, pilot_fence, staff_roles
from api.core.identity_verifier import MAX_TOKEN_CHARS, AuthUnavailable, InvalidToken, Principal

logger = structlog.get_logger()

AUTH_COGNITO = "cognito"
AUTH_LEGACY = "legacy"
AUTH_OTHER = "other"          # a JWT with an iss that is not the WORKFORCE issuer (token_kind only)
AUTH_MALFORMED = "malformed"

# AA-816 S2: the legacy HS256 session path is off unless one of these is set explicitly (rollback only).
_LEGACY_ON_VALUES = frozenset({"1", "true", "yes", "on"})

# AA-911 D-1: the role of every session from the Preview-only client (staff_authz.READ_ONLY_ROLES), like the C9
# Preview credential (api/core/staff_credential.PREVIEW_ROLE).
PREVIEW_ROLE = "viewer"

# WORKFORCE group -> shared.admin_role, highest first: the WORKFORCE group precedence (AA-CIS-Infra identity.tf;
# ADR 0006 §3; AA-1035 R2, root ADR 0019 d3: the six new groups sit in 10-39, Booking starts at 40). Each person
# holds one CIS role; the order only decides when a pool edit left two. The cis-reviewer alias of content is gone (CIS
# 363 merged the reviewer rows, CIS 375 the last one, the A10 E2E account; root ADR 0019 d3): a token with only
# cis-reviewer holds no CIS role (403 no_cis_group).
GROUP_ROLES: tuple[tuple[str, str], ...] = (
    ("cis-admin", "admin"),                        # 10
    ("cis-content_lead", "content_lead"),          # 12
    ("cis-ai_ops", "ai_ops"),                      # 14
    ("cis-customer_success", "customer_success"),  # 16
    ("cis-finance", "finance"),                    # 18
    ("cis-tenant_qa", "tenant_qa"),                # 24
    ("cis-support", "support"),                    # 26
    ("cis-content", "content"),                    # 30
)

# AA-1155: the group of a custom-role holder (api/core/staff_roles.py); below every built-in group.
CUSTOM_GROUP = staff_roles.CIS_CUSTOM_GROUP
CUSTOM_ROLE_UNAVAILABLE = "custom_role_unavailable"

STAFF_STATE_TTL_S = 60.0
STAFF_STATE_MAX = 2048

# The staff member of the current request when a Cognito Bearer was verified by the staff bearer middleware
# (None otherwise: legacy HS256 Bearer, secret-only, or not a staff path). Read by later steps (C9).
current_staff: ContextVar[Optional["StaffIdentity"]] = ContextVar("aa816_current_staff", default=None)


class StaffAuthError(Exception):
    """A refused staff token. ``status`` is the HTTP status, ``detail`` the response text, ``reason`` the log
    reason (never shown to the caller)."""

    def __init__(self, status: int, detail: str, reason: str) -> None:
        super().__init__(status, detail, reason)
        self.status = status
        self.detail = detail
        self.reason = reason


@dataclass(frozen=True)
class StaffRow:
    """The directory row bound to a Cognito identity (only the columns the API needs)."""

    admin_id: str
    username: str
    db_role: str
    email: Optional[str]
    display_name: Optional[str]
    is_owner: bool = False
    # AA-1155: shared.admin_users.custom_role (CIS 462) and the role it resolves to (state ok) or why not; read only
    # for a row that names a custom role, cached with the row.
    custom_role: Optional[str] = None
    custom_grant: Optional[staff_roles.CustomGrant] = None
    is_business_owner: bool = False   # AA-1110 (the CIS 462 marker)


@dataclass(frozen=True)
class StaffIdentity:
    """A verified Cognito staff member: who (the directory row) and the role the token's groups grant."""

    admin_id: str
    username: str
    role: str
    db_role: str
    email: Optional[str]
    display_name: Optional[str]
    iss: str
    sub: str
    client_id: str
    auth: str = AUTH_COGNITO
    # shared.admin_users.is_owner (C6: staff.write is owner-only). Cached with the row for STAFF_STATE_TTL_S; the
    # staff directory writer re-reads it from the DB inside its own transaction before every write.
    is_owner: bool = False
    # AA-1110: shared.admin_users.is_business_owner (staff.add_lock), under the same rules as is_owner: False for a
    # Preview or E2E session and inside a view-as session, re-read by the writer in its transaction.
    is_business_owner: bool = False
    # AA-911 D-1: the token came from the Preview-only client; role is then always PREVIEW_ROLE, is_owner False.
    preview: bool = False
    # AA-816 A10b / AA-1035 A10d: a Dev-only E2E CIS identity (e2e_staff.DEV_ONLY_E2E_STAFF_ROLES); reads only.
    e2e_read_only: bool = False
    # AA-1035 A10d: the A10b identity only; the one flag that opens the e2e_staff.E2E_ALLOWED_WRITES allow-list and the
    # other A10b exceptions. Never True without e2e_read_only.
    e2e_allowlisted_writes: bool = False
    # AA-1429 A10i: the Content Team E2E identity only (e2e_staff.E2E_CONTENT_TEAM_WRITES). Never True without
    # e2e_read_only, never together with e2e_allowlisted_writes.
    e2e_content_team_writes: bool = False
    # AA-1110 A10j: the E2E business owner only (staff.add_lock, e2e_staff.E2E_ADD_LOCK_WRITES). Never True without
    # e2e_read_only, never together with the two flags above or is_business_owner.
    e2e_add_lock: bool = False
    # AA-1155 (T8): the capabilities this session holds: ROLE_PERMS of a built-in role, the custom role's own set for a
    # cis-custom holder (role = the custom code). /auth/verify-admin returns them; staff_authz reads them for a custom
    # role (never the built-in base role of the row).
    capabilities: frozenset[str] = frozenset()
    custom_label: Optional[str] = None
    # AA-1157: set when this request runs inside an owner's read-only "view as a lower role" session
    # (api/core/staff_view_as.py StaffViewAs): role / capabilities are then the target role's (target ∩ viewer) and
    # is_owner is False. None on every other request.
    view_as: Optional[Any] = None
    # AA-1176 A10h: the Dev-only E2E owner (e2e_staff.is_e2e_owner). Never True together with e2e_read_only.
    e2e_owner: bool = False

    @property
    def is_custom(self) -> bool:
        return staff_roles.is_custom_code(self.role)


def legacy_login_enabled() -> bool:
    """D3: the legacy CIS password session (HS256 path of /auth/verify-admin; the UI login reads the same
    name in the BFF and must parse it the same way). AA-816 S2: default OFF; only an explicit 1/true/yes/on
    (case and spaces ignored) turns it back on, so unset, empty or a typo keeps HS256 sessions refused. Read per
    call so a task-definition change is the whole rollback (no code change)."""
    value = os.environ.get("LEGACY_ADMIN_LOGIN_ENABLED", "").strip().lower()
    return value in _LEGACY_ON_VALUES


def token_kind(token: Any) -> str:
    """Which verifier runs; nothing is verified here.

    - ``"cognito"``: a JWT whose ``iss`` is one of the CIS staff verifier's issuers (WORKFORCE), or any
      ``iss``-bearing JWT when that verifier can not be built (so the caller answers 503, fail closed);
    - ``"legacy"``: a JWT without ``iss`` (the HS256 staff and tenant tokens, ``api/routers/auth.py``);
    - ``"other"``: a JWT with another ``iss`` (not a CIS staff token; left to the route's own guard);
    - ``"malformed"``: anything else."""
    if not isinstance(token, str) or not token or len(token) > MAX_TOKEN_CHARS:
        return AUTH_MALFORMED
    try:
        claims = jwt.decode(token, options={"verify_signature": False})
    except jwt.PyJWTError:
        return AUTH_MALFORMED
    if not isinstance(claims, dict):
        return AUTH_MALFORMED
    if "iss" not in claims:
        return AUTH_LEGACY
    try:
        staff_issuers = {cfg.issuer for cfg in identity_config.get_cis_staff_verifier().issuers}
    except Exception:  # noqa: BLE001 - bad env override: verify_staff_token answers 503
        return AUTH_COGNITO
    return AUTH_COGNITO if claims["iss"] in staff_issuers else AUTH_OTHER


def role_from_groups(groups: Iterable[str]) -> Optional[str]:
    """The highest built-in CIS role among the token's groups, or None when it holds no built-in ``cis-*`` group
    (``cis-custom`` is not a role by itself: :func:`has_custom_group`)."""
    held = set(groups or ())
    for group, role in GROUP_ROLES:
        if group in held:
            return role
    return None


def has_custom_group(groups: Iterable[str]) -> bool:
    """AA-1155: the token holds ``cis-custom`` (its role is the directory row's custom role)."""
    return CUSTOM_GROUP in set(groups or ())


async def verify_staff_token(token: str) -> Principal:
    """The C2 verifier for the CIS staff surface: 401 on an unacceptable token, 503 when the verifier can not
    be built (bad env override) or no JWKS was ever loaded for the issuer."""
    try:
        verifier = identity_config.get_cis_staff_verifier()
    except Exception as exc:  # noqa: BLE001 - a bad issuer/client override must answer 503, not 500
        logger.error("staff_identity_verifier_unavailable", error=type(exc).__name__)
        raise StaffAuthError(503, "Staff sign-in is unavailable", "verifier_build_failed") from exc
    try:
        return await verifier.verify(token)
    except InvalidToken as exc:
        raise StaffAuthError(401, "Invalid staff token", f"invalid_token:{exc}") from exc
    except AuthUnavailable as exc:
        logger.error("staff_identity_jwks_unavailable")
        raise StaffAuthError(503, "Staff sign-in is unavailable", "jwks_unavailable") from exc


# ── Directory lookup (shared.admin_users, migration 247) ──────────────────────────────────────────

_ROW_COLUMNS = ("id::text AS id, username, role::text AS role, email, display_name, is_active, is_owner, custom_role, "
                "is_business_owner")

SQL_BY_IDENTITY = (
    f"SELECT {_ROW_COLUMNS} FROM shared.admin_users WHERE cognito_iss = $1 AND cognito_sub = $2"
)
# First sign-in: bind the identity to the active, still unbound row with that address, exactly once.
SQL_FIRST_LINK = (
    "UPDATE shared.admin_users SET cognito_iss = $1, cognito_sub = $2, updated_at = now() "
    "WHERE lower(email) = $3 AND cognito_iss IS NULL AND cognito_sub IS NULL AND is_active "
    f"RETURNING {_ROW_COLUMNS}"
)
# Only for the refusal log: why the first link did not happen.
SQL_BY_EMAIL = (
    "SELECT id::text AS id, is_active, cognito_sub IS NOT NULL AS bound FROM shared.admin_users "
    "WHERE lower(email) = $1"
)
SQL_TOUCH_LOGIN = "UPDATE shared.admin_users SET last_login_at = now() WHERE id = $1::uuid"

# (iss, sub) -> (expires_at, row or None, last_login_at written for this entry)
_cache: dict[tuple[str, str], tuple[float, Optional[StaffRow], bool]] = {}


# AA-1389 (root ADR 0025 6.4): the bound-only lookup of the workqueue serve route, its own namespace. Key (iss, sub,
# client_id, grant fingerprint of the token's groups) -> (expires_at, row); positive entries only (a miss is read
# again, so a person who signs in to CIS for the first time is counted on the next peer call).
_bound_cache: dict[tuple[str, str, str, str], tuple[float, StaffRow]] = {}


def clear_cache() -> None:
    _cache.clear()
    _bound_cache.clear()


def _row(record: Any, grant: Optional[staff_roles.CustomGrant] = None) -> StaffRow:
    return StaffRow(
        admin_id=record["id"], username=record["username"], db_role=record["role"],
        email=record["email"], display_name=record["display_name"],
        is_owner=bool(record.get("is_owner") or False),
        custom_role=record.get("custom_role"), custom_grant=grant,
        is_business_owner=bool(record.get("is_business_owner") or False),
    )


async def _load(conn: Any, principal: Principal) -> Optional[StaffRow]:
    """The ACTIVE row bound to (iss, sub), binding it on the first sign-in; None when refused (logged)."""
    record = await conn.fetchrow(SQL_BY_IDENTITY, principal.iss, principal.sub)
    if record is None:
        email = (principal.email or "").strip().lower()
        if not email:
            logger.warning("staff_identity_refused", reason="unknown_identity_no_email", sub=principal.sub)
            return None
        if principal.email_verified is False:
            # ADR 0006 §6: link by email only on a verified address (defence in depth; the trigger checks too).
            logger.warning("staff_identity_refused", reason="email_not_verified", sub=principal.sub)
            return None
        try:
            record = await conn.fetchrow(SQL_FIRST_LINK, principal.iss, principal.sub, email)
        except asyncpg.UniqueViolationError:
            record = None  # a concurrent first sign-in bound it a moment ago; read it below
        if record is not None:
            logger.info("staff_identity_linked", admin_id=record["id"], sub=principal.sub,
                        client_id=principal.client_id)
        else:
            record = await conn.fetchrow(SQL_BY_IDENTITY, principal.iss, principal.sub)
            if record is None:
                other = await conn.fetchrow(SQL_BY_EMAIL, email)
                reason = ("unknown_email" if other is None
                          else "inactive" if not other["is_active"]
                          else "bound_to_other_identity" if other["bound"]
                          else "not_linked")
                logger.warning("staff_identity_refused", reason=reason, sub=principal.sub,
                               admin_id=other["id"] if other is not None else None)
                return None
    if not record["is_active"]:
        logger.warning("staff_identity_refused", reason="inactive", admin_id=record["id"], sub=principal.sub)
        return None
    custom_role = record.get("custom_role")
    # AA-1155: a row that names a custom role reads it with the row (one cache entry); a read failure only marks the
    # grant unreadable, so it refuses the custom holder and nobody else.
    grant = await staff_roles.load_cis_grant(conn, custom_role) if custom_role else None
    return _row(record, grant)


async def _cached_row(db: Any, principal: Principal, *, touch_login: bool) -> tuple[Optional[StaffRow], bool]:
    """(row or None, loaded_now). Cached for STAFF_STATE_TTL_S by (iss, sub), misses included.

    ``touch_login`` writes ``last_login_at`` at most once per cache entry, also when the entry was loaded by
    the bearer middleware (which never touches it), so the column stays at most one TTL behind."""
    key = (principal.iss, principal.sub)
    now = time.monotonic()
    hit = _cache.get(key)
    if hit and hit[0] > now:
        expires_at, row, touched = hit
        if touch_login and row is not None and not touched and await _touch(db, row):
            _cache[key] = (expires_at, row, True)
        return row, False
    try:
        async with db.acquire() as conn:
            row = await _load(conn, principal)
    except Exception as exc:  # noqa: BLE001 - a directory outage is 503, never a 500 or an open door
        logger.error("staff_identity_directory_unavailable", error=type(exc).__name__)
        raise StaffAuthError(503, "Staff directory is unavailable", "directory_unavailable") from exc
    touched = bool(touch_login and row is not None and await _touch(db, row))
    if len(_cache) >= STAFF_STATE_MAX:
        _cache.clear()
    _cache[key] = (now + STAFF_STATE_TTL_S, row, touched)
    return row, True


def grant_fingerprint(groups: Iterable[str]) -> str:
    """A short stable digest of the token's groups (the grant set), for the bound-only cache key."""
    return hashlib.sha256("\n".join(sorted(set(groups or ()))).encode()).hexdigest()[:16]


async def _bound_row(db: Any, principal: Principal) -> tuple[Optional[StaffRow], bool]:
    """AA-1389: (row or None, loaded_now) by ``(iss, sub)`` only: never the first link by e-mail, never a write.
    An inactive row reads as None. Only rows are cached (STAFF_STATE_TTL_S), never a miss."""
    key = (principal.iss, principal.sub, principal.client_id, grant_fingerprint(principal.groups))
    now = time.monotonic()
    hit = _bound_cache.get(key)
    if hit and hit[0] > now:
        return hit[1], False
    try:
        async with db.acquire() as conn:
            record = await conn.fetchrow(SQL_BY_IDENTITY, principal.iss, principal.sub)
            if record is None or not record["is_active"]:
                return None, True
            custom_role = record.get("custom_role")
            grant = await staff_roles.load_cis_grant(conn, custom_role) if custom_role else None
    except Exception as exc:  # noqa: BLE001 - a directory outage is 503, never a 500 or an open door
        logger.error("staff_identity_directory_unavailable", error=type(exc).__name__, bound_only=True)
        raise StaffAuthError(503, "Staff directory is unavailable", "directory_unavailable") from exc
    row = _row(record, grant)
    if len(_bound_cache) >= STAFF_STATE_MAX:
        _bound_cache.clear()
    _bound_cache[key] = (now + STAFF_STATE_TTL_S, row)
    return row, True


async def _touch(db: Any, row: StaffRow) -> bool:
    """Best effort ``last_login_at = now()``: bookkeeping, not authentication. A failure is logged and the
    sign-in still succeeds (the next verify-admin call retries)."""
    try:
        async with db.acquire() as conn:
            await conn.execute(SQL_TOUCH_LOGIN, row.admin_id)
        return True
    except Exception as exc:  # noqa: BLE001 - never fail a verified sign-in over bookkeeping
        logger.warning("staff_identity_touch_failed", admin_id=row.admin_id, error=type(exc).__name__)
        return False


def _custom_grant(row: StaffRow, principal: Principal) -> staff_roles.CustomRole:
    """AA-1155 (R5.1): the custom role of a cis-custom holder, or 403 custom_role_unavailable (fail closed)."""
    grant = row.custom_grant
    state = grant.state if grant is not None else staff_roles.STATE_NO_ROLE
    if grant is None or not grant.ok or grant.role is None:
        logger.warning("staff_identity_refused", reason=CUSTOM_ROLE_UNAVAILABLE, state=state, admin_id=row.admin_id,
                       custom_role=row.custom_role, sub=principal.sub)
        raise StaffAuthError(403, staff_roles.CUSTOM_ROLE_REFUSED, CUSTOM_ROLE_UNAVAILABLE)
    return grant.role


async def resolve_staff(db: Any, principal: Principal, *, touch_login: bool = False,
                        bind: bool = True) -> StaffIdentity:
    """The CIS staff member behind a verified WORKFORCE token, or StaffAuthError (403 no CIS group or an unreadable
    custom role, 401 unknown / inactive / bound to another identity, 503 directory unavailable).

    ``bind=False`` (AA-1389, the workqueue serve route of another app's relay): the row is read by ``(iss, sub)`` only
    (:func:`_bound_row`: no first link by e-mail, no ``last_login_at``, its own cache without misses); every other
    step is the same."""
    from api.core.staff_authz import ROLE_PERMS  # noqa: PLC0415 - staff_authz reads this module lazily

    role = role_from_groups(principal.groups)
    custom = role is None and has_custom_group(principal.groups)
    if role is None and not custom:
        logger.warning("staff_identity_refused", reason="no_cis_group", sub=principal.sub,
                       client_id=principal.client_id, groups=list(principal.groups))
        raise StaffAuthError(403, "No CIS staff group", "no_cis_group")
    if db is None:
        raise StaffAuthError(503, "Staff directory is unavailable", "no_pool")
    row, loaded_now = (await _cached_row(db, principal, touch_login=touch_login) if bind
                       else await _bound_row(db, principal))
    if row is None:
        raise StaffAuthError(401, "Staff user is inactive or unknown", "inactive_or_unknown")
    # AA-1054 (rule 5g): the pilot fence refuses every E2E identity first, whatever its own Dev-only rules allow.
    await pilot_fence.check(row_email=row.email, token_email=principal.email, admin_id=row.admin_id,
                            sub=principal.sub, client_id=principal.client_id)
    custom_role: Optional[staff_roles.CustomRole] = None
    if custom:
        custom_role = _custom_grant(row, principal)
        role = custom_role.code
    elif loaded_now and (row.db_role != role or row.custom_role):
        # The group decides (ADR 0006); the reconcile job (C7) reports the difference. AA-1155: a row with a custom
        # role whose token resolved to a built-in group (a cis-* group left beside cis-custom outranks it) is drift too.
        logger.warning("staff_role_drift", admin_id=row.admin_id, group_role=role, db_role=row.db_role,
                       custom_role=row.custom_role, sub=principal.sub)
    e2e_read_only = e2e_staff.is_dev_only_e2e_staff(row.email) or e2e_staff.is_dev_only_e2e_staff(principal.email)
    # A10d: the A10b exceptions belong to the A10b address alone; a cs address on either side never gets them.
    e2e_allowlisted_writes = (
        (e2e_staff.is_e2e_cis_admin(row.email) or e2e_staff.is_e2e_cis_admin(principal.email))
        and not e2e_staff.is_e2e_cis_cs(row.email) and not e2e_staff.is_e2e_cis_cs(principal.email)
    )
    # A10i: both sides name the Content Team address, with exactly the built-in content role (rule 5e-1).
    e2e_content_team_writes = (
        e2e_staff.is_e2e_content_team(row.email) and e2e_staff.is_e2e_content_team(principal.email)
        and role == e2e_staff.E2E_CIS_CONTENT_TEAM_TEST_STAFF_ROLE and not custom and row.custom_role is None
        and not e2e_allowlisted_writes
    )
    if e2e_read_only:
        if not e2e_staff.dev_only_e2e_environment():
            logger.warning("staff_identity_refused", reason=e2e_staff.E2E_NOT_ALLOWED_HERE, admin_id=row.admin_id,
                           sub=principal.sub, client_id=principal.client_id)
            raise StaffAuthError(403, e2e_staff.E2E_NOT_ALLOWED_HERE, e2e_staff.E2E_NOT_ALLOWED_HERE)
        if loaded_now:
            logger.info("staff_identity_e2e_read_only", admin_id=row.admin_id, sub=principal.sub,
                        client_id=principal.client_id, allowlisted_writes=e2e_allowlisted_writes,
                        content_team_writes=e2e_content_team_writes)
    e2e_add_lock = _check_e2e_business_owner(row, principal, role, custom)
    e2e_owner = _check_e2e_owner(row, principal, role, custom, loaded_now)
    preview = identity_config.is_preview_client(principal.client_id)
    final_role = PREVIEW_ROLE if preview else role
    capabilities = (custom_role.capabilities if custom_role is not None and not preview
                    else ROLE_PERMS.get(final_role, frozenset()))
    if preview:
        # AA-911 D-1: a Preview-host session is the viewer, never the group role and never an owner.
        logger.info("staff_identity_preview_capped", admin_id=row.admin_id, group_role=role, role=PREVIEW_ROLE,
                    client_id=principal.client_id)
    return StaffIdentity(
        admin_id=row.admin_id, username=row.username, role=final_role,
        db_role=row.db_role, email=row.email or principal.email, display_name=row.display_name,
        iss=principal.iss, sub=principal.sub, client_id=principal.client_id,
        is_owner=False if preview or e2e_read_only else row.is_owner, preview=preview,
        is_business_owner=row.is_business_owner and not (preview or e2e_read_only or e2e_owner),
        e2e_read_only=e2e_read_only, e2e_allowlisted_writes=e2e_read_only and e2e_allowlisted_writes,
        e2e_content_team_writes=e2e_read_only and e2e_content_team_writes,
        e2e_add_lock=e2e_read_only and e2e_add_lock and not preview,
        e2e_owner=e2e_owner and not e2e_read_only,
        capabilities=frozenset(capabilities),
        custom_label=custom_role.label if custom_role is not None and not preview else None,
    )


def _check_e2e_business_owner(row: StaffRow, principal: Principal, role: Optional[str], custom: bool) -> bool:
    """A10j (rule 5e-2): False when neither the row nor the token names the E2E business owner; else refuse any other
    shape (403 e2e_business_owner_scope) and answer True. Outside Dev the read-only rule above refused it already."""
    if not (e2e_staff.is_e2e_business_owner_like(row.email) or e2e_staff.is_e2e_business_owner_like(principal.email)):
        return False
    shape_ok = (
        e2e_staff.dev_only_e2e_environment()
        and e2e_staff.is_e2e_business_owner(row.email) and e2e_staff.is_e2e_business_owner(principal.email)
        and frozenset(principal.groups or ()) == e2e_staff.E2E_BUSINESS_OWNER_GROUPS
        and role == e2e_staff.E2E_BUSINESS_OWNER_TEST_STAFF_ROLE and not custom
        and row.db_role == e2e_staff.E2E_BUSINESS_OWNER_TEST_STAFF_ROLE and row.custom_role is None
        and not row.is_owner and not row.is_business_owner
    )
    if not shape_ok:
        logger.warning("staff_identity_refused", reason=e2e_staff.E2E_BUSINESS_OWNER_SCOPE, admin_id=row.admin_id,
                       sub=principal.sub, client_id=principal.client_id)
        raise StaffAuthError(403, e2e_staff.E2E_BUSINESS_OWNER_SCOPE, e2e_staff.E2E_BUSINESS_OWNER_SCOPE)
    return True


def _check_e2e_owner(row: StaffRow, principal: Principal, role: Optional[str], custom: bool, loaded_now: bool) -> bool:
    """A10h (rule 5f): False when neither the row nor the token names the E2E owner address; else refuse it outside
    Dev (403 e2e_not_allowed_here) or outside its exact shape (403 e2e_owner_scope) and answer True."""
    if not (e2e_staff.is_e2e_owner_like(row.email) or e2e_staff.is_e2e_owner_like(principal.email)):
        return False

    def refuse(reason: str, detail: str) -> None:
        logger.warning("staff_identity_refused", reason=reason, admin_id=row.admin_id, sub=principal.sub,
                       client_id=principal.client_id)
        raise StaffAuthError(403, detail, reason)

    if not e2e_staff.dev_only_e2e_environment():
        refuse(e2e_staff.E2E_NOT_ALLOWED_HERE, e2e_staff.E2E_NOT_ALLOWED_HERE)
    shape_ok = (
        e2e_staff.is_e2e_owner(row.email) and e2e_staff.is_e2e_owner(principal.email)
        and frozenset(principal.groups or ()) in e2e_staff.E2E_OWNER_GROUP_SETS
        and role == e2e_staff.E2E_OWNER_TEST_STAFF_ROLE and not custom
        and row.db_role == e2e_staff.E2E_OWNER_TEST_STAFF_ROLE and row.custom_role is None
        and not e2e_staff.is_dev_only_e2e_staff(row.email) and not e2e_staff.is_dev_only_e2e_staff(principal.email)
    )
    if not shape_ok:
        refuse(e2e_staff.E2E_OWNER_SCOPE, e2e_staff.E2E_OWNER_SCOPE)
    if loaded_now:
        logger.info("staff_identity_e2e_owner", admin_id=row.admin_id, sub=principal.sub,
                    client_id=principal.client_id, is_owner=row.is_owner)
    return True


async def authenticate(db: Any, token: str, *, touch_login: bool = False) -> StaffIdentity:
    """verify_staff_token + resolve_staff + the administrator MFA check (AA-1111, :mod:`api.core.staff_mfa`: 403
    ``mfa_required`` for an administrator session without an authenticator code while the switch is on)."""
    from api.core import staff_mfa  # noqa: PLC0415 - staff_mfa imports this module

    principal = await verify_staff_token(token)
    identity = await resolve_staff(db, principal, touch_login=touch_login)
    staff_mfa.check(identity, token)
    return identity
