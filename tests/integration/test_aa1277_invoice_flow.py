"""AA-1277 (S301) — a reseller invoice as a month's official AWS bill, on a real database (CIS 502 + 514):
api/services/aws_bill_invoices with an invented account key 'zz_infra', invented amounts and a tiny SYNTHETIC PDF.

  estimated November bill (the pre-move estimate) -> invoice proposed (audited) -> close refused while it is open ->
  a second proposal refused -> approved by a second person: the bill is final, source invoice, linked; the reads show
  the official figure, the estimate and the difference; the statement row uses the invoice amount -> a Cost Explorer
  refresh leaves the month (kept_invoice), a correction too -> close: frozen -> a newer invoice on the closed month is
  revision 2 with the Cost Explorer lines copied -> a proposal for a month with no bill makes revision 1 with no lines;
  self-approval only while two-person approval is off (recorded); the proposer's reject is a withdrawal; the PDF reads
  back with its hash.

Teardown removes the zz rows in replica mode (the guards and the append-only audit log refuse a plain DELETE).
"""
import base64
import hashlib
import os
import sys
from datetime import date, datetime, timezone
from decimal import Decimal

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402
from api.services import aws_bill_invoices as invoices  # noqa: E402
from api.services import aws_bills, cost_statement  # noqa: E402
from shared.aws_client import cost_explorer as ce  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
ACCOUNT = "zz_infra"
SEP, OCT, NOV = date(2026, 9, 1), date(2026, 10, 1), date(2026, 11, 1)
NOW = datetime(2026, 12, 4, 3, 0, tzinfo=timezone.utc)
PDF = b"%PDF-1.4\n% SYNTHETIC zz reseller invoice\n%%EOF\n"
MAKER, CHECKER = "admin:zz-maker", "admin:zz-checker"
TWO_PERSON = {"on": False}   # cis.settings.two_person_approval as the decision reads it (patched)


def _body(number="ZZ-INV-2026-11", amount="231.40", when="2026-12-03"):
    return {"invoice_number": number, "invoice_date": when, "amount_usd": amount, "pdf_filename": "zz invoice.pdf",
            "pdf_base64": base64.b64encode(PDF).decode(), "note": "SYNTHETIC test invoice"}


@pytest_asyncio.fixture
async def pool(monkeypatch):
    p = await asyncpg.create_pool(DSN, min_size=1, max_size=3)
    monkeypatch.setitem(ce.BILL_ACCOUNTS, ACCOUNT, "acc2")
    monkeypatch.setattr(aws_bills, "bill_accounts", lambda: (ACCOUNT,))
    monkeypatch.setattr(ce, "bill_account_id", lambda key: None)

    async def _two(conn):
        return TWO_PERSON["on"]

    TWO_PERSON["on"] = False
    monkeypatch.setattr(invoices, "_two_person", _two)
    try:
        yield p
    finally:
        async with p.acquire() as c:
            async with c.transaction():
                await c.execute("SET LOCAL session_replication_role = replica")
                await c.execute("DELETE FROM shared.aws_bill_line WHERE bill_id IN "
                                "(SELECT bill_id FROM shared.aws_bill_month WHERE account_key LIKE 'zz_%')")
                await c.execute("DELETE FROM shared.aws_bill_month WHERE account_key LIKE 'zz_%'")
                await c.execute("DELETE FROM acp_shared.audit_log WHERE resource_type = 'aws_bill_invoice' AND "
                                "resource_id IN (SELECT invoice_id::text FROM shared.aws_bill_invoice "
                                "WHERE account_key LIKE 'zz_%')")
                await c.execute("DELETE FROM acp_shared.audit_log WHERE resource_type = 'aws_bill_month' "
                                "AND resource_id LIKE 'zz_%'")
                await c.execute("DELETE FROM shared.aws_bill_invoice WHERE account_key LIKE 'zz_%'")
        await p.close()


async def _estimated_bill(pool, month=NOV, total="180.25"):
    async with pool.acquire() as c:
        bill = await c.fetchval(
            "INSERT INTO shared.aws_bill_month (account_key, month, revision, status, unblended_total, "
            "net_unblended_total, estimated) VALUES ($1, $2, 1, 'estimated', $3, $3, true) RETURNING bill_id",
            ACCOUNT, month, Decimal(total))
        await c.execute(
            "INSERT INTO shared.aws_bill_line (bill_id, dimension, service, billing_entity, record_type, unblended, "
            "net_unblended, estimated) VALUES ($1, 'service', 'Amazon Zz Compute', NULL, 'Usage', $2, $2, true), "
            "($1, 'billing_entity', NULL, 'AWS', 'Usage', $2, $2, true)", bill, Decimal(total))
    return bill


async def _bill(pool, month=NOV):
    return await pool.fetchrow("SELECT * FROM shared.aws_bill_month WHERE account_key = $1 AND month = $2 "
                               "ORDER BY revision DESC LIMIT 1", ACCOUNT, month)


@pytest.mark.asyncio
async def test_the_invoice_becomes_the_official_figure_and_freezes_with_the_month(pool, monkeypatch):
    await _estimated_bill(pool)
    inv = await invoices.propose(pool, ACCOUNT, NOV, _body(), MAKER, now=NOW)
    assert inv["status"] == "proposed" and inv["byte_size"] == len(PDF)
    assert inv["pdf_sha256"] == hashlib.sha256(PDF).hexdigest() and inv["pdf_filename"] == "zz invoice.pdf"
    audit = await pool.fetchrow("SELECT actor, details FROM acp_shared.audit_log WHERE action = $1 AND "
                                "resource_id = $2", invoices.AUDIT_PROPOSED, str(inv["invoice_id"]))
    assert audit["actor"] == MAKER

    # a second proposal and a close are refused while it is open
    with pytest.raises(invoices.InvoiceRefused) as e:
        await invoices.propose(pool, ACCOUNT, NOV, _body(number="ZZ-OTHER"), MAKER, now=NOW)
    assert e.value.code == "open_proposal"
    listed = await aws_bills.list_bills(pool)
    nov = listed["accounts"][0]["months"][0]
    assert nov["invoice_pending"] is True and nov["official_total"] == 180.25 and nov["invoice"] is None

    # a rejection by another person needs a note; approval by a second person links it
    with pytest.raises(invoices.InvoiceRefused):
        await invoices.decide(pool, ACCOUNT, NOV, inv["invoice_id"], CHECKER, False, None)
    out = await invoices.decide(pool, ACCOUNT, NOV, inv["invoice_id"], CHECKER, True, None)
    assert (out["status"], out["self_approved"], out["estimate_usd"], out["delta_usd"]) == (
        "approved", False, 180.25, 51.15)
    b = await _bill(pool)
    assert (b["status"], b["source"], b["invoice_id"], b["revision"]) == ("final", "invoice", inv["invoice_id"], 1)
    assert b["unblended_total"] == Decimal("180.25")    # the estimate stays

    got = await aws_bills.get_bill(pool, ACCOUNT, NOV)
    assert got["official_total"] == 231.40 and got["invoice"]["delta_usd"] == 51.15
    assert got["invoice"]["invoice_number"] == "ZZ-INV-2026-11" and got["invoice_pending"] is False
    csv_text = aws_bills.bill_csv(got)
    assert ",invoice,,ZZ-INV-2026-11,2026-12-03,231.40," in csv_text and ",official_total,,231.40," in csv_text

    rows = [dict(r) for r in await pool.fetch(cost_statement.AWS_SQL, NOV)]
    st = cost_statement.build(NOV, {"aws": [r for r in rows if r["account_key"] == ACCOUNT], "expected": [ACCOUNT]},
                              NOW, meta=lambda k: {"label": "Zz", "account_id": None, "configured": True})
    row = st["rows"][0]
    assert row["amount_usd"] == 231.40 and row["basis_label"] == "AWS bill - final (invoice)"
    assert "ZZ-INV-2026-11" in row["detail"] and st["totals"]["grand_total"] == 231.40

    # Cost Explorer never replaces it, a correction included
    monkeypatch.setattr(ce, "fetch_month_bills", lambda *a, **k: {
        NOV: {"month": NOV, "estimated": False, "lines": [
            {"dimension": "service", "service": "Amazon Zz Compute", "billing_entity": None, "record_type": "Usage",
             "unblended": Decimal("999"), "net_unblended": Decimal("999"), "estimated": False}]}})
    s = await aws_bills.refresh(pool, date(2026, 12, 6), months=[NOV], correction=True)
    assert s["accounts"][ACCOUNT]["months"][0]["action"] == "kept_invoice"
    assert (await _bill(pool))["unblended_total"] == Decimal("180.25")

    # close: frozen with its invoice
    closed = await aws_bills.close_month(pool, ACCOUNT, NOV, "admin:zz-close")
    assert closed["status"] == "closed" and closed["official_total"] == 231.40
    with pytest.raises(asyncpg.exceptions.CheckViolationError):
        await pool.execute("UPDATE shared.aws_bill_invoice SET status = 'superseded', superseded_at = now() "
                           "WHERE invoice_id = $1", inv["invoice_id"])

    # a newer invoice of the closed month is revision 2, Cost Explorer lines copied; self-approved while two-person off
    newer = await invoices.propose(pool, ACCOUNT, NOV, _body(number="ZZ-INV-2026-11-R", amount="229.90"), MAKER,
                                   now=NOW)
    TWO_PERSON["on"] = True
    with pytest.raises(invoices.InvoiceRefused) as e:
        await invoices.decide(pool, ACCOUNT, NOV, newer["invoice_id"], MAKER, True, None)
    assert e.value.code == "second_person_required"
    TWO_PERSON["on"] = False
    out = await invoices.decide(pool, ACCOUNT, NOV, newer["invoice_id"], MAKER, True, None)
    assert out["self_approved"] is True and out["revision"] == 2
    b2 = await _bill(pool)
    assert (b2["revision"], b2["status"], b2["invoice_id"]) == (2, "final", newer["invoice_id"])
    assert await pool.fetchval("SELECT count(*) FROM shared.aws_bill_line WHERE bill_id = $1", b2["bill_id"]) == 2
    first = await pool.fetchval("SELECT status FROM shared.aws_bill_invoice WHERE invoice_id = $1", inv["invoice_id"])
    assert first == "approved"   # still the figure of the closed revision 1

    listed = await invoices.list_invoices(pool, ACCOUNT, NOV)
    assert [i["current"] for i in listed["invoices"]] == [True, False]
    pdf = await invoices.invoice_pdf(pool, ACCOUNT, NOV, newer["invoice_id"])
    assert base64.b64decode(pdf["content_base64"]) == PDF and pdf["match"] is True
    with pytest.raises(invoices.InvoiceRefused):
        await invoices.invoice_pdf(pool, ACCOUNT, OCT, newer["invoice_id"])


@pytest.mark.asyncio
async def test_a_month_with_no_bill_and_a_withdrawal(pool):
    inv = await invoices.propose(pool, ACCOUNT, OCT, _body(number="ZZ-INV-2026-10", amount="12.00",
                                                           when="2026-11-04"), MAKER, now=NOW)
    out = await invoices.decide(pool, ACCOUNT, OCT, inv["invoice_id"], CHECKER, True, "SYNTHETIC check")
    assert out["estimate_usd"] is None and out["delta_usd"] is None
    b = await _bill(pool, OCT)
    assert (b["revision"], b["status"], b["source"], b["unblended_total"]) == (1, "final", "invoice", Decimal("0"))
    got = await aws_bills.get_bill(pool, ACCOUNT, OCT)
    assert got["official_total"] == 12.0 and got["invoice"]["estimate_usd"] is None and got["by_service"] == []

    # the proposer's own reject is a withdrawal (no note needed); a decided proposal is not decided again
    w = await invoices.propose(pool, ACCOUNT, SEP, _body(number="ZZ-INV-2026-09", when="2026-10-03"), MAKER, now=NOW)
    out = await invoices.decide(pool, ACCOUNT, SEP, w["invoice_id"], MAKER, False, None)
    assert out["status"] == "withdrawn"
    with pytest.raises(invoices.InvoiceRefused) as e:
        await invoices.decide(pool, ACCOUNT, SEP, w["invoice_id"], CHECKER, True, None)
    assert e.value.code == "already_decided"
    assert await _bill(pool, SEP) is None
