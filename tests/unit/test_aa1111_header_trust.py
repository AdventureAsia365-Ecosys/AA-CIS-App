"""AA-1111 SA-04 (S303): the main admin secret no longer lets its holder claim a staff role or an actor by header.

Before: X-Admin-Secret + ``x-admin-role: admin`` (+ any ``x-admin-user-id``) was a full admin from anywhere that could
reach the API ("header trust", ADR 0006 phase 1). The legacy password login has been off since AA-816 S2, so nothing
legitimate sends that pair any more: the BFF sends the Cognito Bearer on staff paths, CI and the ops Lambda send the
secret alone (the machine, MACHINE_ROUTES).

Now, with the legacy login rollback switch off (the deployed default):
- the staff bearer middleware refuses main secret + x-admin-role or x-admin-user-id on a staff path, 403
  ``staff_header_trust_disabled``, before the rate limiter, the audit middleware or the route;
- staff_authz._enforce refuses the same request again (defence in depth for a router reached without the middleware);
- the secret alone stays the machine; a Cognito Bearer still has those headers rewritten from the verified token; the
  Preview credential is still capped at the viewer; a non-staff path is untouched;
- LEGACY_ADMIN_LOGIN_ENABLED=true brings header trust back (one task-definition change is the whole rollback).
Every test carries the ``real_header_trust`` marker (the conftest keeps header trust on for the older tests).
No network, no AWS, no DB.
"""
from __future__ import annotations

from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient
from starlette.requests import Request
from structlog.testing import capture_logs

from api.core import identity_config, staff_authz, staff_credential, staff_header_trust, staff_identity
from api.main import app as real_app
from api.middleware import rate_limit
from api.middleware.staff_bearer import StaffBearerMiddleware
from api.routers import admin, admin_settings
from tests.unit.aa854_cognito_staff import ISS, SUB, Directory, install_issuer

pytestmark = pytest.mark.real_header_trust

SECRET = "aa1111-sa04-main-admin-secret"
PREVIEW = "aa1111-sa04-preview-credential"
USER = "22222222-2222-2222-2222-222222222222"
REFUSED = {"detail": staff_header_trust.HEADER_TRUST_DISABLED}


@pytest.fixture
def issuer():
    iss, _ = install_issuer()
    yield iss
    identity_config.reset_cis_staff_verifier()
    staff_identity.clear_cache()


@pytest.fixture
def pool():
    return Directory()


@pytest.fixture
def client(monkeypatch, pool, issuer):
    monkeypatch.delenv("LEGACY_ADMIN_LOGIN_ENABLED", raising=False)
    monkeypatch.setenv("ADMIN_SECRET", SECRET)
    monkeypatch.setattr(admin, "ADMIN_SECRET", SECRET)
    monkeypatch.setattr(admin_settings, "ADMIN_SECRET", SECRET)
    monkeypatch.setattr(real_app.state, "pool", pool, raising=False)
    monkeypatch.setattr(rate_limit, "track_api_call", AsyncMock())
    monkeypatch.setattr("services.acp_shared.audit_log.write_audit_log", AsyncMock())
    monkeypatch.setenv("AWS_EXECUTION_ENV", "AWS_ECS_FARGATE")   # the deployed-API signal: Preview read enabled
    staff_credential.reset_preview_cache(lambda: PREVIEW)
    yield TestClient(real_app)
    staff_credential.reset_preview_cache(staff_credential._fetch_preview_secret)


def _main(**extra: str) -> dict:
    return {"X-Admin-Secret": SECRET, **extra}


def test_header_trust_is_off_by_default(monkeypatch):
    monkeypatch.delenv("LEGACY_ADMIN_LOGIN_ENABLED", raising=False)
    assert staff_header_trust.header_trust_enabled() is False


@pytest.mark.parametrize("extra", [
    {"x-admin-role": "admin"},
    {"x-admin-role": "admin", "x-admin-user-id": USER},
    {"x-admin-user-id": USER},
    {"x-admin-role": "viewer"},
])
def test_main_secret_with_an_identity_header_is_refused_before_the_route(client, pool, extra):
    with capture_logs() as logs:
        res = client.get("/admin/platform/staff", headers=_main(**extra))
    assert res.status_code == 403 and res.json() == REFUSED
    refused = [e for e in logs if e["event"] == "staff_bearer_refused"]
    assert refused and refused[0]["reason"] == staff_header_trust.HEADER_TRUST_DISABLED


def test_a_machine_route_with_a_forged_actor_is_refused_too(client, monkeypatch):
    from services.jobs import retention_job

    schedule = AsyncMock(return_value={"enqueued": [], "skipped": []})
    monkeypatch.setattr(retention_job, "schedule_all", schedule)
    res = client.post("/admin/job-runner/retention/schedule", headers=_main(**{"x-admin-user-id": USER}))
    assert res.status_code == 403 and res.json() == REFUSED
    schedule.assert_not_awaited()


def test_the_secret_alone_is_still_the_machine(client, monkeypatch):
    from services.jobs import retention_job

    monkeypatch.setattr(retention_job, "schedule_all", AsyncMock(return_value={"enqueued": [], "skipped": []}))
    assert client.post("/admin/job-runner/retention/schedule", headers=_main()).status_code == 200
    # ... and only on MACHINE_ROUTES (unchanged): a staff-only route refuses the machine.
    res = client.get("/admin/platform/staff", headers=_main())
    assert res.status_code == 403 and res.json()["detail"].startswith("This route needs a staff role")


def test_a_cognito_bearer_with_forged_headers_runs_as_its_verified_role(client, pool, issuer):
    uid = pool.add(iss=ISS, sub=SUB)
    forged = {"x-admin-role": "admin", "x-admin-user-id": USER}
    headers = {"Authorization": f"Bearer {issuer.token(**{'cognito:groups': ['cis-content']})}", **forged}
    res = client.get("/admin/platform/staff", headers=headers)
    # The Cognito groups decide (content lacks staff.read): neither refused for header trust nor admin by header.
    assert res.status_code == 403 and res.json()["detail"] != staff_header_trust.HEADER_TRUST_DISABLED
    assert uid


def test_the_preview_credential_is_still_capped_at_the_viewer(client):
    res = client.get("/admin/platform/staff", headers={"X-Admin-Secret": PREVIEW, "x-admin-role": "admin",
                                                       "x-admin-user-id": USER})
    assert res.status_code == 403
    assert res.json()["detail"] == "Role 'viewer' lacks the 'staff.read' permission"


@pytest.mark.parametrize("flag", ["true", "1", "on"])
def test_the_legacy_login_rollback_brings_header_trust_back(client, pool, monkeypatch, flag):
    monkeypatch.setenv("LEGACY_ADMIN_LOGIN_ENABLED", flag)
    pool.add()
    assert client.get("/admin/platform/staff", headers=_main(**{"x-admin-role": "admin"})).status_code == 200


# ── The middleware alone: staff paths only ───────────────────────────────────────────────────────

async def _ok(scope, receive, send):
    await send({"type": "http.response.start", "status": 204, "headers": []})
    await send({"type": "http.response.body", "body": b""})


@pytest.fixture
def bare(monkeypatch):
    monkeypatch.delenv("LEGACY_ADMIN_LOGIN_ENABLED", raising=False)
    monkeypatch.setenv("ADMIN_SECRET", SECRET)
    monkeypatch.setattr(admin, "ADMIN_SECRET", SECRET)
    staff_credential.reset_preview_cache(lambda: None)
    yield TestClient(StaffBearerMiddleware(_ok))
    staff_credential.reset_preview_cache(staff_credential._fetch_preview_secret)


@pytest.mark.parametrize("path, status", [
    ("/admin/anything", 403),
    ("/v1/pipeline/sources", 403),
    ("/v1/tours/00000000-0000-0000-0000-000000000000/full", 204),   # not a staff path: untouched
    ("/health", 204),
])
def test_only_staff_paths_refuse(bare, path, status):
    assert bare.get(path, headers=_main(**{"x-admin-role": "admin"})).status_code == status


@pytest.mark.parametrize("headers", [
    {"X-Admin-Secret": "wrong", "x-admin-role": "admin"},   # not the main secret: the route's own check answers
    {"x-admin-role": "admin"},                               # no secret at all: same
    _main(),                                                 # the machine
])
def test_requests_without_the_main_secret_pair_pass_through(bare, headers):
    assert bare.get("/admin/anything", headers=headers).status_code == 204


# ── Defence in depth: staff_authz._enforce ──────────────────────────────────────────────────────

def _request(headers: dict) -> Request:
    raw = [(k.lower().encode(), v.encode()) for k, v in headers.items()]
    return Request({"type": "http", "method": "GET", "path": "/admin/x", "headers": raw, "query_string": b""})


def test_enforce_refuses_a_header_claim_without_a_verified_principal(monkeypatch):
    monkeypatch.delenv("LEGACY_ADMIN_LOGIN_ENABLED", raising=False)
    request = _request(_main(**{"x-admin-role": "admin"}))
    principal = staff_authz.principal_from_role("admin", None)
    assert staff_header_trust.refusal(request, principal) == staff_header_trust.HEADER_TRUST_DISABLED
    with pytest.raises(Exception) as exc:
        staff_authz._enforce(request, "admin")
    assert getattr(exc.value, "status_code", None) == 403
    assert getattr(exc.value, "detail", None) == staff_header_trust.HEADER_TRUST_DISABLED


def test_enforce_lets_a_verified_cognito_principal_and_the_machine_through(monkeypatch):
    monkeypatch.delenv("LEGACY_ADMIN_LOGIN_ENABLED", raising=False)

    class _Identity:
        auth = "cognito"
        is_owner = False
        e2e_read_only = False

    cognito = staff_authz.principal_from_role("admin", _Identity())
    assert staff_header_trust.refusal(_request(_main(**{"x-admin-role": "admin"})), cognito) is None
    assert staff_header_trust.refusal(_request(_main()), staff_authz.MACHINE) is None
