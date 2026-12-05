"""AA-1279 part 2 (S305; root ecosystem audit S300 section 7.1, risk 8) — what the provider says about the direct vendor
APIs (Anthropic, OpenAI), for the gateway status: ``GET /admin/ai-gateway/providers``, ``balance.vendor_cost`` of each
LLM row whose balance comes from the credit ledger (the anthropic / openai rows, migration 343; ``credit_blocks``).

Where the figures come from. The nightly reconciliation (services/llm_cost/reconcile.py) reads the Anthropic Admin API
cost report (``GET /v1/organizations/cost_report``) and the OpenAI organization costs API (``GET
/v1/organization/costs``) with a read-only ADMIN key named by ``shared.llm_connection_cost_policy.usage_secret_name``
(``aa-llm/<env>/<name>``, a Secrets Manager secret holding ``{"admin_key": "..."}``; set on the connection with
PATCH /admin/llm-connections/{key}), and stores one ``shared.llm_cost_reconcile`` row per connection and day. This
module only reads those stored rows: a page view never calls a vendor and never reads a key.

``vendor_cost`` of one connection:

- ``state``: ``not_connected`` (no usage key named: nothing is read, nothing is sent), ``pending`` (a key is named but
  no run has stored a vendor figure this month yet), ``connected`` (the newest stored day this month carries the
  vendor's figure), ``error`` (the newest stored day failed to read: the key, the network or the vendor; ``error``
  holds the reason, never a key).
- ``month_to_date``: over the days of this UTC month with a vendor figure, the vendor's total, the ledger's total, the
  days compared and the days that differ.
- ``credit``: the remaining credit on the vendor's own figures. Neither vendor offers a credit balance API, so the
  basis is the credit ledger (shared/provider_credit.py: the newest recorded balance, plus the top-ups after it) minus
  what the VENDOR reported for the whole days after that balance, minus the logged spend of the partial days the vendor
  has not reported yet (the anchor day after the balance was read, and the days after the newest vendor day).
  ``basis = "vendor_report"``; None while not connected or without a recorded balance (the row's ``balance`` keeps the
  ledger-only estimate).
"""
from __future__ import annotations

import json
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Optional

VENDOR_KINDS = ("anthropic", "openai")
FIGURE_STATUSES = ("ok", "mismatch")

_ROWS_SQL = """
    SELECT connection_key, day, source, status, logged_usd::float AS logged_usd, provider_usd::float AS provider_usd,
           details, checked_at
      FROM shared.llm_cost_reconcile
     WHERE connection_key = ANY($1::text[]) AND day >= $2
     ORDER BY connection_key, day
"""
# The connection's logged spend in [$2, $3) (rows carry connection_key since the S6 keys, account before that).
_LOGGED_SQL = """
    SELECT coalesce(sum(cost_usd), 0)::float AS spent
      FROM shared.llm_call_log
     WHERE created_at >= $2 AND created_at < $3 AND coalesce(connection_key, account) = $1
"""


def _utc(d: date) -> datetime:
    return datetime.combine(d, time.min, tzinfo=timezone.utc)


def _details(v: Any) -> dict:
    if isinstance(v, str):
        try:
            v = json.loads(v)
        except ValueError:
            return {}
    return v if isinstance(v, dict) else {}


def state_of(usage_secret_name: Optional[str], rows: list[dict]) -> tuple[str, Optional[str]]:
    """(state, error) of one connection from its stored rows of this month, oldest first. Pure."""
    if not usage_secret_name:
        return "not_connected", None
    latest = rows[-1] if rows else None
    if latest is None or latest["status"] in ("not_configured", "no_data", "unsupported"):
        return "pending", None
    if latest["status"] == "error":
        return "error", str(_details(latest.get("details")).get("error") or "the cost report could not be read")[:300]
    return "connected", None


def month_to_date(rows: list[dict]) -> dict:
    """The vendor and ledger totals over the days with a vendor figure. Pure."""
    days = [r for r in rows if r["status"] in FIGURE_STATUSES and r.get("provider_usd") is not None]
    return {"provider_usd": round(sum(float(r["provider_usd"]) for r in days), 4),
            "logged_usd": round(sum(float(r["logged_usd"] or 0.0) for r in days), 4),
            "days_compared": len(days), "days_mismatch": sum(1 for r in days if r["status"] == "mismatch"),
            "last_day": days[-1]["day"].isoformat() if days else None}


def credit_on_vendor_basis(estimate: dict, vendor_days: dict[date, float], logged_anchor_day: float,
                           logged_after_vendor: float) -> Optional[dict]:
    """{estimated_left_usd, recorded_usd, since, vendor_spent_usd, logged_unreported_usd, basis} from the credit
    ledger's estimate (provider_credit.estimate_from: recorded_usd + since), the vendor's figure of each whole day after
    the anchor day, and the logged spend of the days the vendor has not covered. None without a recorded balance.
    Pure."""
    recorded, since = estimate.get("recorded_usd"), estimate.get("since")
    if recorded is None or since is None:
        return None
    vendor_spent = round(sum(vendor_days.values()), 6)
    unreported = round(float(logged_anchor_day) + float(logged_after_vendor), 6)
    return {"estimated_left_usd": round(float(recorded) - vendor_spent - unreported, 4), "recorded_usd": recorded,
            "since": since, "vendor_spent_usd": vendor_spent, "logged_unreported_usd": unreported,
            "basis": "vendor_report"}


def _since(estimate: dict) -> Optional[datetime]:
    v = estimate.get("since")
    if isinstance(v, datetime):
        return v if v.tzinfo else v.replace(tzinfo=timezone.utc)
    if isinstance(v, str):
        try:
            dt = datetime.fromisoformat(v)
        except ValueError:
            return None
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    return None


async def _credit(conn, key: str, now: datetime) -> Optional[dict]:
    """The vendor-basis credit of one connection (reads the credit ledger, its vendor days and the unreported spend)."""
    from shared import provider_credit

    try:
        entries = await provider_credit.entries_of(conn, key)
    except provider_credit.LedgerUnavailable:
        return None
    est = provider_credit.estimate_from(entries, 0.0)
    anchor_at = _since(est)
    if anchor_at is None:
        return None
    anchor_day = anchor_at.astimezone(timezone.utc).date()
    rows = await conn.fetch(_ROWS_SQL, [key], anchor_day + timedelta(days=1))
    vendor_days = {r["day"]: float(r["provider_usd"]) for r in rows
                   if r["status"] in FIGURE_STATUSES and r["provider_usd"] is not None}
    last_vendor_day = max(vendor_days) if vendor_days else anchor_day
    anchor_end = _utc(anchor_day + timedelta(days=1))
    logged_anchor = (await conn.fetchrow(_LOGGED_SQL, key, anchor_at, anchor_end))["spent"]
    # after the newest vendor day (or after the anchor day when the vendor reported none since): the logged spend
    logged_after = (await conn.fetchrow(_LOGGED_SQL, key, _utc(last_vendor_day + timedelta(days=1)), now))["spent"]
    return credit_on_vendor_basis(est, vendor_days, float(logged_anchor or 0.0), float(logged_after or 0.0))


async def read(db, now: Optional[datetime] = None) -> dict[str, dict]:
    """{connection_key: vendor_cost} for every LLM connection of kind anthropic / openai (``db``: pool or connection).
    Raises on a failed read (the providers page guards it); before migration 317 every connection is not_connected."""
    from shared import cost_guard
    from shared.llm_client import connections as conn_registry

    now = now or datetime.now(timezone.utc)
    month_start = now.astimezone(timezone.utc).date().replace(day=1)

    async def run(conn) -> dict[str, dict]:
        registry = await conn_registry.fetch_connections(conn)
        vendors = sorted(k for k, c in registry.items() if c.kind in VENDOR_KINDS)
        if not vendors:
            return {}
        policies = await cost_guard.read_cost_policies(conn, missing={})
        try:
            rows = [dict(r) for r in await conn.fetch(_ROWS_SQL, vendors, month_start)]
        except Exception as exc:  # noqa: BLE001 — UndefinedTableError before 317: nothing stored yet
            if type(exc).__name__ != "UndefinedTableError":
                raise
            rows = []
        out: dict[str, dict] = {}
        for key in vendors:
            mine = [r for r in rows if r["connection_key"] == key]
            policy = cost_guard.policy_of(policies, key)
            state, error = state_of(policy.usage_secret_name, mine)
            checked = max((r["checked_at"] for r in mine if r.get("checked_at")), default=None)
            out[key] = {"state": state, "error": error, "source": mine[-1]["source"] if mine else None,
                        "usage_secret_name": policy.usage_secret_name,
                        "last_checked_at": checked.isoformat() if checked else None,
                        "month_to_date": month_to_date(mine) if state != "not_connected" else None,
                        "credit": await _credit(conn, key, now) if state in ("connected", "error") else None}
        return out

    if hasattr(db, "acquire"):
        async with db.acquire() as conn:
            return await run(conn)
    return await run(db)


async def credit_blocks(pool) -> dict[str, dict]:
    """The providers page's ``balance`` blocks (shared/provider_credit.balances), each with ``vendor_cost`` (None when
    the connection is not an anthropic / openai row). A failed vendor read never costs the balances: the blocks then
    carry ``{"state": "unreadable"}``."""
    from shared import provider_credit

    blocks = await provider_credit.balances(pool)
    try:
        vendor = await read(pool)
    except Exception as e:  # noqa: BLE001 — the balance stays; the vendor part says it could not be read
        import structlog
        structlog.get_logger().warning("vendor_cost_status_unreadable", error=str(e)[:300])
        vendor = {k: {"state": "unreadable"} for k in blocks}
    return {k: {**b, "vendor_cost": vendor.get(k)} for k, b in blocks.items()}
