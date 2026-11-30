"""AA-1197 slice 1 (CIS 502) — job kind ``aws_bill_refresh``: the monthly AWS bill of each account of
``cis.spend.aws_bill_accounts`` from Cost Explorer (MONTHLY, by service x record type and by billing entity x record
type), stored in shared.aws_bill_month / shared.aws_bill_line (api/services/aws_bills.py ``refresh``).

Payload: {"trigger": "schedule" | "manual"} refreshes the current month and, until it is final, the previous month;
{"backfill": {"from": "YYYY-MM", "to": "YYYY-MM"}} stores every month of the range once (each final or estimated by the
usual rule; a stored non-zero month is never replaced by a weaker answer: see aws_bills.weak_answer).
{"months": ["YYYY-MM", ...], "correction": true|false} re-fetches given months (with ``correction`` a final month is
updated in place and a closed month gets a new revision, audited as ``aws_bill.revision`` with ``requested_by``; the
API queues a correction for an administrator only).

Queued by the api's ops metrics sampler once per UTC day from the hour of ``cis.spend.ce_daily_refresh_hour_utc`` while
``cis.spend.aws_bill_refresh_enabled`` is on (idempotency key ``aws_bill_refresh:<day>``). Paid: about 0.01 USD per Cost
Explorer request, 2 requests per configured account a run; the estimate is the job's own cost (``shared.job.cost_usd``).
max_attempts 1: a failed paid read is not retried (the next day's run covers it). Background kind, concurrency 1.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Optional

import structlog

from api.services import aws_bills
from api.services import cost_explorer_daily as daily
from shared.aws_client.cost_explorer import CostExplorerUnavailable
from shared.jobs.registry import JobContext, NonRetryable, enqueue, job_kind

logger = structlog.get_logger()

KIND = "aws_bill_refresh"
SCHEDULER = "scheduler:aws-bills"
MAX_PAYLOAD_MONTHS = 24  # technical-constant: payload sanity bound (two years per manual correction run)


def _backfill(raw) -> list[date]:
    if not isinstance(raw, dict):
        raise NonRetryable("backfill must be {\"from\": \"YYYY-MM\", \"to\": \"YYYY-MM\"}")
    try:
        months = aws_bills.backfill_months(aws_bills.parse_month(str(raw.get("from"))),
                                           aws_bills.parse_month(str(raw.get("to"))))
    except ValueError as e:
        raise NonRetryable(f"backfill: {e}")
    if len(months) > MAX_PAYLOAD_MONTHS:
        raise NonRetryable(f"backfill covers at most {MAX_PAYLOAD_MONTHS} months")
    return months


def _months(payload: dict) -> Optional[list[date]]:
    if payload.get("backfill") is not None:
        return _backfill(payload["backfill"])
    raw = payload.get("months")
    if raw is None:
        return None
    if not isinstance(raw, list) or not raw or len(raw) > MAX_PAYLOAD_MONTHS:
        raise NonRetryable(f"months must be a list of 1-{MAX_PAYLOAD_MONTHS} 'YYYY-MM' values")
    try:
        return [aws_bills.parse_month(str(m)) for m in raw]
    except ValueError:
        raise NonRetryable("months must be 'YYYY-MM' values")


@job_kind(KIND, concurrency=1, max_attempts=1, expected_seconds=120, background=True)
async def run(ctx: JobContext) -> dict:
    payload = ctx.payload or {}
    months = _months(payload)
    try:
        summary = await aws_bills.refresh(ctx.pool, datetime.now(timezone.utc).date(), months=months,
                                          correction=bool(payload.get("correction", False)),
                                          actor=str(payload.get("requested_by") or aws_bills.SYSTEM_ACTOR))
    except aws_bills.BillsUnavailable as e:
        raise NonRetryable(str(e))
    except CostExplorerUnavailable:
        # every configured account failed; the server log has the AWS error (it names the account, never in the job)
        raise NonRetryable("Cost Explorer bill reads failed for every account (see the server log)")
    ctx.add_cost(summary["est_cost_usd"])
    result = {"kind": KIND, "trigger": payload.get("trigger", "manual"), **summary}
    ctx.set_result(result)
    return result


def schedule_key(day: date) -> str:
    return f"{KIND}:{day.isoformat()}"


_EXISTS_SQL = "SELECT EXISTS (SELECT 1 FROM shared.job WHERE idempotency_key = $1)"


async def enqueue_daily(pool, now: Optional[datetime] = None) -> tuple[Optional[str], bool, date]:
    """Today's (UTC) run, from the daily Cost Explorer hour on, only with the setting on (idempotent per day)."""
    now = now or datetime.now(timezone.utc)
    today = now.astimezone(timezone.utc).date()
    if not aws_bills.refresh_enabled() or now.astimezone(timezone.utc).hour < daily.run_hour_utc():
        return None, False, today
    key = schedule_key(today)
    if await pool.fetchval(_EXISTS_SQL, key):
        return None, False, today
    job_id, created = await enqueue(pool, KIND, {"trigger": "schedule"}, idempotency_key=key, created_by=SCHEDULER)
    return job_id, created, today


async def sampler_part(pool, kinds: dict, ts: datetime, out: dict) -> None:
    """The ops metrics sampler's part: today's run via :func:`enqueue_daily`, only while the kind is registered. Field
    ``aws_bill_refresh`` when a job was created."""
    if KIND not in kinds:
        return
    job_id, created, day = await enqueue_daily(pool, now=ts)
    if created:
        out["aws_bill_refresh"] = {"job_id": job_id, "day": day.isoformat()}
