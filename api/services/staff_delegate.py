"""AA-1110 (S326, root ADR 0006a A16) — the narrow add / lock right of the business owner (``staff.add_lock``).

The holder of the business-owner marker (``shared.admin_users.is_business_owner``) who is not a platform owner may, on a
verified Cognito session with the CIS admin role, add staff with ordinary roles, lock or unlock ordinary staff, and lock
an administrator who is not a platform owner. The route policy (:mod:`api.core.staff_authz`) opens five routes to her;
this module holds the limits, which :mod:`api.services.staff_directory` checks inside each write's transaction on the
rows it has locked:

- add: every role asked for is on the allow-list;
- lock: never herself, a platform owner or the break-glass row (``staff_directory._load_target``). An administrator who
  is not a platform owner can be locked (tech lead, 28/12/2026: she stops a leaked account while he is away);
- unlock, sync, send the invitation again: as lock, never an administrator of any app, and every role the account holds
  is on the allow-list. So only a platform owner brings an administrator back.

The allow-list is the setting ``cis.staff.delegate_roles`` (``app:role`` entries), read in the same transaction. Only
:data:`DELEGABLE` entries of it count, so an administrator role or a custom role in the setting changes nothing. No row,
an unreadable value or a database error = an empty list: nothing is handed out (fail closed). Adding a role to the list
needs a second administrator (:func:`widens_right`, used by ``api/services/settings_registry.py``), so she cannot widen
her own right.

The Dev-only E2E business owner (root ADR 0006a A10j, :mod:`api.services.staff_e2e_business_owner`) passes by its
address instead of the marker, under every limit of this module, and is held further to synthetic rows by its own
module.

A platform owner is never limited here: :func:`is_delegate` is False for an owner who also holds the marker.
"""
from __future__ import annotations

import json
from typing import Any, Awaitable, Callable, Iterable, Optional

import structlog

from api.services import staff_e2e_business_owner as e2e_business_owner   # A10j

logger = structlog.get_logger()

DELEGATE_ROLES_KEY = "cis.staff.delegate_roles"

# The administrator role of each app: never handed out, never unlocked through this right.
ADMIN_CODES: frozenset[str] = frozenset({"cis:admin", "booking:admin", "crm:platform_admin"})
# Every role the setting may name. A built-in role added to an app later is refused until it is added here on purpose; a
# custom role is data, so it is never here.
DELEGABLE: tuple[str, ...] = (
    "cis:content_lead", "cis:content", "cis:tenant_qa", "cis:customer_success", "cis:support", "cis:finance",
    "cis:ai_ops", "booking:sales", "booking:contracting", "booking:finance", "crm:ops", "crm:support",
)

LOCK = "lock"
UNLOCK, SYNC, INVITE = "unlock", "sync", "invite"

SCOPE_CODE = "add_lock_scope"
NOT_ALLOWED = "Only a platform owner or the business owner can add or lock staff accounts"
SELF = "You cannot change your own account"
TARGET_OWNER = "Only a platform owner can change the account of a platform owner"
TARGET_ADMIN = "You can lock an administrator, but only a platform owner can enable, sync or invite one"
TARGET_ROLES = ("This account holds a role outside the ones you may hand out; ask a platform owner to enable, sync or "
                "invite it")
PLUS_ADDRESS = "Use the person's own address, without a plus sign"
ROLES_REFUSED = "You cannot hand out this role: {roles}. Ask a platform owner to add this person"

# The stored value in force, else the seeded default. No definition row (the seed is not applied) = no row = nothing.
SQL_DELEGATE_ROLES = """
    SELECT coalesce((SELECT v.value FROM shared.setting_value v
                      WHERE v.key = d.key AND v.tenant_id IS NULL AND v.status = 'approved'
                        AND v.effective_from <= now()
                      ORDER BY v.effective_from DESC, v.version DESC LIMIT 1), d.default_value)::text AS value_text
      FROM shared.setting_definition d WHERE d.key = $1
"""
# Approved values that start later.
SQL_SCHEDULED_ROLES = """
    SELECT value::text AS value_text FROM shared.setting_value
     WHERE key = $1 AND tenant_id IS NULL AND status = 'approved' AND effective_from > now()
"""


def _refused(detail: str, reason: str, actor_id: Any, staff_id: Any = None) -> Exception:
    from api.services.staff_directory import StaffDirectoryError   # noqa: PLC0415 - staff_directory imports this module

    logger.warning("staff_directory_refused", reason=reason, right="staff.add_lock", actor_id=actor_id,
                   staff_id=staff_id)
    return StaffDirectoryError(403, detail, SCOPE_CODE)


def role_codes(role: Optional[str], booking_role: Optional[str], crm_roles: Iterable[str]) -> list[str]:
    """The roles of one account as ``app:role`` codes (a custom role keeps its own code)."""
    return ([f"cis:{role}"] + ([f"booking:{booking_role}"] if booking_role is not None else [])
            + [f"crm:{r}" for r in crm_roles])


def may_act(actor: Any) -> bool:
    """The re-read actor row holds the right: active, the built-in CIS admin role, and the marker or (Dev only, checked
    by the directory writer right after this) the address of the E2E business owner."""
    return bool(actor is not None and actor["is_active"] and actor["role"] == "admin"
                and actor.get("custom_role") is None
                and (actor.get("is_business_owner") or e2e_business_owner.is_actor(actor)))


def is_delegate(actor: Any) -> bool:
    """The actor writes through this right only: the business owner without the owner flag."""
    return not actor["is_owner"]


def delegable(value: Any) -> frozenset[str]:
    """The entries of a stored value that count: a list, and only :data:`DELEGABLE` codes of it."""
    if not isinstance(value, list):
        return frozenset()
    return frozenset(v for v in value if isinstance(v, str) and v in DELEGABLE)


async def delegate_roles(conn: Any) -> frozenset[str]:
    """The allow-list in force, read through ``conn`` (the write's transaction). Empty when it cannot be read."""
    try:
        async with conn.transaction():   # a savepoint: a failed read never breaks the caller's transaction
            row = await conn.fetchrow(SQL_DELEGATE_ROLES, DELEGATE_ROLES_KEY)
        return delegable(json.loads(row["value_text"])) if row is not None else frozenset()
    except Exception as exc:  # noqa: BLE001 - fail closed
        logger.warning("staff_delegate_roles_read_failed", error=type(exc).__name__)
        return frozenset()


async def check_new_account(conn: Any, actor: Any, email: str, codes: list[str]) -> None:
    """403 when an added account would hold a role the actor may not hand out, or uses a plus address (``name+2@``
    reaches the mailbox of ``name@``, so one person would hold two accounts). No-op for a platform owner."""
    if not is_delegate(actor):
        return
    if "+" in email:
        raise _refused(PLUS_ADDRESS, "plus_address", actor["id"])
    allowed = await delegate_roles(conn)
    refused = [c for c in codes if c not in allowed]
    if refused:
        raise _refused(ROLES_REFUSED.format(roles=", ".join(refused)), "role_not_delegable", actor["id"])


async def check_target(conn: Any, actor: Any, target: Any, codes: list[str], action: str) -> None:
    """403 when the actor may not ``action`` this account (``codes``: every role it holds). No-op for a platform
    owner. The break-glass row is refused for everybody before this (``staff_directory._load_target``)."""
    if not is_delegate(actor):
        return
    if target["id"] == actor["id"]:
        raise _refused(SELF, "self", actor["id"], target["id"])
    if target["is_owner"]:
        raise _refused(TARGET_OWNER, "target_owner", actor["id"], target["id"])
    if action != LOCK and (target["role"] == "admin" or ADMIN_CODES.intersection(codes)):
        raise _refused(TARGET_ADMIN, "target_admin", actor["id"], target["id"])
    if action != LOCK and not set(codes) <= await delegate_roles(conn):
        raise _refused(TARGET_ROLES, "target_roles", actor["id"], target["id"])


def widens(before: Any, after: Any) -> bool:
    """Does ``after`` hand out a role ``before`` does not? (the settings registry: such a change needs a second
    administrator)."""
    return bool(delegable(after) - delegable(before))


async def widens_right(conn: Any, definition: Any, value: Any, value_in_force: Callable[..., Awaitable[Any]],
                       unknown: Any) -> bool:
    """Does this proposed setting value add a role to the ones the business owner may hand out? She is an administrator,
    so she may propose it: then a second administrator approves it, whatever cis.settings.two_person_approval says;
    removing a role stays a recorded self-approval. Compared with the value in force and with every approved later one
    (an earlier wide value must not come back over a scheduled narrower one). ``unknown`` marks a value the caller could
    not read: unreadable = widens (fail closed)."""
    if definition.key != DELEGATE_ROLES_KEY:
        return False
    before = unknown if value is unknown else await value_in_force(conn, definition)
    if before is unknown or widens(before, value):
        return True
    try:
        async with conn.transaction():
            scheduled = await conn.fetch(SQL_SCHEDULED_ROLES, DELEGATE_ROLES_KEY)
        return any(widens(json.loads(r["value_text"]), value) for r in scheduled)
    except Exception as exc:  # noqa: BLE001 - fail closed
        logger.warning("staff_delegate_scheduled_read_failed", error=type(exc).__name__)
        return True


def roles_by_app(codes: Iterable[str]) -> dict[str, list[str]]:
    """The allow-list for the Staff page: ``{"cis": [...], "booking": [...], "crm": [...]}`` in display order."""
    held = set(codes)
    out: dict[str, list[str]] = {"cis": [], "booking": [], "crm": []}
    for code in DELEGABLE:
        if code in held:
            app, _, role = code.partition(":")
            out[app].append(role)
    return out
