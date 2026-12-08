"""The staff bell's visibility rule on ``shared.notifications``: which rows a caller sees, counts and clears.

One rule for every reader of the bell (AA-1368 fix round 3): the four bell routes (api/routers/admin.py
``_bell_scope``: list, count, mark read, mark all read) and Today's "Unread alerts" row
(api/services/open_items.py ``unread_alerts``) both call :func:`bell_visibility_sql`, so the two numbers never drift
and a review reminder never counts for anyone but its reviewer. It lives here (not in the router) so a service can use
it without importing a router.

AA-882 (GĐ3 review). shared.notifications is one global list with one is_read flag (no per-user read state yet), and
it carries admin-only alerts: platform.* events (DFS balance, Jev credit, rerun waves, retention), spend budget alerts,
tenant CTA review claims, master lifecycle. A role without ops.read (content) sees, counts and clears only the rows
targeted at a content role and never a platform.* / spend alert, so one click on "Mark all read" can not hide an
admin's alert. Admin (and a machine caller, which holds the secret) sees every row. Longer term: per-user read state
(a notification_reads table), so one user's click never clears another user's bell.
"""
from __future__ import annotations

from typing import Optional

from api.core.staff_authz import CONTENT_READ, OPS_READ, ROLE_PERMS, has_perm
from api.core.tenant_scope import AA_INTERNAL_TENANT, scope_for_role, tenant_scope_sql

# 'reviewer' stays in the array for rows written before CIS 363 merged that role into content (no writer targets it).
_NOTIF_CONTENT_SCOPE = (
    "(target_roles && ARRAY['content','reviewer']::text[]"
    " AND event_type NOT LIKE 'platform.%'"
    " AND event_type <> 'spend_budget_alert')"
)


# AA-986 L3: rows written only for tenants (tour.discontinued / tour.reinstated, target_roles {tenant}) belong to
# the tenant's bell (GET /v1/notifications); the staff bell never shows, counts or clears them, so a staff "Mark all
# read" cannot mark a tenant's warning read. Staff see the same change through the staff event (tour.source.* /
# tour.master.*) and the lifecycle preview / record.
_NOTIF_STAFF_ROWS = "NOT (target_roles <@ ARRAY['tenant']::text[])"


# AA-1035 R2 slice 2: the bell of a role that reads neither ops nor content (customer_success, support, finance): only
# the rows targeted at that role by name, never a platform.* or spend alert. No writer targets them yet, so their bell
# is empty until one does; it no longer answers 403.
# S268 fix round 2: and only the tenants the member's scope reaches (api/core/tenant_scope.py, the rule of
# require_tenant_scope: customer_success its book, support its book and the pool, finance every tenant). A row of the
# AA internal tenant (the platform rows: shared.notifications.tenant_id is NOT NULL) stays role-targeted only.
_NOTIF_ROLE_SCOPE = (
    "(target_roles && ARRAY['{role}']::text[]"
    " AND event_type NOT LIKE 'platform.%'"
    " AND event_type <> 'spend_budget_alert'"
    " AND (notifications.tenant_id IS NULL OR notifications.tenant_id = '{internal}'::uuid OR {tenants}))"
)


def notification_scope(x_admin_role: Optional[str], staff_id: Optional[str] = None) -> str:
    """SQL predicate on shared.notifications for the caller's role (a constant, never user input: a role is put into
    the SQL only when it is one of the ROLE_PERMS keys, which are fixed lower-case identifiers; ``staff_id``, the
    caller's admin_users.id for the desk roles' tenant scope, only re-validated as a UUID by tenant_scope_sql)."""
    if x_admin_role is None or has_perm(x_admin_role, OPS_READ):
        return _NOTIF_STAFF_ROWS
    if has_perm(x_admin_role, CONTENT_READ):
        return _NOTIF_CONTENT_SCOPE
    if x_admin_role in ROLE_PERMS and x_admin_role.replace("_", "").isalpha() and x_admin_role.islower():
        tenants = tenant_scope_sql(scope_for_role(x_admin_role), staff_id, "notifications.tenant_id")
        return _NOTIF_ROLE_SCOPE.format(role=x_admin_role, internal=AA_INTERNAL_TENANT, tenants=tenants)
    return "FALSE"


def bell_visibility_sql(x_admin_role: Optional[str], staff_id: Optional[str]) -> str:
    """The whole bell predicate for one caller: the reviewer clause (AA-1368: a review reminder shows only to the
    reviewer it names, ``services.quality.review_assignment.bell_audience_sql``) AND the role scope
    (:func:`notification_scope`; the staff id reaches only a desk role's tenant scope). Every bell reader calls this."""
    from services.quality.review_assignment import bell_audience_sql

    return f"{bell_audience_sql(staff_id)} AND {notification_scope(x_admin_role, staff_id)}"


__all__ = ["bell_visibility_sql", "notification_scope"]
