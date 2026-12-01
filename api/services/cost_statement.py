"""AA-1197 slice 3 — the monthly cost statement of the whole system: every AWS account's stored bill plus what the
system pays outside AWS, from its own ledgers, plus the fixed monthly plans of a setting. Never calls AWS or a vendor.

    async def statement(pool, month, *, now=None) -> dict        the JSON of GET /admin/cost-statement/{month}
    def build(month, sources, generated_at) -> dict               the same from already-read sources (pure, tested)
    def classify_llm(rows, connections) -> dict                   ledger rows -> vendor rows, Jev, left out (pure)
    def serving_account(account, connection) -> str | None        the bill account a Bedrock ledger row was served by
    def statement_csv(st) -> str                                  the CSV of a statement

Rows and their basis:
  * ``aws_bill``  — each account's bill of the month, latest revision (shared.aws_bill_month, CIS 502): its unblended
    total, which is the bill's own total (credits, refunds and tax included). Status estimated / final / closed.
    AA-1277 (CIS 514): when the bill is backed by a reseller invoice, the invoice amount is the row's amount (basis
    "AWS bill - <status> (invoice)"); the detail names the invoice, the Cost Explorer estimate and the difference.
  * ``ledger``    — "System ledger (estimate)": the system's own records of the calls it paid a vendor for, priced by
    the gateway: Anthropic / OpenAI / Azure OpenAI API spend per connection (shared.llm_call_daily for the rolled-up
    days + shared.llm_call_log for the rest, the split of api/services/platform_cost.AI_SPEND_SQL), Jev (the ledger's
    ``typesafe`` rows, as AI gateway > Providers counts it), DataForSEO (shared.dfs_call_log), the geocoder
    (geo.geocode_call, every provider with a cost). A ledger row written before the provider column (migration 153)
    gets its provider from its model string, the rule of call_log._normalize_model_provider.
  * ``fixed_plan`` — the subscriptions of ``cis.spend.fixed_plan_costs_usd`` (CIS 503) whose window holds the month.

Nothing is counted twice: model calls served by Amazon Bedrock (provider ``bedrock*`` or a connection of kind bedrock)
are already inside the AWS bill of the account that served them, so they are listed under ``left_out`` per serving
account and not added (an account whose bill is not stored is said so, and listed under ``missing_accounts``). Nothing
is missed either: when the ledger exceeds the account's stored bill beyond ``covered_by_bill``'s tolerance, the bill
does not cover those calls (a payer change: the account's own Cost Explorer no longer shows a month another payer was
billed for) and the uncovered part is added as a ledger row (``bedrock_uncovered:<account>``); each
AWS bill is read filtered on the account itself (a payer account never repeats its member accounts, slice 2); the
fixed plans must not repeat an AWS or ledger item (the setting's guide says so).

Totals: each basis total is the sum of the amounts as displayed (cents, half up), so the printed rows add up to the
printed totals; ``*_exact`` keeps the sums at stored precision. A source that cannot be read is listed under
``errors`` and the rest of the statement still answers.
"""
from __future__ import annotations

import csv
import io
from datetime import date, datetime, time, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Callable, Optional

import structlog

from api.services import aws_bills
from api.services.cost_statement_settings import (COVER_TOLERANCE_SHARE, COVER_TOLERANCE_USD, cover_tolerance,
                                                  fixed_plans)
from shared.aws_client import cost_explorer as ce

logger = structlog.get_logger()

AWS_BILL, LEDGER, FIXED_PLAN = "aws_bill", "ledger", "fixed_plan"
BASES = (AWS_BILL, LEDGER, FIXED_PLAN)
BASIS_LABELS = {AWS_BILL: "AWS bill", LEDGER: "System ledger (estimate)", FIXED_PLAN: "Fixed plan"}
CENT = Decimal("0.01")
BEDROCK_KINDS = frozenset({"bedrock", "bedrock_guardrails"})
VENDOR_LABELS = {"anthropic": "Anthropic API", "openai": "OpenAI API", "azure_openai": "Azure OpenAI API"}
JEV_PROVIDERS = frozenset({"typesafe", "jev"})
GEO_LABELS = {"geoapify": "Geoapify (geocoder)"}
# A Bedrock connection -> the bill account that serves it: the task role is the main account; an assumed role names its
# account through the env var of shared.llm_provider_connection.account_id_env (CIS 304 / 406 seeds).
SERVING_BY_ENV = {"BEDROCK_ACCT_PAYER": "llm_serving", "BEDROCK_ACCT_PRIMARY": "llm_fallback"}
# Ledger account values written before the connection registry (no connection row): the main account and the fallback.
LEGACY_SERVING = {"": "infra", "acc2": "infra", "acc3": "llm_fallback"}
# S299 live check (October 2026): the LLM fallback account served 248.33 USD of Bedrock calls while its stored October
# bill is 0.20 USD (it changed payer at the end of October, so its own Cost Explorer no longer shows those charges).
# When the ledger exceeds an account's stored bill by more than max(USD, share of the bill), the bill does not cover
# it and the uncovered part is added as a ledger row. The tolerance is two settings since CIS 507
# (cis.spend.statement_cover_tolerance_usd / _share, cost_statement_settings.cover_tolerance); COVER_TOLERANCE_USD /
# COVER_TOLERANCE_SHARE (1 USD, 0.2) are only their compiled fallback.


def rule_text(usd: Decimal = COVER_TOLERANCE_USD, share: Decimal = COVER_TOLERANCE_SHARE) -> str:
    """The statement's counting rule (page, PDF footer, CSV) with the coverage tolerance in force. Pure."""
    return (
        "Nothing is counted twice: each AWS row is that account's own bill (Cost Explorer filtered on the account "
        "itself, so a payer account never repeats its member accounts); model calls served by Amazon Bedrock are "
        "inside those AWS bills and are left out of the ledger rows; the ledger rows are the system's own records of "
        "the vendor API calls it paid for (Anthropic, OpenAI, Jev, DataForSEO, geocoder), priced by the gateway before "
        "any vendor credit; the fixed plans are the subscriptions in Platform > Settings and never repeat an AWS or "
        "ledger item. When an account's ledger Bedrock spend exceeds its stored AWS bill by more than "
        f"max({float(usd):g} USD, {float(share * 100):g} % of the bill), the bill does not cover it (a payer change, "
        "or Marketplace billed by another payer) and the uncovered part (ledger minus bill) is added as a System "
        "ledger (estimate) row. Totals add the amounts as shown, in cents.")


NO_DOUBLE_COUNT_RULE = rule_text()   # the rule with the compiled defaults (1 USD, 20 %)
NOT_INCLUDED = (
    {"key": "crm_ai", "name": "Partner CRM's own model calls",
     "reason": "Recorded in the CRM's own ledger: those served by Amazon Bedrock are inside the AWS bills, those sent "
               "to a vendor API are not on this statement (AI gateway > Providers shows them)."},
    {"key": "unlogged", "name": "Services with no call ledger",
     "reason": "A paid service the system does not log per call (for example map tiles) appears only when it is "
               "listed as a fixed plan."},
)

# $1/$2 = UTC dates [first, next first). A day is rolled (llm_call_daily) or raw, never both (services/retention). The
# model is kept only for a row with no provider (before migration 153), to derive the provider from it.
LLM_SQL = """
    WITH rolled AS (
        SELECT d.provider, d.account, CASE WHEN d.provider IS NULL THEN d.model END AS model,
               sum(d.calls)::bigint AS calls, sum(d.cost_usd) AS cost_usd
          FROM shared.llm_call_daily d
         WHERE d.day >= $1 AND d.day < $2
         GROUP BY 1, 2, 3
    ), raw AS (
        SELECT l.provider, l.account, CASE WHEN l.provider IS NULL THEN l.model END AS model,
               count(*)::bigint AS calls, coalesce(sum(l.cost_usd), 0) AS cost_usd
          FROM shared.llm_call_log l
         WHERE l.created_at >= ($1::date::timestamp AT TIME ZONE 'UTC')
           AND l.created_at < ($2::date::timestamp AT TIME ZONE 'UTC')
           AND NOT EXISTS (SELECT 1 FROM shared.llm_call_daily d
                            WHERE d.day = (l.created_at AT TIME ZONE 'UTC')::date)
         GROUP BY 1, 2, 3
    )
    SELECT provider, account, model, sum(calls)::bigint AS calls, coalesce(sum(cost_usd), 0) AS cost_usd
      FROM (SELECT * FROM rolled UNION ALL SELECT * FROM raw) u
     GROUP BY provider, account, model
"""
CONNECTIONS_SQL = "SELECT connection_key, kind, label, auth_mode, account_id_env FROM shared.llm_provider_connection"
# AA-1277 (CIS 514): an invoice-backed bill's official figure is its reseller invoice's amount.
AWS_SQL = """
    SELECT DISTINCT ON (b.account_key) b.account_key, b.revision, b.status, b.unblended_total, b.net_unblended_total,
           b.tax_total, b.credit_total, b.refund_total, b.marketplace_total, b.fetched_at, b.closed_at, b.invoice_id,
           i.invoice_number, i.invoice_date, i.amount_usd AS invoice_amount_usd, i.estimate_usd AS invoice_estimate_usd
      FROM shared.aws_bill_month b
      LEFT JOIN shared.aws_bill_invoice i ON i.invoice_id = b.invoice_id
     WHERE b.month = $1
     ORDER BY b.account_key, b.revision DESC
"""
DFS_SQL = """
    SELECT count(*)::bigint AS calls, coalesce(sum(cost_usd), 0) AS cost_usd
      FROM shared.dfs_call_log
     WHERE created_at >= $1 AND created_at < $2
"""
GEO_SQL = """
    SELECT provider, coalesce(sum(requests), 0)::bigint AS calls, coalesce(sum(cost_usd), 0) AS cost_usd
      FROM geo.geocode_call
     WHERE called_at >= $1 AND called_at < $2
     GROUP BY provider
"""


def _d(v: Any) -> Decimal:
    return Decimal(str(v)) if v is not None else Decimal(0)


def shown(v: Decimal) -> Decimal:
    """An amount as displayed: cents, half up."""
    return v.quantize(CENT, rounding=ROUND_HALF_UP)


def cents(v: Decimal) -> float:
    return float(shown(v))


def _plain(v: Decimal) -> str:
    return format(v.normalize(), "f") if v != 0 else "0"


def _row(key: str, group: str, name: str, basis: str, amount: Decimal, **extra: Any) -> dict:
    return {"key": key, "group": group, "name": name, "basis": basis, "basis_label": BASIS_LABELS[basis],
            "status": None, "calls": None, "detail": None, **extra,
            "amount": amount, "amount_usd": cents(amount), "amount_exact": _plain(amount)}


def provider_of(row: dict) -> str:
    """The row's provider, lower case; a row with none (before migration 153) is derived from its model string."""
    provider = row.get("provider")
    if not provider:
        from shared.llm_client.call_log import _normalize_model_provider
        provider = _normalize_model_provider(row.get("model") or "", None)[1]
    return (provider or "").lower()


def _kind_of(row: dict, connections: dict[str, dict]) -> str:
    conn = connections.get(row.get("account") or "")
    if conn and conn.get("kind"):
        return str(conn["kind"])
    provider = provider_of(row)
    if provider.startswith("bedrock"):
        return "bedrock"
    return "typesafe" if provider in JEV_PROVIDERS else provider


def serving_account(account: Optional[str], conn: Optional[dict]) -> Optional[str]:
    """The bill account key (infra, llm_fallback, llm_serving) that served a Bedrock ledger row, None when unknown."""
    if conn:
        if conn.get("auth_mode") == "task_role":
            return "infra"
        return SERVING_BY_ENV.get(conn.get("account_id_env") or "")
    return LEGACY_SERVING.get(account or "")


def _tally() -> dict:
    return {"calls": 0, "cost": Decimal(0)}


def classify_llm(rows: list[dict], connections: dict[str, dict]) -> dict:
    """Split the month's LLM ledger rows (``{provider, account, model, calls, cost_usd}``) into vendor rows per
    connection (``vendor``), Jev (``jev``), Bedrock per serving bill account (``bedrock``: {account key or None:
    tally}) and the test provider (``mock``); Bedrock and mock are never added. ``connections``: ``{connection_key:
    {kind, label, auth_mode, account_id_env}}``. A connection's kind wins over the provider name; a row whose account
    names no connection is grouped by provider ("... (no connection key)"). Pure."""
    vendor: dict[str, dict] = {}
    jev, mock, bedrock = _tally(), _tally(), {}
    for r in rows:
        kind = _kind_of(r, connections)
        account = r.get("account") or ""
        conn = connections.get(account)
        if kind in BEDROCK_KINDS:
            acc = bedrock.setdefault(serving_account(account, conn), _tally())
        elif kind == "mock":
            acc = mock
        elif kind == "typesafe":
            acc = jev
        else:
            key = account if conn else f"{kind or 'unknown'}:unattributed"
            name = (conn.get("label") or account) if conn else \
                f"{VENDOR_LABELS.get(kind, kind or 'Unknown provider')} (no connection key)"
            acc = vendor.setdefault(key, {"key": key, "name": name, "kind": kind, **_tally()})
        acc["calls"] += int(r.get("calls") or 0)
        acc["cost"] += _d(r.get("cost_usd"))
    return {"vendor": sorted(vendor.values(), key=lambda v: (-v["cost"], v["key"])), "jev": jev, "bedrock": bedrock,
            "mock": mock}


def _missing(k: str, m: dict) -> dict:
    return {"account_key": k, "label": m["label"], "account_id": m["account_id"],
            "reason": "no_bill" if m["configured"] else "not_configured"}


def _aws_rows(aws: list[dict], expected: list[str], meta: Callable[[str], dict]) -> tuple[list[dict], list[dict]]:
    by_key = {r["account_key"]: r for r in aws}
    keys = [k for k in ce.BILL_ACCOUNTS if k in by_key or k in expected] + sorted(
        k for k in by_key if k not in ce.BILL_ACCOUNTS)
    rows, missing = [], []
    for k in keys:
        m = meta(k)
        b = by_key.get(k)
        if b is None:
            missing.append(_missing(k, m))
            continue
        status = b["status"]
        detail = (f"net {cents(_d(b['net_unblended_total'])):,.2f}, tax {cents(_d(b['tax_total'])):,.2f}, "
                  f"credits {cents(_d(b['credit_total'])):,.2f}, refunds {cents(_d(b['refund_total'])):,.2f}, "
                  f"Marketplace {cents(_d(b['marketplace_total'])):,.2f}")
        amount, label, invoice = _d(b["unblended_total"]), f"AWS bill - {status}", None
        if b.get("invoice_id") is not None:
            amount, label, invoice = _d(b["invoice_amount_usd"]), f"AWS bill - {status} (invoice)", b["invoice_number"]
            detail = f"{invoice_detail(b)}; Cost Explorer {detail}"
        rows.append(_row(f"aws:{k}", "aws", f"AWS - {m['label']}", AWS_BILL, amount,
                         account_key=k, account_id=m["account_id"], status=status, revision=b["revision"],
                         basis_label=label, detail=detail, invoice_number=invoice,
                         fetched_at=b["fetched_at"].isoformat() if b.get("fetched_at") else None))
    return rows, missing


def invoice_detail(b: dict) -> str:
    """AA-1277: the detail text of an invoice-backed AWS row: the invoice, the estimate the approver saw, the
    difference. Pure."""
    when = b["invoice_date"].isoformat() if hasattr(b.get("invoice_date"), "isoformat") else b.get("invoice_date")
    text = f"reseller invoice {b['invoice_number']} of {when}"
    est = b.get("invoice_estimate_usd")
    if est is None:
        return f"{text}, no Cost Explorer estimate stored"
    delta = _d(b["invoice_amount_usd"]) - _d(est)
    return f"{text}, Cost Explorer estimate {cents(_d(est)):,.2f}, difference {cents(delta):+,.2f}"


def covered_by_bill(ledger: Decimal, bill: Decimal, usd: Decimal = COVER_TOLERANCE_USD,
                    share: Decimal = COVER_TOLERANCE_SHARE) -> bool:
    """Does an account's stored AWS bill cover the Bedrock spend the ledger says it served? Not when the ledger exceeds
    the bill by more than max(``usd``, ``share`` of the bill) (the settings cis.spend.statement_cover_tolerance_usd /
    _share, CIS 507): the account's Cost Explorer then does not show those charges (they were billed to another payer:
    a payer change, or Marketplace billed elsewhere). Pure."""
    return ledger <= bill + max(usd, share * max(bill, Decimal(0)))


def _bedrock_entry(k: Optional[str], t: dict, bills: dict[str, Decimal], missing: list[dict],
                   meta: Callable[[str], dict],
                   tolerance: tuple[Decimal, Decimal] = (COVER_TOLERANCE_USD, COVER_TOLERANCE_SHARE)
                   ) -> tuple[dict, Optional[dict]]:
    """One Bedrock tally's left-out entry, and the ledger row of the part its stored bill does not cover (or None)."""
    label = meta(k)["label"] if k else "an account the bills do not cover"
    entry = {"key": f"bedrock:{k or 'unknown'}", "account_key": k, "calls": t["calls"],
             "name": f"Amazon Bedrock model calls ({label})", "amount_usd": cents(t["cost"]), "covered": None}
    if k is None:
        return {**entry, "reason": "Served by an account whose bill is not read: not in the totals"}, None
    if k not in bills:
        if all(m["account_key"] != k for m in missing):
            missing.append(_missing(k, meta(k)))
        return {**entry, "reason": "Its AWS bill is not stored: not in the totals"}, None
    if covered_by_bill(t["cost"], bills[k], *tolerance):
        return {**entry, "covered": True, "reason": f"Already inside the AWS bill of {label}"}, None
    uncovered = max(t["cost"] - bills[k], Decimal(0))
    entry.update(covered=False, uncovered_usd=cents(uncovered),
                 reason=(f"Its AWS bill ({cents(bills[k]):,.2f}) does not cover it (payer change or Marketplace "
                         f"billed elsewhere): the uncovered {cents(uncovered):,.2f} is counted as a ledger row"))
    row = _row(f"bedrock_uncovered:{k}", "vendor", f"Amazon Bedrock model calls not on the {label} AWS bill", LEDGER,
               uncovered, calls=t["calls"], account_key=k,
               detail=f"ledger {cents(t['cost']):,.2f} - AWS bill {cents(bills[k]):,.2f}: payer change or Marketplace "
                      "billed elsewhere")
    return entry, row


def _left_out(llm: dict, rows: list[dict], missing: list[dict], meta: Callable[[str], dict],
              tolerance: tuple[Decimal, Decimal] = (COVER_TOLERANCE_USD, COVER_TOLERANCE_SHARE)
              ) -> tuple[list[dict], list[dict]]:
    """The Bedrock tallies per serving account (and the mock tally), each with why it is not added, and the ledger rows
    of the parts their stored bills do not cover (``covered_by_bill``); an account whose bill is not stored joins
    ``missing`` (in place)."""
    bills = {r["account_key"]: r["amount"] for r in rows if r["group"] == "aws"}
    out, uncovered = [], []
    order = {k: i for i, k in enumerate(ce.BILL_ACCOUNTS)}
    for k in sorted(llm["bedrock"], key=lambda x: (x is None, order.get(x or "", len(order)), x or "")):
        t = llm["bedrock"][k]
        if not t["calls"]:
            continue
        entry, row = _bedrock_entry(k, t, bills, missing, meta, tolerance)
        out.append(entry)
        if row:
            uncovered.append(row)
    if llm["mock"]["calls"]:
        out.append({"key": "mock", "account_key": None, "name": "Test provider calls", "calls": llm["mock"]["calls"],
                    "amount_usd": cents(llm["mock"]["cost"]), "covered": None, "reason": "No money is spent"})
    return out, uncovered


def _vendor_rows(sources: dict, llm: dict) -> list[dict]:
    rows = [_row(f"llm:{v['key']}", "vendor", v["name"], LEDGER, v["cost"], calls=v["calls"],
                 detail="Model calls through the AI gateway") for v in llm["vendor"]]
    if llm["jev"]["calls"]:
        rows.append(_row("jev", "vendor", "Jev (TypeSafe decisions)", LEDGER, llm["jev"]["cost"],
                         calls=llm["jev"]["calls"], detail="Decision calls"))
    dfs = sources.get("dfs") or {}
    if int(dfs.get("calls") or 0):
        rows.append(_row("dataforseo", "vendor", "DataForSEO", LEDGER, _d(dfs.get("cost_usd")),
                         calls=int(dfs["calls"]), detail="Search data calls"))
    for g in sources.get("geo") or []:
        cost = _d(g.get("cost_usd"))
        if cost != 0:
            p = g.get("provider") or "unknown"
            rows.append(_row(f"geo:{p}", "vendor", GEO_LABELS.get(p, f"Geocoder: {p}"), LEDGER, cost,
                             calls=int(g.get("calls") or 0), detail="Geocoding requests"))
    return rows


def _totals(rows: list[dict]) -> dict:
    """Per basis: the sum of the amounts as shown (cents) and the exact sum; the grand total of both."""
    shown_by = {b: sum((shown(r["amount"]) for r in rows if r["basis"] == b), Decimal(0)) for b in BASES}
    exact_by = {b: sum((r["amount"] for r in rows if r["basis"] == b), Decimal(0)) for b in BASES}
    return {"by_basis": {b: float(shown_by[b]) for b in BASES},
            "by_basis_exact": {b: _plain(exact_by[b]) for b in BASES},
            "grand_total": float(sum(shown_by.values(), Decimal(0))),
            "grand_total_exact": _plain(sum(exact_by.values(), Decimal(0)))}


def build(month: date, sources: dict, generated_at: datetime, *,
          meta: Optional[Callable[[str], dict]] = None) -> dict:
    """The statement from the read sources: ``aws`` (AWS_SQL rows), ``expected`` (account keys the bills are read
    for), ``llm`` (LLM_SQL rows), ``connections`` ({key: {kind, label, auth_mode, account_id_env}}), ``dfs`` ({calls,
    cost_usd}), ``geo`` (GEO_SQL rows), ``fixed`` ([(name, usd)] of the month), ``errors`` ([{source, message}]),
    ``cover_tolerance`` ((USD, share) of the bill coverage rule; the compiled defaults when absent); a missing source
    adds nothing. Pure but for ``meta`` (the account label and runtime ID)."""
    meta = meta or aws_bills.account_meta
    rows, missing = _aws_rows(sources.get("aws") or [], list(sources.get("expected") or []), meta)
    llm = classify_llm(sources.get("llm") or [], sources.get("connections") or {})
    usd, share = sources.get("cover_tolerance") or (COVER_TOLERANCE_USD, COVER_TOLERANCE_SHARE)
    left_out, uncovered = _left_out(llm, rows, missing, meta, (usd, share))
    rows += _vendor_rows(sources, llm) + uncovered
    rows += [_row(f"fixed:{name}", "fixed", name, FIXED_PLAN, usd, detail="Platform > Settings")
             for name, usd in sources.get("fixed") or []]
    totals = _totals(rows)
    for r in rows:
        r.pop("amount")
    return {"month": month.strftime("%Y-%m"), "currency": "USD", "generated_at": generated_at.isoformat(),
            "rows": rows, "missing_accounts": missing, "left_out": left_out, "not_included": list(NOT_INCLUDED),
            "totals": totals, "basis_labels": dict(BASIS_LABELS), "rule": rule_text(usd, share),
            "cover_tolerance": {"usd": float(usd), "share": float(share)},
            "errors": list(sources.get("errors") or [])}


def month_window(month: date) -> tuple[date, date, datetime, datetime]:
    """(first day, next first day, and both as UTC midnights)."""
    first = month.replace(day=1)
    nxt = ce._next_month(first)
    return first, nxt, datetime.combine(first, time(), timezone.utc), datetime.combine(nxt, time(), timezone.utc)


async def _read(pool: Any, month: date) -> dict:
    first, nxt, start, end = month_window(month)
    plans, skipped = fixed_plans(first)
    out: dict[str, Any] = {"errors": [{"source": "fixed_plans", "message": f"A fixed plan entry was skipped: {p}"}
                                      for p in skipped],
                           "expected": list(aws_bills.bill_accounts()), "fixed": plans,
                           "cover_tolerance": cover_tolerance()}

    async def part(name: str, fn: Callable[[], Any]) -> None:
        try:
            out[name] = await fn()
        except Exception as e:  # noqa: BLE001 — one source never fails the statement; it is listed instead
            logger.warning("cost_statement_source_failed", source=name, error=repr(e)[:300])
            out["errors"].append({"source": name,
                                  "message": f"The {name} source could not be read: its rows are missing."})

    async def rows(sql: str, *args: Any) -> list[dict]:
        return [dict(r) for r in await pool.fetch(sql, *args)]

    async def connections() -> dict[str, dict]:
        return {r["connection_key"]: {k: r[k] for k in ("kind", "label", "auth_mode", "account_id_env")}
                for r in await rows(CONNECTIONS_SQL)}

    async def dfs() -> dict:
        r = await pool.fetchrow(DFS_SQL, start, end)
        return dict(r) if r else {}

    await part("aws", lambda: rows(AWS_SQL, first))
    await part("connections", connections)
    await part("llm", lambda: rows(LLM_SQL, first, nxt))
    await part("dfs", dfs)
    await part("geo", lambda: rows(GEO_SQL, start, end))
    return out


async def statement(pool: Any, month: date, *, now: Optional[datetime] = None) -> dict:
    """The statement of ``month`` (a past or the current month; ValueError for a future one)."""
    now = now or datetime.now(timezone.utc)
    if month.replace(day=1) > now.date().replace(day=1):
        raise ValueError("a future month has no statement")
    return build(month.replace(day=1), await _read(pool, month), now)


CSV_COLUMNS = ("month", "row", "group", "name", "basis", "status", "calls", "amount_usd", "detail")


def statement_csv(st: dict) -> str:
    """One row per statement row (amounts at cents, exact in the JSON), then the left-out rows (not added), the AWS
    accounts without a stored bill, the sources that could not be read, one total row per basis and the grand total.
    Text cells are guarded against spreadsheet formulas (aws_bills.csv_text). No AWS account ID in the file (the page
    and the PDF show it), like the bill CSV."""
    t = aws_bills.csv_text
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(CSV_COLUMNS)
    m = st["month"]
    for r in st["rows"]:
        w.writerow([m, "item", r["group"], t(r["name"]), t(r["basis_label"]), r.get("status") or "",
                    "" if r.get("calls") is None else r["calls"], f"{r['amount_usd']:.2f}", t(r.get("detail"))])
    for x in st["left_out"]:
        w.writerow([m, "left_out", "", t(x["name"]), "not added", "", x["calls"], f"{x['amount_usd']:.2f}",
                    t(x["reason"])])
    for x in st["missing_accounts"]:
        w.writerow([m, "missing_account", "aws", t(x["label"]), BASIS_LABELS[AWS_BILL], "", "", "",
                    "no Cost Explorer reader yet" if x["reason"] == "not_configured" else "no bill stored"])
    for e in st["errors"]:
        w.writerow([m, "error", "", t(e["source"]), "", "", "", "", t(e["message"])])
    for b in BASES:
        w.writerow([m, "total", "", f"Total - {BASIS_LABELS[b]}", BASIS_LABELS[b], "", "",
                    f"{st['totals']['by_basis'][b]:.2f}", ""])
    w.writerow([m, "total", "", "Grand total", "", "", "", f"{st['totals']['grand_total']:.2f}", ""])
    return buf.getvalue()
