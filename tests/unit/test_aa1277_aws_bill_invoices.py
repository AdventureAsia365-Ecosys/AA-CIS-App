"""AA-1277 (S301, CIS 514) — a reseller invoice as a month's official AWS bill: the proposal checks (pure), the write
plan that keeps an invoice-backed month from Cost Explorer, the official figure of a bill row, the bill CSV and PDF and
the statement row of an invoice-backed month, and the routes' role and sign-in rules. No DB, no AWS; invented numbers
and a tiny SYNTHETIC PDF."""
from __future__ import annotations

import base64
import csv
import io
from datetime import date, datetime, timezone
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.testclient import TestClient

from api.services import aws_bill_invoices as invoices
from api.services import aws_bills, bill_pdf, cost_statement

_SECRET = "aa1277-test-admin-secret"
_STAFF_ID = "00000000-0000-4000-8000-000000001277"
PDF = b"%PDF-1.4\n% SYNTHETIC zz invoice\n%%EOF\n"
NOV = date(2026, 11, 1)
TODAY = date(2026, 12, 4)


def _body(**over):
    body = {"invoice_number": "ZZ-INV-2026-11", "invoice_date": "2026-12-03", "amount_usd": "231.40",
            "pdf_base64": base64.b64encode(PDF).decode(), "pdf_filename": "C:\\docs\\zz invoice.pdf"}
    body.update(over)
    return body


# ── the proposal checks ───────────────────────────────────────────────────────────────────────────────────────────

def test_a_good_proposal_is_parsed():
    p = invoices.parse_proposal("infra", NOV, _body(), TODAY)
    assert p["amount_usd"] == Decimal("231.40") and p["invoice_date"] == date(2026, 12, 3)
    assert p["pdf"] == PDF and len(p["pdf_sha256"]) == 64 and p["pdf_filename"] == "zz invoice.pdf"
    assert p["note"] is None and p["invoice_number"] == "ZZ-INV-2026-11"


@pytest.mark.parametrize("over,code", [
    ({"invoice_number": "  "}, "invoice_number_required"),
    ({"invoice_number": "x" * 65}, "invoice_number_invalid"),
    ({"invoice_number": "ZZ\n1"}, "invoice_number_invalid"),
    ({"invoice_date": "2026-10-31"}, "invoice_date_range"),     # before the billed month
    ({"invoice_date": "2026-12-05"}, "invoice_date_range"),     # in the future
    ({"invoice_date": "03/12/2026"}, "invoice_date_invalid"),
    ({"amount_usd": "12.345"}, "amount_invalid"),
    ({"amount_usd": "-1"}, "amount_range"),
    ({"amount_usd": "1000000.01"}, "amount_range"),
    ({"amount_usd": True}, "amount_invalid"),
    ({"amount_usd": "NaN"}, "amount_invalid"),
    ({"pdf_base64": "@@@"}, "pdf_encoding"),
    ({"pdf_base64": base64.b64encode(b"GIF89a").decode()}, "pdf_type"),
    ({"pdf_base64": ""}, "pdf_required"),
    ({"note": "n" * 501}, "note_invalid"),
])
def test_a_bad_proposal_is_refused_with_a_reason(over, code):
    with pytest.raises(invoices.InvoiceRefused) as e:
        invoices.parse_proposal("infra", NOV, _body(**over), TODAY)
    assert e.value.code == code


def test_only_a_past_month_of_a_known_account_and_a_pdf_of_at_most_5_mb():
    with pytest.raises(invoices.InvoiceRefused) as e:
        invoices.parse_proposal("infra", date(2026, 12, 1), _body(invoice_date="2026-12-03"), TODAY)
    assert e.value.code == "month_not_past"
    with pytest.raises(invoices.InvoiceRefused) as e:
        invoices.parse_proposal("zz_nobody", NOV, _body(), TODAY)
    assert e.value.status == 404
    big = base64.b64encode(PDF + b"0" * invoices.MAX_PDF_BYTES).decode()
    with pytest.raises(invoices.InvoiceRefused) as e:
        invoices.parse_proposal("infra", NOV, _body(pdf_base64=big), TODAY)
    assert e.value.status == 413


@pytest.mark.parametrize("raw,name", [("../../etc/passwd", "passwd.pdf"), ("", "invoice.pdf"),
                                      ("Hóa đơn 11.PDF", "H_a __n 11.PDF"), ("a/b/c.pdf", "c.pdf")])
def test_the_stored_file_name_is_safe(raw, name):
    assert invoices.safe_filename(raw) == name


# ── Cost Explorer never replaces an invoice ───────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("status", ["estimated", "final", "closed"])
@pytest.mark.parametrize("correction", [False, True])
def test_an_invoice_backed_month_is_never_rewritten_by_a_refresh(status, correction):
    assert aws_bills.plan_write({"status": status, "source": "invoice"}, correction) is None
    assert aws_bills.plan_write({"status": "estimated", "source": "ce"}, correction) == "update"


# ── the official figure ───────────────────────────────────────────────────────────────────────────────────────────

def _row(invoice=True, estimate="180.25"):
    r = {"unblended_total": Decimal("180.2500000000"), "source": "invoice" if invoice else "ce",
         "invoice_id": 7 if invoice else None, "invoice_number": "ZZ-INV-2026-11" if invoice else None,
         "invoice_date": date(2026, 12, 3) if invoice else None,
         "invoice_amount_usd": Decimal("231.40") if invoice else None,
         "invoice_estimate_usd": (Decimal(estimate) if estimate is not None else None) if invoice else None,
         "invoice_pending": False}
    return r


def test_the_official_figure_is_the_invoice_amount_with_the_estimate_and_the_difference():
    v = aws_bills.invoice_view(_row())
    assert v["official_total"] == 231.40 and v["official_total_exact"] == "231.4" and v["source"] == "invoice"
    assert v["invoice"] == {"invoice_id": 7, "invoice_number": "ZZ-INV-2026-11", "invoice_date": "2026-12-03",
                            "amount_usd": 231.40, "estimate_usd": 180.25, "delta_usd": 51.15}
    plain = aws_bills.invoice_view(_row(invoice=False))
    assert plain["invoice"] is None and plain["official_total"] == 180.25
    none = aws_bills.invoice_view(_row(estimate=None))
    assert none["invoice"]["estimate_usd"] is None and none["invoice"]["delta_usd"] is None


def _bill(invoice=True):
    from tests.unit.test_aa1197_aws_bills import _bill as base
    b = base("final")
    b.update(label="Main infrastructure", account_id=None, bill_id=1, by_service=[], by_billing_entity=[],
             **aws_bills.invoice_view({**_row(invoice), "unblended_total": Decimal(b["unblended_total_exact"])}))
    return b


def test_the_bill_csv_names_the_invoice_and_the_official_total():
    rows = list(csv.reader(io.StringIO(aws_bills.bill_csv(_bill()))))
    inv = [r for r in rows if r[5] == "invoice"]
    totals = {r[7]: r[9] for r in rows if r[5] == "total"}
    assert inv and inv[0][7:10] == ["ZZ-INV-2026-11", "2026-12-03", "231.40"]
    assert totals["official_total"] == "231.40" and totals["invoice_minus_estimate"] == "51.15"
    assert totals["unblended_total"] == "213.87"   # the Cost Explorer estimate stays in the file
    assert not [r for r in csv.reader(io.StringIO(aws_bills.bill_csv(_bill(False)))) if r[5] == "invoice"]


def test_the_bill_pdf_prints_the_official_figure_only_with_an_invoice():
    with_invoice = bill_pdf.render_bill(_bill())
    text = with_invoice.decode("ascii")
    assert "Official figure: reseller invoice" in text and "ZZ-INV-2026-11" in text and "231.40" in text
    assert "51.15" in text and "the reseller's invoice is the official figure" in text
    plain = bill_pdf.render_bill(_bill(False)).decode("ascii")
    assert "Official figure" not in plain and "AWS no longer revises this month" in plain
    assert bill_pdf.render_bill(_bill(False)) == bill_pdf.render_bill({**_bill(False), "invoice": None})


def test_the_statement_row_uses_the_invoice_amount():
    aws = [{"account_key": "infra", "revision": 1, "status": "final", "unblended_total": Decimal("180.25"),
            "net_unblended_total": Decimal("180.25"), "tax_total": 0, "credit_total": 0, "refund_total": 0,
            "marketplace_total": 0, "fetched_at": datetime(2026, 12, 1, tzinfo=timezone.utc), "closed_at": None,
            "invoice_id": 7, "invoice_number": "ZZ-INV-2026-11", "invoice_date": date(2026, 12, 3),
            "invoice_amount_usd": Decimal("231.40"), "invoice_estimate_usd": Decimal("180.25")}]
    st = cost_statement.build(NOV, {"aws": aws, "expected": ["infra"]}, datetime(2026, 12, 4, tzinfo=timezone.utc),
                              meta=lambda k: {"label": "Main infrastructure", "account_id": None, "configured": True})
    row = st["rows"][0]
    assert row["amount_usd"] == 231.40 and row["basis_label"] == "AWS bill - final (invoice)"
    assert row["invoice_number"] == "ZZ-INV-2026-11"
    assert row["detail"].startswith("reseller invoice ZZ-INV-2026-11 of 2026-12-03, Cost Explorer estimate 180.25, "
                                    "difference +51.15; Cost Explorer net 180.25")
    assert st["totals"]["by_basis"]["aws_bill"] == 231.40
    assert "231.40" in cost_statement.statement_csv(st)
    assert "AWS bill - final \\(invoice\\)" in bill_pdf.render_statement(st).decode("ascii")   # PDF-escaped


# ── routes ────────────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def api(monkeypatch):
    from api.main import app
    from api.routers import admin, admin_aws_bill_invoices as r, admin_settings

    monkeypatch.setenv("ADMIN_SECRET", _SECRET)
    monkeypatch.setattr(admin, "ADMIN_SECRET", _SECRET)
    monkeypatch.setattr(admin_settings, "ADMIN_SECRET", _SECRET)
    monkeypatch.setattr(app.state, "pool", MagicMock(), raising=False)
    monkeypatch.setattr(app.state, "redis", None, raising=False)
    mocks = {"list_invoices": AsyncMock(return_value={"invoices": []}),
             "invoice_pdf": AsyncMock(return_value={"content_base64": ""}),
             "propose": AsyncMock(return_value={"invoice_id": 1, "status": "proposed"}),
             "decide": AsyncMock(return_value={"invoice_id": 1, "status": "approved"})}
    for name, m in mocks.items():
        monkeypatch.setattr(r.invoices, name, m)
    client = TestClient(app)
    client.mocks = mocks
    client.app_ref = app
    return client


def _staff(role="admin"):
    return {"X-Admin-Secret": _SECRET, "x-admin-role": role, "x-admin-user-id": _STAFF_ID}


BASE = "/admin/aws-bills/infra/2026-11/invoices"


def test_policy_entries():
    from api.core import staff_authz as sa
    t = "/admin/aws-bills/{account_key}/{month}/invoices"
    assert sa.POLICY[("GET", t)] == sa.SPEND_READ and sa.POLICY[("GET", t + "/{invoice_id}/pdf")] == sa.SPEND_READ
    assert sa.POLICY[("POST", t)] == sa.SPEND_WRITE
    assert sa.POLICY[("POST", t + "/{invoice_id}/approve")] == sa.SPEND_WRITE
    assert sa.POLICY[("POST", t + "/{invoice_id}/reject")] == sa.SPEND_WRITE
    assert sa.POLICY[("POST", "/admin/aws-bills/{account_key}/{month}/close")] == sa.SPEND_WRITE


@pytest.mark.parametrize("role,code", [("admin", 200), ("finance", 200), ("ai_ops", 200), ("content", 403),
                                       ("viewer", 403)])
def test_reads_follow_spend_read(api, role, code):
    assert api.get(BASE, headers=_staff(role)).status_code == code
    assert api.get(f"{BASE}/3/pdf", headers=_staff(role)).status_code == code


def test_writes_need_a_company_sign_in(api):
    assert api.post(BASE, headers=_staff(), json=_body()).status_code == 403
    assert api.post(f"{BASE}/3/approve", headers=_staff()).status_code == 403
    api.mocks["propose"].assert_not_called()
    api.mocks["decide"].assert_not_called()


@pytest.mark.parametrize("role,code", [("admin", 200), ("ai_ops", 403), ("finance", 403), ("viewer", 403)])
def test_writes_are_admin_only(api, role, code):
    from tests.unit.aa1155_cognito_session import cognito_session_assumed
    with cognito_session_assumed(api.app_ref):
        r1 = api.post(BASE, headers=_staff(role), json=_body())
        r2 = api.post(f"{BASE}/3/approve", headers=_staff(role))
        r3 = api.post(f"{BASE}/3/reject", headers=_staff(role), json={"note": "SYNTHETIC wrong amount"})
    assert (r1.status_code, r2.status_code, r3.status_code) == (code, code, code)
    if code == 200:
        actor = f"admin:{_STAFF_ID}"
        assert api.mocks["propose"].call_args.args[1:3] == ("infra", NOV)
        assert api.mocks["propose"].call_args.args[4] == actor
        assert api.mocks["decide"].call_args_list[0].args[1:6] == ("infra", NOV, 3, actor, True)
        assert api.mocks["decide"].call_args_list[1].args[1:7] == ("infra", NOV, 3, actor, False,
                                                                     "SYNTHETIC wrong amount")


def test_refusals_map_to_http(api, monkeypatch):
    from api.routers import admin_aws_bill_invoices as r
    from tests.unit.aa1155_cognito_session import cognito_session_assumed
    monkeypatch.setattr(r.invoices, "decide", AsyncMock(side_effect=invoices.InvoiceRefused(
        409, "A second person must approve", "second_person_required")))
    with cognito_session_assumed(api.app_ref):
        res = api.post(f"{BASE}/3/approve", headers=_staff())
        assert res.status_code == 409 and res.json()["detail"]["code"] == "second_person_required"
        assert api.post(BASE, headers=_staff(), json={**_body(), "extra": 1}).status_code == 422
    assert api.get("/admin/aws-bills/infra/2026-11/invoices/0/pdf", headers=_staff()).status_code == 422


def test_a_close_waits_for_an_open_invoice(api, monkeypatch):
    from api.routers import admin_aws_bills
    from tests.unit.aa1155_cognito_session import cognito_session_assumed
    monkeypatch.setattr(admin_aws_bills.aws_bills, "close_month",
                        AsyncMock(side_effect=aws_bills.BillStateConflict("invoice_pending")))
    with cognito_session_assumed(api.app_ref):
        r = api.post("/admin/aws-bills/infra/2026-11/close", headers=_staff())
    assert r.status_code == 409 and r.json()["detail"]["code"] == "bill_invoice_pending"
    assert "waits for approval" in r.json()["detail"]["message"]
