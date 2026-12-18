"""AA-1428 (S314) — job kind ``tour_sync_check``: does everything made from the live tours match the text they serve?

Runs every check of services/tour_sync/registry.py (read-only statements, one by one, each under
``cis.ops.tour_sync_check_timeout_s``), stores the run in shared.tour_sync_run (CIS 552) and deletes the runs older than
``cis.ops.tour_sync_keep_days``. $0, no model, no external call. It repairs nothing: each check names its repair.

Payload: {"trigger": "schedule" | "after_change" | "manual", "requested_by"?: "admin:<id>"}. Queued by the api's ops
sampler (services/tour_sync/schedule.py: nightly, and after the pipeline went quiet) and by POST /admin/tour-sync/run.
Monitoring lane (background with monitor=True), deploy-gate exempt: a run a deploy stops is simply run again."""
from __future__ import annotations

import structlog

from services.tour_sync import store
from services.tour_sync.policy import policy
from services.tour_sync.runner import run_all
from services.tour_sync.schedule import KIND, MANUAL, tick_part  # noqa: F401  (tick_part: the ops sampler's part)
from shared.jobs.registry import JobContext, job_kind

logger = structlog.get_logger()


@job_kind(KIND, concurrency=1, max_attempts=2, expected_seconds=600, background=True, deploy_gate_exempt=True,
          monitor=True)
async def run(ctx: JobContext) -> dict:
    p = ctx.payload or {}
    trigger = p.get("trigger") or MANUAL
    rules = await policy()
    done = await run_all(ctx.pool, timeout_s=rules.timeout_s, progress=ctx.progress)
    async with ctx.pool.acquire() as conn:
        run_id = await store.save(conn, done, trigger=trigger, job_id=ctx.job_id, requested_by=p.get("requested_by"))
        removed = await store.prune(conn, rules.keep_days)
    result = {"run_id": run_id, "trigger": trigger, "status": done.status, "queue_open": done.queue_open,
              "failing": {r["id"]: r["n"] for r in done.failing}, "checks": len(done.results),
              "not_run": [r["id"] for r in done.results if r["state"] in ("skipped", "error")], "runs_removed": removed}
    logger.info("tour_sync_check_done", job_id=ctx.job_id, **{k: v for k, v in result.items() if k != "not_run"})
    return result
