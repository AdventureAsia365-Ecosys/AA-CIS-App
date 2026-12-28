"""The staff roles of each app, their WORKFORCE groups, and the steps that make a user's groups match the directory.

Split from :mod:`api.services.staff_directory` (AA-1110), which re-exports the names and runs the steps. ``cognito`` is
its ``CognitoDirectory``.
"""
from __future__ import annotations

from types import MappingProxyType
from typing import Any, Callable, Optional

from api.core import staff_roles
from api.services import staff_custom_roles as scr
from api.services.staff_presets import RETIRED_BOOKING_ROLES

# shared.admin_role minus 'viewer' (AA-878, migration 249: never assigned from here) and minus 'reviewer' (AA-1035 R2:
# CIS 363 merged it into content, CIS 375 removed the alias and forbids it; root ADR 0019 d3). Group cis-<role>.
CIS_ROLES: tuple[str, ...] = (
    "admin", "content_lead", "content", "tenant_qa", "customer_success", "support", "finance", "ai_ops",
)
# AA-1035: WORKFORCE groups of a retired role. No role reads them; Sync and the create-over-an-existing-user path still
# remove them (a leftover membership is drift), and a group the pool no longer has counts as removed
# (CognitoDirectory.remove_from_group). cis-reviewer goes from the pool after the alias removal (AA-CIS-Infra).
RETIRED_CIS_GROUPS: tuple[str, ...] = ("cis-reviewer",)
# staff_app_grant_role_chk (CIS 363 added finance: Booking reads it from the group booking-finance, root ADR 0019 d9).
# AA-1150 (lean staff roles step 1, S285 T13): content_creator is no longer assignable (the CHECK still allows it until
# no grant holds it); "contracting" is shown as "Product & operations".
BOOKING_ROLES: tuple[str, ...] = ("admin", "sales", "contracting", "finance")
# AA-1031 (migration 330, staff_crm_grant_role_chk): the AA-Partner staff roles, a SET per person, and their WORKFORCE
# groups (root ADR 0006b decision 6). Spelled out: the group names carry a hyphen the role codes do not.
CRM_ROLE_GROUPS = MappingProxyType({
    "platform_admin": "crm-platform-admin",   # Agency admin: L1 platform console writes (/crm/ops/v1)
    "ops": "crm-ops",                         # Operations (/crm/staff/v1)
    "support": "crm-support",                 # Support (/crm/staff/v1; also needs an owner grant in the CRM)
})
CRM_ROLES: tuple[str, ...] = tuple(CRM_ROLE_GROUPS)


def cis_group(role: str) -> str:   # AA-1155: a custom role code -> cis-custom
    return staff_roles.CIS_CUSTOM_GROUP if staff_roles.is_custom_code(role) else f"cis-{role}"


def booking_group(role: str) -> str:   # AA-1155: a custom role code -> booking-custom
    return staff_roles.BOOKING_CUSTOM_GROUP if staff_roles.is_custom_code(role) else f"booking-{role}"


def crm_group(role: str) -> str:
    return CRM_ROLE_GROUPS[role]


CIS_GROUPS: tuple[str, ...] = tuple(cis_group(r) for r in CIS_ROLES) + scr.CIS_EXTRA + RETIRED_CIS_GROUPS
# AA-1150: the retired Booking groups (booking-content_creator) are in the list Sync and create-over-an-existing-user
# remove, after the assignable ones.
RETIRED_BOOKING_GROUPS: tuple[str, ...] = tuple(booking_group(r) for r in RETIRED_BOOKING_ROLES)
BOOKING_GROUPS: tuple[str, ...] = tuple(booking_group(r) for r in BOOKING_ROLES) + scr.BK_EXTRA + RETIRED_BOOKING_GROUPS
CRM_GROUPS: tuple[str, ...] = tuple(crm_group(r) for r in CRM_ROLES)

Step = tuple[str, Callable[[], Any]]


def add_group_steps(cognito: Any, email: str, groups: list[str]) -> list[Step]:
    return [(f"add_group:{g}", (lambda g=g: cognito.add_to_group(email, g))) for g in groups]


def wanted_groups(role: str, booking_role: Optional[str], crm_roles: tuple[str, ...]) -> list[str]:
    return ([cis_group(role)] + ([booking_group(booking_role)] if booking_role is not None else [])
            + [crm_group(r) for r in crm_roles])


def remove_other_groups_steps(cognito: Any, email: str, wanted: list[str],
                               include_crm: bool = True) -> list[Step]:
    """Remove every staff group not in ``wanted``. ``include_crm=False`` (migration 330 not applied: the directory
    cannot see CRM roles) leaves the CRM groups alone."""
    groups = CIS_GROUPS + BOOKING_GROUPS + (CRM_GROUPS if include_crm else ())
    return [(f"remove_group:{g}", (lambda g=g: cognito.remove_from_group(email, g)))
            for g in groups if g not in wanted]


def existing_user_steps(cognito: Any, email: str, wanted: list[str],
                         include_crm: bool = True, enable_last: bool = False) -> list[Step]:
    """Enable the user and drop every staff group the row does not grant. ``enable_last`` (AA-1110, a write of the
    business owner): the user is disabled, then the groups go, then the enable. The pool user may still be enabled when
    the row is locked (a disable that never finished), so a failed removal must end in a disabled user, never in one who
    still holds a leftover administrator group."""
    enable: list[Step] = [("enable_user", lambda: cognito.enable(email))]
    remove = remove_other_groups_steps(cognito, email, wanted, include_crm=include_crm)
    if enable_last:
        return [("disable_user", lambda: cognito.disable(email)), *remove, *enable]
    return enable + remove


def found_user_steps(cognito: Any, email: str, wanted: list[str], include_crm: bool, enable_last: bool) -> list[Step]:
    """:func:`existing_user_steps` for an address the pool already knew when its row was added. On a write of the
    business owner (``enable_last``) the user is disabled now, before any later step can fail."""
    if enable_last:
        cognito.disable(email)
    return existing_user_steps(cognito, email, wanted, include_crm=include_crm, enable_last=enable_last)
