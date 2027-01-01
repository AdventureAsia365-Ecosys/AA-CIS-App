"""AA-1390 — the served counts follow the tabs per role (root ADR 0025 decision 6): a peer app's Today is never sent a
queue whose page the CIS admin hides from that person. The queue -> tab map against the registry paths and the frontend
menu, then the route for a narrowed role, an administrator, the business owner and an unreadable setting.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from api.core import role_tabs
from api.services import workqueue_counts as wc
from shared import settings
from tests.unit.aa854_cognito_staff import ISS, SUB
from tests.unit.test_aa1389_workqueue_counts import _get, _peer, env  # noqa: F401 - `env` is a fixture used here
from tests.unit.test_aa1431_role_tabs import ITEM_RE

ROOT = Path(__file__).resolve().parents[2]
UNTABBED = {"content_to_publish", "sent_for_approval"}


def _registry() -> dict:
    return json.loads((ROOT / "docs/contracts/rules/workqueue.registry.v1.json").read_text())["apps"]["cis"]["queues"]


def _tab_of(path: str):
    """frontend/lib/roleTabs.ts tabOf: the page a menu item follows, else the longest tab at or above the path."""
    src = (ROOT / "frontend/lib/adminIa.ts").read_text()
    items = ITEM_RE.findall(src[src.index("export const ADMIN_IA"):])
    assert not any("also:" in rest for _, rest in items), "a tab has sub-pages (also): teach this test the rule"
    followed = {href: m.group(1) for href, rest in items if (m := re.search(r'withTab:\s*"([^"]+)"', rest))}
    if path in followed:
        return followed[path]
    page = path.removeprefix("/admin/")
    return max((t for t in role_tabs.TABS if page == t or page.startswith(t + "/")), key=len, default=None)


def test_every_queue_maps_to_the_tab_of_its_registry_page():
    assert {key: _tab_of(q["path"]) for key, q in _registry().items()} == wc.QUEUE_TABS
    assert list(wc.QUEUE_TABS) == list(wc.QUEUES)
    assert {k for k, tab in wc.QUEUE_TABS.items() if tab is None} == UNTABBED


@pytest.fixture
def stored(monkeypatch):
    """The two tab settings as stored: a value, or an exception the read raises. Every other setting is untouched."""
    values: dict = {}
    real = settings.aget

    async def aget(key, *args, **kwargs):
        if key not in values:
            return await real(key, *args, **kwargs)
        if isinstance(values[key], Exception):
            raise values[key]
        return values[key]

    monkeypatch.setattr(settings, "aget", aget)
    return values


def _served(env, role: str, **row) -> list[str]:  # noqa: F811
    issuer, _, directory, _ = env
    directory.row(directory.add(role=role, iss=ISS, sub=SUB)).update(row)
    body = _get(_peer(issuer, groups=(f"cis-{role}", "booking-admin"), amr=["pwd", "otp"])).json()
    assert body["access"] == "granted", body
    return [q["key"] for q in body["queues"]]


def test_a_narrowed_role_gets_only_the_queues_of_its_tabs(env, stored):  # noqa: F811
    stored[role_tabs.KEY] = {"content_lead": ["photos"]}
    keys = _served(env, "content_lead")
    assert "tours_without_cover" in keys and set(keys) <= UNTABBED | {"tours_without_cover"}
    assert env[3] == keys   # a hidden queue is not even counted


def test_a_role_with_no_tab_keeps_only_the_pages_outside_the_tabs(env, stored):  # noqa: F811
    stored[role_tabs.KEY] = {"content_lead": []}
    assert set(_served(env, "content_lead")) <= UNTABBED


def test_an_administrator_is_not_narrowed(env, stored):  # noqa: F811
    stored[role_tabs.KEY] = {"content_lead": []}
    stored[role_tabs.OWNER_HIDDEN_KEY] = list(role_tabs.TABS)
    keys = _served(env, "admin")
    assert {"settings_to_approve", "review_waiting", "ops_open_problems"} <= set(keys)


def test_the_business_owners_hidden_tabs_count(env, stored):  # noqa: F811
    stored[role_tabs.OWNER_HIDDEN_KEY] = ["platform/settings"]
    keys = _served(env, "admin", is_business_owner=True)
    assert "settings_to_approve" not in keys and "review_waiting" in keys


@pytest.mark.parametrize("value", [RuntimeError("no database"), ["not", "a", "matrix"]], ids=["unreadable", "bad"])
def test_an_unreadable_setting_serves_the_seed_never_every_tab(env, stored, monkeypatch, value):  # noqa: F811
    """The shipped seed hides no served queue, so a narrower one stands in: only then do the two fallbacks differ."""
    stored[role_tabs.KEY] = {"content_lead": list(role_tabs.TABS)}
    everything = _served(env, "content_lead")
    assert not set(everything) <= UNTABBED | {"tours_without_cover"}
    wc.LIMITER.clear()
    seed = {**role_tabs.default_matrix(), "content_lead": ["photos"]}
    monkeypatch.setattr(role_tabs, "default_matrix", lambda: seed)
    stored[role_tabs.KEY] = value
    assert _served(env, "content_lead") == [k for k in everything if wc.visible(k, ["photos"])]
