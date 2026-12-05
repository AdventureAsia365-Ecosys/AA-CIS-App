"""shared/aws_client/ce_bedrock_split.py — AA-1279 (S305; root audit S300 section 7.1, D6): the Guardrail part of the
"Amazon Bedrock" Cost Explorer line, for the nightly LLM cost reconciliation (services/llm_cost/reconcile.py).

The SERVICE line of first-party Bedrock usage includes the Guardrail policy units (the CRM's scrub, e.g.
"<region>-Guardrail-SensitiveInformationPolicyPaidUnitsConsumed"), which are not model spend. The Cost Explorer check
(cost_explorer._fetch_one_account_cost) keeps that line's gross usage per usage type in the stored row's
``raw.usage_types`` (one more request per account, only when the line has usage in the window); ``guardrail_usage``
reads it back. Split out of cost_explorer.py (file size ratchet); cost_explorer re-exports the public names.
"""
from __future__ import annotations

import json
from typing import Any, Optional

import structlog
from botocore.exceptions import BotoCoreError, ClientError

logger = structlog.get_logger()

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
    the row was fetched without the usage-type split. Accepts the jsonb as text or a dict."""
    raw = _raw_dict(raw)
    types = raw.get("usage_types") if raw else None
    if not isinstance(types, dict):
        return None
    return sum(float(v) for k, v in types.items() if GUARDRAIL_USAGE_MARK in str(k).lower())


def _bedrock_usage_types(client: Any, start_date: str, end_date: str, account_id: str,
                         stats: Optional[dict[str, int]]) -> dict[str, dict[str, float]]:
    """{day: {usage type: gross usage USD}} of the "Amazon Bedrock" line, every page."""
    from shared.aws_client import cost_explorer as ce

    kwargs: dict[str, Any] = {
        "TimePeriod": {"Start": start_date, "End": end_date},
        "Granularity": "DAILY",
        "Metrics": ["UnblendedCost"],
        "GroupBy": [{"Type": "DIMENSION", "Key": "USAGE_TYPE"}],
        "Filter": {"And": [ce._linked(account_id),
                           {"Dimensions": {"Key": "SERVICE", "Values": [BEDROCK_SERVICE]}},
                           {"Dimensions": {"Key": "RECORD_TYPE", "Values": sorted(ce.USAGE_RECORD_TYPES)}}]},
    }
    out: dict[str, dict[str, float]] = {}
    while True:
        ce._count_request(stats)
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


def add_usage_types(client: Any, rows: list[dict[str, Any]], start_date: str, end_date: str, account: str,
                    account_id: str, stats: Optional[dict[str, int]]) -> None:
    """``raw.usage_types`` on each "Amazon Bedrock" row, from one more request, only when that line has usage
    in the window. A failure leaves the rows without the split (the reconciliation then treats Guardrail as
    unknown)."""
    from shared.aws_client import cost_explorer as ce

    bedrock = [r for r in rows if r["service"] == BEDROCK_SERVICE]
    if not any((ce.usage_split(r["raw"]) or {}).get("usage_usd", 0.0) > 0 for r in bedrock):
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
