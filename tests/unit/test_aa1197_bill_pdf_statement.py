"""AA-1197 slice 3 — the bill PDF per account and month, its seal for a closed month, and the whole-system monthly
cost statement (JSON, CSV, PDF). No DB, no AWS: invented accounts and amounts; the account ID is the AWS documentation
example."""
from __future__ import annotations

import asyncio
import csv
import io
import re
from datetime import date, datetime, timezone
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock

import asyncpg
import pytest
from fastapi.testclient import TestClient

from api.services import aws_bills, bill_pdf, cost_statement, cost_statement_settings, pdf_writer

_SECRET = "aa1197-s3-test-admin-secret"
_STAFF_ID = "00000000-0000-4000-8000-000000001197"
FAKE_ID = "123456789012"   # the AWS documentation example account, never a real one
NOW = datetime(2026, 11, 30, 9, 0, tzinfo=timezone.utc)


def _bill(status="closed", **over):
    bill = {
        "bill_id": 41, "account_key": "infra", "label": "Main infrastructure", "account_id": FAKE_ID,
        "month": "2026-10", "revision": 1, "status": status, "estimated": False,
        "fetched_at": "2026-11-29T01:05:00+00:00", "final_at": "2026-11-05T01:05:00+00:00",
        "closed_at": "2026-11-29T08:00:00+00:00" if status == "closed" else None,
        "unblended_total": 213.87, "unblended_total_exact": "213.8718927776",
        "net_unblended_total": 213.87, "net_unblended_total_exact": "213.8718927776",
        "tax_total": 0.0, "tax_total_exact": "0", "credit_total": -10.5, "credit_total_exact": "-10.5",
        "refund_total": 0.0, "refund_total_exact": "0", "marketplace_total": 3.01, "marketplace_total_exact": "3.005",
        "by_service": [{"key": "Amazon Zz Compute (with parens)", "unblended": 224.37, "net_unblended": 224.37,
                        "unblended_exact": "224.3718927776",
                        "record_types": [{"record_type": "Usage", "unblended": 224.37}]},
                       {"key": "Zz Support", "unblended": -10.5, "net_unblended": -10.5, "unblended_exact": "-10.5",
                        "record_types": [{"record_type": "Credit", "unblended": -10.5}]}],
        "by_billing_entity": [{"key": "AWS", "unblended": 213.87, "net_unblended": 213.87,
                               "unblended_exact": "213.8718927776",
                               "record_types": [{"record_type": "Usage", "unblended": 224.37}]}],
    }
    if status == "estimated":
        bill["final_at"] = None
    bill.update(over)
    return bill


def _text(pdf: bytes) -> str:
    return pdf.decode("latin-1")


# ── the writer ────────────────────────────────────────────────────────────────────────────────────────────────────

def test_clean_folds_accents_and_punctuation_to_ascii():
    assert pdf_writer.clean("Hoá đơn — tháng “10”\tx") == 'Hoa don - thang "10"    x'
    assert pdf_writer.clean("Zz ★ \x07plan") == "Zz ? plan"


def test_the_writer_is_byte_for_byte_deterministic_and_well_formed():
    def make():
        doc = pdf_writer.Document(title="Zz", footer="Zz footer")
        doc.heading("Heading (one)")
        doc.table(["A", "B"], [[f"row {i}", f"{i}.00"] for i in range(120)], right=(1,))   # several pages
        return doc.render(created=NOW)

    a, b = make(), make()
    assert a == b and a.startswith(b"%PDF-1.4") and a.rstrip().endswith(b"%%EOF")
    text = _text(a)
    pages = int(re.search(r"/Type /Pages /Count (\d+)", text).group(1))
    assert pages >= 2 and f"(1 / {pages})" in text and "(Heading \\(one\\))" in text
    assert text.count("(A)") == pages            # the header row repeats on every page
    xref = int(text.rsplit("startxref\n", 1)[1].split("\n")[0])
    assert a[xref:xref + 4] == b"xref"
    for n, off in enumerate(re.findall(r"(\d{10}) 00000 n", text), start=1):
        assert a[int(off):].startswith(f"{n} 0 obj".encode())
    assert "/CreationDate (D:20261130090000Z)" in text and "FlateDecode" not in text


# ── the bill PDF ──────────────────────────────────────────────────────────────────────────────────────────────────

def test_the_bill_pdf_is_deterministic_and_carries_the_totals_and_the_source_note():
    a, b = bill_pdf.render_bill(_bill()), bill_pdf.render_bill(_bill())
    assert a == b and bill_pdf.sha256(a) == bill_pdf.sha256(b)
    text = _text(a)
    assert a.startswith(b"%PDF")
    for needle in ("(Adventure Asia)", "(Monthly AWS bill - October 2026)", "(213.87)", "(-10.50)", "(3.01)",
                   f"({FAKE_ID})", "(Closed: frozen by an administrator, it never changes \\(revision 1\\))",
                   "Amazon Zz Compute \\(with parens\\)", "(By billing entity)"):
        assert needle in text, needle
    assert "Generated from AWS Cost Explorer data stored on 2026-11-29; a final month matches the AWS bill;" in text
    assert "/CreationDate (D:20261129080000Z)" in text      # the close time, never the clock


def test_a_bill_pdf_changes_with_its_data_and_never_with_the_clock_or_the_line_order():
    base = bill_pdf.render_bill(_bill())
    assert bill_pdf.render_bill(_bill(unblended_total_exact="213.88")) != base
    assert bill_pdf.render_bill(_bill("final")) != base
    shuffled = _bill()
    shuffled["by_service"] = list(reversed(shuffled["by_service"]))   # the database order never matters
    assert bill_pdf.render_bill(shuffled) == base
    est = _text(bill_pdf.render_bill(_bill("estimated")))
    assert "(Estimated: AWS may still revise this month \\(revision 1\\))" in est and "Final since" not in est
    assert "(not resolved)" in _text(bill_pdf.render_bill(_bill(account_id=None)))
    warned = _text(bill_pdf.render_bill(_bill(), warning="WARNING: zz differs"))
    assert "(WARNING: zz differs)" in warned


# ── the seal ──────────────────────────────────────────────────────────────────────────────────────────────────────

class SealPool:
    def __init__(self, seals=None, missing=False, race=None):
        self.seals, self.missing, self.race, self.calls = list(seals or []), missing, race, []

    async def fetch(self, sql, *args):
        self.calls.append(("fetch", args))
        if self.missing:
            raise asyncpg.exceptions.UndefinedTableError("no table")
        return list(self.seals)

    async def execute(self, sql, *args):
        self.calls.append(("execute", args))
        if self.race:                       # another request sealed it first
            self.seals.append(self.race)
            return "INSERT 0 0"
        self.seals.append({"renderer": args[1], "sha256": args[2], "byte_size": args[3], "account_label": args[4],
                           "account_id": args[5], "generated_at": NOW, "generated_by": args[6]})
        return "INSERT 0 1"


def _seal_row(sha, label="Main infrastructure", account_id=FAKE_ID, renderer=bill_pdf.RENDERER):
    return {"renderer": renderer, "sha256": sha, "byte_size": 10, "account_label": label, "account_id": account_id,
            "generated_at": NOW, "generated_by": "admin:zz"}


def _run(coro):
    return asyncio.run(coro)


def test_an_administrator_seals_a_closed_month_with_its_frozen_identity_and_later_renders_match():
    pool = SealPool()
    printed, pdf, info = _run(bill_pdf.document(pool, _bill(), seal_as="admin:zz"))
    assert info["state"] == "sealed" and info["match"] is True and info["sha256"] == bill_pdf.sha256(pdf)
    assert pool.calls[1][1] == (41, bill_pdf.RENDERER, bill_pdf.sha256(pdf), len(pdf), "Main infrastructure",
                                FAKE_ID, "admin:zz")
    # the env changes later: a new label and an unresolved ID; the closed bill still prints the frozen values
    _, again, info2 = _run(bill_pdf.document(pool, _bill(label="Renamed", account_id=None)))
    assert again == pdf and info2["state"] == "match"


def test_nothing_is_sealed_while_the_account_id_is_unresolved():
    for account_id in (None, "<not-resolved>", "12345678901"):
        pool = SealPool()
        _, _, info = _run(bill_pdf.document(pool, _bill(account_id=account_id), seal_as="admin:zz"))
        assert info["state"] == "unresolved" and info["sha256"] is None
        assert not [c for c in pool.calls if c[0] == "execute"]


def test_only_a_seal_holder_writes_and_a_mismatch_is_reported():
    pool = SealPool()
    assert _run(bill_pdf.document(pool, _bill()))[2]["state"] == "unsealed"           # a read never writes
    assert not [c for c in pool.calls if c[0] == "execute"]
    _, _, bad = _run(bill_pdf.document(SealPool([_seal_row("f" * 64)]), _bill()))
    assert bad["state"] == "mismatch" and bad["match"] is False and bad["sha256"] == "f" * 64
    assert "does not match the copy sealed on 2026-11-30" in bill_pdf.mismatch_warning(bad)
    pdf = bill_pdf.render_bill(_bill())
    raced = SealPool(race=_seal_row(bill_pdf.sha256(pdf)))
    assert _run(bill_pdf.document(raced, _bill(), seal_as="admin:zz"))[2]["state"] == "match"


def test_an_open_month_is_never_sealed_and_a_missing_table_is_reported():
    pool = SealPool()
    _, _, info = _run(bill_pdf.document(pool, _bill("final"), seal_as="admin:zz"))
    assert info["state"] == "not_closed" and pool.calls == []
    assert _run(bill_pdf.document(SealPool(missing=True), _bill(), seal_as="admin:zz"))[2]["state"] == "unavailable"


# ── the statement ─────────────────────────────────────────────────────────────────────────────────────────────────

LABELS = {"infra": "Main infrastructure", "llm_fallback": "LLM fallback", "llm_serving": "LLM serving",
          "management": "Organization management"}


def _meta(key):
    return {"account_key": key, "label": LABELS.get(key, key), "account_id": FAKE_ID if key == "infra" else None,
            "configured": key != "management"}


def _aws(key, total, status="final"):
    return {"account_key": key, "revision": 1, "status": status, "unblended_total": Decimal(total),
            "net_unblended_total": Decimal(total), "tax_total": Decimal(0), "credit_total": Decimal(0),
            "refund_total": Decimal(0), "marketplace_total": Decimal(0), "fetched_at": NOW, "closed_at": None}


CONNECTIONS = {
    "zz-anthropic": {"kind": "anthropic", "label": "Anthropic API", "auth_mode": "api_key", "account_id_env": None},
    "zz-main": {"kind": "bedrock", "label": "Zz main", "auth_mode": "task_role", "account_id_env": None},
    "zz-serving": {"kind": "bedrock", "label": "Zz serving", "auth_mode": "assume_role",
                   "account_id_env": "BEDROCK_ACCT_PAYER"},
    "zz-openai": {"kind": "openai", "label": "OpenAI API", "auth_mode": "api_key", "account_id_env": None},
}
LLM = [
    {"provider": "anthropic", "account": "zz-anthropic", "calls": 40, "cost_usd": Decimal("12.345")},
    {"provider": "bedrock", "account": "acc3", "calls": 900, "cost_usd": Decimal("50")},          # legacy fallback
    {"provider": "anthropic", "account": "zz-main", "calls": 5, "cost_usd": Decimal("7")},        # kind rule wins
    {"provider": "bedrock-satellite", "account": "zz-serving", "calls": 2, "cost_usd": Decimal("4")},
    {"provider": "openai", "account": None, "calls": 3, "cost_usd": Decimal("1.5")},              # no connection key
    {"provider": "typesafe", "account": "typesafe", "calls": 100, "cost_usd": Decimal("2.25")},   # Jev
    {"provider": "mock", "account": "mock", "calls": 9, "cost_usd": Decimal(0)},
    {"provider": None, "account": None, "model": "gpt-4.1", "calls": 4, "cost_usd": Decimal("0.4")},     # pre-153
    {"provider": None, "account": None, "model": "sonnet-4-6", "calls": 6, "cost_usd": Decimal("3")},    # pre-153
]


def _sources(**over):
    s = {"aws": [_aws("infra", "213.8718927776", "closed"), _aws("llm_serving", "40.10", "estimated")],
         "expected": ["infra", "llm_fallback", "llm_serving", "management"], "llm": LLM, "connections": CONNECTIONS,
         "dfs": {"calls": 12, "cost_usd": Decimal("0.6")},
         "geo": [{"provider": "geoapify", "calls": 30, "cost_usd": Decimal("0.03")},
                 {"provider": "nominatim", "calls": 80, "cost_usd": Decimal(0)}],
         "fixed": [("Zz hosting", Decimal("20")), ("Zz tracker", Decimal("8"))], "errors": []}
    s.update(over)
    return s


def test_ledger_rows_split_vendors_jev_and_bedrock_per_serving_account():
    out = cost_statement.classify_llm(LLM, CONNECTIONS)
    assert [(v["key"], v["name"], v["calls"], v["cost"]) for v in out["vendor"]] == [
        ("zz-anthropic", "Anthropic API", 40, Decimal("12.345")),
        ("openai:unattributed", "OpenAI API (no connection key)", 7, Decimal("1.9"))]   # 1.5 + the old gpt row
    assert out["jev"] == {"calls": 100, "cost": Decimal("2.25")}
    assert out["bedrock"] == {"llm_fallback": {"calls": 900, "cost": Decimal(50)},
                              "infra": {"calls": 11, "cost": Decimal(10)},              # zz-main + the old sonnet row
                              "llm_serving": {"calls": 2, "cost": Decimal(4)}}
    assert out["mock"]["calls"] == 9


@pytest.mark.parametrize("account,conn,expected", [
    (None, None, "infra"), ("acc2", None, "infra"), ("acc3", None, "llm_fallback"), ("zz-old", None, None),
    ("zz", {"auth_mode": "task_role"}, "infra"),
    ("zz", {"auth_mode": "assume_role", "account_id_env": "BEDROCK_ACCT_PAYER"}, "llm_serving"),
    ("zz", {"auth_mode": "assume_role", "account_id_env": "BEDROCK_ACCT_PRIMARY"}, "llm_fallback"),
    ("zz", {"auth_mode": "assume_role", "account_id_env": None}, None),
])
def test_serving_account(account, conn, expected):
    assert cost_statement.serving_account(account, conn) == expected


def test_the_statement_adds_each_basis_once_and_never_counts_bedrock_twice():
    st = cost_statement.build(date(2026, 10, 1), _sources(), NOW, meta=_meta)
    by_key = {r["key"]: r for r in st["rows"]}
    assert by_key["aws:infra"]["amount_usd"] == 213.87 and by_key["aws:infra"]["basis_label"] == "AWS bill - closed"
    assert by_key["aws:infra"]["account_id"] == FAKE_ID and by_key["aws:llm_serving"]["status"] == "estimated"
    assert by_key["llm:zz-anthropic"]["basis"] == "ledger" and by_key["llm:zz-anthropic"]["amount_usd"] == 12.35
    assert by_key["jev"]["calls"] == 100 and by_key["dataforseo"]["amount_usd"] == 0.6
    assert "geo:geoapify" in by_key and "geo:nominatim" not in by_key   # a free geocoder adds no row
    assert by_key["fixed:Zz hosting"]["basis_label"] == "Fixed plan"
    t = st["totals"]
    assert t["by_basis_exact"] == {"aws_bill": "253.9718927776", "ledger": "17.125", "fixed_plan": "28"}
    # shown cents: 12.35 + 1.90 + 2.25 + 0.60 + 0.03 = 17.13 (exact 17.125); no Bedrock in it
    assert t["by_basis"] == {"aws_bill": 253.97, "ledger": 17.13, "fixed_plan": 28.0}
    assert t["grand_total"] == 299.1 and t["grand_total_exact"] == "299.0968927776"
    left = {x["key"]: x for x in st["left_out"]}
    assert left["bedrock:infra"]["reason"] == "Already inside the AWS bill of Main infrastructure"
    assert left["bedrock:llm_serving"]["amount_usd"] == 4.0
    assert left["bedrock:llm_fallback"]["reason"] == "Its AWS bill is not stored: not in the totals"
    assert "mock" in left
    assert {m["account_key"]: m["reason"] for m in st["missing_accounts"]} == {
        "llm_fallback": "no_bill", "management": "not_configured"}
    assert "Nothing is counted twice" in st["rule"] and [r["key"] for r in st["rows"]][:2] == ["aws:infra",
                                                                                              "aws:llm_serving"]


def test_october_a_bill_that_does_not_cover_its_ledger_bedrock_adds_the_uncovered_part():
    """The S299 live shape: the LLM fallback account served 248.33 USD of Bedrock (67,621 calls) in October, but its
    stored October bill is 0.20 USD (it changed payer); the uncovered 248.13 USD is counted as a ledger row."""
    src = _sources(aws=[_aws("infra", "213.8718927776", "closed"), _aws("llm_fallback", "0.20", "final")],
                   llm=[{"provider": "bedrock", "account": "acc3", "calls": 67621, "cost_usd": Decimal("248.33")},
                        {"provider": "bedrock", "account": "acc2", "calls": 10, "cost_usd": Decimal("5")}],
                   dfs={}, geo=[], fixed=[])
    st = cost_statement.build(date(2026, 10, 1), src, NOW, meta=_meta)
    left = {x["key"]: x for x in st["left_out"]}
    fb = left["bedrock:llm_fallback"]
    assert fb["covered"] is False and fb["uncovered_usd"] == 248.13 and fb["amount_usd"] == 248.33
    assert "does not cover it (payer change or Marketplace billed elsewhere)" in fb["reason"]
    assert left["bedrock:infra"]["covered"] is True
    by_key = {r["key"]: r for r in st["rows"]}
    row = by_key["bedrock_uncovered:llm_fallback"]
    assert row["basis"] == "ledger" and row["amount_usd"] == 248.13 and row["calls"] == 67621
    assert "bedrock_uncovered:infra" not in by_key
    assert st["totals"]["by_basis"] == {"aws_bill": 214.07, "ledger": 248.13, "fixed_plan": 0.0}
    assert st["totals"]["grand_total"] == 462.2
    assert "payer change" in st["rule"] and "max(1 USD, 20 % of the bill)" in st["rule"]
    text = _text(bill_pdf.render_statement(st))
    assert "(Amazon Bedrock model calls not on the LLM)" in text and "(67,621 calls)" in text   # a wrapped cell
    csv_rows = list(csv.reader(io.StringIO(cost_statement.statement_csv(st))))
    assert any(r[3].startswith("Amazon Bedrock model calls not on the") and r[7] == "248.13" for r in csv_rows)


@pytest.mark.parametrize("ledger,bill,covered", [
    ("1.19", "0.20", True), ("1.21", "0.20", False),      # the 1 USD floor
    ("119.9", "100", True), ("120.1", "100", False),      # 20 % of the bill
    ("0", "0", True), ("5", "-3", False),
])
def test_covered_by_bill(ledger, bill, covered):
    assert cost_statement.covered_by_bill(Decimal(ledger), Decimal(bill)) is covered


def test_calls_are_singular_or_plural():
    assert bill_pdf.calls_text(1) == "1 call" and bill_pdf.calls_text(2) == "2 calls"
    assert bill_pdf.calls_text(1234) == "1,234 calls"


def test_the_pdfs_are_seven_bit_ascii_for_the_api_gateway():
    assert bill_pdf.RENDERER == "aws-bill-pdf/2"
    st = cost_statement.build(date(2026, 10, 1), _sources(), NOW, meta=_meta)
    for pdf in (bill_pdf.render_bill(_bill(label="Hoá đơn — Zz")), bill_pdf.render_statement(st)):
        assert max(pdf) < 0x80 and pdf.startswith(b"%PDF-1.4\n1 0 obj")


def test_bedrock_of_an_account_outside_the_read_list_is_listed_as_missing():
    st = cost_statement.build(date(2026, 10, 1), _sources(expected=["infra"], aws=[]), NOW, meta=_meta)
    assert {m["account_key"] for m in st["missing_accounts"]} == {"infra", "llm_fallback", "llm_serving"}
    unknown = cost_statement.build(date(2026, 10, 1), _sources(
        llm=[{"provider": "bedrock", "account": "zz-old", "calls": 1, "cost_usd": Decimal(2)}]), NOW, meta=_meta)
    assert unknown["left_out"][0]["key"] == "bedrock:unknown"
    assert "not in the totals" in unknown["left_out"][0]["reason"]


def test_totals_add_the_amounts_as_shown():
    plans = [(f"Zz {i}", Decimal("0.005")) for i in range(3)]
    st = cost_statement.build(date(2026, 10, 1), {"fixed": plans}, NOW, meta=_meta)
    assert [r["amount_usd"] for r in st["rows"]] == [0.01, 0.01, 0.01]
    assert st["totals"]["by_basis"]["fixed_plan"] == 0.03 and st["totals"]["grand_total"] == 0.03
    assert st["totals"]["by_basis_exact"]["fixed_plan"] == "0.015"


def test_a_month_with_nothing_stored_is_all_zero_and_a_failed_source_is_listed():
    st = cost_statement.build(date(2026, 1, 1), {"errors": [{"source": "llm", "message": "x"}]}, NOW, meta=_meta)
    assert st["rows"] == [] and st["totals"]["grand_total"] == 0.0 and st["errors"][0]["source"] == "llm"


def test_the_statement_csv_has_items_left_out_missing_errors_and_totals_without_an_account_id():
    src = _sources(errors=[{"source": "geo", "message": "The geo source could not be read: its rows are missing."}])
    st = cost_statement.build(date(2026, 10, 1), src, NOW, meta=_meta)
    rows = list(csv.reader(io.StringIO(cost_statement.statement_csv(st))))
    assert tuple(rows[0]) == cost_statement.CSV_COLUMNS
    kinds = [r[1] for r in rows[1:]]
    assert kinds.count("item") == len(st["rows"]) and kinds.count("left_out") == len(st["left_out"])
    assert kinds.count("missing_account") == 2 and kinds.count("error") == 1 and kinds.count("total") == 4
    assert kinds.index("error") < kinds.index("total") and kinds.index("missing_account") < kinds.index("total")
    assert rows[-1][3] == "Grand total" and rows[-1][7] == "299.10"
    assert not any(re.fullmatch(r"\d{12}", c) for r in rows for c in r)


@pytest.mark.parametrize("value,expected", [
    ("=HYPERLINK(1)", "'=HYPERLINK(1)"), ("+1", "'+1"), ("-cmd", "'-cmd"), ("@SUM", "'@SUM"), ("\tx", "'\tx"),
    ("\rx", "'\rx"), ("Amazon Zz", "Amazon Zz"), (None, ""),
])
def test_csv_text_cells_cannot_start_a_formula(value, expected):
    assert aws_bills.csv_text(value) == expected


def test_formula_names_are_neutralised_in_both_csvs_but_amounts_stay_numbers():
    st = cost_statement.build(date(2026, 10, 1), {"fixed": [("=cmd|' /C calc'!A0", Decimal(1))]}, NOW, meta=_meta)
    assert ",'=cmd|' /C calc'!A0," in cost_statement.statement_csv(st)
    bill = {"account_key": "infra", "month": "2026-10", "revision": 1, "status": "final", "estimated": False,
            "fetched_at": None, "lines": [{"dimension": "service", "service": "@Zz", "billing_entity": None,
                                            "record_type": "Credit", "unblended": "-10.5", "net_unblended": "-10.5",
                                            "estimated": False}]}
    for f in aws_bills.TOTAL_FIELDS:
        bill[f"{f}_exact"] = "0"
    line = list(csv.reader(io.StringIO(aws_bills.bill_csv(bill))))[1]
    assert line[7] == "'@Zz" and line[9] == "-10.5"


def test_the_statement_pdf_names_every_basis_and_the_rule():
    st = cost_statement.build(date(2026, 10, 1), _sources(), NOW, meta=_meta)
    pdf = bill_pdf.render_statement(st)
    text = _text(pdf)
    assert pdf.startswith(b"%PDF") and pdf == bill_pdf.render_statement(st)
    for needle in ("(Monthly cost statement - October 2026)", "(Grand total)", "(299.10)", "(AWS bill - closed)",
                   "(System ledger \\(estimate\\))", "(Fixed plan)", f"\\({FAKE_ID}\\))", "Nothing is counted twice",
                   "Its AWS bill is not stored: not in the totals"):
        assert needle in text, needle


class StatementPool:
    def __init__(self, fail=()):
        self.fail = set(fail)

    async def fetch(self, sql, *args):
        if "aws_bill_month" in sql:
            if "aws" in self.fail:
                raise asyncpg.exceptions.UndefinedTableError("no")
            return [_aws("infra", "213.8718927776", "final")]
        if "llm_provider_connection" in sql:
            return [{"connection_key": k, **v} for k, v in CONNECTIONS.items()]
        if "llm_call_daily" in sql:
            assert args == (date(2026, 10, 1), date(2026, 11, 1))
            return LLM
        if "geocode_call" in sql:
            return []
        raise AssertionError(sql)

    async def fetchrow(self, sql, *args):
        assert "dfs_call_log" in sql and args[0] == datetime(2026, 10, 1, tzinfo=timezone.utc)
        return {"calls": 0, "cost_usd": Decimal(0)}


def test_statement_reads_each_source_and_refuses_a_future_month(monkeypatch):
    monkeypatch.setattr(cost_statement.aws_bills, "account_meta", _meta)
    monkeypatch.setattr(cost_statement, "fixed_plans", lambda month: ([], ["zz bad entry"]))
    st = asyncio.run(cost_statement.statement(StatementPool(), date(2026, 10, 1), now=NOW))
    assert st["totals"]["by_basis"]["aws_bill"] == 213.87
    assert st["errors"] == [{"source": "fixed_plans", "message": "A fixed plan entry was skipped: zz bad entry"}]
    broken = asyncio.run(cost_statement.statement(StatementPool(fail=("aws",)), date(2026, 10, 1), now=NOW))
    assert {"source": "aws", "message": "The aws source could not be read: its rows are missing."} in broken["errors"]
    assert broken["totals"]["by_basis"]["ledger"] == 16.5       # 12.35 + 1.90 + 2.25: the rest still answers
    with pytest.raises(ValueError):
        asyncio.run(cost_statement.statement(StatementPool(), date(2026, 12, 1), now=NOW))


# ── the fixed plans setting ───────────────────────────────────────────────────────────────────────────────────────

PLANS = {"Zz b": {"usd": 8, "from": "2026-01", "to": "2026-09"}, "Zz a": {"usd": 20.5, "from": "2026-10"},
         "  Zz   c ": {"usd": 0, "from": "2026-05"}}


@pytest.mark.parametrize("month,expected", [
    (date(2026, 10, 1), [("Zz a", Decimal("20.5")), ("Zz c", Decimal(0))]),
    (date(2026, 9, 1), [("Zz b", Decimal(8)), ("Zz c", Decimal(0))]),
    (date(2025, 12, 1), []),
])
def test_a_plan_counts_only_inside_its_window(monkeypatch, month, expected):
    monkeypatch.setattr(cost_statement_settings, "_value", lambda: PLANS)
    assert cost_statement_settings.fixed_plans(month) == (expected, [])


def test_the_reader_skips_bad_entries_and_says_why(monkeypatch):
    monkeypatch.setattr(cost_statement_settings, "_value", lambda: {"Zz neg": {"usd": -1, "from": "2026-01"},
                                                                     "Zz ok": {"usd": 1.5, "from": "2026-01"}})
    plans, skipped = cost_statement_settings.fixed_plans(date(2026, 10, 1))
    assert plans == [("Zz ok", Decimal("1.5"))] and skipped == ['"Zz neg": usd must be between 0 and 100000']
    monkeypatch.setattr(cost_statement_settings, "_value", lambda: ["Zz"])
    assert cost_statement_settings.fixed_plans(date(2026, 10, 1)) == ([], ["the fixed plans setting is not an object"])


@pytest.mark.parametrize("value,problem", [
    ({}, None), (PLANS, None),
    ([], "value must be an object"), ({"Zz": 20}, "must be {"), ({"Zz": {"usd": 1}}, "must be {"),
    ({"Zz": {"usd": 1, "from": "2026-01", "zz": 1}}, "must be {"), ({"Zz": {"usd": True, "from": "2026-01"}}, "number"),
    ({"Zz": {"usd": 100001, "from": "2026-01"}}, "between 0 and 100000"),
    ({"Zz": {"usd": 1, "from": "2026-13"}}, "from must be"), ({"Zz": {"usd": 1, "from": "2026-05", "to": "2026-04"}},
                                                              "not before from"),
    ({"": {"usd": 1, "from": "2026-01"}}, "plan name"), ({"Zz": {"usd": 1, "from": "2026-01"},
                                                          " zz ": {"usd": 2, "from": "2026-01"}}, "differ"),
    ({f"Zz {i}": {"usd": 1, "from": "2026-01"} for i in range(51)}, "at most 50"),
])
def test_value_problem(value, problem):
    out = cost_statement_settings.value_problem(value)
    assert (out is None) if problem is None else (problem in (out or "")), out


def test_the_registry_refuses_a_bad_plan_value_before_it_is_proposed():
    from api.services import settings_registry
    assert settings_registry.shape_problem(cost_statement_settings.KEY, {"Zz": 20}) is not None
    assert settings_registry.shape_problem(cost_statement_settings.KEY, PLANS) is None


# ── routes ────────────────────────────────────────────────────────────────────────────────────────────────────────

def _seal_info(state, sha="a" * 64):
    return {"state": state, "renderer": bill_pdf.RENDERER, "rendered_sha256": sha, "sha256": sha,
            "match": state != "mismatch", "generated_at": NOW.isoformat(), "generated_by": "admin:zz"}


@pytest.fixture
def api(monkeypatch):
    from api.main import app
    from api.routers import admin, admin_aws_bills, admin_cost_statement, admin_settings

    monkeypatch.setenv("ADMIN_SECRET", _SECRET)
    monkeypatch.setattr(admin, "ADMIN_SECRET", _SECRET)
    monkeypatch.setattr(admin_settings, "ADMIN_SECRET", _SECRET)
    monkeypatch.setattr(app.state, "pool", MagicMock(), raising=False)
    monkeypatch.setattr(app.state, "redis", None, raising=False)
    monkeypatch.setattr(admin_aws_bills.aws_bills, "get_bill", AsyncMock(return_value=_bill()))
    close = AsyncMock(return_value=_bill())
    monkeypatch.setattr(admin_aws_bills.aws_bills, "close_month", close)
    state = {"seal": "sealed"}

    async def document(pool, bill, *, seal_as=None):
        state["seal_as"] = seal_as
        return bill, bill_pdf.render_bill(bill), _seal_info(state["seal"])

    monkeypatch.setattr(admin_aws_bills.bill_pdf, "document", document)
    st = cost_statement.build(date(2026, 10, 1), _sources(), NOW, meta=_meta)
    statement = AsyncMock(return_value=st)
    monkeypatch.setattr(admin_cost_statement.cost_statement, "statement", statement)
    client = TestClient(app)
    client.state, client.statement_mock, client.app_ref = state, statement, app
    return client


def _staff(role="admin"):
    return {"X-Admin-Secret": _SECRET, "x-admin-role": role, "x-admin-user-id": _STAFF_ID}


def test_policy_entries():
    from api.core import staff_authz as sa
    assert sa.POLICY[("GET", "/admin/aws-bills/{account_key}/{month}/pdf")] == sa.SPEND_READ
    for p in ("", "/csv", "/pdf"):
        assert sa.POLICY[("GET", "/admin/cost-statement/{month}" + p)] == sa.SPEND_READ


@pytest.mark.parametrize("role,code", [("admin", 200), ("finance", 200), ("ai_ops", 200), ("content", 403),
                                       ("viewer", 403), ("support", 403)])
def test_pdf_and_statement_reads_follow_spend_read(api, role, code):
    for path in ("/admin/aws-bills/infra/2026-10/pdf", "/admin/cost-statement/2026-10",
                 "/admin/cost-statement/2026-10/csv", "/admin/cost-statement/2026-10/pdf"):
        assert api.get(path, headers=_staff(role)).status_code == code, path


def test_only_an_administrator_download_may_seal(api):
    r = api.get("/admin/aws-bills/infra/2026-10/pdf", headers=_staff())
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
    assert 'attachment; filename="aws-bill-infra-2026-10-r1-closed.pdf"' == r.headers["content-disposition"]
    assert r.content == bill_pdf.render_bill(_bill()) and r.headers["x-pdf-seal"] == "sealed"
    assert api.state["seal_as"] == f"admin:{_STAFF_ID}"
    for role in ("finance", "ai_ops"):
        assert api.get("/admin/aws-bills/infra/2026-10/pdf", headers=_staff(role)).status_code == 200
        assert api.state["seal_as"] is None, role


def test_a_mismatching_render_carries_a_warning(api):
    api.state["seal"] = "mismatch"
    r = api.get("/admin/aws-bills/infra/2026-10/pdf", headers=_staff("finance"))
    assert r.headers["x-pdf-seal"] == "mismatch" and b"WARNING: this rendering does not match" in r.content


def test_the_bill_detail_compares_without_writing(api):
    body = api.get("/admin/aws-bills/infra/2026-10", headers=_staff()).json()
    assert body["pdf_seal"]["state"] == "sealed" and api.state["seal_as"] is None


def test_the_close_seals_as_the_administrator(api):
    from tests.unit.aa1155_cognito_session import cognito_session_assumed
    with cognito_session_assumed(api.app_ref):
        r = api.post("/admin/aws-bills/infra/2026-10/close", headers=_staff())
    assert r.status_code == 200 and r.json()["pdf_seal"]["state"] == "sealed"
    assert api.state["seal_as"] == f"admin:{_STAFF_ID}"


def test_the_statement_routes(api):
    r = api.get("/admin/cost-statement/2026-10", headers=_staff())
    assert r.status_code == 200 and r.json()["totals"]["grand_total"] == 299.1
    assert api.statement_mock.call_args.args[1] == date(2026, 10, 1)
    c = api.get("/admin/cost-statement/2026-10/csv", headers=_staff())
    assert c.headers["content-type"].startswith("text/csv") and "cost-statement-2026-10.csv" in \
        c.headers["content-disposition"]
    p = api.get("/admin/cost-statement/2026-10/pdf", headers=_staff())
    assert p.content.startswith(b"%PDF") and "cost-statement-2026-10.pdf" in p.headers["content-disposition"]


def test_bad_and_future_months_are_refused(api):
    assert api.get("/admin/cost-statement/2026-13", headers=_staff()).status_code == 422
    assert api.get("/admin/cost-statement/26-10", headers=_staff()).status_code == 422
    api.statement_mock.side_effect = ValueError("future")
    assert api.get("/admin/cost-statement/2027-01", headers=_staff()).status_code == 422
