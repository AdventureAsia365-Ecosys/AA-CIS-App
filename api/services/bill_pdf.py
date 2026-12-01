"""AA-1197 slice 3 — the PDF of one account's monthly AWS bill and of the monthly cost statement, rendered on the server
from stored rows (never an AWS call) with the deterministic writer api/services/pdf_writer.py; and the seal of a closed
month's PDF (shared.aws_bill_pdf, CIS 503).

    def render_bill(bill, *, warning=None) -> bytes            bill = aws_bills.get_bill(...) (lines grouped)
    def render_statement(st) -> bytes                          st = cost_statement.statement(...)
    async def document(pool, bill, *, seal_as=None)            -> (bill as printed, pdf bytes, seal state)
    def sha256(pdf) -> str

Determinism. A bill PDF holds only stored values: the totals and lines (sorted here, never by a database collation),
the status and the stored times (its creation date is the close time of a closed month, else the fetch time), the
account label and the AWS account ID. No clock. For a closed bill the label and ID are the ones frozen by its first
seal (CIS 503 ``account_label`` / ``account_id``), so a later rendering never depends on a value resolved at run time;
``RENDERER`` changes with any change to the layout or wording (labels included), and a new renderer version gets its
own seal. Nothing is sealed while the account ID cannot be resolved.

Seal states (``document``): ``not_closed`` (an open month is never sealed), ``sealed`` (this call sealed it),
``match`` / ``mismatch`` (compared with the stored seal of ``RENDERER``; a mismatch is logged as an error),
``unsealed`` (closed, not sealed yet, and this caller may not seal), ``unresolved`` (closed, not sealed, the account ID
is unknown), ``unavailable`` (CIS 503 not applied yet).
"""
from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Optional

import asyncpg
import structlog

from api.services.pdf_writer import Document

logger = structlog.get_logger()

RENDERER = "aws-bill-pdf/2"   # 2 (S299 live check): 7-bit ASCII bytes, no binary marker comment
COMPANY = "Adventure Asia"
STATUS_TEXT = {
    "estimated": "Estimated: AWS may still revise this month",
    "final": "Final: AWS no longer revises this month",
    "closed": "Closed: frozen by an administrator, it never changes",
}
# AA-1277: an invoice-backed final month. A bill without an invoice renders byte for byte as before, and an invoice
# never joins a bill that is already closed (approval on a closed month writes a new revision, a new bill_id), so no
# stored seal of RENDERER 2 can stop matching: the renderer version stays.
INVOICE_FINAL_TEXT = "Final: the reseller's invoice is the official figure"
WARNING_COLOR = (0.7, 0.1, 0.1)
CENT = Decimal("0.01")
ACCOUNT_ID = re.compile(r"^\d{12}$")
_EPOCH = datetime(2020, 1, 1, tzinfo=timezone.utc)
_SEAL_SQL = """
    INSERT INTO shared.aws_bill_pdf (bill_id, renderer, sha256, byte_size, account_label, account_id, generated_by)
    VALUES ($1, $2, $3, $4, $5, $6, $7)
    ON CONFLICT (bill_id, renderer) DO NOTHING
"""
_SEALS_SQL = """
    SELECT renderer, sha256, byte_size, account_label, account_id, generated_at, generated_by
      FROM shared.aws_bill_pdf
     WHERE bill_id = $1
     ORDER BY generated_at, renderer
"""


def _shown(v: Any) -> Decimal:
    return Decimal(str(v)).quantize(CENT, rounding=ROUND_HALF_UP)


def usd(v: Any) -> str:
    """An amount as text at cents with thousands separators ("1,234.56", "-4.50")."""
    return f"{_shown(v):,}"


def _when(v: Optional[str]) -> Optional[datetime]:
    return datetime.fromisoformat(v).astimezone(timezone.utc) if v else None


def _utc(v: Optional[str]) -> Optional[str]:
    t = _when(v)
    return t.strftime("%Y-%m-%d %H:%M UTC") if t else None


def month_name(month: str) -> str:
    return datetime.strptime(month, "%Y-%m").strftime("%B %Y")


def calls_text(n: int) -> str:
    """ "1 call", "2 calls", "1,234 calls"."""
    return f"{n:,} call" if n == 1 else f"{n:,} calls"


def sha256(pdf: bytes) -> str:
    return hashlib.sha256(pdf).hexdigest()


def _exact(g: dict) -> Decimal:
    return Decimal(str(g.get("unblended_exact", g["unblended"])))


def _groups(doc: Document, title: str, groups: list[dict], key_header: str) -> None:
    """One table of a grouping, largest first then by key (code point order); the total row adds the shown amounts."""
    doc.text(title, size=12, bold=True, gap=2)
    if not groups:
        doc.small("No lines in this bill.")
        return
    ordered = sorted(groups, key=lambda g: (-_exact(g), str(g["key"])))
    rows = [[g["key"], ", ".join(sorted(str(r["record_type"]) for r in g["record_types"])), usd(_exact(g)),
             usd(g["net_unblended"])] for g in ordered]
    total = sum((_shown(_exact(g)) for g in ordered), Decimal(0))
    net = sum((_shown(g["net_unblended"]) for g in ordered), Decimal(0))
    rows.append(["Total", "", usd(total), usd(net)])
    doc.table([key_header, "Record types", "Unblended (USD)", "Net (USD)"], rows, widths=[0.44, 0.22, 0.17, 0.17],
              right=(2, 3), strong=(len(rows) - 1,))


def render_bill(bill: dict, *, warning: Optional[str] = None) -> bytes:
    """The PDF of one stored bill (``aws_bills.get_bill``): header, totals, lines by service and by billing entity, and
    the source note. ``warning``: a line printed in red under the title (a rendering that does not match its seal).
    Deterministic (module docstring)."""
    month, status = bill["month"], bill["status"]
    fetched = _utc(bill.get("fetched_at"))
    doc = Document(title=f"AWS bill {bill['label']} {month}", author=COMPANY,
                   footer=f"{COMPANY} - AWS bill - {bill['label']} - {month} - revision {bill['revision']}")
    doc.small(COMPANY)
    doc.heading(f"Monthly AWS bill - {month_name(month)}")
    if warning:
        doc.text(warning, size=10, bold=True, color=WARNING_COLOR)
    doc.pairs([
        ("Account", bill["label"]),
        ("AWS account ID", bill.get("account_id") or "not resolved"),
        ("Month", f"{month_name(month)} ({month})"),
        ("Status", f"{_status_text(bill)} (revision {bill['revision']})"),
        ("Data fetched", fetched),
        ("Final since", _utc(bill.get("final_at")) if status != "estimated" else None),
        ("Closed on", _utc(bill.get("closed_at"))),
        ("Currency", "USD"),
    ])
    doc.rule()
    invoice = bill.get("invoice")
    if invoice:
        _invoice_block(doc, invoice)
    doc.text("Totals (Cost Explorer estimate)" if invoice else "Totals", size=12, bold=True, gap=2)
    totals = [("Total (unblended)", "unblended_total"), ("Net (after discounts)", "net_unblended_total"),
              ("Tax", "tax_total"), ("Credits", "credit_total"), ("Refunds", "refund_total"),
              ("AWS Marketplace", "marketplace_total")]
    doc.table(["Item", "USD"], [[label, usd(bill.get(f"{k}_exact", bill[k]))] for label, k in totals],
              widths=[0.7, 0.3], right=(1,), strong=(0,))
    _groups(doc, "By service", bill.get("by_service") or [], "Service")
    _groups(doc, "By billing entity", bill.get("by_billing_entity") or [], "Billing entity")
    doc.rule()
    stored_on = fetched[:10] if fetched else "an unknown date"
    doc.small(f"Generated from AWS Cost Explorer data stored on {stored_on}; a final month matches the AWS bill; "
              "estimated months may change.")
    doc.small("Amounts in USD, rounded to cents. The Totals table rounds the stored totals; a table's total row adds "
              "the amounts shown above it. The total includes tax, credits and refunds as AWS reports them.")
    if invoice:
        doc.small("The official figure of this month is the reseller's invoice above, approved by an administrator; "
                  "the totals and lines are the Cost Explorer estimate kept for comparison.")
    created = _when(bill.get("closed_at")) or _when(bill.get("fetched_at")) or _EPOCH
    return doc.render(created=created)


def _status_text(bill: dict) -> str:
    if bill.get("invoice") and bill["status"] == "final":
        return INVOICE_FINAL_TEXT
    return STATUS_TEXT.get(bill["status"], bill["status"])


def _invoice_block(doc: Document, inv: dict) -> None:
    """AA-1277: the reseller invoice that is the month's official figure, with the estimate and the difference."""
    doc.text("Official figure: reseller invoice", size=12, bold=True, gap=2)
    est, delta = inv.get("estimate_usd"), inv.get("delta_usd")
    rows = [["Invoice number", str(inv["invoice_number"])], ["Invoice date", str(inv["invoice_date"])],
            ["Invoice amount (USD)", usd(inv["amount_usd"])],
            ["Cost Explorer estimate (USD)", usd(est) if est is not None else "none stored"],
            ["Difference: invoice minus estimate (USD)", usd(delta) if delta is not None else "-"]]
    doc.table(["Item", "Value"], rows, widths=[0.6, 0.4], right=(1,), strong=(2,))


def render_statement(st: dict) -> bytes:
    """The PDF of a monthly cost statement (``cost_statement.statement``): its rows with basis and status, the totals
    per basis and the grand total, what was left out and why, and the rule that nothing is counted twice."""
    month = st["month"]
    labels = st["basis_labels"]
    doc = Document(title=f"Cost statement {month}", author=COMPANY,
                   footer=f"{COMPANY} - monthly cost statement - {month}")
    doc.small(COMPANY)
    doc.heading(f"Monthly cost statement - {month_name(month)}")
    doc.pairs([("Month", f"{month_name(month)} ({month})"), ("Generated", _utc(st["generated_at"])),
               ("Currency", "USD")])
    doc.rule()
    rows = []
    for r in st["rows"]:
        name = f"{r['name']} ({r['account_id']})" if r.get("account_id") else r["name"]
        calls = calls_text(r["calls"]) if r.get("calls") is not None else ""
        rows.append([name, r["basis_label"], calls, usd(r["amount_usd"])])
    strong_from = len(rows)
    for b, label in labels.items():
        rows.append([f"Total - {label}", "", "", usd(st["totals"]["by_basis"][b])])
    rows.append(["Grand total", "", "", usd(st["totals"]["grand_total"])])
    doc.table(["Item", "Basis", "Usage", "Amount (USD)"], rows, widths=[0.42, 0.28, 0.13, 0.17], right=(2, 3),
              strong=tuple(range(strong_from, len(rows))))
    _statement_notes(doc, st)
    return doc.render(created=_when(st["generated_at"]) or _EPOCH)


def _statement_notes(doc: Document, st: dict) -> None:
    if st.get("missing_accounts"):
        doc.text("AWS accounts without a stored bill (not in the totals)", size=11, bold=True, gap=2)
        for m in st["missing_accounts"]:
            why = "no Cost Explorer reader yet" if m["reason"] == "not_configured" else "no bill stored for this month"
            doc.small(f"{m['label']}{' (' + m['account_id'] + ')' if m.get('account_id') else ''}: {why}.")
    if st.get("left_out"):
        doc.text("Left out (already counted elsewhere, not stored, or free)", size=11, bold=True, gap=2)
        doc.table(["Item", "Why", "Amount (USD)"], [[x["name"], x["reason"], usd(x["amount_usd"])]
                                                    for x in st["left_out"]], widths=[0.35, 0.48, 0.17], right=(2,))
    doc.text("Not on this statement", size=11, bold=True, gap=2)
    for x in st.get("not_included") or []:
        doc.small(f"{x['name']}: {x['reason']}")
    for e in st.get("errors") or []:
        doc.text(e["message"], size=8.5, color=WARNING_COLOR, gap=2)
    doc.rule()
    doc.small(st["rule"])
    doc.small("AWS rows: Cost Explorer data as stored; a final or closed month matches the AWS bill, an estimated "
              "month may change; a row marked (invoice) is the amount of the reseller's invoice, approved as that "
              "month's official figure. Ledger rows are estimates from the system's own records of each call.")


# ── the seal of a closed month ────────────────────────────────────────────────────────────────────────────────────

async def _seals(pool: Any, bill_id: int) -> Optional[list[dict]]:
    """Every seal of a bill, oldest first; None before CIS 503."""
    try:
        return [dict(r) for r in await pool.fetch(_SEALS_SQL, bill_id)]
    except asyncpg.exceptions.UndefinedTableError:
        return None


def _info(state: str, rendered: str, seal: Optional[dict] = None) -> dict:
    return {"state": state, "renderer": RENDERER, "rendered_sha256": rendered,
            "sha256": seal["sha256"] if seal else None,
            "match": (seal["sha256"] == rendered) if seal else None,
            "generated_at": seal["generated_at"].isoformat() if seal else None,
            "generated_by": seal["generated_by"] if seal else None}


def mismatch_warning(info: dict) -> str:
    when = (info.get("generated_at") or "")[:10] or "an earlier date"
    return (f"WARNING: this rendering does not match the copy sealed on {when} (SHA-256 {info['sha256']}). The sealed "
            "copy is the record; ask an administrator to check the bill.")


async def document(pool: Any, bill: dict, *, seal_as: Optional[str] = None) -> tuple[dict, bytes, dict]:
    """The bill as printed, its PDF and its seal state (module docstring). A closed bill prints the label and account
    ID frozen by its first seal; with ``seal_as`` (an administrator's actor id) a closed bill with no seal for
    ``RENDERER`` is sealed now, unless its account ID is unresolved."""
    if bill["status"] != "closed":
        pdf = render_bill(bill)
        return bill, pdf, _info("not_closed", sha256(pdf))
    seals = await _seals(pool, bill["bill_id"])
    if seals is None:
        pdf = render_bill(bill)
        return bill, pdf, _info("unavailable", sha256(pdf))
    if seals:
        bill = {**bill, "label": seals[0]["account_label"], "account_id": seals[0]["account_id"]}
    pdf = render_bill(bill)
    digest = sha256(pdf)
    current = next((s for s in seals if s["renderer"] == RENDERER), None)
    if current is None and not ACCOUNT_ID.match(str(bill.get("account_id") or "")):
        return bill, pdf, _info("unresolved", digest)
    if current is None and not seal_as:
        return bill, pdf, _info("unsealed", digest)
    state = "match"
    if current is None:
        status = await pool.execute(_SEAL_SQL, bill["bill_id"], RENDERER, digest, len(pdf), bill["label"][:100],
                                    bill["account_id"], seal_as[:64])
        current = next((s for s in await _seals(pool, bill["bill_id"]) or [] if s["renderer"] == RENDERER), None)
        state = "sealed" if str(status).endswith(" 1") else "match"
        if current is None:
            return bill, pdf, _info("unavailable", digest)
    info = _info(state, digest, current)
    if not info["match"]:
        info["state"] = "mismatch"
        logger.error("aws_bill_pdf_seal_mismatch", bill_id=bill["bill_id"], renderer=RENDERER,
                     sealed=current["sha256"], rendered=digest)
    return bill, pdf, info
