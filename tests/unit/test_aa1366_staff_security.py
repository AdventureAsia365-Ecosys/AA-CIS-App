"""AA-1366 — POST /auth/staff-security, the CIS API side of the self-service Security page (root ADR 0006d).

Covers: ``check`` answers who the token is and whether the person may change their sign-in settings (no audit row);
each other event writes exactly one ``staff.security.<event>`` row with the outcome, the step-up ``amr`` and only the
known short detail fields (never a secret); unknown events / missing outcome 422; a foreign or malformed token 401;
the administrator MFA switch never refuses this route (an administrator refused with ``mfa_required`` must be able to
enrol and record it); test accounts and the Preview session are refused changes. No network, no AWS, no DB.
"""
from __future__ import annotations

from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

import api.main as main_mod
from api.core import identity_config, staff_identity, staff_mfa, staff_security
from api.main import app, get_pool
from api.routers.auth_staff_security import get_security_pool
from tests.unit.aa854_cognito_staff import ISS, SUB, Directory, install_issuer


@pytest.fixture
def directory():
    d = Directory()
    app.dependency_overrides[get_pool] = lambda: d
    app.dependency_overrides[get_security_pool] = lambda: d
    yield d
    app.dependency_overrides.pop(get_pool, None)
    app.dependency_overrides.pop(get_security_pool, None)


@pytest.fixture
def issuer(monkeypatch):
    monkeypatch.delenv("LEGACY_ADMIN_LOGIN_ENABLED", raising=False)
    iss, _ = install_issuer()
    main_mod._staff_state_cache.clear()
    staff_mfa.clear_log_throttle()
    yield iss
    identity_config.reset_cis_staff_verifier()
    staff_identity.clear_cache()
    main_mod._staff_state_cache.clear()


@pytest.fixture
def rows(monkeypatch):
    written: list[dict] = []

    async def fake_write(conn, **row):
        written.append(row)

    import services.acp_shared.audit_log as audit_log

    monkeypatch.setattr(audit_log, "write_audit_log", fake_write)
    return written


@pytest.fixture
def client(directory, issuer):
    return TestClient(app)


# The Security page's step-up sign-in carries the self-service scope; the everyday session does not.
STEP_UP_SCOPE = "openid email profile aws.cognito.signin.user.admin"
EVERYDAY_SCOPE = "openid email profile"


def _tok(issuer, **claims):
    claims.setdefault("scope", STEP_UP_SCOPE)
    return issuer.token(**claims)


def _post(client, **body):
    return client.post("/auth/staff-security", json=body)


def test_check_answers_who_and_allowed_without_a_row(client, directory, issuer, rows):
    uid = directory.add(role="admin", iss=ISS, sub=SUB)
    res = _post(client, token=_tok(issuer), event="check")
    assert res.status_code == 200, res.text
    assert res.json() == {"admin_id": uid, "recorded": False, "email": "staff@adventure.asia",
                          "display_name": "Staff One", "allowed": True, "reason": None}
    assert rows == []


def test_each_event_writes_one_row_with_outcome_amr_and_clean_detail(client, directory, issuer, rows):
    uid = directory.add(role="admin", iss=ISS, sub=SUB)
    token = _tok(issuer, amr=["pwd", "otp", "mfa"])
    res = _post(client, token=token, event="totp_enrolled", outcome="ok",
                detail={"step": "finish", "password": "Never-In-The-Row-1!", "code": "123456", "secret": "ABCD"})
    assert res.status_code == 200, res.text
    assert res.json()["recorded"] is True and res.json()["admin_id"] == uid
    assert len(rows) == 1
    row = rows[0]
    assert row["action"] == "staff.security.totp_enrolled"
    assert row["actor"] == f"admin:{uid}" and row["actor_type"] == "staff"
    assert row["resource_type"] == "staff_security" and row["resource_id"] == uid
    assert row["tenant_id"] is None
    assert row["details"] == {"event": "totp_enrolled", "outcome": "ok", "role": "admin", "is_owner": False,
                              "client_id": row["details"]["client_id"], "amr": ["pwd", "otp", "mfa"],
                              "step": "finish"}
    flat = repr(row)
    for secret in ("Never-In-The-Row-1!", "123456", "ABCD"):
        assert secret not in flat


def test_refused_code_is_recorded(client, directory, issuer, rows):
    directory.add(role="content", iss=ISS, sub=SUB)
    token = _tok(issuer, **{"cognito:groups": ["cis-content"], "amr": ["email_otp"]})
    res = _post(client, token=token, event="totp_code_refused", outcome="refused",
                detail={"cognito_error": "CodeMismatchException"})
    assert res.status_code == 200, res.text
    assert rows[0]["action"] == "staff.security.totp_code_refused"
    assert rows[0]["details"]["outcome"] == "refused"
    assert rows[0]["details"]["cognito_error"] == "CodeMismatchException"
    assert rows[0]["details"]["amr"] == ["email_otp"]


def test_unknown_event_and_missing_outcome_are_422(client, directory, issuer, rows):
    directory.add(role="admin", iss=ISS, sub=SUB)
    assert _post(client, token=_tok(issuer), event="drop_table").status_code == 422
    assert _post(client, token=_tok(issuer), event="password_changed").status_code == 422
    assert _post(client, token=_tok(issuer), event="password_changed", outcome="maybe").status_code == 422
    assert rows == []


def test_foreign_or_malformed_token_is_401(client, directory, issuer, rows):
    directory.add(role="admin", iss=ISS, sub=SUB)
    assert _post(client, token="not-a-jwt", event="check").status_code == 401
    assert _post(client, token=_tok(issuer, iss="https://elsewhere.example"), event="check").status_code == 401
    assert rows == []


def test_everyday_session_token_is_403_and_writes_no_row(client, directory, issuer, rows):
    directory.add(role="admin", iss=ISS, sub=SUB)
    everyday = _tok(issuer, scope=EVERYDAY_SCOPE, amr=["email_otp"])
    default_session = issuer.token()  # the test issuer's default scope is the everyday one
    for token in (everyday, default_session):
        for body in ({"event": "check"}, {"event": "totp_enrolled", "outcome": "ok"},
                     {"event": "password_changed", "outcome": "ok"}, {"event": "totp_removed", "outcome": "ok"}):
            res = _post(client, token=token, **body)
            assert res.status_code == 403, (body, res.text)
            assert res.json()["detail"] == staff_security.STEP_UP_REQUIRED
    assert rows == []
    # the same person's step-up token is accepted
    assert _post(client, token=_tok(issuer), event="check").status_code == 200


def test_token_scopes_reads_the_scope_claim(issuer):
    assert staff_security.SELF_SERVICE_SCOPE in staff_security.token_scopes(_tok(issuer))
    assert staff_security.token_scopes(_tok(issuer, scope=EVERYDAY_SCOPE)) == ("openid", "email", "profile")
    assert staff_security.token_scopes("not-a-jwt") == ()
    assert staff_security.token_scopes(None) == ()


def test_unknown_staff_member_is_refused(client, directory, issuer, rows):
    res = _post(client, token=_tok(issuer), event="totp_enrolled", outcome="ok")
    assert res.status_code == 401
    assert rows == []


def test_admin_mfa_switch_never_refuses_this_route(client, directory, issuer, rows, monkeypatch):
    directory.add(role="admin", iss=ISS, sub=SUB)
    monkeypatch.setattr(staff_mfa, "required", lambda: True)
    token = _tok(issuer, amr=["email_otp"])
    # the ordinary session check refuses the administrator ...
    assert client.post("/auth/verify-admin", json={"token": token}).json()["detail"] == "mfa_required"
    # ... the Security page still answers and records, so the person can enrol
    assert _post(client, token=token, event="check").json()["allowed"] is True
    assert _post(client, token=token, event="totp_enrolled", outcome="ok").status_code == 200
    assert len(rows) == 1


def _identity(**kw):
    base = staff_identity.StaffIdentity(admin_id="a1", username="u", role="admin", db_role="admin", email="x@y",
                                        display_name=None, iss=ISS, sub=SUB, client_id="c")
    return replace(base, **kw)


def test_test_accounts_and_preview_may_not_change():
    assert staff_security.may_change(_identity()) == (True, None)
    assert staff_security.may_change(_identity(e2e_read_only=True)) == (False, staff_security.REASON_TEST_ACCOUNT)
    assert staff_security.may_change(_identity(e2e_owner=True)) == (False, staff_security.REASON_TEST_ACCOUNT)
    assert staff_security.may_change(_identity(preview=True, role="viewer")) == (False, staff_security.REASON_PREVIEW)


def test_clean_detail_keeps_known_short_strings_only():
    assert staff_security.clean_detail(None) == {}
    assert staff_security.clean_detail({"reason": "x" * 500, "step": 3, "other": "y"}) == {"reason": "x" * 120}


def test_every_event_is_documented_and_has_the_prefix():
    for event, text in staff_security.EVENTS.items():
        assert len(f"{staff_security.ACTION_PREFIX}{event}") <= 64  # acp_shared.audit_log.action varchar(64)
        assert text and text[0].islower()
    assert staff_security.CHECK not in staff_security.EVENTS
