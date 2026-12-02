"""AA-1197 slice 1 (CIS 502) — the monthly AWS bill of each ecosystem account: refresh from Cost Explorer, read, CSV,
close.

    def refresh_enabled() -> bool / close_day() -> int / bill_accounts() -> tuple[str, ...]
    def status_for(month, ce_estimated, today, close_day) -> "estimated" | "final"
    async def refresh(pool, today, *, months=None, correction=False) -> dict
    async def list_bills(pool) -> dict
    async def get_bill(pool, account_key, month, revision=None) -> dict
    def bill_csv(bill) -> str
    async def close_month(pool, account_key, month, actor) -> dict

Tables: shared.aws_bill_month (one row per account, month and revision) and shared.aws_bill_line (its lines by service
x record type and by billing entity x record type), CIS 502. A closed month is frozen by the table's guard; a correction
is a new revision. The Cost Explorer reads are shared/aws_client/cost_explorer.fetch_month_bills (DM-10.4: the one CE
module). The job is services/jobs/aws_bill_refresh_job.py; the routes api/routers/admin_aws_bills.py.

Status rule: after a fetch a month is ``final`` when today (UTC) is on or after the close day of the next month
(``cis.spend.aws_bill_close_day``) AND Cost Explorer no longer marks it Estimated, else ``estimated``; ``closed`` is
set only by :func:`close_month` (an administrator). A refresh writes: no row -> revision 1; latest ``estimated`` ->
totals updated, lines replaced; ``final`` / ``closed`` -> nothing, unless ``correction`` (``final``: updated in place;
``closed``: a new revision).
"""
from __future__ import annotations

import asyncio
import csv
import io
import json
import re
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Iterable, Optional

import asyncpg
import structlog

from api.services.aws_bill_settings import ACCOUNTS, ALL, CLOSE_DAY, REFRESH_ENABLED, WEAK_DROP_SHARE
from shared.aws_client import cost_explorer as ce

logger = structlog.get_logger()

__all__ = ["ALL", "AUDIT_ACTION", "AUDIT_CORRECTION_QUEUED", "AUDIT_REVISION", "BillStateConflict", "BillsUnavailable",
           "SYSTEM_ACTOR", "WEAK_ANSWER_DROP_SHARE", "audit_correction_queued", "backfill_months", "bill_accounts",
           "bill_csv", "close_day", "close_month", "csv_text", "get_bill", "list_bills", "months_to_refresh",
           "invoice_view", "parse_month", "refresh", "refresh_enabled", "status_for", "usage_of", "weak_answer",
           "weak_drop_share"]

AUDIT_ACTION = "aws_bill.close"
AUDIT_CORRECTION_QUEUED = "aws_bill.correction_queued"
AUDIT_REVISION = "aws_bill.revision"
SYSTEM_ACTOR = "job:aws_bill_refresh"
ACCOUNT_LABELS = {
    "infra": "Main infrastructure",
    "llm_fallback": "LLM fallback",
    "llm_serving": "LLM serving",
    "management": "Organization management",
}
CENT = Decimal("0.01")
_MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
# Above this difference between the sums of the two groupings the run says so (both cover the same spend).
GROUPINGS_GAP_WARN = Decimal("0.01")  # technical-constant: one cent, the rounding of a bill
# Weak-answer guard (S299, the organization move of 02/12/2026): after an account joins another organization its
# Cost Explorer can no longer read the months before the move (they come back empty, zero or pro forma), so a refresh
# never replaces a stored non-zero bill with a weaker answer: no groups, a zero total, or gross usage (the Usage record
# types, so a late credit or refund does not trip it) that fell by more than the share of the setting
# cis.spend.aws_bill_weak_answer_drop_share (CIS 502; this constant is only its fallback). Only an admin correction
# revises such a month.
WEAK_ANSWER_DROP_SHARE = Decimal("0.5")  # technical-constant: compiled fallback of the setting above
STORED_FLOOR = Decimal("0.01")  # technical-constant: one cent, below it a stored bill counts as empty
TOTAL_FIELDS = ("unblended_total", "net_unblended_total", "tax_total", "credit_total", "refund_total",
                "marketplace_total")

# The seeded defaults, used only while the registry cannot serve a key: the same values as CIS 502.
_FALLBACK: dict[str, Any] = {REFRESH_ENABLED: True, CLOSE_DAY: 5,
                             ACCOUNTS: ["infra", "llm_fallback", "llm_serving", "management"],
                             WEAK_DROP_SHARE: WEAK_ANSWER_DROP_SHARE}


class BillsUnavailable(Exception):
    """The bill tables are missing (CIS 502 not applied yet): the routes answer 503."""


class BillStateConflict(Exception):
    """The bill is not in the state the action needs (close: final); the route answers 409."""

    def __init__(self, status: str):
        super().__init__(status)
        self.status = status


# ── settings ──────────────────────────────────────────────────────────────────────────────────────────────────────

def _setting(key: str) -> Any:
    try:
        from shared import settings
        return settings.get(key)
    except Exception:  # noqa: BLE001 — a settings problem never stops the sampler tick or the page
        return _FALLBACK[key]


def refresh_enabled() -> bool:
    v = _setting(REFRESH_ENABLED)
    return v if isinstance(v, bool) else bool(_FALLBACK[REFRESH_ENABLED])


def close_day() -> int:
    v = _setting(CLOSE_DAY)
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not 1 <= v <= 28:
        return int(_FALLBACK[CLOSE_DAY])
    return int(v)


def weak_drop_share() -> Decimal:
    """The usage fall (share of the stored usage, 0.1-0.9) beyond which a refresh keeps the stored bill."""
    v = _setting(WEAK_DROP_SHARE)
    if isinstance(v, bool) or not isinstance(v, (int, float, Decimal)) or not 0.1 <= float(v) <= 0.9:
        return WEAK_ANSWER_DROP_SHARE
    return Decimal(str(v))


def bill_accounts() -> tuple[str, ...]:
    """The accounts the job reads, in BILL_ACCOUNTS order; unknown entries dropped."""
    v = _setting(ACCOUNTS)
    if not isinstance(v, (list, tuple)):
        v = _FALLBACK[ACCOUNTS]
    chosen = {str(x) for x in v}
    return tuple(k for k in ce.BILL_ACCOUNTS if k in chosen)


# ── pure rules ────────────────────────────────────────────────────────────────────────────────────────────────────

def _next_month(d: date) -> date:
    return ce._next_month(d.replace(day=1))


def _prev_month(d: date) -> date:
    return (d.replace(day=1) - timedelta(days=1)).replace(day=1)


def parse_month(value: str) -> date:
    """'YYYY-MM' (exactly) -> the first day; ValueError otherwise."""
    if not _MONTH_RE.match(value or ""):
        raise ValueError(f"not a YYYY-MM month: {value!r}")
    return datetime.strptime(value, "%Y-%m").date()


def status_for(month: date, ce_estimated: bool, today: date, close_day_: int) -> str:
    """'final' when today is on or after the close day of the month after ``month`` and Cost Explorer no longer marks
    the month Estimated; 'estimated' otherwise (the current month always)."""
    final_from = _next_month(month).replace(day=close_day_)
    return "final" if (today >= final_from and not ce_estimated) else "estimated"


def months_to_refresh(today: date, latest_status: dict[date, str]) -> list[date]:
    """The daily run's months: the current month, and the previous month while its latest revision is neither final nor
    closed. ``latest_status``: {month: status of its latest revision} (absent = no bill yet)."""
    current = today.replace(day=1)
    previous = _prev_month(current)
    out = [current]
    if latest_status.get(previous) not in ("final", "closed"):
        out.insert(0, previous)
    return out


def plan_write(latest: Optional[dict], correction: bool) -> Optional[str]:
    """What a refresh does with a fetched month: 'insert' (revision 1), 'update' (the open revision), 'revise' (a new
    revision after a closed one) or None (leave it). AA-1277: a month whose latest revision is backed by a reseller
    invoice is never replaced by Cost Explorer, a correction included (only a newer approved invoice changes it)."""
    if latest is None:
        return "insert"
    if latest.get("source") == "invoice":
        return None
    status = latest["status"]
    if status == "estimated":
        return "update"
    if status == "final":
        return "update" if correction else None
    return "revise" if correction else None


def usage_of(lines: Iterable[dict]) -> Decimal:
    """Gross usage of a bill: the service lines of the usage record types (credits, refunds, tax left out)."""
    return sum((Decimal(r["unblended"]) for r in lines
                if r["dimension"] == "service" and r["record_type"] in ce.USAGE_RECORD_TYPES), Decimal(0))


def weak_answer(stored_total: Decimal, stored_usage: Decimal, lines: list[dict], new_total: Decimal,
                drop_share: Decimal = WEAK_ANSWER_DROP_SHARE) -> Optional[str]:
    """Why a fetched month must not replace a stored non-zero bill ('no_groups', 'zero_total', 'usage_drop'), or None
    when it may (also when nothing worth keeping is stored). ``drop_share``: weak_drop_share() (the setting)."""
    if abs(stored_total) < STORED_FLOOR and stored_usage < STORED_FLOOR:
        return None
    if not lines:
        return "no_groups"
    if abs(new_total) < STORED_FLOOR:
        return "zero_total"
    if stored_usage >= STORED_FLOOR and usage_of(lines) < stored_usage * (1 - drop_share):
        return "usage_drop"
    return None


def backfill_months(first: date, last: date) -> list[date]:
    """first..last inclusive, month by month (the backfill payload); ValueError when first is after last."""
    first, last = first.replace(day=1), last.replace(day=1)
    if first > last:
        raise ValueError("backfill from is after to")
    out = [first]
    while out[-1] < last:
        out.append(_next_month(out[-1]))
    return out


def _cents(v: Any) -> str:
    return str(Decimal(v).quantize(CENT, rounding=ROUND_HALF_UP))


def _plain(v: Any) -> str:
    """A stored numeric as plain text without trailing zeros (213.8718927776, 0, -4.5)."""
    d = Decimal(v)
    return format(d.normalize(), "f") if d != 0 else "0"


# ── storage ───────────────────────────────────────────────────────────────────────────────────────────────────────

_AUDIT_SQL = ("INSERT INTO acp_shared.audit_log (actor, action, resource_type, resource_id, details) "
              "VALUES ($1, $2, $3, $4, $5::jsonb)")
_LATEST_SQL = """
    SELECT DISTINCT ON (account_key, month) bill_id, account_key, month, revision, status, source, unblended_total,
           (SELECT coalesce(sum(l.unblended), 0) FROM shared.aws_bill_line l
             WHERE l.bill_id = b.bill_id AND l.dimension = 'service' AND l.record_type = ANY($3::text[])) AS usage_total
      FROM shared.aws_bill_month b
     WHERE account_key = $1 AND month = ANY($2::date[])
     ORDER BY account_key, month, revision DESC
"""
_USAGE_TYPES = sorted(ce.USAGE_RECORD_TYPES)
_INSERT_BILL_SQL = """
    INSERT INTO shared.aws_bill_month
        (account_key, month, revision, status, unblended_total, net_unblended_total, tax_total, credit_total,
         refund_total, marketplace_total, estimated, final_at)
    VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, CASE WHEN $4::text = 'estimated' THEN NULL ELSE now() END)
    RETURNING bill_id
"""
_UPDATE_BILL_SQL = """
    UPDATE shared.aws_bill_month
       SET status = $3, unblended_total = $4, net_unblended_total = $5, tax_total = $6, credit_total = $7,
           refund_total = $8, marketplace_total = $9, estimated = $10, fetched_at = now(),
           final_at = CASE WHEN $3::text = 'estimated' THEN NULL ELSE coalesce(final_at, now()) END
     WHERE bill_id = $1 AND status = $2
"""
_DELETE_LINES_SQL = "DELETE FROM shared.aws_bill_line WHERE bill_id = $1"
_INSERT_LINES_SQL = """
    INSERT INTO shared.aws_bill_line
        (bill_id, dimension, service, billing_entity, record_type, unblended, net_unblended, estimated)
    SELECT $1, d, s, b, r, u, n, e
      FROM unnest($2::text[], $3::text[], $4::text[], $5::text[], $6::numeric[], $7::numeric[], $8::boolean[])
           AS x (d, s, b, r, u, n, e)
"""


async def _write_lines(conn: Any, bill_id: int, lines: list[dict]) -> None:
    if not lines:
        return
    await conn.execute(
        _INSERT_LINES_SQL, bill_id, [r["dimension"] for r in lines], [r["service"] for r in lines],
        [r["billing_entity"] for r in lines], [r["record_type"] for r in lines], [r["unblended"] for r in lines],
        [r["net_unblended"] for r in lines], [bool(r["estimated"]) for r in lines])


def _total_args(totals: dict) -> list[Decimal]:
    return [totals[f] for f in TOTAL_FIELDS]


async def _store_month(pool: Any, account_key: str, bill: dict, today: date, close_day_: int,
                       correction: bool, actor: str = SYSTEM_ACTOR,
                       drop_share: Decimal = WEAK_ANSWER_DROP_SHARE) -> dict:
    """Write one fetched month per plan_write in one transaction. Returns {"month", "action", "status", ...}."""
    month = bill["month"]
    totals = ce.bill_totals(bill["lines"])
    status = status_for(month, bill["estimated"], today, close_day_)
    out: dict[str, Any] = {"month": month.isoformat(), "status": status, "estimated": bill["estimated"],
                           "lines": len(bill["lines"]), "unblended_total": _cents(totals["unblended_total"])}
    if totals["groupings_gap"] > GROUPINGS_GAP_WARN:
        logger.warning("aws_bill_groupings_disagree", account_key=account_key, month=month.isoformat(),
                       gap=str(totals["groupings_gap"]))
        out["groupings_gap"] = _plain(totals["groupings_gap"])
    async with pool.acquire() as conn:
        async with conn.transaction():
            rows = await conn.fetch(_LATEST_SQL, account_key, [month], _USAGE_TYPES)
            latest = dict(rows[0]) if rows else None
            action = plan_write(latest, correction)
            out["action"] = action or ("kept_invoice" if latest.get("source") == "invoice"
                                       else f"kept_{latest['status']}")
            if action is None:
                return out
            weak = None if (correction or latest is None) else weak_answer(
                Decimal(latest["unblended_total"]), Decimal(latest["usage_total"]), bill["lines"],
                totals["unblended_total"], drop_share)
            if weak:   # never replace a stored bill with a weaker answer (e.g. after an organization move)
                logger.warning("aws_bill_weaker_answer_kept_stored", account_key=account_key, month=month.isoformat(),
                               reason=weak)
                out.update(action="kept_stored", reason=weak, stored_unblended_total=_cents(latest["unblended_total"]))
                return out
            if action in ("insert", "revise"):
                revision = 1 if latest is None else latest["revision"] + 1
                bill_id = await conn.fetchval(_INSERT_BILL_SQL, account_key, month, revision, status,
                                              *_total_args(totals), bill["estimated"])
                out["revision"] = revision
                if action == "revise":   # a closed month gets a new current figure: audited with the bill
                    await conn.execute(_AUDIT_SQL, actor[:64], AUDIT_REVISION, "aws_bill_month",
                                       f"{account_key}/{month:%Y-%m}/r{revision}", json.dumps({
                                           "account_key": account_key, "month": month.strftime("%Y-%m"),
                                           "revision": revision, "replaces_revision": latest["revision"],
                                           "status": status, "unblended_total": _plain(totals["unblended_total"])}))
            else:
                bill_id = latest["bill_id"]
                done = await conn.execute(_UPDATE_BILL_SQL, bill_id, latest["status"], status, *_total_args(totals),
                                          bill["estimated"])
                if done.endswith(" 0"):   # changed under us (closed meanwhile): leave it
                    out["action"] = "kept_changed"
                    return out
                await conn.execute(_DELETE_LINES_SQL, bill_id)
                out["revision"] = latest["revision"]
            await _write_lines(conn, bill_id, bill["lines"])
    return out


async def _latest_statuses(pool: Any, account_key: str, months: list[date]) -> dict[date, str]:
    rows = await pool.fetch(_LATEST_SQL, account_key, months, _USAGE_TYPES)
    return {r["month"]: r["status"] for r in rows}


def _error_class(e: BaseException) -> str:
    """A short class for the job result: never the AWS error text (it names the role ARN and the account ID)."""
    return type(e).__name__


async def refresh(pool: Any, today: date, *, months: Optional[Iterable[date]] = None,
                  correction: bool = False, actor: str = SYSTEM_ACTOR) -> dict:
    """Fetch and store the open months of every account of ``cis.spend.aws_bill_accounts``. ``months`` (with
    ``correction``) re-fetches given months instead of the daily pair. Raises BillsUnavailable when CIS 502 is not
    applied, ce.CostExplorerUnavailable when every configured account failed. The summary has the request count and
    its estimate (0.01 USD each), per account the months written, and errors by account key and class only."""
    stats: dict[str, int] = {}
    accounts_out: dict[str, Any] = {}
    errors: dict[str, str] = {}
    not_configured: list[str] = []
    cday = close_day()
    share = weak_drop_share()
    wanted = sorted({m.replace(day=1) for m in months}) if months else None
    attempted = 0
    for account_key in bill_accounts():
        try:
            ce.bill_source(account_key)
        except ce.BillAccountNotConfigured:
            not_configured.append(account_key)
            continue
        try:
            if wanted is None:
                current = today.replace(day=1)
                latest = await _latest_statuses(pool, account_key, [_prev_month(current), current])
                todo = months_to_refresh(today, latest)
            else:
                latest = await _latest_statuses(pool, account_key, wanted)
                todo = [m for m in wanted if correction or latest.get(m) not in ("final", "closed")]
        except asyncpg.exceptions.UndefinedTableError as e:
            raise BillsUnavailable("the AWS bill tables are not migrated yet (CIS 502)") from e
        todo = [m for m in todo if m <= today.replace(day=1)]
        if not todo:
            accounts_out[account_key] = {"months": [], "note": "nothing open"}
            continue
        attempted += 1
        try:
            bills = await asyncio.to_thread(ce.fetch_month_bills, account_key, todo[0], todo[-1], today=today,
                                            stats=stats)
        except (ce.CostExplorerUnavailable, ValueError) as e:
            logger.warning("aws_bill_fetch_failed", account_key=account_key, error=str(e)[:300])
            errors[account_key] = _error_class(e)
            continue
        written = []
        for month in todo:
            bill = bills.get(month) or {"month": month, "estimated": month == today.replace(day=1), "lines": []}
            written.append(await _store_month(pool, account_key, bill, today, cday, correction, actor, share))
        accounts_out[account_key] = {"months": written}
    requests = int(stats.get("requests", 0))
    kept = [{"account_key": k, "month": m["month"], "reason": m["reason"],
             "stored_unblended_total": m["stored_unblended_total"], "fetched_unblended_total": m["unblended_total"]}
            for k, a in accounts_out.items() for m in a.get("months", []) if m.get("action") == "kept_stored"]
    summary = {"accounts": accounts_out, "not_configured": not_configured, "errors": errors, "kept_stored": kept,
               "weak_answer_drop_share": str(share),
               "close_day": cday, "ce_requests": requests,
               "est_cost_usd": round(requests * ce.CE_REQUEST_COST_USD, 2)}
    logger.info("aws_bill_refreshed", ce_requests=requests, errors=sorted(errors), not_configured=not_configured)
    if attempted and len(errors) == attempted:
        raise ce.CostExplorerUnavailable(f"every bill account failed: {sorted(errors.items())}")
    return summary


# ── reads ─────────────────────────────────────────────────────────────────────────────────────────────────────────

# AA-1277 (CIS 514): the linked reseller invoice (the official figure) and whether a proposal of the month is open.
_INVOICE_COLS = """, b.source, b.invoice_id, i.invoice_number, i.invoice_date, i.amount_usd AS invoice_amount_usd,
           i.estimate_usd AS invoice_estimate_usd,
           EXISTS (SELECT 1 FROM shared.aws_bill_invoice p WHERE p.account_key = b.account_key AND p.month = b.month
                    AND p.status = 'proposed') AS invoice_pending"""
_LIST_SQL = f"""
    SELECT b.bill_id, b.account_key, b.month, b.revision, b.status, b.unblended_total, b.net_unblended_total,
           b.tax_total, b.credit_total, b.refund_total, b.marketplace_total, b.estimated, b.fetched_at, b.final_at,
           b.closed_at, b.closed_by, count(*) OVER (PARTITION BY b.account_key, b.month) AS revisions{_INVOICE_COLS}
      FROM shared.aws_bill_month b
      LEFT JOIN shared.aws_bill_invoice i ON i.invoice_id = b.invoice_id
     ORDER BY b.account_key, b.month DESC, b.revision DESC
"""
_BILL_SQL = f"""
    SELECT b.bill_id, b.account_key, b.month, b.revision, b.status, b.unblended_total, b.net_unblended_total,
           b.tax_total, b.credit_total, b.refund_total, b.marketplace_total, b.estimated, b.fetched_at, b.final_at,
           b.closed_at, b.closed_by{_INVOICE_COLS}
      FROM shared.aws_bill_month b
      LEFT JOIN shared.aws_bill_invoice i ON i.invoice_id = b.invoice_id
     WHERE b.account_key = $1 AND b.month = $2 AND ($3::int IS NULL OR b.revision = $3)
     ORDER BY b.revision DESC
     LIMIT 1
"""
_LINES_SQL = """
    SELECT dimension, service, billing_entity, record_type, unblended, net_unblended, estimated
      FROM shared.aws_bill_line
     WHERE bill_id = $1
     ORDER BY dimension, coalesce(service, billing_entity) COLLATE "C", record_type COLLATE "C"
"""


def _iso(v: Optional[datetime]) -> Optional[str]:
    return v.isoformat() if v is not None else None


def account_meta(account_key: str) -> dict:
    try:
        account_id = ce.bill_account_id(account_key)
    except Exception as e:  # noqa: BLE001 — a label never fails the page
        logger.warning("aws_bill_account_id_unresolved", account_key=account_key, error=repr(e)[:200])
        account_id = None
    return {"account_key": account_key, "label": ACCOUNT_LABELS.get(account_key, account_key),
            "account_id": account_id, "configured": _configured(account_key)}


def _configured(account_key: str) -> bool:
    try:
        ce.bill_source(account_key)
        return True
    except ce.BillAccountNotConfigured:
        return False


def _bill_row(r: Any) -> dict:
    out = {"bill_id": r["bill_id"], "account_key": r["account_key"], "month": r["month"].strftime("%Y-%m"),
           "revision": r["revision"], "status": r["status"], "estimated": r["estimated"],
           "fetched_at": _iso(r["fetched_at"]), "final_at": _iso(r["final_at"]), "closed_at": _iso(r["closed_at"]),
           "closed_by": r["closed_by"]}
    for f in TOTAL_FIELDS:
        out[f] = float(Decimal(r[f]).quantize(CENT, rounding=ROUND_HALF_UP))
        out[f"{f}_exact"] = _plain(r[f])
    out.update(invoice_view(r))
    return out


def _money(v: Any) -> Optional[float]:
    return None if v is None else float(Decimal(v).quantize(CENT, rounding=ROUND_HALF_UP))


def invoice_view(r: Any) -> dict:
    """AA-1277: ``source``, ``invoice`` (the linked reseller invoice: number, date, amount, the Cost Explorer estimate
    the approver saw and the difference; None for a Cost Explorer bill), ``official_total`` (the invoice amount, else
    the Cost Explorer unblended total) and ``invoice_pending`` (an open proposal for the month) of a bill row."""
    invoice = None
    official = Decimal(r["unblended_total"])
    if r["invoice_id"] is not None:
        amount = Decimal(r["invoice_amount_usd"])
        estimate = r["invoice_estimate_usd"]
        invoice = {"invoice_id": r["invoice_id"], "invoice_number": r["invoice_number"],
                   "invoice_date": r["invoice_date"].isoformat(), "amount_usd": _money(amount),
                   "estimate_usd": _money(estimate),
                   "delta_usd": None if estimate is None else _money(amount - Decimal(estimate))}
        official = amount
    return {"source": r["source"], "invoice": invoice, "official_total": _money(official),
            "official_total_exact": _plain(official), "invoice_pending": bool(r["invoice_pending"])}


async def list_bills(pool: Any) -> dict:
    """Every account (configured or not, in BILL_ACCOUNTS order) with the latest revision of each stored month, newest
    month first, plus the refresh settings in force. Raises BillsUnavailable before CIS 502."""
    try:
        rows = await pool.fetch(_LIST_SQL)
    except asyncpg.exceptions.UndefinedTableError as e:
        raise BillsUnavailable("the AWS bill tables are not migrated yet (CIS 502)") from e
    by_account: dict[str, list[dict]] = {}
    seen: set[tuple[str, date]] = set()
    for r in rows:
        key = (r["account_key"], r["month"])
        if key in seen:
            continue
        seen.add(key)
        row = _bill_row(r)
        row["revisions"] = int(r["revisions"])
        by_account.setdefault(r["account_key"], []).append(row)
    read = set(bill_accounts())
    keys = list(ce.BILL_ACCOUNTS) + sorted(k for k in by_account if k not in ce.BILL_ACCOUNTS)
    accounts = []
    for k in keys:
        if k not in read and k not in by_account:
            continue
        accounts.append({**account_meta(k), "refreshed": k in read, "months": by_account.get(k, [])})
    return {"accounts": accounts,
            "settings": {"refresh_enabled": refresh_enabled(), "close_day": close_day(),
                         "accounts": list(bill_accounts())}}


def _group(lines: list[dict], dimension: str) -> list[dict]:
    """Lines of one dimension grouped by their key: [{"key", "unblended", "net_unblended", "record_types": [...]}],
    largest first."""
    groups: dict[str, dict] = {}
    for r in lines:
        if r["dimension"] != dimension:
            continue
        key = r["service"] if dimension == "service" else r["billing_entity"]
        g = groups.setdefault(key, {"key": key, "unblended": Decimal(0), "net_unblended": Decimal(0),
                                    "record_types": []})
        g["unblended"] += Decimal(r["unblended"])
        g["net_unblended"] += Decimal(r["net_unblended"])
        g["record_types"].append({"record_type": r["record_type"], "unblended": float(r["unblended"]),
                                  "net_unblended": float(r["net_unblended"]),
                                  "unblended_exact": _plain(r["unblended"]), "estimated": r["estimated"]})
    out = sorted(groups.values(), key=lambda g: -g["unblended"])
    for g in out:
        g["unblended_exact"] = _plain(g["unblended"])
        g["unblended"] = float(g["unblended"].quantize(CENT, rounding=ROUND_HALF_UP))
        g["net_unblended"] = float(Decimal(g["net_unblended"]).quantize(CENT, rounding=ROUND_HALF_UP))
    return out


async def get_bill(pool: Any, account_key: str, month: date, revision: Optional[int] = None) -> dict:
    """One bill (the latest revision unless ``revision``) with its lines (raw, by service, by billing entity). Raises
    LookupError when there is none, BillsUnavailable before CIS 502."""
    try:
        row = await pool.fetchrow(_BILL_SQL, account_key, month, revision)
        if row is None:
            raise LookupError(f"{account_key} {month:%Y-%m}")
        lines = [dict(r) for r in await pool.fetch(_LINES_SQL, row["bill_id"])]
    except asyncpg.exceptions.UndefinedTableError as e:
        raise BillsUnavailable("the AWS bill tables are not migrated yet (CIS 502)") from e
    bill = _bill_row(row)
    bill.update(account_meta(account_key))
    bill["lines"] = [{"dimension": r["dimension"], "service": r["service"], "billing_entity": r["billing_entity"],
                      "record_type": r["record_type"], "unblended": _plain(r["unblended"]),
                      "net_unblended": _plain(r["net_unblended"]), "estimated": r["estimated"]} for r in lines]
    bill["by_service"] = _group(lines, "service")
    bill["by_billing_entity"] = _group(lines, "billing_entity")
    return bill


FORMULA_LEADS = ("=", "+", "-", "@", "\t", "\r")


def csv_text(value: Any) -> str:
    """A text cell safe for a spreadsheet: one that starts with a formula character (= + - @ tab CR) gets a leading
    apostrophe, so a name taken from AWS or a setting is shown, never run (CSV formula injection). Amounts are not
    passed through it (a negative amount stays a number)."""
    text = "" if value is None else str(value)
    return f"'{text}" if text.startswith(FORMULA_LEADS) else text


CSV_COLUMNS = ("account_key", "month", "revision", "status", "fetched_at", "row", "dimension", "key", "record_type",
               "unblended_usd", "net_unblended_usd", "estimated")


def bill_csv(bill: dict) -> str:
    """The CSV of one stored bill (no AWS call): one row per line (amounts at stored precision), then one row per total
    (rounded to cents, as on the page), each with the bill's account, month, revision, status and fetched_at. The
    account ID is not in the file (it is shown on the page only). Text cells go through :func:`csv_text`."""
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(CSV_COLUMNS)
    head = [bill["account_key"], bill["month"], bill["revision"], bill["status"], bill["fetched_at"] or ""]
    for r in bill["lines"]:
        key = r["service"] if r["dimension"] == "service" else r["billing_entity"]
        w.writerow([*head, "line", r["dimension"], csv_text(key), csv_text(r["record_type"]), r["unblended"],
                    r["net_unblended"], "true" if r["estimated"] else "false"])
    for f in TOTAL_FIELDS:
        net = bill["net_unblended_total_exact"] if f == "unblended_total" else ""
        w.writerow([*head, "total", "", f, "", _cents(bill[f"{f}_exact"]), _cents(net) if net else "",
                    "true" if bill["estimated"] else "false"])
    inv = bill.get("invoice")
    if inv:   # AA-1277: the reseller invoice is the official figure; the totals above are the Cost Explorer estimate
        w.writerow([*head, "invoice", "", csv_text(inv["invoice_number"]), inv["invoice_date"],
                    _cents(inv["amount_usd"]), "", "false"])
        w.writerow([*head, "total", "", "official_total", "", _cents(bill["official_total_exact"]), "", "false"])
        if inv["delta_usd"] is not None:
            w.writerow([*head, "total", "", "invoice_minus_estimate", "", _cents(inv["delta_usd"]), "", "false"])
    return buf.getvalue()


# ── close ─────────────────────────────────────────────────────────────────────────────────────────────────────────

_LOCK_LATEST_SQL = """
    SELECT bill_id, revision, status, source, invoice_id, unblended_total, net_unblended_total, fetched_at
      FROM shared.aws_bill_month
     WHERE account_key = $1 AND month = $2
     ORDER BY revision DESC
     LIMIT 1
       FOR UPDATE
"""
_OPEN_INVOICE_SQL = ("SELECT EXISTS (SELECT 1 FROM shared.aws_bill_invoice WHERE account_key = $1 AND month = $2 "
                     "AND status = 'proposed')")
_CLOSE_SQL = """
    UPDATE shared.aws_bill_month SET status = 'closed', closed_at = now(), closed_by = $2
     WHERE bill_id = $1 AND status = 'final'
"""


async def close_month(pool: Any, account_key: str, month: date, actor: str) -> dict:
    """Close (freeze) the latest revision of a final month, with its audit row, in one transaction. Raises LookupError
    (no bill), BillStateConflict (not final: estimated or already closed; or ``invoice_pending``: a reseller invoice
    proposal of the month is open, AA-1277), BillsUnavailable (before CIS 502)."""
    try:
        async with pool.acquire() as conn:
            async with conn.transaction():
                row = await conn.fetchrow(_LOCK_LATEST_SQL, account_key, month)
                if row is None:
                    raise LookupError(f"{account_key} {month:%Y-%m}")
                if row["status"] != "final":
                    raise BillStateConflict(row["status"])
                if await conn.fetchval(_OPEN_INVOICE_SQL, account_key, month):   # AA-1277: a figure under review
                    raise BillStateConflict("invoice_pending")
                await conn.execute(_CLOSE_SQL, row["bill_id"], actor[:64])
                details = {"account_key": account_key, "month": month.strftime("%Y-%m"),
                           "revision": row["revision"], "unblended_total": _plain(row["unblended_total"]),
                           "net_unblended_total": _plain(row["net_unblended_total"]),
                           "fetched_at": _iso(row["fetched_at"]), "source": row["source"],
                           "invoice_id": row["invoice_id"]}
                await conn.execute(_AUDIT_SQL, actor[:64], AUDIT_ACTION, "aws_bill_month",
                                   f"{account_key}/{month:%Y-%m}/r{row['revision']}", json.dumps(details))
    except asyncpg.exceptions.UndefinedTableError as e:
        raise BillsUnavailable("the AWS bill tables are not migrated yet (CIS 502)") from e
    logger.info("aws_bill_closed", account_key=account_key, month=month.isoformat(), revision=row["revision"])
    return await get_bill(pool, account_key, month)


async def audit_correction_queued(pool: Any, actor: str, months: list[date], job_id: str) -> None:
    """The audit row of a queued correction (POST /admin/aws-bills/refresh with correction: admin only)."""
    names = [m.strftime("%Y-%m") for m in months]
    await pool.execute(_AUDIT_SQL, actor[:64], AUDIT_CORRECTION_QUEUED, "aws_bill_month", ",".join(names)[:500],
                       json.dumps({"months": names, "job_id": str(job_id), "accounts": list(bill_accounts())}))


def now_utc_date() -> date:
    return datetime.now(timezone.utc).date()
