"""AA-1110 (S326, root ADR 0006a A10j) — the extra limits of the Dev-only E2E business owner.

``e2e-business-owner@e2e-mail.lumiguides.it.com`` (api/core/e2e_staff.py) exercises the business owner's add / lock
right (``staff.add_lock``, root ADR 0006a A16) live. It does not hold the business-owner marker: that stays with the one
real person, and AA-Booking reads it. :func:`api.services.staff_delegate.may_act` accepts this address instead, so
every limit of the real right applies to it (the allow-list setting, never an owner, never an administrator back ...).

This module only ever refuses more, so that the test account can never add, lock or unlock a real person. The directory
writer calls it inside the write's transaction, on the actor and target rows read there, before any write, Cognito call
or audit row. Every refusal is 403 ``e2e_business_owner_scope``:

- target (:func:`check_target`): another Dev-only read-only E2E account, or a synthetic row
  (:func:`api.core.e2e_staff.is_synthetic_staff`: a SYNTHETIC display name AND a ``synthetic-…@adventure.asia``
  address); never itself, the E2E owner, a platform owner or the holder of the marker; never the invitation;
- add (:func:`check_new_account`): a synthetic account, without an invitation;
- actor (:func:`check_actor`): only where ``ENVIRONMENT`` is exactly ``dev`` (403 ``e2e_not_allowed_here``), and never
  with the owner flag or the marker on its row.

The limits are fixed in code on purpose, like those of the other E2E identities. Every function is a no-op for every
other actor. Removed with the A10 family (root ADR 0006a A10j).
"""
from __future__ import annotations

from typing import Any

import structlog

from api.core import e2e_staff

logger = structlog.get_logger()

INVITE = "invite"   # staff_delegate.INVITE (that module imports this one)
REFUSED_TARGET = "The E2E business owner account may only change synthetic staff and the other E2E test accounts"
REFUSED_ADD = ("The E2E business owner account may only add synthetic staff: a display name that starts with "
               "SYNTHETIC, a synthetic-…@adventure.asia address and no invitation")
REFUSED_INVITE = "The E2E business owner account may not send an invitation"
REFUSED_SHAPE = "The E2E business owner account may hold neither the owner flag nor the business-owner marker"

# The accounts it may act on by address: the read-only Dev-only E2E accounts (so never the E2E owner), not itself.
TARGET_ADDRESSES: frozenset[str] = (
    frozenset(e2e_staff.DEV_ONLY_E2E_STAFF_ROLES) - {e2e_staff.E2E_BUSINESS_OWNER_TEST_STAFF_EMAIL})


def is_actor(actor: Any) -> bool:
    """The actor row (``staff_directory.SQL_ACTOR``) is the E2E business owner, by its address (a look-alike cannot be
    stored: the CIS admin_users_email_chk)."""
    email = actor.get("email") if actor is not None and hasattr(actor, "get") else None
    return e2e_staff.is_e2e_business_owner_like(email)


def _refuse(detail: str, reason: str, actor: Any, target: Any = None) -> None:
    from api.services.staff_directory import StaffDirectoryError   # noqa: PLC0415 - circular

    logger.warning("staff_directory_refused", reason=reason, right="staff.add_lock", actor_id=actor["id"],
                   staff_id=target["id"] if target is not None else None)
    raise StaffDirectoryError(403, detail, e2e_staff.E2E_BUSINESS_OWNER_SCOPE)


def check_actor(actor: Any) -> None:
    """403 when the actor is the E2E business owner outside Dev, or its row holds the owner flag or the marker."""
    if not is_actor(actor):
        return
    from api.services.staff_directory import require_dev_only_e2e_environment   # noqa: PLC0415 - circular

    require_dev_only_e2e_environment(actor["email"])
    if actor["is_owner"] or actor.get("is_business_owner"):
        _refuse(REFUSED_SHAPE, "e2e_business_owner_shape", actor)


def check_new_account(actor: Any, email: str, display_name: str, send_invite: bool) -> None:
    """403 unless the E2E business owner adds a synthetic account without an invitation."""
    if is_actor(actor) and (send_invite or not e2e_staff.is_synthetic_staff(email, display_name)):
        _refuse(REFUSED_ADD, "e2e_add_not_synthetic", actor)


def check_target(actor: Any, target: Any, action: str) -> None:
    """403 unless the E2E business owner acts on a synthetic row or another read-only E2E account (``target``: the
    locked row)."""
    if not is_actor(actor):
        return
    if action == INVITE:
        _refuse(REFUSED_INVITE, "e2e_invite", actor, target)
    if (target["id"] == actor["id"] or target["is_owner"] or target.get("is_business_owner")
            or not (target["email"] in TARGET_ADDRESSES
                    or e2e_staff.is_synthetic_staff(target["email"], target["display_name"]))):
        _refuse(REFUSED_TARGET, "e2e_target_not_synthetic", actor, target)
