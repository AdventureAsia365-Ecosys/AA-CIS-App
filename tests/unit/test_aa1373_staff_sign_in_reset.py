"""AA-1373 (root ADR 0006e) — "Reset sign-in" on Platform > Staff: api/services/staff_sign_in_reset.py, the
POST /admin/platform/staff/{id}/reset-sign-in route and the notice e-mail job.

Covers every refusal (self, break-glass, the E2E owner, the E2E read-only admin, a non-owner, a password session, a
short reason, no e-mail, a disabled account, an unknown id), the happy path (Cognito stubbed: AdminSetUserMFAPreference
with the authenticator off, then AdminUserGlobalSignOut; one audit row; the view-as sessions end; the notice is
queued), the not-configured path (AccessDenied -> 503, nothing else called, one audit row ``not_configured``), a
partial failure (502, retry), and the notice e-mail's text and skip rules.
"""
from __future__ import annotations

import json
from typing import Any, Optional

import pytest
from botocore.stub import Stubber

from api.core import e2e_staff
from api.routers import admin_platform
from api.services import staff_directory as sd
from api.services import staff_sign_in_reset as reset
from services.jobs import staff_security_notice_email_job as notice
from shared import admin_limits
from tests.unit.aa854_cognito_staff import ISS
from tests.unit.test_aa816_staff_directory_writes import (  # noqa: F401 — issuer and stubbed are fixtures
    POOL, StaffDB, _client, _h, issuer, stubbed,
)

TARGET = "lost.phone@adventure.asia"
REASON = "Lost the phone with the authenticator app, confirmed by call"


class ResetDB(StaffDB):
    """StaffDB + the audit row with actor_type (10 parameters) + the notice job enqueue."""

    def __init__(self) -> None:
        super().__init__()
        self.jobs: list[dict[str, Any]] = []

    async def execute(self, sql: str, *args: Any) -> str:
        if "INSERT INTO acp_shared.audit_log" in sql and len(args) == 10:
            self.sql.append(sql)
            tenant_id, actor, action, resource_type, resource_id, details, actor_type, *_ = args
            self.audit.append({"tenant_id": tenant_id, "actor": actor, "action": action,
                               "resource_type": resource_type, "resource_id": resource_id,
                               "details": json.loads(details), "actor_type": actor_type})
            return "INSERT 0 1"
        return await super().execute(sql, *args)

    async def fetchrow(self, sql: str, *args: Any) -> Optional[dict[str, Any]]:
        if "INSERT INTO shared.job" in sql:
            self.jobs.append({"kind": args[0], "payload": json.loads(args[1]) if isinstance(args[1], str) else args[1]})
            return {"id": f"job-{len(self.jobs)}", "created": True, "inserted": True}
        if sql == sd.SQL_ACTOR:
            row = await super().fetchrow(sql, *args)
            if row is not None:
                row["email"] = self._find(args[0])["email"]
            return row
        return await super().fetchrow(sql, *args)


@pytest.fixture
def db():
    from api.core import staff_identity

    staff_identity.clear_cache()
    d = ResetDB()
    d.owner = d.add(owner=True, email="owner@adventure.asia", username="owner", role="admin")
    yield d
    staff_identity.clear_cache()


@pytest.fixture
def mail(monkeypatch):
    monkeypatch.setenv("SES_FROM_ADDRESS", "no-reply@example.test")


@pytest.fixture
def enqueued(monkeypatch):
    calls: list[dict[str, Any]] = []

    async def fake_enqueue(conn, kind, payload, **kw):
        calls.append({"kind": kind, "payload": payload, **kw})
        return f"job-{len(calls)}", True

    from shared.jobs import queue

    monkeypatch.setattr(queue, "enqueue", fake_enqueue)
    return calls


def _mfa_off(email: str = TARGET) -> dict:
    return {"UserPoolId": POOL, "Username": email,
            "SoftwareTokenMfaSettings": {"Enabled": False, "PreferredMfa": False}}


def _user(email: str = TARGET) -> dict:
    return {"UserPoolId": POOL, "Username": email}


# ── Validation helpers ───────────────────────────────────────────────────────────────────────────

def test_reason_needs_the_platform_minimum_after_cleaning():
    assert admin_limits.high_impact_reason_min() == 20
    with pytest.raises(reset.ResetRefused) as err:
        reset.require_reason("too short")
    assert (err.value.status, err.value.code) == (422, "reason_too_short")
    with pytest.raises(reset.ResetRefused):
        reset.require_reason("   ​" * 30)        # only invisible / blank characters
    with pytest.raises(reset.ResetRefused):
        reset.require_reason(None)
    assert reset.require_reason("  lost   phone\n confirmed by phone call ") == "lost phone confirmed by phone call"
    assert len(reset.require_reason("x" * 900)) == reset.REASON_MAX


def test_mask_email():
    assert reset.mask_email("Lost.Phone@adventure.asia") == "lo***@adventure.asia"
    assert reset.mask_email(None) == "" and reset.mask_email("no-at-sign") == ""


def test_only_the_two_reset_operations_can_be_called():
    cognito = reset.ResetCognito(sd.CognitoDirectory(client=_client(), pool_id=POOL))
    for op in ("AdminSetUserPassword", "AdminDeleteUser", "AdminGetUser", "AdminCreateUser", "AdminResetUserPassword"):
        with pytest.raises(RuntimeError):
            cognito._call(op, Username=TARGET)
    assert reset.COGNITO_OPERATIONS == {"AdminSetUserMFAPreference", "AdminUserGlobalSignOut"}
    client = _client()
    assert all(hasattr(client, m) for m in reset._BOTO_METHODS.values())
    # the directory writer's own allow-list does not grow
    assert "AdminSetUserMFAPreference" not in sd.COGNITO_OPERATIONS


# ── Service ──────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_happy_path_turns_the_authenticator_off_then_signs_out_and_audits_once(db, stubbed, mail, enqueued):
    directory, stub = stubbed
    uid = db.add(email=TARGET, role="admin", display_name="Lost Phone")
    db.view_as = [{"session_id": "s-1", "tenant_id": "t-1", "session_staff": uid}]
    stub.add_response("admin_set_user_mfa_preference", {}, _mfa_off())
    stub.add_response("admin_user_global_sign_out", {}, _user())
    result = await reset.reset_sign_in(db, directory, actor_id=db.owner, staff_id=uid, reason=REASON)
    assert result.outcome == "ok" and result.steps == ["disable_totp", "global_sign_out"]
    assert result.notice == "queued" and result.ended_view_as_sessions == ["s-1"]
    rows = [a for a in db.audit if a["action"] == reset.ACTION]
    assert len(rows) == 1
    row = rows[0]
    assert (row["actor"], row["resource_type"], row["resource_id"], row["actor_type"]) == (
        f"admin:{db.owner}", "staff_security", uid, "staff")
    assert row["details"]["reason"] == REASON and row["details"]["outcome"] == "ok"
    assert row["details"]["target_email_masked"] == "lo***@adventure.asia"
    assert row["details"]["password"] == "unchanged" and row["details"]["notice"] == "queued"
    assert TARGET not in json.dumps(row["details"])
    assert enqueued == [{"kind": "staff_security_notice_email", "payload": {
        "staff_id": uid, "requested_by": db.owner, "event": "reset_by_admin"},
        "idempotency_key": enqueued[0]["idempotency_key"], "max_attempts": 5, "created_by": f"admin:{db.owner}"}]
    assert db.row(uid)["is_active"] is True   # nothing else about the account changes


@pytest.mark.asyncio
async def test_no_notice_without_mail_or_for_a_non_company_address(db, stubbed, enqueued, monkeypatch):
    directory, stub = stubbed
    monkeypatch.delenv("SES_FROM_ADDRESS", raising=False)
    uid = db.add(email=TARGET, role="content")
    stub.add_response("admin_set_user_mfa_preference", {}, _mfa_off())
    stub.add_response("admin_user_global_sign_out", {}, _user())
    result = await reset.reset_sign_in(db, directory, actor_id=db.owner, staff_id=uid, reason=REASON)
    assert result.notice == "not_configured" and enqueued == []
    monkeypatch.setenv("SES_FROM_ADDRESS", "no-reply@example.test")
    e2e = db.add(email=e2e_staff.E2E_CIS_ADMIN_TEST_STAFF_EMAIL, role="admin")
    stub.add_response("admin_set_user_mfa_preference", {}, _mfa_off(e2e_staff.E2E_CIS_ADMIN_TEST_STAFF_EMAIL))
    stub.add_response("admin_user_global_sign_out", {}, _user(e2e_staff.E2E_CIS_ADMIN_TEST_STAFF_EMAIL))
    result = await reset.reset_sign_in(db, directory, actor_id=db.owner, staff_id=e2e, reason=REASON)
    assert result.notice == "not_applicable" and enqueued == []


@pytest.mark.asyncio
async def test_access_denied_means_not_configured_and_nothing_else_runs(db, stubbed, mail, enqueued):
    directory, stub = stubbed
    uid = db.add(email=TARGET, role="admin")
    stub.add_client_error("admin_set_user_mfa_preference", service_error_code="AccessDeniedException",
                          http_status_code=400, expected_params=_mfa_off())
    result = await reset.reset_sign_in(db, directory, actor_id=db.owner, staff_id=uid, reason=REASON)
    assert (result.outcome, result.steps, result.failed_step) == ("not_configured", [], "disable_totp")
    assert enqueued == [] and result.notice == "not_sent"
    rows = [a for a in db.audit if a["action"] == reset.ACTION]
    assert len(rows) == 1 and rows[0]["details"]["outcome"] == "not_configured"


@pytest.mark.asyncio
async def test_a_failed_sign_out_is_reported_and_no_notice_goes_out(db, stubbed, mail, enqueued):
    directory, stub = stubbed
    uid = db.add(email=TARGET, role="admin")
    stub.add_response("admin_set_user_mfa_preference", {}, _mfa_off())
    stub.add_client_error("admin_user_global_sign_out", service_error_code="InternalErrorException",
                          http_status_code=500, expected_params=_user())
    result = await reset.reset_sign_in(db, directory, actor_id=db.owner, staff_id=uid, reason=REASON)
    assert (result.outcome, result.steps, result.failed_step, result.error_code) == (
        "failed", ["disable_totp"], "global_sign_out", "InternalErrorException")
    assert enqueued == []
    assert [a["details"]["outcome"] for a in db.audit if a["action"] == reset.ACTION] == ["failed"]


@pytest.mark.asyncio
@pytest.mark.parametrize("case,status,code", [
    ("self", 403, "self_reset"),
    ("breakglass", 403, "breakglass"),
    ("no_email", 409, "no_email"),
    ("inactive", 409, "inactive"),
    ("short_reason", 422, "reason_too_short"),
    ("missing", 404, "not_found"),
    ("not_owner", 403, "not_owner"),
])
async def test_every_refusal_happens_before_any_cognito_call(db, stubbed, case, status, code):
    directory, stub = stubbed   # no response added: any Cognito call fails the stub
    actor, reason = db.owner, REASON
    target = db.add(email=TARGET, role="content")
    if case == "self":
        target = db.owner
    elif case == "breakglass":
        target = db.add(email="breakglass@adventure.asia", username="admin", role="admin")
    elif case == "no_email":
        target = db.add(email=None, role="content")
    elif case == "inactive":
        target = db.add(email="gone@adventure.asia", role="content", active=False)
    elif case == "short_reason":
        reason = "lost phone"
    elif case == "missing":
        target = "00000000-0000-4000-8000-000000000000"
    elif case == "not_owner":
        actor = db.add(email="plain.admin@adventure.asia", role="admin")
    with pytest.raises(sd.StaffDirectoryError) as err:
        await reset.reset_sign_in(db, directory, actor_id=actor, staff_id=target, reason=reason)
    assert (err.value.status, err.value.code) == (status, code)
    assert [a for a in db.audit if a["action"] == reset.ACTION] == []
    if case == "self":
        assert "another administrator" in err.value.detail


@pytest.mark.asyncio
async def test_the_e2e_owner_never_resets_anybody(db, stubbed, monkeypatch):
    directory, _ = stubbed
    monkeypatch.setenv("ENVIRONMENT", "dev")
    e2e_owner = db.add(owner=True, email=e2e_staff.E2E_OWNER_TEST_STAFF_EMAIL, role="admin")
    target = db.add(email=TARGET, role="content")
    with pytest.raises(sd.StaffDirectoryError) as err:
        await reset.reset_sign_in(db, directory, actor_id=e2e_owner, staff_id=target, reason=REASON)
    assert (err.value.status, err.value.code) == (403, e2e_staff.E2E_OWNER_SCOPE)


# ── Route (Cognito Bearer -> staff bearer middleware -> staff_policy) ────────────────────────────

@pytest.fixture
def api(monkeypatch, db, issuer):
    from fastapi.testclient import TestClient

    from api.main import app
    from api.routers import admin, admin_settings

    cognito = sd.CognitoDirectory(client=_client(), pool_id=POOL)
    stub = Stubber(cognito.client())
    stub.activate()
    monkeypatch.delenv("ADMIN_SECRET", raising=False)
    monkeypatch.setattr(admin, "ADMIN_SECRET", "aa816-c6-test-admin-secret")
    monkeypatch.setattr(admin_settings, "ADMIN_SECRET", "aa816-c6-test-admin-secret")
    monkeypatch.setattr(app.state, "pool", db, raising=False)
    app.dependency_overrides[sd.get_cognito] = lambda: cognito
    owner_sub = "aaaaaaaa-0000-4000-8000-00000000000a"
    db.row(db.owner).update(cognito_iss=ISS, cognito_sub=owner_sub)
    try:
        yield TestClient(app), stub, issuer.token(sub=owner_sub, email="owner@adventure.asia",
                                                  **{"cognito:groups": ["cis-admin"]})
    finally:
        app.dependency_overrides.pop(sd.get_cognito, None)
        stub.deactivate()


def _path(uid: str) -> str:
    return f"/admin/platform/staff/{uid}/reset-sign-in"


def test_route_resets_and_answers_the_row(api, db, mail, enqueued):
    client, stub, token = api
    uid = db.add(email=TARGET, role="admin")
    stub.add_response("admin_set_user_mfa_preference", {}, _mfa_off())
    stub.add_response("admin_user_global_sign_out", {}, _user())
    resp = client.post(_path(uid), headers=_h(token), json={"reason": REASON})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "ok" and body["operation"] == "reset_sign_in" and body["notice"] == "queued"
    assert body["steps"] == ["disable_totp", "global_sign_out"] and body["staff"]["id"] == uid
    stub.assert_no_pending_responses()


def test_route_answers_503_reset_not_configured(api, db):
    client, stub, token = api
    uid = db.add(email=TARGET, role="admin")
    stub.add_client_error("admin_set_user_mfa_preference", service_error_code="AccessDeniedException",
                          http_status_code=400, expected_params=_mfa_off())
    resp = client.post(_path(uid), headers=_h(token), json={"reason": REASON})
    assert resp.status_code == 503, resp.text
    assert resp.json()["status"] == "reset_not_configured" and "Nothing was changed" in resp.json()["detail"]


def test_route_answers_502_reset_failed(api, db):
    client, stub, token = api
    uid = db.add(email=TARGET, role="admin")
    stub.add_response("admin_set_user_mfa_preference", {}, _mfa_off())
    stub.add_client_error("admin_user_global_sign_out", service_error_code="TooManyRequestsException",
                          http_status_code=400, expected_params=_user())
    resp = client.post(_path(uid), headers=_h(token), json={"reason": REASON})
    assert resp.status_code == 502
    body = resp.json()
    assert body["status"] == "reset_failed" and body["failed_step"] == "global_sign_out"
    assert "press Reset sign-in again" in body["detail"]


def test_route_refuses_self_with_403_and_a_clear_reason(api, db):
    client, _, token = api
    resp = client.post(_path(db.owner), headers=_h(token), json={"reason": REASON})
    assert resp.status_code == 403 and resp.json()["detail"] == reset.SELF_RESET


def test_route_refuses_a_short_reason_and_a_missing_body(api, db):
    client, _, token = api
    uid = db.add(email=TARGET, role="admin")
    assert client.post(_path(uid), headers=_h(token), json={"reason": "short"}).status_code == 422
    assert client.post(_path(uid), headers=_h(token), json={}).status_code == 422
    assert client.post(_path(uid), headers=_h(token), json={"reason": REASON, "x": 1}).status_code == 422
    assert client.post(_path("not-a-uuid"), headers=_h(token), json={"reason": REASON}).status_code == 404


def test_route_refuses_a_password_session_and_a_non_owner(api, db, issuer):
    client, _, _ = api
    uid = db.add(email=TARGET, role="admin")
    resp = client.post(_path(uid), headers=_h(None), json={"reason": REASON})
    assert resp.status_code == 403 and "Cognito" in resp.json()["detail"]
    sub = "bbbbbbbb-0000-4000-8000-00000000000b"
    db.add(email="plain.admin@adventure.asia", role="admin", iss=ISS, sub=sub)
    token = issuer.token(sub=sub, email="plain.admin@adventure.asia", **{"cognito:groups": ["cis-admin"]})
    resp = client.post(_path(uid), headers=_h(token), json={"reason": REASON})
    assert resp.status_code == 403 and resp.json()["detail"] == "Only a platform owner can change staff accounts"


def test_the_route_is_owner_only_and_never_an_e2e_write():
    from api.core import staff_authz

    key = ("POST", "/admin/platform/staff/{staff_id}/reset-sign-in")
    assert staff_authz.POLICY[key] == staff_authz.STAFF_WRITE
    assert not e2e_staff.is_allowed_e2e_write_route(*key)
    assert any(r.path == key[1] and "POST" in r.methods for r in admin_platform.router.routes)


def test_the_e2e_read_only_admin_is_refused_by_the_route_policy():
    from api.core import staff_authz

    principal = staff_authz.StaffPrincipal(kind="staff", role="admin", perms=frozenset(staff_authz.ROLE_PERMS["admin"]),
                                           auth="cognito", is_owner=False, e2e_read_only=True)
    reason = staff_authz.denial_reason(principal, "POST", "/admin/platform/staff/{staff_id}/reset-sign-in")
    assert reason == e2e_staff.E2E_READ_ONLY


# ── Notice e-mail ────────────────────────────────────────────────────────────────────────────────

def test_notice_says_what_happened_and_what_to_do_without_secrets():
    msg = notice.render_notice(to=TARGET, display_name="Lost <b>Phone</b>", actor_name="Owner One",
                               base_url="https://admin.example.test")
    assert msg.to == TARGET and msg.subject == notice.SUBJECT
    for text in (msg.text, msg.html):
        assert "Owner One" in text and "https://admin.example.test/login" in text
        assert "https://admin.example.test/security" in text
        assert "password did not change" in text
    assert "<b>Phone</b>" not in msg.html and "&lt;b&gt;" in msg.html
    assert REASON not in msg.text


@pytest.mark.parametrize("row,reason", [
    (None, "account_not_found"),
    ({"username": "admin", "email": "admin@adventure.asia", "is_active": True}, "breakglass"),
    ({"username": "x", "email": TARGET, "is_active": False}, "account_disabled"),
    ({"username": "x", "email": e2e_staff.E2E_CIS_ADMIN_TEST_STAFF_EMAIL, "is_active": True}, "not_a_staff_address"),
    ({"username": "x", "email": TARGET, "is_active": True}, None),
])
def test_notice_skip_rules(row, reason):
    assert notice.skip_reason(row) == reason


def test_notice_kind_is_registered():
    import services.jobs  # noqa: F401
    from shared.jobs import registry

    assert notice.KIND in registry.kinds() and notice.KIND == reset.NOTICE_KIND
