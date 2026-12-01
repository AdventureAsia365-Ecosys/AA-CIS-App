"""AA-1277 (S301, CIS 514) — a reseller invoice recorded as a month's official AWS bill for one account (AI & spend ›
Spend › Monthly bills, the bill drawer's Invoice panel; routes in api/routers/admin_aws_bill_invoices.py).

    def parse_proposal(account_key, month, body, today) -> dict     validate a proposal (pure; InvoiceRefused 422)
    async def list_invoices(pool, account_key, month) -> dict       every invoice of the month (no PDF bytes)
    async def propose(pool, account_key, month, body, actor) -> dict
    async def decide(pool, account_key, month, invoice_id, actor, approve, note) -> dict
    async def invoice_pdf(pool, account_key, month, invoice_id) -> dict   {filename, content_base64, sha256, ...}

Maker-checker, the rule of Platform › Settings and Compliance exceptions: an administrator records the invoice
(``proposed``); a second administrator approves or rejects it. While ``cis.settings.two_person_approval`` is off (tech
lead S287 Q13) the proposer may approve their own proposal, recorded as ``self_approved``; the proposer's own reject is
a withdrawal (``withdrawn``). One open proposal per account and month.

Approval, in one transaction with the bill's latest revision locked: no bill -> revision 1 with the invoice as its
figure (status final, no Cost Explorer lines); an estimated or final bill -> final, ``source = 'invoice'``, linked to
the invoice (an invoice it linked before becomes ``superseded``); a closed bill -> revision n+1, the closed revision's
Cost Explorer totals and lines copied, final and linked (a correction of a closed month is a new revision, AA-1197).
The bill keeps its Cost Explorer totals as the estimate; the invoice's ``estimate_usd`` records the estimate the
approver saw. Every write leaves one acp_shared.audit_log row in its transaction.

The PDF is stored in the row (bytea; CIS 514 proves its SHA-256). Upload and download are base64 in JSON: the REST API
Gateway in front of the API is not binary safe (AA-741).

InvoiceRefused(status, detail, code) -> the HTTP answer (404 unknown, 409 conflict, 422 invalid).
"""
from __future__ import annotations

import base64
import hashlib
import re
from datetime import date, datetime, timezone
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, Optional

import asyncpg
import structlog

from shared.aws_client import cost_explorer as ce

logger = structlog.get_logger()

__all__ = ["AUDIT_APPROVED", "AUDIT_PROPOSED", "InvoiceRefused", "MAX_PDF_BYTES", "decide", "invoice_pdf",
           "list_invoices", "open_proposal", "parse_proposal", "propose", "safe_filename"]

# technical-constant: the CIS 514 CHECK; its base64 (about 6.7 MB) fits the 10 MB payload of the REST API Gateway
MAX_PDF_BYTES = 5 * 1024 * 1024
AMOUNT_MAX = Decimal("1000000")   # technical-constant: the CIS 514 CHECK (a month's bill of one account, USD)
NUMBER_MAX, NOTE_MAX, DECISION_NOTE_RANGE = 64, 500, (3, 1000)   # technical-constant: the CIS 514 CHECKs
PDF_MAGIC = b"%PDF-"
CENT = Decimal("0.01")
AUDIT_PROPOSED = "aws_bill.invoice_proposed"
AUDIT_APPROVED = "aws_bill.invoice_approved"
AUDIT_REVISION = "aws_bill.revision"
AUDIT_RESOURCE = "aws_bill_invoice"
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_FILENAME_BAD = re.compile(r"[^A-Za-z0-9._ ()-]")


class InvoiceRefused(Exception):
    def __init__(self, status: int, detail: str, code: str = "refused") -> None:
        super().__init__(status, detail, code)
        self.status, self.detail, self.code = status, detail, code

    def __str__(self) -> str:
        return self.detail


# ── validation (pure) ─────────────────────────────────────────────────────────────────────────────────────────────

def _text(value: Any, name: str, hi: int, *, lo: int = 1, required: bool = True) -> Optional[str]:
    text = value.strip() if isinstance(value, str) else ""
    if not text:
        if required:
            raise InvoiceRefused(422, f"{name} is required", f"{name}_required")
        return None
    if not lo <= len(text) <= hi or _CONTROL.search(text):
        raise InvoiceRefused(422, f"{name} must be {lo} to {hi} printable characters", f"{name}_invalid")
    return text


def _amount(value: Any) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise InvoiceRefused(422, "amount_usd must be a number", "amount_invalid")
    try:
        amount = Decimal(str(value).strip())
    except InvalidOperation:
        raise InvoiceRefused(422, "amount_usd must be a number", "amount_invalid") from None
    if not amount.is_finite() or amount != amount.quantize(CENT):
        raise InvoiceRefused(422, "amount_usd must be USD with at most two decimals", "amount_invalid")
    if not Decimal(0) <= amount <= AMOUNT_MAX:
        raise InvoiceRefused(422, f"amount_usd must be between 0 and {AMOUNT_MAX:,} USD", "amount_range")
    return amount.quantize(CENT)


def _invoice_date(value: Any, month: date, today: date) -> date:
    try:
        day = date.fromisoformat(str(value)) if isinstance(value, str) and len(value) == 10 else None
    except ValueError:
        day = None
    if day is None:
        raise InvoiceRefused(422, "invoice_date must be a date (YYYY-MM-DD)", "invoice_date_invalid")
    if day < month or day > today:
        raise InvoiceRefused(422, "The invoice date must be in or after the billed month and not in the future",
                             "invoice_date_range")
    return day


def _pdf(value: Any) -> bytes:
    if not isinstance(value, str) or not value:
        raise InvoiceRefused(422, "The invoice PDF is required", "pdf_required")
    if len(value) > (MAX_PDF_BYTES * 4) // 3 + 8:
        raise InvoiceRefused(413, "The invoice PDF is larger than 5 MB", "pdf_too_large")
    try:
        data = base64.b64decode(value, validate=True)
    except ValueError:   # binascii.Error is a ValueError
        raise InvoiceRefused(422, "The invoice PDF could not be read (invalid encoding)", "pdf_encoding") from None
    if len(data) > MAX_PDF_BYTES:
        raise InvoiceRefused(413, "The invoice PDF is larger than 5 MB", "pdf_too_large")
    if not data.startswith(PDF_MAGIC):
        raise InvoiceRefused(415, "The file is not a PDF", "pdf_type")
    return data


def safe_filename(value: Any) -> str:
    """The stored file name: the last path part, characters outside [A-Za-z0-9._ ()-] as '_', at most 200, '.pdf'."""
    name = str(value or "").replace("\\", "/").rsplit("/", 1)[-1].strip()
    name = _FILENAME_BAD.sub("_", name)[:200].strip(" .") or "invoice"
    return name if name.lower().endswith(".pdf") else f"{name[:196]}.pdf"


def parse_proposal(account_key: str, month: date, body: dict, today: date) -> dict:
    """A proposal's stored values, or InvoiceRefused. Only a past month of a known account."""
    if account_key not in ce.BILL_ACCOUNTS:
        raise InvoiceRefused(404, "Unknown account", "unknown_account")
    if month >= today.replace(day=1):
        raise InvoiceRefused(422, "An invoice is recorded for a past month only", "month_not_past")
    pdf = _pdf(body.get("pdf_base64"))
    return {"invoice_number": _text(body.get("invoice_number"), "invoice_number", NUMBER_MAX),
            "invoice_date": _invoice_date(body.get("invoice_date"), month, today),
            "amount_usd": _amount(body.get("amount_usd")), "pdf": pdf, "pdf_sha256": hashlib.sha256(pdf).hexdigest(),
            "pdf_filename": safe_filename(body.get("pdf_filename")),
            "note": _text(body.get("note"), "note", NOTE_MAX, required=False)}


# ── reads ─────────────────────────────────────────────────────────────────────────────────────────────────────────

_COLS = ("invoice_id, account_key, month, invoice_number, invoice_date, amount_usd, currency, pdf_sha256, "
         "octet_length(pdf) AS byte_size, pdf_filename, note, estimate_usd, status, proposed_by, proposed_at, "
         "decided_by, decided_at, decision_note, self_approved, superseded_at")
_LIST_SQL = (f"SELECT {_COLS} FROM shared.aws_bill_invoice WHERE account_key = $1 AND month = $2 "
             "ORDER BY invoice_id DESC")
_ONE_SQL = f"SELECT {_COLS} FROM shared.aws_bill_invoice WHERE invoice_id = $1 AND account_key = $2 AND month = $3"
_OPEN_SQL = ("SELECT invoice_id FROM shared.aws_bill_invoice WHERE account_key = $1 AND month = $2 "
             "AND status = 'proposed' LIMIT 1")
_LATEST_BILL_SQL = """
    SELECT bill_id, revision, status, source, invoice_id, unblended_total
      FROM shared.aws_bill_month
     WHERE account_key = $1 AND month = $2
     ORDER BY revision DESC
     LIMIT 1
"""


def _cents(v: Any) -> Optional[float]:
    return None if v is None else float(Decimal(v).quantize(CENT, rounding=ROUND_HALF_UP))


def _out(r: Any, current_id: Optional[int] = None) -> dict:
    row = dict(r)
    out = {k: (v.isoformat() if isinstance(v, (date, datetime)) else v) for k, v in row.items()}
    out["month"] = row["month"].strftime("%Y-%m")
    out["amount_usd"] = _cents(row["amount_usd"])
    out["estimate_usd"] = _cents(row["estimate_usd"])
    out["delta_usd"] = (None if row["estimate_usd"] is None
                        else _cents(Decimal(row["amount_usd"]) - Decimal(row["estimate_usd"])))
    out["current"] = current_id is not None and row["invoice_id"] == current_id
    return out


def _unavailable(e: Exception) -> InvoiceRefused:
    logger.warning("aws_bill_invoice_unavailable", error=repr(e)[:200])
    return InvoiceRefused(503, "The invoice records are not set up yet (database migration pending)", "not_migrated")


async def list_invoices(pool: Any, account_key: str, month: date, viewer: Optional[str] = None) -> dict:
    """Every invoice of the account and month, newest first (no PDF bytes), which one the latest bill revision links
    (``current``), which ones ``viewer`` (``admin:<staff id>``) proposed (``mine``: their reject is a withdrawal, their
    approval a self-approval), the Cost Explorer estimate of that revision, and whether two-person approval is on."""
    try:
        async with pool.acquire() as conn:
            bill = await conn.fetchrow(_LATEST_BILL_SQL, account_key, month)
            current = bill["invoice_id"] if bill else None
            rows = [{**_out(r, current), "mine": viewer is not None and r["proposed_by"] == viewer}
                    for r in await conn.fetch(_LIST_SQL, account_key, month)]
            two_person = await _two_person(conn)
    except (asyncpg.exceptions.UndefinedTableError, asyncpg.exceptions.UndefinedColumnError) as e:
        raise _unavailable(e) from e
    return {"account_key": account_key, "month": month.strftime("%Y-%m"), "invoices": rows,
            "estimate_usd": _cents(bill["unblended_total"]) if bill else None,
            "bill_status": bill["status"] if bill else None, "two_person_approval": two_person}


async def open_proposal(conn: Any, account_key: str, month: date) -> Optional[int]:
    """The open proposal of the month, if any (a month is not closed while one is open)."""
    return await conn.fetchval(_OPEN_SQL, account_key, month)


async def invoice_pdf(pool: Any, account_key: str, month: date, invoice_id: int) -> dict:
    """The stored PDF as base64 with its stored SHA-256 and whether today's bytes still hash to it."""
    try:
        row = await pool.fetchrow(
            "SELECT pdf, pdf_sha256, pdf_filename, invoice_number FROM shared.aws_bill_invoice "
            "WHERE invoice_id = $1 AND account_key = $2 AND month = $3", invoice_id, account_key, month)
    except (asyncpg.exceptions.UndefinedTableError, asyncpg.exceptions.UndefinedColumnError) as e:
        raise _unavailable(e) from e
    if row is None:
        raise InvoiceRefused(404, f"No invoice #{invoice_id} for this account and month", "unknown_invoice")
    data = bytes(row["pdf"])
    return {"invoice_id": invoice_id, "filename": row["pdf_filename"], "content_type": "application/pdf",
            "byte_size": len(data), "sha256": row["pdf_sha256"],
            "match": hashlib.sha256(data).hexdigest() == row["pdf_sha256"],
            "content_base64": base64.b64encode(data).decode("ascii")}


# ── writes ────────────────────────────────────────────────────────────────────────────────────────────────────────

async def _audit(conn: Any, actor: str, action: str, resource_id: str, details: dict) -> None:
    from services.acp_shared.audit_log import write_audit_log   # noqa: PLC0415 - the one audit writer

    await write_audit_log(conn, tenant_id=None, actor=actor[:64], action=action, resource_type=AUDIT_RESOURCE,
                          resource_id=resource_id, details=details)


async def _two_person(conn: Any) -> bool:
    from api.services.settings_registry import two_person_on   # noqa: PLC0415 - one rule with Platform › Settings

    return await two_person_on(conn)


def _key(account_key: str, month: date) -> str:
    return f"{account_key}/{month:%Y-%m}"


async def propose(pool: Any, account_key: str, month: date, body: dict, actor: str,
                  now: Optional[datetime] = None) -> dict:
    """Record a proposal (status proposed) with its audit row. 409 when the month has an open proposal already."""
    today = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).date()
    p = parse_proposal(account_key, month, body, today)
    try:
        async with pool.acquire() as conn:
            async with conn.transaction():
                open_id = await open_proposal(conn, account_key, month)
                if open_id:
                    raise InvoiceRefused(409, f"An open invoice proposal for this month exists already (#{open_id})",
                                         "open_proposal")
                row = await conn.fetchrow(
                    "INSERT INTO shared.aws_bill_invoice (account_key, month, invoice_number, invoice_date, "
                    "amount_usd, pdf, pdf_sha256, pdf_filename, note, proposed_by) "
                    f"VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10) RETURNING {_COLS}",
                    account_key, month, p["invoice_number"], p["invoice_date"], p["amount_usd"], p["pdf"],
                    p["pdf_sha256"], p["pdf_filename"], p["note"], actor[:64])
                await _audit(conn, actor, AUDIT_PROPOSED, str(row["invoice_id"]), {
                    "account_key": account_key, "month": month.strftime("%Y-%m"),
                    "invoice_number": p["invoice_number"], "invoice_date": p["invoice_date"].isoformat(),
                    "amount_usd": str(p["amount_usd"]), "pdf_sha256": p["pdf_sha256"], "byte_size": len(p["pdf"])})
    except asyncpg.exceptions.UniqueViolationError:
        raise InvoiceRefused(409, "An open invoice proposal for this month exists already", "open_proposal") from None
    except (asyncpg.exceptions.UndefinedTableError, asyncpg.exceptions.UndefinedColumnError) as e:
        raise _unavailable(e) from e
    logger.info("aws_bill_invoice_proposed", account_key=account_key, month=month.isoformat(),
                invoice_id=row["invoice_id"])
    return _out(row)


async def _load(conn: Any, account_key: str, month: date, invoice_id: int) -> dict:
    row = await conn.fetchrow(_ONE_SQL + " FOR UPDATE", invoice_id, account_key, month)
    if row is None:
        raise InvoiceRefused(404, f"No invoice #{invoice_id} for this account and month", "unknown_invoice")
    if row["status"] != "proposed":
        raise InvoiceRefused(409, f"Invoice #{invoice_id} is {row['status']}, not open", "already_decided")
    return dict(row)


async def decide(pool: Any, account_key: str, month: date, invoice_id: int, actor: str, approve: bool,
                 note: Any = None) -> dict:
    """Approve (the invoice becomes the month's figure) or reject an open proposal; the proposer's own reject is a
    withdrawal. Maker-checker per two-person approval (module docstring)."""
    try:
        async with pool.acquire() as conn:
            async with conn.transaction():
                inv = await _load(conn, account_key, month, invoice_id)
                own = actor == inv["proposed_by"]
                if approve:
                    self_approved = False
                    if own:
                        if await _two_person(conn):
                            raise InvoiceRefused(409, "A second person must approve this invoice (two-person "
                                                 "approval is on)", "second_person_required")
                        self_approved = True
                    note = _text(note, "note", DECISION_NOTE_RANGE[1], lo=DECISION_NOTE_RANGE[0], required=False)
                    result = await _approve(conn, inv, actor, self_approved, note)
                else:
                    note = _text(note, "note", DECISION_NOTE_RANGE[1], lo=DECISION_NOTE_RANGE[0], required=not own)
                    result = await _reject(conn, inv, actor, "withdrawn" if own else "rejected", note)
    except (asyncpg.exceptions.UndefinedTableError, asyncpg.exceptions.UndefinedColumnError) as e:
        raise _unavailable(e) from e
    logger.info("aws_bill_invoice_decided", account_key=account_key, month=month.isoformat(), invoice_id=invoice_id,
                status=result["status"])
    return result


async def _reject(conn: Any, inv: dict, actor: str, status: str, note: Optional[str]) -> dict:
    row = await conn.fetchrow(
        "UPDATE shared.aws_bill_invoice SET status = $2, decided_by = $3, decided_at = now(), decision_note = $4 "
        f"WHERE invoice_id = $1 RETURNING {_COLS}", inv["invoice_id"], status, actor[:64], note)
    await _audit(conn, actor, f"aws_bill.invoice_{status}", str(inv["invoice_id"]), {
        "account_key": inv["account_key"], "month": inv["month"].strftime("%Y-%m"), "before": "proposed",
        "after": status, "note": note})
    return _out(row)


_LOCK_BILL_SQL = _LATEST_BILL_SQL.replace("LIMIT 1", "LIMIT 1 FOR UPDATE")
_TOTALS = ("unblended_total, net_unblended_total, tax_total, credit_total, refund_total, marketplace_total, "
           "estimated, fetched_at")


async def _approve(conn: Any, inv: dict, actor: str, self_approved: bool, note: Optional[str]) -> dict:
    """The approval writes (module docstring): the invoice, then the bill it becomes the figure of, then the audit."""
    account_key, month, invoice_id = inv["account_key"], inv["month"], inv["invoice_id"]
    bill = await conn.fetchrow(_LOCK_BILL_SQL, account_key, month)
    estimate = Decimal(bill["unblended_total"]) if bill else None
    row = await conn.fetchrow(
        "UPDATE shared.aws_bill_invoice SET status = 'approved', decided_by = $2, decided_at = now(), "
        f"decision_note = $3, self_approved = $4, estimate_usd = $5 WHERE invoice_id = $1 RETURNING {_COLS}",
        invoice_id, actor[:64], note, self_approved, estimate)
    supersedes = None
    if bill is None:
        revision = 1
        await conn.execute(
            "INSERT INTO shared.aws_bill_month (account_key, month, revision, status, source, invoice_id, estimated, "
            "final_at) VALUES ($1, $2, 1, 'final', 'invoice', $3, false, now())", account_key, month, invoice_id)
    elif bill["status"] == "closed":
        revision = bill["revision"] + 1
        new_id = await conn.fetchval(
            f"INSERT INTO shared.aws_bill_month (account_key, month, revision, status, source, invoice_id, final_at, "
            f"{_TOTALS}) SELECT account_key, month, $2, 'final', 'invoice', $3, now(), {_TOTALS} "
            "FROM shared.aws_bill_month WHERE bill_id = $1 RETURNING bill_id", bill["bill_id"], revision, invoice_id)
        await conn.execute(
            "INSERT INTO shared.aws_bill_line (bill_id, dimension, service, billing_entity, record_type, unblended, "
            "net_unblended, estimated) SELECT $2, dimension, service, billing_entity, record_type, unblended, "
            "net_unblended, estimated FROM shared.aws_bill_line WHERE bill_id = $1", bill["bill_id"], new_id)
        await _audit(conn, actor, AUDIT_REVISION, f"{_key(account_key, month)}/r{revision}", {
            "account_key": account_key, "month": month.strftime("%Y-%m"), "revision": revision,
            "replaces_revision": bill["revision"], "status": "final", "source": "invoice", "invoice_id": invoice_id})
    else:
        revision = bill["revision"]
        supersedes = bill["invoice_id"]
        if supersedes is not None:
            await conn.execute("UPDATE shared.aws_bill_invoice SET status = 'superseded', superseded_at = now() "
                               "WHERE invoice_id = $1", supersedes)
        done = await conn.execute(
            "UPDATE shared.aws_bill_month SET status = 'final', source = 'invoice', invoice_id = $2, "
            "final_at = coalesce(final_at, now()) WHERE bill_id = $1 AND status = $3",
            bill["bill_id"], invoice_id, bill["status"])
        if not str(done).endswith(" 1"):   # cannot happen under FOR UPDATE; never approve without the link
            raise InvoiceRefused(409, "The bill changed meanwhile; try again", "bill_changed")
    amount = Decimal(inv["amount_usd"])
    await _audit(conn, actor, AUDIT_APPROVED, str(invoice_id), {
        "account_key": account_key, "month": month.strftime("%Y-%m"), "revision": revision,
        "invoice_number": inv["invoice_number"], "amount_usd": str(amount),
        "estimate_usd": None if estimate is None else str(estimate),
        "delta_usd": None if estimate is None else str(amount - estimate), "self_approved": self_approved,
        "supersedes": supersedes, "note": note})
    out = _out(row, invoice_id)
    out["revision"] = revision
    return out
