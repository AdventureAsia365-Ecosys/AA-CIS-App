"""Self-service staff security: the audit side of the Security page (AA-1366; root ADR 0006d).

The CIS admin Security page (``frontend/app/security``) lets a staff member change their password and enrol, reset or
remove an authenticator app (TOTP). The Amazon Cognito calls themselves happen in the CIS frontend server (the BFF)
with the person's own step-up access token; the CIS API holds no Cognito admin right for this (AA-CIS-Infra
``identity_iam.tf`` denies ``AdminSetUserPassword`` / ``AdminSetUserMFAPreference`` to the CIS task role on purpose).
This module is what the BFF asks the CIS API:

- ``check``: who is this token, and may this person change their own sign-in settings here? Never writes a row.
  Refused (``allowed`` false): the Dev-only E2E identities (their automated e-mail-code sign-in would stop working once
  an authenticator is enrolled, root ADR 0006a A10b/A10d/A10h) and the capped Preview session.
- every other event writes **one** ``acp_shared.audit_log`` row (``action`` ``staff.security.<event>``, ``actor``
  ``admin:<admin_users.id>``, ``actor_type`` ``staff``, ``resource_type`` ``staff_security``, ``resource_id`` the
  admin id) with the outcome and the sign-in factors of the step-up session (``amr``). Never a password, a code or a
  setup key: the BFF never sends them and :func:`clean_detail` keeps only known short fields.

The token is verified (signature, issuer, client, expiry) and the directory row resolved exactly like
``/auth/verify-admin``, but **without** the administrator MFA check (:mod:`api.core.staff_mfa`): this route exists so an
administrator refused with ``mfa_required`` can enrol an authenticator and record it. It only answers about the caller
and only writes an audit row about the caller, so skipping the check opens nothing else.

The token must be a **step-up** token: its ``scope`` claim carries ``aws.cognito.signin.user.admin``, which only the
Security page's fresh sign-in requests (root ADR 0006d decision 2). The everyday session token (``openid email
profile``), which a staff member can copy from their own browser, is refused 403 ``step_up_required`` for ``check`` and
for every event, so nobody can write a forged ``staff.security.*`` row with it.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional

import jwt
import structlog

from api.core import staff_identity, staff_mfa

logger = structlog.get_logger()

ACTION_PREFIX = "staff.security."
RESOURCE_TYPE = "staff_security"
CHECK = "check"

# event -> what happened (docs + the audit page's filter "staff.security.")
EVENTS: dict[str, str] = {
    "step_up": "the person confirmed it was them and opened the Security page (a fresh sign-in)",
    "password_changed": "the person changed their password (authenticator already on)",
    "totp_enrolled": "an authenticator app was added and is now required at sign-in (password chosen in the same step)",
    "totp_reset": "the authenticator app was replaced by a new one (new phone)",
    "totp_removed": "the authenticator app was removed; the password became an unknown one (e-mail code again)",
    "totp_code_refused": "a 6-digit code from the authenticator app was not accepted",
    "password_refused": "a password change was refused (wrong current password or the pool's password rules)",
}
OUTCOMES = frozenset({"ok", "refused", "failed", "rolled_back"})

# The detail keys the BFF may send, each a short string (never a secret).
DETAIL_KEYS = frozenset({"reason", "step", "cognito_error"})
DETAIL_MAX = 120  # technical-constant: column hygiene of the audit row, not a policy value

# Only the Security page's step-up sign-in carries this scope (AA-CIS-Infra identity.tf self_service clients).
SELF_SERVICE_SCOPE = "aws.cognito.signin.user.admin"
STEP_UP_REQUIRED = "step_up_required"

REASON_TEST_ACCOUNT = "test_account"
REASON_PREVIEW = "preview_session"


@dataclass(frozen=True)
class SecurityCheck:
    admin_id: str
    email: Optional[str]
    display_name: Optional[str]
    allowed: bool
    reason: Optional[str]


def may_change(identity: staff_identity.StaffIdentity) -> tuple[bool, Optional[str]]:
    """May this verified staff member change their own sign-in settings from the Security page?"""
    if identity.preview:
        return False, REASON_PREVIEW
    if identity.e2e_read_only or getattr(identity, "e2e_owner", False):
        return False, REASON_TEST_ACCOUNT
    return True, None


def clean_detail(detail: Any) -> dict[str, str]:
    """Only the known short string fields of ``detail``; anything else is dropped (never a secret in the row)."""
    if not isinstance(detail, dict):
        return {}
    out: dict[str, str] = {}
    for key in sorted(DETAIL_KEYS):
        value = detail.get(key)
        if isinstance(value, str) and value:
            out[key] = value[:DETAIL_MAX]
    return out


def token_scopes(token: Any) -> tuple[str, ...]:
    """The ``scope`` values of an already verified access token (empty when absent or malformed)."""
    if not isinstance(token, str) or not token:
        return ()
    try:
        claims = jwt.decode(token, options={"verify_signature": False})
    except jwt.PyJWTError:
        return ()
    value = claims.get("scope") if isinstance(claims, dict) else None
    if not isinstance(value, str):
        return ()
    return tuple(v for v in value.split() if v)


async def identify(db: Any, token: str) -> staff_identity.StaffIdentity:
    """verify_staff_token + the step-up scope + resolve_staff, deliberately without the administrator MFA check
    (module docstring)."""
    principal = await staff_identity.verify_staff_token(token)
    # Read only after the signature check above: the scope of an unverified token means nothing.
    if SELF_SERVICE_SCOPE not in token_scopes(token):
        raise staff_identity.StaffAuthError(403, STEP_UP_REQUIRED, "missing_self_service_scope")
    return await staff_identity.resolve_staff(db, principal)


async def check(db: Any, token: str) -> SecurityCheck:
    identity = await identify(db, token)
    allowed, reason = may_change(identity)
    return SecurityCheck(identity.admin_id, identity.email, identity.display_name, allowed, reason)


def build_row(identity: staff_identity.StaffIdentity, token: str, event: str, outcome: str,
              detail: Any) -> dict[str, Any]:
    """The audit row of one Security page event (pure)."""
    return {
        "tenant_id": None,
        "actor": f"admin:{identity.admin_id}"[:64],
        "actor_type": "staff",
        "action": f"{ACTION_PREFIX}{event}",
        "resource_type": RESOURCE_TYPE,
        "resource_id": identity.admin_id,
        "details": {
            "event": event,
            "outcome": outcome,
            "role": identity.role,
            "is_owner": identity.is_owner,
            "client_id": identity.client_id,
            # the factors of the step-up sign-in (["email_otp"], ["pwd", "otp", "mfa"], ...), read from the verified
            # token like api/core/staff_mfa.py does
            "amr": list(staff_mfa.token_amr(token)),
            **clean_detail(detail),
        },
    }


async def record(db: Any, token: str, event: str, outcome: str, detail: Any = None) -> str:
    """Write the one audit row of ``event`` and answer the admin id. ``event``/``outcome`` are checked by the caller."""
    from services.acp_shared.audit_log import write_audit_log

    identity = await identify(db, token)
    row = build_row(identity, token, event, outcome, detail)
    await write_audit_log(db, **row)
    logger.info("staff_security_event", admin_id=identity.admin_id, security_event=event, outcome=outcome,
                client_id=identity.client_id)
    return identity.admin_id
