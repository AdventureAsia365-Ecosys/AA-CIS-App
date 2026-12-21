"""AA-1464 — no budget alert for an LLM connection that is switched off.

A switched-off connection (registry ``enabled = false``) with a monthly budget never rings (no admin bell, no ops
e-mail) and its state reads ``off``, not ``stopped`` (shared/cost_guard.py ConnectionBudget, the loader in
shared/llm_client/connection_budget.py, the admin reads in api/services/ai_gateway.py and llm_connections.py). Once it
is switched on the normal rule applies, "0 USD = no spend allowed" included. Connections that are on are unchanged.
No database (a fake connection), no network; invented connection keys and amounts only."""
import asyncio
import dataclasses
from unittest.mock import AsyncMock, MagicMock

import pytest

from api.services import ai_gateway
from shared import cost_guard
from shared.llm_client import connection_budget, connections
from shared.llm_client.connections import ProviderConnection


def _budget(enabled: bool, cap: float = 0.0, spent: float = 0.0, key: str = "conn-west") -> cost_guard.ConnectionBudget:
    return cost_guard.ConnectionBudget(connection_key=key, monthly_budget_usd=cap, month_spent_usd=spent,
                                       enabled=enabled)


def _row(key: str, enabled: bool, cap) -> ProviderConnection:
    return ProviderConnection(connection_key=key, kind="bedrock", auth_mode="task_role", label=key,
                              data_scope="aws_only", enabled=enabled, monthly_budget_usd=cap)


# ── cost_guard.ConnectionBudget ───────────────────────────────────────────────────────────────────────────────────

def test_off_with_a_zero_cap_does_not_alert_and_reads_off():
    b = _budget(enabled=False)
    assert b.reached and not b.alerting and b.state == "off"
    assert b.summary()["state"] == "off"


def test_on_with_a_zero_cap_alerts_and_stops():
    b = _budget(enabled=True)
    assert b.alerting and b.stops and b.state == "stopped"


def test_off_keeps_the_stop_on_the_direct_paths():
    # an off connection must not spend either: the cap still answers "stop" if a direct path reaches it
    assert _budget(enabled=False).stops is True


@pytest.mark.parametrize("cap, spent, state", [(10.0, 1.0, "ok"), (10.0, 9.0, "alert"), (10.0, 11.0, "stopped")])
def test_on_connections_are_unchanged(cap, spent, state):
    default = cost_guard.ConnectionBudget(connection_key="conn-east", monthly_budget_usd=cap, month_spent_usd=spent)
    assert default.enabled is True and default.state == state
    assert _budget(enabled=True, cap=cap, spent=spent).state == state


def test_maybe_alert_connection_writes_nothing_for_an_off_connection():
    conn = MagicMock()
    conn.fetchval = AsyncMock(return_value=None)
    conn.execute = AsyncMock()
    assert asyncio.run(cost_guard.maybe_alert_connection(conn, _budget(enabled=False))) is False
    conn.fetchval.assert_not_awaited()
    conn.execute.assert_not_awaited()


def test_connection_budgets_marks_the_switch():
    conn = MagicMock()
    out = asyncio.run(cost_guard.connection_budgets(
        conn, {"conn-west": 0, "conn-east": 0, "conn-none": None}, {},
        spent={}, enabled={"conn-west": False}))
    assert set(out) == {"conn-west", "conn-east"}
    assert out["conn-west"].state == "off" and out["conn-east"].state == "stopped"   # a key left out counts as on


# ── the loader (shared/llm_client/connection_budget.py) ──────────────────────────────────────────────────────────

@pytest.fixture
def loader(monkeypatch):
    alerts = []
    monkeypatch.setattr(cost_guard, "read_cost_policies", AsyncMock(return_value={}))
    monkeypatch.setattr(cost_guard, "connection_month_spend", AsyncMock(return_value={}))
    monkeypatch.setattr(cost_guard, "maybe_alert_connection",
                        AsyncMock(side_effect=lambda c, b: alerts.append(b.connection_key)))
    fake = MagicMock()
    fake.close = AsyncMock()
    monkeypatch.setattr(connections, "_connect", AsyncMock(return_value=fake))
    return alerts


def test_the_loader_does_not_alert_an_off_connection_with_a_zero_cap(loader):
    out = asyncio.run(connection_budget._load((("conn-west", 0.0, False),)))
    assert loader == [] and out["conn-west"].state == "off"


def test_the_loader_alerts_and_stops_once_it_is_on(loader):
    out = asyncio.run(connection_budget._load((("conn-west", 0.0, True),)))
    assert loader == ["conn-west"] and out["conn-west"].stops


def test_the_loader_leaves_on_connections_as_they_were(loader):
    out = asyncio.run(connection_budget._load((("conn-east", 10.0, True), ("conn-west", 0.0, False))))
    assert loader == [] and out["conn-east"].state == "ok" and out["conn-west"].state == "off"


def test_switching_a_connection_on_reloads_the_state(monkeypatch):
    rows = {"conn-west": _row("conn-west", False, 0.0)}
    monkeypatch.setattr(connections, "registry_rows_sync", lambda: dict(rows))
    seen = []

    def run(fn):
        seen.append(fn)
        return {"conn-west": _budget(enabled=rows["conn-west"].enabled)}

    monkeypatch.setattr(connections, "run_sync", run)
    connection_budget.invalidate()
    try:
        assert connection_budget.budget_of("conn-west").state == "off"
        rows["conn-west"] = dataclasses.replace(rows["conn-west"], enabled=True)
        assert connection_budget.budget_of("conn-west").state == "stopped"      # the switch is part of the cache key
        assert len(seen) == 2
    finally:
        connection_budget.invalidate()


# ── the admin read (AI gateway > Budgets) ────────────────────────────────────────────────────────────────────────

def test_the_budgets_page_row_shows_off():
    rows = ai_gateway.connection_budget_rows(
        [{"connection_key": "conn-west", "kind": "bedrock", "label": "West", "enabled": False}],
        {"conn-west": _budget(enabled=False).summary()}, {}, {})
    assert rows[0]["state"] == "off" and rows[0]["enabled"] is False and rows[0]["monthly_budget_usd"] == 0.0
