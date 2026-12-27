"""AA-723 — `s1_rewrite` job kind: the admin S1 (A1) rewrite of one source tour.

Moved out of `api/routers/admin_pipeline.py::run_tour_async()`, where it ran as an in-process
`asyncio.create_task(_run_tour_job(...))` tracked in `shared.pipeline_jobs`. That path died on
every API deploy (S212: a Thailand rerun wave lost 16 tours to `cancelled (deploy/shutdown)`) and
never showed on the Jobs page. The endpoint now enqueues this job and returns; the worker runs it,
so it survives an API deploy (worker drain + task-revision gating, AA-711), is retryable and shows
on `/admin/job-runner/*` like every other kind.

Payload: a `TourRunRequest` dump — {"tour_id", "batch_id", "tenant_id", "model_tier", "seo_mode",
"rewrite_language", "brand_identity_id", "brand_name", ...}.

Read-before-write (AA-723 review §3.1): if the worker dies after the executor has already written
the version but before the job is marked complete, a reap+retry must NOT write a second version for
the same tour. The job records `phase = "done"` + the written `version_id` in its progress as soon as the
executor returns; a retry that sees `phase = "done"` returns that version instead of rewriting.

AA-993 G2 (ADR 0016 D1): a deploy releases a running job and a newer worker re-claims it. The executor now records
each step it finished in `progress.persist_stage` (services/content_generation/s1_checkpoint.py: writer_done →
rewritten → content_inserted → scored → fix_pass_saved → routed → accounted) and a re-claimed job resumes from the
last one: no new writer call once the writer finished, one version, one score row, one review entry. The early return
fires ONLY on `phase = "done"`: a `version_id` alone (written at content_inserted) means the persist steps after the
INSERT may still be owed.

Concurrency 6 (AA-737, was 4): the job is I/O-bound on Bedrock — the S217 Nepal wave ran 4 in
parallel at ~20% worker CPU with no Bedrock fallbacks on s1_generate. The worker has 8 slots
(worker.WORKER_MAX_PARALLEL_DEFAULT), so 6 rewrites still leave a slot for a3_atomize.
max_attempts 1 because `_execute_run_tour`'s internal retry (`_run_tour_safe`, 3x) is preserved
below — a job-level retry would otherwise write a fresh version per attempt.
"""
from __future__ import annotations

from typing import Optional

import structlog

from services.content_generation.s1_checkpoint import BULKY_KEYS, S1Checkpoint, clear_fields
from shared.jobs.registry import JobContext, NonRetryable, job_kind
from shared.llm_client import batch_lane, run_cap
from shared.llm_client.errors import is_llm_access_denied

logger = structlog.get_logger()

KIND = "s1_rewrite"


def _typed_stop(e: BaseException) -> bool:
    """The failures ``_run_tour_safe`` raises typed: an account-level LLM refusal (AA-900) or a spend stop (AA-1126)."""
    return is_llm_access_denied(e) or run_cap.spend_stop_in(e) is not None


def _raise_if(exc: Optional[BaseException]) -> None:
    if exc is not None:
        raise exc


async def _early_result(ctx: JobContext, prior: dict, tour_id: str) -> Optional[dict]:
    """The result of a job that must not run the rewrite: already written (phase done), or a locked tour."""
    if prior.get("phase") == "done":
        logger.info("s1_rewrite_already_written", job_id=ctx.job_id, tour_id=tour_id,
                    version_id=prior.get("version_id"))
        return {"version_id": prior.get("version_id"), "resumed": True}
    # AA-1146: a Master a person locked (a published hand edit) is never rewritten by a run it may not publish: skip
    # before any paid call, say why in the job's result and progress (the wave report and the Jobs page read them).
    return await _human_lock_skip(ctx, tour_id)


async def _human_lock_skip(ctx: JobContext, tour_id: str) -> Optional[dict]:
    """The skip result when the tour's Master is locked by a hand edit (services/content_generation/human_lock.py),
    else None. A failed read never skips (the publish refuses an automatic exit over a lock anyway)."""
    from services.content_generation import human_lock
    try:
        async with ctx.pool.acquire() as conn:
            lock = await human_lock.lock_of(conn, tour_id)
    except Exception as e:  # noqa: BLE001 — the export guard is the backstop
        logger.warning("s1_rewrite_lock_read_failed", job_id=ctx.job_id, tour_id=tour_id, error=str(e)[:200])
        return None
    if lock is None:
        return None
    logger.info("s1_rewrite_skipped_human_lock", job_id=ctx.job_id, tour_id=tour_id, locked_by=lock.get("by"),
                locked_at=lock.get("at"))
    await ctx.progress(phase="skipped", tour_id=tour_id, skip_reason=human_lock.SKIP_REASON)
    return {"skipped": True, "reason": human_lock.SKIP_REASON, "tour_id": tour_id, "lock": lock}


def _writer_retries(prior: dict, checkpoint: S1Checkpoint) -> int:
    """AA-1305: how often the checks sent the draft back to the writer; a resumed job keeps counting."""
    return int(prior.get("writer_retries") or 0) if checkpoint.resumed_from else 0


def _stage_reporter(ctx: JobContext, retries: int):
    """AA-250 B2 stage bar — on the worker, each completed LangGraph node goes into shared.job.progress.current_stage
    (the old in-process path wrote pipeline_jobs instead); AA-1305: with the count of the writer's retries."""
    async def report(node_name: str) -> None:
        nonlocal retries
        if node_name == "increment_retry":
            retries += 1
            await ctx.progress(current_stage=node_name, writer_retries=retries)
        else:
            await ctx.progress(current_stage=node_name)
    return report


@job_kind(KIND, concurrency=6, max_attempts=1, expected_seconds=600)
async def run(ctx: JobContext) -> dict:
    # Imported here (not at module import) so registering the kind never drags the heavy
    # admin_pipeline router + its LangGraph imports into the worker's import graph eagerly.
    from api.routers.admin_pipeline import (
        _MASTER_TENANT_ID, TourRunRequest, _build_s1_progress_sink, _run_tour_safe,
    )
    from shared.llm_client import stream_sink

    payload = dict(ctx.payload or {})
    tour_id = payload.get("tour_id")
    if not tour_id:
        raise NonRetryable("payload needs tour_id")

    # Read-before-write: a reap/retry of a job that already finished must not write again (AA-993 G2: only phase=done).
    # AA-1146: a Master a person locked is skipped before any paid call.
    prior = dict(ctx.job.progress or {})
    early = await _early_result(ctx, prior, tour_id)
    if early is not None:
        return early

    async def _save(fields: dict) -> None:
        await ctx.progress(**fields)

    checkpoint = S1Checkpoint(ctx.job_id, prior, _save)
    if checkpoint.resumed_from:
        logger.info("s1_rewrite_resuming", job_id=ctx.job_id, tour_id=tour_id, persist_stage=checkpoint.resumed_from,
                    version_id=checkpoint.version_id)

    req = TourRunRequest(**{k: v for k, v in payload.items()
                            if k in TourRunRequest.model_fields})

    # AA-667 live streaming — bind a WritingProgress sink around the whole run so the s1_generate
    # writer streams into Redis (key wp:{master}:tour:{job_id}), readable by
    # GET /admin/progress/s1/{job_id}. On the worker we reuse the client it owns
    # (ctx.resources["redis"]) instead of opening our own — same precedent as t2_rewrite_job.
    progress = _build_s1_progress_sink(ctx.resources.get("redis"), ctx.job_id)
    writer_retries = _writer_retries(prior, checkpoint)
    await ctx.progress(phase="writing", tour_id=tour_id, resumed_from=checkpoint.resumed_from,
                       writer_retries=writer_retries)
    _stage_cb = _stage_reporter(ctx, writer_retries)

    result = None
    denied: Optional[BaseException] = None
    # AA-1076: a gateway batch wave's writer reply for this tour (services/llm_batch/consumers.py), answering the
    # writer's attempt 1 when its prompt matches (s1_writer_v2_live); no reply / a stale one = the live writer.
    with batch_lane.bind_replies(payload.get("batch_replies")):
        try:
            if progress is not None:
                progress.start()
                try:
                    with stream_sink.bind(progress):
                        result = await _run_tour_safe(req, job_id=ctx.job_id, stage_cb=_stage_cb, checkpoint=checkpoint)
                finally:
                    await progress.finish(ok=result is not None)
            else:
                result = await _run_tour_safe(req, job_id=ctx.job_id, stage_cb=_stage_cb, checkpoint=checkpoint)
        except Exception as e:
            # AA-900: _run_tour_safe raises an account-level LLM refusal; it still takes the failed-job path below
            # (checkpoint cleared), then reaches the worker typed, so the job fails at once with llm_access_denied.
            # AA-1126 (review S283): and a spend stop (the run cap of this job, the app's anomaly breaker), which
            # reaches the worker typed too, so the job ends stopped_budget.
            if not _typed_stop(e):
                raise
            denied = e
    # AA-1126: a spend stop the graph swallowed (a refused call turned into a failed draft) still stops the job.
    stopped = run_cap.job_stop(ctx.job_id, pop=True)     # popped always: the note never outlives its job
    denied = denied or stopped

    # _run_tour_safe swallows any other final failure and returns None after 3 internal attempts. A spend stop with no
    # stored version takes the same path (nothing to resume).
    if result is None or (denied is not None and not result.get("version_id")):
        # AA-993 G2 review: a failed job leaves no resume state. `queue.retry` (Jobs page Retry) keeps `progress`, so a
        # stale checkpoint would replay the same failing result; clearing it also drops the bulky keys from the
        # failed row. A release never reaches this line (the handler is cancelled), so deploy resumes keep theirs.
        try:
            await ctx.progress(**clear_fields())
        except Exception as e:  # noqa: BLE001 — the run failure below is the error that matters
            logger.warning("s1_checkpoint_clear_failed", job_id=ctx.job_id, error=str(e)[:200])
        if denied is not None:
            raise denied
        raise RuntimeError("run_tour failed after retries (see logs)")

    version_id = result.get("version_id")
    # Persist the written version id immediately so a crash before `complete()` is idempotent; the bulky checkpoint
    # payloads (writer state, rewrite result) are dropped from progress in the same write.
    await ctx.progress(phase="done", version_id=version_id, **{k: None for k in BULKY_KEYS})
    # AA-1126: the run reached its cap (or the breaker tripped) after the version was stored: the job still ends
    # stopped_budget (a retry returns the stored version: phase done), so the wave counts a budget stop.
    _raise_if(denied)
    return {
        "version_id":   version_id,
        "status":       result.get("status"),
        "quality_score": result.get("quality_score"),
        "model_used":   result.get("model_used"),
        "brand_audit_status": result.get("brand_audit_status"),
        # AA-990 N3: the job row says why a version was held (e.g. ITINERARY_DAY_COUNT_MISMATCH on a v2 draft)
        # instead of a bare success + score.
        "publishable":   result.get("publishable"),
        "hard_block_codes": result.get("hard_block_codes", []),
        "failure_codes": result.get("failure_codes", []),
        # AA-1410 / AA-1305: what happened to the version (s1_custom_role_auto.OUTCOMES), for the page.
        "outcome":       result.get("outcome"),
        "outcome_detail": result.get("outcome_detail"),
    }
