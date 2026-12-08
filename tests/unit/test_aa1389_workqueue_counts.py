"""AA-1389 — GET /workqueue/v1/counts (root ADR 0025 decision 6, contract workqueue.counts.v1): the CIS serve route of
the cross-app open-item counts. Negative tests for the threats of ADR 0025 6.8 that live on the serving side (T1b
self-service scope, T2 no outbound call, T3 identity from the token only, T4 audience, T5 same tiles as My work, T6 no
parameters, T7 no writes, T10 view-as, T12 limits, T14 logs, T16 no CORS, T17 switches) and the 6.9 tests 1, 8, 9, 11,
12 for this side. No network, no AWS, no DB: a local WORKFORCE issuer and a fake directory that records every SQL.
"""
from __future__ import annotations

import dataclasses
import json
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator
from structlog.testing import capture_logs

from api.core import identity_config, staff_identity, staff_mfa, workqueue_identity
from api.core.identity_verifier import IssuerConfig, MultiIssuerVerifier
from api.core.learn_identity import DEV_ACADEMY_WEB_CLIENT_ID
from api.core.staff_authz import ROLE_PERMS
from api.main import app
from api.routers import admin_my_work, workqueue
from api.services import workqueue_counts as wc
from tests.unit.aa854_cognito_staff import CIS_ADMIN, BREAKGLASS, ISS, SUB, Directory, StaffIssuer
from tests.unit.test_identity_verifier import FakeFetcher, LocalIssuer

ROOT = Path(__file__).resolve().parents[2]
BOOKING = workqueue_identity.DEV_BOOKING_STAFF_CLIENT_ID
CRM = workqueue_identity.DEV_CRM_STAFF_CLIENT_ID
PATH = "/workqueue/v1/counts"
WRITE_WORDS = ("insert ", "update ", "delete ", "merge ", "copy ", "create ", "alter ", "drop ", "truncate ", "grant ")


class SpyDirectory(Directory):
    """The fake directory, plus the business-owner read and the counting connection (transactions recorded)."""

    def __init__(self) -> None:
        super().__init__()
        self.owner = False
        self.tx: list[dict] = []

    async def fetchval(self, sql: str, *args: Any) -> Any:
        if sql == workqueue.BUSINESS_OWNER_SQL:
            self.sql.append(sql)
            return self.owner
        return await super().fetchval(sql, *args)

    async def execute(self, sql: str, *args: Any) -> str:
        if sql.startswith("SET LOCAL statement_timeout"):
            self.sql.append(sql)
            return "SET"
        return await super().execute(sql, *args)

    def transaction(self, readonly: bool = False):
        spy = self

        @asynccontextmanager
        async def _tx():
            spy.tx.append({"readonly": readonly})
            yield

        return _tx()


@pytest.fixture
def env(monkeypatch):
    issuer = StaffIssuer(ISS)
    other_pool = LocalIssuer("https://cognito-idp.us-west-1.amazonaws.com/us-west-1_Partner0")
    fetcher = FakeFetcher(issuer, other_pool)
    workqueue_identity.set_workqueue_verifier(
        MultiIssuerVerifier([workqueue_identity.workqueue_issuer_config()], fetcher))
    identity_config._verifier = MultiIssuerVerifier(
        [IssuerConfig(issuer=ISS, client_ids=frozenset({CIS_ADMIN, BREAKGLASS}), name="workforce")], fetcher)
    staff_identity.clear_cache()
    wc.LIMITER.clear()
    monkeypatch.setenv("ENVIRONMENT", "test")
    directory = SpyDirectory()
    monkeypatch.setattr(app.state, "pool", directory, raising=False)
    counted: list[str] = []

    def fake_tiles(perms, role=None, *, is_business_owner=False):
        def counter(key):
            async def _count(conn, viewer):
                counted.append(key)
                return {"count": 4, "oldest_at": None}
            return _count
        return [dataclasses.replace(t, count=counter(t.key))
                for t in admin_my_work.tiles_for(perms, role, is_business_owner=is_business_owner)]

    monkeypatch.setattr(wc, "tiles_for", fake_tiles)
    yield issuer, other_pool, directory, counted
    workqueue_identity.set_workqueue_verifier(None)
    identity_config.reset_cis_staff_verifier()
    staff_identity.clear_cache()
    wc.LIMITER.clear()


def _get(token: str | None = None, path: str = PATH, **headers: str):
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    return TestClient(app).get(path, headers=headers)


def _peer(issuer, client: str = BOOKING, groups=("cis-content_lead", "booking-sales"), **claims) -> str:
    return issuer.token(client_id=client, **{"cognito:groups": list(groups)}, **claims)


# ── the happy path and the contract ─────────────────────────────────────────────────────────────────────────────

def _contract_validator() -> Draft202012Validator:
    doc = yaml.safe_load((ROOT / "docs/contracts/workqueue.counts.v1.openapi.yaml").read_text())
    schemas = doc["components"]["schemas"]
    schema = {"$defs": schemas, **schemas["WorkqueueCounts"]}
    text = json.dumps(schema).replace("#/components/schemas/", "#/$defs/")
    return Draft202012Validator(json.loads(text))


@pytest.mark.parametrize("client", [BOOKING, CRM])
def test_a_peer_staff_token_gets_its_cis_queues(env, client):
    issuer, _, directory, counted = env
    directory.add(role="content_lead", iss=ISS, sub=SUB)
    res = _get(_peer(issuer, client), Origin="https://aa-cis.example")   # T16: no CORS answer for any origin
    assert res.status_code == 200, res.text
    assert res.headers["cache-control"] == "no-store"
    assert "access-control-allow-origin" not in res.headers  # T16 (a deployed task has no CORS at all, AA-876)
    body = res.json()
    assert body["contract"] == "workqueue.counts.v1" and body["app"] == "cis" and body["access"] == "granted"
    keys = [q["key"] for q in body["queues"]]
    expected = [t.key for t in admin_my_work.tiles_for(ROLE_PERMS["content_lead"], "content_lead")]  # = My work
    assert keys == expected and counted == expected
    assert all(q["counted"] == 4 and q["late"] is None and q["due_today"] is None for q in body["queues"])
    assert not list(_contract_validator().iter_errors(body))


def test_the_business_owner_never_gets_the_platform_queue(env):
    issuer, _, directory, _ = env
    directory.add(role="admin", iss=ISS, sub=SUB)
    directory.owner = True
    body = _get(_peer(issuer, groups=("cis-admin", "booking-admin"), amr=["pwd", "otp"])).json()
    assert body["access"] == "granted" and "ops_open_problems" not in [q["key"] for q in body["queues"]]
    directory.owner = False
    wc.LIMITER.clear()
    body = _get(_peer(issuer, groups=("cis-admin", "booking-admin"), amr=["pwd", "otp"])).json()
    assert "ops_open_problems" in [q["key"] for q in body["queues"]]


def test_a_counter_that_fails_answers_unavailable_not_zero(env, monkeypatch):
    issuer, _, directory, _ = env
    directory.add(role="content_lead", iss=ISS, sub=SUB)
    import asyncpg

    real = wc.tiles_for

    def failing(perms, role=None, *, is_business_owner=False):
        tiles = real(perms, role, is_business_owner=is_business_owner)

        async def boom(conn, viewer):
            raise asyncpg.QueryCanceledError("canceling statement due to statement timeout")
        return [dataclasses.replace(tiles[0], count=boom), *tiles[1:]]

    monkeypatch.setattr(wc, "tiles_for", failing)
    body = _get(_peer(issuer)).json()
    first = body["queues"][0]
    assert first["available"] is False and first["counted"] is None
    assert all(q["available"] for q in body["queues"][1:])


# ── T4 audience ─────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("client", [CIS_ADMIN, BREAKGLASS, DEV_ACADEMY_WEB_CLIENT_ID])
def test_the_apps_own_clients_and_academy_are_wrong_audience(env, client):
    issuer, _, directory, _ = env
    directory.add(iss=ISS, sub=SUB)
    res = _get(_peer(issuer, client))
    assert res.status_code == 403 and res.json() == {"detail": "wrong_audience"}
    assert directory.sql == []


def test_a_token_of_another_pool_is_wrong_audience(env):
    _, other_pool, directory, _ = env
    res = _get(other_pool.token(client_id=BOOKING))
    assert res.status_code == 403 and res.json()["detail"] == "wrong_audience"


@pytest.mark.parametrize("claims", [{"token_use": "id"}, {"exp": 1}, {"iss": "https://evil.example"}])
def test_an_id_token_expired_or_foreign_token_is_401(env, claims):
    issuer, _, directory, _ = env
    res = _get(_peer(issuer, **claims))
    assert res.status_code == 401 and res.json()["detail"] == "invalid_token"
    assert directory.sql == []


def test_a_badly_signed_token_and_no_bearer_are_401(env):
    issuer, _, _, _ = env
    forged = LocalIssuer(ISS).token(client_id=BOOKING)
    assert _get(forged).status_code == 401
    assert _get(None).json()["detail"] == "missing_bearer_token"


def test_peer_clients_never_reach_the_staff_paths():
    staff_clients = {c for cfg in identity_config.cis_staff_issuers() for c in cfg.client_ids}
    assert not staff_clients & set(workqueue_identity.peer_clients())


@pytest.mark.parametrize("env_name", [workqueue_identity.ENV_BOOKING_STAFF_CLIENT_ID,
                                      workqueue_identity.ENV_CRM_STAFF_CLIENT_ID])
def test_a_peer_client_equal_to_a_cis_client_fails_closed(env, monkeypatch, env_name):
    issuer, _, _, _ = env
    monkeypatch.setenv(env_name, CIS_ADMIN)
    workqueue_identity.set_workqueue_verifier(None)
    res = _get(_peer(issuer))
    assert res.status_code == 503 and res.json()["detail"] == "auth_unavailable"


# ── T1b self-service scope, T10 view-as, T6 parameters, methods ───────────────────────────────────────────────

def test_the_self_service_scope_is_refused(env):
    issuer, _, directory, _ = env
    directory.add(iss=ISS, sub=SUB)
    res = _get(_peer(issuer, scope="openid aws.cognito.signin.user.admin"))
    assert res.status_code == 403 and res.json()["detail"] == "scope_refused"
    assert directory.sql == []


@pytest.mark.parametrize("header", ["x-staff-view-as", "x-booking-view-as", "x-crm-view-as"])
def test_a_view_as_header_is_refused(env, header):
    issuer, _, directory, _ = env
    res = _get(_peer(issuer), **{header: "s-1"})
    assert res.status_code == 403 and res.json()["detail"] == "view_as_refused"
    assert directory.sql == []


def test_any_query_string_is_400_and_other_methods_405(env):
    issuer, _, _, _ = env
    assert _get(_peer(issuer), path=PATH + "?tenant=x").json() == {"detail": "no_params"}
    assert TestClient(app).post(PATH, headers={"Authorization": f"Bearer {_peer(issuer)}"}).status_code == 405


def test_forged_identity_headers_are_ignored(env):
    issuer, _, directory, _ = env
    directory.add(role="content", iss=ISS, sub=SUB)
    body = _get(_peer(issuer, groups=("cis-content",)), **{"x-admin-role": "admin", "x-admin-user-id": "x"}).json()
    assert "settings_to_approve" not in [q["key"] for q in body["queues"]]


# ── T5 / 6.4: who gets what; 8. no group is none ─────────────────────────────────────────────────────────────

def test_no_cis_group_is_200_none_without_a_refusal_log(env):
    issuer, _, directory, counted = env
    directory.add(iss=ISS, sub=SUB)
    with capture_logs() as logs:
        res = _get(_peer(issuer, groups=("booking-sales",)))
    assert res.status_code == 200 and res.json()["access"] == "none" and res.json()["queues"] == []
    assert not [e for e in logs if e["event"] == "workqueue_counts_refused"] and counted == []


def test_a_never_linked_admin_is_none_and_never_bound_by_email(env):
    issuer, _, directory, _ = env
    uid = directory.add(role="admin")            # same e-mail, no cognito identity yet
    res = _get(_peer(issuer, groups=("cis-admin",)))
    assert res.json()["access"] == "none"
    assert staff_identity.SQL_FIRST_LINK not in directory.sql and directory.links == 0
    assert directory.row(uid)["cognito_sub"] is None


def test_an_inactive_row_is_none_and_a_miss_is_not_cached(env):
    issuer, _, directory, _ = env
    res = _get(_peer(issuer))
    assert res.json()["access"] == "none"
    directory.add(role="content_lead", iss=ISS, sub=SUB)     # signs in to CIS meanwhile
    assert _get(_peer(issuer)).json()["access"] == "granted"
    staff_identity.clear_cache()
    directory.rows[0]["is_active"] = False
    assert _get(_peer(issuer)).json()["access"] == "none"


def test_a_group_change_reads_the_row_again(env):
    issuer, _, directory, _ = env
    directory.add(role="content_lead", iss=ISS, sub=SUB)
    _get(_peer(issuer, groups=("cis-content_lead",)))
    reads = directory.sql.count(staff_identity.SQL_BY_IDENTITY)
    _get(_peer(issuer, groups=("cis-content_lead",)))
    assert directory.sql.count(staff_identity.SQL_BY_IDENTITY) == reads          # cached for the same grant set
    _get(_peer(issuer, groups=("cis-content",)))
    assert directory.sql.count(staff_identity.SQL_BY_IDENTITY) == reads + 1      # new fingerprint: read again


def test_the_admin_mfa_rule_answers_mfa_required(env, monkeypatch):
    issuer, _, directory, counted = env
    directory.add(role="admin", iss=ISS, sub=SUB)
    monkeypatch.setattr(staff_mfa, "required", lambda: True)
    body = _get(_peer(issuer, groups=("cis-admin",), amr=["pwd"])).json()
    assert body["access"] == "mfa_required" and body["queues"] == [] and counted == []
    wc.LIMITER.clear()
    assert _get(_peer(issuer, groups=("cis-admin",), amr=["pwd", "otp"])).json()["access"] == "granted"


def test_the_directory_down_is_503_never_zero(env):
    issuer, _, directory, _ = env
    directory.fail = True
    res = _get(_peer(issuer))
    assert res.status_code == 503 and res.json()["detail"] == "unavailable"


# ── T7 no writes, T2 no outbound HTTP ───────────────────────────────────────────────────────────────────────────

def test_a_serve_request_never_writes_and_counts_in_a_read_only_transaction(env):
    issuer, _, directory, _ = env
    directory.add(role="admin", iss=ISS, sub=SUB)
    res = _get(_peer(issuer, groups=("cis-admin",), amr=["otp"]))
    assert res.status_code == 200
    assert not [s for s in directory.sql if s.strip().lower().startswith(WRITE_WORDS)], directory.sql
    assert directory.touches == [] and directory.links == 0
    assert directory.tx and directory.tx[0] == {"readonly": True}
    assert any(s.startswith("SET LOCAL statement_timeout = 1500") for s in directory.sql)


def test_the_serve_route_makes_no_outbound_call(env, monkeypatch):
    issuer, _, directory, _ = env
    directory.add(role="content_lead", iss=ISS, sub=SUB)
    calls: list = []

    async def no_send(self, request, **kw):
        calls.append(request.url)
        raise AssertionError("outbound call from the serve route")

    monkeypatch.setattr(httpx.AsyncClient, "send", no_send)
    assert _get(_peer(issuer)).status_code == 200 and calls == []


# ── T14 logs ───────────────────────────────────────────────────────────────────────────────────────────────────

def test_logs_carry_no_token_email_or_name(env):
    issuer, _, directory, _ = env
    directory.add(role="content_lead", iss=ISS, sub=SUB, display_name="Thu Le")
    token = _peer(issuer)
    with capture_logs() as logs:
        _get(token)
        _get(_peer(issuer, CIS_ADMIN))
    text = json.dumps(logs, default=str)
    assert token not in text and "@" not in text and "Thu Le" not in text and "eyJ" not in text
    served = [e for e in logs if e["event"] == "workqueue_counts_served"]
    assert served and served[0]["client"] == "booking-staff" and served[0]["access"] == "granted"
    assert [e["reason"] for e in logs if e["event"] == "workqueue_counts_refused"] == ["wrong_audience"]


# ── T12 limits, T17 switches ──────────────────────────────────────────────────────────────────────────────────

def test_the_person_limit_answers_429_with_retry_after(env, monkeypatch):
    issuer, _, directory, _ = env
    directory.add(role="content_lead", iss=ISS, sub=SUB)
    monkeypatch.setattr(wc, "_setting", lambda name, default: 2 if name == "serve_per_minute" else default)
    token = _peer(issuer)
    assert [_get(token).status_code for _ in range(2)] == [200, 200]
    res = _get(token)
    assert res.status_code == 429 and res.json()["detail"] == "rate_limited" and int(res.headers["retry-after"]) >= 1


def test_switch_off_is_503_and_values_are_clamped(env, monkeypatch):
    issuer, _, _, _ = env
    values = {"serve_enabled": False, "serve_per_minute": 10_000, "serve_per_client_per_minute": 0}
    monkeypatch.setattr(wc, "_setting", lambda name, default: values.get(name, default))
    res = _get(_peer(issuer))
    assert res.status_code == 503 and res.json()["detail"] == "workqueue_disabled"
    limits = wc.Limits.current()
    assert (limits.per_person, limits.per_client) == (120, 10)


@pytest.mark.parametrize("environment, on", [("dev", True), ("test", True), ("prod", False), ("", False)])
def test_unseeded_switch_defaults_on_only_in_dev(monkeypatch, environment, on):
    monkeypatch.setenv("ENVIRONMENT", environment)
    assert wc.Limits.current().serve_enabled is on


# ── registry parity ────────────────────────────────────────────────────────────────────────────────────────────

def test_the_cis_keys_match_the_registry_and_my_work():
    registry = json.loads((ROOT / "docs/contracts/rules/workqueue.registry.v1.json").read_text())
    cis = registry["apps"]["cis"]["queues"]
    assert list(cis) == list(wc.QUEUES) == [t.key for t in admin_my_work.TILES]
    assert {k: v["band"] for k, v in cis.items()} == wc.QUEUES
    for tile in admin_my_work.TILES:
        assert cis[tile.key]["counts_toward_total"] is tile.counts_toward_total
        assert cis[tile.key]["due"] == "none"
