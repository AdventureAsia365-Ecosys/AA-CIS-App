"""AA-1110 (S326) — the business owner's shorter CIS menu (setting cis.platform.business_owner_hidden_tabs,
api/core/role_tabs.py): her admin session lists every tab but the technical ones; platform owners, other administrators
and every other role are unchanged; a bad or unreadable setting serves the compiled default; no capability changes."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from api.core import role_tabs
from api.core.staff_authz import ROLE_PERMS, principal_from_role
from api.services import settings_registry as reg

HIDDEN = ["jobs", "platform/infra", "platform/delivery", "platform/web-vitals", "api-docs", "data-model",
          "platform/catalogue", "platform/ui-kit"]


def _identity(**flags):
    base = dict(auth="cognito", role="admin", is_owner=False, is_business_owner=False, e2e_add_lock=False,
                e2e_read_only=False)
    return SimpleNamespace(**{**base, **flags})


def _setting(monkeypatch, value):
    async def aget(key, tenant_id=None):
        if key == role_tabs.OWNER_HIDDEN_KEY:
            if isinstance(value, Exception):
                raise value
            return value
        return {"content": ["review"]}

    monkeypatch.setattr(role_tabs.settings, "aget", aget)


def test_the_default_is_the_eight_technical_pages():
    default = role_tabs.settings.definition(role_tabs.OWNER_HIDDEN_KEY).default_value
    assert default == HIDDEN and role_tabs.hidden_problem(default) is None


@pytest.mark.parametrize("value, problem", [
    ({"jobs": True}, "must be a list"), (["jobs", 3], "must be a list"), (["nope"], "unknown tab"),
    (["jobs", "jobs"], "twice"),
])
def test_hidden_problem_is_registered(value, problem):
    assert problem in role_tabs.hidden_problem(value)
    assert reg.shape_problem(role_tabs.OWNER_HIDDEN_KEY, value)


@pytest.mark.parametrize("flags, narrowed", [
    ({"is_business_owner": True}, True), ({"e2e_add_lock": True, "e2e_read_only": True}, True),
    ({}, False), ({"is_owner": True}, False), ({"is_owner": True, "is_business_owner": True}, False),
    ({"role": "content", "is_business_owner": True}, False),
])
def test_who_gets_the_owner_menu(flags, narrowed):
    assert role_tabs.has_owner_menu(_identity(**flags)) is narrowed
    assert role_tabs.has_owner_menu(None) is False


@pytest.mark.asyncio
async def test_session_and_verify_admin_hide_the_pages_from_the_business_owner_only(monkeypatch):
    from api import main
    from api.routers import admin_session

    _setting(monkeypatch, ["jobs", "api-docs"])
    left = [t for t in role_tabs.TABS if t not in ("jobs", "api-docs")]
    owner = _identity(is_business_owner=True)
    principal = principal_from_role("admin", owner)
    assert (await admin_session.get_session(None, principal)).tabs == left
    assert principal.perms == ROLE_PERMS["admin"]
    fields = await main._role_tabs_fields("admin", owner)
    assert fields == {"role_tabs": {"content": ["review"], "admin": left}, "tabs": left}
    for other in (_identity(), _identity(is_owner=True, is_business_owner=True)):
        assert (await admin_session.get_session(None, principal_from_role("admin", other))).tabs is None
        assert await main._role_tabs_fields("admin", other) == {"role_tabs": {"content": ["review"]}, "tabs": None}


@pytest.mark.asyncio
async def test_an_empty_list_shows_every_page(monkeypatch):
    _setting(monkeypatch, [])
    matrix = await role_tabs.session_matrix(_identity(is_business_owner=True))
    assert matrix["admin"] == list(role_tabs.TABS)


@pytest.mark.parametrize("value", [RuntimeError("database away"), ["nope"], "jobs"])
@pytest.mark.asyncio
async def test_a_fault_serves_the_default(monkeypatch, value):
    _setting(monkeypatch, value)
    assert await role_tabs.hidden_for_business_owner() == HIDDEN
