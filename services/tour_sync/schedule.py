"""AA-1428 — when an automatic run is due. Asked by the api's ops sampler every five minutes ($0, two small reads).

- after a change: the pipeline finished something after the last run started, and has been quiet for the set minutes;
- nightly: from the set UTC hour, once the pipeline is quiet, when no run started since that hour.

Nothing is queued while the pipeline works (the run would prove nothing) or while a check is queued or running."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Optional

from services.tour_sync.policy import Policy, policy
from services.tour_sync.registry import PIPELINE_KINDS, queue_open

KIND = "tour_sync_check"
SCHEDULE, AFTER_CHANGE, MANUAL = "schedule", "after_change", "manual"
SCHEDULER = "scheduler:tour-sync-check"
LAST_WORK_SQL = """
    SELECT j.finished_at FROM shared.job j WHERE j.finished_at IS NOT NULL AND j.kind = ANY($1::text[])
     ORDER BY j.finished_at DESC LIMIT 1"""
LAST_RUN_SQL = "SELECT max(started_at) FROM shared.tour_sync_run"
ACTIVE_SQL = "SELECT id::text FROM shared.job WHERE kind = $1 AND status IN ('queued', 'running') LIMIT 1"


def due(now: datetime, *, last_work: Optional[datetime], last_run: Optional[datetime], rules: Policy) -> Optional[str]:
    """The trigger of the run that is due, or None. Pure (the queue is empty and no check is active)."""
    if last_work is not None and now - last_work < timedelta(minutes=rules.quiet_minutes):
        return None
    if last_work is not None and (last_run is None or last_work > last_run):
        return AFTER_CHANGE
    tonight = now.replace(hour=rules.nightly_hour_utc, minute=0, second=0, microsecond=0)
    return SCHEDULE if now >= tonight and (last_run is None or last_run < tonight) else None


async def active_job(conn) -> Optional[str]:
    return await conn.fetchval(ACTIVE_SQL, KIND)


async def tick_part(pool, kinds: dict, now: datetime, out: dict) -> None:
    """The ops sampler's part: queue the run that is due. Field ``tour_sync_check`` when one was created."""
    from shared.jobs.registry import enqueue

    if KIND not in kinds:
        return
    async with pool.acquire() as conn:
        if await active_job(conn) or await queue_open(conn):
            return
        trigger = due(now, last_work=await conn.fetchval(LAST_WORK_SQL, list(PIPELINE_KINDS)),
                      last_run=await conn.fetchval(LAST_RUN_SQL), rules=await policy())
        if trigger is None:
            return
        # two api tasks tick during a deploy: one run per ten minutes and trigger at most
        key = f"{KIND}:{trigger}:{now.astimezone(timezone.utc):%Y-%m-%dT%H}:{now.minute // 10}"
        job_id, created = await enqueue(conn, KIND, {"trigger": trigger}, idempotency_key=key, created_by=SCHEDULER)
    if created:
        out[KIND] = {"job_id": job_id, "trigger": trigger}


__all__ = ["AFTER_CHANGE", "KIND", "MANUAL", "SCHEDULE", "active_job", "due", "tick_part"]
