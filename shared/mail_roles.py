"""shared.mail_roles — which company mailbox answers each kind of CIS system e-mail (AA-1384, business owner decision
D16 of the owner meeting of 04/12/2026; CIS 529).

Setting ``cis.platform.mail_role_mailboxes`` (Platform › Settings, area platform, value type json):

    {"technical": "admin@adventure.asia", "agency": "sales@adventure.asia", "supplier": "info@adventure.asia",
     "copy_roles": ["agency", "supplier"]}

- **Roles.** :data:`TECHNICAL` (alerts, reports, staff sign-in and security e-mail), :data:`AGENCY` (e-mail to
  agencies), :data:`SUPPLIER` (e-mail to suppliers and DMCs). Each CIS send names its role (:data:`KIND_ROLES` is
  the table the tests and the docs read); AA-Booking reads the same value through
  ``catalog.v_mail_role_mailboxes_v1`` (CIS 530).
- **Reply-To.** Every message goes out From the verified sender of the SES domain identity (``SES_FROM_ADDRESS``; the
  task role may send as that address only) with Reply-To its role's mailbox, so a reply reaches a watched mailbox. The
  role mailboxes live on the company domain, which is not an SES identity: they are never the From.
- **Internal copy.** The roles of ``copy_roles`` also get a blind copy (Bcc) of every message of the role, so the team
  keeps what was sent. Only in prod (``ENVIRONMENT`` = ``prod``): outside prod the recipients are test or staff
  addresses and a copy would put test mail into a business mailbox. Never a copy of a message already addressed to the
  role mailbox.
- **A role mailbox is never a sign-in** (D16 scope 4): staff keep their own named accounts
  (:func:`is_role_mailbox` lets the staff directory refuse one).

:func:`value_problem` is the shape check the settings API runs on a proposal and on approval (the generic json check
accepts any object). :func:`mailboxes` never raises: a stored value that breaks the shape, or a role whose address is
not a single e-mail address, serves the definition's default for that part (the compiled default of CIS 529, never a
literal here), and logs a warning.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, replace
from typing import Any, Optional, TypeVar

import structlog

logger = structlog.get_logger()

KEY = "cis.platform.mail_role_mailboxes"
TECHNICAL = "technical"
AGENCY = "agency"
SUPPLIER = "supplier"
ROLES = (TECHNICAL, AGENCY, SUPPLIER)
COPY_ROLES = "copy_roles"
_FIELDS = frozenset(ROLES + (COPY_ROLES,))
PROD = "prod"

# The CIS mail kinds and their role (docs: docs/context/cost-and-jobs.md "Role mailboxes"; test_aa1384_mail_roles).
KIND_ROLES = {
    "ops_alert_email": TECHNICAL,           # services/jobs/ops_alert_email_job.py
    "report_email": TECHNICAL,              # services/jobs/report_ops_jobs.py
    "staff_invite_email": TECHNICAL,        # services/jobs/staff_invite_email_job.py
    "staff_security_notice_email": TECHNICAL,  # services/jobs/staff_security_notice_email_job.py
    "tour_notice_email": AGENCY,            # services/jobs/tour_retirement_jobs.py (retired / restored tour notice)
}

# security-invariant: one plain address (no display name, no list, no header injection)
_ADDRESS_RE = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
                         r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$")
ADDRESS_MAX_CHARS = 254  # technical-constant: RFC 5321 path length, a validator bound


def address_problem(value: Any) -> Optional[str]:
    """Why ``value`` is not one plain e-mail address (None when it is)."""
    if not isinstance(value, str) or not value.strip():
        return "must be one e-mail address"
    text = value.strip()
    if len(text) > ADDRESS_MAX_CHARS or not _ADDRESS_RE.match(text):
        return f"{text!r} is not one plain e-mail address (no name, no list)"
    return None


def value_problem(value: Any) -> Optional[str]:
    """Why ``value`` is not a valid role mailboxes setting (None when it is). The API answers 422 with this reason."""
    if not isinstance(value, dict):
        return "must be an object with technical, agency, supplier and copy_roles"
    unknown = sorted(set(value) - _FIELDS)
    if unknown:
        return f"unknown field(s) {', '.join(unknown)} (allowed: {', '.join(sorted(_FIELDS))})"
    for role in ROLES:
        if role not in value:
            return f"\"{role}\" is required: every role needs its mailbox"
        problem = address_problem(value[role])
        if problem:
            return f"\"{role}\" {problem}"
    copies = value.get(COPY_ROLES, [])
    if not isinstance(copies, list) or any(c not in ROLES for c in copies):
        return f"\"copy_roles\" must be a list of roles ({', '.join(ROLES)})"
    return None


@dataclass(frozen=True)
class Mailboxes:
    technical: str
    agency: str
    supplier: str
    copy_roles: frozenset

    def address(self, role: str) -> str:
        return {TECHNICAL: self.technical, AGENCY: self.agency, SUPPLIER: self.supplier}[role]


def _default() -> dict:
    from shared import settings

    return dict(settings.definition(KEY).default_value)


def parse(value: Any, default: dict) -> Mailboxes:
    """The mailboxes of ``value``; a part that breaks the shape takes the part of ``default`` (logged)."""
    raw = value if isinstance(value, dict) else {}
    if raw is not value:
        logger.warning("mail_roles_value_not_object", key=KEY)
    out: dict[str, Any] = {}
    for role in ROLES:
        candidate = raw.get(role)
        if address_problem(candidate):
            if role in raw:
                logger.warning("mail_roles_bad_address", key=KEY, role=role)
            candidate = default[role]
        out[role] = candidate.strip()
    copies = raw.get(COPY_ROLES, default.get(COPY_ROLES, []))
    if not isinstance(copies, list) or any(c not in ROLES for c in copies):
        logger.warning("mail_roles_bad_copy_roles", key=KEY)
        copies = default.get(COPY_ROLES, [])
    return Mailboxes(copy_roles=frozenset(copies), **out)


def mailboxes() -> Mailboxes:
    """The role mailboxes in force (the last settings snapshot; never raises)."""
    from shared import settings

    default = _default()
    try:
        value = settings.get(KEY)
    except Exception as exc:  # the reader already serves defaults; belt and braces for a mail path
        logger.warning("mail_roles_unreadable", key=KEY, error=type(exc).__name__)
        value = default
    return parse(value, default)


def is_role_mailbox(address: Optional[str]) -> bool:
    """True when ``address`` is one of the role mailboxes in force (case-insensitive)."""
    if not address:
        return False
    boxes = mailboxes()
    return address.strip().lower() in {boxes.address(r).lower() for r in ROLES}


def _environment(environment: Optional[str]) -> str:
    return (environment or os.environ.get("ENVIRONMENT") or "dev").strip().lower()


M = TypeVar("M")


def route(message: M, role: str, *, environment: Optional[str] = None, boxes: Optional[Mailboxes] = None) -> M:
    """``message`` (a ``ses_mailer.Message``) with Reply-To its role's mailbox and, in prod for a copy role, a blind
    copy to it. ``role`` must be one of :data:`ROLES` (a programming error otherwise)."""
    if role not in ROLES:
        raise ValueError(f"unknown mail role {role!r}")
    boxes = boxes or mailboxes()
    address = boxes.address(role)
    to = message.to  # type: ignore[attr-defined]
    recipients = {a.strip().lower() for a in ([to] if isinstance(to, str) else list(to))}
    bcc: tuple[str, ...] = ()
    if (role in boxes.copy_roles and _environment(environment) == PROD
            and address.lower() not in recipients):
        bcc = (address,)
    return replace(message, reply_to=(address,), bcc=bcc)
