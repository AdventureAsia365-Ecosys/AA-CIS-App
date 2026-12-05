"""AA-1002 (gateway slice S10) — nightly reconciliation of the gateway's cost ledger with each provider's own figure.

For every connection of ``shared.llm_provider_connection`` (mock rows excepted) and every UTC day of the window, one
``shared.llm_cost_reconcile`` row (migration 317, upsert): what ``shared.llm_call_log`` logged on that connection
(``account = connection_key``) next to what the provider says it billed, and the difference.

Sources, one per connection kind (``SOURCES``):

- ``bedrock`` → ``aws_cost_explorer``: the STORED Cost Explorer snapshot (``shared.cost_explorer_snapshot``, newest
  fetch per account / service / day, Bedrock services only, ``cost_explorer.is_bedrock_service``) of the AWS account
  the connection calls (assume-role: its account; task role: this task's own account). No live Cost Explorer call
  here (they cost ~$0.01 each): the snapshot is written by the admin's Cost Explorer check. A day without a stored
  row is ``no_data``; a day whose newest fetch was taken less than ``SETTLE_HOURS`` after it ended is ``provisional``
  (Cost Explorer revises the last 24-48 h; never alerted). Cost Explorer bills per AWS account, so every Bedrock
  connection on the same account is compared together (``details.account_connections``). The figure compared is the
  GROSS Bedrock usage (record types Usage / DiscountedUsage / SavingsPlanCoveredUsage, kept per row since the snapshot
  is split by RECORD_TYPE, ``cost_explorer.usage_split``), never the stored net amount: acc3 is billed against a
  promotional credit, so its net is about $0 (or below zero after a refund) on a day of real use. Credits and refunds
  are shown in ``details.ce_adjustments_usd``. A day stored before the split is ``no_data`` (its net may hide credits).
- ``anthropic`` → ``anthropic_cost_report``: ``GET /v1/organizations/cost_report`` of the Admin API (raw HTTP: not in
  the SDK), daily buckets, amounts in cents as decimal strings, filtered to the policy's ``usage_scope_id`` workspace
  when set.
- ``openai`` → ``openai_costs``: ``GET /v1/organization/costs`` (admin key), daily buckets, ``amount.value`` in USD,
  ``project_ids`` = the policy's ``usage_scope_id`` when set.
- ``azure_openai`` → ``unsupported`` (Azure Cost Management is not built).

The two vendor sources are OFF until a credential exists: the read-only usage / admin key is the secret NAMED by
``shared.llm_connection_cost_policy.usage_secret_name`` (``connections.resolve_usage_key``: ``aa-llm/`` prefix checked
before anything is read, fails closed). No name = ``not_configured``, and no request is sent. The host of each source
is a constant here, never a column, so an edited row cannot send a usage key elsewhere. The usage endpoints are not
billed; nothing in this module calls a model.

Status of a row (``compare``, AA-1279): ``ok`` when the gap |logged - provider| is below the noise floor
(``cis.spend.llm_reconcile_noise_floor_usd``) or at most the tolerance percent
(``cis.spend.llm_reconcile_tolerance_pct``) of the provider figure, else ``mismatch``. Below the noise floor the ratio
rule still flags a small day many times off: one figure at least ``cis.spend.llm_reconcile_ratio_limit`` times the
other with a gap of at least ``cis.spend.llm_reconcile_ratio_floor_usd``. Before AA-1279 the rule was |gap|
<= max(0.05 USD, 5 %), so every day under a few cents passed (a day 1,924 % off was ``ok``). ``not_configured`` /
``unsupported`` / ``no_data`` / ``error`` when there is no provider figure; a provider figure below zero (credits netted
in) is ``no_data`` too, never written or alerted. A non-provisional mismatch on a configured source raises one admin
bell per 24 h (``MISMATCH_EVENT``). Each connection runs on its own: one that fails (a read, an upsert) is named in the
summary's ``errors`` and the others are still written; only a run where every connection failed fails the job. Rows
older than ``RETENTION_DAYS`` are deleted by every run.

AA-1279 (S305; root ecosystem audit S300 section 7.1, risk 8, D6), what a run also does:

- **Switched-off connections** write no row, and their rows of the window from earlier runs are dropped (before, a
  disabled connection on the main account repeated its rows and one without an account wrote ``error`` every day).
  Their logged spend still counts: in the account group of an enabled Bedrock connection on the same AWS account, or,
  with no such peer, in a row of their own when the window holds spend of theirs (``summary["skipped_disabled"]``
  names the rest).
- **Guardrail charges** are not model spend: the Cost Explorer check keeps the "Amazon Bedrock" usage by usage type
  (``cost_explorer.guardrail_usage``), and the figure compared is the Bedrock usage minus the Guardrail usage (the CRM's
  scrub, logged in the CRM's own ledger, never in shared.llm_call_log). A row stored before that split may hide
  Guardrail charges: such a day is a ``mismatch`` only when the ledger is above even the gross figure (Guardrail can
  only add to the provider's side), else ``no_data`` with the reason.
- **Payer changes** (``cis.spend.llm_reconcile_billing_view_changes``): a day before an account's change is compared
  only with a Cost Explorer fetch taken before the change, or one taken ``trust_after_days`` after it.
- **The LLM serving account** is read like the others: the Cost Explorer check stores its Bedrock figures through its
  Cost Explorer reader role (``cost_explorer.fetch_accounts``, filtered on its own account: it is also the payer of the
  LLM fallback account).
- **Coverage**: ``summary["coverage"]`` = the logged spend of the window, how much of it was compared with a provider
  figure (``ok`` or ``mismatch``) and how much matched, each account group and day counted once.
- The nightly window is ``cis.spend.llm_reconcile_nightly_days`` (``nightly_days``).
"""
from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Callable, Optional

import structlog

from services.llm_cost import reconcile_settings as rs
from shared import cost_guard
from shared.llm_client import connections as conn_registry

logger = structlog.get_logger()

MAX_DAYS = 31
RETENTION_DAYS = 400
SETTLE_HOURS = 24
HTTP_TIMEOUT_S = 30.0
MAX_PAGES = 20  # technical-constant: pagination loop guard

ANTHROPIC_COST_URL = "https://api.anthropic.com/v1/organizations/cost_report"
ANTHROPIC_VERSION = "2023-06-01"
OPENAI_COSTS_URL = "https://api.openai.com/v1/organization/costs"

SOURCE_ANTHROPIC = "anthropic_cost_report"
SOURCE_OPENAI = "openai_costs"
SOURCE_AWS = "aws_cost_explorer"
SOURCE_NONE = "none"
SOURCES = {"bedrock": SOURCE_AWS, "anthropic": SOURCE_ANTHROPIC, "openai": SOURCE_OPENAI}
SKIPPED_KINDS = ("mock",)

STATUSES = ("ok", "mismatch", "not_configured", "unsupported", "no_data", "error")
MISMATCH_EVENT = "platform.llm_cost_reconcile.mismatch"
_PLATFORM_TENANT_ID = "00000000-0000-0000-0000-000000000001"


class ReconcileUnavailable(RuntimeError):
    """The reconcile tables are missing (migration 317 not applied)."""


class SourceError(RuntimeError):
    """A provider source failed (HTTP error, unexpected body). The message never holds a key."""


@dataclass
class DayFigure:
    status: str                        # ok-able ("figure") or a no-figure status
    provider_usd: Optional[float] = None
    details: dict = field(default_factory=dict)


def window(days: int, end_day: Optional[date] = None, today: Optional[date] = None) -> tuple[date, date]:
    """[start, end_exclusive) of ``days`` complete UTC days ending with ``end_day`` (default: yesterday, UTC)."""
    if not isinstance(days, int) or isinstance(days, bool) or not 1 <= days <= MAX_DAYS:
        raise ValueError(f"days must be an integer from 1 to {MAX_DAYS}")
    today = today or datetime.now(timezone.utc).date()
    end_day = end_day or (today - timedelta(days=1))
    if end_day >= today:
        raise ValueError("end_day must be a complete UTC day (before today)")
    return end_day - timedelta(days=days - 1), end_day + timedelta(days=1)


def days_of(start: date, end_exclusive: date) -> list[date]:
    return [start + timedelta(days=i) for i in range((end_exclusive - start).days)]


# ── the policy (AA-1279, CIS 524) ────────────────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Policy:
    """The settings a run reads once (services/llm_cost/reconcile_settings.py)."""
    tolerance_pct: float
    noise_floor_usd: float
    ratio_limit: float
    ratio_floor_usd: float
    nightly_days: int
    view_changes: dict = field(default_factory=dict)    # {connection_key: (changed_on, trust_after_days | None)}


# Served only while the registry cannot serve a key (not compiled yet, unreadable): the CIS 524 seed defaults, the
# payer-change map excepted (empty: a missing setting never invents a cut-off).
_FALLBACK = {rs.TOLERANCE_PCT: 5.0, rs.NOISE_FLOOR_USD: 0.01, rs.RATIO_LIMIT: 2.0, rs.RATIO_FLOOR_USD: 0.0005,
             rs.NIGHTLY_DAYS: 7, rs.VIEW_CHANGES: {}}


def _setting(key: str) -> Any:
    try:
        from shared import settings
        return settings.get(key)
    except Exception:  # noqa: BLE001 — a settings problem never stops the reconciliation
        return _FALLBACK[key]


def _number(key: str, lo: float, hi: float) -> float:
    v = _setting(key)
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= float(v) <= hi:
        return float(_FALLBACK[key])
    return float(v)


def read_policy() -> Policy:
    """The values in force (Platform › Settings), each falling back to its seed default when unreadable."""
    return Policy(tolerance_pct=_number(rs.TOLERANCE_PCT, 0, 100),
                  noise_floor_usd=_number(rs.NOISE_FLOOR_USD, 0, 10),
                  ratio_limit=_number(rs.RATIO_LIMIT, 1.5, 100),
                  ratio_floor_usd=_number(rs.RATIO_FLOOR_USD, 0, 10),
                  nightly_days=int(_number(rs.NIGHTLY_DAYS, 1, MAX_DAYS)),
                  view_changes=rs.parse_view_changes(_setting(rs.VIEW_CHANGES)))


def nightly_days() -> int:
    return read_policy().nightly_days


def _many_times_off(logged: float, provider: float, ratio_limit: float) -> bool:
    """One figure at least ``ratio_limit`` times the other (a figure of 0 against one above it: always)."""
    low, high = sorted((max(logged, 0.0), max(provider, 0.0)))
    return high >= float(ratio_limit) * low


def compare(logged_usd: float, provider_usd: Optional[float], *, tolerance_pct: Optional[float] = None,
            noise_floor_usd: Optional[float] = None, ratio_limit: Optional[float] = None,
            ratio_floor_usd: Optional[float] = None) -> tuple[str, Optional[float], Optional[float]]:
    """(status, diff_usd = logged - provider, diff_pct of the provider figure) for a day with a provider figure;
    ("no_data", None, None) without one. At or above the noise floor: ``ok`` when the gap is at most
    ``tolerance_pct`` of the provider figure (a provider figure of 0 is a mismatch). Below it: ``ok`` unless the ratio
    rule fires (gap at least ``ratio_floor_usd`` and one figure at least ``ratio_limit`` times the other; the S300
    main-account day about 20 times its Cost Explorer figure with a gap under one cent). Each value left out is the
    setting in force. Pure but for that default."""
    if provider_usd is None:
        return "no_data", None, None
    if None in (tolerance_pct, noise_floor_usd, ratio_limit, ratio_floor_usd):
        policy = read_policy()
        tolerance_pct = policy.tolerance_pct if tolerance_pct is None else tolerance_pct
        noise_floor_usd = policy.noise_floor_usd if noise_floor_usd is None else noise_floor_usd
        ratio_limit = policy.ratio_limit if ratio_limit is None else ratio_limit
        ratio_floor_usd = policy.ratio_floor_usd if ratio_floor_usd is None else ratio_floor_usd
    logged, provider = float(logged_usd), float(provider_usd)
    diff = round(logged - provider, 6)
    pct = round(100.0 * diff / provider, 2) if provider > 0 else None
    gap = abs(diff)
    if gap == 0:
        ok = True
    elif gap < float(noise_floor_usd):
        ok = not (gap >= float(ratio_floor_usd) and _many_times_off(logged, provider, ratio_limit))
    else:
        ok = gap <= float(tolerance_pct) / 100.0 * provider
    return ("ok" if ok else "mismatch"), diff, pct


# ── provider sources (sync; run in a thread) ─────────────────────────────────────────────────────────────────────

def _http_get(url: str, *, params: list, headers: dict, http: Any = None) -> dict:
    import httpx

    client = http or httpx.Client(timeout=HTTP_TIMEOUT_S)
    try:
        resp = client.get(url, params=params, headers=headers)
    except httpx.HTTPError as e:
        raise SourceError(f"{type(e).__name__} reaching {url}") from e
    finally:
        if http is None:
            client.close()
    if resp.status_code != 200:
        raise SourceError(f"{url} answered HTTP {resp.status_code}: {resp.text[:200]}")
    try:
        body = resp.json()
    except ValueError as e:
        raise SourceError(f"{url} answered a body that is not JSON") from e
    if not isinstance(body, dict):
        raise SourceError(f"{url} answered an unexpected body")
    return body


def _bucket_day(value) -> Optional[date]:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return datetime.fromtimestamp(value, tz=timezone.utc).date()
    if isinstance(value, str) and len(value) >= 10:
        try:
            return date.fromisoformat(value[:10])
        except ValueError:
            return None
    return None


def _decimal(value) -> Decimal:
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError) as e:
        raise SourceError(f"unexpected amount {value!r}") from e


def fetch_anthropic_costs(admin_key: str, start: date, end_exclusive: date, scope_id: Optional[str] = None,
                          http: Any = None) -> dict[date, float]:
    """USD per UTC day from the Admin API cost report (amounts are cents, decimal strings). ``scope_id`` keeps one
    workspace (results grouped by workspace_id; the default workspace is null there)."""
    params: list = [("starting_at", f"{start.isoformat()}T00:00:00Z"),
                    ("ending_at", f"{end_exclusive.isoformat()}T00:00:00Z"),
                    ("bucket_width", "1d"), ("limit", str(MAX_DAYS))]
    if scope_id:
        params.append(("group_by[]", "workspace_id"))
    headers = {"x-api-key": admin_key, "anthropic-version": ANTHROPIC_VERSION}
    cents: dict[date, Decimal] = {}
    page = None
    for _ in range(MAX_PAGES):
        body = _http_get(ANTHROPIC_COST_URL, params=params + ([("page", page)] if page else []), headers=headers,
                         http=http)
        for bucket in body.get("data") or []:
            day = _bucket_day(bucket.get("starting_at"))
            if day is None or not start <= day < end_exclusive:
                continue
            total = cents.setdefault(day, Decimal(0))
            for r in bucket.get("results") or []:
                if scope_id and r.get("workspace_id") != scope_id:
                    continue
                if (r.get("currency") or "USD").upper() != "USD":
                    raise SourceError(f"cost report currency {r.get('currency')!r} is not USD")
                total += _decimal(r.get("amount") or 0)
                cents[day] = total
        if not body.get("has_more") or not body.get("next_page"):
            break
        page = body["next_page"]
    else:
        raise SourceError(f"cost report still had more pages after {MAX_PAGES}")
    return {d: float(v / 100) for d, v in cents.items()}


def fetch_openai_costs(admin_key: str, start: date, end_exclusive: date, scope_id: Optional[str] = None,
                       http: Any = None) -> dict[date, float]:
    """USD per UTC day from the OpenAI organization costs API (``amount.value`` in USD)."""
    start_ts = int(datetime(start.year, start.month, start.day, tzinfo=timezone.utc).timestamp())
    end_ts = int(datetime(end_exclusive.year, end_exclusive.month, end_exclusive.day, tzinfo=timezone.utc).timestamp())
    params: list = [("start_time", str(start_ts)), ("end_time", str(end_ts)), ("bucket_width", "1d"),
                    ("limit", str(MAX_DAYS))]
    if scope_id:
        params.append(("project_ids", scope_id))
    headers = {"Authorization": f"Bearer {admin_key}"}
    usd: dict[date, Decimal] = {}
    page = None
    for _ in range(MAX_PAGES):
        body = _http_get(OPENAI_COSTS_URL, params=params + ([("page", page)] if page else []), headers=headers,
                         http=http)
        for bucket in body.get("data") or []:
            day = _bucket_day(bucket.get("start_time"))
            if day is None or not start <= day < end_exclusive:
                continue
            total = usd.setdefault(day, Decimal(0))
            for r in bucket.get("results") or []:
                amount = r.get("amount") or {}
                if (amount.get("currency") or "usd").lower() != "usd":
                    raise SourceError(f"costs currency {amount.get('currency')!r} is not USD")
                total += _decimal(amount.get("value") or 0)
                usd[day] = total
        if not body.get("has_more") or not body.get("next_page"):
            break
        page = body["next_page"]
    else:
        raise SourceError(f"costs API still had more pages after {MAX_PAGES}")
    return {d: float(v) for d, v in usd.items()}


VENDOR_FETCHERS: dict[str, Callable[..., dict]] = {"anthropic": fetch_anthropic_costs, "openai": fetch_openai_costs}


# ── database reads ───────────────────────────────────────────────────────────────────────────────────────────────

_LOGGED_SQL = """
    SELECT account, (created_at AT TIME ZONE 'utc')::date AS day,
           coalesce(sum(cost_usd), 0) AS usd, count(*)::int AS calls
      FROM shared.llm_call_log
     WHERE account = ANY($1::text[]) AND created_at >= $2 AND created_at < $3
     GROUP BY 1, 2
"""

# Newest fetch per (service, day) of one account (cost_explorer.read_cost_range's rule), with when it was fetched.
# AA-1279: $4 / $5 = the account's payer change (cis.spend.llm_reconcile_billing_view_changes; NULL = none): a day
# before $4 takes only a fetch taken before $4 (UTC midnight) or $5 days or more after it ($5 NULL: never).
_CE_DAYS_SQL = """
    SELECT service, period_start, amount_usd, raw, fetched_at FROM (
        SELECT DISTINCT ON (service, period_start) service, period_start, amount_usd, raw, fetched_at
          FROM shared.cost_explorer_snapshot
         WHERE account_id = $1 AND period_start >= $2 AND period_start < $3
           AND ($4::date IS NULL OR period_start >= $4::date
                OR fetched_at < ($4::date)::timestamp AT TIME ZONE 'UTC'
                OR ($5::int IS NOT NULL
                    AND fetched_at >= ($4::date + $5::int)::timestamp AT TIME ZONE 'UTC'))
         ORDER BY service, period_start, fetched_at DESC) s
"""

_UPSERT_SQL = """
    INSERT INTO shared.llm_cost_reconcile
        (connection_key, day, source, status, logged_usd, logged_calls, provider_usd, diff_usd, diff_pct, details,
         job_id, checked_at)
    VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10::jsonb, $11::uuid, now())
    ON CONFLICT (connection_key, day) DO UPDATE SET
        source = EXCLUDED.source, status = EXCLUDED.status, logged_usd = EXCLUDED.logged_usd,
        logged_calls = EXCLUDED.logged_calls, provider_usd = EXCLUDED.provider_usd, diff_usd = EXCLUDED.diff_usd,
        diff_pct = EXCLUDED.diff_pct, details = EXCLUDED.details, job_id = EXCLUDED.job_id, checked_at = now()
"""
_PRUNE_SQL = "DELETE FROM shared.llm_cost_reconcile WHERE day < $1"
# AA-1279: the window's rows of a switched-off connection that writes no row now (derived rows an earlier run wrote,
# e.g. the copy of the main account's rows): a re-run of the window says what the new rule says.
_DROP_SKIPPED_SQL = ("DELETE FROM shared.llm_cost_reconcile "
                     "WHERE connection_key = ANY($1::text[]) AND day >= $2 AND day < $3")

_RECENT_BELL_SQL = """
    SELECT 1 FROM shared.notifications
     WHERE event_type = $1 AND entity_id = $2 AND is_read = FALSE AND created_at >= now() - interval '24 hours'
     LIMIT 1
"""
_INSERT_BELL_SQL = """
    INSERT INTO shared.notifications (tenant_id, actor_type, event_type, entity_type, entity_id, payload, target_roles)
    VALUES ($1::uuid, 'system', $2, 'llm_connection', $3, $4::jsonb, ARRAY['admin'])
"""


def _utc(d: date) -> datetime:
    return datetime(d.year, d.month, d.day, tzinfo=timezone.utc)


async def logged_costs(conn, keys: list[str], start: date, end_exclusive: date) -> dict[tuple[str, date], tuple]:
    rows = await conn.fetch(_LOGGED_SQL, list(keys), _utc(start), _utc(end_exclusive))
    return {(r["account"], r["day"]): (float(r["usd"] or 0.0), int(r["calls"] or 0)) for r in rows}


@dataclass
class StoredDay:
    """The stored Cost Explorer figure of one account and day, Bedrock services only."""
    usage_usd: Optional[float]         # gross Bedrock usage; None when a row predates the RECORD_TYPE split
    adjustments_usd: float             # credits, refunds, tax... of those services (<= 0 for a credit)
    net_usd: float                     # what the Cost page shows (usage + adjustments)
    fetched_at: datetime
    services: int
    # AA-1279: the Guardrail part of the "Amazon Bedrock" usage (the CRM's scrub, not model spend); None = unknown (an
    # "Amazon Bedrock" row with usage fetched before the usage-type split, cost_explorer.guardrail_usage).
    guardrail_usd: Optional[float] = 0.0


def _view_change(policy: Optional[Policy], peers: list[str]) -> tuple[Optional[date], Optional[int]]:
    """The payer change of an account group (the earliest change any of its connections names), else (None, None)."""
    hits = [policy.view_changes[k] for k in peers if policy and k in policy.view_changes]
    return min(hits, key=lambda h: h[0]) if hits else (None, None)


async def stored_bedrock_costs(conn, account_id: str, start: date, end_exclusive: date,
                               changed_on: Optional[date] = None,
                               trust_after_days: Optional[int] = None) -> dict[date, StoredDay]:
    """{day: StoredDay} from the stored Cost Explorer snapshot of one account. The gross usage comes from each row's
    record-type split (``cost_explorer.usage_split``): the stored ``amount_usd`` nets credits in, so an account billed
    against a promotional credit (acc3 since 29/10/2026) shows about $0, or less after a refund, for a day of real
    use. ``changed_on`` / ``trust_after_days`` (AA-1279): the account's payer change (see _CE_DAYS_SQL)."""
    from shared.aws_client.cost_explorer import BEDROCK_SERVICE, guardrail_usage, is_bedrock_service, usage_split

    out: dict[date, dict] = {}
    newest: dict[tuple[str, date], datetime] = {}
    rows = await conn.fetch(_CE_DAYS_SQL, account_id, start, end_exclusive, changed_on, trust_after_days)
    for r in rows:      # the SQL keeps one fetch per (service, day); keep the newest again should a caller not
        key = (r["service"], r["period_start"])
        if key not in newest or r["fetched_at"] > newest[key]:
            newest[key] = r["fetched_at"]
    for r in rows:
        day = r["period_start"]
        if r["fetched_at"] != newest[(r["service"], day)]:
            continue
        entry = out.setdefault(day, {"usage": Decimal(0), "adj": Decimal(0), "net": Decimal(0), "split": True,
                                     "guard": Decimal(0), "guard_known": True, "fetched_at": r["fetched_at"],
                                     "services": 0})
        entry["fetched_at"] = max(entry["fetched_at"], r["fetched_at"])
        if not is_bedrock_service(r["service"]):
            continue
        entry["net"] += Decimal(str(r["amount_usd"]))
        entry["services"] += 1
        split = usage_split(r.get("raw"))
        if split is None:
            entry["split"] = False
            continue
        entry["usage"] += Decimal(str(split["usage_usd"]))
        entry["adj"] += Decimal(str(split["adjustments_usd"]))
        if r["service"] == BEDROCK_SERVICE:
            guard = guardrail_usage(r.get("raw"))
            if guard is not None:
                entry["guard"] += Decimal(str(guard))
            elif split["usage_usd"] > 0:
                entry["guard_known"] = False
    return {d: StoredDay(usage_usd=float(v["usage"]) if v["split"] else None, adjustments_usd=float(v["adj"]),
                         net_usd=float(v["net"]), fetched_at=v["fetched_at"], services=v["services"],
                         guardrail_usd=float(v["guard"]) if v["guard_known"] else None)
            for d, v in out.items()}


def _bedrock_account(c: conn_registry.ProviderConnection, own_account: Callable[[], str]) -> Optional[str]:
    if c.auth_mode == "task_role":
        return own_account()
    return c.resolved_account_id()


def _own_account() -> str:
    from shared.aws_client import bronze
    return bronze.caller_account_id()


# ── one run ──────────────────────────────────────────────────────────────────────────────────────────────────────

async def _vendor_figures(c: conn_registry.ProviderConnection, policy: cost_guard.ConnectionCostPolicy,
                          days: list[date], start: date, end_exclusive: date, fetchers: dict) -> dict[date, DayFigure]:
    if not policy.usage_secret_name:
        note = {"reason": "no usage key configured (llm_connection_cost_policy.usage_secret_name)"}
        return {d: DayFigure("not_configured", details=dict(note)) for d in days}
    try:
        key = await asyncio.to_thread(conn_registry.resolve_usage_key, c.connection_key, policy.usage_secret_name)
        figures = await asyncio.to_thread(fetchers[c.kind], key, start, end_exclusive, policy.usage_scope_id)
    except conn_registry.ConnectionCredentialError as e:
        return {d: DayFigure("error", details={"error": str(e)[:300]}) for d in days}
    except Exception as e:  # noqa: BLE001 — a source failure is this connection's result, the run goes on
        msg = str(e) if isinstance(e, SourceError) else type(e).__name__
        return {d: DayFigure("error", details={"error": msg[:300]}) for d in days}
    scope = {"usage_scope_id": policy.usage_scope_id} if policy.usage_scope_id else {}
    # A day the report has no bucket for: the provider billed nothing that day (its buckets cover the whole window).
    return {d: DayFigure("figure", round(figures.get(d, 0.0), 6), dict(scope)) for d in days}


async def _bedrock_figures(conn, c: conn_registry.ProviderConnection, peers: list[str], days: list[date],
                           start: date, end_exclusive: date, own_account: Callable[[], str],
                           policy: Optional[Policy] = None) -> dict[date, DayFigure]:
    try:
        account_id = await asyncio.to_thread(_bedrock_account, c, own_account)
    except Exception as e:  # noqa: BLE001
        return {d: DayFigure("error", details={"error": f"account unresolved ({type(e).__name__})"}) for d in days}
    if not account_id:
        return {d: DayFigure("error", details={"error": "the connection names no AWS account"}) for d in days}
    changed_on, trust_after = _view_change(policy, peers)
    stored = await stored_bedrock_costs(conn, account_id, start, end_exclusive, changed_on, trust_after)
    out: dict[date, DayFigure] = {}
    for d in days:
        details = {"account_id": account_id, "account_connections": peers}
        before_change = changed_on is not None and d < changed_on
        if before_change:
            details["payer_changed_on"] = changed_on.isoformat()
        hit = stored.get(d)
        if hit is None:
            details["reason"] = ("no Cost Explorer snapshot fetched before the account changed payer on "
                                 f"{changed_on.isoformat()} (later fetches no longer show this day)"
                                 if before_change else
                                 "no stored Cost Explorer snapshot for the day (run a check on the Cost page)")
            out[d] = DayFigure("no_data", details=details)
            continue
        settled = hit.fetched_at >= _utc(d + timedelta(days=1)) + timedelta(hours=SETTLE_HOURS)
        details.update({"ce_fetched_at": hit.fetched_at.isoformat(), "bedrock_services": hit.services,
                        "provisional": not settled, "ce_net_usd": round(hit.net_usd, 6)})
        if hit.usage_usd is None:
            # Fetched before the RECORD_TYPE split: its amount may have credits netted in, so it is not compared.
            details["reason"] = ("the stored Cost Explorer snapshot has no usage/credit split (credits may be netted "
                                 "in); run a new check on the Cost page")
            out[d] = DayFigure("no_data", details=details)
            continue
        details["ce_adjustments_usd"] = round(hit.adjustments_usd, 6)     # credits / refunds, shown, not compared
        if hit.guardrail_usd is None:
            # AA-1279: fetched before the usage-type split: Guardrail charges may sit in the gross figure, so it is
            # only an upper bound of the model spend (``figure_upper``: a mismatch only when the ledger is above it).
            details["ce_usage_usd"] = round(hit.usage_usd, 6)
            details["guardrail_split"] = "unknown"
            out[d] = DayFigure("figure_upper", round(hit.usage_usd, 6), details)
            continue
        details["ce_guardrail_usd"] = round(hit.guardrail_usd, 6)          # the CRM's scrub, not model spend
        out[d] = DayFigure("figure", round(max(hit.usage_usd - hit.guardrail_usd, 0.0), 6), details)
    return out


def _usable_figure(f: DayFigure) -> DayFigure:
    """A provider figure below zero (credits or refunds netted in) is never compared or written (the table refuses a
    negative provider_usd): it becomes no_data with the reason, and rings no bell."""
    if f.status in ("figure", "figure_upper") and (f.provider_usd is None or f.provider_usd < 0):
        details = {**f.details, "reason": "the provider figure is below zero (credits or refunds netted in)",
                   "provider_figure_usd": f.provider_usd}
        return DayFigure("no_data", details=details)
    return f


def _compare_figure(usd: float, f: DayFigure, policy: Policy) -> tuple[str, Optional[float], Optional[float],
                                                                         Optional[float], DayFigure]:
    """(status, diff, pct, provider_usd to write, figure with its details) of one day. A ``figure_upper`` (a gross
    Bedrock figure that may hold Guardrail charges) is a mismatch only when the ledger is above it beyond the
    tolerance; otherwise it cannot be judged (no_data with the reason, no figure written)."""
    if f.status not in ("figure", "figure_upper"):
        return f.status, None, None, None, f
    status, diff, pct = compare(usd, f.provider_usd, tolerance_pct=policy.tolerance_pct,
                                noise_floor_usd=policy.noise_floor_usd, ratio_limit=policy.ratio_limit,
                                ratio_floor_usd=policy.ratio_floor_usd)
    if f.status == "figure_upper" and not (status == "mismatch" and diff is not None and diff > 0):
        details = {**f.details, "reason": ("the stored Cost Explorer figure was fetched before the usage-type split "
                                           "and may include Guardrail charges; run a new check on the Cost page")}
        return "no_data", None, None, None, DayFigure("no_data", details=details)
    return status, diff, pct, f.provider_usd, f


def _coverage_add(cov: dict, group: tuple, usd: float, status: str) -> None:
    """One account group and day into the run's coverage (counted once: Bedrock peers share their group)."""
    if group in cov["seen"]:
        return
    cov["seen"].add(group)
    cov["by_status"][status] = cov["by_status"].get(status, 0.0) + usd


def coverage_summary(cov: dict) -> dict:
    """{logged_usd, compared_usd, ok_usd, compared_pct, ok_pct, by_status_usd} of a run. Pure."""
    by = cov["by_status"]
    logged = sum(by.values())
    compared = by.get("ok", 0.0) + by.get("mismatch", 0.0)

    def share(v: float) -> Optional[float]:
        return round(100.0 * v / logged, 1) if logged > 0 else None

    return {"logged_usd": round(logged, 4), "compared_usd": round(compared, 4), "ok_usd": round(by.get("ok", 0.0), 4),
            "compared_pct": share(compared), "ok_pct": share(by.get("ok", 0.0)),
            "by_status_usd": {k: round(v, 4) for k, v in sorted(by.items())}}


async def _reconcile_connection(conn, key: str, c: conn_registry.ProviderConnection, account_of: dict,
                                policies: dict, logged: dict, day_list: list[date], start: date, end_exclusive: date,
                                fetchers: dict, own_account: Callable[[], str], job_id: Optional[str],
                                summary: dict, policy: Optional[Policy] = None, cov: Optional[dict] = None) -> int:
    """The rows of one connection over the window (upserted); its totals and settled mismatches go into ``summary``.
    Returns the number of rows written."""
    policy = policy or read_policy()
    cov = cov if cov is not None else {"seen": set(), "by_status": {}}
    source = SOURCES.get(c.kind, SOURCE_NONE)
    peers = sorted(k for k, a in account_of.items() if a and a == account_of.get(key)) or [key]
    if c.kind == "bedrock":
        figures = await _bedrock_figures(conn, c, peers, day_list, start, end_exclusive, own_account, policy)
    elif c.kind in fetchers:
        figures = await _vendor_figures(c, cost_guard.policy_of(policies, key), day_list, start,
                                        end_exclusive, fetchers)
    else:
        figures = {d: DayFigure("unsupported", details={"reason": f"no cost source for kind {c.kind}"})
                   for d in day_list}
    counts: dict[str, int] = {}
    logged_total = provider_total = 0.0
    mismatches: list[dict] = []
    rows = 0
    group = peers if c.kind == "bedrock" else [key]
    group_key = ("aws", account_of.get(key) or key) if c.kind == "bedrock" else (key,)
    for d in day_list:
        usd = sum(logged.get((k, d), (0.0, 0))[0] for k in group)
        calls = sum(logged.get((k, d), (0.0, 0))[1] for k in group)
        status, diff, pct, provider_usd, f = _compare_figure(usd, _usable_figure(figures[d]), policy)
        counts[status] = counts.get(status, 0) + 1
        logged_total += usd
        provider_total += provider_usd or 0.0
        _coverage_add(cov, (*group_key, d), usd, status)
        if status == "mismatch" and not f.details.get("provisional"):
            mismatches.append({"connection_key": key, "day": d.isoformat(), "logged_usd": round(usd, 4),
                               "provider_usd": provider_usd, "diff_usd": diff})
        await conn.execute(_UPSERT_SQL, key, d, source if status != "unsupported" else SOURCE_NONE, status,
                           round(usd, 6), calls, provider_usd, diff, pct,
                           json.dumps(f.details, default=str), job_id)
        rows += 1
    summary["mismatches"].extend(mismatches)
    summary["connections"][key] = {"kind": c.kind, "source": source, "statuses": counts,
                                   "logged_usd": round(logged_total, 4), "provider_usd": round(provider_total, 4)}
    return rows


def row_owners(targets: dict, account_of: dict, logged: dict) -> tuple[list[str], list[str]]:
    """(the connections that write rows, the switched-off ones that do not), both sorted. AA-1279: an enabled
    connection always writes; a switched-off one writes only when its spend has no other home: a Bedrock connection on
    the same account as an enabled one is counted in that one's group, and one without logged spend in the window
    (calls or USD) writes nothing. Pure."""
    spent = {k for (k, _d), (usd, calls) in logged.items() if usd or calls}
    enabled_accounts = {account_of.get(k) for k, c in targets.items()
                        if c.enabled and c.kind == "bedrock" and account_of.get(k)}
    owners, skipped = [], []
    for k in sorted(targets):
        c = targets[k]
        if c.enabled:
            owners.append(k)
        elif c.kind == "bedrock" and account_of.get(k) and account_of.get(k) in enabled_accounts:
            skipped.append(k)
        elif k in spent:
            owners.append(k)
        else:
            skipped.append(k)
    return owners, skipped


async def _accounts_of(targets: dict, own_account: Callable[[], str]) -> dict[str, Optional[str]]:
    """The AWS account of each Bedrock connection (None when unresolved: reported per connection by _bedrock_figures).
    Cost Explorer bills per AWS account: Bedrock connections on the same account are compared together."""
    account_of: dict[str, Optional[str]] = {}
    for k, c in targets.items():
        if c.kind == "bedrock":
            try:
                account_of[k] = await asyncio.to_thread(_bedrock_account, c, own_account)
            except Exception:  # noqa: BLE001
                account_of[k] = None
    return account_of


def _new_summary(start: date, end_exclusive: date, days: int, policy: Policy, skipped: list[str]) -> dict[str, Any]:
    summary: dict[str, Any] = {"window": {"start": start.isoformat(), "end": (end_exclusive - timedelta(days=1))
                                          .isoformat(), "days": days}, "connections": {}, "mismatches": [],
                               "policy": {"tolerance_pct": policy.tolerance_pct,
                                          "noise_floor_usd": policy.noise_floor_usd,
                                          "ratio_limit": policy.ratio_limit,
                                          "ratio_floor_usd": policy.ratio_floor_usd}}
    if skipped:
        summary["skipped_disabled"] = skipped
    return summary


async def reconcile(pool, *, days: Optional[int] = None, end_day: Optional[date] = None, job_id: Optional[str] = None,
                    today: Optional[date] = None, fetchers: Optional[dict] = None,
                    own_account: Callable[[], str] = _own_account, policy: Optional[Policy] = None) -> dict:
    """One reconcile run over ``days`` UTC days (default: the nightly window setting) ending with ``end_day`` (default
    yesterday). Writes one row per connection and day, prunes rows older than RETENTION_DAYS, raises the mismatch bell.
    Returns the run summary. Raises ReconcileUnavailable before migration 317, ValueError for a bad window."""
    import asyncpg

    policy = policy or read_policy()
    days = policy.nightly_days if days is None else days
    start, end_exclusive = window(days, end_day, today)
    day_list = days_of(start, end_exclusive)
    fetchers = VENDOR_FETCHERS if fetchers is None else fetchers
    async with pool.acquire() as conn:
        registry = await conn_registry.fetch_connections(conn)
        try:
            policies = await cost_guard.read_cost_policies(conn)
            await conn.fetchval("SELECT 1 FROM shared.llm_cost_reconcile LIMIT 1")
        except asyncpg.exceptions.UndefinedTableError as e:
            raise ReconcileUnavailable("shared.llm_cost_reconcile is missing (migration 317 not applied)") from e
        targets = {k: c for k, c in registry.items() if c.kind not in SKIPPED_KINDS}
        logged = await logged_costs(conn, sorted(targets), start, end_exclusive)

        account_of = await _accounts_of(targets, own_account)
        owners, skipped = row_owners(targets, account_of, logged)
        summary = _new_summary(start, end_exclusive, days, policy, skipped)
        cov: dict[str, Any] = {"seen": set(), "by_status": {}}
        rows = 0
        errors: dict[str, str] = {}
        for key in owners:
            try:
                rows += await _reconcile_connection(conn, key, targets[key], account_of, policies, logged, day_list,
                                                    start, end_exclusive, fetchers, own_account, job_id, summary,
                                                    policy, cov)
            except Exception as e:  # noqa: BLE001 — one connection's failure never costs the other connections' rows
                errors[key] = f"{type(e).__name__}: {str(e)[:300]}"
                summary["connections"][key] = {"kind": targets[key].kind, "error": errors[key]}
                logger.warning("llm_cost_reconcile_connection_failed", connection=key, error=errors[key])
        if errors:
            summary["errors"] = errors
        if owners and len(errors) == len(owners):
            raise RuntimeError("llm_cost_reconcile: every connection failed: "
                               + "; ".join(f"{k}: {v}" for k, v in sorted(errors.items())))
        summary["coverage"] = coverage_summary(cov)
        if skipped:
            await conn.execute(_DROP_SKIPPED_SQL, skipped, start, end_exclusive)
        pruned = await conn.execute(_PRUNE_SQL, (today or datetime.now(timezone.utc).date())
                                    - timedelta(days=RETENTION_DAYS))
        summary["rows_written"] = rows
        summary["pruned"] = int(str(pruned).rsplit(" ", 1)[-1]) if pruned else 0
        if summary["mismatches"]:
            summary["bell"] = await _mismatch_bell(conn, summary["mismatches"], summary["window"])
    logger.info("llm_cost_reconciled", window=summary["window"], rows=rows, mismatches=len(summary["mismatches"]),
                compared_pct=summary["coverage"]["compared_pct"])
    return summary


async def _mismatch_bell(conn, mismatches: list[dict], window: Optional[dict] = None) -> bool:
    """One admin bell per 24 h for the run's settled mismatches, and (AA-642 S263 L2) its e-mail. Best effort."""
    try:
        if await conn.fetchval(_RECENT_BELL_SQL, MISMATCH_EVENT, "llm_cost_reconcile"):
            return False
        keys = sorted({m["connection_key"] for m in mismatches})
        message = (f"LLM cost reconciliation: the logged cost differs from the provider's figure on "
                   f"{len(mismatches)} connection-day(s) ({', '.join(keys)}). Settings › LLM Models › Connections.")
        await conn.execute(_INSERT_BELL_SQL, _PLATFORM_TENANT_ID, MISMATCH_EVENT, "llm_cost_reconcile",
                           json.dumps({"message": message, "mismatches": mismatches[:20]}, default=str))
    except Exception as e:  # noqa: BLE001
        logger.warning("llm_cost_reconcile_bell_failed", error=str(e)[:300])
        return False
    await _mismatch_email(conn, mismatches, window)
    return True


async def _mismatch_email(conn, mismatches: list[dict], window: Optional[dict]) -> None:
    """AA-642 (S263 L2, B4): the operator e-mail of a new mismatch bell (at most one per UTC day). Best effort."""
    try:
        from shared import ops_alerts
        await ops_alerts.enqueue_llm_cost_mismatch_email(conn, details={
            "window": window or {}, "mismatches": json.loads(json.dumps(mismatches, default=str))})
    except Exception as e:  # noqa: BLE001 — the bell is written; a failed e-mail enqueue is logged only
        logger.warning("llm_cost_reconcile_email_failed", error=str(e)[:300])


# ── the admin read ───────────────────────────────────────────────────────────────────────────────────────────────

_LATEST_SQL = """
    SELECT connection_key, day, source, status, logged_usd, logged_calls, provider_usd, diff_usd, diff_pct, details,
           checked_at
      FROM shared.llm_cost_reconcile
     WHERE day >= $1
     ORDER BY connection_key, day DESC
"""


def _num(v) -> Optional[float]:
    return float(v) if v is not None else None


async def read_recent(conn, days: int = 14, today: Optional[date] = None) -> Optional[dict[str, list[dict]]]:
    """{connection_key: [row, ...] newest day first} for the last ``days`` days; None before migration 317."""
    import asyncpg

    since = (today or datetime.now(timezone.utc).date()) - timedelta(days=days)
    try:
        rows = await conn.fetch(_LATEST_SQL, since)
    except asyncpg.exceptions.UndefinedTableError:
        return None
    out: dict[str, list[dict]] = {}
    for r in rows:
        details = r["details"]
        out.setdefault(r["connection_key"], []).append({
            "day": r["day"].isoformat(), "source": r["source"], "status": r["status"],
            "logged_usd": _num(r["logged_usd"]), "logged_calls": r["logged_calls"],
            "provider_usd": _num(r["provider_usd"]), "diff_usd": _num(r["diff_usd"]), "diff_pct": _num(r["diff_pct"]),
            "details": json.loads(details) if isinstance(details, str) else (details or {}),
            "checked_at": r["checked_at"].isoformat() if r["checked_at"] else None,
        })
    return out
