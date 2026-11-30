"""AA-1197 slice 1 (CIS 502) — the monthly bill lifecycle on a real database: api/services/aws_bills.refresh with a fake
Cost Explorer (shared/aws_client/cost_explorer.fetch_month_bills replaced; invented numbers, an invented account key
'zz_infra'), then close_month, a correction revision, the reads and the CSV.

  estimated (before the close day) -> estimated (on the close day while Cost Explorer still says Estimated; totals and
  lines replaced) -> final (Cost Explorer no longer Estimated) -> the daily run asks only the current month -> closed
  (audit row) -> a second close and a close of an estimated month refused -> a correction is revision 2.

Teardown removes the zz rows in replica mode (the guard and the append-only audit log refuse a plain DELETE).
"""
import os
import sys
from datetime import date
from decimal import Decimal

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402
from api.services import aws_bills  # noqa: E402
from shared.aws_client import cost_explorer as ce  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
ACCOUNT = "zz_infra"
OCT, NOV = date(2026, 10, 1), date(2026, 11, 1)


def _lines(compute: str, database: str, credit: str = "0", estimated: bool = False) -> list[dict]:
    rows = [("service", "Amazon Zz Compute", None, "Usage", compute),
            ("service", "Amazon Zz Database", None, "Usage", database),
            ("billing_entity", None, "AWS", "Usage", str(Decimal(compute) + Decimal(database)))]
    if credit != "0":
        rows += [("service", "Amazon Zz Compute", None, "Credit", credit),
                 ("billing_entity", None, "AWS", "Credit", credit)]
    return [{"dimension": d, "service": s, "billing_entity": b, "record_type": r, "unblended": Decimal(v),
             "net_unblended": Decimal(v), "estimated": estimated} for d, s, b, r, v in rows]


class FakeBills:
    """fetch_month_bills stand-in: returns the figures set per month, records the months asked."""

    def __init__(self):
        self.months: dict[date, dict] = {}
        self.asked: list[tuple[date, date]] = []

    def __call__(self, account_key, first, last, *, today=None, stats=None):
        assert account_key == ACCOUNT
        self.asked.append((first, last))
        if stats is not None:
            stats["requests"] = stats.get("requests", 0) + 2
        return {m: {"month": m, **v} for m, v in self.months.items() if first <= m <= last}


@pytest_asyncio.fixture
async def pool(monkeypatch):
    p = await asyncpg.create_pool(DSN, min_size=1, max_size=2)
    monkeypatch.setitem(ce.BILL_ACCOUNTS, ACCOUNT, "acc2")
    monkeypatch.setattr(aws_bills, "bill_accounts", lambda: (ACCOUNT,))
    monkeypatch.setattr(aws_bills, "close_day", lambda: 5)
    monkeypatch.setattr(ce, "bill_account_id", lambda key: None)
    try:
        yield p
    finally:
        async with p.acquire() as c:
            async with c.transaction():
                await c.execute("SET LOCAL session_replication_role = replica")
                await c.execute("DELETE FROM shared.aws_bill_line WHERE bill_id IN "
                                "(SELECT bill_id FROM shared.aws_bill_month WHERE account_key LIKE 'zz_%')")
                await c.execute("DELETE FROM shared.aws_bill_month WHERE account_key LIKE 'zz_%'")
                await c.execute("DELETE FROM acp_shared.audit_log WHERE resource_type = 'aws_bill_month' "
                                "AND resource_id LIKE 'zz_%'")
        await p.close()


async def _rows(pool):
    return [dict(r) for r in await pool.fetch(
        "SELECT month, revision, status, estimated, unblended_total, final_at IS NOT NULL AS has_final, "
        "(SELECT count(*) FROM shared.aws_bill_line l WHERE l.bill_id = b.bill_id) AS lines "
        "FROM shared.aws_bill_month b WHERE account_key = $1 ORDER BY month, revision", ACCOUNT)]


@pytest.mark.asyncio
async def test_the_whole_lifecycle(pool, monkeypatch):
    fake = FakeBills()
    monkeypatch.setattr(ce, "fetch_month_bills", fake)

    # 3 November: October has its figures but the close day (5) is not reached; November is partial
    fake.months = {OCT: {"estimated": False, "lines": _lines("150.1234567890", "63.7484359886")},
                   NOV: {"estimated": True, "lines": _lines("20", "5", estimated=True)}}
    s = await aws_bills.refresh(pool, date(2026, 11, 3))
    assert fake.asked[-1] == (OCT, NOV) and s["ce_requests"] == 2 and s["est_cost_usd"] == 0.02
    assert [a["action"] for a in s["accounts"][ACCOUNT]["months"]] == ["insert", "insert"]
    rows = await _rows(pool)
    assert [(r["month"], r["status"], r["lines"]) for r in rows] == [(OCT, "estimated", 3), (NOV, "estimated", 3)]
    assert rows[0]["unblended_total"] == Decimal("213.8718927776")        # the acceptance figure, cents exact

    # 6 November: on/after the close day but Cost Explorer still marks October Estimated: still estimated, updated
    fake.months[OCT] = {"estimated": True, "lines": _lines("150.1234567890", "63.7484359886", credit="-2.5")}
    await aws_bills.refresh(pool, date(2026, 11, 6))
    oct_ = (await _rows(pool))[0]
    assert (oct_["status"], oct_["lines"], oct_["unblended_total"]) == ("estimated", 5, Decimal("211.3718927776"))

    # 7 November: Cost Explorer dropped the flag: final
    fake.months[OCT] = {"estimated": False, "lines": _lines("150.1234567890", "63.7484359886")}
    await aws_bills.refresh(pool, date(2026, 11, 7))
    oct_ = (await _rows(pool))[0]
    assert (oct_["status"], oct_["has_final"], oct_["lines"], oct_["revision"]) == ("final", True, 3, 1)

    # 8 November: the daily run asks only November now
    await aws_bills.refresh(pool, date(2026, 11, 8))
    assert fake.asked[-1] == (NOV, NOV)

    # close October: frozen, audited
    closed = await aws_bills.close_month(pool, ACCOUNT, OCT, "admin:zz-admin")
    assert closed["status"] == "closed" and closed["closed_by"] == "admin:zz-admin"
    audit = await pool.fetchrow("SELECT actor, action, details FROM acp_shared.audit_log WHERE resource_type = "
                                "'aws_bill_month' AND resource_id = $1", f"{ACCOUNT}/2026-10/r1")
    assert audit["actor"] == "admin:zz-admin" and audit["action"] == aws_bills.AUDIT_ACTION
    assert '"unblended_total": "213.8718927776"' in audit["details"]
    with pytest.raises(aws_bills.BillStateConflict) as e:
        await aws_bills.close_month(pool, ACCOUNT, OCT, "admin:zz-admin")
    assert e.value.status == "closed"
    with pytest.raises(aws_bills.BillStateConflict) as e:
        await aws_bills.close_month(pool, ACCOUNT, NOV, "admin:zz-admin")
    assert e.value.status == "estimated"
    with pytest.raises(LookupError):
        await aws_bills.close_month(pool, ACCOUNT, date(2026, 9, 1), "admin:zz-admin")

    # a plain refresh of October leaves the closed month alone; a correction makes revision 2
    s = await aws_bills.refresh(pool, date(2026, 11, 20), months=[OCT])
    assert s["accounts"][ACCOUNT] == {"months": [], "note": "nothing open"}
    fake.months[OCT] = {"estimated": False, "lines": _lines("150.1234567890", "63.7484359886", credit="-1")}
    s = await aws_bills.refresh(pool, date(2026, 11, 20), months=[OCT], correction=True, actor="admin:zz-admin")
    assert s["accounts"][ACCOUNT]["months"][0]["action"] == "revise"
    rev = await pool.fetchrow("SELECT actor, action, details FROM acp_shared.audit_log WHERE resource_type = "
                              "'aws_bill_month' AND resource_id = $1", f"{ACCOUNT}/2026-10/r2")
    assert rev["actor"] == "admin:zz-admin" and rev["action"] == aws_bills.AUDIT_REVISION
    assert '"replaces_revision": 1' in rev["details"]
    rows = [r for r in await _rows(pool) if r["month"] == OCT]
    assert [(r["revision"], r["status"]) for r in rows] == [(1, "closed"), (2, "final")]

    # reads: the list shows the latest revision with the count; one bill by revision; the CSV of the closed one
    listing = await aws_bills.list_bills(pool)
    acct = next(a for a in listing["accounts"] if a["account_key"] == ACCOUNT)
    oct_row = next(m for m in acct["months"] if m["month"] == "2026-10")
    assert (oct_row["revision"], oct_row["revisions"], oct_row["status"]) == (2, 2, "final")
    first = await aws_bills.get_bill(pool, ACCOUNT, OCT, revision=1)
    assert first["status"] == "closed" and first["unblended_total"] == 213.87
    assert [g["key"] for g in first["by_service"]] == ["Amazon Zz Compute", "Amazon Zz Database"]
    assert [g["key"] for g in first["by_billing_entity"]] == ["AWS"]
    text = aws_bills.bill_csv(first)
    assert ",total,,unblended_total,,213.87,213.87," in text and text.count(",closed,") == len(text.splitlines()) - 1
    with pytest.raises(LookupError):
        await aws_bills.get_bill(pool, ACCOUNT, date(2026, 9, 1))
    await aws_bills.audit_correction_queued(pool, "admin:zz-admin", [OCT], "job-zz")
    queued = await pool.fetchrow("SELECT action, details FROM acp_shared.audit_log WHERE resource_type = "
                                 "'aws_bill_month' AND action = $1 AND details->>'job_id' = 'job-zz'",
                                 aws_bills.AUDIT_CORRECTION_QUEUED)
    assert queued is not None and '"2026-10"' in queued["details"]
    async with pool.acquire() as c:   # the audit log is append-only: remove the invented row in replica mode
        async with c.transaction():
            await c.execute("SET LOCAL session_replication_role = replica")
            await c.execute("DELETE FROM acp_shared.audit_log WHERE action = $1 AND details->>'job_id' = 'job-zz'",
                            aws_bills.AUDIT_CORRECTION_QUEUED)


@pytest.mark.asyncio
async def test_an_account_without_a_reader_and_a_failing_account(pool, monkeypatch):
    monkeypatch.setattr(aws_bills, "bill_accounts", lambda: (ACCOUNT, "management"))

    def boom(*a, **k):
        raise ce.CostExplorerUnavailable("text that names an account")

    monkeypatch.setattr(ce, "fetch_month_bills", boom)
    with pytest.raises(ce.CostExplorerUnavailable):
        await aws_bills.refresh(pool, date(2026, 11, 3))
    monkeypatch.setattr(aws_bills, "bill_accounts", lambda: ("management",))
    s = await aws_bills.refresh(pool, date(2026, 11, 3))
    assert s["not_configured"] == ["management"] and s["ce_requests"] == 0 and s["errors"] == {}


@pytest.mark.asyncio
async def test_a_weaker_answer_keeps_the_stored_bill_until_an_admin_correction(pool, monkeypatch):
    """The organization move: afterwards Cost Explorer answers the months before it empty or zero. A refresh keeps the
    stored bill (no update, no revision) and says so in kept_stored; only a correction replaces it."""
    fake = FakeBills()
    monkeypatch.setattr(ce, "fetch_month_bills", fake)
    fake.months = {OCT: {"estimated": True, "lines": _lines("150.1234567890", "63.7484359886")}}
    await aws_bills.refresh(pool, date(2026, 11, 3), months=[OCT])

    for weak, reason in (({"estimated": False, "lines": []}, "no_groups"),
                         ({"estimated": False, "lines": _lines("0", "0")}, "zero_total"),
                         ({"estimated": False, "lines": _lines("50", "20")}, "usage_drop")):
        fake.months = {OCT: weak}
        s = await aws_bills.refresh(pool, date(2026, 12, 3), months=[OCT])
        assert s["weak_answer_drop_share"] == "0.5"   # the setting's compiled default
        assert s["kept_stored"] == [{"account_key": ACCOUNT, "month": "2026-10-01", "reason": reason,
                                     "stored_unblended_total": "213.87",
                                     "fetched_unblended_total": aws_bills._cents(
                                         sum((r["unblended"] for r in weak["lines"] if r["dimension"] == "service"),
                                             Decimal(0)))}]
        rows = await _rows(pool)
        assert [(r["revision"], r["status"], r["lines"], r["unblended_total"]) for r in rows] == [
            (1, "estimated", 3, Decimal("213.8718927776"))]

    # an admin correction replaces it (same revision: the month was never closed)
    s = await aws_bills.refresh(pool, date(2026, 12, 3), months=[OCT], correction=True, actor="admin:zz-admin")
    assert s["kept_stored"] == [] and s["accounts"][ACCOUNT]["months"][0]["action"] == "update"
    assert [(r["revision"], r["unblended_total"]) for r in await _rows(pool)] == [(1, Decimal("70"))]


@pytest.mark.asyncio
async def test_a_backfill_stores_every_month_once_by_the_usual_rule(pool, monkeypatch):
    fake = FakeBills()
    monkeypatch.setattr(ce, "fetch_month_bills", fake)
    months = aws_bills.backfill_months(date(2026, 7, 1), date(2026, 11, 1))
    fake.months = {m: {"estimated": m == NOV, "lines": _lines(str(10 + i), "1")} for i, m in enumerate(months)}
    s = await aws_bills.refresh(pool, date(2026, 11, 30), months=months)
    assert fake.asked == [(date(2026, 7, 1), NOV)] and s["ce_requests"] == 2   # one request pair for the range
    rows = await _rows(pool)
    assert [(r["month"], r["status"]) for r in rows] == [(m, "estimated" if m == NOV else "final") for m in months]
    # a second backfill asks only the open month (the final ones are stable)
    await aws_bills.refresh(pool, date(2026, 11, 30), months=months)
    assert fake.asked[-1] == (NOV, NOV)


@pytest.mark.asyncio
async def test_the_drop_share_setting_decides_the_usage_drop(pool, monkeypatch):
    """cis.spend.aws_bill_weak_answer_drop_share: at 0.9 a fall of about two thirds is taken, at 0.5 it is kept."""
    fake = FakeBills()
    monkeypatch.setattr(ce, "fetch_month_bills", fake)
    fake.months = {OCT: {"estimated": True, "lines": _lines("150.1234567890", "63.7484359886")}}
    await aws_bills.refresh(pool, date(2026, 11, 3), months=[OCT])
    fake.months = {OCT: {"estimated": True, "lines": _lines("50", "20")}}
    s = await aws_bills.refresh(pool, date(2026, 11, 4), months=[OCT])
    assert [k["reason"] for k in s["kept_stored"]] == ["usage_drop"]
    monkeypatch.setattr(aws_bills, "weak_drop_share", lambda: Decimal("0.9"))
    s = await aws_bills.refresh(pool, date(2026, 11, 4), months=[OCT])
    assert s["kept_stored"] == [] and s["weak_answer_drop_share"] == "0.9"
    assert [(r["revision"], r["unblended_total"]) for r in await _rows(pool)] == [(1, Decimal("70"))]
