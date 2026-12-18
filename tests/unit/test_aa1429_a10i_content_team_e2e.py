"""AA-1429 A10i (S315, root ADR 0006a A10i) — the Dev-only Content Team E2E identity.

e2e-cis-content@e2e-mail.lumiguides.it.com, the built-in ``content`` role (review.act, no content.publish), Dev only,
read-only with its OWN two-route write allow-list: save a SYNTHETIC tour's wording draft, send it for approval.

- api/core/e2e_staff.py: the constant, the Dev-only map, the allow-list, the synthetic-tour rule;
- staff_identity.resolve_staff: ``e2e_read_only`` + ``e2e_content_team_writes``, never ``e2e_allowlisted_writes``,
  403 outside dev, the flag only when the row AND the token name the address with exactly the content role;
- the bearer middleware and staff_authz.denial_reason: the two routes pass for A10i only; every other write route of
  the route policy (publish, discard, withdraw, the checks, S1 runs, staff writes ...) is 403 ``e2e_read_only``; A10b
  and A10i never use each other's list;
- the two routes refuse a non-synthetic tour (403 before any write) and every other Dev-only E2E identity;
- the staff directory scope and the reconcile entry.
No network, no AWS, no DB.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from starlette.requests import Request

from api.core import e2e_staff, staff_authz, staff_identity
from api.core.staff_authz import POLICY, StaffPrincipal, denial_reason
from api.routers.admin_pipeline import drafts
from api.services import staff_directory as sd
from services import staff_reconcile as sr
from tests.unit.aa854_cognito_staff import ISS, SUB, Directory, StaffIssuer
from tests.unit.test_aa1035_a10d_e2e_cs import _echo_app
from tests.unit.test_aa816_e2e_cis_admin import (  # noqa: F401 — issuer and directory are fixtures
    NOT_DEV, PIECE, VERSION, _admin_e2e_row, _admin_e2e_token, _set_env, directory, issuer,
)

TEAM = "e2e-cis-content@e2e-mail.lumiguides.it.com"
TEAM_GROUP = "cis-content"
TOUR = "1a2b3c4d-5e6f-4a1b-8c2d-3e4f5a6b7c8d"
ALLOWED = [("PUT", "/admin/tours/{tour_id}/draft"), ("POST", "/admin/tours/{tour_id}/draft/send")]
ALLOWED_PATHS = [("PUT", f"/admin/tours/{TOUR}/draft"), ("POST", f"/admin/tours/{TOUR}/draft/send")]


# ── api/core/e2e_staff.py ────────────────────────────────────────────────────────────────────────

def test_constants_and_maps():
    assert e2e_staff.E2E_CIS_CONTENT_TEAM_TEST_STAFF_EMAIL == TEAM
    assert e2e_staff.DEV_ONLY_E2E_STAFF_ROLES[TEAM] == "content"
    assert TEAM in e2e_staff.DEV_ONLY_E2E_ADDRESSES
    assert e2e_staff.is_dev_only_e2e_staff(TEAM) and e2e_staff.is_dev_only_e2e_address(TEAM)
    assert set(e2e_staff.E2E_CONTENT_TEAM_WRITES) == set(ALLOWED)
    # its own list: never joined to the A10b one, and nothing of the A10b list is on it
    assert not set(e2e_staff.E2E_CONTENT_TEAM_WRITES) & set(e2e_staff.E2E_ALLOWED_WRITES)
    assert ("POST", "/admin/tours/{tour_id}/draft/publish") not in e2e_staff.E2E_CONTENT_TEAM_WRITES
    upper = {v for k, v in vars(e2e_staff).items() if k.isupper() and isinstance(v, str)}
    assert TEAM in upper   # the live precheck finds the deployed address among the upper-case str constants


@pytest.mark.parametrize("email,ok", [
    (TEAM, True),
    ("  E2E-CIS-Content@E2E-Mail.Lumiguides.IT.com ", True),
    ("e2e-cis-content@e2e-mail.lumiguides.it.com.", False),
    ("e2e-cis-content+x@e2e-mail.lumiguides.it.com", False),
    ("e2e-cis-content-lead@e2e-mail.lumiguides.it.com", False),
    ("e2e-cis-\u212aontent@e2e-mail.lumiguides.it.com", False),   # KELVIN SIGN look-alike
    (None, False),
])
def test_is_e2e_content_team_is_exact_and_ascii_only(email, ok):
    assert e2e_staff.is_e2e_content_team(email) is ok


def test_flags_need_read_only_too():
    assert e2e_staff.has_content_team_writes(SimpleNamespace(e2e_read_only=True, e2e_content_team_writes=True))
    assert not e2e_staff.has_content_team_writes(SimpleNamespace(e2e_read_only=False, e2e_content_team_writes=True))
    assert not e2e_staff.has_content_team_writes(SimpleNamespace(e2e_read_only=True, e2e_content_team_writes=False))
    assert not e2e_staff.has_content_team_writes(None)


@pytest.mark.parametrize("method,path,ok", [
    *[(m, p, True) for m, p in ALLOWED_PATHS],
    ("POST", f"/admin/tours/{TOUR}/draft/publish", False),
    ("POST", f"/admin/tours/{TOUR}/draft/withdraw", False),
    ("DELETE", f"/admin/tours/{TOUR}/draft", False),
    ("PUT", f"/admin/tours/{TOUR}/draft/", False),
    ("PUT", f"/admin/tours/{TOUR}/draft/send", False),
    ("POST", f"/admin/tours/{TOUR}/draft", False),
    ("PUT", "/admin/tours/not-a-uuid/draft", False),
    ("POST", f"/admin/content-quality/pieces/{PIECE}/sentences/apply", False),
])
def test_allows_e2e_write_path_for_the_content_team_session(method, path, ok):
    team = SimpleNamespace(e2e_read_only=True, e2e_content_team_writes=True, e2e_allowlisted_writes=False)
    assert e2e_staff.allows_e2e_write_path(team, method, path) is ok


class _Conn:
    def __init__(self, answer):
        self.answer, self.calls = answer, []

    async def fetchval(self, sql, *args):
        self.calls.append((sql, args))
        return self.answer


TEAM_ID = SimpleNamespace(e2e_read_only=True, e2e_content_team_writes=True, e2e_allowlisted_writes=False)


@pytest.mark.asyncio
@pytest.mark.parametrize("answer,expected", [(True, None), (False, "tour_not_synthetic"), (None, "tour_not_synthetic")])
async def test_synthetic_tour_refusal(answer, expected):
    conn = _Conn(answer)
    assert await e2e_staff.synthetic_tour_refusal(TEAM_ID, conn, TOUR) == expected
    sql, args = conn.calls[0]
    assert "entry_origin = 'manual'" in sql and "manual_facts ->> 'name'" in sql
    assert args == (TOUR, "SYNTHETIC")


@pytest.mark.asyncio
async def test_synthetic_tour_refusal_other_callers():
    conn = _Conn(True)
    assert await e2e_staff.synthetic_tour_refusal(None, conn, TOUR) is None   # no identity: not an E2E session
    person = SimpleNamespace(e2e_read_only=False, e2e_content_team_writes=False)
    assert await e2e_staff.synthetic_tour_refusal(person, conn, TOUR) is None
    a10b = SimpleNamespace(e2e_read_only=True, e2e_allowlisted_writes=True, e2e_content_team_writes=False)
    assert await e2e_staff.synthetic_tour_refusal(a10b, conn, TOUR) == "not_allowlisted"
    a10d = SimpleNamespace(e2e_read_only=True, e2e_allowlisted_writes=False, e2e_content_team_writes=False)
    assert await e2e_staff.synthetic_tour_refusal(a10d, conn, TOUR) == "not_allowlisted"
    assert conn.calls == []   # none of them read the DB
    assert await e2e_staff.synthetic_tour_refusal(TEAM_ID, conn, "not-a-uuid") == "tour_not_synthetic"
    assert conn.calls == []


# ── resolve_staff ────────────────────────────────────────────────────────────────────────────────

def _team_row(directory: Directory, email: str = TEAM, role: str = "content", custom=None) -> str:
    return directory.add(role=role, email=email, iss=ISS, sub=SUB, username="e2e-cis-content", custom_role=custom)


def _team_token(issuer: StaffIssuer, groups=(TEAM_GROUP,), email: str = TEAM) -> str:
    return issuer.token(email=email, **{"cognito:groups": list(groups)})


@pytest.mark.asyncio
async def test_resolve_flags_the_content_team_session(issuer, directory, monkeypatch):
    _set_env(monkeypatch, "dev")
    _team_row(directory)
    identity = await staff_identity.authenticate(directory, _team_token(issuer))
    assert (identity.role, identity.e2e_read_only, identity.e2e_content_team_writes, identity.e2e_allowlisted_writes,
            identity.is_owner, identity.e2e_owner) == ("content", True, True, False, False, False)
    assert "content.publish" not in identity.capabilities and "review.act" in identity.capabilities


@pytest.mark.parametrize("value", NOT_DEV)
@pytest.mark.asyncio
async def test_resolve_refuses_the_content_team_identity_outside_dev(issuer, directory, monkeypatch, value):
    _set_env(monkeypatch, value)
    _team_row(directory)
    with pytest.raises(staff_identity.StaffAuthError) as exc:
        await staff_identity.authenticate(directory, _team_token(issuer))
    assert (exc.value.status, exc.value.reason) == (403, "e2e_not_allowed_here")


@pytest.mark.asyncio
async def test_a_company_row_with_the_team_token_email_is_capped_without_writes(issuer, directory, monkeypatch):
    _set_env(monkeypatch, "dev")
    directory.add(role="content", email="someone@adventure.asia", iss=ISS, sub=SUB)
    identity = await staff_identity.authenticate(directory, _team_token(issuer))
    assert identity.e2e_read_only and not identity.e2e_content_team_writes


@pytest.mark.asyncio
async def test_the_team_address_with_another_group_gets_no_writes(issuer, directory, monkeypatch):
    # The trigger denies such a token; if one got through, the session is still capped without the allow-list.
    _set_env(monkeypatch, "dev")
    _team_row(directory)
    identity = await staff_identity.authenticate(directory, _team_token(issuer, groups=("cis-content_lead",)))
    assert identity.e2e_read_only and not identity.e2e_content_team_writes and not identity.e2e_allowlisted_writes


@pytest.mark.asyncio
async def test_a10b_never_gets_the_content_team_list(issuer, directory, monkeypatch):
    _set_env(monkeypatch, "dev")
    _admin_e2e_row(directory)
    identity = await staff_identity.authenticate(directory, _admin_e2e_token(issuer))
    assert (identity.e2e_allowlisted_writes, identity.e2e_content_team_writes) == (True, False)


# ── Bearer middleware ────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("method,path", ALLOWED_PATHS)
def test_middleware_lets_the_two_writes_through(issuer, directory, monkeypatch, method, path):
    _set_env(monkeypatch, "dev")
    _team_row(directory)
    app, reached = _echo_app(directory)
    res = TestClient(app).request(method, path, json={}, headers={"Authorization": f"Bearer {_team_token(issuer)}"})
    assert res.status_code == 200 and len(reached) == 1 and res.json() == {"role": "content"}


@pytest.mark.parametrize("method,path", [
    ("POST", f"/admin/tours/{TOUR}/draft/publish"),
    ("POST", f"/admin/tours/{TOUR}/draft/withdraw"),
    ("DELETE", f"/admin/tours/{TOUR}/draft"),
    ("POST", f"/admin/tours/{TOUR}/generated/{VERSION}/revalidate"),
    ("POST", f"/admin/tours/{TOUR}/fact-draft/send"),
    ("POST", "/admin/pipeline/run-tour"),
    ("POST", "/admin/platform/staff"),
    ("POST", f"/admin/content-quality/pieces/{PIECE}/sentences/apply"),   # an A10b write
    ("POST", f"/admin/tenants/{PIECE}/view-as"),                          # an A10b write
])
def test_middleware_refuses_every_other_write(issuer, directory, monkeypatch, method, path):
    _set_env(monkeypatch, "dev")
    _team_row(directory)
    app, reached = _echo_app(directory)
    res = TestClient(app).request(method, path, json={}, headers={"Authorization": f"Bearer {_team_token(issuer)}"})
    assert (res.status_code, res.json()) == (403, {"detail": "e2e_read_only"}) and reached == []


@pytest.mark.parametrize("method,path", ALLOWED_PATHS)
def test_middleware_refuses_the_content_team_writes_to_a10b(issuer, directory, monkeypatch, method, path):
    _set_env(monkeypatch, "dev")
    _admin_e2e_row(directory)
    app, reached = _echo_app(directory)
    res = TestClient(app).request(method, path, json={},
                                  headers={"Authorization": f"Bearer {_admin_e2e_token(issuer)}"})
    assert (res.status_code, res.json()) == (403, {"detail": "e2e_read_only"}) and reached == []


# ── staff_authz: role x route, every write route of the route policy ─────────────────────────────

def _principal(**flags) -> StaffPrincipal:
    identity = SimpleNamespace(auth="cognito", is_owner=False, e2e_read_only=True, **flags)
    return staff_authz.principal_from_role("content", identity)


WRITE_ROUTES = sorted(k for k in POLICY if k[0] not in ("GET", "HEAD", "OPTIONS"))


def test_the_principal_carries_the_flag_only_with_read_only():
    assert _principal(e2e_content_team_writes=True).e2e_content_team_writes is True
    lone = SimpleNamespace(auth="cognito", is_owner=False, e2e_read_only=False, e2e_content_team_writes=True)
    assert staff_authz.principal_from_role("content", lone).e2e_content_team_writes is False


def test_every_write_route_but_the_two_is_refused_to_the_content_team_session():
    team = _principal(e2e_content_team_writes=True)
    opened = [k for k in WRITE_ROUTES if denial_reason(team, *k) != e2e_staff.E2E_READ_ONLY]
    assert sorted(opened) == sorted(ALLOWED)
    for k in ALLOWED:
        assert denial_reason(team, *k) is None   # the content role holds content.write


@pytest.mark.parametrize("flags", [
    {"e2e_allowlisted_writes": True},            # A10b
    {"e2e_content_team_writes": False},          # A10d / A10f / A10g
])
def test_other_e2e_sessions_never_reach_the_two_routes(flags):
    p = _principal(**flags)
    for k in ALLOWED:
        assert denial_reason(p, *k) == e2e_staff.E2E_READ_ONLY


# ── the two routes: a synthetic tour only, refused before any write ──────────────────────────────

class _RoutePool:
    def __init__(self, synthetic):
        self.synthetic, self.sql = synthetic, []

    def acquire(self):
        pool = self

        class _Ctx:
            async def __aenter__(self):
                return pool

            async def __aexit__(self, *a):
                return False
        return _Ctx()

    async def fetchval(self, sql, *args):
        self.sql.append(sql)
        if "SELECT 1 AS ok FROM silver_aa_internal.raw_tours" in sql:
            return 1
        if sql == e2e_staff.SYNTHETIC_TOUR_SQL:
            return self.synthetic
        raise AssertionError(f"unexpected read {sql[:60]}")

    def transaction(self):
        raise AssertionError("a write transaction was opened")


def _request(identity, pool) -> Request:
    app = SimpleNamespace(state=SimpleNamespace(pool=pool))
    return Request({"type": "http", "method": "PUT", "path": "/", "headers": [], "app": app,
                    "state": {"staff_identity": identity}})


def _call(route: str, request: Request):
    if route == "save":
        body = drafts.DraftSave(fields={}, reason="An invented reason for the test")
        return drafts.put_tour_draft(TOUR, request, body, x_admin_secret="x")
    return drafts.send_tour_draft(TOUR, request, x_admin_secret="x")


@pytest.mark.asyncio
@pytest.mark.parametrize("route", ["save", "send"])
async def test_the_routes_refuse_a_non_synthetic_tour_before_any_write(monkeypatch, route):
    monkeypatch.setattr(drafts, "verify_admin_secret", lambda _x: None)
    pool = _RoutePool(synthetic=False)
    team = SimpleNamespace(e2e_read_only=True, e2e_content_team_writes=True, e2e_allowlisted_writes=False,
                           admin_id="5d6e7f80-1111-4222-8333-444455556666")
    with pytest.raises(HTTPException) as exc:
        await _call(route, _request(team, pool))
    assert (exc.value.status_code, exc.value.detail) == (403, "e2e_read_only")
    assert e2e_staff.SYNTHETIC_TOUR_SQL in pool.sql


@pytest.mark.asyncio
@pytest.mark.parametrize("route", ["save", "send"])
async def test_the_routes_refuse_another_e2e_session_without_reading_the_tour(monkeypatch, route):
    monkeypatch.setattr(drafts, "verify_admin_secret", lambda _x: None)
    pool = _RoutePool(synthetic=True)
    a10b = SimpleNamespace(e2e_read_only=True, e2e_allowlisted_writes=True, e2e_content_team_writes=False,
                           admin_id="5d6e7f80-1111-4222-8333-444455556666")
    with pytest.raises(HTTPException) as exc:
        await _call(route, _request(a10b, pool))
    assert (exc.value.status_code, exc.value.detail) == (403, "e2e_read_only")
    assert e2e_staff.SYNTHETIC_TOUR_SQL not in pool.sql


@pytest.mark.asyncio
@pytest.mark.parametrize("route", ["save", "send"])
async def test_the_routes_let_the_content_team_session_reach_a_synthetic_tour(monkeypatch, route):
    monkeypatch.setattr(drafts, "verify_admin_secret", lambda _x: None)
    pool = _RoutePool(synthetic=True)
    team = SimpleNamespace(e2e_read_only=True, e2e_content_team_writes=True, e2e_allowlisted_writes=False,
                           admin_id="5d6e7f80-1111-4222-8333-444455556666")
    with pytest.raises(AssertionError, match="a write transaction was opened"):
        await _call(route, _request(team, pool))   # past the E2E check: the route goes on to its own transaction


# ── the staff directory and the reconcile ────────────────────────────────────────────────────────

def test_directory_accepts_the_address_with_the_content_role_only(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "dev")
    assert sd.require_staff_email(TEAM.upper()) == TEAM
    sd.require_e2e_test_scope(TEAM, "content", None)
    for role, booking, crm in [("content_lead", None, ()), ("admin", None, ()), ("content", "sales", ()),
                               ("content", None, ("ops",)), ("custom_content_writer", None, ())]:
        with pytest.raises(sd.StaffDirectoryError) as exc:
            sd.require_e2e_test_scope(TEAM, role, booking, crm, based_on="content")
        assert exc.value.code == "e2e_test_scope"
    sd.require_dev_only_e2e_environment(TEAM)
    monkeypatch.setenv("ENVIRONMENT", "prod")
    with pytest.raises(sd.StaffDirectoryError) as exc:
        sd.require_dev_only_e2e_environment(TEAM)
    assert (exc.value.status, exc.value.code) == (403, "e2e_not_allowed_here")


def test_the_reconcile_knows_the_identity():
    k = sr.KNOWN_E2E_STAFF[TEAM]
    assert (k.clause, k.groups, k.directory_role, k.other_groups) == (
        "ADR 0006a A10i", frozenset({"cis-content"}), "content", ())
