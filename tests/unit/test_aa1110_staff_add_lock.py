"""AA-1110 (S326, root ADR 0006a A16) — the business owner's narrow add / lock right (``staff.add_lock``).

She may add staff with roles of the allow-list setting, lock or unlock ordinary staff and lock (never unlock) an
administrator who is not a platform owner. Every other staff write, handing out an administrator or custom role, an
owner, the break-glass row and her own row are refused, whatever the setting says, and the refusals are re-checked in
the write's transaction. The role x route test calls EVERY write route of
/admin/platform/staff, /roles, /presets and the view-as start. No network, no AWS, no DB; invented names only.
"""
from __future__ import annotations

import asyncio
import dataclasses
import json
from contextlib import asynccontextmanager
from types import SimpleNamespace
from typing import Any, Optional

import pytest

from api.core import staff_authz, staff_identity, staff_roles, staff_view_as
from api.core.staff_authz import MACHINE, POLICY, STAFF_ADD_LOCK, denial_reason, principal_from_role
from api.services import settings_registry as reg
from api.services import staff_custom_roles as scr
from api.services import staff_delegate as delegate
from api.services import staff_directory as sd
from shared import settings
from tests.unit.aa854_cognito_staff import ISS
from tests.unit.test_aa816_staff_directory_writes import (  # noqa: F401 — api and issuer are fixtures
    NEW_EMAIL, StaffDB, _h, api, issuer,
)

ALLOWED = ["cis:content_lead", "cis:content", "cis:tenant_qa", "cis:customer_success", "cis:support", "booking:sales",
           "booking:contracting", "crm:ops", "crm:support"]
BO_EMAIL = "business.owner@adventure.asia"
BO_SUB = "dddddddd-0000-4000-8000-00000000000d"
BASE = "/admin/platform/staff"
ADD_LOCK_ROUTES = {
    ("POST", BASE), ("POST", BASE + "/{staff_id}/disable"), ("POST", BASE + "/{staff_id}/enable"),
    ("POST", BASE + "/{staff_id}/sync"), ("POST", BASE + "/{staff_id}/invite"),
}


class DelegateDB(StaffDB):
    """StaffDB with the business-owner marker, custom roles and the allow-list setting. ``setting``: the value in
    force (None = the definition row is missing), ``fail_setting``: its read raises."""

    def __init__(self) -> None:
        super().__init__()
        self.setting: Any = list(ALLOWED)
        self.fail_setting = False

    def add(self, *, marker: bool = False, **kw: Any) -> str:  # type: ignore[override]
        uid = super().add(**kw)
        self.row(uid)["is_business_owner"] = marker
        return uid

    def _target(self, r: Optional[dict[str, Any]]) -> Optional[dict[str, Any]]:
        out = super()._target(r)
        if out is not None:
            out |= {"custom_role": r.get("custom_role"), "is_business_owner": r.get("is_business_owner", False)}
        return out

    async def fetchrow(self, sql: str, *args: Any) -> Optional[dict[str, Any]]:
        if sql == delegate.SQL_DELEGATE_ROLES:
            assert args == (delegate.DELEGATE_ROLES_KEY,)
            if self.fail_setting:
                raise OSError("canceling statement")
            return None if self.setting is None else {"value_text": json.dumps(self.setting)}
        row = await super().fetchrow(sql, *args)
        if sql == sd.SQL_ACTOR and row is not None:
            r = self.row(row["id"])
            row |= {"is_business_owner": r.get("is_business_owner", False), "custom_role": r.get("custom_role")}
        return row


class Pool:
    """Records the Cognito calls; ``fail`` names a group whose add or removal fails, ``exists`` = in the pool."""

    def __init__(self, *, fail: str = "", exists: bool = False) -> None:
        self.calls: list[tuple[str, ...]] = []
        self.fail, self.exists = fail, exists

    def create_user(self, email: str) -> bool:
        self.calls.append(("create", email))
        return not self.exists

    def add_to_group(self, email: str, group: str) -> None:
        if group == self.fail:
            raise OSError("throttled")
        self.calls.append(("add", group))

    def remove_from_group(self, email: str, group: str) -> None:
        if group == self.fail:
            raise OSError("throttled")
        self.calls.append(("remove", group))

    def disable(self, email: str) -> None:
        self.calls.append(("disable", email))

    def enable(self, email: str) -> None:
        self.calls.append(("enable", email))

    def global_sign_out(self, email: str, *, user_disabled: bool = False) -> None:
        self.calls.append(("sign_out", email))


@pytest.fixture
def db():
    staff_identity.clear_cache()
    d = DelegateDB()
    d.owner = d.add(owner=True, email="owner@adventure.asia", username="owner", role="admin")
    d.bo = d.add(marker=True, email=BO_EMAIL, username="business.owner", role="admin", booking="admin", iss=ISS,
                 sub=BO_SUB)
    yield d
    staff_identity.clear_cache()


async def _create(db, cognito=None, *, actor=None, email=NEW_EMAIL, **kw):
    return await sd.create_staff(db, cognito or Pool(), actor_id=actor or db.bo, email=email, display_name="New Person",
                                 **{"role": "content", **kw})


async def _op(db, name, uid, *, actor=None, cognito=None):
    if name == "invite":
        return await sd.resend_invite(db, actor_id=actor or db.bo, staff_id=uid)
    fn = {"disable": sd.disable_staff, "enable": sd.enable_staff, "sync": sd.sync_staff}[name]
    return await fn(db, cognito or Pool(), actor_id=actor or db.bo, staff_id=uid)


async def _refused(coro, status=403, code=delegate.SCOPE_CODE):
    with pytest.raises(sd.StaffDirectoryError) as exc:
        await coro
    assert (exc.value.status, exc.value.code) == (status, code)
    return exc.value


# ── The capability and the routes ────────────────────────────────────────────────────────────────

def _identity(**kw):
    return SimpleNamespace(**{"auth": "cognito", "is_owner": False, "is_business_owner": True, "admin_id": "x", **kw})


def test_exactly_five_routes_carry_the_right():
    assert {k for k, v in POLICY.items() if v == STAFF_ADD_LOCK} == ADD_LOCK_ROUTES


def test_the_right_is_never_a_role_or_custom_capability():
    assert not any(STAFF_ADD_LOCK in perms for perms in staff_authz.ROLE_PERMS.values())
    assert STAFF_ADD_LOCK in staff_roles.RESERVED_CAPABILITIES
    assert STAFF_ADD_LOCK not in staff_roles.custom_allowed()
    assert STAFF_ADD_LOCK not in staff_roles.custom_capabilities([STAFF_ADD_LOCK, "content.read"])


@pytest.mark.parametrize("key", sorted(k for k, v in POLICY.items() if v in staff_authz.OWNER_PERMS))
def test_role_by_route(key):
    """Every owner-class write: the business owner passes the five routes only; nobody else gains anything."""
    mine = key in ADD_LOCK_ROUTES
    assert (denial_reason(principal_from_role("admin", _identity()), *key) is None) is mine
    assert denial_reason(principal_from_role("admin", _identity(is_owner=True)), *key) is None
    assert denial_reason(principal_from_role("admin", _identity(is_business_owner=False)), *key) is not None
    assert denial_reason(principal_from_role("admin", _identity(auth="legacy")), *key) is not None
    assert denial_reason(principal_from_role("admin"), *key) is not None
    assert denial_reason(MACHINE, *key) is not None
    for role in sorted(set(staff_authz.ROLE_PERMS) - {"admin"}):
        assert denial_reason(principal_from_role(role, _identity()), *key) is not None, role
    view = dataclasses.replace(principal_from_role("admin", _identity()), view_as_session="s")
    assert denial_reason(view, *key) == staff_authz.VIEW_AS_READ_ONLY
    e2e = dataclasses.replace(principal_from_role("admin", _identity()), e2e_read_only=True)
    assert denial_reason(e2e, *key) is not None


def test_the_marker_never_starts_a_view_as():
    identity = _identity(role="admin", capabilities=staff_authz.ROLE_PERMS["admin"])
    assert staff_view_as.may_start(identity) is False


def test_no_e2e_or_preview_session_carries_the_marker():
    """The identity resolver clears the marker with the owner flag (staff_identity.resolve_staff)."""
    row = staff_identity._row({"id": "1", "username": "u", "role": "admin", "email": BO_EMAIL, "display_name": "B",
                               "is_business_owner": True})
    assert row.is_business_owner is True and row.is_owner is False
    assert staff_identity._row({"id": "1", "username": "u", "role": "admin", "email": None,
                                "display_name": None}).is_business_owner is False


# ── Add ──────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_she_adds_an_ordinary_person_with_the_same_audit_row(db):
    cognito = Pool()
    res = await _create(db, cognito, booking_role="sales", crm_roles=["support"])
    assert res.created and res.status == sd.STATUS_OK
    assert cognito.calls == [("create", NEW_EMAIL), ("add", "cis-content"), ("add", "booking-sales"),
                             ("add", "crm-support")]
    assert db.audit[-1]["action"] == "staff.created" and db.audit[-1]["actor"] == f"admin:{db.bo}"
    assert db.row(res.staff_id)["is_owner"] is False


BAD_ROLES = [
    {"role": "admin"}, {"role": "custom_zz_role"}, {"booking_role": "admin"}, {"booking_role": "custom_zz_role"},
    {"crm_roles": ["platform_admin"]}, {"crm_roles": ["support", "platform_admin"]},
]


@pytest.mark.asyncio
@pytest.mark.parametrize("listed", [False, True])
@pytest.mark.parametrize("roles", BAD_ROLES, ids=lambda r: "-".join(map(str, r.values())))
async def test_admin_and_custom_roles_are_refused_even_when_the_setting_lists_them(db, roles, listed):
    if listed:
        db.setting = ALLOWED + ["cis:admin", "cis:custom_zz_role", "booking:admin", "booking:custom_zz_role",
                                "crm:platform_admin", "cis:viewer"]
    cognito, before = Pool(), len(db.rows)
    await _refused(_create(db, cognito, **roles))
    assert len(db.rows) == before and not cognito.calls and not db.audit


@pytest.mark.asyncio
@pytest.mark.parametrize("roles", [{"role": "finance"}, {"role": "ai_ops"}, {"booking_role": "finance"}],
                         ids=["finance", "ai_ops", "booking-finance"])
async def test_a_role_outside_the_list_is_refused_until_it_is_listed(db, roles):
    await _refused(_create(db, **roles))
    db.setting = list(delegate.DELEGABLE)
    assert (await _create(db, **roles)).created


@pytest.mark.asyncio
@pytest.mark.parametrize("broken", ["missing", "error", "empty", "shape"])
async def test_no_readable_list_hands_out_nothing_but_still_locks(db, broken):
    db.setting = {"missing": None, "error": db.setting, "empty": [], "shape": {"cis:content": 1}}[broken]
    db.fail_setting = broken == "error"
    uid = db.add(email="one@adventure.asia", role="content")
    await _refused(_create(db))
    await _refused(_op(db, "enable", uid))
    assert (await _op(db, "disable", uid)).status == sd.STATUS_OK


@pytest.mark.asyncio
@pytest.mark.parametrize("row", [{"owner": True, "role": "content"}, {"role": "admin"},
                                 {"role": "admin", "active": False}],
                         ids=["owner", "active-admin", "locked-admin"])
async def test_a_retry_of_an_add_never_touches_an_owner_or_administrator_row(db, row):
    db.add(email=NEW_EMAIL, **row)
    cognito = Pool()
    await _refused(_create(db, cognito))
    assert not cognito.calls and not db.audit


@pytest.mark.asyncio
async def test_a_leftover_pool_user_is_enabled_only_after_its_admin_group_is_gone(db):
    cognito = Pool(exists=True)
    await _create(db, cognito)
    assert cognito.calls[-1] == ("enable", NEW_EMAIL) and ("remove", "cis-admin") in cognito.calls
    failing = Pool(exists=True, fail="cis-admin")
    res = await _create(db, failing)
    assert res.pending and ("enable", NEW_EMAIL) not in failing.calls


@pytest.mark.asyncio
@pytest.mark.parametrize("op", ["add", "sync"])
async def test_a_failed_group_add_leaves_an_existing_user_disabled(db, op):
    cognito = Pool(exists=True, fail="cis-content")
    if op == "add":
        res = await _create(db, cognito)
    else:
        res = await _op(db, op, db.add(email=NEW_EMAIL, role="content"), cognito=cognito)
    assert res.pending and res.failed_step == "add_group:cis-content"
    assert cognito.calls[-1] == ("disable", NEW_EMAIL)


# ── Lock, unlock, sync, invite ───────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_she_locks_and_unlocks_an_ordinary_person(db):
    uid = db.add(email="one@adventure.asia", role="content", booking="sales")
    cognito = Pool()
    await _op(db, "disable", uid, cognito=cognito)
    assert db.row(uid)["is_active"] is False
    assert [c[0] for c in cognito.calls] == ["disable", "sign_out"]
    cognito.calls.clear()
    await _op(db, "enable", uid, cognito=cognito)
    assert db.row(uid)["is_active"] is True
    removed = {c[1] for c in cognito.calls if c[0] == "remove"}
    assert cognito.calls[-1] == ("enable", "one@adventure.asia")
    assert {"cis-admin", "booking-admin", "crm-platform-admin"} <= removed
    assert not removed & {"cis-content", "booking-sales"}
    assert db.actions() == ["staff.disabled", "staff.enabled"]


@pytest.mark.asyncio
@pytest.mark.parametrize("op", ["enable", "sync"])
async def test_a_failed_group_removal_never_ends_in_an_enabled_user(db, op):
    uid = db.add(email="one@adventure.asia", role="content", active=op == "sync")
    cognito = Pool(fail="cis-admin")
    res = await _op(db, op, uid, cognito=cognito)
    assert res.pending and res.failed_step == "remove_group:cis-admin"
    assert "enable" not in {c[0] for c in cognito.calls}
    # The pool user may have been enabled all along: it is disabled before the first removal is tried.
    # (a failed step ends the run, so a disable listed after the removals would not be here)
    assert ("disable", "one@adventure.asia") in cognito.calls


@pytest.mark.asyncio
async def test_she_cannot_add_a_second_account_on_a_plus_address(db):
    before = len(db.rows)
    cognito = Pool()
    await _refused(_create(db, cognito, email="bo+2@adventure.asia"))
    assert len(db.rows) == before and not cognito.calls and not db.audit


ALL_OPS = ["disable", "enable", "sync", "invite"]


@pytest.mark.asyncio
@pytest.mark.parametrize("op", ALL_OPS)
@pytest.mark.parametrize("target", [{"owner": True, "role": "admin"}, {"owner": True, "role": "content"}],
                         ids=["owner", "owner-not-admin"])
async def test_platform_owners_are_out_of_reach(db, op, target):
    db.setting = ALLOWED + sorted(delegate.ADMIN_CODES)
    uid = db.add(email="two@adventure.asia", active=op == "disable", **target)
    cognito = Pool()
    await _refused(_op(db, op, uid, cognito=cognito))
    assert not cognito.calls and not db.audit and db.row(uid)["is_active"] is (op == "disable")


@pytest.mark.asyncio
@pytest.mark.parametrize("target", [
    {"role": "admin"}, {"role": "content", "booking": "admin"}, {"role": "content", "crm": ("platform_admin",)},
], ids=["cis-admin", "booking-admin", "crm-admin"])
async def test_an_administrator_can_be_locked_but_never_brought_back(db, target):
    db.setting = ALLOWED + sorted(delegate.ADMIN_CODES)   # listing the administrator roles changes nothing
    uid = db.add(email="two@adventure.asia", **target)
    grants = dict(db.grants)
    cognito = Pool()
    for op in ("enable", "sync", "invite"):
        await _refused(_op(db, op, uid, cognito=cognito))
    assert not cognito.calls and not db.audit and db.grants == grants
    await _op(db, "disable", uid, cognito=cognito)
    assert db.row(uid)["is_active"] is False and ("disable", "two@adventure.asia") in cognito.calls
    assert db.audit[-1]["action"] == "staff.disabled" and db.audit[-1]["actor"] == f"admin:{db.bo}"
    await _refused(_op(db, "enable", uid, cognito=cognito))
    assert db.row(uid)["is_active"] is False


@pytest.mark.asyncio
@pytest.mark.parametrize("op", ALL_OPS)
async def test_never_herself_nor_the_break_glass_row(db, op):
    await _refused(_op(db, op, db.bo))
    bg = db.add(username="admin", email="admin@adventure.asia", role="content")
    await _refused(_op(db, op, bg), code="breakglass")


@pytest.mark.asyncio
@pytest.mark.parametrize("target", [
    {"role": "content_lead", "custom_role": "custom_zz_role"}, {"role": "content", "booking": "custom_zz_role"},
    {"role": "finance"}, {"role": "viewer"}, {"role": "content", "booking": "content_creator"},
], ids=["custom", "booking-custom", "finance", "viewer", "retired-booking"])
async def test_a_role_outside_the_list_can_be_locked_but_never_brought_back(db, target):
    uid = db.add(email="three@adventure.asia", **target)
    grants = dict(db.grants)
    for op in ("enable", "sync", "invite"):
        await _refused(_op(db, op, uid))
    assert db.grants == grants and not db.audit   # sync refused before it drops a retired grant
    await _op(db, "disable", uid)
    assert db.row(uid)["is_active"] is False


@pytest.mark.asyncio
async def test_unseen_crm_roles_stop_her_and_not_an_owner(db):
    uid = db.add(email="one@adventure.asia", role="content", active=False)
    db.crm_table = False
    await _refused(_op(db, "enable", uid), 503, "crm_unavailable")
    assert (await _op(db, "enable", uid, actor=db.owner)).status == sd.STATUS_OK


# ── The actor is re-read in the transaction ──────────────────────────────────────────────────────

@pytest.mark.asyncio
@pytest.mark.parametrize("change", [{"is_active": False}, {"is_business_owner": False}, {"role": "content"},
                                    {"custom_role": "custom_zz_role"}, {"is_owner": True, "role": "content"}],
                         ids=["locked", "marker-cleared", "demoted", "custom", "owner-not-admin"])
async def test_a_session_older_than_the_change_writes_nothing(db, change):
    uid = db.add(email="one@adventure.asia", role="content")
    db.row(db.bo).update(change)
    for op in ALL_OPS:
        await _refused(_op(db, op, uid), code="not_owner")
    await _refused(_create(db), code="not_owner")
    assert db.locked_owners == 5


@pytest.mark.asyncio
async def test_every_other_writer_still_needs_an_owner(db):
    uid = db.add(email="one@adventure.asia", role="content")
    cognito = Pool()
    for coro in (
        sd.change_roles(db, cognito, actor_id=db.bo, staff_id=uid, role="support"),
        sd.sign_out_staff(db, cognito, actor_id=db.bo, staff_id=uid),
        scr.set_business_owner(db, actor_id=db.bo, staff_id=uid, value=True),
    ):
        await _refused(coro, code="not_owner")
    assert not cognito.calls and not db.audit


@pytest.mark.asyncio
async def test_an_owner_with_the_marker_keeps_every_right(db):
    db.row(db.owner)["is_business_owner"] = True
    db.setting = []
    res = await _create(db, actor=db.owner, role="admin", booking_role="admin", crm_roles=["platform_admin"])
    assert (await _op(db, "disable", res.staff_id, actor=db.owner)).status == sd.STATUS_OK


# ── Over HTTP ────────────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def bo(api, issuer, db):   # noqa: F811
    client, _, _ = api
    return client, _h(issuer.token(sub=BO_SUB, email=BO_EMAIL, **{"cognito:groups": ["cis-admin"]}))


def test_every_other_staff_write_route_answers_403(bo, db):
    client, headers = bo
    uid = db.add(email="one@adventure.asia", role="content")
    for method, path, body in (
        ("PATCH", f"{BASE}/{uid}/roles", {"role": "support"}),
        ("PATCH", f"{BASE}/{uid}/roles", {"preset": "platform_owner"}),
        ("POST", f"{BASE}/{uid}/sign-out", None),
        ("POST", f"{BASE}/{uid}/reset-sign-in", {"reason": "zz a reason of more than twenty characters"}),
        ("PUT", f"{BASE}/{uid}/business-owner", {"value": True}),
        ("POST", "/admin/platform/roles/cis", {}), ("PATCH", "/admin/platform/roles/cis/custom_zz_role", {}),
        ("POST", "/admin/platform/presets", {}), ("PATCH", "/admin/platform/presets/content_ops", {}),
    ):
        resp = client.request(method, path, headers=headers, json=body)
        assert resp.status_code == 403, (method, path, resp.text)
    assert db.row(uid)["role"] == "content"


def test_the_list_tells_the_page_what_she_may_do(bo, db):
    client, headers = bo
    viewer = client.get(BASE, headers=headers).json()["viewer"]
    assert viewer["can_write"] is False and viewer["is_owner"] is False and viewer["can_add_lock"] is True
    assert viewer["delegate_roles"] == {
        "cis": ["content_lead", "content", "tenant_qa", "customer_success", "support"],
        "booking": ["sales", "contracting"], "crm": ["ops", "support"]}


def test_a_refused_role_over_http(bo, db):
    client, headers = bo
    resp = client.post(BASE, headers=headers, json={"email": NEW_EMAIL, "display_name": "N", "role": "admin"})
    assert resp.status_code == 403 and "platform owner" in resp.json()["detail"]
    assert all(r["email"] != NEW_EMAIL for r in db.rows)


# ── The setting ──────────────────────────────────────────────────────────────────────────────────

def test_the_seeded_setting():
    d = settings.definition(delegate.DELEGATE_ROLES_KEY)
    assert tuple(d.allowed_values) == delegate.DELEGABLE and list(d.default_value) == ALLOWED
    assert d.approval == "maker_checker" and d.impact == "high" and d.env_override is None
    assert not delegate.ADMIN_CODES & set(delegate.DELEGABLE)
    known = set(delegate.role_codes("x", None, ())) - {"cis:x"} | {f"cis:{r}" for r in sd.CIS_ROLES} \
        | {f"booking:{r}" for r in sd.BOOKING_ROLES} | {f"crm:{r}" for r in sd.CRM_ROLES}
    assert known == set(delegate.DELEGABLE) | delegate.ADMIN_CODES   # a new role is placed on purpose


class SettingConn:
    """The two reads of the second-person rule: the value in force and the approved later ones."""

    def __init__(self, now: list[str], later: tuple = (), fail: bool = False) -> None:
        self.now, self.later, self.fail = now, later, fail

    @asynccontextmanager
    async def transaction(self):
        yield

    async def fetchrow(self, sql: str, key: str):
        return {"value_text": json.dumps(False if key == reg.TWO_PERSON_KEY else self.now)}

    async def fetch(self, sql: str, key: str):
        if self.fail:
            raise OSError("read failed")
        return [{"value_text": json.dumps(v)} for v in self.later]


@pytest.mark.parametrize("now,later,value,refused", [
    (["cis:content"], (), ["cis:content", "cis:finance"], True),
    (["cis:content", "cis:support"], (), ["cis:content"], False),
    (["cis:content"], (), ["cis:content"], False),
    (["cis:content", "cis:support"], (["cis:content"],), ["cis:content", "cis:support"], True),
], ids=["add", "remove", "same", "over-a-scheduled-removal"])
def test_adding_a_role_needs_a_second_administrator(now, later, value, refused):
    d = settings.definition(delegate.DELEGATE_ROLES_KEY)
    assert asyncio.run(reg._own_refused(SettingConn(now, later), d, {}, value=value)) is refused


def test_an_unreadable_schedule_needs_a_second_administrator():
    d = settings.definition(delegate.DELEGATE_ROLES_KEY)
    conn = SettingConn(["cis:content"], fail=True)
    assert asyncio.run(reg._own_refused(conn, d, {}, value=["cis:content"])) is True
    assert "business owner" in reg._second_person_why(d)
