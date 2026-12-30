"""AA-1300 — an app's status reason is a stable code with its values next to the English text: the English is unchanged,
every code has an English and a Vietnamese message, and the links of the status page open the drawer of the right app.

No DB, no network: fakes only; invented values.
"""
from __future__ import annotations

import re
from pathlib import Path
from unittest.mock import AsyncMock

import httpx
import pytest

from api.core import role_tabs
from api.services import app_health, health_reasons
from api.services import platform_apps as pa
from api.services.data_coverage import registry
from api.services.ops_overview import cloudwatch
from api.services.ops_status import sections, verdict
from shared import ops_checks

ROOT = Path(__file__).resolve().parents[2]
VALUES = {"n": 2, "pct": 2.5, "error": "ZzError", "path": "/zz", "http_status": 502, "status": "zz"}


def test_every_code_has_an_english_and_a_vietnamese_message():
    src = (ROOT / "frontend" / "lib" / "healthReasons.messages.ts").read_text(encoding="utf-8")
    block = src[src.index("export const HEALTH_REASONS"):]
    keys = re.findall(r"^    ([a-z_]+): ", block, re.M)
    half = len(keys) // 2
    assert set(keys[:half]) == set(keys[half:]) == set(health_reasons.REASONS)


def test_every_code_has_its_english_and_an_unknown_code_raises():
    for code in health_reasons.REASONS:
        assert health_reasons.text([health_reasons.say(code, **VALUES)])
    with pytest.raises(KeyError):
        health_reasons.say("zz_no_such_code")


@pytest.mark.parametrize("app,alarms,state,reason,code", [
    ({}, {"firing": [{}, {}]}, "alarm", "2 alarms firing", "alarms_firing"),
    ({}, {"firing": [{}]}, "alarm", "1 alarm firing", "alarms_firing"),
    ({"has_data": False}, None, "unknown", "No metrics available", "no_metrics"),
    ({"has_data": True, "throttles": 3}, None, "warn", "3 requests were throttled", "throttled"),
    ({"has_data": True, "requests": 5}, None, "ok", "Working normally", "traffic_ok"),
])
def test_traffic_state_keeps_its_english_and_gains_a_code(app, alarms, state, reason, code):
    assert cloudwatch.app_state(app, alarms) == (state, reason)
    assert cloudwatch.app_verdict(app, alarms)[1]["code"] == code


def _probe(status, code, **values):
    return {"status": status, **health_reasons.told(health_reasons.say(code, **values))}


def _traffic(state, code, **values):
    why = health_reasons.say(code, **values)
    return {"state": state, "state_reason": health_reasons.text([why]), "state_reasons": [why]}


def test_overall_status_carries_the_codes_of_the_signal_it_names():
    ok = app_health.overall_status(_probe("ok", "endpoints_ok"), _traffic("ok", "traffic_ok"))
    assert ok["reason"] == "Health check passes and traffic looks normal" and ok["reasons"] == [{"code": "all_ok"}]
    down = app_health.overall_status(_probe("down", "endpoint_answered", path="/zz", http_status=502),
                                     _traffic("ok", "traffic_ok"))
    assert down["reason"] == "/zz answered 502"
    assert down["reasons"] == [{"code": "endpoint_answered", "path": "/zz", "http_status": 502}]
    none = app_health.overall_status(None, None)
    assert none["reasons"] == [{"code": "nothing_known"}] and none["reason"]
    quiet = app_health.overall_status(None, _traffic("unknown", "no_metrics"))
    assert quiet["reason"] == "traffic: no metrics available" and quiet["reasons"] == [{"code": "no_metrics"}]


def test_a_part_without_codes_gives_no_codes():
    """A cached answer of an older image, or a silent check without a reason: the page shows the English text."""
    out = app_health.overall_status({"status": "degraded", "reason": "zz old text"}, _traffic("ok", "traffic_ok"))
    assert out["reason"] == "zz old text" and out["reasons"] is None
    assert app_health.overall_status({"status": "unknown"}, None)["reasons"] is None
    for bad in (None, [], "zz", [{"n": 1}], [{"code": 3}]):
        assert health_reasons.clean_reasons(bad) is None


@pytest.mark.asyncio
async def test_a_probed_card_and_its_sample_say_the_same_codes():
    answers = {"/health": httpx.Response(200, json={"status": "ok"}),
               "/ready": httpx.Response(503, json={"status": "not_ready"})}
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: answers[r.url.path])) as c:
        card = await pa.http_health_card("booking", c, base="https://zz.example", paths=("/health", "/ready"))
    want = [{"code": "endpoint_answered", "path": "/ready", "http_status": 503}]
    assert card["probe"]["reason"] == "/ready answered 503" and card["probe"]["reasons"] == want
    assert health_reasons.clean_reasons(want) == want


@pytest.mark.asyncio
async def test_the_cis_card_lists_its_problems_as_codes(monkeypatch):
    from shared.jobs import queue, worker

    monkeypatch.setattr(pa, "_api_task_revision", AsyncMock(return_value=1))
    monkeypatch.setattr(queue, "worker_health", AsyncMock(return_value={"workers": []}))
    monkeypatch.setattr(worker, "deploy_gate_status", AsyncMock(return_value={"exec_scripts_error": "zz"}))
    monkeypatch.setattr(pa.readiness, "readiness", AsyncMock(return_value=(503, {"status": "schema_behind"})))
    card = await pa._cis_card(object())
    assert [r["code"] for r in card["probe"]["reasons"]] == [
        "no_live_worker", "exec_scripts_unreadable", "schema_not_ready"]
    assert card["probe"]["reason"] == "; ".join(card["problems"])
    assert card["problems"][0] == "no live worker" and card["problems"][2] == "schema/db not ready (schema_behind)"


def test_an_app_without_a_card_says_so_with_a_code():
    tiles = sections.app_tiles({"status": "unavailable"}, {}, {}, {})
    assert {t["overall"]["reasons"][0]["code"] for t in tiles} == {"card_missing"}


# ── the page is retired: links open the drawer ─────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("app,href", [
    ("cis", "/admin/overview?appHealth=cis"), ("crm", "/admin/overview?appHealth=crm"),
    ("shared", "/admin/overview?tab=reference"), (None, "/admin/overview?tab=reference"),
])
def test_a_link_opens_the_drawer_of_its_app(app, href):
    assert verdict.app_link(app)[1] == href


def test_attention_items_link_their_own_app():
    down = verdict.health_items("booking", "Booking", {"state": "down"})[0]
    assert down["links"][0]["href"] == "/admin/overview?appHealth=booking"
    svc = verdict.runtime_items([{"kind": "ecs_service", "subject": "zz", "app": None, "state": "down"}])[0]
    assert svc["links"][0] == {"label": "Services and data", "href": "/admin/overview?tab=reference"}
    assert set(verdict.APP_IDS) == set(pa.APPS)


def test_the_old_page_is_no_tab_and_no_link():
    assert "platform/apps" not in role_tabs.TABS and "platform/apps" in role_tabs.RETIRED_TABS
    assert role_tabs.value_problem({"viewer": ["overview", "platform/apps"]}) is None
    assert ops_checks.PLATFORM_PAGE == "/admin/overview?tab=reference"
    assert not [r.id for r in registry.ROWS if r.drill and "platform/apps" in r.drill]
