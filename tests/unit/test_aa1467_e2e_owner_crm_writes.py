"""AA-1467 (S320, root ADR 0006a A10h-2) — CIS in front of the CRM: the Dev-only E2E owner's CRM agency writes.

With ``crm-platform-admin`` the E2E owner reaches the CRM's agency create and first-owner invite (the CRM holds them to
synthetic agencies). CIS adds its own marker first, because a new pilot's CRM agency is created synthetic on Dev and
is marked real only at the CRM's next pull: every CIS route that creates a CRM agency or invites its first owner
refuses the E2E owner (403 ``e2e_synthetic_only``, before any CRM call) unless the CIS tenant is synthetic
(``is_canary`` and not the pilot). Every other caller is unchanged and costs no DB read. Fakes only.
"""
from __future__ import annotations

import base64
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from fastapi.testclient import TestClient

from api.core import e2e_staff, e2e_tenant_writes
from api.main import app
from api.routers import admin, admin_settings
from services.jobs import tenant_provision_job as job
from services.tenant_account import crm_onboarding as co
from services.tenant_account import provision as pv

SECRET = "aa1467-test-admin-secret"
TID = "14670000-0000-4000-8000-0000000000a1"
JOB = "14670000-0000-4000-8000-0000000000b1"
KEY = "aa1467-provision-key-01"
E2E_FIRST_OWNER = "e2e-test-first-owner@e2e-mail.lumiguides.it.com"
CREATE = {"request_key": KEY, "name": "Quillmoor Journeys", "slug": "quillmoor-journeys", "plan_tier": "starter",
          "posts_per_week": 1, "add_ons": [{"product": "crm", "plan_key": "crm.core"}]}
# An access token of an issuer the staff bearer middleware does not verify: it passes through to the relay untouched.
TOKEN = ".".join(base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip("=")
                 for d in ({"alg": "RS256"}, {"iss": "https://issuer.example/other", "token_use": "access"})) + ".sig"
OWNER_ID = SimpleNamespace(e2e_owner=True, e2e_read_only=False)
ADMIN_ID = SimpleNamespace(e2e_owner=False, e2e_read_only=False)


class Crm:
    def __init__(self) -> None:
        self.calls: list[httpx.Request] = []

    def transport(self) -> httpx.MockTransport:
        def handler(request: httpx.Request) -> httpx.Response:
            self.calls.append(request)
            return httpx.Response(200, json={"ok": True})

        return httpx.MockTransport(handler)


@pytest.fixture
def world(monkeypatch):
    from api.services import crm_console

    monkeypatch.delenv("ADMIN_SECRET", raising=False)
    monkeypatch.setattr(admin, "ADMIN_SECRET", SECRET)
    monkeypatch.setattr(admin_settings, "ADMIN_SECRET", SECRET)
    crm = Crm()
    monkeypatch.setattr(crm_console, "_transport", crm.transport())
    pool = MagicMock()
    monkeypatch.setattr(app.state, "pool", pool, raising=False)
    state = {"identity": OWNER_ID, "synthetic": True}
    synthetic = AsyncMock(side_effect=lambda conn, tid: state["synthetic"])
    monkeypatch.setattr(e2e_tenant_writes, "request_staff_identity", lambda request: state["identity"])
    monkeypatch.setattr(e2e_staff, "is_synthetic_tenant", synthetic)
    onboard = AsyncMock(return_value={"tenant_id": TID, "status": "done",
                                      "steps": ["crm_agency_created", "crm_owner_invited"], "error": None})
    monkeypatch.setattr(co, "onboard", onboard)
    return SimpleNamespace(client=TestClient(app), crm=crm, pool=pool, state=state, synthetic=synthetic,
                           onboard=onboard)


def _h() -> dict[str, str]:
    return {"X-Admin-Secret": SECRET, "x-admin-role": "admin", "x-admin-user-id": "aa1467-test",
            "Authorization": f"Bearer {TOKEN}"}


def _create(w, tenant_id=TID):
    body = {"agency_name": "Quillmoor Journeys", "is_synthetic": True, "ticket_ref": "AA-1467"}
    if tenant_id is not None:
        body["tenant_id"] = tenant_id
    return w.client.post("/admin/platform/crm/agencies", headers=_h(), json=body)


def _invite(w):
    return w.client.post(f"/admin/platform/crm/agencies/{TID}/owner-invite", headers=_h(),
                         json={"owner_email": E2E_FIRST_OWNER, "ticket_ref": "AA-1467"})


def _refused(res) -> bool:
    return (res.status_code, res.json().get("detail")) == (403, "e2e_synthetic_only")


# ── Platform › Agencies relays ───────────────────────────────────────────────────────────────────────────────────

def test_the_owner_creates_and_invites_for_a_synthetic_tenant(world):
    assert _create(world).status_code == 200
    assert _invite(world).status_code == 200
    assert [c.url.path for c in world.crm.calls] == ["/crm/ops/v1/tenants", f"/crm/ops/v1/tenants/{TID}/owner-invite"]
    assert [str(a.args[1]) for a in world.synthetic.await_args_list] == [TID, TID]


def test_the_owner_is_refused_for_a_real_tenant_before_any_crm_call(world):
    world.state["synthetic"] = False
    assert _refused(_create(world)) and _refused(_invite(world))
    assert world.crm.calls == []


@pytest.mark.parametrize("tenant_id", [None, "not-a-uuid", 42])
def test_a_create_without_a_valid_tenant_id_is_refused_without_a_db_read(world, tenant_id):
    assert _refused(_create(world, tenant_id))
    assert world.crm.calls == [] and not world.synthetic.await_count


def test_a_real_admin_is_unchanged_and_costs_no_db_read(world):
    world.state.update(identity=ADMIN_ID, synthetic=False)
    assert _create(world).status_code == 200 and _invite(world).status_code == 200
    assert len(world.crm.calls) == 2 and not world.synthetic.await_count


def test_other_relayed_writes_are_left_to_the_crm(world):
    # Lock, unlock and the rest: the CRM refuses the E2E owner itself (403 e2e_read_only); CIS reads nothing here.
    world.state["synthetic"] = False
    res = world.client.post(f"/admin/platform/crm/agencies/{TID}/lock", headers=_h(),
                            json={"ticket_ref": "AA-1467", "reason_code": "test"})
    assert res.status_code == 200 and len(world.crm.calls) == 1 and not world.synthetic.await_count


# ── POST /admin/tenants/{id}/crm-onboarding ──────────────────────────────────────────────────────────────────────

def test_the_onboarding_route_refuses_the_owner_for_a_real_tenant(world):
    world.state["synthetic"] = False
    assert _refused(world.client.post(f"/admin/tenants/{TID}/crm-onboarding", headers=_h(), json={}))
    assert not world.onboard.await_count


def test_the_onboarding_route_lets_the_owner_onboard_a_synthetic_tenant(world):
    res = world.client.post(f"/admin/tenants/{TID}/crm-onboarding", headers=_h(),
                            json={"owner_email": E2E_FIRST_OWNER})
    assert res.status_code == 200 and res.json()["status"] == "done"
    assert world.onboard.await_count == 1


# ── the provisioning routes' inline CRM onboarding ───────────────────────────────────────────────────────────────

@pytest.fixture
def saga(world, monkeypatch):
    monkeypatch.setattr(job, "enqueue_request", AsyncMock(return_value=(JOB, True)))
    world.pool.fetchrow = AsyncMock(return_value={"id": JOB, "status": "queued", "progress": "{}", "result": None,
                                                  "error": None, "payload": json.dumps({**CREATE, "mode": "create"})})
    world.pool.fetchval = AsyncMock(return_value=CREATE["slug"])
    monkeypatch.setattr(pv, "provision", AsyncMock(return_value={"tenant_id": TID, "steps": ["tenant_created"]}))
    return world


def test_provisioning_skips_the_crm_step_for_the_owner_on_a_real_tenant(saga):
    saga.state["synthetic"] = False
    res = saga.client.post("/admin/tenants/provision", headers=_h(),
                           json={**CREATE, "crm_owner_email": E2E_FIRST_OWNER})
    assert res.status_code == 202, res.text
    assert res.json()["crm_onboarding"] == {"tenant_id": TID, "status": "skipped", "steps": [],
                                            "error": {"step": "check", "http_status": 403,
                                                      "code": "e2e_synthetic_only"}}
    assert not saga.onboard.await_count


def test_provisioning_onboards_for_the_owner_on_a_synthetic_tenant(saga):
    res = saga.client.post("/admin/tenants/provision", headers=_h(),
                           json={**CREATE, "crm_owner_email": E2E_FIRST_OWNER})
    assert res.status_code == 202, res.text
    assert res.json()["crm_onboarding"]["status"] == "done" and saga.onboard.await_count == 1
