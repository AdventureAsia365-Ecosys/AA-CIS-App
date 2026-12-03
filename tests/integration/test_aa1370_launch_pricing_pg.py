"""AA-1370 (S303) — launch pricing on real Postgres: cis.billing.plan_fees_mode (CIS 520) read by the quote, the
trial end and the billing tick, and the AI caps that never depend on it.

Everything runs on one test connection inside an outer transaction that is rolled back (a pool shim hands it out, so
each module's own transaction is a savepoint). The mode is set by patching :mod:`services.tenant_account.plan_fees`
(the reader of the key; its value on Platform › Settings is maker-checker and is proved live). Names are invented.

  * the quote (Tenant 360 and ``GET /v1/billing`` read ``billing_terms.tenant_quote``): reference_only = total 0.00,
    ``launch_free`` true, the lines keep the list price; charge = the list total again; an internal tenant and a pilot
    keep their own rules;
  * the trial end: reference_only moves an ended trial to active (account active), charge to past_due, an internal
    tenant keeps the payment rule;
  * the billing tick: reference_only brings a past_due subscription of an ok tenant back to active; a warn / past_due
    status from Booking (a real balance) still warns / suspends;
  * the AI caps: the plan budget, the trial share, a per-tenant budget row and an override read the same in both modes.
"""
import os
import sys
import uuid
from contextlib import asynccontextmanager
from datetime import date

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402
from services.tenant_account import billing  # noqa: E402
from services.tenant_account import billing_terms as bt  # noqa: E402
from services.tenant_account import currency  # noqa: E402
from services.tenant_account import lifecycle  # noqa: E402
from services.tenant_account import plan_fees  # noqa: E402
from services.tenant_account import provision as pv  # noqa: E402
from services.tenant_account import subscription as sub  # noqa: E402
from shared import cost_guard  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
ACTOR = "admin:zz-aa1370"
# Copied from AA-Booking migrations/042_agency_billing_guards_status_view.sql (the view's columns and types).
BK042_COLUMNS = ("tenant_id uuid, status text, oldest_overdue_days integer, overdue_invoices integer, "
                 "overdue_amount jsonb, paid_through date, warn_after_days integer, suspend_after_days integer")


class _Pool:
    def __init__(self, conn):
        self._conn = conn

    @asynccontextmanager
    async def acquire(self):
        yield self._conn


def _set_mode(monkeypatch, value):
    async def amode():
        return value
    monkeypatch.setattr(plan_fees, "mode", lambda: value)
    monkeypatch.setattr(plan_fees, "amode", amode)


@pytest.fixture(autouse=True)
def usd_only(monkeypatch):
    monkeypatch.setattr(currency, "enabled", lambda: ("USD",))


@pytest_asyncio.fixture
async def conn():
    c = await asyncpg.connect(DSN)
    tr = c.transaction()
    await tr.start()
    await c.execute("ALTER TABLE shared.tenants ADD COLUMN IF NOT EXISTS plan_id uuid")
    try:
        yield c
    finally:
        await tr.rollback()
        await c.close()


async def _tenant(conn, tier="growth", add_ons=(), **kw) -> str:
    body = {"request_key": f"zz-1370-{uuid.uuid4().hex[:12]}", "mode": "create", "name": "Brackenfold Trips synthetic",
            "slug": f"zz1370-{uuid.uuid4().hex[:10]}", "plan_tier": tier, "posts_per_week": 3,
            "add_ons": list(add_ons), **kw}
    out = await pv.provision(_Pool(conn), pv.parse(body), job_id=str(uuid.uuid4()))
    return out["tenant_id"]


async def _kind(conn, tid, kind):
    await conn.execute("UPDATE shared.tenants SET kind = $2 WHERE tenant_id = $1::uuid", tid, kind)


# ── the quote ───────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_reference_only_quotes_zero_with_the_list_lines(conn, monkeypatch):
    await conn.execute("UPDATE shared.plan SET price_usd_monthly = 349 WHERE plan_key = 'content.growth'")
    tid = await _tenant(conn, "growth")
    _set_mode(monkeypatch, plan_fees.REFERENCE_ONLY)
    q = await bt.tenant_quote(conn, tid, today=date(2027, 6, 1))
    assert (q["monthly_total"], q["annual_total"], q["launch_free"], q["pilot_free"]) == ("0.00", "0.00", True, False)
    assert q["plan_fees_mode"] == "reference_only" and q["subtotal"] == "349.00"
    assert [(ln["plan_key"], ln["unit_price"], ln["amount"]) for ln in q["lines"]] == [
        ("content.growth", "349.00", "349.00")]
    view = bt.tenant_quote_view(q)                          # what GET /v1/billing serves the agency
    assert view["launch_free"] is True and view["monthly_total"] == "0.00" and "plan_fees_mode" not in view

    _set_mode(monkeypatch, plan_fees.CHARGE)                # switching back restores the list total
    q = await bt.tenant_quote(conn, tid, today=date(2027, 6, 1))
    assert (q["monthly_total"], q["launch_free"], q["plan_fees_mode"]) == ("349.00", False, "charge")


@pytest.mark.asyncio
async def test_an_internal_tenant_is_never_launch_free(conn, monkeypatch):
    tid = await _tenant(conn, "growth")
    await _kind(conn, tid, "internal")
    _set_mode(monkeypatch, plan_fees.REFERENCE_ONLY)
    q = await bt.tenant_quote(conn, tid, today=date(2027, 6, 1))
    assert q["launch_free"] is False and q["monthly_total"] == q["subtotal"]


# ── the trial end ───────────────────────────────────────────────────────────────────────────────────────────────

async def _end_trial(conn, tid):
    await conn.execute("UPDATE shared.tenant_subscription SET trial_ends_at = now() - interval '1 minute' "
                       "WHERE tenant_id = $1::uuid", tid)


async def _states(conn, tid):
    account = await conn.fetchval("SELECT account_status FROM shared.tenants WHERE tenant_id = $1::uuid", tid)
    subs = {r["product"]: r["status"] for r in await conn.fetch(
        "SELECT product, status FROM shared.tenant_subscription WHERE tenant_id = $1::uuid", tid)}
    return account, subs


@pytest.mark.asyncio
async def test_reference_only_ends_a_trial_active(conn, monkeypatch):
    _set_mode(monkeypatch, plan_fees.REFERENCE_ONLY)
    tid = await _tenant(conn, "growth", add_ons=[{"product": "crm", "plan_key": "crm.core"}], trial_days=14)
    await _end_trial(conn, tid)
    out = await lifecycle.end_trials(_Pool(conn), actor="job:tenant_account_tick:zz1370")
    assert out["plan_fees_mode"] == "reference_only" and out["subscriptions"] == {"active": 2}
    assert await _states(conn, tid) == ("active", {"content": "active", "crm": "active"})


@pytest.mark.asyncio
async def test_charge_ends_a_trial_past_due_and_internal_keeps_the_payment_rule(conn, monkeypatch):
    _set_mode(monkeypatch, plan_fees.CHARGE)
    charged = await _tenant(conn, "growth", trial_days=14)
    await _end_trial(conn, charged)
    await lifecycle.end_trials(_Pool(conn), actor="job:tenant_account_tick:zz1370")
    assert await _states(conn, charged) == ("past_due", {"content": "past_due"})

    _set_mode(monkeypatch, plan_fees.REFERENCE_ONLY)
    internal = await _tenant(conn, "growth", trial_days=14)
    await _kind(conn, internal, "internal")
    await _end_trial(conn, internal)
    await lifecycle.end_trials(_Pool(conn), actor="job:tenant_account_tick:zz1370")
    assert await _states(conn, internal) == ("past_due", {"content": "past_due"})


# ── the billing tick ────────────────────────────────────────────────────────────────────────────────────────────

async def _booking_status(conn, rows):
    await conn.execute("CREATE SCHEMA IF NOT EXISTS booking")
    await conn.execute("DROP TABLE IF EXISTS booking.v_tenant_billing_status")
    await conn.execute(f"CREATE TABLE booking.v_tenant_billing_status ({BK042_COLUMNS})")
    for tid, status, days in rows:
        await conn.execute(
            "INSERT INTO booking.v_tenant_billing_status VALUES ($1::uuid, $2, $3, $4, $5::jsonb, NULL, 1, 30)",
            tid, status, days, 1 if days else 0, '{"USD": 80.00}' if days else "{}")


@pytest.mark.asyncio
async def test_the_billing_tick_reactivates_a_free_tenant_and_still_suspends_a_real_balance(conn, monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "test")
    _set_mode(monkeypatch, plan_fees.REFERENCE_ONLY)
    free = await _tenant(conn, "growth")
    owing = await _tenant(conn, "growth")
    for tid in (free, owing):
        await conn.execute("UPDATE shared.tenants SET account_status = 'past_due' WHERE tenant_id = $1::uuid", tid)
        await conn.execute("UPDATE shared.tenant_subscription SET status = 'past_due' WHERE tenant_id = $1::uuid", tid)
    await _booking_status(conn, [(free, "ok", 0), (owing, "past_due", 40)])
    out = await billing.tick(_Pool(conn), job_id="zz1370")
    assert out["plan_fees_mode"] == "reference_only" and out["suspended"] == 1
    assert await _states(conn, free) == ("active", {"content": "active"})
    account = await conn.fetchrow("SELECT account_status, suspend_reason FROM shared.tenants "
                                  "WHERE tenant_id = $1::uuid", owing)
    assert tuple(account) == ("suspended", "billing")


@pytest.mark.asyncio
async def test_charge_keeps_an_unpaid_past_due_subscription(conn, monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "test")
    _set_mode(monkeypatch, plan_fees.CHARGE)
    tid = await _tenant(conn, "growth")
    await conn.execute("UPDATE shared.tenants SET account_status = 'past_due' WHERE tenant_id = $1::uuid", tid)
    await conn.execute("UPDATE shared.tenant_subscription SET status = 'past_due' WHERE tenant_id = $1::uuid", tid)
    await _booking_status(conn, [(tid, "ok", 0)])
    await billing.tick(_Pool(conn), job_id="zz1370c")
    assert await _states(conn, tid) == ("past_due", {"content": "past_due"})


# ── the AI caps never depend on the mode ────────────────────────────────────────────────────────────────────────

async def _caps(conn, tid):
    b = await cost_guard.tenant_budget_check(conn, tid)
    return None if b is None else (b.monthly_usd, b.alert_pct, b.approval_pct, b.hard_stop, b.needs_approval)


async def _caps_in_both_modes(conn, monkeypatch, tid):
    _set_mode(monkeypatch, plan_fees.CHARGE)
    charged = await _caps(conn, tid)
    _set_mode(monkeypatch, plan_fees.REFERENCE_ONLY)
    assert await _caps(conn, tid) == charged
    return charged


@pytest.mark.asyncio
async def test_the_ai_caps_are_the_same_in_both_modes(conn, monkeypatch):
    plan = await _tenant(conn, "growth")
    assert (await _caps_in_both_modes(conn, monkeypatch, plan))[0] == 40.0          # the plan's ai.budget_usd_monthly
    trial = await _tenant(conn, "starter", trial_days=7)
    assert (await _caps_in_both_modes(conn, monkeypatch, trial))[0] == 7.5          # the trial share (CIS 437)
    row = await _tenant(conn, "growth")
    await conn.execute("INSERT INTO shared.tenant_ai_budget (tenant_id, monthly_usd, alert_pct, approval_pct, "
                       "hard_stop, updated_by) VALUES ($1::uuid, 9, 70, 120, false, 'zz')", row)
    assert await _caps_in_both_modes(conn, monkeypatch, row) == (9.0, 70, 120, False, False)   # per-tenant budget
    override = await _tenant(conn, "growth")
    await sub.set_override(conn, override, "ai.budget_usd_monthly", enabled=True, limit_value="0.01", reason="zz",
                           expires_at=None, actor=ACTOR)
    assert (await _caps_in_both_modes(conn, monkeypatch, override))[0] == 0.01      # an override


def test_the_ai_budget_code_never_reads_the_plan_fees_mode():
    root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    for rel in ("shared/cost_guard.py", "api/services/tenant_ai_budget.py"):
        with open(os.path.join(root, rel), encoding="utf-8") as f:
            text = f.read()
        assert "plan_fees" not in text and "cis.billing.plan_fees_mode" not in text, rel
