"""AA-1370 (CIS 520) — launch pricing without a database: the plan fees mode reader, the quote's launch_free rule
(totals 0, the list kept as a reference), the agency's quote view, and the mode passed to the trial-end and billing
tick SQL. On Postgres: tests/integration/test_aa1370_launch_pricing_pg.py. Invented plan names only."""
from contextlib import asynccontextmanager
from datetime import date

import pytest

from services.tenant_account import billing, billing_terms as bt, lifecycle, plan_fees
from services.tenant_account import pricing_settings as ps
from services.tenant_account import quote as qt
from shared import settings

TODAY = date(2027, 6, 15)
TERMS = {ps.ANNUAL_PAID_MONTHS: 10, ps.FOUNDING_DISCOUNT_PCT: 30, ps.FOUNDING_MONTHS: 12,
         ps.FOUNDING_ELIGIBLE_PLANS: ["content.growth"], ps.COMBO_DISCOUNT_PCT: 10,
         ps.COMBO_PRODUCTS: ["content", "crm", "tripplanner"], ps.FX_VND_PER_USD: 26000, ps.PILOT_FREE: True}
GROWTH = {"product": "content", "plan_key": "content.growth", "plan_name": "Growth", "status": "active",
          "price_unit": "tenant", "price_usd_monthly": "349"}
CRM = {"product": "crm", "plan_key": "crm.core", "plan_name": "CRM Core", "status": "active", "price_unit": "seat",
       "price_usd_monthly": "19", "seats": 1, "seats_included": 3, "seats_min": 3}


def _q(mode, tenant=None, subs=(GROWTH, CRM)):
    t = {"billing_currency": "USD", "kind": "agency", **(tenant or {})}
    terms = TERMS if mode is None else {**TERMS, ps.PLAN_FEES_MODE: mode}
    return qt.build(t, list(subs), terms, today=TODAY).out()


@pytest.mark.parametrize("kind", ["agency", "demo"])
def test_reference_only_quotes_zero_and_keeps_the_list(kind):
    out = _q("reference_only", {"kind": kind})
    assert (out["launch_free"], out["pilot_free"], out["plan_fees_mode"]) == (True, False, "reference_only")
    assert (out["subtotal"], out["monthly_total"], out["annual_total"]) == ("406.00", "0.00", "0.00")
    assert [(ln["plan_key"], ln["unit_price"], ln["amount"]) for ln in out["lines"]] == [
        ("content.growth", "349.00", "349.00"), ("crm.core", "19.00", "57.00")]


def test_charge_and_no_mode_bill_the_list():
    for mode in ("charge", None):
        out = _q(mode)
        assert out["launch_free"] is False and out["monthly_total"] == "406.00"
    assert _q(None)["plan_fees_mode"] == "charge"


def test_an_internal_tenant_and_an_unknown_kind_are_not_launch_free():
    assert _q("reference_only", {"kind": "internal"})["launch_free"] is False
    assert _q("reference_only", {"kind": None})["launch_free"] is False


def test_a_free_pilot_shows_pilot_free_not_launch_free():
    out = _q("reference_only", {"is_pilot": True})
    assert (out["pilot_free"], out["launch_free"], out["monthly_total"]) == (True, False, "0.00")
    off = qt.build({"billing_currency": "USD", "kind": "agency", "is_pilot": True}, [GROWTH],
                   {**TERMS, ps.PILOT_FREE: False, ps.PLAN_FEES_MODE: "reference_only"}, today=TODAY).out()
    assert (off["pilot_free"], off["launch_free"], off["monthly_total"]) == (False, True, "0.00")


def test_the_discount_is_still_computed_for_staff_but_never_billed():
    out = _q("reference_only", {"founding_offer_from": "2027-01-01", "founding_offer_until": "2027-12-31"})
    assert out["discount_kind"] == "founding" and out["monthly_total"] == "0.00"


def test_the_agency_view_serves_launch_free_only():
    view = bt.tenant_quote_view(_q("reference_only"))
    assert view["launch_free"] is True and "plan_fees_mode" not in view


def test_the_reader_falls_back_to_charge_without_the_key(monkeypatch):
    def missing(key, tenant_id=None):
        raise KeyError(key)
    monkeypatch.setattr(settings, "get", missing)
    assert plan_fees.mode() == "charge"
    monkeypatch.setattr(settings, "get", lambda key, tenant_id=None: "reference_only")
    assert plan_fees.mode() == "reference_only"


@pytest.mark.asyncio
async def test_the_async_reader_falls_back_to_charge_without_the_key(monkeypatch):
    async def missing(key, tenant_id=None):
        raise KeyError(key)
    monkeypatch.setattr(settings, "aget", missing)
    assert await plan_fees.amode() == "charge"


def test_launch_free_is_pure():
    assert plan_fees.launch_free("agency", "reference_only") is True
    assert plan_fees.launch_free("agency", "charge") is False
    assert plan_fees.launch_free("internal", "reference_only") is False


# ── the mode reaches the SQL of the trial end and the billing tick ─────────────────────────────────────────────

class _Conn:
    def __init__(self):
        self.calls = []

    async def fetch(self, sql, *args):
        self.calls.append((sql, args))
        if sql is lifecycle.ENDED_TRIALS_SQL:
            return [{"tenant_id": "00000000-0000-4000-8000-0000000013a0"}]
        if sql is lifecycle.END_TRIALS_SQL:
            return [{"product": "content", "status": "active"}]
        return []

    async def fetchval(self, sql, *args):
        return "active"

    async def execute(self, sql, *args):
        self.calls.append((sql, args))
        return "UPDATE 1"

    async def fetchrow(self, sql, *args):
        return {"account_status": "past_due", "suspend_reason": None, "kind": "demo"}

    @asynccontextmanager
    async def transaction(self):
        yield self


class _Pool:
    def __init__(self, conn):
        self.conn = conn

    @asynccontextmanager
    async def acquire(self):
        yield self.conn


def _mode(monkeypatch, value):
    async def amode():
        return value
    monkeypatch.setattr(plan_fees, "amode", amode)


@pytest.mark.asyncio
@pytest.mark.parametrize("mode,free", [("reference_only", True), ("charge", False)])
async def test_the_trial_end_passes_the_mode(monkeypatch, mode, free):
    _mode(monkeypatch, mode)
    conn = _Conn()
    out = await lifecycle.end_trials(_Pool(conn), actor="job:tenant_account_tick:zz")
    assert out["plan_fees_mode"] == mode
    assert [args[2] for sql, args in conn.calls if sql is lifecycle.END_TRIALS_SQL] == [free]


@pytest.mark.asyncio
@pytest.mark.parametrize("mode,free", [("reference_only", True), ("charge", False)])
async def test_the_billing_tick_passes_the_mode(monkeypatch, mode, free):
    _mode(monkeypatch, mode)
    conn = _Conn()
    row = {"tenant_id": "00000000-0000-4000-8000-0000000013a1", "status": "ok", "oldest_overdue_days": 0,
           "overdue_invoices": 0, "overdue_amount": {}, "paid_through": None, "warn_after_days": 1,
           "suspend_after_days": 30}

    async def fetch(sql, *args):
        if "v_tenant_billing_status" in sql:
            return [row]
        return [{"tenant_id": row["tenant_id"], "account_status": "past_due", "suspend_reason": None, "kind": "demo"}]
    conn.fetch = fetch
    out = await billing.tick(_Pool(conn), job_id="zz")
    assert out["plan_fees_mode"] == mode
    assert [args[2] for sql, args in conn.calls if sql is billing.REACTIVATE_SUBSCRIPTIONS_SQL] == [free]
