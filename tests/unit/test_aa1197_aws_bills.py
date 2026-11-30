"""AA-1197 slice 1 (CIS 502) — the monthly AWS bills: Cost Explorer MONTHLY parsing (the shape of real responses,
invented numbers, no account number), the request count, the pure status / month / write rules, the settings fallback,
the CSV, the job payload and its daily schedule, and the routes' role checks. No DB, no AWS."""
from __future__ import annotations

import csv
import io
from datetime import date, datetime, timezone
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.testclient import TestClient

from api.services import aws_bills
from services.jobs import aws_bill_refresh_job as job
from shared import settings
from shared.aws_client import cost_explorer as ce
from shared.jobs.registry import NonRetryable, get_kind

_SECRET = "aa1197-test-admin-secret"


def _group(keys, unblended, net=None):
    """One Cost Explorer group as the API returns it (Amount strings, other metrics beside)."""
    net = unblended if net is None else net
    return {"Keys": keys, "Metrics": {"UnblendedCost": {"Amount": unblended, "Unit": "USD"},
                                      "NetUnblendedCost": {"Amount": net, "Unit": "USD"}}}


def _rbt(start, end, groups, estimated):
    return {"TimePeriod": {"Start": start, "End": end}, "Total": {}, "Groups": groups, "Estimated": estimated}


# Two months of one account, the SERVICE x RECORD_TYPE request: October final, November partial (Estimated).
SERVICE_PAGE_1 = {"ResultsByTime": [
    _rbt("2026-10-01", "2026-11-01", [
        _group(["Amazon Zz Compute", "Usage"], "150.1234567890"),
        _group(["Amazon Zz Database", "Usage"], "63.7484359886"),
        _group(["Amazon Zz Compute", "Credit"], "-10.5", "-10.5"),
        _group(["Tax", "Tax"], "0"),
    ], False),
], "NextPageToken": "page-2", "DimensionValueAttributes": []}
SERVICE_PAGE_2 = {"ResultsByTime": [
    _rbt("2026-10-01", "2026-11-01", [_group(["Amazon Zz Compute", "Usage"], "10")], False),   # same group, page 2
    _rbt("2026-11-01", "2026-11-30", [
        _group(["Amazon Zz Compute", "Usage"], "88.5"),
        _group(["Zz Model (Amazon Bedrock Edition)", "Usage"], "3"),
        _group(["Amazon Zz Compute", "Refund"], "-1.25"),
    ], True),
], "DimensionValueAttributes": []}
ENTITY_PAGE = {"ResultsByTime": [
    _rbt("2026-10-01", "2026-11-01", [
        _group(["AWS", "Usage"], "223.8718927776"),
        _group(["AWS", "Credit"], "-10.5"),
        _group(["AWS", "Tax"], "0"),
    ], False),
    _rbt("2026-11-01", "2026-11-30", [
        _group(["AWS", "Usage"], "88.5"),
        _group(["AWS", "Refund"], "-1.25"),
        _group(["AWS Marketplace", "Usage"], "3"),
    ], True),
], "DimensionValueAttributes": []}


class FakeCe:
    def __init__(self):
        self.calls = []

    def get_cost_and_usage(self, **kw):
        self.calls.append(kw)
        key = kw["GroupBy"][0]["Key"]
        if key == "SERVICE":
            return SERVICE_PAGE_2 if kw.get("NextPageToken") == "page-2" else SERVICE_PAGE_1
        return ENTITY_PAGE


@pytest.fixture
def fake_ce(monkeypatch):
    fake = FakeCe()
    monkeypatch.setattr(ce, "_get_ce_client", lambda source: fake)
    _fake_ids(monkeypatch)
    return fake


# Invented account IDs, built at run time (no 12-digit literal in this public repo).
INFRA_ID, FALLBACK_ID, SERVING_ID, MGMT_ID = "2" * 12, "3" * 12, "1" * 12, "4" * 12


def _fake_ids(monkeypatch, readers=False):
    monkeypatch.setattr(ce, "acc2_account_id", lambda: INFRA_ID)
    monkeypatch.setitem(ce._SATELLITE_ACCOUNTS, "acc3", {**ce._SATELLITE_ACCOUNTS["acc3"], "account_id": FALLBACK_ID})
    if readers:
        monkeypatch.setenv("BEDROCK_ACCT_PAYER", SERVING_ID)
        monkeypatch.setenv("AWS_MGMT_ACCOUNT_ID", MGMT_ID)
    else:
        monkeypatch.delenv("BEDROCK_ACCT_PAYER", raising=False)
        monkeypatch.delenv("AWS_MGMT_ACCOUNT_ID", raising=False)


# ── Cost Explorer ─────────────────────────────────────────────────────────────────────────────────────────────────

def test_fetch_asks_monthly_with_both_metrics_and_two_groupings_and_follows_pages(fake_ce):
    stats: dict = {}
    bills = ce.fetch_month_bills("infra", date(2026, 10, 1), date(2026, 11, 1), today=date(2026, 11, 29), stats=stats)
    assert stats["requests"] == 3 == len(fake_ce.calls)          # SERVICE (2 pages) + BILLING_ENTITY (1 page)
    for call in fake_ce.calls:
        assert call["Granularity"] == "MONTHLY"
        assert call["Metrics"] == ["UnblendedCost", "NetUnblendedCost"]
        assert call["TimePeriod"] == {"Start": "2026-10-01", "End": "2026-11-30"}   # tomorrow, not 1 December
        assert len(call["GroupBy"]) == 2 and call["GroupBy"][1] == {"Type": "DIMENSION", "Key": "RECORD_TYPE"}
    assert [c["GroupBy"][0]["Key"] for c in fake_ce.calls] == ["SERVICE", "SERVICE", "BILLING_ENTITY"]
    assert sorted(bills) == [date(2026, 10, 1), date(2026, 11, 1)]
    oct_, nov = bills[date(2026, 10, 1)], bills[date(2026, 11, 1)]
    assert oct_["estimated"] is False and nov["estimated"] is True
    compute = next(r for r in oct_["lines"] if r["service"] == "Amazon Zz Compute" and r["record_type"] == "Usage")
    assert compute["unblended"] == Decimal("160.1234567890")     # page 1 + page 2 of the same group, summed exactly
    assert compute["billing_entity"] is None and compute["dimension"] == "service"
    entity = [r for r in oct_["lines"] if r["dimension"] == "billing_entity"]
    assert {(r["billing_entity"], r["record_type"]) for r in entity} == {("AWS", "Usage"), ("AWS", "Credit"),
                                                                        ("AWS", "Tax")}
    assert all(r["service"] is None for r in entity)


def test_totals_keep_cents_exact_and_split_record_types_and_marketplace(fake_ce):
    bills = ce.fetch_month_bills("infra", date(2026, 10, 1), date(2026, 11, 1), today=date(2026, 11, 29))
    t = ce.bill_totals(bills[date(2026, 10, 1)]["lines"])
    assert t["unblended_total"] == Decimal("213.3718927776")   # 160.1234567890 + 63.7484359886 - 10.5 + 0
    assert t["credit_total"] == Decimal("-10.5") and t["tax_total"] == 0 and t["refund_total"] == 0
    assert t["marketplace_total"] == 0 and t["groupings_gap"] == 0
    n = ce.bill_totals(bills[date(2026, 11, 1)]["lines"])
    assert n["unblended_total"] == Decimal("90.25") and n["refund_total"] == Decimal("-1.25")
    assert n["marketplace_total"] == Decimal("3") and n["groupings_gap"] == 0


def test_one_month_form_and_an_empty_month(fake_ce):
    oct_ = ce.fetch_month_bill("llm_fallback", date(2026, 10, 17), today=date(2026, 11, 29))
    assert oct_["month"] == date(2026, 10, 1)
    assert fake_ce.calls[0]["TimePeriod"] == {"Start": "2026-10-01", "End": "2026-11-01"}
    assert ce.fetch_month_bill("infra", date(2026, 9, 1), today=date(2026, 11, 29))["lines"] == []


def test_the_period_and_its_refusals():
    assert ce.bill_period(date(2026, 12, 1), date(2026, 12, 1), date(2026, 12, 31)) == (date(2026, 12, 1),
                                                                                         date(2027, 1, 1))
    assert ce.bill_period(date(2026, 11, 1), date(2026, 11, 1), date(2026, 11, 1)) == (date(2026, 11, 1),
                                                                                        date(2026, 11, 2))
    with pytest.raises(ValueError):
        ce.bill_period(date(2026, 12, 1), date(2026, 12, 1), date(2026, 11, 29))


def test_an_account_without_a_reader_asks_nothing(fake_ce):
    for key in ("llm_serving", "management", "nope"):
        with pytest.raises(ce.BillAccountNotConfigured):
            ce.fetch_month_bills(key, date(2026, 10, 1), date(2026, 10, 1), today=date(2026, 11, 29))
    assert fake_ce.calls == []
    assert set(ce.BILL_ACCOUNTS) == {"infra", "llm_fallback", "llm_serving", "management"}


def test_every_bill_request_counts_the_account_itself(fake_ce):
    """A payer's Cost Explorer also holds its linked accounts: every request filters LINKED_ACCOUNT on the account."""
    ce.fetch_month_bills("infra", date(2026, 10, 1), date(2026, 10, 1), today=date(2026, 11, 29))
    ce.fetch_month_bills("llm_fallback", date(2026, 10, 1), date(2026, 10, 1), today=date(2026, 11, 29))
    filters = [c["Filter"] for c in fake_ce.calls]
    # 3 requests per account: SERVICE (2 pages in the fake) and BILLING_ENTITY
    assert filters == [{"Dimensions": {"Key": "LINKED_ACCOUNT", "Values": [INFRA_ID]}}] * 3 + [
        {"Dimensions": {"Key": "LINKED_ACCOUNT", "Values": [FALLBACK_ID]}}] * 3


def test_the_reader_roles_are_built_from_the_task_env(monkeypatch, fake_ce):
    _fake_ids(monkeypatch, readers=True)
    serving, mgmt = ce.bill_reader("llm_serving"), ce.bill_reader("management")
    assert serving == {"role_arn": f"arn:aws:iam::{SERVING_ID}:role/AA1-CostExplorer-Reader",
                       "external_id": "aa1197-cost-reader-acc1", "account_id": SERVING_ID}
    assert mgmt == {"role_arn": f"arn:aws:iam::{MGMT_ID}:role/AA4-CostExplorer-Reader",
                    "external_id": "aa1197-cost-reader-mgmt", "account_id": MGMT_ID}
    assert ce.bill_source("llm_serving") == "llm_serving" and ce.bill_source("management") == "management"
    assert ce.bill_account_id("llm_serving") == SERVING_ID and ce.bill_account_id("management") == MGMT_ID
    ce.fetch_month_bills("llm_serving", date(2026, 10, 1), date(2026, 10, 1), today=date(2026, 11, 29))
    ce.fetch_month_bills("management", date(2026, 10, 1), date(2026, 10, 1), today=date(2026, 11, 29))
    assert [c["Filter"]["Dimensions"]["Values"] for c in fake_ce.calls] == [[SERVING_ID]] * 3 + [[MGMT_ID]] * 3


def test_the_reader_session_assumes_its_role_with_its_external_id(monkeypatch):
    _fake_ids(monkeypatch, readers=True)
    seen = []

    class Sts:
        def assume_role(self, **kw):
            seen.append(kw)
            return {"Credentials": {"AccessKeyId": "a", "SecretAccessKey": "b", "SessionToken": "c",
                                    "Expiration": datetime(2030, 1, 1, tzinfo=timezone.utc)}}

    monkeypatch.setattr(ce.boto3, "client", lambda name, **kw: Sts())
    monkeypatch.setattr(ce.boto3, "Session", lambda **kw: kw)
    monkeypatch.setattr(ce, "_cached_sessions", {})
    monkeypatch.setattr(ce, "_cached_session_expiry", {})
    ce._get_satellite_session("management")
    assert seen[0]["RoleArn"] == f"arn:aws:iam::{MGMT_ID}:role/AA4-CostExplorer-Reader"
    assert seen[0]["ExternalId"] == "aa1197-cost-reader-mgmt"


@pytest.mark.parametrize("value", ["", "  ", "12345", "abcdefghijkl", "1" * 13])
def test_a_missing_or_bad_env_leaves_the_account_not_configured(monkeypatch, fake_ce, value):
    monkeypatch.setenv("BEDROCK_ACCT_PAYER", value)
    assert ce.bill_reader("llm_serving") is None and ce.bill_account_id("llm_serving") is None
    with pytest.raises(ce.BillAccountNotConfigured):
        ce.bill_source("llm_serving")
    assert ce.bill_reader("infra") is None   # only the slice-2 keys have a reader


def test_an_unresolved_own_id_refuses_instead_of_reading_a_payer_view(monkeypatch, fake_ce):
    monkeypatch.setitem(ce._SATELLITE_ACCOUNTS, "acc3", {**ce._SATELLITE_ACCOUNTS["acc3"], "account_id": ""})
    monkeypatch.setattr(ce, "_satellite_cfg", lambda account: {"role_arn": "x", "external_id": "y", "account_id": ""})
    with pytest.raises(ce.CostExplorerUnavailable):
        ce.fetch_month_bills("llm_fallback", date(2026, 10, 1), date(2026, 10, 1), today=date(2026, 11, 29))
    assert fake_ce.calls == []


# ── the weak-answer guard and the backfill (the organization move) ────────────────────────────────────────────────

def _usage(amount):
    return [{"dimension": "service", "service": "Amazon Zz", "billing_entity": None, "record_type": "Usage",
             "unblended": Decimal(amount), "net_unblended": Decimal(amount), "estimated": False}]


def test_a_weaker_answer_never_replaces_a_stored_bill():
    D = Decimal
    assert aws_bills.weak_answer(D("213.87"), D("213.87"), [], D(0)) == "no_groups"
    assert aws_bills.weak_answer(D("213.87"), D("213.87"), _usage("0"), D(0)) == "zero_total"
    assert aws_bills.weak_answer(D("213.87"), D("213.87"), _usage("100"), D(100)) == "usage_drop"   # -53 %
    assert aws_bills.weak_answer(D("213.87"), D("213.87"), _usage("110"), D(110)) is None           # -49 %
    assert aws_bills.weak_answer(D("213.87"), D("213.87"), _usage("250"), D(250)) is None           # grows
    # a late credit lowers the total but not the usage: not weaker
    credit = _usage("213.87") + [{**_usage("-150")[0], "record_type": "Credit"}]
    assert aws_bills.weak_answer(D("213.87"), D("213.87"), credit, D("63.87")) is None
    # nothing worth keeping stored: any answer may replace it
    assert aws_bills.weak_answer(D(0), D(0), [], D(0)) is None
    assert aws_bills.WEAK_ANSWER_DROP_SHARE == D("0.5")


def test_backfill_months():
    assert aws_bills.backfill_months(date(2026, 7, 1), date(2026, 11, 1)) == [
        date(2026, 7, 1), date(2026, 8, 1), date(2026, 9, 1), date(2026, 10, 1), date(2026, 11, 1)]
    assert aws_bills.backfill_months(date(2026, 12, 1), date(2027, 1, 1)) == [date(2026, 12, 1), date(2027, 1, 1)]
    with pytest.raises(ValueError):
        aws_bills.backfill_months(date(2026, 11, 1), date(2026, 7, 1))


def test_the_job_backfill_payload():
    assert job._months({"backfill": {"from": "2026-07", "to": "2026-11"}}) == aws_bills.backfill_months(
        date(2026, 7, 1), date(2026, 11, 1))
    for bad in ({"from": "2026-11", "to": "2026-07"}, {"from": "2026-7", "to": "2026-11"}, "2026-07",
                {"from": "2024-01", "to": "2026-11"}):
        with pytest.raises(NonRetryable):
            job._months({"backfill": bad})


def test_an_aws_error_is_cost_explorer_unavailable(monkeypatch):
    from botocore.exceptions import ClientError
    _fake_ids(monkeypatch)

    class Boom:
        def get_cost_and_usage(self, **kw):
            raise ClientError({"Error": {"Code": "AccessDenied", "Message": "no"}}, "GetCostAndUsage")

    monkeypatch.setattr(ce, "_get_ce_client", lambda source: Boom())
    stats: dict = {}
    with pytest.raises(ce.CostExplorerUnavailable):
        ce.fetch_month_bills("infra", date(2026, 10, 1), date(2026, 10, 1), today=date(2026, 11, 29), stats=stats)
    assert stats["requests"] == 1


def test_a_group_without_a_record_type_and_a_bad_amount_never_break_the_parse():
    out = ce.parse_bill_results("service", [_rbt("2026-10-01", "2026-11-01", [
        {"Keys": ["Amazon Zz"], "Metrics": {"UnblendedCost": {"Amount": "x"}}}], False)])
    line = out[date(2026, 10, 1)]["lines"][("Amazon Zz", "Unknown")]
    assert line["unblended"] == 0 and line["net_unblended"] == 0


# ── pure rules ────────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("today,ce_estimated,expected", [
    (date(2026, 11, 3), False, "estimated"),    # before the close day
    (date(2026, 11, 5), True, "estimated"),     # on the close day, but AWS still revises it
    (date(2026, 11, 5), False, "final"),
    (date(2026, 12, 20), False, "final"),
])
def test_status_rule_for_october(today, ce_estimated, expected):
    assert aws_bills.status_for(date(2026, 10, 1), ce_estimated, today, 5) == expected


def test_the_current_month_is_never_final():
    assert aws_bills.status_for(date(2026, 11, 1), False, date(2026, 11, 29), 1) == "estimated"


def test_months_of_a_daily_run():
    today = date(2026, 11, 29)
    assert aws_bills.months_to_refresh(today, {}) == [date(2026, 10, 1), date(2026, 11, 1)]
    assert aws_bills.months_to_refresh(today, {date(2026, 10, 1): "estimated"}) == [date(2026, 10, 1),
                                                                                    date(2026, 11, 1)]
    assert aws_bills.months_to_refresh(today, {date(2026, 10, 1): "final"}) == [date(2026, 11, 1)]
    assert aws_bills.months_to_refresh(today, {date(2026, 10, 1): "closed"}) == [date(2026, 11, 1)]
    assert aws_bills.months_to_refresh(date(2027, 1, 2), {}) == [date(2026, 12, 1), date(2027, 1, 1)]


def test_the_write_plan():
    assert aws_bills.plan_write(None, False) == "insert"
    assert aws_bills.plan_write({"status": "estimated"}, False) == "update"
    assert aws_bills.plan_write({"status": "final"}, False) is None
    assert aws_bills.plan_write({"status": "final"}, True) == "update"
    assert aws_bills.plan_write({"status": "closed"}, False) is None
    assert aws_bills.plan_write({"status": "closed"}, True) == "revise"


def test_settings_readers_serve_the_defaults_and_fall_back(monkeypatch):
    every = ("infra", "llm_fallback", "llm_serving", "management")
    assert aws_bills.ALL == (aws_bills.REFRESH_ENABLED, aws_bills.CLOSE_DAY, aws_bills.ACCOUNTS,
                             aws_bills.WEAK_DROP_SHARE)
    assert aws_bills.refresh_enabled() is True and aws_bills.close_day() == 5
    assert aws_bills.bill_accounts() == every and aws_bills.weak_drop_share() == Decimal("0.5")

    def boom(key, tenant_id=None):
        raise RuntimeError("registry down")

    monkeypatch.setattr(settings, "get", boom)
    assert aws_bills.refresh_enabled() is True and aws_bills.close_day() == 5
    assert aws_bills.bill_accounts() == every and aws_bills.weak_drop_share() == aws_bills.WEAK_ANSWER_DROP_SHARE
    for bad_share in (0.05, 0.95, True, "0.5"):
        odd = {aws_bills.REFRESH_ENABLED: "yes", aws_bills.CLOSE_DAY: 31, aws_bills.ACCOUNTS: "infra",
               aws_bills.WEAK_DROP_SHARE: bad_share}
        monkeypatch.setattr(settings, "get", lambda key, tenant_id=None, odd=odd: odd[key])
        assert aws_bills.refresh_enabled() is True and aws_bills.close_day() == 5
        assert aws_bills.bill_accounts() == every and aws_bills.weak_drop_share() == Decimal("0.5")
    chosen = {aws_bills.REFRESH_ENABLED: False, aws_bills.CLOSE_DAY: 10,
              aws_bills.ACCOUNTS: ["management", "infra", "zz_unknown"], aws_bills.WEAK_DROP_SHARE: 0.3}
    monkeypatch.setattr(settings, "get", lambda key, tenant_id=None: chosen[key])
    assert aws_bills.refresh_enabled() is False and aws_bills.close_day() == 10
    assert aws_bills.bill_accounts() == ("infra", "management") and aws_bills.weak_drop_share() == Decimal("0.3")


def test_the_drop_share_moves_the_usage_drop_line():
    D = Decimal
    assert aws_bills.weak_answer(D(200), D(200), _usage("150"), D(150), D("0.2")) == "usage_drop"   # -25 % > 20 %
    assert aws_bills.weak_answer(D(200), D(200), _usage("150"), D(150), D("0.5")) is None
    assert aws_bills.weak_answer(D(200), D(200), _usage("30"), D(30), D("0.9")) is None             # -85 % < 90 %


# ── CSV ───────────────────────────────────────────────────────────────────────────────────────────────────────────

def _bill(status="final"):
    exact = {"unblended_total": "213.8718927776", "net_unblended_total": "213.8718927776", "tax_total": "0",
             "credit_total": "-10.5", "refund_total": "0", "marketplace_total": "3.005"}
    bill = {"account_key": "infra", "month": "2026-10", "revision": 1, "status": status, "estimated": False,
            "fetched_at": "2026-11-29T01:05:00+00:00",
            "lines": [{"dimension": "service", "service": "Amazon Zz, Compute", "billing_entity": None,
                       "record_type": "Usage", "unblended": "224.3718927776", "net_unblended": "224.3718927776",
                       "estimated": False},
                      {"dimension": "billing_entity", "service": None, "billing_entity": "AWS",
                       "record_type": "Credit", "unblended": "-10.5", "net_unblended": "-10.5", "estimated": False}]}
    for k, v in exact.items():
        bill[f"{k}_exact"] = v
        bill[k] = float(v)
    return bill


def test_the_csv_has_the_lines_then_the_totals_with_status_and_fetched_at():
    rows = list(csv.reader(io.StringIO(aws_bills.bill_csv(_bill()))))
    assert tuple(rows[0]) == aws_bills.CSV_COLUMNS
    lines = [r for r in rows[1:] if r[5] == "line"]
    totals = {r[7]: r for r in rows[1:] if r[5] == "total"}
    assert len(lines) == 2 and lines[0][7] == "Amazon Zz, Compute"      # a comma inside a name is quoted
    assert lines[0][9] == "224.3718927776" and lines[1][6:10] == ["billing_entity", "AWS", "Credit", "-10.5"]
    assert set(totals) == set(aws_bills.TOTAL_FIELDS)
    assert totals["unblended_total"][9] == "213.87" and totals["unblended_total"][10] == "213.87"
    assert totals["marketplace_total"][9] == "3.01" and totals["credit_total"][9] == "-10.50"
    for r in rows[1:]:
        assert r[:5] == ["infra", "2026-10", "1", "final", "2026-11-29T01:05:00+00:00"]
    assert not any(ch.isdigit() and len(ch) == 12 for r in rows for ch in r)   # no account ID in the file


# ── job ───────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_the_kind_is_registered_paid_once_and_in_the_background():
    k = get_kind(job.KIND)
    assert (k.concurrency, k.max_attempts, k.background) == (1, 1, True)


@pytest.mark.parametrize("payload", [{"months": "2026-10"}, {"months": []}, {"months": ["2026-13"]},
                                     {"months": ["2026-10"] * 25}])
def test_a_bad_payload_fails_without_a_retry(payload):
    with pytest.raises(NonRetryable):
        job._months(payload)


def test_the_job_passes_months_and_correction_and_reports_the_cost(monkeypatch):
    seen = {}

    async def fake_refresh(pool, today, *, months=None, correction=False, actor=None):
        seen.update(months=months, correction=correction, actor=actor)
        return {"accounts": {}, "errors": {}, "not_configured": [], "close_day": 5, "ce_requests": 4,
                "est_cost_usd": 0.04}

    monkeypatch.setattr(aws_bills, "refresh", fake_refresh)
    ctx = MagicMock(payload={"months": ["2026-10"], "correction": True, "requested_by": "admin:zz"}, pool=object())
    import asyncio
    out = asyncio.run(job.run(ctx))
    assert seen == {"months": [date(2026, 10, 1)], "correction": True, "actor": "admin:zz"}
    ctx.add_cost.assert_called_once_with(0.04)
    assert out["kind"] == job.KIND and out["ce_requests"] == 4


def test_the_job_turns_missing_tables_and_total_failure_into_a_clear_failure(monkeypatch):
    import asyncio
    ctx = MagicMock(payload={}, pool=object())
    monkeypatch.setattr(aws_bills, "refresh", AsyncMock(side_effect=aws_bills.BillsUnavailable("not migrated")))
    with pytest.raises(NonRetryable, match="not migrated"):
        asyncio.run(job.run(ctx))
    monkeypatch.setattr(aws_bills, "refresh", AsyncMock(side_effect=ce.CostExplorerUnavailable("acc names here")))
    with pytest.raises(NonRetryable) as e:
        asyncio.run(job.run(ctx))
    assert "acc names here" not in str(e.value)


def test_the_daily_schedule(monkeypatch):
    import asyncio
    pool = MagicMock()
    pool.fetchval = AsyncMock(return_value=False)
    enqueue = AsyncMock(return_value=("job-1", True))
    monkeypatch.setattr(job, "enqueue", enqueue)
    early = datetime(2026, 11, 29, 0, 30, tzinfo=timezone.utc)
    assert asyncio.run(job.enqueue_daily(pool, now=early))[:2] == (None, False)
    later = datetime(2026, 11, 29, 1, 5, tzinfo=timezone.utc)
    assert asyncio.run(job.enqueue_daily(pool, now=later))[:2] == ("job-1", True)
    assert enqueue.call_args.kwargs["idempotency_key"] == "aws_bill_refresh:2026-11-29"
    pool.fetchval = AsyncMock(return_value=True)        # today's run exists already
    assert asyncio.run(job.enqueue_daily(pool, now=later))[:2] == (None, False)
    monkeypatch.setattr(aws_bills, "refresh_enabled", lambda: False)
    pool.fetchval = AsyncMock(return_value=False)
    assert asyncio.run(job.enqueue_daily(pool, now=later))[:2] == (None, False)
    out: dict = {}
    asyncio.run(job.sampler_part(pool, {}, later, out))   # kind not registered in this process: nothing
    assert out == {}


# ── routes ────────────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def api(monkeypatch):
    from api.main import app
    from api.routers import admin, admin_aws_bills, admin_settings

    monkeypatch.setenv("ADMIN_SECRET", _SECRET)
    monkeypatch.setattr(admin, "ADMIN_SECRET", _SECRET)
    monkeypatch.setattr(admin_settings, "ADMIN_SECRET", _SECRET)
    monkeypatch.setattr(app.state, "pool", MagicMock(), raising=False)
    monkeypatch.setattr(app.state, "redis", None, raising=False)
    monkeypatch.setattr(admin_aws_bills.aws_bills, "list_bills", AsyncMock(return_value={"accounts": []}))
    monkeypatch.setattr(admin_aws_bills.aws_bills, "get_bill", AsyncMock(return_value=_bill()))
    close = AsyncMock(return_value=_bill("closed"))
    monkeypatch.setattr(admin_aws_bills.aws_bills, "close_month", close)
    client = TestClient(app)
    client.close_mock = close
    client.app_ref = app
    return client


_STAFF_ID = "00000000-0000-4000-8000-000000001197"


def _staff(role="admin"):
    return {"X-Admin-Secret": _SECRET, "x-admin-role": role, "x-admin-user-id": _STAFF_ID}


def test_policy_entries():
    from api.core import staff_authz as sa
    assert sa.POLICY[("GET", "/admin/aws-bills")] == sa.SPEND_READ
    assert sa.POLICY[("GET", "/admin/aws-bills/{account_key}/{month}")] == sa.SPEND_READ
    assert sa.POLICY[("GET", "/admin/aws-bills/{account_key}/{month}/csv")] == sa.SPEND_READ
    assert sa.POLICY[("POST", "/admin/aws-bills/refresh")] == sa.SPEND_WRITE
    assert sa.POLICY[("POST", "/admin/aws-bills/{account_key}/{month}/close")] == sa.SPEND_WRITE


@pytest.mark.parametrize("role,code", [("admin", 200), ("finance", 200), ("ai_ops", 200), ("content", 403),
                                       ("viewer", 403), ("support", 403)])
def test_reads_follow_spend_read(api, role, code):
    assert api.get("/admin/aws-bills", headers=_staff(role)).status_code == code
    assert api.get("/admin/aws-bills/infra/2026-10", headers=_staff(role)).status_code == code
    assert api.get("/admin/aws-bills/infra/2026-10/csv", headers=_staff(role)).status_code == code


def test_the_csv_route_answers_a_file(api):
    r = api.get("/admin/aws-bills/infra/2026-10/csv", headers=_staff())
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert 'filename="aws-bill-infra-2026-10-r1-final.csv"' in r.headers["content-disposition"]
    assert r.text.splitlines()[0].startswith("account_key,month,revision,status,fetched_at")


def test_bad_path_values_are_refused(api):
    assert api.get("/admin/aws-bills/Infra/2026-10", headers=_staff()).status_code == 422
    assert api.get("/admin/aws-bills/infra/2026-13", headers=_staff()).status_code == 422


def test_close_needs_a_company_sign_in(api):
    assert api.post("/admin/aws-bills/infra/2026-10/close", headers=_staff()).status_code == 403
    api.close_mock.assert_not_called()


@pytest.mark.parametrize("role,code", [("admin", 200), ("ai_ops", 403), ("finance", 403), ("viewer", 403),
                                       ("content", 403)])
def test_close_is_admin_only(api, role, code):
    from tests.unit.aa1155_cognito_session import cognito_session_assumed
    with cognito_session_assumed(api.app_ref):
        r = api.post("/admin/aws-bills/infra/2026-10/close", headers=_staff(role))
    assert r.status_code == code, r.text
    if code == 200:
        api.close_mock.assert_awaited_once()
        assert api.close_mock.call_args.args[1:] == ("infra", date(2026, 10, 1),
                                                     "admin:00000000-0000-4000-8000-000000001197")
    else:
        api.close_mock.assert_not_called()


def test_close_conflicts_and_missing(api, monkeypatch):
    from api.routers import admin_aws_bills
    from tests.unit.aa1155_cognito_session import cognito_session_assumed
    with cognito_session_assumed(api.app_ref):
        monkeypatch.setattr(admin_aws_bills.aws_bills, "close_month",
                            AsyncMock(side_effect=aws_bills.BillStateConflict("estimated")))
        r = api.post("/admin/aws-bills/infra/2026-11/close", headers=_staff())
        assert r.status_code == 409 and r.json()["detail"]["code"] == "bill_estimated"
        monkeypatch.setattr(admin_aws_bills.aws_bills, "close_month", AsyncMock(side_effect=LookupError("x")))
        assert api.post("/admin/aws-bills/infra/2026-01/close", headers=_staff()).status_code == 404
        monkeypatch.setattr(admin_aws_bills.aws_bills, "close_month",
                            AsyncMock(side_effect=aws_bills.BillsUnavailable("x")))
        assert api.post("/admin/aws-bills/infra/2026-10/close", headers=_staff()).status_code == 503


def test_refresh_queues_the_job_for_spend_writers_only(api, monkeypatch):
    import shared.jobs.registry as registry
    enqueue = AsyncMock(return_value=("job-9", True))
    monkeypatch.setattr(registry, "enqueue", enqueue)
    r = api.post("/admin/aws-bills/refresh", headers=_staff("ai_ops"), json={"months": ["2026-10"]})
    assert r.status_code == 200 and r.json() == {"job_id": "job-9", "created": True, "kind": job.KIND}
    assert enqueue.call_args.args[2] == {"trigger": "manual", "requested_by": f"admin:{_STAFF_ID}",
                                         "months": ["2026-10"], "correction": False}
    assert api.post("/admin/aws-bills/refresh", headers=_staff("finance")).status_code == 403
    assert api.post("/admin/aws-bills/refresh", headers=_staff(), json={"months": ["2026-1"]}).status_code == 422


@pytest.mark.parametrize("role", ["ai_ops", "finance", "viewer"])
def test_a_correction_is_refused_to_every_role_but_admin(api, monkeypatch, role):
    """A correction can replace what a closed month shows (a new revision): the close gate, not spend.write."""
    import shared.jobs.registry as registry
    from tests.unit.aa1155_cognito_session import ASSUMED_IDENTITY
    from api.routers import admin_aws_bills
    enqueue = AsyncMock(return_value=("job-9", True))
    audit = AsyncMock()
    monkeypatch.setattr(registry, "enqueue", enqueue)
    monkeypatch.setattr(admin_aws_bills.aws_bills, "audit_correction_queued", audit)
    monkeypatch.setattr(admin_aws_bills, "require_cognito_session", lambda request: ASSUMED_IDENTITY)
    r = api.post("/admin/aws-bills/refresh", headers=_staff(role), json={"months": ["2026-10"], "correction": True})
    assert r.status_code == 403
    enqueue.assert_not_called()
    audit.assert_not_called()


def test_a_correction_needs_a_company_sign_in_even_for_admin(api, monkeypatch):
    import shared.jobs.registry as registry
    enqueue = AsyncMock(return_value=("job-9", True))
    monkeypatch.setattr(registry, "enqueue", enqueue)
    r = api.post("/admin/aws-bills/refresh", headers=_staff(), json={"months": ["2026-10"], "correction": True})
    assert r.status_code == 403
    enqueue.assert_not_called()


def test_an_admin_correction_is_queued_and_audited(api, monkeypatch):
    import shared.jobs.registry as registry
    from tests.unit.aa1155_cognito_session import ASSUMED_IDENTITY
    from api.routers import admin_aws_bills
    enqueue = AsyncMock(return_value=("job-10", True))
    audit = AsyncMock()
    monkeypatch.setattr(registry, "enqueue", enqueue)
    monkeypatch.setattr(admin_aws_bills.aws_bills, "audit_correction_queued", audit)
    monkeypatch.setattr(admin_aws_bills, "require_cognito_session", lambda request: ASSUMED_IDENTITY)
    r = api.post("/admin/aws-bills/refresh", headers=_staff(), json={"months": ["2026-10"], "correction": True})
    assert r.status_code == 200, r.text
    assert enqueue.call_args.args[2] == {"trigger": "manual", "requested_by": f"admin:{_STAFF_ID}",
                                         "months": ["2026-10"], "correction": True}
    audit.assert_awaited_once()
    assert audit.call_args.args[1:] == (f"admin:{_STAFF_ID}", [date(2026, 10, 1)], "job-10")
    assert api.post("/admin/aws-bills/refresh", headers=_staff(), json={"correction": True}).status_code == 422

def test_the_daily_cost_explorer_part_also_queues_the_bills_and_isolates_their_failure(monkeypatch):
    """The ops metrics sampler reaches the bill job through cost_explorer_refresh_job.sampler_part (one budget)."""
    import asyncio
    from services.jobs import cost_explorer_refresh_job as ce_job
    seen = []

    async def bills_part(pool, kinds, ts, out):
        seen.append(ts)
        raise RuntimeError("bills down")

    monkeypatch.setattr(job, "sampler_part", bills_part)
    monkeypatch.setattr(ce_job, "enqueue_daily", AsyncMock(return_value=("j", True, date(2026, 11, 29))))
    out: dict = {}
    ts = datetime(2026, 11, 29, 1, 5, tzinfo=timezone.utc)
    asyncio.run(ce_job.sampler_part(MagicMock(), {ce_job.KIND: object()}, ts, out))
    assert seen == [ts] and out["cost_explorer_refresh"]["job_id"] == "j"
    assert out["aws_bill_refresh_error"] == "RuntimeError"


def test_the_backfill_route_queues_a_range_for_spend_writers(api, monkeypatch):
    import shared.jobs.registry as registry
    enqueue = AsyncMock(return_value=("job-11", True))
    monkeypatch.setattr(registry, "enqueue", enqueue)
    r = api.post("/admin/aws-bills/refresh", headers=_staff("ai_ops"),
                 json={"backfill_from": "2026-07", "backfill_to": "2026-11"})
    assert r.status_code == 200, r.text
    assert enqueue.call_args.args[2]["backfill"] == {"from": "2026-07", "to": "2026-11"}
    assert api.post("/admin/aws-bills/refresh", headers=_staff(),
                    json={"backfill_from": "2026-11", "backfill_to": "2026-07"}).status_code == 422
    assert api.post("/admin/aws-bills/refresh", headers=_staff(),
                    json={"backfill_from": "2024-01", "backfill_to": "2026-11"}).status_code == 422
