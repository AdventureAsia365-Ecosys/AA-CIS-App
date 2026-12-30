"""AA-1431 — which tabs of the CIS admin each standard role sees (owner meeting 17/12/2026: standard roles only, a
role sees only the tabs its work needs, administrators see every tab and set the list; CIS migration of this issue).

Setting ``cis.platform.role_tabs`` (Platform › Settings, area platform, value type json, single approval), edited on
Platform › Roles & permissions (``PUT /admin/platform/role-tabs``, api/routers/admin_role_tabs.py):

    {"content": ["upload", "review", ...], "support": ["tenants", ...], ...}

- **A tab** is one entry of the admin navigation (frontend/lib/adminIa.ts; frontend/lib/roleTabs.ts derives the ids,
  tests/unit/test_aa1431_role_tabs.py keeps :data:`TABS` equal to them): a CIS page's href without ``/admin/``
  (``review``, ``places/cards``, ``platform/staff``), a Booking page of the Trade group ``booking`` + its path. Today,
  the person's own Security page and the pages outside the navigation (Notifications, the not-allowed page) are not
  tabs: every signed-in person keeps them.
- **Admin sees every tab** and is never in the value (:func:`tabs_for` answers ``None`` = no narrowing), so an
  administrator can never hide a page from himself. A custom role (being archived, AA-1431) or a role the value does
  not list follows its capabilities only (``None``).
- **The business owner's shorter menu** (AA-1110, tech lead 28/12/2026): her CIS role is ``admin``, so the list above
  never narrows her. The setting ``cis.platform.business_owner_hidden_tabs`` names the technical tabs her menu leaves
  out (:func:`hidden_for_business_owner`); it is applied to the holder of the business-owner marker only
  (:func:`has_owner_menu`), never to a platform owner or another administrator, who see every tab. It hides pages; it
  takes no capability away.
- **The value only narrows**: the capabilities (api/core/staff_authz.ROLE_PERMS) still decide what a role may do and
  which pages open; a listed tab the capabilities do not open stays hidden. The API routes keep their capability
  checks; the tabs decide the menu, the ⌘K palette and the page gate of the admin app.
- :func:`matrix` never raises: an unreadable setting serves the compiled default (the migration's seed, never "every
  tab", so a fault does not widen what a role sees); unknown roles and tab ids are dropped.
- :func:`value_problem` is the shape check the settings API runs on a proposal and on approval (registered in
  api/services/settings_registry.shape_problem).
"""
from __future__ import annotations

from typing import Any, Optional

import structlog

from shared import settings

logger = structlog.get_logger()

KEY = "cis.platform.role_tabs"
OWNER_HIDDEN_KEY = "cis.platform.business_owner_hidden_tabs"

# The tabs of the CIS admin, in navigation order (frontend/lib/roleTabs.ts TAB_IDS).
TABS: tuple[str, ...] = (
    "overview", "reports", "data-coverage",
    "tenants", "tenants/assignments", "tenants/agencies", "tenants/data-erasure", "tenants/plans",
    "upload", "upload/reconcile", "content-workspace", "s1-rewrite", "review", "master-content", "atom-curation",
    "places", "places/cards", "photos", "facts", "reference-prices", "supply-content", "aa-content",
    "seo-intelligence", "settings",
    "tenant-qa/quality", "tenant-qa/review-log", "tenant-qa/slate", "tenant-qa/compliance",
    "ai-gateway", "spend", "usage",
    "lab", "lab/writing-memory", "lab/eval-runs", "decisions",
    "booking", "booking/agency-billing", "booking/pricing/agency-tiers", "booking/b2b-desk",
    "platform/staff", "platform/roles", "platform/audit", "jobs", "platform/alerts", "platform/settings",
    "platform/infra", "platform/delivery", "platform/web-vitals", "platform/compliance", "api-docs", "data-model",
    "docs", "platform/catalogue", "platform/ui-kit",
)
# Tabs whose page is gone (AA-1309: the piece trace is part of the pieces page; AA-1300: App health is a drawer of the
# overview page). A stored value or the seed may still list one: it is accepted and dropped by clean(), so an
# administrator's own list keeps working without a rewrite.
RETIRED_TABS: tuple[str, ...] = ("tenant-qa/trace", "platform/apps")
_TAB_SET = frozenset(TABS + RETIRED_TABS)

# The roles the value may list: every built-in CIS role but admin (staff_authz.ROLE_PERMS).
NARROWED_ROLES: tuple[str, ...] = (
    "content_lead", "content", "tenant_qa", "customer_success", "support", "finance", "ai_ops", "viewer",
)
_ROLE_SET = frozenset(NARROWED_ROLES)
ADMIN_ROLE = "admin"


def value_problem(value: Any) -> Optional[str]:
    """Why ``value`` is not a valid tabs-per-role setting (None when it is). The API answers 422 with this reason."""
    if not isinstance(value, dict):
        return "must be an object: role code -> list of tab ids"
    if ADMIN_ROLE in value:
        return "admin is never listed: an administrator always sees every tab"
    unknown_roles = sorted(set(value) - _ROLE_SET)
    if unknown_roles:
        return f"unknown role(s) {', '.join(unknown_roles)} (allowed: {', '.join(NARROWED_ROLES)})"
    for role, tabs in value.items():
        if not isinstance(tabs, list) or not all(isinstance(t, str) for t in tabs):
            return f"\"{role}\" must be a list of tab ids"
        unknown = sorted(set(tabs) - _TAB_SET)
        if unknown:
            return f"\"{role}\" has unknown tab(s) {', '.join(unknown)}"
        if len(set(tabs)) != len(tabs):
            return f"\"{role}\" lists a tab twice"
    return None


def clean(value: Any) -> dict[str, list[str]]:
    """The known roles with their known tabs, in navigation order (unknown entries dropped)."""
    if not isinstance(value, dict):
        return {}
    out: dict[str, list[str]] = {}
    for role in NARROWED_ROLES:
        tabs = value.get(role)
        if isinstance(tabs, list):
            held = {t for t in tabs if isinstance(t, str)}
            out[role] = [t for t in TABS if t in held]
    return out


def default_matrix() -> dict[str, list[str]]:
    """The compiled default of the setting (the migration's seed)."""
    try:
        return clean(settings.definition(KEY).default_value)
    except Exception:  # noqa: BLE001 — a checkout without the seed: no narrowing known
        return {}


async def matrix() -> dict[str, list[str]]:
    """The tabs per role in force; never raises (an unreadable setting serves the compiled default)."""
    try:
        value = await settings.aget(KEY)
    except Exception as exc:  # noqa: BLE001 — a settings read never fails a sign-in or the admin shell
        logger.warning("role_tabs_unreadable", error=f"{type(exc).__name__}: {exc}"[:200])
        return default_matrix()
    if value_problem(value) is not None:
        logger.warning("role_tabs_bad_value", problem=value_problem(value))
        return default_matrix()
    return clean(value)


def tabs_for(role: Optional[str], tabs_by_role: dict[str, list[str]]) -> Optional[list[str]]:
    """The tabs ``role`` sees, or None when the role is not narrowed (a custom role, an unlisted role, and admin unless
    :func:`session_matrix` gave this session an ``admin`` entry: the business owner)."""
    if not role or role not in tabs_by_role:
        return None
    return list(tabs_by_role[role])


def hidden_problem(value: Any) -> Optional[str]:
    """Why ``value`` is not a valid list of tabs hidden from the business owner (None when it is)."""
    if not isinstance(value, list) or not all(isinstance(t, str) for t in value):
        return "must be a list of tab ids"
    unknown = sorted(set(value) - _TAB_SET)
    if unknown:
        return f"unknown tab(s) {', '.join(unknown)}"
    if len(set(value)) != len(value):
        return "lists a tab twice"
    return None


def has_owner_menu(who: Any) -> bool:
    """Is ``who`` (a verified StaffIdentity or a StaffPrincipal) the business owner with the admin role? A platform
    owner never is, whatever markers the row holds. The E2E business owner (Dev only) gets the same menu."""
    return (getattr(who, "role", None) == ADMIN_ROLE and not getattr(who, "is_owner", False)
            and bool(getattr(who, "is_business_owner", False) or getattr(who, "e2e_add_lock", False)))


async def hidden_for_business_owner() -> list[str]:
    """The hidden tabs in force; never raises (an unreadable or bad value serves the compiled default)."""
    try:
        value = await settings.aget(OWNER_HIDDEN_KEY)
    except Exception as exc:  # noqa: BLE001 — a settings read never fails a sign-in or the admin shell
        logger.warning("owner_hidden_tabs_unreadable", error=f"{type(exc).__name__}: {exc}"[:200])
        value = settings.definition(OWNER_HIDDEN_KEY).default_value
    problem = hidden_problem(value)
    if problem is not None:
        logger.warning("owner_hidden_tabs_bad_value", problem=problem)
        value = settings.definition(OWNER_HIDDEN_KEY).default_value
    return list(value)


async def session_matrix(who: Any) -> dict[str, list[str]]:
    """The tabs per role as this session sees them: :func:`matrix`, plus an ``admin`` entry for the business owner
    (every tab but the hidden ones). No ``admin`` entry = an administrator who sees every tab."""
    tabs_by_role = await matrix()
    if not has_owner_menu(who):
        return tabs_by_role
    hidden = set(await hidden_for_business_owner())
    return {**tabs_by_role, ADMIN_ROLE: [t for t in TABS if t not in hidden]}
