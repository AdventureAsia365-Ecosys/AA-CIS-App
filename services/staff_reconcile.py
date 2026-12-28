"""AA-816 (S242 plan step C7) — staff directory reconcile: WORKFORCE pool vs shared.admin_users.

Report only. It reads the WORKFORCE pool with the two calls the CIS task role may make for reading
(ListUsers, ListUsersInGroup; AA-CIS-Infra identity_iam.tf, plan step I3) and the directory
(shared.admin_users + shared.staff_app_grant + shared.staff_crm_grant), and returns what disagrees. It never writes
Cognito or the DB: no Admin* call is made here, and the SQL is SELECTs only.

What it reports (the `result` of a `staff_directory_reconcile` job, services/jobs/staff_reconcile_job.py):

  (a) cognito_without_row      Cognito users that no ACTIVE directory row stands for (except break-glass):
                               no row at all, an inactive row while Cognito still has the user enabled, or a
                               row with the same email that is bound to a DIFFERENT sub (a user re-created in
                               Cognito: sign-in links by email only while cognito_sub is NULL, so that person
                               is locked out until the row is fixed).
  (b) rows_unknown_to_cognito  active rows whose (cognito_iss, cognito_sub) Cognito does not know: the sub is
                               not in the pool, or the issuer is another pool's.
  (c) group_drift              for each active row matched to a Cognito user: the CIS role vs the highest
                               cis-* group (the C3 sign-in rule, staff_identity.role_from_groups), the Booking
                               grant (staff_app_grant app='booking') vs the booking-* groups (AA-1155: a row with
                               admin_users.custom_role must be in cis-custom alone, a Booking custom grant in
                               booking-custom; a built-in cis-* group left beside cis-custom outranks it at sign-in,
                               so it is drift), the CRM roles
                               (staff_crm_grant, AA-1031) vs the crm-* groups (skipped, with a note, while
                               migration 330 is not applied), the email (row
                               matched by sub, emails differ), and an active row whose Cognito user is disabled.
  (d) status_findings          enabled Cognito users matched to an active row (except break-glass) whose
                               UserStatus is not CONFIRMED and not pending: RESET_REQUIRED = an admin forced a
                               password reset, which no staff flow does: a residual-risk signal (plan I3: the
                               task role cannot set passwords, a console admin can); UNCONFIRMED and others.
      pending_first_sign_in    the same users in FORCE_CHANGE_PASSWORD (created, no password: the directory's
                               create flow leaves invitees there and staff sign in with an email code). Listed,
                               NOT counted in drift_total. Users already in (a) are not repeated in (d).
  (e) readiness                cutover readiness (ADR 0006 cutover precondition): active rows missing an
                               email or a cognito_sub, count + usernames. `ready` only when both are empty.
  breakglass                   the break-glass user: present, CONFIRMED, disabled at rest, in cis-admin and
                               booking-admin. Each deviation is an issue.
  known_e2e_exceptions         Dev only (ENVIRONMENT exactly "dev", api/core/e2e_staff.dev_only_e2e_environment):
                               the E2E staff identities root ADR 0006a A10 / A10a / A10b / A10c / A10d / A10e /
                               A10e-2 / A10f / A10g / A10h / A10i / A10j allows, each with its ADR clause,
                               listed apart and NOT counted in drift_total. Only the exact address with one of
                               its exact staff group sets (A10d: alone, or with booking-contracting under
                               A10e-2) (and, for A10 / A10b / A10d / A10f / A10g, its directory row with the
                               expected role, and no group drift; A10a / A10c / A10e / A10e-2 have no row) is
                               listed;
                               an E2E address with any other group set, a missing or wrong row, or on any other
                               environment goes through the categories above like every user (AA-816 S253).

ListUsers cannot tell whether a user has a password (no attribute says so, and AdminGetUser is denied), so
(d) is status based; `notes` in the result says so.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from types import MappingProxyType
from typing import Any, Iterable, Optional

from api.core import e2e_staff, staff_roles
from api.core.identity_config import workforce_issuer
from api.core.staff_identity import GROUP_ROLES, role_from_groups

# ── configuration ────────────────────────────────────────────────────────────────────────────────

# D1 (S242): the break-glass account is the `admin` row, admin@adventure.asia. Code constant with an env
# override, like the issuer / client ids (api/core/identity_config.py), so no task-definition variable.
DEV_BREAKGLASS_EMAIL = "admin@adventure.asia"
ENV_BREAKGLASS_EMAIL = "COGNITO_BREAKGLASS_EMAIL"
# ADR 0006 "Break-glass": the account is in cis-admin and booking-admin.
BREAKGLASS_GROUPS: tuple[str, ...] = ("cis-admin", "booking-admin")

# AA-1155: a CIS custom role holder is in cis-custom (its role is admin_users.custom_role; admin_users.role keeps the
# custom role's based_on) and a Booking custom grant (staff_app_grant.role = a custom code) in booking-custom.
CIS_CUSTOM_GROUP = staff_roles.CIS_CUSTOM_GROUP
BOOKING_CUSTOM_GROUP = staff_roles.BOOKING_CUSTOM_GROUP
CUSTOM_LABEL = "custom"   # what a drift entry shows for a custom group (the group does not say which custom role)
CIS_GROUPS: tuple[str, ...] = tuple(g for g, _ in GROUP_ROLES) + (CIS_CUSTOM_GROUP,)
BOOKING_GROUP_ROLES: tuple[tuple[str, str], ...] = (
    ("booking-admin", "admin"),
    ("booking-sales", "sales"),
    ("booking-contracting", "contracting"),
    ("booking-content_creator", "content_creator"),
    ("booking-finance", "finance"),   # AA-1035 R2 (CIS 363, root ADR 0019 d3 / d9)
)
BOOKING_GROUPS: tuple[str, ...] = tuple(g for g, _ in BOOKING_GROUP_ROLES) + (BOOKING_CUSTOM_GROUP,)
# AA-1031: the AA-Partner staff groups (root ADR 0006b decision 6) and their staff_crm_grant role codes; a person may
# hold several. Same pairs as api/services/staff_directory.CRM_ROLE_GROUPS (a test keeps them equal).
CRM_GROUP_ROLES: tuple[tuple[str, str], ...] = (
    ("crm-platform-admin", "platform_admin"),
    ("crm-ops", "ops"),
    ("crm-support", "support"),
)
CRM_GROUPS: tuple[str, ...] = tuple(g for g, _ in CRM_GROUP_ROLES)
STAFF_GROUPS: tuple[str, ...] = CIS_GROUPS + BOOKING_GROUPS + CRM_GROUPS

PAGE_LIMIT = 60          # ListUsers / ListUsersInGroup maximum page size
MAX_PAGES = 100  # technical-constant: 6 000 users per listing: far above a staff pool; stops a token loop
CONFIRMED = "CONFIRMED"
# Created by an admin and never signed in with a password. The staff create flow (C6) leaves invitees here
# and staff sign in with an email code, so this is the normal state, not drift (review L1): reported apart,
# not counted in drift_total. RESET_REQUIRED, UNCONFIRMED, UNKNOWN, ... stay drift.
PENDING_STATUSES: frozenset[str] = frozenset({"FORCE_CHANGE_PASSWORD"})

ROWS_SQL = """
    SELECT id::text AS id, username, role::text AS role, custom_role, is_active, email, cognito_iss, cognito_sub
      FROM shared.admin_users
     ORDER BY lower(username)
"""
GRANTS_SQL = "SELECT admin_user_id::text AS admin_user_id, app, role FROM shared.staff_app_grant"
# AA-1031 (migration 330): the CRM roles, as grants of app 'crm' (several per person). Read only when the table exists.
CRM_TABLE_SQL = "SELECT to_regclass('shared.staff_crm_grant') IS NOT NULL AS ok"
CRM_GRANTS_SQL = "SELECT admin_user_id::text AS admin_user_id, 'crm' AS app, role FROM shared.staff_crm_grant"
APP_CRM = "crm"

NOTES = (
    "ListUsers does not say whether a user has a password; (d) flags any status other than CONFIRMED.",
    "FORCE_CHANGE_PASSWORD (created, no password set) is listed under pending_first_sign_in and not counted "
    "as drift: staff sign in with an email code, which may leave that status as it is.",
    "Report only: nothing in Cognito or shared.admin_users was changed.",
)
KNOWN_E2E_NOTE = ("Dev: the E2E staff accounts root ADR 0006a allows (A10, A10a, A10b, A10c, A10d, A10e, A10e-2, A10f, "
                  "A10g, A10h, A10i, A10j) "
                  "are listed under known_e2e_exceptions and not counted as drift, only with their exact address and "
                  "staff groups.")
CRM_NOT_COMPARED_NOTE = ("CRM roles were not compared: the directory table for them (CIS migration 330) is not applied "
                         "yet, so the crm-* groups are neither checked nor reported.")


@dataclass(frozen=True)
class KnownE2E:
    """One E2E staff identity root ADR 0006a allows: its exact staff group set and its CIS directory row (the CIS role
    the row must hold, or None when the identity is never in the CIS directory)."""
    clause: str
    reason: str
    groups: frozenset[str]
    directory_role: Optional[str]
    # Other exact group sets the identity may hold (A10e-2: the A10d account with the Pricing team preset).
    other_groups: tuple[frozenset[str], ...] = ()

    def allows(self, groups: set[str]) -> bool:
        """True when ``groups`` is exactly one of the identity's allowed group sets."""
        return groups == set(self.groups) or any(groups == set(g) for g in self.other_groups)


# Read-only, code constant (never configuration), exact addresses: the same allow-list the WORKFORCE pre token trigger
# (AA-CIS-Infra identity_triggers/workforce.py) and CIS migrations 250 / 283 / 378 hold. TEMPORARY with A10 (AA-816).
KNOWN_E2E_STAFF: "MappingProxyType[str, KnownE2E]" = MappingProxyType({
    e2e_staff.E2E_CONTENT_TEST_STAFF_EMAIL: KnownE2E(
        clause="ADR 0006a A10",
        reason="Cognito email-code E2E test account: content only, no Booking access.",
        groups=frozenset({"cis-content"}), directory_role="content"),
    e2e_staff.E2E_BOOKING_TEST_STAFF_EMAIL: KnownE2E(
        clause="ADR 0006a A10a",
        reason="Booking staff admin E2E account (read-only in Booking); never in the CIS staff directory.",
        groups=frozenset({"booking-admin"}), directory_role=None),
    e2e_staff.E2E_CIS_ADMIN_TEST_STAFF_EMAIL: KnownE2E(
        clause="ADR 0006a A10b",
        reason="Dev-only CIS admin E2E account: read-only session, no Booking access.",
        groups=frozenset({"cis-admin"}), directory_role=e2e_staff.E2E_CIS_ADMIN_TEST_STAFF_ROLE),
    # AA-1031: A10c (AA-1019, S262) is in the pool with crm-ops + crm-support only; never in the CIS directory.
    e2e_staff.E2E_CRM_STAFF_TEST_STAFF_EMAIL: KnownE2E(
        clause="ADR 0006a A10c",
        reason="Dev-only AA-Partner staff E2E account (synthetic agencies only); never in the CIS staff directory.",
        groups=frozenset({"crm-ops", "crm-support"}), directory_role=None),
    # AA-1035 A10d (S270): the Dev-only read-only customer_success E2E account, in the CIS directory (CIS 378).
    e2e_staff.E2E_CIS_CS_TEST_STAFF_EMAIL: KnownE2E(
        clause="ADR 0006a A10d",
        reason=("Dev-only CIS customer success E2E account: read-only session, synthetic tenants only; with the "
                "Pricing team preset (ADR 0006a A10e-2) it also holds Booking contracting for the synthetic price "
                "check."),
        groups=frozenset({"cis-customer_success"}), directory_role=e2e_staff.E2E_CIS_CS_TEST_STAFF_ROLE,
        other_groups=(frozenset({"cis-customer_success", "booking-contracting"}),)),
    # AA-1087 A10e (S278): the Dev-only write-capable AA-Booking E2E accounts, one Booking group each, created outside
    # the CIS directory (AA-CIS-Infra crm_dev_identity.py e2e-booking-writers), like A10a / A10c.
    e2e_staff.E2E_BOOKING_STAFF_TEST_STAFF_EMAIL: KnownE2E(
        clause="ADR 0006a A10e",
        reason=("Dev-only AA-Booking staff E2E writer (send and confirm a supplier booking, synthetic agencies only); "
                "never in the CIS staff directory."),
        groups=frozenset({"booking-sales"}), directory_role=None),
    e2e_staff.E2E_BOOKING_MAKER_TEST_STAFF_EMAIL: KnownE2E(
        clause="ADR 0006a A10e",
        reason=("Dev-only AA-Booking finance maker E2E writer (record an agency payment, synthetic agencies only); "
                "never in the CIS staff directory."),
        groups=frozenset({"booking-finance"}), directory_role=None),
    e2e_staff.E2E_BOOKING_CHECKER_TEST_STAFF_EMAIL: KnownE2E(
        clause="ADR 0006a A10e",
        reason=("Dev-only AA-Booking finance checker E2E writer (approve or reject an agency payment, synthetic "
                "agencies only); never in the CIS staff directory."),
        groups=frozenset({"booking-finance"}), directory_role=None),
    # AA-1091 A10e-2 (S279): the Dev-only pricing checker of the synthetic price check (approve, reject or withdraw the
    # pricing maker's versions on synthetic trip plans); never in the CIS directory, like A10e.
    e2e_staff.E2E_BOOKING_PRICING_CHECKER_TEST_STAFF_EMAIL: KnownE2E(
        clause="ADR 0006a A10e-2",
        reason=("Dev-only AA-Booking pricing checker E2E writer (approve, reject or withdraw the E2E pricing maker's "
                "versions on synthetic trip plans); never in the CIS staff directory."),
        groups=frozenset({"booking-contracting"}), directory_role=None),
    # AA-1155 A10f (S286): the Dev-only CIS content_lead E2E account (the second person of content publishing), in the
    # CIS directory as content_lead with no custom role (CIS 462), no Booking or CRM group.
    e2e_staff.E2E_CIS_CONTENT_LEAD_TEST_STAFF_EMAIL: KnownE2E(
        clause="ADR 0006a A10f",
        reason=("Dev-only CIS content lead E2E account (the second person of two-person content publishing): "
                "read-only session, no Booking access."),
        groups=frozenset({"cis-content_lead"}), directory_role=e2e_staff.E2E_CIS_CONTENT_LEAD_TEST_STAFF_ROLE),
    # AA-1155 A10g (S286): the Dev-only custom-role maker, exactly cis-custom + booking-custom (the ADR's one set); its
    # directory row holds content_lead (the CIS custom role's based_on) and the custom role, its Booking grant a custom
    # code. _row_drift checks the custom role against cis-custom and the custom grant against booking-custom.
    e2e_staff.E2E_CUSTOM_MAKER_TEST_STAFF_EMAIL: KnownE2E(
        clause="ADR 0006a A10g",
        reason=("Dev-only custom-role maker E2E account (a CIS custom role and a Booking custom role): read-only CIS "
                "session, Booking writes on synthetic records only."),
        groups=frozenset({CIS_CUSTOM_GROUP, BOOKING_CUSTOM_GROUP}),
        directory_role=e2e_staff.E2E_CUSTOM_MAKER_TEST_STAFF_ROLE),
    # AA-1176 A10h (S288): the Dev-only E2E owner, exactly cis-admin + booking-admin, its directory row an admin with
    # the owner marker (CIS 473) and the Booking admin grant. NOT read-only, unlike every other entry. AA-1467 A10h-2
    # (S320): or the same plus crm-platform-admin (CRM platform-admin writes on synthetic agencies only).
    e2e_staff.E2E_OWNER_TEST_STAFF_EMAIL: KnownE2E(
        clause="ADR 0006a A10h",
        reason=("Dev-only E2E owner (agent live checks): an administrator with the owner marker, never the business "
                "owner; not read-only in CIS or Booking; with the CRM administrator group (ADR 0006a A10h-2) it "
                "creates and invites the owner of synthetic CRM agencies only."),
        groups=e2e_staff.E2E_OWNER_GROUPS, directory_role=e2e_staff.E2E_OWNER_TEST_STAFF_ROLE,
        other_groups=(e2e_staff.E2E_OWNER_CRM_ADMIN_GROUPS,)),
    # AA-1429 A10i (S315): the Dev-only Content Team E2E account, exactly cis-content, its directory row the built-in
    # content role without a custom role; read-only with two writes on synthetic tours (save, send for approval).
    e2e_staff.E2E_CIS_CONTENT_TEAM_TEST_STAFF_EMAIL: KnownE2E(
        clause="ADR 0006a A10i",
        reason=("Dev-only CIS Content Team E2E account (sends a synthetic tour for approval, never publishes): "
                "read-only session apart from saving and sending a synthetic tour's draft, no Booking access."),
        groups=frozenset({"cis-content"}), directory_role=e2e_staff.E2E_CIS_CONTENT_TEAM_TEST_STAFF_ROLE),
    # AA-1110 A10j (S326): the Dev-only E2E business owner, exactly cis-admin, its directory row an admin WITHOUT the
    # owner flag and WITHOUT the business-owner marker (the real person keeps it).
    e2e_staff.E2E_BUSINESS_OWNER_TEST_STAFF_EMAIL: KnownE2E(
        clause="ADR 0006a A10j",
        reason=("Dev-only E2E business owner (agent live checks of the add / lock right): read-only session apart from "
                "adding, locking and unlocking synthetic staff and E2E accounts; never holds the business-owner "
                "marker, no Booking access."),
        groups=e2e_staff.E2E_BUSINESS_OWNER_GROUPS, directory_role=e2e_staff.E2E_BUSINESS_OWNER_TEST_STAFF_ROLE),
})


def known_e2e_enabled() -> bool:
    """The known E2E exceptions apply only where ENVIRONMENT is exactly "dev" (the A10b guard, read per call)."""
    return e2e_staff.dev_only_e2e_environment()


def breakglass_email() -> str:
    value = (os.environ.get(ENV_BREAKGLASS_EMAIL) or "").strip().lower()
    return value or DEV_BREAKGLASS_EMAIL


def pool_from_issuer(issuer: str) -> tuple[str, str]:
    """(user pool id, region) from a Cognito issuer URL https://cognito-idp.<region>.amazonaws.com/<pool id>."""
    pool_id = issuer.rstrip("/").rsplit("/", 1)[-1]
    region, sep, _ = pool_id.partition("_")
    if not sep or not region:
        raise ValueError(f"not a Cognito issuer: {issuer!r}")
    return pool_id, region


# ── Cognito reads (sync boto3; the job runs them in a thread) ────────────────────────────────────

class CognitoReadError(Exception):
    """A listing failed in a way a retry can not fix (access denied, pool missing, bad request)."""


_PERMANENT_CODES = frozenset({
    "AccessDeniedException", "NotAuthorizedException", "ResourceNotFoundException",
    "InvalidParameterException", "UnrecognizedClientException",
})


def _error_code(exc: Exception) -> Optional[str]:
    response = getattr(exc, "response", None)
    if isinstance(response, dict):
        return (response.get("Error") or {}).get("Code")
    return None


def cognito_client(region: str):
    import boto3
    from botocore.config import Config

    return boto3.client("cognito-idp", region_name=region, config=Config(
        connect_timeout=5, read_timeout=10, retries={"max_attempts": 3, "mode": "standard"}))


def list_users(client, pool_id: str) -> list[dict]:
    """Every user of the pool (ListUsers, paginated by PaginationToken)."""
    users: list[dict] = []
    token: Optional[str] = None
    for _ in range(MAX_PAGES):
        kwargs: dict[str, Any] = {"UserPoolId": pool_id, "Limit": PAGE_LIMIT}
        if token:
            kwargs["PaginationToken"] = token
        page = client.list_users(**kwargs)
        users.extend(page.get("Users") or [])
        token = page.get("PaginationToken")
        if not token:
            return users
    raise CognitoReadError(f"ListUsers did not end after {MAX_PAGES} pages")


def list_group(client, pool_id: str, group: str) -> Optional[list[dict]]:
    """The members of one group (ListUsersInGroup, paginated by NextToken); None when the group is missing."""
    users: list[dict] = []
    token: Optional[str] = None
    for _ in range(MAX_PAGES):
        kwargs: dict[str, Any] = {"UserPoolId": pool_id, "GroupName": group, "Limit": PAGE_LIMIT}
        if token:
            kwargs["NextToken"] = token
        try:
            page = client.list_users_in_group(**kwargs)
        except Exception as exc:  # botocore ClientError; a missing group is a finding, not a failure
            if _error_code(exc) == "ResourceNotFoundException":
                return None
            raise
        users.extend(page.get("Users") or [])
        token = page.get("NextToken")
        if not token:
            return users
    raise CognitoReadError(f"ListUsersInGroup {group} did not end after {MAX_PAGES} pages")


def fetch_pool(client, pool_id: str, groups: Iterable[str] = STAFF_GROUPS) -> dict:
    """{"users": [...], "groups": {group: [users] | None}}. Permanent errors become CognitoReadError."""
    try:
        users = list_users(client, pool_id)
        members = {g: list_group(client, pool_id, g) for g in groups}
    except CognitoReadError:
        raise
    except Exception as exc:
        code = _error_code(exc)
        if code in _PERMANENT_CODES:
            raise CognitoReadError(f"{code}: {str(exc)[:300]}") from exc
        raise
    return {"users": users, "groups": members}


# ── comparison (pure) ────────────────────────────────────────────────────────────────────────────

@dataclass
class CognitoUser:
    username: str
    sub: Optional[str]
    email: Optional[str]
    status: str
    enabled: bool
    groups: set[str] = field(default_factory=set)
    # The raw `email` attribute is ASCII. str.lower() folds some non-ASCII letters to ASCII (U+212A KELVIN SIGN -> k),
    # so a look-alike address must never match an allow-listed E2E address (root ADR 0006a A10a).
    email_ascii: bool = False

    @property
    def key(self) -> str:
        return self.sub or self.username


def _attrs(user: dict) -> dict[str, str]:
    return {a.get("Name"): a.get("Value") for a in (user.get("Attributes") or []) if a.get("Name")}


def _norm_email(value: Optional[str]) -> Optional[str]:
    value = (value or "").strip().lower()
    return value or None


def parse_users(raw_users: list[dict], raw_groups: dict[str, Optional[list[dict]]]) -> dict[str, CognitoUser]:
    """Cognito users keyed by sub (Username when a user has no sub attribute), each with its staff groups."""
    users: dict[str, CognitoUser] = {}
    by_username: dict[str, CognitoUser] = {}
    for raw in raw_users:
        attrs = _attrs(raw)
        username = raw.get("Username") or ""
        email = _norm_email(attrs.get("email")) or (_norm_email(username) if "@" in username else None)
        raw_email = attrs.get("email")
        u = CognitoUser(username=username, sub=attrs.get("sub"), email=email,
                        status=raw.get("UserStatus") or "UNKNOWN", enabled=bool(raw.get("Enabled", True)),
                        email_ascii=isinstance(raw_email, str) and raw_email.isascii())
        users[u.key] = u
        by_username[username] = u
    for group, members in raw_groups.items():
        for raw in members or ():
            sub = _attrs(raw).get("sub")
            u = users.get(sub) if sub else None
            if u is None:
                u = by_username.get(raw.get("Username") or "")
            if u is not None:   # a member ListUsers did not return (created in between): next run sees it
                u.groups.add(group)
    return users


def _booking_role_from_groups(groups: Iterable[str]) -> list[str]:
    held = set(groups)
    roles = [role for group, role in BOOKING_GROUP_ROLES if group in held]
    return roles + ([CUSTOM_LABEL] if BOOKING_CUSTOM_GROUP in held else [])


def expected_cis_groups(row: dict) -> list[str]:
    """The one cis-* group a directory row stands for: cis-custom for a custom role holder (AA-1155), else
    cis-<role>."""
    return [CIS_CUSTOM_GROUP] if row.get("custom_role") else [f"cis-{row.get('role')}"]


def expected_booking_groups(grant_role: Optional[str]) -> list[str]:
    """The booking-* group a Booking grant stands for (booking-custom for a custom code, AA-1155), or none."""
    if not grant_role:
        return []
    return [BOOKING_CUSTOM_GROUP] if staff_roles.is_custom_code(grant_role) else [f"booking-{grant_role}"]


def _sorted_groups(groups: Iterable[str]) -> list[str]:
    order = {g: i for i, g in enumerate(STAFF_GROUPS)}
    return sorted(groups, key=lambda g: (order.get(g, len(order)), g))


def known_e2e_spec(u: CognitoUser) -> Optional[KnownE2E]:
    """The ADR entry for this user's address: the email attribute, ASCII, exact after trimming and lower-casing."""
    if not u.email_ascii or not u.email:
        return None
    return KNOWN_E2E_STAFF.get(u.email)


def reconcile(raw_users: list[dict], raw_groups: dict[str, Optional[list[dict]]], rows: list[dict],
              grants: list[dict], *, issuer: str, breakglass: str, known_e2e: bool = False,
              crm_directory: bool = True) -> dict:
    """The report. Pure: no I/O, so every category is unit-tested with plain dicts.

    ``known_e2e`` switches on the known E2E exceptions block; the job passes :func:`known_e2e_enabled` (Dev only).
    ``crm_directory`` (AA-1031): the directory holds CRM roles (grants of app ``crm``); False while migration 330 is
    not applied, and then the crm-* groups are not compared."""
    users = parse_users(raw_users, raw_groups)
    breakglass = breakglass.lower()
    booking_grant = {g["admin_user_id"]: g["role"] for g in grants if g.get("app") == "booking"}
    crm_grant: dict[str, set[str]] = {}
    for g in grants:
        if g.get("app") == APP_CRM:
            crm_grant.setdefault(g["admin_user_id"], set()).add(g["role"])

    by_identity = {(r.get("cognito_iss"), r.get("cognito_sub")): r for r in rows if r.get("cognito_sub")}
    by_email = {_norm_email(r.get("email")): r for r in rows if _norm_email(r.get("email"))}
    active_rows = [r for r in rows if r.get("is_active")]

    def is_breakglass(u: CognitoUser) -> bool:
        return u.email == breakglass or u.username.lower() == breakglass

    without_row: list[dict] = []
    drift: list[dict] = []
    status_findings: list[dict] = []
    pending_first_sign_in: list[dict] = []
    known: list[dict] = []

    def known_entry(spec: KnownE2E, u: CognitoUser, row: Optional[dict], exempt_from: list[str]) -> dict:
        return {"email": u.email, "username": u.username, "status": u.status, "enabled": u.enabled,
                "groups": _sorted_groups(u.groups), "clause": spec.clause, "reason": spec.reason,
                "row_username": row.get("username") if row else None, "exempt_from": exempt_from}

    for u in sorted(users.values(), key=lambda x: (x.email or x.username)):
        if is_breakglass(u):
            continue
        row = by_identity.get((issuer, u.sub)) if u.sub else None
        reason = None
        if row is None:
            candidate = by_email.get(u.email) if u.email else None
            if candidate is None:
                reason = "no_row"
            elif candidate.get("cognito_sub"):
                # Same email, bound to another identity: the row was linked to an earlier Cognito user.
                row, reason = candidate, "row_bound_to_other_sub"
            else:
                row = candidate   # not linked yet: links itself on the first sign-in (readiness reports it)
        if reason is None and row is not None and not row.get("is_active"):
            if u.enabled:
                reason = "row_inactive"
            else:
                continue          # disabled in Cognito and inactive in the directory: consistent
        spec = known_e2e_spec(u) if known_e2e else None
        if reason is not None:
            if (spec is not None and spec.directory_role is None and reason == "no_row"
                    and spec.allows(u.groups)):
                # A10a: by design not in the CIS directory, so "no staff account" is the expected state.
                known.append(known_entry(spec, u, None, ["cognito_without_row"]))
                continue
            # (a) already carries the status: no second (d) entry for the same person.
            without_row.append({"email": u.email, "username": u.username, "enabled": u.enabled,
                                "status": u.status, "groups": _sorted_groups(u.groups), "reason": reason,
                                "row_username": row.get("username") if row else None})
            continue
        crm_roles = _expected_crm_roles(crm_grant.get(row["id"], set()) if crm_directory else None, spec, u)
        row_drift = _row_drift(row, u, booking_grant.get(row["id"]), crm_roles)
        drift.extend(row_drift)
        if (spec is not None and spec.directory_role is not None and not row_drift
                and spec.allows(u.groups) and row.get("role") == spec.directory_role):
            # A10 / A10b: in the directory with the one role the ADR allows. Nothing is exempted (every check above
            # and (d) below still runs); listed so the non-company address on the Staff page is explained.
            known.append(known_entry(spec, u, row, []))
        # (d) only for an enabled user matched to an active row: a disabled one is already (c)
        # cognito_disabled, and nobody signs in through it.
        if u.enabled and u.status != CONFIRMED:
            entry = {"email": u.email, "username": u.username, "status": u.status, "enabled": u.enabled,
                     "row_username": row.get("username")}
            if u.status in PENDING_STATUSES:
                pending_first_sign_in.append(entry)
            else:
                status_findings.append(entry)

    unknown: list[dict] = []
    for r in active_rows:
        sub, iss = r.get("cognito_sub"), r.get("cognito_iss")
        if not sub:
            continue
        if iss != issuer:
            unknown.append({"username": r["username"], "email": r.get("email"), "reason": "other_issuer",
                            "cognito_iss": iss})
        elif sub not in users:
            unknown.append({"username": r["username"], "email": r.get("email"), "reason": "unknown_sub"})

    readiness = readiness_from_rows(rows)
    missing_email, missing_sub = readiness["missing_email"], readiness["missing_cognito_sub"]

    bg = _breakglass_block(users, breakglass, by_email.get(breakglass), issuer)
    groups_missing = sorted(g for g, members in raw_groups.items() if members is None)
    counts = {
        "cognito_users": len(users),
        "rows": len(rows),
        "active_rows": len(active_rows),
        "cognito_without_row": len(without_row),
        "rows_unknown_to_cognito": len(unknown),
        "group_drift": len(drift),
        "status_findings": len(status_findings),
        "pending_first_sign_in": len(pending_first_sign_in),
        "missing_email": len(missing_email),
        "missing_cognito_sub": len(missing_sub),
        "breakglass_issues": len(bg["issues"]),
        "groups_missing": len(groups_missing),
        "known_e2e_exceptions": len(known),
    }
    counts["drift_total"] = (counts["cognito_without_row"] + counts["rows_unknown_to_cognito"]
                             + counts["group_drift"] + counts["status_findings"] + counts["breakglass_issues"]
                             + counts["groups_missing"])
    return {
        "issuer": issuer,
        "counts": counts,
        "drift_total": counts["drift_total"],
        "cognito_without_row": without_row,
        "rows_unknown_to_cognito": unknown,
        "group_drift": drift,
        "status_findings": status_findings,
        "pending_first_sign_in": pending_first_sign_in,
        "readiness": readiness,
        "breakglass": bg,
        "groups": {g: (None if members is None else len(members)) for g, members in raw_groups.items()},
        "groups_missing": groups_missing,
        # Not counted in drift_total (AA-816 S253); empty and switched off outside Dev.
        "known_e2e_enabled": known_e2e,
        "known_e2e_exceptions": known,
        "crm_compared": crm_directory,
        "notes": list(NOTES) + ([KNOWN_E2E_NOTE] if known_e2e else [])
        + ([] if crm_directory else [CRM_NOT_COMPARED_NOTE]),
    }


def _crm_roles_from_groups(groups: Iterable[str]) -> list[str]:
    held = set(groups)
    return [role for group, role in CRM_GROUP_ROLES if group in held]


def _expected_crm_roles(granted: Optional[set[str]], spec: Optional[KnownE2E], u: CognitoUser) -> Optional[set[str]]:
    """The CRM roles the row should hold: its grants, or (AA-1467, A10h-2) for a known E2E identity in one of its
    allowed sets the CRM roles of that set (the trigger map and the AA-CIS-Infra identity tool give an E2E identity its
    CRM group, never a directory grant: require_e2e_test_scope refuses CRM roles). None = not compared."""
    if granted is not None and spec is not None and spec.allows(u.groups):
        return set(_crm_roles_from_groups(u.groups))
    return granted


def _row_drift(row: dict, u: CognitoUser, grant_role: Optional[str],
               crm_roles: Optional[set[str]] = None) -> list[dict]:
    """``crm_roles``: the row's CRM roles, or None when they are not compared (migration 330 not applied)."""
    out: list[dict] = []
    base = {"username": row["username"], "email": u.email or row.get("email")}
    cis_groups = [g for g in _sorted_groups(u.groups) if g in CIS_GROUPS]
    # AA-1035: the group must be the row's own (cis-<role>), alone; a leftover cis-reviewer (no CIS role since the alias
    # went) is drift too, so the Staff page "Sync" moves the person to the group of the row. AA-1155: a custom role
    # holder's own group is cis-custom; a built-in group beside it outranks it at sign-in (the person keeps that role).
    if cis_groups != expected_cis_groups(row):
        group_role = role_from_groups(u.groups) or (CUSTOM_LABEL if CIS_CUSTOM_GROUP in cis_groups else None)
        out.append({**base, "kind": "cis_role", "directory": row.get("custom_role") or row.get("role"),
                    "cognito": group_role, "cognito_groups": cis_groups})
    booking_groups = [g for g in _sorted_groups(u.groups) if g in BOOKING_GROUPS]
    if booking_groups != expected_booking_groups(grant_role):
        booking_roles = _booking_role_from_groups(u.groups)
        out.append({**base, "kind": "booking_role", "directory": grant_role,
                    "cognito": booking_roles[0] if len(booking_roles) == 1 else (booking_roles or None),
                    "cognito_groups": booking_groups})
    if crm_roles is not None:
        wanted = [r for _, r in CRM_GROUP_ROLES if r in crm_roles]
        held = _crm_roles_from_groups(u.groups)
        if held != wanted:
            out.append({**base, "kind": "crm_role", "directory": ", ".join(wanted) or None,
                        "cognito": ", ".join(held) or None,
                        "cognito_groups": [g for g in _sorted_groups(u.groups) if g in CRM_GROUPS]})
    row_email = _norm_email(row.get("email"))
    if u.email and row_email and u.email != row_email:
        # Matched by (iss, sub): the email was changed on one side only (e.g. in the Cognito console).
        out.append({**base, "kind": "email", "directory": row_email, "cognito": u.email, "cognito_groups": []})
    if not u.enabled:
        out.append({**base, "kind": "cognito_disabled", "directory": "active", "cognito": "disabled",
                    "cognito_groups": _sorted_groups(u.groups)})
    return out


def _breakglass_block(users: dict[str, CognitoUser], email: str, row: Optional[dict], issuer: str) -> dict:
    u = next((x for x in users.values() if x.email == email or x.username.lower() == email), None)
    block: dict[str, Any] = {"email": email, "present": u is not None, "has_row": row is not None,
                             "row_username": row.get("username") if row else None, "issues": []}
    if u is None:
        block["issues"].append("break-glass user not found in the WORKFORCE pool")
        return block
    missing = [g for g in BREAKGLASS_GROUPS if g not in u.groups]
    block.update(status=u.status, enabled=u.enabled, groups=_sorted_groups(u.groups), missing_groups=missing,
                 linked=bool(row and row.get("cognito_iss") == issuer and row.get("cognito_sub") == u.sub))
    if u.status != CONFIRMED:
        block["issues"].append(f"status is {u.status}, not CONFIRMED (password + TOTP not set up)")
    if u.enabled:
        block["issues"].append("enabled: break-glass should stay disabled at rest")
    if missing:
        block["issues"].append(f"missing group(s): {', '.join(missing)}")
    return block


def readiness_from_rows(rows: list[dict]) -> dict:
    """Cutover readiness from the directory rows alone (no Cognito): active rows missing a work email or a linked
    sign-in identity. Pure. The reconcile report stores it, and GET /admin/platform/staff-directory/health recomputes
    it from the live rows (S243 finding 3), so a disable or invite after the last check shows at once."""
    active_rows = [r for r in rows if r.get("is_active")]
    missing_email = sorted(r["username"] for r in active_rows if not _norm_email(r.get("email")))
    missing_sub = sorted(r["username"] for r in active_rows if not r.get("cognito_sub"))
    return {
        "ready": not missing_email and not missing_sub,
        "active_rows": len(active_rows),
        "missing_email_count": len(missing_email),
        "missing_email": missing_email,
        "missing_cognito_sub_count": len(missing_sub),
        "missing_cognito_sub": missing_sub,
    }


def summary_fields(report: dict) -> dict:
    """The fields of the `staff_reconcile_summary` log line: counts only, no email or username."""
    return {**report["counts"], "ready": report["readiness"]["ready"]}


async def load_directory_with_crm(pool) -> tuple[list[dict], list[dict], bool]:
    """The rows, the grants (Booking, plus CRM roles as app ``crm`` once migration 330 is applied) and whether the CRM
    roles were read (AA-1031)."""
    async with pool.acquire() as conn:
        rows = [dict(r) for r in await conn.fetch(ROWS_SQL)]
        grants = [dict(r) for r in await conn.fetch(GRANTS_SQL)]
        crm = bool(await conn.fetchval(CRM_TABLE_SQL))
        if crm:
            grants += [dict(r) for r in await conn.fetch(CRM_GRANTS_SQL)]
    return rows, grants, crm


async def load_directory(pool) -> tuple[list[dict], list[dict]]:
    rows, grants, _ = await load_directory_with_crm(pool)
    return rows, grants


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()
