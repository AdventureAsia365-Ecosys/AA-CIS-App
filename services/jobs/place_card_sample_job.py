"""AA-1402 part B (S318) — the job kind ``place_card_sample``: the weekly stratified sample of place cards
(services/acp_shared/place_card_sample.py), $0 (database reads, the job's own result as the sample record, admin bells
for the strata over the threshold; never a model call, never a rebuild job).

Schedule: queued by the api's ops metrics sampler (:func:`tick_part`, api/core/ops_metrics_sampler.sample_once) once
per ISO week from Monday 03:00 UTC, idempotency key ``place_card_sample:<YYYY-Www>`` (two api tasks during a rolling
deploy queue one sample), only while the kind is registered and ``cis.content.place_card_sample.enabled`` is on. The
job reads the switch again when it runs: off, it ends as skipped and draws nothing. A manual run (ECS exec,
``python -m services.acp_shared.place_card_sample enqueue [--baseline] --confirm CONFIRM``) takes no key.

Background, concurrency 1, max_attempts 2 (a re-run draws the same week again: the seed is the week), deploy_gate_exempt
(a sample a deploy stops is simply run again; nothing is paid). Payload {"trigger": "schedule" | "manual", "week"?:
"YYYY-Www", "mode"?: "weekly" | "baseline"}. Result: the sample (card ids, names, countries, live tours, stratum and
labels), the quota per stratum, the settings used and the evaluation of the strata (no card text beyond the name).
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from services.acp_shared import place_card_sample as pcs
from services.acp_shared import place_card_sample_settings as ps
from shared.jobs.registry import JobContext, NonRetryable, enqueue, job_kind

KIND = pcs.KIND
_EXISTS_SQL = "SELECT EXISTS (SELECT 1 FROM shared.job WHERE idempotency_key = $1)"


async def enqueue_weekly(pool, now: Optional[datetime] = None) -> tuple[Optional[str], bool, Optional[str]]:
    """This ISO week's scheduled sample (idempotent per week): nothing before Monday 03:00 UTC, one indexed EXISTS once
    the week's job exists."""
    now = now or datetime.now(timezone.utc)
    if not pcs.due(now):
        return None, False, None
    label, _start = pcs.iso_week(now)
    key = pcs.week_key(label)
    if await pool.fetchval(_EXISTS_SQL, key):
        return None, False, key
    job_id, created = await enqueue(pool, KIND, {"trigger": "schedule", "week": label, "mode": "weekly"},
                                    idempotency_key=key, created_by=pcs.SCHEDULER)
    return job_id, created, key


async def tick_part(pool, kinds: dict, now: datetime, out: dict) -> None:
    """The ops metrics sampler's part: this week's sample, only while the kind is registered and the switch is on.
    Field ``place_card_sample`` when a sample job was created."""
    if KIND not in kinds or not ps.enabled():
        return
    job_id, created, key = await enqueue_weekly(pool, now=now)
    if created:
        out[KIND] = {"job_id": job_id, "key": key}


@job_kind(KIND, concurrency=1, max_attempts=2, expected_seconds=120, background=True, deploy_gate_exempt=True)
async def run(ctx: JobContext) -> dict:
    p = ctx.payload or {}
    trigger = p.get("trigger") or "manual"
    mode = p.get("mode") or "weekly"
    if trigger not in pcs.TRIGGERS:
        raise NonRetryable(f"bad trigger {trigger!r}")
    if mode not in pcs.MODES:
        raise NonRetryable(f"bad mode {mode!r}")
    week = p.get("week")
    if week is None and mode == "weekly":
        week = pcs.iso_week(datetime.now(timezone.utc))[0]
    result = await pcs.run_sample(ctx.pool, job_id=ctx.job_id, mode=mode, week=week)
    return dict(result, trigger=trigger)


__all__ = ["KIND", "enqueue_weekly", "run", "tick_part"]
