"""AA-1279 part 1 (root ecosystem audit S300 section 7.1, risk 8, D6) — one test per reconciliation defect the S300
capacity review found, against a fake database (the payer-change SQL itself runs on Postgres in
tests/integration/test_aa1279_reconcile_pg.py). Invented accounts (AWS documentation examples), amounts and keys only.

1. The percent rule: a small day 1,924 % off was ``ok`` (|gap| <= max(0.05 USD, 5 %)); now a gap at or above the noise
   floor must stay within the percent, and below it the ratio rule flags a day many times off; all four are settings.
2. Switched-off connections: a disabled connection on the main account repeated its rows; one with no account wrote
   ``error`` every day. Neither writes now; their spend still counts in the account group.
3. Guardrail charges (the CRM's scrub) sat on the provider side of the main account.
4. The LLM serving account had no stored Cost Explorer figure (``no_data`` every day): the check now fetches it through
   its reader role, filtered on its own account (it is also the payer of the LLM fallback account).
5. The payer-change corner: a fetch taken right after an account changed payer showed an earlier day at about $0.
6. Coverage: the run says how much of the window's logged spend it compared, and the nightly window is a setting.
"""
from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import MagicMock

import pytest

from services.jobs import llm_cost_reconcile_job as job
from services.llm_cost import reconcile
from services.llm_cost import reconcile_settings as rs
from shared.aws_client import cost_explorer as ce
from shared.llm_client import connections
from shared.llm_client.connections import ProviderConnection

TODAY = date(2026, 12, 5)
MAIN, FALLBACK, SERVING = "111122223333", "444455556666", "777788889999"
POLICY = reconcile.Policy(tolerance_pct=5.0, noise_floor_usd=0.01, ratio_limit=2.0, ratio_floor_usd=0.0005,
                          nightly_days=7,
                          view_changes={"zz-fallback": (date(2026, 11, 11), 7), "zz-main": (date(2026, 12, 1), None)})


def _bedrock(key, account=None, enabled=True, task_role=False):
    return ProviderConnection(connection_key=key, kind="bedrock", auth_mode="task_role" if task_role else "assume_role",
                              label=key, data_scope="aws_only", enabled=enabled, account_id=account,
                              region="us-west-1", role_name=None if task_role else "ZZ-Invoker",
                              external_id=None if task_role else "zz-ext")


def _vendor(key, kind="openai", enabled=True):
    return ProviderConnection(connection_key=key, kind=kind, auth_mode="api_key", label=key,
                              data_scope="vendor_direct", enabled=enabled, secret_name=f"aa-llm/dev/{key}")


def _row(c: ProviderConnection) -> dict:
    return {k: getattr(c, k) for k in connections._COLUMNS}


def _ce(account, day, usage, fetched_at, service="Amazon Bedrock", guardrail=None, split_usage_types=True):
    """A stored Cost Explorer row: record types in raw and, for "Amazon Bedrock", the usage-type split (``guardrail``
    USD of Guardrail units) unless ``split_usage_types`` is False (a row fetched before AA-1279)."""
    raw = {"Keys": [service], "record_types": {"Usage": float(usage)}}
    if service == ce.BEDROCK_SERVICE and split_usage_types:
        raw["usage_types"] = {"USW1-zz-model-input-tokens": float(usage) - float(guardrail or 0)}
        if guardrail:
            raw["usage_types"]["USW1-Guardrail-SensitiveInformationPolicyPaidUnitsConsumed"] = float(guardrail)
    return {"account_id": account, "service": service, "period_start": day, "amount_usd": Decimal(str(usage)),
            "raw": json.dumps(raw), "fetched_at": fetched_at}


def _accepted(row, changed_on, trust_after):
    """The payer-change filter of reconcile._CE_DAYS_SQL, for the fake (Postgres runs the real one)."""
    if changed_on is None or row["period_start"] >= changed_on:
        return True
    cut = datetime(changed_on.year, changed_on.month, changed_on.day, tzinfo=timezone.utc)
    return row["fetched_at"] < cut or (trust_after is not None
                                       and row["fetched_at"] >= cut + timedelta(days=trust_after))


class DB:
    def __init__(self, conns, logged=(), ce_rows=(), policies=()):
        self.conns, self.logged, self.ce_rows, self.policies = conns, list(logged), list(ce_rows), list(policies)
        self.executed: list = []
        self.ce_args: list = []

    async def fetch(self, sql, *args):
        if "FROM shared.llm_provider_connection" in sql:
            return [_row(c) for c in self.conns]
        if "FROM shared.llm_connection_cost_policy" in sql:
            return self.policies
        if "FROM shared.llm_call_log" in sql:
            return self.logged
        if "FROM shared.cost_explorer_snapshot" in sql:
            self.ce_args.append(args)
            account, start, end, changed_on, trust = args
            return [r for r in self.ce_rows if r["account_id"] == account and start <= r["period_start"] < end
                    and _accepted(r, changed_on, trust)]
        raise AssertionError(sql)

    async def fetchval(self, sql, *args):
        return None

    async def execute(self, sql, *args):
        self.executed.append((" ".join(sql.split()), args))
        return "DELETE 0" if sql.strip().startswith("DELETE") else "INSERT 0 1"


class Pool:
    def __init__(self, db):
        self.db = db

    @asynccontextmanager
    async def _acq(self):
        yield self.db

    def acquire(self):
        return self._acq()


def _run(db, days=1, end_day=date(2026, 11, 2), **kw):
    return asyncio.run(reconcile.reconcile(Pool(db), days=days, end_day=end_day, today=TODAY, fetchers=kw.pop(
        "fetchers", None), own_account=lambda: MAIN, policy=kw.pop("policy", POLICY), **kw))


def _rows(db):
    return {(a[0], a[1]): a for s, a in db.executed if s.startswith("INSERT INTO shared.llm_cost_reconcile")}


def _logged(key, day, usd, calls=1):
    return {"account": key, "day": day, "usd": Decimal(str(usd)), "calls": calls}


SETTLED = datetime(2026, 11, 30, 2, tzinfo=timezone.utc)


# ── 1. the percent rule ─────────────────────────────────────────────────────────────────────────────────────────────

RULE = {"tolerance_pct": 5.0, "noise_floor_usd": 0.01, "ratio_limit": 2.0, "ratio_floor_usd": 0.0005}


# The S300 main-account row (1,924.51 %, ledger about 20.25 times the Cost Explorer figure) can only be one of two
# day shapes of the S300 capacity review's ledger (data/bills-ledger-2026-11-30.txt, ledger_day_provider, acc2 ok days):
# the one busy day (ledger about 0.0195 USD, provider about 0.00096 USD: the gap 0.0185 is above the noise floor) or a
# probe-only day (ledger about 0.0010 USD, provider about 0.000049 USD at the stored 6 decimals: the gap 0.00094 is
# under the noise floor, so only the ratio rule catches it). Figures chosen so both give the stored 1,924.5 %; both
# must be a mismatch; the old rule passed both.
@pytest.mark.parametrize("logged, provider", [(0.019496, 0.000963), (0.000992, 0.000049)])
def test_the_1924_percent_day_is_a_mismatch_now(logged, provider):
    status, diff, pct = reconcile.compare(logged, provider, **RULE)
    assert status == "mismatch" and pct == pytest.approx(1924.5, abs=0.05)
    old_tolerance = max(0.05, 0.05 * provider)
    assert abs(diff) <= old_tolerance                     # what the old rule called ok


def test_the_probe_only_day_needs_the_ratio_rule():
    """Without the ratio rule (a limit no figure reaches) the probe-only shape would be ok under the 0.01 floor."""
    assert reconcile.compare(0.000992, 0.000049, **{**RULE, "ratio_limit": 100.0})[0] == "ok"
    assert reconcile.compare(0.000992, 0.000049, **{**RULE, "ratio_floor_usd": 0.001})[0] == "ok"


@pytest.mark.parametrize("logged, provider, status", [
    (1.00, 1.04, "ok"),          # 3.8 %: within 5 %
    (1.00, 1.20, "mismatch"),    # 16.7 %
    (0.0003, 0.0, "ok"),         # below the ratio floor, even against 0
    (0.004, 0.0, "mismatch"),    # below the noise floor, but against 0 (ratio rule)
    (0.02, 0.0, "mismatch"),     # at or above the floor on a provider figure of 0
    (0.0, 0.0, "ok"),
    (100.0, 104.0, "ok"),        # a big day keeps the percent rule
    (0.30, 0.10, "mismatch"),
    (0.0010, 0.00096, "ok"),     # a probe-only day against its model-only figure: under 5 %
    (0.0012, 0.0010, "ok"),      # below the noise floor and only 1.2 times: rounding, not an error
    (0.0010, 0.0060, "mismatch"),  # the provider 6 times the ledger, gap 0.005 (ratio rule, the other way)
    (0.009, 0.004, "mismatch"),  # 2.25 times, gap 0.005
    (0.007, 0.004, "ok"),        # 1.75 times: under the ratio limit, under the noise floor
])
def test_compare_rule(logged, provider, status):
    assert reconcile.compare(logged, provider, **RULE)[0] == status


def test_the_rule_reads_the_settings_in_force(monkeypatch):
    values = {rs.TOLERANCE_PCT: 50.0, rs.NOISE_FLOOR_USD: 0.5, rs.RATIO_LIMIT: 10.0, rs.RATIO_FLOOR_USD: 0.1,
              rs.NIGHTLY_DAYS: 14,
              rs.VIEW_CHANGES: {"zz-one": {"changed_on": "2026-01-02"}}}
    monkeypatch.setattr(reconcile, "_setting", lambda key: values[key])
    policy = reconcile.read_policy()
    assert (policy.tolerance_pct, policy.noise_floor_usd, policy.nightly_days) == (50.0, 0.5, 14)
    assert (policy.ratio_limit, policy.ratio_floor_usd) == (10.0, 0.1)
    assert policy.view_changes == {"zz-one": (date(2026, 1, 2), None)}
    assert reconcile.compare(1.0, 1.4)[0] == "ok"                    # 28.6 % < 50 %
    assert reconcile.compare(0.09, 0.0)[0] == "ok"                   # below the 0.5 floor and the 0.1 ratio floor
    assert reconcile.compare(0.4, 0.0)[0] == "mismatch"              # below the 0.5 floor, ratio rule (gap >= 0.1)
    assert reconcile.compare(0.4, 0.05)[0] == "ok"                   # 8 times: under a ratio limit of 10


def test_the_admin_costs_view_names_the_rule_in_force(monkeypatch):
    from api.services import llm_connections
    monkeypatch.setattr(reconcile, "read_policy", lambda: POLICY)
    assert llm_connections._tolerance_view() == {"usd": 0.01, "pct": 5.0, "ratio": 2.0, "ratio_usd": 0.0005,
                                                 "rule": "noise_floor_then_pct_ratio_below"}


def test_an_unreadable_or_out_of_bounds_setting_falls_back_to_the_seed_default(monkeypatch):
    def get(key, tenant_id=None):
        if key == rs.TOLERANCE_PCT:
            return 500                                   # outside 0..100
        if key == rs.RATIO_LIMIT:
            return 1.0                                   # below its 1.5 bound
        raise KeyError(key)                              # not compiled / unreadable

    monkeypatch.setattr("shared.settings.get", get)
    policy = reconcile.read_policy()
    assert (policy.tolerance_pct, policy.noise_floor_usd, policy.nightly_days, policy.view_changes) == (
        5.0, 0.01, 7, {})
    assert (policy.ratio_limit, policy.ratio_floor_usd) == (2.0, 0.0005)


# ── 2. switched-off connections ──────────────────────────────────────────────────────────────────────────────────────

def test_a_disabled_connection_on_an_enabled_account_writes_no_row_but_its_spend_counts():
    d = date(2026, 11, 2)
    db = DB(conns=[_bedrock("zz-main", task_role=True), _bedrock("zz-main-usw2", task_role=True, enabled=False)],
            logged=[_logged("zz-main", d, "0.010"), _logged("zz-main-usw2", d, "0.002")],
            ce_rows=[_ce(MAIN, d, "0.012", SETTLED - timedelta(days=5))])
    out = _run(db)
    rows = _rows(db)
    assert list(rows) == [("zz-main", d)]
    assert rows[("zz-main", d)][3] == "ok" and rows[("zz-main", d)][4] == pytest.approx(0.012)
    assert out["skipped_disabled"] == ["zz-main-usw2"]
    drops = [a for sq, a in db.executed if sq.startswith("DELETE FROM shared.llm_cost_reconcile WHERE connection_key")]
    assert drops == [(["zz-main-usw2"], d, d + timedelta(days=1))]       # its rows of earlier runs go


def test_a_disabled_connection_without_an_account_or_spend_writes_nothing():
    db = DB(conns=[_bedrock("zz-main", task_role=True), _bedrock("zz-unbuilt", account=None, enabled=False)])
    out = _run(db)
    assert all(k[0] != "zz-unbuilt" for k in _rows(db)) and out["skipped_disabled"] == ["zz-unbuilt"]
    assert "errors" not in out


def test_a_disabled_vendor_connection_with_spend_still_gets_its_rows():
    d = date(2026, 11, 2)
    db = DB(conns=[_vendor("zz-vendor", enabled=False)], logged=[_logged("zz-vendor", d, "0.5")])
    out = _run(db)
    assert _rows(db)[("zz-vendor", d)][3] == "not_configured" and "skipped_disabled" not in out


# ── 3. Guardrail charges ─────────────────────────────────────────────────────────────────────────────────────────────

def test_guardrail_usage_is_taken_off_the_provider_side():
    """The main account: models 0.001 USD, the CRM scrub 0.026 USD. Compared: 0.001 (was 0.027, -96 %, called ok)."""
    d = date(2026, 11, 3)
    db = DB(conns=[_bedrock("zz-main", task_role=True)], logged=[_logged("zz-main", d, "0.001")],
            ce_rows=[_ce(MAIN, d, "0.027", SETTLED - timedelta(days=4), guardrail="0.026")])
    _run(db, end_day=d)
    row = _rows(db)[("zz-main", d)]
    assert row[3] == "ok" and row[6] == pytest.approx(0.001)
    details = json.loads(row[9])
    assert details["ce_guardrail_usd"] == pytest.approx(0.026)


def test_a_row_without_the_usage_type_split_is_judged_only_when_the_ledger_is_above_it():
    """Fetched before the split: the gross figure may hold Guardrail charges. Ledger above it = certain mismatch (the
    1,924 % day, here its probe-only shape: gap under the noise floor, caught by the ratio rule); ledger below it =
    no_data with the reason (Guardrail may explain the gap)."""
    d1, d2 = date(2026, 11, 22), date(2026, 11, 23)
    fetched = SETTLED - timedelta(days=3)
    db = DB(conns=[_bedrock("zz-main", task_role=True)],
            logged=[_logged("zz-main", d1, "0.000992", calls=6), _logged("zz-main", d2, "0.0010", calls=6)],
            ce_rows=[_ce(MAIN, d1, "0.000049", fetched, split_usage_types=False),
                     _ce(MAIN, d2, "0.0276", fetched, split_usage_types=False)])
    out = _run(db, days=2, end_day=d2)
    rows = _rows(db)
    assert rows[("zz-main", d1)][3] == "mismatch" and rows[("zz-main", d1)][6] == pytest.approx(0.000049)
    assert rows[("zz-main", d1)][8] == pytest.approx(1924.49, abs=0.01)
    assert rows[("zz-main", d2)][3] == "no_data" and rows[("zz-main", d2)][6] is None
    assert "Guardrail" in json.loads(rows[("zz-main", d2)][9])["reason"]
    assert [m["day"] for m in out["mismatches"]] == ["2026-11-22"]


def test_the_ce_check_keeps_the_bedrock_usage_types(monkeypatch):
    def group(keys, amount):
        return {"Keys": keys, "Metrics": {"UnblendedCost": {"Amount": amount, "Unit": "USD"}}}

    period = {"Start": "2026-11-03", "End": "2026-11-04"}
    client = MagicMock()
    client.get_cost_and_usage.side_effect = [
        {"ResultsByTime": [{"TimePeriod": period, "Groups": [group(["Amazon Bedrock", "Usage"], "0.027"),
                                                             group(["Amazon EC2", "Usage"], "1")]}]},
        {"ResultsByTime": [{"TimePeriod": period, "Groups": [
            group(["USW1-Guardrail-SensitiveInformationPolicyPaidUnitsConsumed"], "0.026"),
            group(["USW1-zz-model-input-tokens"], "0.001")]}]},
    ]
    monkeypatch.setattr(ce, "_get_ce_client", lambda account: client)
    monkeypatch.setattr(ce, "acc2_account_id", lambda: MAIN)
    rows = {r["service"]: r for r in ce._fetch_one_account_cost("acc2", "2026-11-03", "2026-11-04")}
    first, second = (c.kwargs for c in client.get_cost_and_usage.call_args_list)
    assert first["Filter"] == {"Dimensions": {"Key": "LINKED_ACCOUNT", "Values": [MAIN]}}
    assert second["GroupBy"] == [{"Type": "DIMENSION", "Key": "USAGE_TYPE"}]
    services = [f for f in second["Filter"]["And"] if f["Dimensions"]["Key"] == "SERVICE"]
    assert services[0]["Dimensions"]["Values"] == ["Amazon Bedrock"]
    assert ce.guardrail_usage(rows["Amazon Bedrock"]["raw"]) == pytest.approx(0.026)
    assert "usage_types" not in rows["Amazon EC2"]["raw"]
    assert ce.guardrail_usage({"Keys": ["x"]}) is None


def test_no_first_party_usage_means_no_second_request(monkeypatch):
    period = {"Start": "2026-11-03", "End": "2026-11-04"}
    client = MagicMock()
    client.get_cost_and_usage.side_effect = [{"ResultsByTime": [{"TimePeriod": period, "Groups": [
        {"Keys": ["Claude Zz (Amazon Bedrock Edition)", "Usage"], "Metrics": {"UnblendedCost": {"Amount": "0.5"}}},
        {"Keys": ["Amazon Bedrock", "Usage"], "Metrics": {"UnblendedCost": {"Amount": "0"}}}]}]}]
    monkeypatch.setattr(ce, "_get_ce_client", lambda account: client)
    monkeypatch.setattr(ce, "acc2_account_id", lambda: MAIN)
    rows = {r["service"]: r for r in ce._fetch_one_account_cost("acc2", "2026-11-03", "2026-11-04")}
    assert client.get_cost_and_usage.call_count == 1
    assert ce.guardrail_usage(rows["Amazon Bedrock"]["raw"]) == 0


def test_a_failed_usage_type_request_leaves_the_split_unknown(monkeypatch):
    from botocore.exceptions import ClientError

    period = {"Start": "2026-11-03", "End": "2026-11-04"}
    client = MagicMock()
    client.get_cost_and_usage.side_effect = [
        {"ResultsByTime": [{"TimePeriod": period, "Groups": [
            {"Keys": ["Amazon Bedrock", "Usage"], "Metrics": {"UnblendedCost": {"Amount": "0.2"}}}]}]},
        ClientError({"Error": {"Code": "LimitExceededException", "Message": "slow down"}}, "GetCostAndUsage"),
    ]
    monkeypatch.setattr(ce, "_get_ce_client", lambda account: client)
    monkeypatch.setattr(ce, "acc2_account_id", lambda: MAIN)
    rows = ce._fetch_one_account_cost("acc2", "2026-11-03", "2026-11-04")
    assert ce.guardrail_usage(rows[0]["raw"]) is None and ce.usage_split(rows[0]["raw"])["usage_usd"] == 0.2


# ── 4. the LLM serving account ───────────────────────────────────────────────────────────────────────────────────────

def test_the_check_fetches_the_serving_account_filtered_on_itself(monkeypatch):
    monkeypatch.setenv("BEDROCK_ACCT_PAYER", SERVING)
    assert ce.fetch_accounts() == ("acc2", "acc3", ce.SERVING_READER)
    monkeypatch.delenv("BEDROCK_ACCT_PAYER")
    assert ce.fetch_accounts() == ("acc2", "acc3")
    monkeypatch.setenv("BEDROCK_ACCT_PAYER", SERVING)

    period = {"Start": "2026-11-03", "End": "2026-11-04"}
    client = MagicMock()
    client.get_cost_and_usage.side_effect = [
        {"ResultsByTime": [{"TimePeriod": period, "Groups": [
            {"Keys": ["Amazon Bedrock", "Usage"], "Metrics": {"UnblendedCost": {"Amount": "0.02"}}}]}]},
        {"ResultsByTime": [{"TimePeriod": period, "Groups": [
            {"Keys": ["USW1-zz-model-output-tokens"], "Metrics": {"UnblendedCost": {"Amount": "0.02"}}}]}]},
    ]
    seen = []
    monkeypatch.setattr(ce, "_get_ce_client", lambda account: seen.append(account) or client)
    rows = ce._fetch_one_account_cost(ce.SERVING_READER, "2026-11-03", "2026-11-04")
    assert seen == [ce.SERVING_READER] and rows[0]["account_id"] == SERVING
    for call in client.get_cost_and_usage.call_args_list:     # the payer view never leaks a member account in
        f = call.kwargs["Filter"]
        linked = f if "Dimensions" in f else next(x for x in f["And"] if x["Dimensions"]["Key"] == "LINKED_ACCOUNT")
        assert linked["Dimensions"] == {"Key": "LINKED_ACCOUNT", "Values": [SERVING]}
    assert ce.guardrail_usage(rows[0]["raw"]) == 0


def test_an_unconfigured_account_is_unavailable_not_a_crash(monkeypatch):
    monkeypatch.delenv("BEDROCK_ACCT_PAYER", raising=False)
    with pytest.raises(ce.CostExplorerUnavailable):
        ce._fetch_one_account_cost(ce.SERVING_READER, "2026-11-03", "2026-11-04")
    with pytest.raises(ValueError):
        ce._fetch_one_account_cost("zz-unknown", "2026-11-03", "2026-11-04")


def test_the_serving_account_is_reconciled_from_its_stored_figures():
    d = date(2026, 11, 3)
    db = DB(conns=[_bedrock("zz-serving", account=SERVING)], logged=[_logged("zz-serving", d, "0.0200", 4)],
            ce_rows=[_ce(SERVING, d, "0.0201", SETTLED)])
    _run(db, end_day=d)
    row = _rows(db)[("zz-serving", d)]
    assert row[2:4] == ("aws_cost_explorer", "ok") and row[6] == pytest.approx(0.0201)


# ── 5. the payer-change corner ───────────────────────────────────────────────────────────────────────────────────────

def test_a_fetch_taken_right_after_a_payer_change_is_not_used_for_an_earlier_day():
    """The fallback account changed payer on 11/11. Its 12/11 fetch showed 09/11 at 0.0004; the fetch of 30/11 shows the
    real 0.928 again. The run compares 09/11 with the 30/11 fetch (trust_after_days 7)."""
    d = date(2026, 11, 9)
    db = DB(conns=[_bedrock("zz-fallback", account=FALLBACK)], logged=[_logged("zz-fallback", d, "0.928", 272)],
            ce_rows=[_ce(FALLBACK, d, "0.0004", datetime(2026, 11, 12, 2, tzinfo=timezone.utc),
                         service="Zz Model (Amazon Bedrock Edition)"),
                     _ce(FALLBACK, d, "0.928", SETTLED, service="Zz Model (Amazon Bedrock Edition)")])
    _run(db, end_day=d)
    row = _rows(db)[("zz-fallback", d)]
    assert row[3] == "ok" and row[6] == pytest.approx(0.928)
    assert json.loads(row[9])["payer_changed_on"] == "2026-11-11"
    assert db.ce_args[0][3:] == (date(2026, 11, 11), 7)


def test_inside_the_trust_window_only_an_older_fetch_counts_else_no_data():
    d = date(2026, 11, 9)
    just_after = datetime(2026, 11, 12, 2, tzinfo=timezone.utc)
    db = DB(conns=[_bedrock("zz-fallback", account=FALLBACK)], logged=[_logged("zz-fallback", d, "0.928")],
            ce_rows=[_ce(FALLBACK, d, "0.0004", just_after, service="Zz Model (Amazon Bedrock Edition)")])
    out = _run(db, end_day=d)
    row = _rows(db)[("zz-fallback", d)]
    assert row[3] == "no_data" and "changed payer" in json.loads(row[9])["reason"]
    assert out["mismatches"] == []


def test_an_account_that_lost_its_old_days_uses_only_fetches_from_before_the_change():
    """The main account's billing moved on 01/12 (no trust_after_days): a December fetch of a November day ($0, the
    view lost it) is never used; the November fetch is."""
    d = date(2026, 11, 20)
    db = DB(conns=[_bedrock("zz-main", task_role=True)], logged=[_logged("zz-main", d, "0.0050")],
            ce_rows=[_ce(MAIN, d, "0.0051", datetime(2026, 11, 25, tzinfo=timezone.utc)),
                     _ce(MAIN, d, "0", datetime(2026, 12, 4, tzinfo=timezone.utc))])
    _run(db, end_day=d)
    row = _rows(db)[("zz-main", d)]
    assert row[3] == "ok" and row[6] == pytest.approx(0.0051)


# ── 6. coverage and the nightly window ───────────────────────────────────────────────────────────────────────────────

def test_coverage_counts_each_account_group_and_day_once():
    d = date(2026, 11, 2)
    db = DB(conns=[_bedrock("zz-main", task_role=True), _bedrock("zz-main-b", task_role=True),
                   _vendor("zz-vendor")],
            logged=[_logged("zz-main", d, "0.010"), _logged("zz-main-b", d, "0.002"), _logged("zz-vendor", d, "3")],
            ce_rows=[_ce(MAIN, d, "0.012", SETTLED)])
    out = _run(db)
    cov = out["coverage"]
    assert cov["logged_usd"] == pytest.approx(3.012)                  # the main group once, not twice
    assert cov["compared_usd"] == pytest.approx(0.012) and cov["ok_usd"] == pytest.approx(0.012)
    assert cov["compared_pct"] == pytest.approx(0.4) and cov["by_status_usd"]["not_configured"] == 3.0
    assert out["policy"] == {"tolerance_pct": 5.0, "noise_floor_usd": 0.01, "ratio_limit": 2.0,
                             "ratio_floor_usd": 0.0005}


def test_coverage_of_an_empty_window_has_no_share():
    assert reconcile.coverage_summary({"seen": set(), "by_status": {}})["compared_pct"] is None


def test_the_nightly_window_and_a_manual_default_come_from_the_setting(monkeypatch):
    monkeypatch.setattr(reconcile, "nightly_days", lambda: 12)
    assert job._parse_payload({}) == (12, None)
    assert job._parse_payload({"days": 30, "end_day": "2026-11-30"}) == (30, date(2026, 11, 30))
    seen = {}

    async def fake_reconcile(pool, **kw):
        seen.update(kw)
        return {"window": {}, "connections": {}, "mismatches": []}

    monkeypatch.setattr(reconcile, "reconcile", fake_reconcile)
    ctx = MagicMock(payload={"trigger": "schedule"}, job_id="00000000-0000-0000-0000-00000000000b", pool=None)
    asyncio.run(job.run(ctx))
    assert seen["days"] == 12


def test_a_run_without_days_uses_the_policy_window():
    db = DB(conns=[_vendor("zz-vendor")])
    out = _run(db, days=None, end_day=date(2026, 11, 30))
    assert out["window"] == {"start": "2026-11-24", "end": "2026-11-30", "days": 7}


def test_the_admin_run_without_days_takes_the_nightly_window(monkeypatch):
    from unittest.mock import AsyncMock

    from api.routers import admin_llm_ops as ops
    from tests.unit.test_aa1002_s2_admin_switch import _request

    enqueue = AsyncMock(return_value=("j-zz", True))
    monkeypatch.setattr(job, "enqueue_manual", enqueue)
    monkeypatch.setattr(ops, "verify_admin_secret", lambda s: None)
    monkeypatch.setattr(reconcile, "nightly_days", lambda: 9)
    out = asyncio.run(ops.post_llm_cost_reconcile(_request(MagicMock()), None, x_admin_secret="s",
                                                  x_admin_user_id="u-zz"))
    assert out["days"] == 9 and enqueue.await_args.kwargs["days"] == 9
