"""AA-1310 — the budget-health strip (api/services/budget_health.py): the periods, the states, the last warning of a
line and the link of a budget bell.

The figures against the real bells: tests/integration/test_aa1310_budget_health_db.py."""
import asyncio
import os
import sys
from datetime import datetime, timezone

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from api.services import budget_health as bh  # noqa: E402
from api.services import notification_labels, platform_apps, spend_rules_view  # noqa: E402
from shared import cost_guard, ops_checks  # noqa: E402
from shared.llm_client import central_budget  # noqa: E402

EVENT = cost_guard.BUDGET_ALERT_EVENT
NOW = datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)
RANG = datetime(2026, 11, 30, 23, 42, tzinfo=timezone.utc)


def _line(cap, spent, period=bh.MONTH, **kw):
    base = {"provider": "llm_connection", "scope": "connection:probe", "tier": "connection", "alert_pct": 80,
            "stops": True}
    return bh.line(**{**base, **kw}, period=period, now=NOW, cap=cap, spent=spent)


def _bell(budget, at=RANG, ident=7):
    return {"id": ident, "event_type": EVENT, "created_at": at,
            "payload": {"message": "m", **budget.summary()}}


@pytest.mark.parametrize("cap,spent,off,state", [
    (10, 8.37, False, "warning"), (10, 7.99, False, "ok"), (10, 8, False, "warning"), (10, 10, False, "reached"),
    (0, 0, False, "no_spend"), (0, 0.01, False, "reached"), (10, 20, True, "off"),
])
def test_state_of_a_line(cap, spent, off, state):
    assert _line(cap, spent, off=off)["state"] == state


def test_a_line_names_its_period_and_when_it_starts_again():
    month, day = _line(10, 1), _line(10, 1, period=bh.DAY)
    assert (month["period_name"], month["resets_at"]) == ("2026-12", "2027-01-01T00:00:00+00:00")
    assert (day["period_name"], day["resets_at"]) == ("2026-12-01", "2026-12-02T00:00:00+00:00")


def test_last_months_warning_stays_on_the_line_after_the_reset():
    """The audit's case: the bell rang at 84 % on 30 November, the page of 1 December says 0 %."""
    rang = cost_guard.ConnectionBudget("probe", 10.0, 8.37)
    x = _line(10, 0)
    assert bh.attach_warnings([x], [bh.warning_of(_bell(rang))], now=NOW, notice=7) == x["key"]
    assert x["used_pct"] == 0 and x["period_name"] == "2026-12"
    w = x["warning"]
    assert (w["period_name"], w["running"], w["spent_usd"], w["cap_usd"]) == ("2026-11", False, 8.37, 10.0)
    assert f"{w['used_pct']:.0f}%" == "84%" and "84%" in cost_guard.connection_budget_message(rang, RANG)


def test_an_older_warning_shows_only_when_its_bell_was_opened():
    old = bh.warning_of(_bell(cost_guard.ConnectionBudget("probe", 10.0, 9.0),
                              datetime(2026, 9, 3, tzinfo=timezone.utc), 3))
    x = _line(10, 0)
    bh.attach_warnings([x], [old], now=NOW)
    assert x["warning"] is None
    bh.attach_warnings([x], [old], now=NOW, notice=3)
    assert x["warning"]["period_name"] == "2026-09"


def test_every_budget_bell_payload_gives_its_key_period_and_percent():
    run = cost_guard.RunBudget("dfs", "global", None, 10.0, day_spent_at_start=8.4)
    tenant = cost_guard.TenantAIBudget("t-1", 20.0, 21.0)
    row = central_budget.CentralBudget("app:probe", per_day_usd=10.0, per_month_usd=100.0)
    central = central_budget.summary(row, central_budget.Spend(day_usd=1.0, month_usd=85.0))
    got = [bh.warning_of(_bell(run)), bh.warning_of(_bell(tenant)),
           bh.warning_of({**_bell(run), "payload": central})]
    assert [(w["key"], w["period"], round(w["used_pct"], 1)) for w in got] == [
        ("dfs/global", "day", 84.0), ("tenant_ai/tenant:t-1", "month", 105.0), ("llm/app:probe", "month", 85.0)]
    refresh = {"provider": "t2_follow", "scope": "t2_rerun", "cap_usd": 5.0, "committed_usd": 4.5, "spent_usd": 1.0}
    app = {"details": {"app": "tripplanner", "cap_usd": 5.0, "spent_usd": 4.25}}
    assert bh.warning_of({**_bell(run), "payload": refresh})["used_pct"] == 90.0
    w = bh.warning_of({**_bell(run), "event_type": bh.EVENTS[1], "payload": app})
    assert (w["key"], w["period"], w["used_pct"]) == ("app/tripplanner", "day", 85.0)


def test_a_job_bell_without_its_own_day_cap_goes_to_the_provider_line():
    keys = {"bedrock/global", "bedrock/job:place_extract"}
    assert bh.resolve_key("bedrock/job:place_extract", keys) == "bedrock/job:place_extract"
    assert bh.resolve_key("bedrock/job:place_shape", keys) == "bedrock/global"
    assert bh.resolve_key("openai/job:x", keys) is None and bh.resolve_key(None, keys) is None


def test_a_budget_bell_links_to_its_line():
    payload = cost_guard.ConnectionBudget("probe", 10.0, 8.37).summary()
    assert notification_labels.label_and_page(EVENT, payload, 7) == (
        "AI spending passed a budget line",
        "/admin/ai-gateway?tab=budgets&budget=llm_connection%2Fconnection%3Aprobe&notice=7")
    near = ops_checks.EVENT_TYPE_PREFIX + "llm_spend_alert.tripplanner.near"
    assert notification_labels.label_and_page(near, {"title": "x"}, 8)[1] == (
        "/admin/ai-gateway?tab=budgets&budget=app%2Ftripplanner&notice=8")
    assert notification_labels.label_and_page(ops_checks.EVENT_TYPE_PREFIX + "rds_cpu", {}, 9)[1] == "/admin/overview"


def test_a_source_that_cannot_be_read_is_named_never_shown_as_fine(monkeypatch):
    async def broken(conn, now):
        raise OSError("down")

    async def fine(conn, now):
        return [_line(10, 9), _line(10, 1, scope="connection:other")]

    class Pool:
        def acquire(self):
            return self

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def fetch(self, *a):
            return []

        async def fetchval(self, *a):
            return None
    monkeypatch.setattr(bh, "SOURCES", {"spend_budgets": broken, "llm_connections": fine})
    out = asyncio.run(bh.read(Pool(), budget="llm_connection/connection:other", now=NOW))
    assert out["errors"] == [{"source": "spend_budgets", "error": "OSError"}]
    assert [x["state"] for x in out["lines"]] == ["warning", "ok"] and out["counts"]["warning"] == 1
    assert out["focus"] == "llm_connection/connection:other" and out["time_zone"] == "UTC"


class _CrmPool:
    def __init__(self, cap):
        self.cap = cap

    async def fetchval(self, sql, app):
        assert app == "crm"
        return self.cap


def _crm(monkeypatch, *, usage, near=80.0, env="dev"):
    asked = []

    async def crm_usage(authorization, start, end):
        asked.append((authorization, start.isoformat(), end.isoformat()))
        return (usage, {}) if "rows" in usage else (None, usage)

    async def near_pct(authorization):
        return near

    async def environment(authorization):
        return env
    monkeypatch.setattr(platform_apps, "crm_llm_usage_rows", crm_usage)
    monkeypatch.setattr(spend_rules_view, "crm_near_pct", near_pct)
    monkeypatch.setattr(spend_rules_view, "crm_environment", environment)
    return asked


@pytest.mark.parametrize("spent,near,env,state,stops", [
    (5.0, 80.0, "dev", "reached", True), (3.5, 70.0, "prod", "warning", False), (3.4, 70.0, "dev", "ok", True),
    (3.4, 70.0, None, "ok", None)])
def test_the_crm_daily_budget_is_a_line_with_the_crms_own_figures(monkeypatch, spent, near, env, state, stops):
    asked = _crm(monkeypatch, usage={"rows": [{"cost_usd": spent - 1}, {"cost_usd": 1}]}, near=near, env=env)
    [x], error = asyncio.run(bh._read_crm(_CrmPool(5.0), NOW, "Bearer t", asyncio.Semaphore(1)))
    assert error is None and asked == [("Bearer t", "2026-12-01", "2026-12-01")]
    assert (x["key"], x["tier"], x["period"], x["state"], x["stops"]) == ("app/crm", "app", "day", state, stops)
    assert (x["cap_usd"], x["alert_pct"], x["label"]) == (5.0, near, "Partner CRM")


def test_a_crm_that_does_not_answer_is_named_and_no_budget_asks_nothing(monkeypatch):
    down = {"status": "unavailable", "reason": "cognito_session_required", "cost_usd": 0.0}
    asked = _crm(monkeypatch, usage=down)
    assert asyncio.run(bh._read_crm(_CrmPool(5.0), NOW, None, asyncio.Semaphore(1))) == (
        [], {"source": "crm_budget", "error": "cognito_session_required"})
    assert asyncio.run(bh._read_crm(_CrmPool(None), NOW, None, asyncio.Semaphore(1))) == ([], None) and len(asked) == 1
    _crm(monkeypatch, usage={"rows": [{"cost_usd": 1.0}]}, near=None)
    assert asyncio.run(bh._read_crm(_CrmPool(5.0), NOW, "Bearer t", asyncio.Semaphore(1))) == (
        [], {"source": "crm_budget", "error": "alert_level_unreadable"})


class _StageConn:
    async def fetch(self, sql, stages, app):
        assert stages == ["tp_search_embed"] and app == "tripplanner"
        return [{"stage": "tp_search_embed", "calls": 3, "cost_usd": 0.9}]


def test_a_tripplanner_stage_cap_is_a_line_only_when_set(monkeypatch):
    caps = {"tp_compose": None, "tp_search_embed": 1.0}
    monkeypatch.setattr(spend_rules_view, "tp_stage_caps", lambda: caps)
    monkeypatch.setattr(spend_rules_view, "tp_near_ratio", lambda: 0.8)
    monkeypatch.setattr(spend_rules_view, "environment", lambda key: "dev")
    [x] = asyncio.run(bh._app_stages(_StageConn(), NOW))
    assert (x["key"], x["tier"], x["state"], x["alert_pct"], x["stops"]) == (
        "app/tripplanner:tp_search_embed", "app_stage", "warning", 80.0, True)
    caps["tp_search_embed"] = None
    assert asyncio.run(bh._app_stages(_StageConn(), NOW)) == []
    monkeypatch.setattr(spend_rules_view, "tp_near_ratio", lambda: None)
    with pytest.raises(ValueError):
        asyncio.run(bh._app_stages(_StageConn(), NOW))


def test_the_strip_carries_the_crm_line_and_its_error(monkeypatch):
    class Pool(_CrmPool):
        def acquire(self):
            return self

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def fetch(self, *a):
            return []
    monkeypatch.setattr(bh, "SOURCES", {})
    _crm(monkeypatch, usage={"rows": [{"cost_usd": 6.0}]})
    out = asyncio.run(bh.read(Pool(5.0), now=NOW, authorization="Bearer t"))
    assert out["counts"]["reached"] == 1 and out["errors"] == []
    _crm(monkeypatch, usage={"status": "error", "reason": None, "cost_usd": 0.0})
    out = asyncio.run(bh.read(Pool(5.0), now=NOW, authorization="Bearer t"))
    assert out["lines"] == [] and out["errors"] == [{"source": "crm_budget", "error": "error"}]


def test_the_strip_holds_two_pool_connections_at_most(monkeypatch):
    held = {"now": 0, "most": 0}

    class Pool(_CrmPool):
        def acquire(self):
            return self

        async def __aenter__(self):
            held["now"] += 1
            held["most"] = max(held["most"], held["now"])
            return self

        async def __aexit__(self, *a):
            held["now"] -= 1
            return False

        async def fetch(self, *a):
            return []

    async def slow(conn, now):
        await asyncio.sleep(0)
        return []
    monkeypatch.setattr(bh, "SOURCES", {str(i): slow for i in range(7)})
    asyncio.run(bh.read(Pool(None), now=NOW))
    assert held["most"] == bh.MAX_CONNECTIONS == 2


@pytest.mark.parametrize("usage,near", [
    ({"rows": None}, 80.0), ({"rows": [{"cost_usd": None}]}, 80.0), ({"rows": [{}]}, 80.0)])
def test_a_crm_answer_without_its_figures_is_an_error_not_zero(monkeypatch, usage, near):
    _crm(monkeypatch, usage=usage, near=near)
    lines, error = asyncio.run(bh._read_crm(_CrmPool(5.0), NOW, "Bearer t", asyncio.Semaphore(1)))
    assert lines == [] and error["source"] == "crm_budget"
