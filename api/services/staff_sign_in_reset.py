"""AA-1373 (root ADR 0006e) — "Reset sign-in": a second administrator recovers a staff member's sign-in.

The WORKFORCE pool has no self-service recovery (account recovery ``admin_only``, on purpose: a "Forgot password" link
or backup codes would let someone past the authenticator with the mailbox alone). Before this, a staff member who lost
the phone with the authenticator app needed the tech lead's terminal tool. Now a platform owner (the people who already
write the staff directory: an active ``admin`` row with ``is_owner``, on a company Cognito sign-in, capability
``staff.write``) resets another person's sign-in from Platform > Staff:

1. ``AdminSetUserMFAPreference`` with ``SoftwareTokenMfaSettings`` ``Enabled=false, PreferredMfa=false``: the
   authenticator app is turned off, so sign-in falls back to the e-mail code (choice-based sign-in, ``EMAIL_OTP``).
2. ``AdminUserGlobalSignOut``: every refresh token of the person is revoked (at most one live 15-minute access token
   remains). Their open view-as sessions end with it (``view_as.close_open_sessions``), like the directory's sign-out.

The password is NOT touched. Cognito cannot remove a password ("You can't remove the password for a user who already
has a password", AdminSetUserPassword API reference), and a random unknown password would leave the person able to
sign in with the e-mail code but unable to enrol again: the Security page's first enrolment calls ``ChangePassword``,
which needs the previous password whenever the user has one (``password_unknown``). So the person signs in with the
e-mail code and enrols a new authenticator on ``/security``, typing the current password there if they know it. A
person who also forgot the password still needs the tech lead's ``staff-totp-enroll`` (root ADR 0006e, consequences).
``AdminSetUserPassword`` therefore stays in the task role's explicit Deny.

Rules (checked on rows locked ``FOR UPDATE``, in one transaction, before any Cognito call):

- the actor is re-read (``staff_directory._require_owner``): active owner with the admin role, else 403;
- the Dev-only E2E owner may not reset anybody (403 ``e2e_owner_scope``): an automated identity never turns off a
  person's authenticator;
- nobody resets their own sign-in (403 ``self_reset``): a second administrator does it, so a stolen administrator
  session cannot strip its own second factor;
- the break-glass account is never reset here (403 ``breakglass``, ``staff_directory._load_target``);
- the target needs a work e-mail (409 ``no_email``) and an active account (409 ``inactive``);
- a written reason of at least ``cis.platform.reason_high_impact_min_chars`` characters (422 ``reason_too_short``; the
  platform-wide minimum of every high-impact change, shared/admin_limits.py).

The E2E read-only admin and every other read-only or view-as session are refused earlier, by the staff bearer
middleware and ``staff_authz._write_refusal`` (``e2e_read_only``, ``view_as_read_only``); the route is not in the E2E
write allow-list.

Not configured: until the AA-CIS-Infra change that allows ``AdminSetUserMFAPreference`` on the WORKFORCE pool is
applied, Cognito answers ``AccessDeniedException`` for step 1; the reset then answers 503 ``reset_not_configured``,
nothing in Cognito changed, and the audit row says ``outcome: not_configured``.

Audit: exactly one ``acp_shared.audit_log`` row per attempt, written after the Cognito steps, with what happened:
``action`` ``staff.security.reset_by_admin``, ``actor`` ``admin:<actor id>``, ``actor_type`` ``staff``,
``resource_type`` ``staff_security`` and ``resource_id`` the target's admin id (the same resource as the person's own
Security page rows, so the audit page shows the reset next to the new enrolment), ``details``: the reason, the target's
masked address, ``outcome`` (``ok`` / ``failed`` / ``not_configured``), the steps done, the failed step and its error
code, whether a notice e-mail was queued and the view-as sessions that ended. Never a password or code. Each Cognito
call is also in CloudTrail, and AA-CIS-Infra pages on every WORKFORCE ``AdminSetUserMFAPreference``.

Notice e-mail: after a successful reset, one ``staff_security_notice_email`` job is queued in the audit row's
transaction (:mod:`services.jobs.staff_security_notice_email_job`, SES like the staff invitation). It tells the person
what happened, by whom, and what to do next; it holds the sign-in page link only. Not queued when SES is not configured
(``not_configured``) or the address is not a company address (``not_applicable``, the Dev-only E2E mailboxes).

Retry: both Cognito steps are idempotent; a failed or partial reset (502 ``reset_failed``) is retried by pressing Reset
sign-in again with a reason.
"""
from __future__ import annotations

import asyncio
import uuid
from dataclasses import dataclass, field
from typing import Any, Optional

import structlog
from botocore.exceptions import ClientError

from api.core import e2e_staff, view_as
from api.services import staff_directory as sd
from api.services import staff_e2e_owner, staff_invite
from shared import admin_limits
from services.acp_shared.audit_log import write_audit_log

logger = structlog.get_logger()

ACTION = "staff.security.reset_by_admin"
RESOURCE_TYPE = "staff_security"   # api/core/staff_security.RESOURCE_TYPE (the person's own Security page rows)
OPERATION = "reset_sign_in"
REASON_MAX = 500  # technical-constant: column hygiene of the audit row, not a policy value
NOTICE_KIND = "staff_security_notice_email"
NOTICE_MAX_ATTEMPTS = 5  # technical-constant: job retry count of the notice e-mail, not a policy value

# The only Cognito operations this module may call (the reset half of the CIS task role's WORKFORCE allow-list), with
# their boto3 method names (spelled out: "MFA" does not snake-case like the directory's operations).
_BOTO_METHODS = {"AdminSetUserMFAPreference": "admin_set_user_mfa_preference",
                 "AdminUserGlobalSignOut": "admin_user_global_sign_out"}
COGNITO_OPERATIONS = frozenset(_BOTO_METHODS)
NOT_CONFIGURED_CODES = frozenset({"AccessDeniedException", "AccessDenied", "UnauthorizedOperation"})

OUTCOME_OK = "ok"
OUTCOME_FAILED = "failed"
OUTCOME_NOT_CONFIGURED = "not_configured"

NOTICE_QUEUED = "queued"
NOTICE_NOT_CONFIGURED = "not_configured"
NOTICE_NOT_APPLICABLE = "not_applicable"
NOTICE_NOT_SENT = "not_sent"   # the reset did not succeed, so nobody is told

SELF_RESET = "You cannot reset your own sign-in. Ask another administrator to do it."
E2E_OWNER_REFUSED = "The E2E owner account may not reset anybody's sign-in"
NOT_CONFIGURED_DETAIL = ("Resetting a sign-in is not set up on this server yet: the permission to turn off an "
                         "authenticator is missing. Nothing was changed.")
FAILED_DETAIL = ("The reset did not finish ({step}: {code}). Nothing is lost: press Reset sign-in again. Steps already "
                 "done: {done}.")


class ResetRefused(sd.StaffDirectoryError):
    """A refused reset; same shape as the directory's refusals (status, detail, code)."""


@dataclass
class ResetResult:
    staff_id: str
    outcome: str = OUTCOME_OK
    steps: list[str] = field(default_factory=list)
    failed_step: Optional[str] = None
    error_code: Optional[str] = None
    notice: str = NOTICE_NOT_SENT
    notice_job_id: Optional[str] = None
    ended_view_as_sessions: list[str] = field(default_factory=list)


# ── Validation ───────────────────────────────────────────────────────────────────────────────────

def require_reason(reason: Any) -> str:
    """The reason as one clean line (control and invisible characters out, whitespace collapsed), or 422."""
    text = staff_invite.clean_name(reason, REASON_MAX) if isinstance(reason, str) else ""
    least = admin_limits.high_impact_reason_min()
    if len(text) < least:
        raise ResetRefused(422, f"Give a reason of at least {least} characters", "reason_too_short")
    return text


def mask_email(email: Optional[str]) -> str:
    """``ab***@domain``: enough to tell two people apart in a list, not the full address."""
    local, sep, domain = (email or "").strip().lower().rpartition("@")
    if not sep or not local:
        return ""
    return f"{local[:2]}***@{domain}"


def check_actor(actor: Any) -> None:
    """The Dev-only E2E owner passes the owner re-read but never resets anybody. Raises :class:`ResetRefused`."""
    if staff_e2e_owner.is_actor(actor):
        raise ResetRefused(403, E2E_OWNER_REFUSED, e2e_staff.E2E_OWNER_SCOPE)


def check_target(actor: Any, target: Any) -> None:
    """The rules on the locked rows (the directory already refused a missing row and break-glass). Raises
    :class:`ResetRefused`."""
    if target["id"] == actor["id"]:
        raise ResetRefused(403, SELF_RESET, "self_reset")
    if not target["email"]:
        raise ResetRefused(409, "This account has no work email, so it has no company sign-in to reset", "no_email")
    if not target["is_active"]:
        raise ResetRefused(409, "This account is disabled; enable it before resetting its sign-in", "inactive")


# ── Cognito ──────────────────────────────────────────────────────────────────────────────────────

class ResetCognito:
    """The two reset calls on the WORKFORCE pool, on the directory writer's client (same Session, pool id, timeouts:
    :class:`api.services.staff_directory.CognitoDirectory`). Sync boto3, run through ``asyncio.to_thread``."""

    def __init__(self, directory: sd.CognitoDirectory) -> None:
        self._directory = directory

    def _call(self, operation: str, **params: Any) -> Any:
        if operation not in COGNITO_OPERATIONS:
            raise RuntimeError(f"Cognito operation {operation} is not allowed for the sign-in reset")
        method = getattr(self._directory.client(), _BOTO_METHODS[operation])
        return method(UserPoolId=self._directory.pool_id, **params)

    def disable_totp(self, email: str) -> None:
        """Authenticator app off and not preferred. A user without one is unchanged (Cognito accepts it)."""
        self._call("AdminSetUserMFAPreference", Username=email,
                   SoftwareTokenMfaSettings={"Enabled": False, "PreferredMfa": False})

    def global_sign_out(self, email: str) -> None:
        self._call("AdminUserGlobalSignOut", Username=email)


def _error_code(exc: BaseException) -> str:
    if isinstance(exc, ClientError):
        return str(exc.response.get("Error", {}).get("Code") or "ClientError")
    return type(exc).__name__


async def _run_cognito(cognito: ResetCognito, email: str, result: ResetResult) -> ResetResult:
    """Step 1, then step 2; stop at the first failure. A refusal of step 1 for lack of permission = not configured."""
    for name, call in (("disable_totp", cognito.disable_totp), ("global_sign_out", cognito.global_sign_out)):
        try:
            await asyncio.to_thread(call, email)
        except Exception as exc:  # noqa: BLE001 - any failure is an outcome, never a 500
            code = _error_code(exc)
            not_configured = name == "disable_totp" and code in NOT_CONFIGURED_CODES
            result.outcome = OUTCOME_NOT_CONFIGURED if not_configured else OUTCOME_FAILED
            result.failed_step, result.error_code = name, code
            logger.warning("staff_sign_in_reset_cognito_failed", staff_id=result.staff_id, step=name, error=code)
            return result
        result.steps.append(name)
    return result


# ── Notice e-mail (queued with the audit row) ────────────────────────────────────────────────────

async def _queue_notice(conn: Any, *, staff_id: str, actor_id: str, email: str) -> tuple[str, Optional[str]]:
    if not staff_invite.is_staff_address(email):
        return NOTICE_NOT_APPLICABLE, None
    if not staff_invite.mail_configured():
        return NOTICE_NOT_CONFIGURED, None
    from shared.jobs import queue  # lazy: shared.jobs.worker imports shared.cost_guard

    payload = {"staff_id": staff_id, "requested_by": actor_id, "event": "reset_by_admin"}
    job_id, _ = await queue.enqueue(conn, NOTICE_KIND, payload, idempotency_key=f"{NOTICE_KIND}:{uuid.uuid4()}",
                                    max_attempts=NOTICE_MAX_ATTEMPTS, created_by=f"admin:{actor_id}")
    return NOTICE_QUEUED, job_id


def audit_details(result: ResetResult, *, reason: str, email: str) -> dict[str, Any]:
    return {
        "event": "reset_by_admin",
        "outcome": result.outcome,
        "reason": reason,
        "target_email_masked": mask_email(email),
        "steps_done": list(result.steps),
        "failed_step": result.failed_step,
        "error_code": result.error_code,
        "notice": result.notice,
        "password": "unchanged",
        **({"ended_view_as_sessions": result.ended_view_as_sessions} if result.ended_view_as_sessions else {}),
    }


async def _record(pool: Any, result: ResetResult, *, actor_id: str, reason: str, email: str) -> None:
    """One transaction: end the view-as sessions and queue the notice (success only), then the one audit row."""
    async with pool.acquire() as conn:
        async with conn.transaction():
            if result.outcome == OUTCOME_OK:
                closed = await view_as.close_open_sessions(conn, actor=f"admin:{actor_id}",
                                                           cause="staff_sign_in_reset", staff_id=result.staff_id)
                result.ended_view_as_sessions = [r["session_id"] for r in closed]
                result.notice, result.notice_job_id = await _queue_notice(
                    conn, staff_id=result.staff_id, actor_id=actor_id, email=email)
            await write_audit_log(conn, tenant_id=None, actor=f"admin:{actor_id}", action=ACTION,
                                  resource_type=RESOURCE_TYPE, resource_id=result.staff_id, actor_type="staff",
                                  details=audit_details(result, reason=reason, email=email))


# ── The operation ────────────────────────────────────────────────────────────────────────────────

async def reset_sign_in(pool: Any, directory: sd.CognitoDirectory, *, actor_id: str, staff_id: str,
                        reason: Any) -> ResetResult:
    """Check, reset in Cognito, record. Raises :class:`ResetRefused` (or the directory's refusals) before any
    Cognito call; answers the result otherwise (the route maps ``not_configured`` to 503 and ``failed`` to 502)."""
    text = require_reason(reason)
    async with pool.acquire() as conn:
        async with conn.transaction():
            actor = await sd._require_owner(conn, actor_id)
            check_actor(actor)
            target = await sd._load_target(conn, staff_id, actor)
            check_target(actor, target)
    staff_id, email = target["id"], target["email"].strip().lower()
    result = await _run_cognito(ResetCognito(directory), email, ResetResult(staff_id=staff_id))
    await _record(pool, result, actor_id=actor_id, reason=text, email=email)
    logger.info("staff_sign_in_reset", staff_id=staff_id, actor_id=actor_id, outcome=result.outcome,
                notice=result.notice)
    return result
