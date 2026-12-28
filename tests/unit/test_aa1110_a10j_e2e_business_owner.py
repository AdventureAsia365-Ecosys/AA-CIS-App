"""AA-1110 A10j (S326, root ADR 0006a A10j) — the Dev-only E2E business owner.

e2e-business-owner@e2e-mail.lumiguides.it.com exercises the business owner's add / lock right (``staff.add_lock``) live
without holding the business-owner marker. Groups exactly cis-admin, Dev only, read-only but for the five add / lock
routes, under every limit of the real right (api/services/staff_delegate.py) and, further, only on synthetic rows and
the other read-only E2E accounts (api/services/staff_e2e_business_owner.py): never on a real person.
No network, no AWS, no DB; invented names only.
"""
from __future__ import annotations

import dataclasses
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from api.core import e2e_staff, staff_authz, staff_identity, staff_mfa, staff_security, staff_view_as
from api.core.staff_authz import POLICY, STAFF_ADD_LOCK, denial_reason, principal_from_role
from api.services import staff_custom_roles as scr
from api.services import staff_delegate as delegate
from api.services import staff_directory as sd
from api.services import staff_e2e_business_owner as e2e_bo
from services import staff_reconcile as sr
from tests.unit.aa854_cognito_staff import ISS, SUB, Directory, StaffIssuer
from tests.unit.test_aa1035_a10d_e2e_cs import _echo_app
from tests.unit.test_aa1110_staff_add_lock import (  # noqa: F401 — api and issuer are fixtures
    ADD_LOCK_ROUTES, ALL_OPS, BASE, BO_EMAIL, BO_SUB, DelegateDB, Pool, _op, _refused, api, issuer,
)
from tests.unit.test_aa816_e2e_cis_admin import ADMIN_E2E, NOT_DEV, _set_env, directory  # noqa: F401
from tests.unit.test_aa816_staff_directory_writes import _h

BO_E2E = "e2e-business-owner@e2e-mail.lumiguides.it.com"
OWNER_E2E = "e2e-owner@e2e-mail.lumiguides.it.com"
CONTENT_E2E = "e2e-cis-content@e2e-mail.lumiguides.it.com"
SYN_EMAIL = "synthetic-one@adventure.asia"
SYN_NAME = "SYNTHETIC One"
UID = "5d6e7f80-1111-4222-8333-444455556666"
SCOPE = "e2e_business_owner_scope"
FLAGS = {"e2e_read_only": True, "e2e_add_lock": True}


# ── api/core/e2e_staff.py ────────────────────────────────────────────────────────────────────────

def test_constants():
    assert e2e_staff.E2E_BUSINESS_OWNER_TEST_STAFF_EMAIL == BO_E2E
    assert e2e_staff.DEV_ONLY_E2E_STAFF_ROLES[BO_E2E] == "admin"
    assert e2e_staff.E2E_BUSINESS_OWNER_GROUPS == {"cis-admin"} and e2e_staff.E2E_BUSINESS_OWNER_SCOPE == SCOPE
    assert BO_E2E not in e2e_staff.DEV_ONLY_E2E_BOOKING_ROLES
    upper = {v for k, v in vars(e2e_staff).items() if k.isupper() and isinstance(v, str)}
    assert BO_E2E in upper


def test_its_allow_list_is_exactly_the_add_lock_routes_of_the_policy():
    routes = {k for k, v in POLICY.items() if v == STAFF_ADD_LOCK}
    assert set(e2e_staff.E2E_ADD_LOCK_WRITES) == routes == ADD_LOCK_ROUTES
    assert not e2e_staff.E2E_ADD_LOCK_WRITES & (e2e_staff.E2E_ALLOWED_WRITES | e2e_staff.E2E_CONTENT_TEAM_WRITES)
    me = SimpleNamespace(**FLAGS)
    for method, route in routes:
        assert e2e_staff.allows_e2e_write_path(me, method, route.replace("{staff_id}", UID))


@pytest.mark.parametrize("email,ok", [
    (BO_E2E, True), ("  E2E-Business-Owner@E2E-Mail.Lumiguides.IT.com ", True),
    ("e2e-business-owner+x@e2e-mail.lumiguides.it.com", False), (BO_E2E + ".", False),
    ("e2e-business-owner@x.e2e-mail.lumiguides.it.com", False), (OWNER_E2E, False), (BO_EMAIL, False),
    ("\u212a" + BO_E2E, False), (None, False),
])
def test_the_address_is_exact_and_ascii_only(email, ok):
    assert e2e_staff.is_e2e_business_owner(email) is ok


@pytest.mark.parametrize("email,name,ok", [
    (SYN_EMAIL, SYN_NAME, True),
    ("one.person@adventure.asia", SYN_NAME, False),          # the name alone never makes a real address synthetic
    (SYN_EMAIL, "One Person", False), (SYN_EMAIL, "synthetic one", False), (SYN_EMAIL, " SYNTHETIC One", False),
    ("synthetic-@adventure.asia", SYN_NAME, False), ("synthetic-one+x@adventure.asia", SYN_NAME, False),
    ("synthetic-one@adventure.asia.evil", SYN_NAME, False), ("x.synthetic-one@adventure.asia", SYN_NAME, False),
    ("synthetic-one@adventure.asia\n", SYN_NAME, False), (None, SYN_NAME, False), (SYN_EMAIL, None, False),
])
def test_what_makes_a_staff_row_synthetic(email, name, ok):
    assert e2e_staff.is_synthetic_staff(email, name) is ok


def test_every_list_of_the_e2e_identities_names_the_same_addresses():
    """The directory scope, its refusal names, the Dev-only guard, the reconcile and the delegate's own targets."""
    directory_list = {e2e_staff.E2E_CONTENT_TEST_STAFF_EMAIL, *e2e_staff.DEV_ONLY_E2E_ADDRESSES}
    assert set(sd._E2E_TEST_STAFF_ROLES) == set(sd._E2E_ACCOUNT_NAMES) == directory_list
    assert {e for e, k in sr.KNOWN_E2E_STAFF.items() if k.directory_role is not None} == directory_list
    assert sd._DEV_ONLY_E2E_EMAILS == e2e_staff.DEV_ONLY_E2E_ADDRESSES
    assert e2e_bo.TARGET_ADDRESSES == e2e_staff.DEV_ONLY_E2E_ADDRESSES - {OWNER_E2E, BO_E2E}
    assert e2e_bo.INVITE == delegate.INVITE
    known = sr.KNOWN_E2E_STAFF[BO_E2E]
    assert (known.clause, known.directory_role, known.other_groups) == ("ADR 0006a A10j", "admin", ())
    assert known.allows({"cis-admin"}) and not known.allows({"cis-admin", "booking-admin"})
    assert "A10j" in sr.KNOWN_E2E_NOTE


# ── resolve_staff ────────────────────────────────────────────────────────────────────────────────

def _row(directory: Directory, *, email: str = BO_E2E, role: str = "admin", custom=None, owner=False,   # noqa: F811
         marker=False, name="E2E business owner (agent, Dev only)") -> str:
    uid = directory.add(role=role, email=email, iss=ISS, sub=SUB, username="e2e-business-owner", custom_role=custom,
                        display_name=name)
    directory.row(uid).update(is_owner=owner, is_business_owner=marker)
    return uid


def _token(issuer: StaffIssuer, groups=("cis-admin",), email: str = BO_E2E) -> str:   # noqa: F811
    return issuer.token(email=email, **{"cognito:groups": list(groups)})


@pytest.mark.asyncio
async def test_resolve_on_dev(issuer, directory, monkeypatch):   # noqa: F811
    _set_env(monkeypatch, "dev")
    _row(directory)
    me = await staff_identity.authenticate(directory, _token(issuer))
    assert (me.role, me.e2e_read_only, me.e2e_add_lock) == ("admin", True, True)
    assert not (me.is_owner or me.is_business_owner or me.e2e_owner or me.e2e_allowlisted_writes
                or me.e2e_content_team_writes)
    assert not staff_mfa.is_admin_session(me)               # exempt like the other Dev-only E2E identities
    assert staff_security.may_change(me)[0] is False
    assert not staff_view_as.may_start(me)
    assert not staff_authz.can_read_owner_docs(principal_from_role("admin", me))


@pytest.mark.parametrize("value", NOT_DEV)
@pytest.mark.asyncio
async def test_resolve_refuses_it_outside_dev(issuer, directory, monkeypatch, value):   # noqa: F811
    _set_env(monkeypatch, value)
    _row(directory)
    with pytest.raises(staff_identity.StaffAuthError) as exc:
        await staff_identity.authenticate(directory, _token(issuer))
    assert (exc.value.status, exc.value.reason) == (403, "e2e_not_allowed_here")


@pytest.mark.asyncio
@pytest.mark.parametrize("groups", [
    ("cis-admin", "booking-admin"), ("cis-admin", "crm-support"), ("cis-content",), ("cis-content_lead", "cis-admin"),
], ids="+".join)
async def test_any_other_group_set_is_refused(issuer, directory, monkeypatch, groups):   # noqa: F811
    _set_env(monkeypatch, "dev")
    _row(directory)
    with pytest.raises(staff_identity.StaffAuthError) as exc:
        await staff_identity.authenticate(directory, _token(issuer, groups=groups))
    assert (exc.value.status, exc.value.reason) == (403, SCOPE)


@pytest.mark.asyncio
@pytest.mark.parametrize("row,token_email", [
    ({"email": "someone@adventure.asia"}, BO_E2E), ({}, "someone@adventure.asia"),
    ({"email": ADMIN_E2E}, BO_E2E), ({}, ADMIN_E2E), ({"email": BO_EMAIL, "marker": True}, BO_E2E),
    ({"role": "content"}, BO_E2E), ({"owner": True}, BO_E2E), ({"marker": True}, BO_E2E),
], ids=["company-row", "company-token", "a10b-row", "a10b-token", "real-marker-row", "role", "owner", "marker"])
async def test_any_other_shape_is_refused(issuer, directory, monkeypatch, row, token_email):   # noqa: F811
    _set_env(monkeypatch, "dev")
    _row(directory, **row)
    with pytest.raises(staff_identity.StaffAuthError) as exc:
        await staff_identity.authenticate(directory, _token(issuer, email=token_email))
    assert (exc.value.status, exc.value.reason) == (403, SCOPE)


@pytest.mark.asyncio
async def test_other_e2e_and_real_sessions_never_get_the_flag(issuer, directory, monkeypatch):   # noqa: F811
    _set_env(monkeypatch, "dev")
    for email in (ADMIN_E2E, "someone@adventure.asia"):
        staff_identity.clear_cache()
        directory.rows.clear()
        _row(directory, email=email)
        me = await staff_identity.authenticate(directory, _token(issuer, email=email))
        assert me.e2e_add_lock is False


# ── The bearer middleware and the route policy ───────────────────────────────────────────────────

@pytest.mark.parametrize("method,path,ok", [
    ("POST", BASE, True), ("POST", f"{BASE}/{UID}/disable", True), ("POST", f"{BASE}/{UID}/enable", True),
    ("POST", f"{BASE}/{UID}/sync", True), ("POST", f"{BASE}/{UID}/invite", True), ("GET", BASE, True),
    ("PATCH", f"{BASE}/{UID}/roles", False), ("POST", f"{BASE}/{UID}/sign-out", False),
    ("POST", f"{BASE}/{UID}/reset-sign-in", False), ("PUT", f"{BASE}/{UID}/business-owner", False),
    ("POST", f"{BASE}/not-a-uuid/disable", False), ("POST", f"{BASE}/{UID}/disable/", False),
    ("POST", "/admin/view-as/role", False), ("POST", f"/admin/tenants/{UID}/view-as", False),
    ("POST", f"/admin/content-quality/pieces/{UID}/sentences/apply", False),
    ("PUT", f"/admin/tours/{UID}/draft", False),
])
def test_middleware(issuer, directory, monkeypatch, method, path, ok):   # noqa: F811
    _set_env(monkeypatch, "dev")
    _row(directory)
    app, reached = _echo_app(directory)
    kw = {} if method == "GET" else {"json": {}}
    res = TestClient(app).request(method, path, headers={"Authorization": f"Bearer {_token(issuer)}"}, **kw)
    if ok:
        assert res.status_code == 200 and len(reached) == 1
    else:
        assert (res.status_code, res.json()) == (403, {"detail": "e2e_read_only"}) and reached == []


def _identity(**kw: Any) -> SimpleNamespace:
    return SimpleNamespace(**{"auth": "cognito", "is_owner": False, "is_business_owner": False, "admin_id": "x",
                              **FLAGS, **kw})


def test_every_write_route_but_the_five_is_refused():
    me = principal_from_role("admin", _identity())
    writes = [k for k in POLICY if k[0] not in ("GET", "HEAD", "OPTIONS")]
    assert {k for k in writes if denial_reason(me, *k) is None} == ADD_LOCK_ROUTES
    assert all(denial_reason(me, *k) == "e2e_read_only" for k in writes if k not in ADD_LOCK_ROUTES)


@pytest.mark.parametrize("change", [
    {"e2e_add_lock": False}, {"e2e_add_lock": False, "e2e_allowlisted_writes": True}, {"e2e_read_only": False},
    {"auth": "legacy"},
], ids=["other-e2e", "a10b", "flag-alone", "legacy"])
def test_the_five_routes_need_the_whole_flag(change):
    p = principal_from_role("admin", _identity(**change))
    assert all(denial_reason(p, *k) is not None for k in ADD_LOCK_ROUTES)
    view = dataclasses.replace(principal_from_role("admin", _identity()), view_as_session="s")
    assert all(denial_reason(view, *k) == staff_authz.VIEW_AS_READ_ONLY for k in ADD_LOCK_ROUTES)


# ── The directory writer ─────────────────────────────────────────────────────────────────────────

class ActorDB(DelegateDB):
    """DelegateDB whose actor read also answers the address, as SQL_ACTOR does."""

    async def fetchrow(self, sql: str, *args: Any):
        row = await super().fetchrow(sql, *args)
        if sql == sd.SQL_ACTOR and row is not None:
            row["email"] = self.row(row["id"])["email"]
        return row


@pytest.fixture
def db(monkeypatch):
    _set_env(monkeypatch, "dev")
    staff_identity.clear_cache()
    d = ActorDB()
    d.owner = d.add(owner=True, email="owner@adventure.asia", username="owner", role="admin")
    d.real = d.add(marker=True, email=BO_EMAIL, username="business.owner", role="admin", booking="admin", iss=ISS,
                   sub=BO_SUB)
    d.bo = d.add(email=BO_E2E, username="e2e-business-owner", role="admin", iss=ISS, sub=SUB)
    yield d
    staff_identity.clear_cache()


async def _add(db, cognito=None, *, email=SYN_EMAIL, display_name=SYN_NAME, **kw):
    return await sd.create_staff(db, cognito or Pool(), actor_id=db.bo, email=email, display_name=display_name,
                                 **{"role": "content", **kw})


def test_the_actor_read_and_the_target_read_carry_what_the_checks_need():
    assert "email" in sd.SQL_ACTOR and "is_business_owner" in sd.SQL_ACTOR
    for sql in (sd.SQL_TARGET, sd.SQL_TARGET_BY_EMAIL):
        assert "display_name" in sql and "is_business_owner" in sql and sql.endswith("FOR UPDATE")


@pytest.mark.asyncio
async def test_it_adds_locks_and_unlocks_a_synthetic_person(db):
    cognito = Pool()
    res = await _add(db, cognito)
    assert res.created and cognito.calls == [("create", SYN_EMAIL), ("add", "cis-content")]
    await _op(db, "disable", res.staff_id)
    assert db.row(res.staff_id)["is_active"] is False
    await _op(db, "enable", res.staff_id)
    await _op(db, "sync", res.staff_id)
    assert db.row(res.staff_id)["is_active"] is True
    assert (await _add(db)).created is False   # a retry is a sync of the row that is there
    assert {a["actor"] for a in db.audit} == {f"admin:{db.bo}"}
    assert db.row(db.bo).get("is_business_owner") is False and db.row(db.real)["is_business_owner"] is True


REAL_TARGETS = [
    {"email": "one@adventure.asia", "role": "content", "display_name": "One Person"},
    {"email": "one@adventure.asia", "role": "content", "display_name": "SYNTHETIC One"},    # a real address
    {"email": SYN_EMAIL, "role": "content", "display_name": "One Person"},
    {"email": None, "role": "content", "display_name": "SYNTHETIC One"},
    {"email": "two@adventure.asia", "role": "admin", "display_name": "Two Person"},
    {"email": SYN_EMAIL, "role": "admin", "display_name": SYN_NAME, "owner": True},
    {"email": SYN_EMAIL, "role": "admin", "display_name": SYN_NAME, "marker": True},
    {"email": "e2e@e2e-mail.lumiguides.it.com", "role": "content", "display_name": "E2E"},  # A10: not Dev only
    {"email": OWNER_E2E, "role": "admin", "display_name": "E2E owner", "owner": True},
    {"email": OWNER_E2E, "role": "admin", "display_name": "E2E owner"},
]


@pytest.mark.asyncio
@pytest.mark.parametrize("op", ALL_OPS)
@pytest.mark.parametrize("target", REAL_TARGETS, ids=[
    "person", "person-synthetic-name", "real-name", "no-address", "admin", "owner", "marker", "a10", "e2e-owner",
    "e2e-owner-no-flag"])
async def test_a_real_person_is_out_of_reach_of_every_route(db, op, target):
    uid = db.add(active=op != "enable", **target)
    before, cognito = dict(db.row(uid)), Pool()
    await _refused(_op(db, op, uid, cognito=cognito), code=SCOPE)
    assert not cognito.calls and not db.audit and db.row(uid) == before


@pytest.mark.asyncio
@pytest.mark.parametrize("op", ALL_OPS)
async def test_never_the_real_business_owner_nor_itself(db, op):
    cognito = Pool()
    for uid in (db.real, db.bo, db.owner):
        await _refused(_op(db, op, uid, cognito=cognito), code=SCOPE)
    assert not cognito.calls and not db.audit


@pytest.mark.asyncio
@pytest.mark.parametrize("kw", [
    {"display_name": "One Person"}, {"email": "one.person@adventure.asia"}, {"send_invite": True},
    {"email": "synthetic-one+x@adventure.asia"}, {"email": CONTENT_E2E},
], ids=["name", "address", "invite", "plus", "e2e-address"])
async def test_an_add_must_be_synthetic_and_without_an_invitation(db, kw):
    before, cognito = len(db.rows), Pool()
    await _refused(_add(db, cognito, **kw), code=SCOPE)
    assert len(db.rows) == before and not cognito.calls and not db.audit


@pytest.mark.asyncio
async def test_an_add_never_reaches_an_existing_real_row(db):
    db.add(email=SYN_EMAIL, role="content", display_name="One Person")
    cognito = Pool()
    await _refused(_add(db, cognito), code=SCOPE)
    assert not cognito.calls and not db.audit


@pytest.mark.asyncio
async def test_the_invitation_is_refused_for_a_synthetic_row_too(db):
    uid = db.add(email=SYN_EMAIL, role="content", display_name=SYN_NAME)
    await _refused(_op(db, "invite", uid), code=SCOPE)
    assert not db.audit


@pytest.mark.asyncio
async def test_the_limits_of_the_real_right_apply_unchanged(db):
    """The allow-list, administrator and custom roles, and an administrator locked but never brought back."""
    for roles in ({"role": "admin"}, {"role": "finance"}, {"booking_role": "admin"}, {"crm_roles": ["platform_admin"]}):
        await _refused(_add(db, **roles))
    admin = db.add(email=ADMIN_E2E, role="admin", display_name="E2E CIS admin")
    await _op(db, "disable", admin)
    assert db.row(admin)["is_active"] is False
    for op in ("enable", "sync"):
        await _refused(_op(db, op, admin))
    db.setting = None
    await _refused(_add(db))
    bg = db.add(username="admin", email="admin@adventure.asia", role="content", display_name=SYN_NAME)
    await _refused(_op(db, "disable", bg), code="breakglass")


@pytest.mark.asyncio
async def test_another_read_only_e2e_account_can_be_locked_and_unlocked(db):
    uid = db.add(email=CONTENT_E2E, role="content", display_name="E2E Content Team")
    await _op(db, "disable", uid)
    await _op(db, "enable", uid)
    assert db.row(uid)["is_active"] is True


@pytest.mark.asyncio
@pytest.mark.parametrize("value", NOT_DEV)
async def test_the_writer_refuses_it_outside_dev(db, monkeypatch, value):
    uid = db.add(email=SYN_EMAIL, role="content", display_name=SYN_NAME)
    _set_env(monkeypatch, value)
    for op in ALL_OPS:
        await _refused(_op(db, op, uid), code="e2e_not_allowed_here")
    await _refused(_add(db), code="e2e_not_allowed_here")
    assert not db.audit


@pytest.mark.asyncio
@pytest.mark.parametrize("change,code", [
    ({"is_active": False}, "not_owner"), ({"role": "content"}, "not_owner"), ({"custom_role": "custom_zz"}, "not_owner"),
    ({"is_business_owner": True}, SCOPE), ({"is_owner": True}, SCOPE),
], ids=["locked", "demoted", "custom", "marker", "owner"])
async def test_the_actor_row_is_read_again_in_the_write(db, change, code):
    uid = db.add(email=SYN_EMAIL, role="content", display_name=SYN_NAME)
    db.row(db.bo).update(change)
    for op in ALL_OPS:
        await _refused(_op(db, op, uid), code=code)
    assert not db.audit


@pytest.mark.asyncio
async def test_it_is_no_owner_and_never_gets_the_marker(db):
    uid = db.add(email=SYN_EMAIL, role="content", display_name=SYN_NAME)
    for coro in (sd.change_roles(db, Pool(), actor_id=db.bo, staff_id=uid, role="support"),
                 sd.sign_out_staff(db, Pool(), actor_id=db.bo, staff_id=uid),
                 scr.set_business_owner(db, actor_id=db.bo, staff_id=uid, value=True)):
        await _refused(coro, code="not_owner")
    db.row(db.real)["is_business_owner"] = False
    await _refused(scr.set_business_owner(db, actor_id=db.owner, staff_id=db.bo, value=True), 400, "e2e_test_scope")


@pytest.mark.asyncio
async def test_the_real_business_owner_is_not_held_to_synthetic_rows(db):
    uid = db.add(email="one@adventure.asia", role="content", display_name="One Person")
    assert (await _op(db, "disable", uid, actor=db.real)).status == sd.STATUS_OK
    assert (await _op(db, "enable", uid, actor=db.real)).status == sd.STATUS_OK
    res = await sd.create_staff(db, Pool(), actor_id=db.real, email="new.person@adventure.asia",
                                display_name="New Person", role="content")
    assert res.created


@pytest.mark.asyncio
async def test_the_e2e_owner_creates_it_on_dev_only(db, monkeypatch):
    db.rows = [r for r in db.rows if r["id"] != db.bo]
    actor = db.add(owner=True, email=OWNER_E2E, role="admin")

    async def create(**kw):
        return await sd.create_staff(db, Pool(), actor_id=actor, email=BO_E2E, display_name="E2E business owner",
                                     **{"role": "admin", **kw})

    for bad in ({"role": "content"}, {"booking_role": "admin"}, {"crm_roles": ["support"]}):
        await _refused(create(**bad), 400, "e2e_test_scope")
    _set_env(monkeypatch, "prod")
    await _refused(create(), code="e2e_not_allowed_here")
    _set_env(monkeypatch, "dev")
    row = db.row((await create()).staff_id)
    assert row["is_owner"] is False and not row.get("is_business_owner")


# ── Over HTTP: what the Staff page is told ───────────────────────────────────────────────────────

def test_the_list_answers_as_for_the_real_business_owner(api, issuer, db):   # noqa: F811
    client, _, _ = api
    real = client.get(BASE, headers=_h(issuer.token(sub=BO_SUB, email=BO_EMAIL, **{"cognito:groups": ["cis-admin"]})))
    mine = client.get(BASE, headers=_h(_token(issuer)))
    a, b = real.json()["viewer"], mine.json()["viewer"]
    assert a.pop("admin_id") == db.real and b.pop("admin_id") == db.bo
    assert a == b and b["can_add_lock"] is True and b["can_write"] is False and b["delegate_roles"]["cis"]


def test_a_refusal_over_http(api, issuer, db):   # noqa: F811
    client, _, _ = api
    uid = db.add(email="one@adventure.asia", role="content", display_name="One Person")
    resp = client.post(f"{BASE}/{uid}/disable", headers=_h(_token(issuer)))
    assert resp.status_code == 403 and "synthetic" in resp.json()["detail"]
    assert db.row(uid)["is_active"] is True
