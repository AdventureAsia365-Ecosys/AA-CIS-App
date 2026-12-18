"""AA-1428 — when an automatic run is due. Asked by the api's ops sampler every five minutes ($0, two small reads).

- after a change: the pipeline finished something after the last run started, and has been quiet for the set minutes;
- nightly: from the set UTC hour, once the pipeline is quiet, when no run started since that hour;
- overdue: from that hour, also while the pipeline works, when no run started for the set number of hours. Such a run
  ends ``not_ready`` at best, but it is stored, the checks that need no quiet pipeline still run, and Today then shows
  how long nothing has been proved (store.open_summary).

Nothing is queued while a check is queued or running."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Optional

from services.tour_sync.policy import Policy, policy
from services.tour_sync.registry import last_work, queue_open

KIND = "tour_sync_check"
SCHEDULE, AFTER_CHANGE, MANUAL = "schedule", "after_change", "manual"
SCHEDULER = "scheduler:tour-sync-check"
LAST_RUN_SQL = "SELECT max(started_at) FROM shared.tour_sync_run"
ACTIVE_SQL = "SELECT id::text FROM shared.job WHERE kind = $1 AND status IN ('queued', 'running') LIMIT 1"


def due(now: datetime, *, last_work: Optional[datetime], last_run: Optional[datetime], rules: Policy,
        working: bool = False) -> Optional[str]:
    """The trigger of the run that is due, or None. Pure (no check is active). ``working``: tour jobs are at work."""
    tonight = now.replace(hour=rules.nightly_hour_utc, minute=0, second=0, microsecond=0)
    if working or (last_work is not None and now - last_work < timedelta(minutes=rules.quiet_minutes)):
        overdue = last_run is None or now - last_run >= timedelta(hours=rules.max_gap_hours)
        return SCHEDULE if overdue and now >= tonight else None
    if last_work is not None and (last_run is None or last_work > last_run):
        return AFTER_CHANGE
    return SCHEDULE if now >= tonight and (last_run is None or last_run < tonight) else None


async def active_job(conn) -> Optional[str]:
    return await conn.fetchval(ACTIVE_SQL, KIND)


async def queue_now(conn, trigger: str, requested_by: str) -> tuple[str, bool]:
    """Queue one check now unless one is queued or running: (job id, created). Run it in a transaction (the advisory
    lock makes two callers queue one job). Used by "Run now" (MANUAL) and by a person's change that the check must
    prove, such as a chosen tour cover (AFTER_CHANGE, AA-1435)."""
    from shared.jobs.registry import enqueue

    await conn.execute("SELECT pg_advisory_xact_lock(hashtext($1))", KIND)
    job = await active_job(conn)
    if job:
        return job, False
    return await enqueue(conn, KIND, {"trigger": trigger, "requested_by": requested_by[:128]},
                         created_by=requested_by[:128])


async def tick_part(pool, kinds: dict, now: datetime, out: dict) -> None:
    """The ops sampler's part: queue the run that is due. Field ``tour_sync_check`` when one was created."""
    from shared.jobs.registry import enqueue

    if KIND not in kinds:
        return
    async with pool.acquire() as conn:
        if await active_job(conn):
            return
        trigger = due(now, last_work=await last_work(conn), last_run=await conn.fetchval(LAST_RUN_SQL),
                      rules=await policy(), working=bool(await queue_open(conn)))
        if trigger is None:
            return
        # two api tasks tick during a deploy: one run per ten minutes and trigger at most
        key = f"{KIND}:{trigger}:{now.astimezone(timezone.utc):%Y-%m-%dT%H}:{now.minute // 10}"
        job_id, created = await enqueue(conn, KIND, {"trigger": trigger}, idempotency_key=key, created_by=SCHEDULER)
    if created:
        out[KIND] = {"job_id": job_id, "trigger": trigger}


__all__ = ["AFTER_CHANGE", "KIND", "MANUAL", "SCHEDULE", "active_job", "due", "tick_part"]
