"""AA-1373 (root ADR 0006e) — job kind `staff_security_notice_email`: tell a staff member their sign-in was reset.

Queued by api/services/staff_sign_in_reset.reset_sign_in in the transaction that writes the
``staff.security.reset_by_admin`` audit row, only after the reset succeeded in Cognito and only for a company address
with the SES sender configured. Payload: {"staff_id", "requested_by" (admin user id), "event": "reset_by_admin"} — ids
only; the handler re-reads the row at send time. Same SES path as the staff invitation (shared/aws_client/ses_mailer.py,
From ``SES_FROM_ADDRESS``, configuration set ``SES_CONFIGURATION_SET``).

The message says what happened (authenticator turned off, signed out everywhere), who did it, and what to do next
(sign in with the e-mail code, set up a new authenticator on Security). It holds the sign-in page link only: no code,
token, password or link carrying a secret. It does not quote the administrator's reason (an internal note).

- SES_FROM_ADDRESS unset -> NonRetryable (on_terminal writes `staff.security.notice_not_sent`).
- Row gone, disabled, break-glass, without an email or outside @adventure.asia -> succeeds as `skipped`, with a
  `staff.security.notice_not_sent` row.
- A `staff.security.notice_sent` row for this job already exists -> done without sending.
- SES refusal a retry cannot fix -> NonRetryable; throttling, network and 5xx are retried by the runner.
- Sent -> `staff.security.notice_sent` (job id + SES message id). The result holds no address.
"""
from __future__ import annotations

import html
import uuid
from typing import Any, Optional

import structlog

from api.services import staff_invite as si
from api.services import staff_sign_in_reset as reset
from api.services.staff_directory import is_breakglass
from services.acp_shared.audit_log import write_audit_log
from shared.aws_client import ses_mailer
from shared import mail_roles
from shared.aws_client.ses_mailer import Message
from shared.jobs.registry import JobContext, NonRetryable, job_kind

logger = structlog.get_logger()

KIND = reset.NOTICE_KIND
SENT = "staff.security.notice_sent"
NOT_SENT = "staff.security.notice_not_sent"
WORKER_ACTOR = f"job:{KIND}"
SUBJECT = "Your Adventure Asia staff sign-in was reset"
SECURITY_PATH = "/security"

SQL_TARGET = ("SELECT id::text AS id, username, email, display_name, is_active FROM shared.admin_users "
              "WHERE id = $1::uuid")
SQL_ALREADY_SENT = ("SELECT 1 FROM acp_shared.audit_log WHERE action = $1 AND resource_type = $2 AND resource_id = $3 "
                    "AND details->>'job_id' = $4 LIMIT 1")


async def _audit(pool: Any, action: str, staff_id: str, details: dict) -> None:
    await write_audit_log(pool, tenant_id=None, actor=WORKER_ACTOR, action=action,
                          resource_type=reset.RESOURCE_TYPE, resource_id=staff_id, details=details)


def _staff_id(payload: Any) -> str:
    raw = (payload or {}).get("staff_id") if isinstance(payload, dict) else None
    try:
        return str(uuid.UUID(str(raw)))
    except (ValueError, TypeError):
        raise NonRetryable(f"payload.staff_id is not a uuid: {raw!r}") from None


def skip_reason(row: Optional[dict]) -> Optional[str]:
    if row is None:
        return "account_not_found"
    if is_breakglass(row.get("username"), row.get("email")):
        return "breakglass"
    if not row.get("is_active"):
        return "account_disabled"
    if not si.is_staff_address(row.get("email")):
        return "not_a_staff_address"
    return None


def render_notice(*, to: str, display_name: Any, actor_name: Any, base_url: Optional[str] = None) -> Message:
    """The notice (plain text + HTML). ``to`` is the account's work address (already checked)."""
    base = (base_url or si.admin_base_url()).rstrip("/")
    login_url, security_url = f"{base}{si.LOGIN_PATH}", f"{base}{SECURITY_PATH}"
    name = si.clean_name(display_name)
    actor = si.clean_name(actor_name) or si.UNKNOWN_ACTOR
    greeting = f"Hello {name}," if name else "Hello,"
    steps = [
        f'Open {login_url} and click "{si.SIGN_IN_BUTTON}".',
        f"Choose the e-mail code, and enter the code we send to {to} on {si.SIGN_IN_HOST}.",
        f"Open {security_url} (account menu, Security) and set up a new authenticator app.",
    ]
    lines = [
        greeting, "",
        f"{actor} reset your sign-in to the Adventure Asia staff admin.",
        "Your authenticator app no longer works for this account, and you were signed out on every device. "
        "Your password did not change.", "",
        "What to do now",
        *[f"{i}. {s}" for i, s in enumerate(steps, 1)], "",
        f"If you did not ask for this, contact {actor} or {si.OWNER_CONTACT} at once. Replies to this address are "
        "not read.", "",
        "Adventure Asia",
    ]
    e = html.escape
    items = "".join(f'<li style="margin:0 0 6px 0">{e(s)}</li>' for s in steps)
    body = (
        f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{e(SUBJECT)}</title></head>'
        f'<body style="margin:0;padding:24px;background:{si.COLOR_BG};font-family:Poppins,Arial,Helvetica,sans-serif;'
        f'color:{si.COLOR_BODY};font-size:15px;line-height:1.55">'
        f'<div style="max-width:560px;margin:0 auto;background:{si.COLOR_CARD};border:1px solid {si.COLOR_LINE};'
        'border-radius:12px;padding:28px">'
        f'<p style="margin:0 0 12px 0">{e(greeting)}</p>'
        f'<p style="margin:0 0 12px 0"><strong style="color:{si.COLOR_INK}">{e(actor)}</strong> reset your sign-in to '
        'the Adventure Asia staff admin.</p>'
        '<p style="margin:0 0 18px 0">Your authenticator app no longer works for this account, and you were signed out '
        'on every device. Your password did not change.</p>'
        f'<p style="margin:0 0 6px 0;font-weight:600;color:{si.COLOR_INK}">What to do now</p>'
        f'<ol style="margin:0 0 16px 0;padding-left:20px">{items}</ol>'
        f'<p style="margin:0;font-size:12.5px;color:{si.COLOR_MUTED}">If you did not ask for this, contact {e(actor)} '
        f'or {e(si.OWNER_CONTACT)} at once. Replies to this address are not read.</p>'
        '</div></body></html>'
    )
    return Message(to=to, subject=SUBJECT, text="\n".join(lines), html=body)


async def mark_not_sent(pool: Any, job_row: dict) -> None:
    """on_terminal: the job failed or was cancelled."""
    payload = job_row.get("payload") or {}
    staff_id = payload.get("staff_id") if isinstance(payload, dict) else None
    if not staff_id:
        return
    await _audit(pool, NOT_SENT, str(staff_id), {"job_id": str(job_row.get("id")),
                                                 "reason": f"job_{job_row.get('status')}"})


async def _actor_name(pool: Any, actor_id: Any) -> Optional[str]:
    try:
        aid = str(uuid.UUID(str(actor_id)))
    except (ValueError, TypeError):
        return None
    row = await pool.fetchrow(si.SQL_ACTOR_NAME, aid)
    return (row["display_name"] or row["username"]) if row is not None else None


async def _send(ctx: JobContext, cfg: Any, message: Message, staff_id: str) -> str:
    client = ctx.resources.get("ses") or ses_mailer.ses_client(cfg.region)
    try:
        return await ses_mailer.send(client, message, sender=cfg.sender, configuration_set=cfg.configuration_set)
    except ses_mailer.MailError as e:
        logger.warning("staff_security_notice_ses_error", job_id=ctx.job_id, staff_id=staff_id, code=e.code)
        if e.permanent:
            raise NonRetryable(f"SES refused the notice ({e.code})") from None
        raise RuntimeError(f"SES send failed ({e.code}); the runner retries") from None


@job_kind(KIND, concurrency=2, max_attempts=reset.NOTICE_MAX_ATTEMPTS, expected_seconds=60,
          on_terminal=mark_not_sent)
async def run(ctx: JobContext) -> dict:
    payload = ctx.payload or {}
    staff_id = _staff_id(payload)
    cfg = ses_mailer.sender_config()
    if cfg is None:
        raise NonRetryable("SES_FROM_ADDRESS is unset: staff e-mail is not configured")
    if await ctx.pool.fetchval(SQL_ALREADY_SENT, SENT, reset.RESOURCE_TYPE, staff_id, ctx.job_id):
        return {"staff_id": staff_id, "status": "already_sent"}
    row = await ctx.pool.fetchrow(SQL_TARGET, staff_id)
    row = dict(row) if row is not None else None
    reason = skip_reason(row)
    if reason is not None:
        await _audit(ctx.pool, NOT_SENT, staff_id, {"job_id": ctx.job_id, "reason": reason})
        return {"staff_id": staff_id, "status": "skipped", "skip_reason": reason}
    message = render_notice(to=row["email"].strip().lower(), display_name=row.get("display_name"),
                            actor_name=await _actor_name(ctx.pool, payload.get("requested_by")))
    message = mail_roles.route(message, mail_roles.KIND_ROLES[KIND])
    message_id = await _send(ctx, cfg, message, staff_id)
    await _audit(ctx.pool, SENT, staff_id, {"job_id": ctx.job_id, "message_id": message_id,
                                            "event": payload.get("event"), "requested_by": payload.get("requested_by"),
                                            "configuration_set": cfg.configuration_set})
    logger.info("staff_security_notice_sent", job_id=ctx.job_id, staff_id=staff_id, message_id=message_id)
    return {"staff_id": staff_id, "status": "sent", "message_id": message_id}
