#!/usr/bin/env python3
"""AA-1393 — read-only live check: which people-role preset each active staff account holds (counts only).

Runs inside the CIS api container (S3-mediated ECS exec, root runbook docs/ops/runbooks/ecs-exec-s3-mediated.md) with
the container's ``DATABASE_URL`` (role ``cis_app``, SSL required). It reads ``shared.admin_users``,
``shared.staff_app_grant``, ``shared.staff_crm_grant`` and ``shared.staff_role_preset`` (CIS 465 / 531) and prints
JSON with COUNTS ONLY: never a name, an e-mail, a username or an id. E2E test identities (``@e2e-mail.``) are left
out of the people counts and counted on their own line.

An account "holds" a preset when its roles are exactly what applying the preset leaves (:func:`holds`): the CIS role
(a custom code counts as itself), the Booking grant (set: that role; clear: none, a retired role counting as none;
keep: any) and the CRM roles
(replace: exactly those; add: at least those; keep: any). An additive preset also matches a role in its keep lists.
One account may match several presets (the Administrator and Business owner presets overlap); ``no_preset`` counts the
accounts that match none.

It also counts the administrators by last sign-in (the "third admin account" of AA-1393) so the tech lead can decide
to lock one: ``admins_signed_in_30d`` / ``admins_idle_30d`` / ``admins_never_signed_in``. Nothing is written.

    python3 staff_preset_check.py            # prints one JSON object
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable, Optional

E2E_MARK = "@e2e-mail."
# A Booking grant that holds a retired role counts as no grant, as api/services/staff_presets.py treats it (the script
# runs standalone from /tmp in the container, so it keeps its own copy; a unit test keeps the two equal).
RETIRED_BOOKING_ROLES: tuple[str, ...] = ("content_creator",)
IDLE_DAYS = 30   # technical-constant: the report's idle bucket of this one-off check, not a product threshold

ACCOUNTS_SQL = """
    SELECT u.id, u.role::text AS role, u.custom_role, u.is_owner, u.is_business_owner, u.last_login_at,
           (coalesce(lower(u.email), '') LIKE '%@e2e-mail.%') AS e2e,
           g.role AS booking_role,
           coalesce((SELECT array_agg(c.role ORDER BY c.role) FROM shared.staff_crm_grant c
                      WHERE c.admin_user_id = u.id), '{}') AS crm_roles
      FROM shared.admin_users u
      LEFT JOIN shared.staff_app_grant g ON g.admin_user_id = u.id AND g.app = 'booking'
     WHERE u.is_active
"""
PRESETS_SQL = """
    SELECT code, cis_role, booking_mode, booking_role, crm_mode, crm_roles, additive_only, cis_keep_roles,
           booking_keep_roles
      FROM shared.staff_role_preset
     WHERE NOT archived
     ORDER BY sort_order, code
"""


def cis_role_of(account: dict) -> str:
    """The CIS role an account holds: its custom code when it has one, else the built-in role."""
    return account.get("custom_role") or account.get("role") or ""


def _cis_ok(preset: dict, account: dict) -> bool:
    want = preset.get("cis_role")
    if want is None:
        return True
    held = cis_role_of(account)
    return held == want or (bool(preset.get("additive_only")) and held in (preset.get("cis_keep_roles") or ()))


def booking_role_of(account: dict) -> Optional[str]:
    """The Booking role an account holds: None for no grant or a retired role."""
    held = account.get("booking_role")
    return None if held in RETIRED_BOOKING_ROLES else held


def _booking_ok(preset: dict, account: dict) -> bool:
    mode, held = preset.get("booking_mode"), booking_role_of(account)
    if mode == "clear":
        return held is None
    if mode == "set":
        return held == preset.get("booking_role") or (
            bool(preset.get("additive_only")) and held in (preset.get("booking_keep_roles") or ()))
    return True


def _crm_ok(preset: dict, account: dict) -> bool:
    mode, want, held = preset.get("crm_mode"), set(preset.get("crm_roles") or ()), set(account.get("crm_roles") or ())
    if mode == "replace":
        return held == want
    if mode == "add":
        return want <= held
    return True


def holds(preset: dict, account: dict) -> bool:
    """Does ``account`` hold exactly what applying ``preset`` leaves? Pure."""
    return _cis_ok(preset, account) and _booking_ok(preset, account) and _crm_ok(preset, account)


def summarize(presets: Iterable[dict], accounts: Iterable[dict], now: Optional[datetime] = None) -> dict[str, Any]:
    """Counts only. ``accounts`` are active rows; E2E identities are counted apart and never matched."""
    now = now or datetime.now(timezone.utc)
    presets = list(presets)
    people = [a for a in accounts if not a.get("e2e")]
    e2e = sum(1 for a in accounts if a.get("e2e"))
    per_preset = {p["code"]: sum(1 for a in people if holds(p, a)) for p in presets}
    no_preset = sum(1 for a in people if not any(holds(p, a) for p in presets))
    admins = [a for a in people if a.get("role") == "admin" and not a.get("custom_role")]
    idle_before = now - timedelta(days=IDLE_DAYS)
    return {
        "active_people": len(people),
        "e2e_identities": e2e,
        "presets": per_preset,
        "no_preset": no_preset,
        "owners": sum(1 for a in people if a.get("is_owner")),
        "business_owner_marked": sum(1 for a in people if a.get("is_business_owner")),
        "admins": len(admins),
        "admins_signed_in_30d": sum(1 for a in admins if a.get("last_login_at") and a["last_login_at"] >= idle_before),
        "admins_idle_30d": sum(1 for a in admins if a.get("last_login_at") and a["last_login_at"] < idle_before),
        "admins_never_signed_in": sum(1 for a in admins if not a.get("last_login_at")),
        "never_signed_in": sum(1 for a in people if not a.get("last_login_at")),
    }


async def _main() -> int:
    import asyncpg   # noqa: PLC0415 — present in the api container; the pure functions above need no driver

    dsn = os.environ.get("DATABASE_URL")
    if not dsn:
        print(json.dumps({"error": "DATABASE_URL is not set"}))
        return 2
    conn = await asyncpg.connect(dsn, ssl="require")
    try:
        async with conn.transaction(readonly=True):
            presets = [dict(r) for r in await conn.fetch(PRESETS_SQL)]
            accounts = [dict(r) for r in await conn.fetch(ACCOUNTS_SQL)]
    finally:
        await conn.close()
    print(json.dumps(summarize(presets, accounts), indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(_main()))
