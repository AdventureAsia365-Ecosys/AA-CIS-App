"""AA-1486: the introduction and logo routes on both transports: tenant.addons.v1 1.3 for the CRM (M2M) and
``/v1/account/tripplanner`` for the Content studio. The writers are faked here; their database paths are in
``tests/integration/test_aa1486_planner_brand_pg.py``. Invented names only."""
from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.core import m2m_auth
from api.middleware import tenant_role
from api.routers import tenant_addons
from api.routers import v1_account_tripplanner as studio
from services.tenant_account import planner_logo
from services.tenant_account import tripplanner_site as tp
from tests.unit import test_aa1139_studio_tripplanner as st
from tests.unit import test_aa1139_tenant_tripplanner_module as crm
from tests.unit.aa976_m2m import install_m2m

LOGO = planner_logo.Logo(b"webp", "ab" * 32, 96, 48)
MODULE = {**crm.MODULE, "intro_text": "Small groups, slow roads.",
          "logo": {"url": "https://img.example.invalid/agency-logos/x-logo.webp?v=abababababab", "width": 96,
                   "height": 48}}
CRM = f"/tenant/v1/tenants/{crm.TENANT}/tripplanner"
STUDIO = "/v1/account/tripplanner"
MEMBER = {"crm_member_id": crm.MEMBER}


class Pool:
    @asynccontextmanager
    async def acquire(self, timeout: Any = None):
        yield object()


@pytest.fixture
def writer(monkeypatch):
    """Every service call of the routes, recorded as (name, tenant, value, actor)."""
    seen: list[tuple] = []
    state: dict[str, Any] = {"raise": None}

    def record(*entry):
        seen.append(entry)
        if state["raise"]:
            raise state["raise"]

    async def set_intro(conn, tenant_id, *, intro_text, actor):
        record("intro", tenant_id, intro_text, actor)

    async def render_logo(image_base64):
        seen.append(("render", image_base64))
        if image_base64 == "bad":
            raise tp.LeadRouteError(planner_logo.UNREADABLE, "image_base64")
        return LOGO

    async def set_logo(conn, tenant_id, *, logo, actor):
        record("logo", tenant_id, logo, actor)

    async def remove_logo(conn, tenant_id, *, actor):
        record("remove", tenant_id, None, actor)

    async def settle(pool, tenant_id):
        seen.append(("settle", tenant_id))

    async def module_view(conn, tenant_id, **_kw):
        return dict(MODULE)

    for name, fake in (("set_intro", set_intro), ("render_logo", render_logo), ("set_logo", set_logo),
                       ("remove_logo", remove_logo), ("settle_logo_file", settle), ("module_view", module_view)):
        monkeypatch.setattr(tp, name, fake)
    return seen, state


@pytest.fixture
def client(monkeypatch):
    monkeypatch.delenv(m2m_auth.ENV_M2M_ISSUER, raising=False)
    monkeypatch.delenv(m2m_auth.ENV_M2M_CRM_CLIENT_ID, raising=False)
    app = FastAPI()
    app.middleware("http")(tenant_role.tenant_role_middleware)
    app.include_router(tenant_addons.router)
    app.include_router(studio.router)
    app.add_exception_handler(m2m_auth.M2MProblem, m2m_auth.m2m_problem_handler)
    app.state.pool = Pool()
    yield TestClient(app)
    m2m_auth.set_m2m_verifier(None)


@pytest.fixture
def m2m(client):
    issuer, _ = install_m2m()
    return lambda scope=m2m_auth.SCOPE_TENANT_ADDONS: {"Authorization": f"Bearer {issuer.token(scope=scope)}"}


def test_the_crm_writes_as_its_member_and_gets_the_module(client, m2m, writer):
    actor, seen = f"crm-member:{crm.MEMBER}", writer[0]
    answers = [client.put(f"{CRM}/intro", json={"intro_text": "Hello.", **MEMBER}, headers=m2m()),
               client.put(f"{CRM}/intro", json={"intro_text": None, **MEMBER}, headers=m2m()),
               client.put(f"{CRM}/logo", json={"image_base64": "aGk=", **MEMBER}, headers=m2m()),
               client.delete(f"{CRM}/logo", params=MEMBER, headers=m2m())]
    for r in answers:
        assert r.status_code == 200 and r.headers["Cache-Control"] == "no-store", r.text
        crm._valid("TripPlannerModule", r.json())
        assert r.json()["logo"] == MODULE["logo"] and r.json()["limits"]["logo_max_kb"] == 512
    assert seen == [("intro", crm.TENANT, "Hello.", actor), ("intro", crm.TENANT, None, actor),
                    ("render", "aGk="), ("logo", crm.TENANT, LOGO, actor), ("settle", crm.TENANT),
                    ("remove", crm.TENANT, None, actor), ("settle", crm.TENANT)]


def test_the_studio_owner_writes_as_its_membership(client, writer):
    actor, seen, owner = f"membership:{st.MID}", writer[0], st._tenant()
    for r in (client.put(f"{STUDIO}/intro", json={"intro_text": "Hello."}, headers=owner),
              client.put(f"{STUDIO}/logo", json={"image_base64": "aGk="}, headers=owner),
              client.delete(f"{STUDIO}/logo", headers=owner)):
        assert r.status_code == 200 and r.json()["intro_text"] == MODULE["intro_text"], r.text
    assert seen == [("intro", st.TID, "Hello.", actor), ("render", "aGk="), ("logo", st.TID, LOGO, actor),
                    ("settle", st.TID), ("remove", st.TID, None, actor), ("settle", st.TID)]


WRITES = [("PUT", "/intro", {"intro_text": "x"}), ("PUT", "/logo", {"image_base64": "aGk="}), ("DELETE", "/logo", None)]


@pytest.mark.parametrize("role", ["editor", "viewer"])
@pytest.mark.parametrize("method,path,body", WRITES)
def test_only_the_studio_owner_writes(client, writer, role, method, path, body):
    r = client.request(method, STUDIO + path, json=body, headers=st._tenant(role))
    assert r.status_code == 403 and r.json()["detail"] == "studio_role_forbidden" and writer[0] == []
    assert client.request(method, STUDIO + path, json=body).status_code in (401, 403) and writer[0] == []


@pytest.mark.parametrize("method,path,body", WRITES)
def test_the_crm_routes_need_the_scope_and_a_member(client, m2m, writer, method, path, body):
    full = {**body, **MEMBER} if body else None
    assert client.request(method, CRM + path, json=full, params=MEMBER).status_code == 401
    wrong = client.request(method, CRM + path, json=full, params=MEMBER, headers=m2m("cis.catalog/read"))
    assert wrong.status_code == 403
    nobody = client.request(method, CRM + path, json=body, headers=m2m())
    assert nobody.status_code == 400 and nobody.json()["error"] == "invalid"
    crm._valid("Problem", nobody.json())
    assert writer[0] == []


@pytest.mark.parametrize("error,status", [
    (tp.LeadRouteError(tp.INTRO_TOO_LONG, "intro_text"), 422),
    (tp.LeadRouteError("tenant_offboarded", status=409, message="closing"), 409),
    (tp.LeadRouteError("tripplanner_not_active", status=409, message="no planner"), 409),
    (tp.LeadRouteError(tp.LOGO_STORE_UNAVAILABLE, status=503, message="try again"), 503),
])
def test_refusals_carry_the_code_and_leave_the_file_alone(client, m2m, writer, error, status):
    writer[1]["raise"] = error
    for method, path, body in WRITES:
        r = client.request(method, CRM + path, json={**body, **MEMBER} if body else None, params=MEMBER, headers=m2m())
        assert (r.status_code, r.json()["reason"]) == (status, error.code)
        crm._valid("Problem", r.json())
        r = client.request(method, STUDIO + path, json=body, headers=st._tenant())
        assert (r.status_code, r.headers["X-Error-Code"]) == (status, error.code)
    assert not [s for s in writer[0] if s[0] == "settle"]


def test_a_bad_picture_is_refused_before_a_write(client, m2m, writer):
    r = client.put(f"{CRM}/logo", json={"image_base64": "bad", **MEMBER}, headers=m2m())
    assert (r.status_code, r.json()["reason"]) == (422, planner_logo.UNREADABLE)
    r = client.put(f"{STUDIO}/logo", json={"image_base64": "bad"}, headers=st._tenant())
    assert (r.status_code, r.headers["X-Error-Code"]) == (422, planner_logo.UNREADABLE)
    assert [s[0] for s in writer[0]] == ["render", "render"]


def test_unknown_fields_are_refused(client, m2m, writer):
    assert client.put(f"{CRM}/intro", json={"intro_text": "x", "logo_key": "photos/x", **MEMBER},
                      headers=m2m()).status_code == 400
    assert client.put(f"{STUDIO}/logo", json={"image_base64": "aGk=", "logo_key": "photos/x"},
                      headers=st._tenant()).status_code == 422
    assert client.put(f"{STUDIO}/intro", json={}, headers=st._tenant()).status_code == 422
    assert writer[0] == []
