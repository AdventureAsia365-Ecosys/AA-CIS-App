"""shared/aws_client/cost_explorer.py — AA-623 satellite Cost Explorer client + snapshot storage.

Two concerns in one module, mirroring shared/dfs_client/balance.py's split (AA-627):
  - fetch_all_accounts_cost(): live AWS calls (ce:GetCostAndUsage), grouped by SERVICE (and RECORD_TYPE, kept in
    each row's raw, AA-1002 S10), one call per AWS account. Costs ~$0.01/request per AWS's own CE
    pricing docs -- callers should cache, not call this on every page view.
  - record_snapshot() / read_cost_range(): DB persistence, same fetch-then-read split as
    balance.py (POST /admin/cost-explorer/check writes, GET /admin/cost-explorer reads a date
    range, Bedrock vs infra split per account).

Cross-account AssumeRole reuses the exact pattern shared/llm_client/bedrock_satellite.py already
verified in production (AA-296/AA-397): acc2's own ECS task role can call ce:GetCostAndUsage
directly (modules/ecs/main.tf's ecs_task_infra_status_readonly, AA-623 PR #68); acc3 needs
STS AssumeRole into its AA3-CostExplorer-Reader role (AA-CIS-Infra PR #69) because acc2 is a
member account, not the AWS Organizations payer -- confirmed via
`aws organizations describe-organization` (the payer is a separate account), so there is no
single consolidated CE call across both.

AA-998: acc2 and acc3 are the only ecosystem accounts. The former LLM fallback account is no
longer fetched; its historical snapshot rows stay in shared.cost_explorer_snapshot and are
labelled RETIRED_ACCOUNT_KEY on read.

Distinct session cache from bedrock_satellite.py's (different role, different ExternalId) --
does NOT reuse or modify that module's cache dicts.
"""
from __future__ import annotations

import json
import os
import re
import time
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Optional

import asyncpg
import boto3
import structlog
from botocore.exceptions import BotoCoreError, ClientError

from shared.aws_client import bronze
from shared.llm_client.bedrock_satellite import ACC3_ACCOUNT_ID

logger = structlog.get_logger()

# ---------------------------------------------------------------- config
# AA-902 — account IDs are not written here (public repo): acc3 comes from bedrock_satellite.py
# (task env BEDROCK_ACCT_PRIMARY); acc2 is this task's own account.
ACC3_ROLE_ARN = f"arn:aws:iam::{ACC3_ACCOUNT_ID}:role/AA3-CostExplorer-Reader"
ACC3_EXTERNAL_ID = "aa623-satellite-cost-explorer-acc3"

# The accounts a Cost Explorer check always fetches (AA-998: acc2 + acc3); AA-1279 adds the LLM serving account when its
# Cost Explorer reader is configured (fetch_accounts).
FETCH_ACCOUNTS = ("acc2", "acc3")
# AA-1279: the bill reader key of the account that serves Bedrock since AA-1095 (BILL_ACCOUNTS / _BILL_READERS below).
SERVING_READER = "llm_serving"
# account_key() of a stored row whose account is neither acc2, acc3 nor a live Bedrock satellite of the registry
# (AA-1127): the history of the LLM fallback account retired in AA-998, still shown on the admin cost pages.
RETIRED_ACCOUNT_KEY = "retired"


def acc2_account_id() -> str:
    """acc2 is the account this ECS task runs in: direct CE call, own task role, no AssumeRole."""
    return bronze.caller_account_id()


def account_key(account_id: str) -> Optional[str]:
    """'acc2' | 'acc3' for a stored account_id; the registry key of a live Bedrock satellite (AA-1127 C2: the account
    that serves Bedrock since AA-1095, matched by its connection's resolved account ID, the same rule
    shared/aws_client/accounts.account_name uses, so the AWS bill tab and the Overview name it alike);
    RETIRED_ACCOUNT_KEY for any other stored account; None when acc2 cannot be resolved. The admin page labels Cost
    Explorer rows with this key, so the frontend needs no account ID (AA-902)."""
    if ACC3_ACCOUNT_ID and account_id == ACC3_ACCOUNT_ID:
        return "acc3"
    try:
        if account_id == acc2_account_id():
            return "acc2"
    except (BotoCoreError, ClientError) as e:  # a label must never fail the read
        logger.warning("cost_explorer_account_key_unresolved", error=str(e)[:200])
        return None
    return satellite_key(account_id) or RETIRED_ACCOUNT_KEY


def satellite_key(account_id: str) -> Optional[str]:
    """AA-1127 (C2): the registry key of the live Bedrock satellite whose account this is, else None. Never raises."""
    from shared.aws_client import accounts   # late: accounts imports the LLM connection registry
    try:
        for key, conn in accounts.satellite_connections().items():
            if account_id and conn.resolved_account_id() == account_id:
                return key
    except Exception as e:  # noqa: BLE001 — a label must never fail the read
        logger.warning("cost_explorer_satellite_key_unresolved", error=str(e)[:200])
    return None


# Cost Explorer is a global (non-regional) API endpoint, but the SDK client still needs a
# region -- us-east-1 is AWS's documented convention for CE, independent of where the app's
# other resources (us-west-1) live.
_CE_REGION = "us-east-1"

_SATELLITE_ACCOUNTS = {
    "acc3": {"role_arn": ACC3_ROLE_ARN, "external_id": ACC3_EXTERNAL_ID, "account_id": ACC3_ACCOUNT_ID},
}

# session cache -- avoid AssumeRole on every call (STS default session 1h).
_cached_sessions: dict[str, boto3.Session] = {}
_cached_session_expiry: dict[str, float] = {}
_SESSION_REFRESH_MARGIN_SECONDS = 300  # refresh 5 min before real expiry


class CostExplorerUnavailable(Exception):
    """Raised on AssumeRole or GetCostAndUsage failure for one account. Caller decides whether
    to skip that account (partial result) or fail the whole check -- see fetch_all_accounts_cost."""
    pass


def _satellite_cfg(account: str) -> Optional[dict[str, str]]:
    """The AssumeRole config of a satellite: a _SATELLITE_ACCOUNTS entry, else an AA-1197 bill reader whose account env
    is set (bill_reader); None for anything else."""
    return _SATELLITE_ACCOUNTS.get(account) or bill_reader(account)


def _get_satellite_session(account: str) -> boto3.Session:
    cfg = _satellite_cfg(account)
    if cfg is None:
        raise ValueError(f"Unknown satellite account: {account!r} (valid: {list(_SATELLITE_ACCOUNTS)})")

    now = time.time()
    cached = _cached_sessions.get(account)
    if cached is not None and now < _cached_session_expiry.get(account, 0.0):
        return cached

    sts = boto3.client("sts")  # uses the current ECS task role identity (acc2)
    try:
        resp = sts.assume_role(
            RoleArn=cfg["role_arn"],
            RoleSessionName=f"aa-cis-ecs-ce-{account}-{int(now)}",
            ExternalId=cfg["external_id"],
            DurationSeconds=3600,
        )
    except ClientError as e:
        raise CostExplorerUnavailable(f"AssumeRole to CE satellite ({account}) failed: {e}") from e

    creds = resp["Credentials"]
    session = boto3.Session(
        aws_access_key_id=creds["AccessKeyId"],
        aws_secret_access_key=creds["SecretAccessKey"],
        aws_session_token=creds["SessionToken"],
    )
    _cached_sessions[account] = session
    _cached_session_expiry[account] = creds["Expiration"].timestamp() - _SESSION_REFRESH_MARGIN_SECONDS
    return session


def _get_ce_client(account: str):
    """account: "acc2" | "acc3" | an AA-1197 bill reader key (bill_reader). acc2 uses the ECS task's own credentials
    directly (no AssumeRole -- it already has ce:GetCostAndUsage on its own task role, AA-623 PR #68)."""
    if account == "acc2":
        return boto3.client("ce", region_name=_CE_REGION)
    session = _get_satellite_session(account)
    return session.client("ce", region_name=_CE_REGION)


# AA-1002 (S10): CE record types that are usage itself (gross); every other type (Credit, Refund, Tax, Fee, ...)
# adjusts it. Without a RECORD_TYPE split a service's UnblendedCost nets credits in: an account billed against a
# promotional credit shows about $0 (or less, after a refund) for a day of real use.
USAGE_RECORD_TYPES = frozenset({"Usage", "DiscountedUsage", "SavingsPlanCoveredUsage"})


# AA-1279: the SERVICE line of first-party Bedrock usage. Its usage types include the Guardrail policy units (the CRM's
# scrub, e.g. "<region>-Guardrail-SensitiveInformationPolicyPaidUnitsConsumed"), which are not model spend; the check
# keeps that line's gross usage per usage type in ``raw.usage_types`` (one more request per account, only when the line
# has usage in the window).
BEDROCK_SERVICE = "Amazon Bedrock"
GUARDRAIL_USAGE_MARK = "guardrail"


def _raw_dict(raw: Any) -> Optional[dict]:
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return None
    return raw if isinstance(raw, dict) else None


def guardrail_usage(raw: Any) -> Optional[float]:
    """The Guardrail part of a stored "Amazon Bedrock" row's gross usage (usage types naming a Guardrail), or None when
    the row was fetched without the usage-type split (AA-1279). Accepts the jsonb as text or a dict."""
    raw = _raw_dict(raw)
    types = raw.get("usage_types") if raw else None
    if not isinstance(types, dict):
        return None
    return sum(float(v) for k, v in types.items() if GUARDRAIL_USAGE_MARK in str(k).lower())


def usage_split(raw: Any) -> Optional[dict[str, float]]:
    """{"usage_usd", "adjustments_usd"} of a stored snapshot row's ``raw`` (AA-1002 S10), or None for a row fetched
    before the RECORD_TYPE split (its amount may have credits netted in). Accepts the jsonb as text or a dict."""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return None
    types = raw.get("record_types") if isinstance(raw, dict) else None
    if not isinstance(types, dict):
        return None
    usage = sum(float(v) for k, v in types.items() if k in USAGE_RECORD_TYPES)
    other = sum(float(v) for k, v in types.items() if k not in USAGE_RECORD_TYPES)
    return {"usage_usd": usage, "adjustments_usd": other}


def _count_request(stats: Optional[dict[str, int]]) -> None:
    """AA-1127: one more CE request in ``stats["requests"]`` (the caller's cost line), when the caller asked."""
    if stats is not None:
        stats["requests"] = stats.get("requests", 0) + 1


def fetch_accounts() -> tuple[str, ...]:
    """The accounts a Cost Explorer check fetches: acc2, acc3 and (AA-1279) the LLM serving account when its reader
    role's account env var is set (bill_reader)."""
    return FETCH_ACCOUNTS + ((SERVING_READER,) if bill_reader(SERVING_READER) else ())


def _fetch_account_id(account: str) -> str:
    if account == "acc2":
        return acc2_account_id()
    if account not in (*FETCH_ACCOUNTS, SERVING_READER):
        raise ValueError(f"Unknown Cost Explorer account: {account!r} (valid: {list(fetch_accounts())})")
    cfg = _satellite_cfg(account)
    if not cfg or not cfg.get("account_id"):
        raise CostExplorerUnavailable(f"Cost Explorer account {account}: its account ID is not configured")
    return cfg["account_id"]


def _linked(account_id: str) -> dict[str, Any]:
    """The LINKED_ACCOUNT filter on the account itself: the LLM serving account is the payer of the LLM fallback account
    and sees its costs too; a member or standalone account's own view holds itself only (the filter changes nothing)."""
    return {"Dimensions": {"Key": "LINKED_ACCOUNT", "Values": [account_id]}}


def _bedrock_usage_types(client: Any, start_date: str, end_date: str, account_id: str,
                         stats: Optional[dict[str, int]]) -> dict[str, dict[str, float]]:
    """{day: {usage type: gross usage USD}} of the "Amazon Bedrock" line (AA-1279), every page."""
    kwargs: dict[str, Any] = {
        "TimePeriod": {"Start": start_date, "End": end_date},
        "Granularity": "DAILY",
        "Metrics": ["UnblendedCost"],
        "GroupBy": [{"Type": "DIMENSION", "Key": "USAGE_TYPE"}],
        "Filter": {"And": [_linked(account_id),
                           {"Dimensions": {"Key": "SERVICE", "Values": [BEDROCK_SERVICE]}},
                           {"Dimensions": {"Key": "RECORD_TYPE", "Values": sorted(USAGE_RECORD_TYPES)}}]},
    }
    out: dict[str, dict[str, float]] = {}
    while True:
        _count_request(stats)
        resp = client.get_cost_and_usage(**kwargs)
        for rbt in resp.get("ResultsByTime", []):
            day = out.setdefault(rbt["TimePeriod"]["Start"], {})
            for group in rbt.get("Groups", []):
                keys = group.get("Keys") or []
                amount = group.get("Metrics", {}).get("UnblendedCost", {}).get("Amount")
                if not keys or amount is None:
                    continue
                day[keys[0]] = round(day.get(keys[0], 0.0) + float(amount), 10)
        token = resp.get("NextPageToken")
        if not token:
            return out
        kwargs["NextPageToken"] = token


def _fetch_one_account_cost(account: str, start_date: str, end_date: str,
                            stats: Optional[dict[str, int]] = None) -> list[dict[str, Any]]:
    """One ce:GetCostAndUsage call for one account, grouped by SERVICE and RECORD_TYPE (AA-1002 S10). Returns one row
    per (day, service) ready for record_snapshot(): ``amount_usd`` is the service's UnblendedCost summed over its
    record types, i.e. the same net figure as before the split (the Cost page is unchanged), and ``raw.record_types``
    keeps the amount of each record type, so a reader can tell usage from credits and refunds (``usage_split``).
    Raises CostExplorerUnavailable on failure -- caller in fetch_all_accounts_cost() decides whether to skip this
    account or propagate. ``stats`` (AA-1127): when given, ``stats["requests"]`` counts the CE requests made (pages
    included, ~$0.01 each)."""
    account_id = _fetch_account_id(account)
    # DAILY x GroupBy SERVICE paginates on longer ranges (NextPageToken) -- without the loop a
    # 30/90-day fetch silently drops every day after the first page.
    results_by_time: list[dict[str, Any]] = []
    try:
        client = _get_ce_client(account)
        kwargs: dict[str, Any] = {
            "TimePeriod": {"Start": start_date, "End": end_date},
            "Granularity": "DAILY",
            "Metrics": ["UnblendedCost"],
            "GroupBy": [{"Type": "DIMENSION", "Key": "SERVICE"}, {"Type": "DIMENSION", "Key": "RECORD_TYPE"}],
            "Filter": _linked(account_id),
        }
        while True:
            _count_request(stats)
            resp = client.get_cost_and_usage(**kwargs)
            results_by_time.extend(resp.get("ResultsByTime", []))
            token = resp.get("NextPageToken")
            if not token:
                break
            kwargs["NextPageToken"] = token
    except ClientError as e:
        raise CostExplorerUnavailable(f"GetCostAndUsage failed for {account} ({account_id}): {e}") from e

    # One row per (day, service), summed over its record types -- aggregated across every page, since one service's
    # Usage and Credit groups of a day may come back on different pages.
    merged: dict[tuple[str, str], dict[str, Any]] = {}
    for result_by_time in results_by_time:
        period_start = result_by_time["TimePeriod"]["Start"]
        period_end = result_by_time["TimePeriod"]["End"]
        for group in result_by_time.get("Groups", []):
            keys = group.get("Keys") or []
            service = keys[0] if keys else "Unknown"
            metric = group.get("Metrics", {}).get("UnblendedCost", {})
            amount = metric.get("Amount")
            if amount is None:
                continue
            row = merged.setdefault((period_start, service), {
                "account_id": account_id,
                "service": service,
                "period_start": period_start,
                "period_end": period_end,
                "amount_usd": 0.0,
                "unit": metric.get("Unit", "USD"),
                "raw": {"Keys": [service], "record_types": {}},
            })
            row["amount_usd"] += float(amount)
            if len(keys) > 1:
                types = row["raw"]["record_types"]
                types[keys[1]] = round(types.get(keys[1], 0.0) + float(amount), 10)
            else:  # a group without a record type: the split of this row is unknown
                row["raw"]["record_types_complete"] = False
    rows = list(merged.values())
    for row in rows:
        row["amount_usd"] = round(row["amount_usd"], 10)
        if row["raw"].pop("record_types_complete", True) is False:
            row["raw"].pop("record_types")
    _add_usage_types(client, rows, start_date, end_date, account, account_id, stats)
    return rows


def _add_usage_types(client: Any, rows: list[dict[str, Any]], start_date: str, end_date: str, account: str,
                     account_id: str, stats: Optional[dict[str, int]]) -> None:
    """AA-1279: ``raw.usage_types`` on each "Amazon Bedrock" row, from one more request, only when that line has usage
    in the window. A failure leaves the rows without the split (the reconciliation then treats Guardrail as
    unknown)."""
    bedrock = [r for r in rows if r["service"] == BEDROCK_SERVICE]
    if not any((usage_split(r["raw"]) or {}).get("usage_usd", 0.0) > 0 for r in bedrock):
        for r in bedrock:          # no first-party usage in the window: no Guardrail part either
            r["raw"]["usage_types"] = {}
        return
    try:
        by_day = _bedrock_usage_types(client, start_date, end_date, account_id, stats)
    except (ClientError, BotoCoreError) as e:
        logger.warning("cost_explorer_usage_types_failed", account=account, error=str(e)[:300])
        return
    for r in bedrock:
        r["raw"]["usage_types"] = by_day.get(r["period_start"], {})


def fetch_all_accounts_cost(start_date: str, end_date: str, *,
                            stats: Optional[dict[str, int]] = None) -> dict[str, Any]:
    """Fetch Cost Explorer data for each account of fetch_accounts() independently (no single consolidated call --
    acc2 is not the Organizations payer, see module docstring). A failure on one satellite
    account (e.g. AssumeRole not yet applied) does NOT fail the whole check -- that account's
    rows are simply omitted and listed under "errors", same partial-result philosophy as
    admin_llm_ops.py's per-stage config reads. Raises only if ALL accounts fail.

    start_date/end_date: 'YYYY-MM-DD' strings, CE's TimePeriod format (End is exclusive). ``stats`` (AA-1127, the
    daily refresh's cost line): when given, ``stats["requests"]`` counts every CE request made, failed accounts
    included.
    """
    rows: list[dict[str, Any]] = []
    errors: dict[str, str] = {}
    accounts = fetch_accounts()
    for account in accounts:
        try:
            if stats is None:
                rows.extend(_fetch_one_account_cost(account, start_date, end_date))
            else:
                rows.extend(_fetch_one_account_cost(account, start_date, end_date, stats=stats))
        except CostExplorerUnavailable as e:
            logger.warning("cost_explorer_account_fetch_failed", account=account, error=str(e))
            errors[account] = str(e)

    if len(errors) == len(accounts):
        raise CostExplorerUnavailable(f"Cost Explorer fetch failed for all accounts: {errors}")

    return {"rows": rows, "errors": errors}


# ---------------------------------------------------------------- DB persistence
_INSERT_SQL = """
    INSERT INTO shared.cost_explorer_snapshot
        (account_id, service, period_start, period_end, amount_usd, unit, raw)
    VALUES ($1, $2, $3, $4, $5, $6, $7::jsonb)
"""

# Snapshots accumulate (every check inserts a fresh batch), and overlapping checks cover the same
# days -- the most recent fetch of a given (account, service, day) wins, since CE revises the
# latest ~24-48h upward as usage finalizes.
_RANGE_ROWS_SQL = """
    SELECT DISTINCT ON (account_id, service, period_start)
           account_id, service, period_start, amount_usd, fetched_at
      FROM shared.cost_explorer_snapshot
     WHERE period_start >= $1 AND period_start < $2
     ORDER BY account_id, service, period_start, fetched_at DESC
"""


def is_bedrock_service(service: str) -> bool:
    """CE splits Bedrock spend across several SERVICE line items: 'Amazon Bedrock' plus one per
    Marketplace model ('Claude Sonnet 4.6 (Amazon Bedrock Edition)', 'Cohere Embed 4 Model
    (Amazon Bedrock Edition)', 'Palmyra X5 (Amazon Bedrock Edition)', ...) -- all contain
    'Bedrock'. Everything else (ECS, RDS, ELB, ...) is infra, not LLM spend."""
    return "bedrock" in service.lower()


def _to_date(value: Any) -> date:
    """CE's ResultsByTime gives period start/end as 'YYYY-MM-DD' strings -- asyncpg's date
    codec requires an actual date object (calls .toordinal() on it), it does not parse
    strings itself. record_snapshot() rows may already carry a date (e.g. re-inserted from a
    prior read) or a string (fresh from _fetch_one_account_cost) -- accept both."""
    if isinstance(value, date):
        return value
    return datetime.strptime(value, "%Y-%m-%d").date()


async def record_snapshot(pool: asyncpg.Pool, rows: list[dict[str, Any]]) -> int:
    """Insert one batch of Cost Explorer rows (same fetched_at for the whole batch, via
    now() default -- inserted in one transaction so a partial-write batch cannot happen).
    Returns the number of rows written. Empty `rows` is a no-op (0 written), not an error --
    e.g. every account failed to fetch but the caller chose to record errors elsewhere."""
    if not rows:
        return 0
    async with pool.acquire() as conn:
        async with conn.transaction():
            for row in rows:
                await conn.execute(
                    _INSERT_SQL,
                    row["account_id"], row["service"],
                    _to_date(row["period_start"]), _to_date(row["period_end"]),
                    row["amount_usd"], row["unit"], json.dumps(row.get("raw")),
                )
    logger.info("cost_explorer_snapshot_written", row_count=len(rows))
    return len(rows)


async def read_cost_range(pool: asyncpg.Pool, start: date, end_exclusive: date) -> Optional[dict[str, Any]]:
    """Stored CE cost for days in [start, end_exclusive), newest fetch per (account, service, day),
    split into Bedrock (LLM) vs other (infra) per account. None if no stored day falls in range.

    `covered_from`/`covered_to` are the first/last day actually present -- when they don't span
    the requested range, the caller should fetch that range from AWS first (a check only stores
    the window it was asked for)."""
    async with pool.acquire() as conn:
        db_rows = await conn.fetch(_RANGE_ROWS_SQL, start, end_exclusive)
    if not db_rows:
        return None

    accounts: dict[str, dict[str, Any]] = {}
    services: dict[tuple[str, str], float] = {}
    for r in db_rows:
        amount = float(r["amount_usd"])
        acc = accounts.setdefault(r["account_id"], {"account_id": r["account_id"], "total_usd": 0.0,
                                                      "bedrock_usd": 0.0, "other_usd": 0.0})
        acc["total_usd"] += amount
        acc["bedrock_usd" if is_bedrock_service(r["service"]) else "other_usd"] += amount
        key = (r["account_id"], r["service"])
        services[key] = services.get(key, 0.0) + amount

    keys = {a: account_key(a) for a in accounts}  # AA-902: the page labels rows by key, not by ID
    for acc in accounts.values():
        for k in ("total_usd", "bedrock_usd", "other_usd"):
            acc[k] = round(acc[k], 4)
        acc["account_key"] = keys[acc["account_id"]]
    service_rows = sorted(
        ({"account_id": a, "account_key": keys[a], "service": s, "amount_usd": round(v, 4),
          "is_bedrock": is_bedrock_service(s)}
         for (a, s), v in services.items()),
        key=lambda x: -x["amount_usd"],
    )
    return {
        "accounts": sorted(accounts.values(), key=lambda x: -x["total_usd"]),
        "services": service_rows,
        "total_usd": round(sum(a["total_usd"] for a in accounts.values()), 4),
        "bedrock_usd": round(sum(a["bedrock_usd"] for a in accounts.values()), 4),
        "covered_from": min(r["period_start"] for r in db_rows).isoformat(),
        "covered_to": max(r["period_start"] for r in db_rows).isoformat(),
        "fetched_at": max(r["fetched_at"] for r in db_rows).isoformat(),
    }


# ---------------------------------------------------------------- AA-884: acc2 cost by App tag
# One GetCostAndUsage call on acc2 (the only account whose resources carry the App cost-allocation tag; acc3
# is the LLM satellite, attributed from shared.llm_call_log instead), DAILY, grouped by TAG App and SERVICE. CE returns
# the tag group key as "App$<value>"; "App$" (empty value) is untagged spend. Same ~$0.01 per request as above
# (pagination pages are further requests). Stored in shared.cost_explorer_app_snapshot (CIS 248).
APP_TAG_KEY = "App"
CE_REQUEST_COST_USD = 0.01


def strip_app_tag(key: str) -> str:
    """'App$cis' -> 'cis'; 'App$' -> '' (untagged). A key without the prefix is returned unchanged."""
    prefix = f"{APP_TAG_KEY}$"
    return key[len(prefix):] if key.startswith(prefix) else key


def fetch_acc2_cost_by_app(start_date: str, end_date: str) -> dict[str, Any]:
    """acc2 UnblendedCost per (day, App tag, service) for [start_date, end_date) ('YYYY-MM-DD', End exclusive).

    Returns {"rows": [...], "requests": n}; rows are ready for record_app_snapshot(). Raises CostExplorerUnavailable
    on any AWS error (the caller keeps its stored data)."""
    results_by_time: list[dict[str, Any]] = []
    requests = 0
    try:
        client = _get_ce_client("acc2")
        kwargs: dict[str, Any] = {
            "TimePeriod": {"Start": start_date, "End": end_date},
            "Granularity": "DAILY",
            "Metrics": ["UnblendedCost"],
            "GroupBy": [{"Type": "TAG", "Key": APP_TAG_KEY}, {"Type": "DIMENSION", "Key": "SERVICE"}],
        }
        while True:
            resp = client.get_cost_and_usage(**kwargs)
            requests += 1
            results_by_time.extend(resp.get("ResultsByTime", []))
            token = resp.get("NextPageToken")
            if not token:
                break
            kwargs["NextPageToken"] = token
    except (ClientError, BotoCoreError, CostExplorerUnavailable) as e:
        raise CostExplorerUnavailable(f"GetCostAndUsage by App tag failed for acc2: {e}") from e

    acc2_id = acc2_account_id()
    rows: list[dict[str, Any]] = []
    for rbt in results_by_time:
        period_start, period_end = rbt["TimePeriod"]["Start"], rbt["TimePeriod"]["End"]
        for group in rbt.get("Groups", []):
            keys = group.get("Keys") or []
            tag = strip_app_tag(keys[0]) if keys else ""
            service = keys[1] if len(keys) > 1 else "Unknown"
            metric = group.get("Metrics", {}).get("UnblendedCost", {})
            amount = metric.get("Amount")
            if amount is None:
                continue
            rows.append({"account_id": acc2_id, "app_tag": tag, "service": service,
                         "period_start": period_start, "period_end": period_end,
                         "amount_usd": float(amount), "unit": metric.get("Unit", "USD")})
    return {"rows": rows, "requests": requests}


_APP_INSERT_SQL = """
    INSERT INTO shared.cost_explorer_app_snapshot
        (account_id, app_tag, service, period_start, period_end, amount_usd, unit)
    VALUES ($1, $2, $3, $4, $5, $6, $7)
"""

# Newest fetch per (account, tag, service, day): CE revises the last ~24-48 h upward, like the SERVICE snapshot.
_APP_RANGE_ROWS_SQL = """
    SELECT DISTINCT ON (account_id, app_tag, service, period_start)
           account_id, app_tag, service, period_start, amount_usd, fetched_at
      FROM shared.cost_explorer_app_snapshot
     WHERE period_start >= $1 AND period_start < $2
     ORDER BY account_id, app_tag, service, period_start, fetched_at DESC
"""


async def record_app_snapshot(pool: asyncpg.Pool, rows: list[dict[str, Any]]) -> int:
    """Insert one batch (one transaction, one fetched_at via now()). Empty rows: 0, no-op."""
    if not rows:
        return 0
    args = [(r["account_id"], r["app_tag"], r["service"], _to_date(r["period_start"]), _to_date(r["period_end"]),
             r["amount_usd"], r["unit"]) for r in rows]
    async with pool.acquire() as conn:
        async with conn.transaction():
            await conn.executemany(_APP_INSERT_SQL, args)
    logger.info("cost_explorer_app_snapshot_written", row_count=len(rows))
    return len(rows)


async def read_app_cost_range(pool: asyncpg.Pool, start: date, end_exclusive: date) -> Optional[dict[str, Any]]:
    """Stored acc2 cost per App tag for days in [start, end_exclusive): {"tags": {tag: {"total_usd", "bedrock_usd",
    "services": [{"service", "amount_usd", "is_bedrock"}]}}, "total_usd", "covered_from", "covered_to",
    "fetched_at" (newest), "oldest_fetched_at", "day_fetched_at": {day ISO: newest fetched_at ISO of that day}}.
    None when no stored day falls in the range."""
    async with pool.acquire() as conn:
        db_rows = await conn.fetch(_APP_RANGE_ROWS_SQL, start, end_exclusive)
    if not db_rows:
        return None
    tags: dict[str, dict[str, Any]] = {}
    per_service: dict[tuple[str, str], float] = {}
    day_fetched: dict[date, datetime] = {}
    for r in db_rows:
        d = r["period_start"]
        if d not in day_fetched or r["fetched_at"] > day_fetched[d]:
            day_fetched[d] = r["fetched_at"]
        amount = float(r["amount_usd"])
        t = tags.setdefault(r["app_tag"], {"total_usd": 0.0, "bedrock_usd": 0.0})
        t["total_usd"] += amount
        if is_bedrock_service(r["service"]):
            t["bedrock_usd"] += amount
        per_service[(r["app_tag"], r["service"])] = per_service.get((r["app_tag"], r["service"]), 0.0) + amount
    for tag, t in tags.items():
        t["total_usd"] = round(t["total_usd"], 4)
        t["bedrock_usd"] = round(t["bedrock_usd"], 4)
        t["services"] = sorted(
            ({"service": s, "amount_usd": round(v, 4), "is_bedrock": is_bedrock_service(s)}
             for (tg, s), v in per_service.items() if tg == tag),
            key=lambda x: -x["amount_usd"])
    return {
        "tags": tags,
        "total_usd": round(sum(t["total_usd"] for t in tags.values()), 4),
        "covered_from": min(r["period_start"] for r in db_rows).isoformat(),
        "covered_to": max(r["period_start"] for r in db_rows).isoformat(),
        "fetched_at": max(r["fetched_at"] for r in db_rows).isoformat(),
        "oldest_fetched_at": min(r["fetched_at"] for r in db_rows).isoformat(),
        "day_fetched_at": {d.isoformat(): f.isoformat() for d, f in sorted(day_fetched.items())},
    }


# ---------------------------------------------------------------- AA-1197: the monthly bill of an account
# A month's bill as Cost Explorer reports it: MONTHLY UnblendedCost + NetUnblendedCost, two requests per account
# (GroupBy is ONE list of at most two entries): SERVICE x RECORD_TYPE, then BILLING_ENTITY x RECORD_TYPE. Each
# ResultsByTime of a MONTHLY request is one month with its own ``Estimated`` flag, so one period covering several months
# costs the same two requests (pages included, ~$0.01 each). Amounts stay Decimal at Cost Explorer precision (stored
# numeric(20,10)).
#
# BILL_ACCOUNTS maps the logical account key a bill is stored under (shared.aws_bill_month.account_key, never an ID) to
# the Cost Explorer client of this module: "acc2" = this task's own account, "acc3" = the _SATELLITE_ACCOUNTS
# AssumeRole, and a key of _BILL_READERS (slice 2) = an AssumeRole into that account's Cost Explorer reader role
# (AA-CIS-Infra), its ARN built at run time from the task's account env var (never an ID in this public repo). A reader
# whose env var is empty or not a 12-digit ID is not configured: the bill job lists it as such and asks nothing.
BILL_ACCOUNTS: dict[str, Optional[str]] = {
    "infra": "acc2",
    "llm_fallback": "acc3",
    "llm_serving": "llm_serving",
    "management": "management",
}
# key -> (account env var, reader role name, ExternalId). The LLM-serving account's role may also read invoices
# (invoicing:ListInvoiceSummaries / GetInvoicePDF, a later slice); the management account's reads Cost Explorer only.
_BILL_READERS: dict[str, tuple[str, str, str]] = {
    "llm_serving": ("BEDROCK_ACCT_PAYER", "AA1-CostExplorer-Reader", "aa1197-cost-reader-acc1"),
    "management": ("AWS_MGMT_ACCOUNT_ID", "AA4-CostExplorer-Reader", "aa1197-cost-reader-mgmt"),
}
_TWELVE_DIGITS = re.compile(r"^[0-9]{12}$")
BILL_DIMENSIONS = (("service", "SERVICE"), ("billing_entity", "BILLING_ENTITY"))
MARKETPLACE_ENTITY = "AWS Marketplace"
TAX_RECORD_TYPE, CREDIT_RECORD_TYPE, REFUND_RECORD_TYPE = "Tax", "Credit", "Refund"
_BILL_METRICS = ("UnblendedCost", "NetUnblendedCost")


class BillAccountNotConfigured(ValueError):
    """The logical account has no Cost Explorer reader yet (unknown key, or its account env var is not set)."""


def bill_reader(account_key: str) -> Optional[dict[str, str]]:
    """{"role_arn", "external_id", "account_id"} of a slice-2 bill reader, read from the task env at call time; None
    when the key has no reader or its env var is empty / not a 12-digit ID."""
    spec = _BILL_READERS.get(account_key)
    if spec is None:
        return None
    env, role, external_id = spec
    account_id = (os.environ.get(env) or "").strip()
    if not _TWELVE_DIGITS.match(account_id):
        return None
    return {"role_arn": f"arn:aws:iam::{account_id}:role/{role}", "external_id": external_id, "account_id": account_id}


def bill_source(account_key: str) -> str:
    """The Cost Explorer client key of a bill account; BillAccountNotConfigured when it has none (or is unknown)."""
    source = BILL_ACCOUNTS.get(account_key)
    if source is None or (source != "acc2" and _satellite_cfg(source) is None):
        raise BillAccountNotConfigured(account_key)
    return source


def bill_account_id(account_key: str) -> Optional[str]:
    """The 12-digit ID of a bill account (runtime: STS / task env), None when unknown. The page shows it, and every bill
    request filters LINKED_ACCOUNT on it."""
    source = BILL_ACCOUNTS.get(account_key)
    if source == "acc2":
        return acc2_account_id()
    cfg = _satellite_cfg(source) if source else None
    value = (cfg or {}).get("account_id") or ""
    return value if _TWELVE_DIGITS.match(value) else None


def _month_start(d: date) -> date:
    return d.replace(day=1)


def _next_month(d: date) -> date:
    return (d.replace(day=28) + timedelta(days=4)).replace(day=1)


def bill_period(first_month: date, last_month: date, today: date) -> tuple[date, date]:
    """[start, end) of a MONTHLY request covering first_month..last_month: end = min(the 1st after last_month,
    tomorrow), as platform_cost.month_window. ValueError when the period is empty (a month after the current one)."""
    start, end = _month_start(first_month), min(_next_month(_month_start(last_month)), today + timedelta(days=1))
    if not start < end:
        raise ValueError(f"no billable day between {start} and {end}")
    return start, end


def _amount(metrics: dict, name: str) -> Decimal:
    raw = (metrics.get(name) or {}).get("Amount")
    try:
        return Decimal(str(raw)) if raw is not None else Decimal(0)
    except InvalidOperation:
        return Decimal(0)


def parse_bill_results(dimension: str, results_by_time: list[dict[str, Any]]) -> dict[date, dict[str, Any]]:
    """{month: {"estimated", "lines": {(key, record_type): {"unblended", "net_unblended", "estimated"}}}} of the
    ResultsByTime of one MONTHLY request grouped by <dimension> x RECORD_TYPE, every page merged (one group of a month
    may come back on two pages: summed)."""
    out: dict[date, dict[str, Any]] = {}
    for rbt in results_by_time:
        month = _month_start(_to_date(rbt["TimePeriod"]["Start"]))
        estimated = bool(rbt.get("Estimated", False))
        entry = out.setdefault(month, {"estimated": False, "lines": {}})
        entry["estimated"] = entry["estimated"] or estimated
        for group in rbt.get("Groups", []) or []:
            keys = group.get("Keys") or []
            key = keys[0] if keys and keys[0] else "Unknown"
            record_type = keys[1] if len(keys) > 1 and keys[1] else "Unknown"
            metrics = group.get("Metrics", {}) or {}
            line = entry["lines"].setdefault((key, record_type), {
                "unblended": Decimal(0), "net_unblended": Decimal(0), "estimated": estimated})
            line["unblended"] += _amount(metrics, "UnblendedCost")
            line["net_unblended"] += _amount(metrics, "NetUnblendedCost")
            line["estimated"] = line["estimated"] or estimated
    return out


def _bill_request(client: Any, start: date, end: date, ce_key: str, stats: Optional[dict[str, int]],
                  linked_account: str) -> list[dict]:
    """One MONTHLY request, every page. ``linked_account``: the account itself. An organization's payer (the LLM-serving
    account pays for the LLM fallback account; the management account for the company accounts) sees its linked
    accounts' costs in its own Cost Explorer, so every bill request filters LINKED_ACCOUNT on the account's own ID: a
    bill counts its account only (a member account's own Cost Explorer holds itself only; the filter changes nothing
    there)."""
    kwargs: dict[str, Any] = {
        "TimePeriod": {"Start": start.isoformat(), "End": end.isoformat()},
        "Granularity": "MONTHLY",
        "Metrics": list(_BILL_METRICS),
        "GroupBy": [{"Type": "DIMENSION", "Key": ce_key}, {"Type": "DIMENSION", "Key": "RECORD_TYPE"}],
        "Filter": {"Dimensions": {"Key": "LINKED_ACCOUNT", "Values": [linked_account]}},
    }
    results: list[dict] = []
    while True:
        _count_request(stats)
        resp = client.get_cost_and_usage(**kwargs)
        results.extend(resp.get("ResultsByTime", []))
        token = resp.get("NextPageToken")
        if not token:
            return results
        kwargs["NextPageToken"] = token


def merge_bill_dimensions(parsed: dict[str, dict[date, dict[str, Any]]]) -> dict[date, dict[str, Any]]:
    """The two parsed groupings -> {month: {"month", "estimated", "lines": [line rows]}}; a line row is
    {"dimension", "service", "billing_entity", "record_type", "unblended", "net_unblended", "estimated"}, sorted."""
    months: dict[date, dict[str, Any]] = {}
    for dimension, by_month in parsed.items():
        for month, entry in by_month.items():
            bill = months.setdefault(month, {"month": month, "estimated": False, "lines": []})
            bill["estimated"] = bill["estimated"] or entry["estimated"]
            for (key, record_type), v in entry["lines"].items():
                bill["lines"].append({
                    "dimension": dimension,
                    "service": key if dimension == "service" else None,
                    "billing_entity": key if dimension == "billing_entity" else None,
                    "record_type": record_type, "unblended": v["unblended"], "net_unblended": v["net_unblended"],
                    "estimated": v["estimated"]})
    for bill in months.values():
        bill["lines"].sort(key=lambda r: (r["dimension"], r["service"] or r["billing_entity"] or "", r["record_type"]))
    return months


def fetch_month_bills(account_key: str, first_month: date, last_month: date, *, today: Optional[date] = None,
                      stats: Optional[dict[str, int]] = None) -> dict[date, dict[str, Any]]:
    """The bills of first_month..last_month of one logical account (BILL_ACCOUNTS), two MONTHLY requests (pages
    followed). Raises BillAccountNotConfigured, ValueError (an empty period) and CostExplorerUnavailable (AWS error;
    its text names the account, so the caller logs it and reports only the class). ``stats["requests"]`` counts every
    request made, failed ones included."""
    source = bill_source(account_key)
    start, end = bill_period(first_month, last_month, today or datetime.now(timezone.utc).date())
    parsed: dict[str, dict[date, dict[str, Any]]] = {}
    try:
        account_id = bill_account_id(account_key)
        if account_id is None:   # the LINKED_ACCOUNT filter needs it: never read an unfiltered payer view
            raise CostExplorerUnavailable(f"bill account {account_key}: its account ID cannot be resolved")
        client = _get_ce_client(source)
        for dimension, ce_key in BILL_DIMENSIONS:
            parsed[dimension] = parse_bill_results(
                dimension, _bill_request(client, start, end, ce_key, stats, account_id))
    except (ClientError, BotoCoreError) as e:
        raise CostExplorerUnavailable(f"GetCostAndUsage MONTHLY failed for bill account {account_key}: {e}") from e
    return merge_bill_dimensions(parsed)


def fetch_month_bill(account_key: str, month: date, *, today: Optional[date] = None,
                     stats: Optional[dict[str, int]] = None) -> dict[str, Any]:
    """One month's bill of one logical account (see fetch_month_bills); a month with no spend has no lines."""
    month = _month_start(month)
    bills = fetch_month_bills(account_key, month, month, today=today, stats=stats)
    return bills.get(month) or {"month": month, "estimated": True, "lines": []}


def bill_totals(lines: list[dict[str, Any]]) -> dict[str, Any]:
    """The totals of a bill from its lines: unblended / net from the service lines (by record type: tax, credit,
    refund), marketplace from the billing-entity lines of AWS Marketplace; ``groupings_gap`` = |sum of the service
    lines - sum of the billing-entity lines| (both cover the same spend; a gap above a cent is worth a look)."""
    service = [r for r in lines if r["dimension"] == "service"]
    entity = [r for r in lines if r["dimension"] == "billing_entity"]

    def total(rows: list[dict[str, Any]], field: str = "unblended") -> Decimal:
        return sum((Decimal(r[field]) for r in rows), Decimal(0))

    return {
        "unblended_total": total(service),
        "net_unblended_total": total(service, "net_unblended"),
        "tax_total": total([r for r in service if r["record_type"] == TAX_RECORD_TYPE]),
        "credit_total": total([r for r in service if r["record_type"] == CREDIT_RECORD_TYPE]),
        "refund_total": total([r for r in service if r["record_type"] == REFUND_RECORD_TYPE]),
        "marketplace_total": total([r for r in entity if r["billing_entity"] == MARKETPLACE_ENTITY]),
        "groupings_gap": abs(total(service) - total(entity)) if entity else Decimal(0),
    }
