"""AA-1310 — the budget-health strip against the bells themselves, on real Postgres.

Each budget is brought over its alert level, its own bell function rings, and the strip must show the percent the bell
wrote (payload and text), on the line the bell links to. Then the month rolls over: the line starts at 0 % and keeps the
bell's percent as last month's warning. Invented stage and model; every row is removed again.
"""
import json
import os
import sys
from datetime import datetime, timedelta, timezone

import asyncpg
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402
from api.services import budget_health as bh  # noqa: E402
from api.services import platform_apps, spend_rules_view  # noqa: E402
from shared import cost_guard, ops_checks  # noqa: E402
from shared.llm_client import central_budget as cb  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
STAGE = "aa1310_probe_stage"
CONNECTION = "openai-direct"


@pytest_asyncio.fixture
async def pool():
    p = await asyncpg.create_pool(DSN, min_size=1, max_size=6)
    before = await p.fetchrow("SELECT monthly_budget_usd, enabled FROM shared.llm_provider_connection "
                              "WHERE connection_key = $1", CONNECTION)
    jev = await p.fetchrow("SELECT per_day_usd, alert_pct FROM shared.spend_budget "
                           "WHERE provider = 'jev' AND scope = 'global'")
    tp = await p.fetchval("SELECT default_daily_budget_usd FROM shared.llm_app_profile WHERE app = 'tripplanner'")

    async def clean():
        await p.execute("DELETE FROM shared.llm_call_log WHERE stage = $1", STAGE)
        await p.execute("DELETE FROM shared.notifications WHERE event_type = ANY($1::text[])", bh.EVENTS)
        await p.execute("DELETE FROM shared.spend_budget WHERE provider = 'llm' AND scope = $1", f"stage:{STAGE}")
    await clean()
    yield p
    await clean()
    await p.execute("UPDATE shared.llm_provider_connection SET monthly_budget_usd = $2, enabled = $3 "
                    "WHERE connection_key = $1", CONNECTION, before["monthly_budget_usd"], before["enabled"])
    await p.execute("UPDATE shared.spend_budget SET per_day_usd = $1, alert_pct = $2 "
                    "WHERE provider = 'jev' AND scope = 'global'", jev["per_day_usd"], jev["alert_pct"])
    await p.execute("UPDATE shared.llm_app_profile SET default_daily_budget_usd = $1 WHERE app = 'tripplanner'", tp)
    await p.close()


async def _spend(pool, usd, *, provider="openai", account=None, app="cis"):
    await pool.execute("INSERT INTO shared.llm_call_log (stage, role, model, quality_signal, cost_usd, app, provider, "
                       "account) VALUES ($1, 'writer', 'zz-model', '{}'::jsonb, $2, $3, $4, $5)",
                       STAGE, usd, app, provider, account)


async def _bell(pool):
    r = await pool.fetchrow("SELECT id, event_type, payload FROM shared.notifications "
                            "WHERE event_type = ANY($1::text[]) ORDER BY id DESC LIMIT 1", bh.EVENTS)
    return r["id"], r["event_type"], json.loads(r["payload"]) if isinstance(r["payload"], str) else r["payload"]


async def _strip_line(pool, now=None):
    """The strip as the newest bell's link opens it: (the payload of the bell, the line it leads to)."""
    ident, event, payload = await _bell(pool)
    out = await bh.read(pool, budget=bh.budget_key(event, payload), notice=ident, now=now)
    assert out["errors"] == []
    found = [x for x in out["lines"] if x["key"] == out["focus"] and x["warning"] and x["warning"]["id"] == ident]
    assert len(found) == 1, (out["focus"], [x["key"] for x in out["lines"]])
    return payload, found[0]


async def test_connection_bell_and_strip_show_one_percent_and_it_survives_the_month(pool):
    await pool.execute("UPDATE shared.llm_provider_connection SET monthly_budget_usd = 10, enabled = true "
                       "WHERE connection_key = $1", CONNECTION)
    await _spend(pool, 8.37, account=CONNECTION)
    async with pool.acquire() as conn:
        b = (await cost_guard.connection_budgets(conn, {CONNECTION: 10.0}))[CONNECTION]
        assert await cost_guard.maybe_alert_connection(conn, b)
    payload, x = await _strip_line(pool)
    assert "84%" in payload["message"] and f"{x['used_pct']:.0f}%" == "84%" and x["state"] == "warning"
    assert x["warning"]["running"] and x["warning"]["used_pct"] == x["used_pct"]
    # the next month: the warning keeps its own period (the running figure itself is read from now() in SQL)
    later = (datetime.now(timezone.utc).replace(day=1) + timedelta(days=32)).replace(day=2)
    _, x = await _strip_line(pool, now=later)
    assert not x["warning"]["running"] and f"{x['warning']['used_pct']:.0f}%" == "84%"


async def test_provider_day_bell_and_strip_show_one_percent(pool):
    await pool.execute("UPDATE shared.spend_budget SET per_day_usd = 10, alert_pct = 80 "
                       "WHERE provider = 'jev' AND scope = 'global'")
    await _spend(pool, 8.6, provider="typesafe")
    budget = await cost_guard.load_run_budget(pool, "jev", "aa1310_probe_kind")
    assert await cost_guard.maybe_alert(pool, budget)
    payload, x = await _strip_line(pool)
    assert x["key"] == "jev/global" and x["period"] == "day"
    assert x["used_pct"] == round(budget.day_used_pct(), 4) and f"{x['used_pct']:.0f}%" in payload["message"]


async def test_central_month_bell_and_strip_show_one_percent(pool):
    scope = f"stage:{STAGE}"
    await pool.execute("INSERT INTO shared.spend_budget (provider, scope, per_day_usd, per_month_usd, hard_stop, "
                       "alert_pct) VALUES ('llm', $1, 100, 10, false, 70)", scope)
    await _spend(pool, 7.5)
    row = cb.CentralBudget(scope, per_day_usd=100.0, per_month_usd=10.0, alert_pct=70)
    async with pool.acquire() as conn:
        spend = await cb.read_spend(conn, row)
        summary = cb.summary(row, spend)
        assert await cost_guard.maybe_alert_central(conn, summary, alert_pct=70, stopped=False, message="near")
    payload, x = await _strip_line(pool)
    assert x["period"] == "month" and x["state"] == "warning" and x["alert_pct"] == 70
    assert round(x["used_pct"], 1) == payload["used_pct"] == 75.0


async def test_tripplanner_cap_and_its_ops_check_agree(pool):
    now = datetime.now(timezone.utc)
    await pool.execute("UPDATE shared.llm_app_profile SET default_daily_budget_usd = 10 WHERE app = 'tripplanner'")
    already = await pool.fetchval("SELECT coalesce(sum(cost_usd), 0)::float FROM shared.llm_call_log WHERE "
                                  "app = 'tripplanner' AND created_at >= date_trunc('day', now(), 'UTC')")
    await _spend(pool, 9.0 - already, app="tripplanner")
    [finding] = await ops_checks.app_spend_findings(pool, now=now)
    assert (await ops_checks.raise_alert(pool, finding, now=now))["bell"]
    _, x = await _strip_line(pool, now=now)
    assert x["key"] == "app/tripplanner" and x["used_pct"] == 90.0 and "90.0 %" in finding.summary


async def test_the_crm_and_stage_caps_are_lines_and_a_silent_crm_is_an_error(pool, monkeypatch):
    before = await pool.fetchval("SELECT default_daily_budget_usd FROM shared.llm_app_profile WHERE app = 'crm'")
    monkeypatch.setattr(spend_rules_view, "tp_stage_caps", lambda: {"tp_compose": 2.0, "tp_search_embed": None})
    monkeypatch.setattr(spend_rules_view, "tp_near_ratio", lambda: 0.8)

    async def near(authorization):
        return 80.0

    async def environment(authorization):
        return "dev"

    async def usage(authorization, start, end_exclusive):
        return {"status": "ok", "cost_usd": 5.0} if authorization else {"status": "unavailable", "reason": "no_session"}
    monkeypatch.setattr(platform_apps, "crm_llm_usage", usage)
    monkeypatch.setattr(spend_rules_view, "crm_near_pct", near)
    monkeypatch.setattr(spend_rules_view, "crm_environment", environment)
    try:
        await pool.execute("UPDATE shared.llm_app_profile SET default_daily_budget_usd = 5 WHERE app = 'crm'")
        out = await bh.read(pool, authorization="Bearer t")
        states = {x["key"]: x["state"] for x in out["lines"]}
        assert out["errors"] == [] and states["app/crm"] == "reached"
        assert "app/tripplanner:tp_compose" in states and "app/tripplanner:tp_search_embed" not in states
        silent = await bh.read(pool)
        assert silent["errors"] == [{"source": "crm_budget", "error": "no_session"}]
        assert "app/crm" not in {x["key"] for x in silent["lines"]}
    finally:
        await pool.execute("UPDATE shared.llm_app_profile SET default_daily_budget_usd = $1 WHERE app = 'crm'", before)
