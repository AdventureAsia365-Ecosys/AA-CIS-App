"""AA-1431 — the tabs each standard staff role sees in the CIS admin (api/core/role_tabs.py, the setting
cis.platform.role_tabs, GET/PUT /admin/platform/role-tabs, /admin/session ``tabs``, verify-admin ``role_tabs``).

- TABS equals the tab ids the frontend derives from the menu (frontend/lib/adminIa.ts, frontend/lib/roleTabs.ts);
- the shape check, the cleaning of a stored value and the fallback to the compiled default on a read fault;
- admin, a custom role and an unlisted role are never narrowed;
- role x route: every role on GET and PUT of the new routes (only the admin role passes; PUT is approve class);
- the PUT re-checks the verified identity (company sign-in, never a Dev E2E identity, settings.approve) before any DB
  call, refuses a bad value with 422 before any DB call, and saves through the settings registry (apply, the
  version the person saw);
- the session hint and verify-admin carry the tabs; the CIS role catalogue names the Booking sales role "B2B desk".
"""
from __future__ import annotations

import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from api.core import role_tabs, staff_authz, staff_roles
from api.core.staff_authz import ROLE_PERMS, denial_reason, principal_from_role
from api.routers import admin_role_tabs as router
from api.services import settings_registry as reg

ROOT = Path(__file__).resolve().parents[2]
ITEM_RE = re.compile(r"\{\s*href:\s*\"([^\"]+)\"([^{}]*)\}", re.S)


def _frontend_tabs() -> list[str]:
    """The tab ids lib/roleTabs.ts tabIdOf derives from lib/adminIa.ts (same rules, read from the source)."""
    src = (ROOT / "frontend" / "lib" / "adminIa.ts").read_text()
    body = src[src.index("export const ADMIN_IA"):]
    out = []
    for href, rest in ITEM_RE.findall(body):
        if "hidden: true" in rest or "personal: true" in rest or "withTab:" in rest:
            continue
        ext = re.search(r"external:\s*\"([a-z]+)\"", rest)
        if ext:
            path = href.strip("/")
            out.append(f"{ext.group(1)}/{path}" if path else ext.group(1))
        elif href.startswith("/admin/") and href != "/admin/today":
            out.append(href[len("/admin/"):].rstrip("/"))
    return out


def test_tabs_equal_the_frontend_menu():
    assert list(role_tabs.TABS) == _frontend_tabs()
    assert len(set(role_tabs.TABS)) == len(role_tabs.TABS)


def test_narrowed_roles_are_every_builtin_role_but_admin():
    assert set(role_tabs.NARROWED_ROLES) == set(ROLE_PERMS) - {"admin"}


@pytest.mark.parametrize("value, problem", [
    ([], "must be an object"),
    ({"admin": ["review"]}, "admin is never listed"),
    ({"custom_x": ["review"]}, "unknown role"),
    ({"content": "review"}, "must be a list"),
    ({"content": ["review", 3]}, "must be a list"),
    ({"content": ["not-a-tab"]}, "unknown tab"),
    ({"content": ["review", "review"]}, "twice"),
])
def test_value_problem(value, problem):
    assert problem in (role_tabs.value_problem(value) or "")


def test_a_good_value_and_the_compiled_default_pass():
    assert role_tabs.value_problem({"content": ["review"], "support": []}) is None
    default = role_tabs.default_matrix()
    assert set(default) == set(role_tabs.NARROWED_ROLES)
    assert reg.shape_problem(role_tabs.KEY, {"admin": []})   # registered with the settings registry


def test_clean_keeps_known_roles_and_tabs_in_menu_order():
    assert role_tabs.clean({"content": ["photos", "review", "nope"], "x": ["review"]}) == {
        "content": ["review", "photos"]}
    assert role_tabs.clean("bad") == {}


@pytest.mark.parametrize("role", ["admin", "custom_writer", "", None, "support"])
def test_roles_that_are_not_narrowed(role):
    assert role_tabs.tabs_for(role, {"content": ["review"]}) is None


def test_a_listed_role_gets_its_tabs():
    assert role_tabs.tabs_for("content", {"content": ["review"]}) == ["review"]
    assert role_tabs.tabs_for("content", {"content": []}) == []


@pytest.mark.asyncio
async def test_matrix_falls_back_to_the_default_on_a_fault(monkeypatch):
    async def boom(key, tenant_id=None):
        raise RuntimeError("database away")

    monkeypatch.setattr(role_tabs.settings, "aget", boom)
    assert await role_tabs.matrix() == role_tabs.default_matrix()

    async def bad(key, tenant_id=None):
        return {"admin": ["review"]}

    monkeypatch.setattr(role_tabs.settings, "aget", bad)
    assert await role_tabs.matrix() == role_tabs.default_matrix()

    async def good(key, tenant_id=None):
        return {"content": ["photos", "review"]}

    monkeypatch.setattr(role_tabs.settings, "aget", good)
    assert await role_tabs.matrix() == {"content": ["review", "photos"]}


# ── role x route ───────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("role", sorted(ROLE_PERMS))
@pytest.mark.parametrize("method", ["GET", "PUT"])
def test_role_x_route(role, method):
    allowed = denial_reason(principal_from_role(role), method, "/admin/platform/role-tabs") is None
    assert allowed is (role == "admin"), (role, method)


def test_the_save_is_approve_class_so_no_custom_role_may_hold_it():
    assert staff_authz.POLICY[("PUT", "/admin/platform/role-tabs")] == staff_authz.SETTINGS_APPROVE
    assert staff_roles._APPROVE_RE.search(staff_authz.SETTINGS_APPROVE)


def _request(identity, pool=None):
    state = SimpleNamespace(staff_identity=identity)
    return SimpleNamespace(state=state, app=SimpleNamespace(state=SimpleNamespace(pool=pool)))


def _identity(role="admin", auth="cognito", e2e=False, admin_id="11111111-0000-4000-8000-000000000001"):
    return SimpleNamespace(role=role, auth=auth, e2e_read_only=e2e, admin_id=admin_id)


@pytest.fixture
def identity_of(monkeypatch):
    def use(identity):
        monkeypatch.setattr(router, "request_staff_identity", lambda request: identity)
    return use


@pytest.mark.parametrize("ident, status", [
    (None, 403),
    (SimpleNamespace(role="admin", auth="legacy", e2e_read_only=False, admin_id="x"), 403),
    (SimpleNamespace(role="admin", auth="cognito", e2e_read_only=True, admin_id="x"), 403),
    (SimpleNamespace(role="content_lead", auth="cognito", e2e_read_only=False, admin_id="x"), 403),
    (SimpleNamespace(role="custom_writer", auth="cognito", e2e_read_only=False, admin_id="x"), 403),
])
@pytest.mark.asyncio
async def test_put_refuses_before_any_db_call(identity_of, monkeypatch, ident, status):
    identity_of(ident)

    async def never(*a, **k):
        raise AssertionError("no DB call")

    monkeypatch.setattr(reg, "propose", never)
    body = router.RoleTabsBody(tabs={"content": ["review"]}, base_version=0)
    with pytest.raises(HTTPException) as err:
        await router.put_role_tabs(_request(ident), body)
    assert err.value.status_code == status


@pytest.mark.asyncio
async def test_put_refuses_a_bad_value_with_422(identity_of, monkeypatch):
    identity_of(_identity())
    monkeypatch.setattr(reg, "propose", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no DB call")))
    with pytest.raises(HTTPException) as err:
        await router.put_role_tabs(_request(_identity()),
                                   router.RoleTabsBody(tabs={"content": ["not-a-tab"]}, base_version=0))
    assert err.value.status_code == 422


@pytest.mark.asyncio
async def test_put_saves_every_role_through_the_registry(identity_of, monkeypatch):
    identity_of(_identity())
    seen = {}

    async def propose(pool, key, **kw):
        seen.update(key=key, **kw)
        return {"status": "approved"}

    async def stored(pool):
        return seen["value"], 4, True

    monkeypatch.setattr(reg, "propose", propose)
    monkeypatch.setattr(router, "_stored", stored)
    out = await router.put_role_tabs(_request(_identity(), pool=object()),
                                     router.RoleTabsBody(tabs={"content": ["photos", "review"]}, base_version=3))
    assert seen["key"] == role_tabs.KEY and seen["apply"] is True and seen["base_version"] == 3
    assert seen["actor"] == "admin:11111111-0000-4000-8000-000000000001"
    assert seen["value"]["content"] == ["review", "photos"]
    assert set(seen["value"]) == set(role_tabs.NARROWED_ROLES) and seen["value"]["support"] == []
    assert out["version"] == 4 and out["matrix"]["content"] == ["review", "photos"] and out["can_edit"] is True


@pytest.mark.asyncio
async def test_put_passes_a_stale_version_refusal_on(identity_of, monkeypatch):
    identity_of(_identity())

    async def propose(pool, key, **kw):
        raise reg.SettingsError(409, "changed since you opened it", "stale_version")

    monkeypatch.setattr(reg, "propose", propose)
    with pytest.raises(HTTPException) as err:
        await router.put_role_tabs(_request(_identity(), pool=object()),
                                   router.RoleTabsBody(tabs={"content": ["review"]}, base_version=0))
    assert err.value.status_code == 409 and err.value.detail["code"] == "stale_version"


@pytest.mark.asyncio
async def test_get_shows_the_default_until_a_value_is_stored(identity_of, monkeypatch):
    identity_of(_identity(role="admin"))

    async def stored(pool):
        return None, 0, True

    monkeypatch.setattr(router, "_stored", stored)
    out = await router.get_role_tabs(_request(_identity(), pool=object()))
    assert out["matrix"] == out["defaults"] and out["version"] == 0 and out["stored"] is False
    assert out["tabs"] == list(role_tabs.TABS) and out["roles"] == list(role_tabs.NARROWED_ROLES)
    assert out["can_edit"] is True
    identity_of(_identity(auth="legacy"))
    assert (await router.get_role_tabs(_request(None, pool=object())))["can_edit"] is False


# ── the session hint, verify-admin and the catalogue ───────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_the_session_hint_carries_the_role_tabs(monkeypatch):
    from api.routers import admin_session

    async def good(key, tenant_id=None):
        return {"content": ["review"]}

    monkeypatch.setattr(role_tabs.settings, "aget", good)
    content = await admin_session.get_session(None, principal_from_role("content"))
    admin = await admin_session.get_session(None, principal_from_role("admin"))
    assert content.tabs == ["review"] and admin.tabs is None


@pytest.mark.asyncio
async def test_verify_admin_fields(monkeypatch):
    from api import main

    async def good(key, tenant_id=None):
        return {"content": ["review"], "support": ["tenants"]}

    monkeypatch.setattr(role_tabs.settings, "aget", good)
    fields = await main._role_tabs_fields("content")
    assert fields == {"role_tabs": {"content": ["review"], "support": ["tenants"]}, "tabs": ["review"]}
    assert (await main._role_tabs_fields("admin"))["tabs"] is None


def test_the_booking_sales_role_is_named_b2b_desk():
    assert staff_roles.BOOKING_ROLE_LABELS["sales"] == "B2B desk"
