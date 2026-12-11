"""AA-1368 (S308) — job kind ``review_assignment_tick``: the daily Review Queue assignment pass.

What it does (``services.quality.review_assignment.daily_pass``): when ``cis.content.review.auto_assign`` is on, every
pending Review Queue row with no reviewer (or a reviewer who can no longer review) goes to the default reviewer
(``cis.content.review.default_reviewer``), due ``cis.content.review.due_days`` later; then, when
``cis.content.review.reminders_enabled`` is on, one admin bell row per reviewer with open rows (how many, late, due
today). AA-1409: first, the Review Queue rows of an older version whose tour has a newer live Master close
(``services.quality.review_expire``; ``cis.content.review.expire_live_days``, 0 = a dry run that counts). Database
only, $0.

Payload: {"trigger": "schedule" | "manual"}. Schedule: queued by the api's ops metrics sampler (:func:`tick_part`,
api/core/ops_metrics_sampler.sample_once) once per ICT day from ``cis.content.review.reminder_hour_ict`` (idempotency
key ``review_assignment_tick:<ICT day>``), so two api tasks during a rolling deploy queue one run. A retry of the same
day writes no second bell row (the reminder insert is deduplicated per reviewer and day) and assigns only what is
still unassigned. concurrency 1, max_attempts 2, background, deploy-gate exempt (monitor lane).
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

import structlog

from shared.jobs.registry import JobContext, NonRetryable, enqueue, job_kind

logger = structlog.get_logger()

KIND = "review_assignment_tick"
SCHEDULER = "scheduler:review-assignment-tick"
TRIGGERS = ("schedule", "manual")
_EXISTS_SQL = "SELECT EXISTS (SELECT 1 FROM shared.job WHERE idempotency_key = $1)"


def schedule_key(day_iso: str) -> str:
    return f"{KIND}:{day_iso}"


async def enqueue_daily(pool, now: Optional[datetime] = None) -> tuple[Optional[str], bool, Optional[str]]:
    """Today's (ICT) run from the reminder hour on (idempotent per ICT day); nothing before the hour."""
    from services.quality import review_assignment as ra

    now = now or datetime.now(timezone.utc)
    if now.astimezone(ra.ICT).hour < ra.reminder_hour_ict():
        return None, False, None
    key = schedule_key(ra.ict_day(now).isoformat())
    if await pool.fetchval(_EXISTS_SQL, key):
        return None, False, key
    job_id, created = await enqueue(pool, KIND, {"trigger": "schedule"}, idempotency_key=key, created_by=SCHEDULER,
                                    max_attempts=2)
    return job_id, created, key


async def tick_part(pool, kinds: dict, now: datetime, out: dict) -> None:
    """The ops metrics sampler's part: today's run, only while the kind is registered and either switch is on, or the
    AA-1409 close of outdated versions is on (``cis.content.review.expire_live_days`` above 0)."""
    from services.quality import review_assignment as ra
    from services.quality import review_expire

    if KIND not in kinds or not (ra.auto_assign() or ra.reminders_enabled() or review_expire.expire_days() > 0):
        return
    job_id, created, key = await enqueue_daily(pool, now=now)
    if created:
        out[KIND] = {"job_id": job_id, "key": key}


# Background + deploy-gate exempt + monitor lane, like the other daily database-only checks: a re-run after a deploy
# is harmless (assigns only what is still unassigned, one bell row per reviewer and day).
@job_kind(KIND, concurrency=1, max_attempts=2, expected_seconds=30, background=True, deploy_gate_exempt=True,
          monitor=True)
async def run(ctx: JobContext) -> dict:
    from services.quality import review_assignment as ra

    trigger = (ctx.payload or {}).get("trigger") or "manual"
    if trigger not in TRIGGERS:
        raise NonRetryable(f"bad trigger {trigger!r}")
    out = await ra.daily_pass(ctx.pool)
    result = {"kind": KIND, "trigger": trigger, **out}
    logger.info("review_assignment_tick_done", job_id=str(ctx.job_id), assigned=out.get("assigned", 0),
                reminders=out.get("reminders_sent", 0), expired=(out.get("expire") or {}).get("closed", 0))
    ctx.set_result(result)
    return result
