"""AA-1279 part 2 — the vendor cost reports (Anthropic Admin API cost report, OpenAI organization costs API) read with a
read-only admin key, and the ``vendor_cost`` field of the gateway status (services/llm_cost/vendor_status.py,
GET /admin/ai-gateway/providers). Recorded fixtures (tests/unit/fixtures/aa1279/, invented amounts in each API's
response shape); no real call, no real key, no DB."""
from __future__ import annotations

import asyncio
import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from api.services import ai_gateway as gw
from services.llm_cost import reconcile, vendor_status
from shared.llm_client import connections
from shared.llm_client.connections import ProviderConnection

FIX = Path(__file__).resolve().parent / "fixtures" / "aa1279"
NOV, DEC = date(2026, 11, 1), date(2026, 12, 1)
NOW = datetime(2026, 12, 5, 9, tzinfo=timezone.utc)


def _fixture(name):
    return json.loads((FIX / name).read_text(encoding="utf-8"))


class Http:
    def __init__(self, pages):
        self.pages, self.requests = list(pages), []

    def get(self, url, params=None, headers=None):
        self.requests.append((url, list(params), dict(headers)))
        resp = MagicMock(status_code=200, text="")
        resp.json.return_value = self.pages.pop(0)
        return resp


def _expected_anthropic(scope=None):
    out: dict[date, float] = {}
    for page in ("anthropic_cost_report_p1.json", "anthropic_cost_report_p2.json"):
        for b in _fixture(page)["data"]:
            d = date.fromisoformat(b["starting_at"][:10])
            out[d] = round(sum(float(r["amount"]) for r in b["results"]
                               if scope is None or r["workspace_id"] == scope) / 100, 6)
    return out


# ── the vendor clients, on recorded responses ──────────────────────────────────────────────────────────────────────

def test_the_anthropic_cost_report_reads_a_month_over_two_pages():
    http = Http([_fixture("anthropic_cost_report_p1.json"), _fixture("anthropic_cost_report_p2.json")])
    out = reconcile.fetch_anthropic_costs("adm-zz", NOV, DEC, http=http)
    assert len(out) == 30 and {d: round(v, 6) for d, v in out.items()} == _expected_anthropic()
    url, params, headers = http.requests[0]
    assert url == "https://api.anthropic.com/v1/organizations/cost_report"
    assert ("bucket_width", "1d") in params and ("limit", "31") in params
    assert ("starting_at", "2026-11-01T00:00:00Z") in params and ("ending_at", "2026-12-01T00:00:00Z") in params
    assert headers == {"x-api-key": "adm-zz", "anthropic-version": "2023-06-01"}
    assert ("page", "page_zz2") in http.requests[1][1]


def test_the_anthropic_cost_report_keeps_one_workspace_when_scoped():
    http = Http([_fixture("anthropic_cost_report_p1.json"), _fixture("anthropic_cost_report_p2.json")])
    out = reconcile.fetch_anthropic_costs("adm-zz", NOV, DEC, "wrkspc_zz", http=http)
    assert {d: round(v, 6) for d, v in out.items()} == _expected_anthropic("wrkspc_zz")
    assert ("group_by[]", "workspace_id") in http.requests[0][1]


def test_the_openai_costs_api_reads_a_month():
    body = _fixture("openai_costs.json")
    http = Http([body])
    out = reconcile.fetch_openai_costs("adm-zz", NOV, DEC, http=http)
    expected = {datetime.fromtimestamp(b["start_time"], tz=timezone.utc).date():
                round(sum(r["amount"]["value"] for r in b["results"]), 6) for b in body["data"]}
    assert len(out) == 30 and {d: round(v, 6) for d, v in out.items()} == expected
    url, params, headers = http.requests[0]
    assert url == "https://api.openai.com/v1/organization/costs" and ("bucket_width", "1d") in params
    assert headers == {"Authorization": "Bearer adm-zz"}


def test_a_month_reconciles_once_the_admin_keys_are_named(monkeypatch):
    """Both vendors connected (usage secret named, a recorded month): every vendor day carries a figure; without a name
    nothing is read and the days are not_configured."""
    from tests.unit.test_aa1279_reconcile import DB, Pool, POLICY

    anthropic = ProviderConnection(connection_key="zz-anthropic", kind="anthropic", auth_mode="api_key", label="a",
                                   data_scope="vendor_direct", enabled=True, secret_name="aa-llm/dev/zz-anthropic")
    openai = ProviderConnection(connection_key="zz-openai", kind="openai", auth_mode="api_key", label="o",
                                data_scope="vendor_direct", enabled=True, secret_name="aa-llm/dev/zz-openai")
    expected = _expected_anthropic()
    logged = [{"account": "zz-anthropic", "day": d, "usd": v, "calls": 3} for d, v in expected.items()]
    policy_rows = [{"connection_key": k, "alert_pct": 80, "hard_stop": True,
                    "usage_secret_name": f"aa-llm/dev/{k}-usage", "usage_scope_id": None, "notes": None,
                    "updated_at": None, "updated_by": "admin:zz"}
                   for k in ("zz-anthropic",)]
    secrets = MagicMock(return_value=json.dumps({"admin_key": "adm-zz"}))
    monkeypatch.setattr(connections, "_fetch_secret", secrets)

    def anthropic_fetch(key, start, end, scope=None):
        return reconcile.fetch_anthropic_costs(key, start, end, scope, http=Http(
            [_fixture("anthropic_cost_report_p1.json"), _fixture("anthropic_cost_report_p2.json")]))

    openai_fetch = MagicMock()
    db = DB(conns=[anthropic, openai], logged=logged, policies=policy_rows)
    out = asyncio.run(reconcile.reconcile(Pool(db), days=30, end_day=date(2026, 11, 30), today=NOW.date(),
                                          fetchers={"anthropic": anthropic_fetch, "openai": openai_fetch},
                                          policy=POLICY))
    statuses = out["connections"]["zz-anthropic"]["statuses"]
    assert statuses == {"ok": 30} and out["connections"]["zz-openai"]["statuses"] == {"not_configured": 30}
    openai_fetch.assert_not_called()
    assert out["coverage"]["compared_pct"] == 100.0
    assert "adm-zz" not in json.dumps(out, default=str) and "adm-zz" not in repr(db.executed)


# ── the gateway status field ────────────────────────────────────────────────────────────────────────────────────────

def _r(day, status, provider=None, logged=1.0, details=None):
    return {"connection_key": "zz-anthropic", "day": day, "source": "anthropic_cost_report", "status": status,
            "logged_usd": logged, "provider_usd": provider, "details": json.dumps(details or {}),
            "checked_at": datetime(2026, 12, 5, 2, tzinfo=timezone.utc)}


def test_the_state_without_a_key_is_not_connected():
    assert vendor_status.state_of(None, [_r(date(2026, 12, 1), "ok", 1.0)]) == ("not_connected", None)
    assert vendor_status.state_of("aa-llm/dev/zz", []) == ("pending", None)
    assert vendor_status.state_of("aa-llm/dev/zz", [_r(date(2026, 12, 1), "not_configured")]) == ("pending", None)
    assert vendor_status.state_of("aa-llm/dev/zz", [_r(date(2026, 12, 1), "ok", 1.0)]) == ("connected", None)
    state, error = vendor_status.state_of("aa-llm/dev/zz", [_r(date(2026, 12, 1), "error",
                                                               details={"error": "HTTP 401"})])
    assert state == "error" and error == "HTTP 401"


def test_month_to_date_counts_only_days_with_a_vendor_figure():
    rows = [_r(date(2026, 12, 1), "ok", 1.0, 1.02), _r(date(2026, 12, 2), "mismatch", 2.0, 1.5),
            _r(date(2026, 12, 3), "error", None, 0.7)]
    assert vendor_status.month_to_date(rows) == {"provider_usd": 3.0, "logged_usd": 2.52, "days_compared": 2,
                                                 "days_mismatch": 1, "last_day": "2026-12-02"}


def test_the_credit_on_vendor_figures():
    est = {"recorded_usd": 500.0, "since": "2026-11-20T10:00:00+00:00"}
    out = vendor_status.credit_on_vendor_basis(est, {date(2026, 11, 21): 4.0, date(2026, 11, 22): 6.0}, 1.5, 0.5)
    assert out == {"estimated_left_usd": 488.0, "recorded_usd": 500.0, "since": "2026-11-20T10:00:00+00:00",
                   "vendor_spent_usd": 10.0, "logged_unreported_usd": 2.0, "basis": "vendor_report"}
    assert vendor_status.credit_on_vendor_basis({"recorded_usd": None, "since": None}, {}, 0, 0) is None


class StatusConn:
    """The reads of vendor_status.read: registry, policies, reconcile rows, the credit ledger, the logged spend."""

    def __init__(self, conns, policies, rows, entries=(), logged=0.25):
        self.conns, self.policies, self.rows, self.entries, self.logged = conns, policies, rows, list(entries), logged
        self.logged_args: list = []

    async def fetch(self, sql, *args):
        if "FROM shared.llm_provider_connection" in sql:
            return [{k: getattr(c, k) for k in connections._COLUMNS} for c in self.conns]
        if "FROM shared.llm_connection_cost_policy" in sql:
            return self.policies
        if "FROM shared.llm_cost_reconcile" in sql:
            return [r for r in self.rows if r["connection_key"] in args[0] and r["day"] >= args[1]]
        if "FROM shared.provider_credit_topup" in sql:
            return self.entries
        raise AssertionError(sql)

    async def fetchrow(self, sql, *args):
        assert "FROM shared.llm_call_log" in sql
        self.logged_args.append(args)
        return {"spent": self.logged}


def _vendor(key, kind):
    return ProviderConnection(connection_key=key, kind=kind, auth_mode="api_key", label=key,
                              data_scope="vendor_direct", enabled=True, secret_name=f"aa-llm/dev/{key}")


def test_read_with_no_key_is_not_connected_and_reads_no_ledger():
    conn = StatusConn([_vendor("zz-anthropic", "anthropic"), _vendor("zz-openai", "openai")], policies=[],
                      rows=[])
    out = asyncio.run(vendor_status.read(conn, NOW))
    assert set(out) == {"zz-anthropic", "zz-openai"}
    for v in out.values():
        assert v["state"] == "not_connected" and v["credit"] is None and v["month_to_date"] is None
        assert v["usage_secret_name"] is None
    assert conn.logged_args == []


def test_read_connected_with_a_recorded_balance():
    policies = [{"connection_key": "zz-anthropic", "alert_pct": 80, "hard_stop": True,
                 "usage_secret_name": "aa-llm/dev/zz-anthropic-usage", "usage_scope_id": None, "notes": None,
                 "updated_at": None, "updated_by": "admin:zz"}]
    rows = [_r(date(2026, 11, 29), "ok", 2.0, 2.01), _r(date(2026, 12, 1), "ok", 3.0, 3.02),
            _r(date(2026, 12, 4), "mismatch", 4.0, 3.0)]
    entries = [{"id": 1, "connection_key": "zz-anthropic", "kind": "opening_balance",
                "effective_at": datetime(2026, 11, 28, 12, tzinfo=timezone.utc), "amount_usd": 100.0, "note": None,
                "created_by": "admin:zz", "created_at": datetime(2026, 11, 28, 12, tzinfo=timezone.utc)}]
    conn = StatusConn([_vendor("zz-anthropic", "anthropic")], policies, rows, entries, logged=0.25)
    v = asyncio.run(vendor_status.read(conn, NOW))["zz-anthropic"]
    assert v["state"] == "connected" and v["source"] == "anthropic_cost_report"
    assert v["month_to_date"]["provider_usd"] == 7.0 and v["month_to_date"]["days_mismatch"] == 1
    assert v["credit"]["vendor_spent_usd"] == 9.0               # 29/11 + 01/12 + 04/12, after the anchor day
    assert v["credit"]["logged_unreported_usd"] == 0.5          # the anchor day after 12:00 + the days after 04/12
    assert v["credit"]["estimated_left_usd"] == 90.5
    after = [a for a in conn.logged_args if a[1] == datetime(2026, 12, 5, tzinfo=timezone.utc)]
    assert after and after[0][2] == NOW


def test_the_providers_page_balance_carries_the_vendor_cost(monkeypatch):
    from shared import provider_credit

    async def balances(pool):
        return {"zz-openai": {"usd": 4.0, "source": "topups_minus_logged_spend"}}

    async def read(pool, now=None):
        return {"zz-openai": {"state": "not_connected"}}

    monkeypatch.setattr(provider_credit, "balances", balances)
    monkeypatch.setattr(vendor_status, "read", read)
    out = asyncio.run(gw._read_credit(object()))
    assert out == {"zz-openai": {"usd": 4.0, "source": "topups_minus_logged_spend",
                                 "vendor_cost": {"state": "not_connected"}}}

    async def broken(pool, now=None):
        raise RuntimeError("zz down")

    monkeypatch.setattr(vendor_status, "read", broken)
    out = asyncio.run(gw._read_credit(object()))
    assert out["zz-openai"]["usd"] == 4.0 and out["zz-openai"]["vendor_cost"] == {"state": "unreadable"}
