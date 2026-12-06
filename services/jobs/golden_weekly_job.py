"""AA-1281 (S306) — the job kind ``golden_weekly_eval``: the weekly golden-subset eval of the tour rewrite, the agency
tour writer and the blog writer (services/writer_proof/weekly.py, weekly_runner.py), paid, under the weekly cap
``cis.spend.golden_weekly_cap_usd``.

Schedule: queued by the api's ops metrics sampler (:func:`tick_part`, api/core/ops_metrics_sampler.sample_once) once
per ISO week from Monday 02:00 UTC, idempotency key ``golden_weekly_eval:<YYYY-Www>`` (two api tasks during a rolling
deploy queue one run), only while the kind is registered and ``cis.quality.golden_weekly_enabled`` is on. A manual run
(``python -m services.writer_proof.weekly_runner enqueue --confirm CONFIRM``) takes no key and spends from the same
weekly cap. The payload carries ``cap_usd`` (the weekly cap when queued): the gateway's run cap (class eval, the job's
ledger rows) refuses any call past it.

Background, concurrency 1, max_attempts 1 (a paid run is never retried by the runner), deploy_blocking (a deploy that
released the running job would re-claim it and pay again: AA-993 G5). Payload {"trigger": "schedule" | "manual",
"week"?: "YYYY-Www", "cap_usd"?: float}. Result: the week, the cap, the spend before / after and each writer's verdict
(no text).
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

import structlog

from shared.jobs.registry import JobContext, NonRetryable, enqueue, job_kind

logger = structlog.get_logger()

KIND = "golden_weekly_eval"            # = services.writer_proof.weekly.KIND (a unit test keeps them equal)
_EXISTS_SQL = "SELECT EXISTS (SELECT 1 FROM shared.job WHERE idempotency_key = $1)"
TRIGGERS = ("schedule", "manual")


async def enqueue_weekly(pool, now: Optional[datetime] = None) -> tuple[Optional[str], bool, Optional[str]]:
    """This ISO week's scheduled run (idempotent per week): nothing before Monday 02:00 UTC, one indexed EXISTS once
    the week's run exists."""
    from services.writer_proof import weekly as wk
    from services.writer_proof import weekly_settings as ws
    now = now or datetime.now(timezone.utc)
    if not wk.due(now):
        return None, False, None
    label, _start = wk.iso_week(now)
    key = wk.week_key(label)
    if await pool.fetchval(_EXISTS_SQL, key):
        return None, False, key
    job_id, created = await enqueue(pool, KIND, {"trigger": "schedule", "week": label, "cap_usd": ws.cap_usd()},
                                    idempotency_key=key, created_by=wk.SCHEDULER, max_attempts=1)
    return job_id, created, key


async def tick_part(pool, kinds: dict, now: datetime, out: dict) -> None:
    """The ops metrics sampler's part: this week's run, only while the kind is registered and the switch is on.
    Field ``golden_weekly_eval`` when a run was created."""
    from services.writer_proof import weekly_settings as ws
    if KIND not in kinds or not ws.enabled():
        return
    job_id, created, key = await enqueue_weekly(pool, now=now)
    if created:
        out[KIND] = {"job_id": job_id, "key": key}


@job_kind(KIND, concurrency=1, max_attempts=1, expected_seconds=3600, background=True, deploy_blocking=True)
async def run(ctx: JobContext) -> dict:
    from services.writer_proof import weekly as wk
    from services.writer_proof import weekly_runner as wr
    from services.writing_memory.r2 import R2Refused
    trigger = (ctx.payload or {}).get("trigger") or "manual"
    if trigger not in TRIGGERS:
        raise NonRetryable(f"bad trigger {trigger!r}")

    async def progress(**fields) -> None:
        try:
            await ctx.progress(**fields)
        except Exception as e:  # noqa: BLE001 — progress is cosmetic, never fails a paid run
            logger.warning("golden_weekly_progress_failed", job_id=ctx.job_id, error=str(e)[:200])
    try:
        result = await wr.run_week(ctx.pool, trigger=trigger, progress=progress)
    except (wk.WeeklyRefused, R2Refused) as e:
        raise NonRetryable(f"weekly eval refused: {e}")
    # the spend is LLM spend already on the job through its llm_call_log rows: never ctx.add_cost (AA-1051 follow-up)
    return result


__all__ = ["KIND", "TRIGGERS", "enqueue_weekly", "run", "tick_part"]
