"""AA-1366 — POST /auth/staff-security, the CIS API side of the self-service Security page (root ADR 0006d).

Covers: ``check`` answers who the token is and whether the person may change their sign-in settings (no audit row);
each other event writes exactly one ``staff.security.<event>`` row with the outcome, the step-up ``amr`` and only the
known short detail fields (never a secret); unknown events / missing outcome 422; a foreign or malformed token 401;
the administrator MFA switch never refuses this route (an administrator refused with ``mfa_required`` must be able to
enrol and record it); test accounts and the Preview session are refused changes. Review fixes: a step-up token from an
old sign-in (``auth_time`` over 20 minutes) is refused; only the CIS frontend server can call (the
``X-Staff-Security-Proof`` HMAC over a timestamp and the body, keyed from ``ADMIN_SECRET``, the same value as
``frontend/lib/securitySeal.ts``). No network, no AWS, no DB.
"""
from __future__ import annotations

import json
import time
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

import api.main as main_mod
from api.core import identity_config, password_policy, staff_identity, staff_mfa, staff_security
from api.main import app, get_pool
from api.routers.auth_staff_security import get_security_pool
from tests.unit.aa854_cognito_staff import DROP, ISS, SUB, Directory, install_issuer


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


ADMIN_SECRET = "test-admin-secret"


class _PoolClient:
    """A fake cognito-idp client: DescribeUserPool answers the pool's password rules (S304 follow-up)."""

    def __init__(self, answer=None, error=None):
        self.answer = answer
        self.error = error
        self.calls = 0

    def describe_user_pool(self, UserPoolId):  # noqa: N803 — boto3 keyword
        self.calls += 1
        if self.error is not None:
            raise self.error
        return self.answer


POOL_RULES = {"UserPool": {"Id": "us-west-1_example", "Policies": {"PasswordPolicy": {
    "MinimumLength": 16, "RequireUppercase": True, "RequireLowercase": True, "RequireNumbers": True,
    "RequireSymbols": True, "TemporaryPasswordValidityDays": 7}}, "LambdaConfig": {}}}


@pytest.fixture
def pool_client(monkeypatch):
    fake = _PoolClient(answer=POOL_RULES)
    monkeypatch.setattr(password_policy, "_reader", password_policy.PolicyReader(client=fake, pool_id="us-west-1_example"))
    return fake


@pytest.fixture
def client(directory, issuer, pool_client, monkeypatch):
    monkeypatch.setenv("ADMIN_SECRET", ADMIN_SECRET)
    return TestClient(app)


# The Security page's step-up sign-in carries the self-service scope; the everyday session does not.
STEP_UP_SCOPE = "openid email profile aws.cognito.signin.user.admin"
EVERYDAY_SCOPE = "openid email profile"


def _tok(issuer, **claims):
    claims.setdefault("scope", STEP_UP_SCOPE)
    return issuer.token(**claims)


def _post(client, proof=True, **body):
    """POST like the BFF: the exact body bytes and their proof (``proof`` False = no header, a str = that header)."""
    raw = json.dumps(body).encode()
    headers = {"Content-Type": "application/json"}
    if proof is True:
        headers["X-Staff-Security-Proof"] = staff_security.bff_proof(
            staff_security.bff_proof_key(ADMIN_SECRET), raw, int(time.time()))
    elif isinstance(proof, str):
        headers["X-Staff-Security-Proof"] = proof
    return client.post("/auth/staff-security", content=raw, headers=headers)


def test_check_answers_who_and_allowed_without_a_row(client, directory, issuer, rows):
    uid = directory.add(role="admin", iss=ISS, sub=SUB)
    res = _post(client, token=_tok(issuer), event="check")
    assert res.status_code == 200, res.text
    assert res.json() == {"admin_id": uid, "recorded": False, "email": "staff@adventure.asia",
                          "display_name": "Staff One", "allowed": True, "reason": None,
                          "password_policy": {"min_length": 16, "require_uppercase": True, "require_lowercase": True,
                                              "require_numbers": True, "require_symbols": True}}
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


# ── Review fixes: freshness of the step-up sign-in, and the BFF-to-API proof ───────────────────────────────────────

def test_step_up_from_an_old_sign_in_is_refused(client, directory, issuer, rows):
    directory.add(role="admin", iss=ISS, sub=SUB)
    now = int(time.time())
    old = _tok(issuer, auth_time=now - staff_security.STEP_UP_AUTH_AGE_S - 5)
    for body in ({"event": "check"}, {"event": "totp_enrolled", "outcome": "ok"}):
        res = _post(client, token=old, **body)
        assert res.status_code == 403, res.text
        assert res.json()["detail"] == staff_security.STEP_UP_REQUIRED
    missing = _tok(issuer, auth_time=DROP)
    assert _post(client, token=missing, event="check").status_code == 403
    assert rows == []
    recent = _tok(issuer, auth_time=now - staff_security.STEP_UP_AUTH_AGE_S + 60)
    assert _post(client, token=recent, event="check").status_code == 200


def test_signed_in_recently_bounds():
    from tests.unit.test_identity_verifier import LocalIssuer
    iss = LocalIssuer(ISS)
    now = 1_800_000_000
    assert staff_security.signed_in_recently(iss.token(auth_time=now), now=now)
    assert staff_security.signed_in_recently(iss.token(auth_time=now - staff_security.STEP_UP_AUTH_AGE_S), now=now)
    assert not staff_security.signed_in_recently(
        iss.token(auth_time=now - staff_security.STEP_UP_AUTH_AGE_S - 1), now=now)
    assert not staff_security.signed_in_recently(iss.token(auth_time=now + 3600), now=now)  # minted in the future
    assert not staff_security.signed_in_recently(iss.token(auth_time="soon"), now=now)
    assert not staff_security.signed_in_recently(iss.token(auth_time=True), now=now)
    assert not staff_security.signed_in_recently("not-a-jwt", now=now)


def test_a_request_without_the_bff_proof_writes_nothing(client, directory, issuer, rows):
    directory.add(role="admin", iss=ISS, sub=SUB)
    token = _tok(issuer)
    # a person holding a valid step-up token posts directly: no proof
    res = _post(client, proof=False, token=token, event="totp_removed", outcome="ok")
    assert res.status_code == 401 and res.json()["detail"] == "bff_proof_required"
    # a guessed or stale proof
    raw_ts = int(time.time())
    assert _post(client, proof=f"{raw_ts}.{'0' * 64}", token=token, event="check").status_code == 403
    stale = staff_security.bff_proof(staff_security.bff_proof_key(ADMIN_SECRET),
                                     json.dumps({"token": token, "event": "check"}).encode(),
                                     raw_ts - staff_security.BFF_PROOF_WINDOW_S - 5)
    assert _post(client, proof=stale, token=token, event="check").status_code == 403
    assert _post(client, proof="garbage", token=token, event="check").status_code == 401
    assert _post(client, proof="abc.def", token=token, event="check").status_code == 403
    assert rows == []


def test_the_proof_is_bound_to_the_body(client, directory, issuer, rows):
    directory.add(role="admin", iss=ISS, sub=SUB)
    token = _tok(issuer)
    signed = json.dumps({"token": token, "event": "check"}).encode()
    proof = staff_security.bff_proof(staff_security.bff_proof_key(ADMIN_SECRET), signed, int(time.time()))
    # the same proof on another body (a forged event) is refused
    res = _post(client, proof=proof, token=token, event="totp_removed", outcome="ok")
    assert res.status_code == 403 and res.json()["detail"] == "bff_proof_invalid"
    assert rows == []


def test_the_proof_needs_the_server_secret(client, directory, issuer, rows, monkeypatch):
    directory.add(role="admin", iss=ISS, sub=SUB)
    token = _tok(issuer)
    monkeypatch.delenv("ADMIN_SECRET", raising=False)
    res = _post(client, token=token, event="check")
    assert res.status_code == 503 and res.json()["detail"] == "bff_proof_not_configured"
    monkeypatch.setenv("ADMIN_SECRET", "another-secret")
    assert _post(client, token=token, event="check").status_code == 403
    assert staff_security.bff_proof_key("") is None and staff_security.bff_proof_key(None) is None


def test_proof_matches_the_bff_value():
    # The same inputs give the same header in frontend/lib/securitySeal.ts (lib/security.test.mjs pins this vector).
    key = staff_security.bff_proof_key("test-admin-secret")
    assert key.hex() == "d270b2ab4fb5fc8e6d4663c6fa36f532539611e2e3d209fd2f2ee044230d00fa"
    assert staff_security.bff_proof(key, b'{"token":"t","event":"check"}', 1700000000) == (
        "1700000000.c5b423457fe33f2c860e25300f894c8f6490e5a476190bd2b6f7c4b5266c0fb4")


# ── S304 follow-up: the pool's password rules in the check answer ─────────────────────────────────────────────────


def test_check_reads_the_pool_rules_once_and_keeps_them(client, directory, issuer, rows, pool_client):
    directory.add(role="admin", iss=ISS, sub=SUB)
    for _ in range(3):
        assert _post(client, token=_tok(issuer), event="check").json()["password_policy"]["min_length"] == 16
    assert pool_client.calls == 1


def test_check_without_the_grant_answers_null_rules_and_tries_again(client, directory, issuer, rows, pool_client):
    from botocore.exceptions import ClientError

    directory.add(role="admin", iss=ISS, sub=SUB)
    pool_client.error = ClientError({"Error": {"Code": "AccessDeniedException", "Message": "no"}}, "DescribeUserPool")
    res = _post(client, token=_tok(issuer), event="check")
    assert res.status_code == 200, res.text
    assert res.json()["password_policy"] is None and res.json()["allowed"] is True
    pool_client.error = None  # the grant applied: the next status read gets the rules, no restart
    assert _post(client, token=_tok(issuer), event="check").json()["password_policy"]["require_symbols"] is True
    assert pool_client.calls == 2


def test_events_other_than_check_never_read_the_pool(client, directory, issuer, rows, pool_client):
    directory.add(role="admin", iss=ISS, sub=SUB)
    res = _post(client, token=_tok(issuer), event="password_changed", outcome="ok", detail={"step": "password"})
    assert res.status_code == 200, res.text
    assert "password_policy" not in res.json() or res.json()["password_policy"] is None
    assert pool_client.calls == 0


@pytest.mark.parametrize("answer, expected", [
    (POOL_RULES, password_policy.PasswordPolicy(16, True, True, True, True)),
    ({"UserPool": {"Policies": {"PasswordPolicy": {"MinimumLength": 8}}}},
     password_policy.PasswordPolicy(8, False, False, False, False)),
    ({"UserPool": {"Policies": {"PasswordPolicy": {"MinimumLength": 0}}}}, None),
    ({"UserPool": {"Policies": {"PasswordPolicy": {"MinimumLength": True}}}}, None),
    ({"UserPool": {"Policies": {"PasswordPolicy": {"MinimumLength": "16"}}}}, None),
    ({"UserPool": {"Policies": {}}}, None),
    ({"UserPool": {}}, None),
    ({}, None),
    (None, None),
])
def test_parse_policy(answer, expected):
    assert password_policy.parse_policy(answer) == expected


def test_reader_keeps_only_the_rules_and_does_not_keep_an_answer_without_them():
    fake = _PoolClient(answer={"UserPool": {"Policies": {}}})
    reader = password_policy.PolicyReader(client=fake, pool_id="us-west-1_example")
    assert reader.read() is None and reader.read() is None
    assert fake.calls == 2
    fake.answer = POOL_RULES
    policy = reader.read()
    assert policy.as_dict() == {"min_length": 16, "require_uppercase": True, "require_lowercase": True,
                                "require_numbers": True, "require_symbols": True}
    assert reader.read() is policy and fake.calls == 3


def test_get_policy_never_raises(monkeypatch):
    import asyncio

    class Broken(password_policy.PolicyReader):
        def read(self):
            raise RuntimeError("boom")

    monkeypatch.setattr(password_policy, "_reader", Broken())
    assert asyncio.run(password_policy.get_policy()) is None
