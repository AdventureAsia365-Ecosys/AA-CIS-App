"""AA-723 PR2 nac 1 — `recompute` job kind: the one durable gate for the platform-wide
Segment/Score/Route recompute (ADR 0003 layer A/B).

Replaces the two fire-and-forget in-process tasks that drove this recompute:
  - `admin_atoms.py` recompute-after-atom-delete  -> scope="tour"     (segment + score + route)
  - `admin.py` recompute-after-master-status-change (AA-713) -> scope="platform" (score + route)
Both died on an API deploy and were invisible; one kept no task reference (GC risk). Now every
recompute is a durable job: survives deploys, retryable, visible on /admin/job-runner.

Payload: {"scope": "tour"|"platform", "tour_id": <uuid, when scope=tour>, "reason": <str>}
  scope="tour"     -> recompute_segment_score_route(tour_id)   (segment matching this tour,
                                                                then platform-wide score + route)
  scope="platform" -> recompute_rankings_and_routes()          (platform-wide score + route only)

Runs in its OWN thread + event loop + DB connection, exactly like a3_atomize_job: the recompute
calls compute_embedding() which paces Cohere with a blocking time.sleep(3.5); on the worker's loop
those sleeps starved /health and ECS killed the task (S201). Concurrency 1 — the recompute is
platform-wide, so running two at once only fights over the same tables.

Debounce (enqueue_recompute): a burst of atom edits / status flips should not queue N full
platform rebuilds. If a `recompute` job for the same (scope, tour_id) is already QUEUED (not yet
started), reuse it — the pending job will pick up the latest committed state when it runs. A job
already RUNNING does not block a new enqueue (changes made after it started still need a rerun).
`enqueue_recompute` is THE one enqueue helper: the status-change path, the atom edit, the a3 chain, the lifecycle
sweep (services/recompute/lifecycle.py, AA-1056) and the research path all call it.

AA-1056 (root S273 system picture §5 item 8) — drain-safe like a3_atomize (AA-993 G3), reusing its code:
* one platform-wide session advisory lock for the whole run (handler.job_session_lock, class `recompute`, key
  `platform`: both scopes rebuild the platform Score and Route), so two recompute runs never overlap, also when a
  deploy releases a running job whose thread keeps going on the draining task;
* `release_delay_seconds` = the worker's ECS stopTimeout (registry.WORKER_STOP_TIMEOUT_SECONDS): the released row is
  due again only after the old task is gone, so the lock wait is the exception;
* a cancel event: set when the handler is cancelled; the thread stops at the next stage boundary, or inside the long
  score stage at its next Segment (RecomputeStopped, AA-1428), and drops its late progress writes;
* fixed error codes (services/recompute/errors.py) at the start of every failure message.

AA-1083 — Jev only for what changed, an estimate and a per-run cap (services/recompute/jev_scope.py): before its stages
the run estimates the Jev calls it would make that no stored verdict answers, priced at the measured unit cost per
stage. Above the cap (spend_budget jev / job:recompute, default 0.50 USD) the job ends `stopped_budget` with the
estimate in its result and one admin bell, and runs only once staff release it (`payload.jev_release`, never coalesced
with later enqueues). Every run's result carries `jev`: scope, estimate, cap and the real spend (calls / USD by stage
from llm_call_log).
"""
from __future__ import annotations

import asyncio
import json
import threading
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional

import structlog

from services.recompute import jev_scope
from services.recompute.errors import (
    BAD_PAYLOAD, LOCK_BUSY, RecomputeError, RecomputeLockBusy, RecomputeLockTimeout, RecomputeStageFailed,
    RecomputeStopped,
)
from shared import ops_thresholds
from shared.cost_guard import BudgetExceeded
from shared.jobs import queue
from shared.jobs.registry import (
    WORKER_STOP_TIMEOUT_SECONDS, JobContext, NonRetryable, Reschedule, enqueue, job_kind,
)

logger = structlog.get_logger()

KIND = "recompute"

# AA-1056: one lock for the whole kind (both scopes rebuild the platform-wide Score and Route).
LOCK_CLASS = "recompute"
LOCK_KEY = "platform"
LOCK_POLL_SECONDS = 2.0
# AA-1428 (S314): a healthy platform run took 48-65 min on Dev in the week of 16/12/2026 (p50 39-57 min).
EXPECTED_SECONDS = 3600
RELEASE_DELAY_SECONDS = WORKER_STOP_TIMEOUT_SECONDS
# S282 (Sentry AA-CIS-API-19): the job does not wait in process for a busy lock (that held a worker slot and the one
# running recompute, then failed a holder that was still working). It takes the lock at the first try or is rescheduled
# RELEASE_DELAY_SECONDS later (the attempt not counted); lock_max_wait_seconds() bounds the time one attempt keeps
# finding the lock busy across those reschedules.


def lock_max_wait_seconds() -> float:
    """How long the lock may be busy before its holder counts as stuck: the age at which a running recompute counts as
    overdue (expected seconds x the setting cis.ops.jobs_overdue_factor, default 2 = 2 h), so a run that is merely slow
    is never called stuck, and one the Jobs page flags as overdue is. AA-1428: it was the expected time alone (1,800 s,
    below a normal run), and three waiting jobs failed behind a holder that was working."""
    return ops_thresholds.jobs_overdue_factor() * EXPECTED_SECONDS


@asynccontextmanager
async def recompute_lock(should_stop: Optional[Callable[[], bool]] = None, *,
                         poll_seconds: Optional[float] = None, max_wait_seconds: Optional[float] = None,
                         timeout_error: type[RecomputeError] = RecomputeLockTimeout):
    """Hold the platform recompute lock for the body (services/export/handler.job_session_lock). A waiting run that is
    cancelled itself stops waiting (RecomputeStopped); one that waits longer than lock_max_wait_seconds() gives up
    (`timeout_error`, default RecomputeLockTimeout, retryable). The job passes max_wait_seconds=0 and
    RecomputeLockBusy: one try, no wait (S282)."""
    from services.export.handler import job_session_lock

    def _check_stop() -> None:
        if should_stop is not None and should_stop():
            logger.info("recompute_stopped", before="lock")
            raise RecomputeStopped("while waiting for the recompute lock (job cancelled)")

    async with job_session_lock(
            LOCK_CLASS, LOCK_KEY, check_stop=_check_stop,
            poll_seconds=LOCK_POLL_SECONDS if poll_seconds is None else poll_seconds,
            max_wait_seconds=lock_max_wait_seconds() if max_wait_seconds is None else max_wait_seconds,
            timeout_error=timeout_error):
        yield


# AA-743 — sliding debounce for the platform pass. Each enqueue pushes the queued job's start to
# now + debounce, but never past created_at + max wait, so a long wave still gets a pass every
# ~20 min and the last tour's Score/Route land a few minutes after the wave goes quiet.
WAVE_DEBOUNCE_S = 180
STATUS_DEBOUNCE_S = 60
MAX_WAIT_S = 1200

# Fold this enqueue into the oldest QUEUED platform job: union the Segment scope (absent key =
# every Segment, which absorbs any list), slide run_after, count the folded enqueues.
# FOR UPDATE SKIP LOCKED + the status re-check: a job being claimed right now is not touched.
# AA-1083: a job staff released past the Jev cap (`jev_release`) is never folded into: the release covers the scope the
# staff member saw.
_COALESCE_SQL = """
    UPDATE shared.job j SET
        payload = CASE
            WHEN NOT (j.payload ? 'segment_ids') OR $1::jsonb IS NULL THEN j.payload - 'segment_ids'
            ELSE jsonb_set(j.payload, '{segment_ids}', (
                SELECT coalesce(jsonb_agg(DISTINCT x), '[]'::jsonb)
                FROM jsonb_array_elements_text((j.payload->'segment_ids') || $1::jsonb) AS x))
        END || jsonb_build_object('coalesced', coalesce((j.payload->>'coalesced')::int, 0) + 1),
        run_after = GREATEST(j.run_after,
                             LEAST(j.created_at + make_interval(secs => $3), now() + make_interval(secs => $2)))
    WHERE j.id = (SELECT id FROM shared.job
                  WHERE kind = 'recompute' AND status = 'queued' AND payload->>'scope' = 'platform'
                    AND NOT (payload ? 'jev_release')
                  ORDER BY created_at LIMIT 1 FOR UPDATE SKIP LOCKED)
      AND j.status = 'queued'
    RETURNING j.id
"""


async def enqueue_recompute(pool, *, scope: str, reason: str, tour_id: Optional[str] = None,
                            created_by: str = "system", segment_ids: Optional[list[str]] = None,
                            debounce_s: int = 0) -> tuple[str, bool]:
    """Enqueue a recompute, debounced against an already-QUEUED job.
    Returns (job_id, created). created=False means an existing pending job was reused.

    scope="platform" (AA-743): `segment_ids` limits the PAA re-landing to those Segments (None =
    every Segment). A queued platform job absorbs this enqueue (Segment scope unioned) and its
    start slides to now + `debounce_s`, capped at created_at + MAX_WAIT_S. `pool` only needs
    fetchrow/fetchval/fetch, so a bare asyncpg connection works too."""
    if scope not in ("tour", "platform"):
        raise ValueError(f"scope must be 'tour' or 'platform', got {scope!r}")
    if scope == "tour" and not tour_id:
        raise ValueError("scope='tour' needs tour_id")

    if scope == "platform":
        new_ids = json.dumps(sorted(set(segment_ids))) if segment_ids is not None else None
        reused = await pool.fetchval(_COALESCE_SQL, new_ids, debounce_s, MAX_WAIT_S)
        if reused is not None:
            logger.info("recompute_debounced", reused_job=str(reused), scope=scope, reason=reason,
                        segments=None if segment_ids is None else len(segment_ids))
            return str(reused), False
        payload = {"scope": scope, "reason": reason}
        if segment_ids is not None:
            payload["segment_ids"] = sorted(set(segment_ids))
        run_after = datetime.now(timezone.utc) + timedelta(seconds=debounce_s) if debounce_s else None
        return await enqueue(pool, KIND, payload, created_by=created_by, run_after=run_after)

    # Debounce: a pending (queued, not yet claimed) recompute of the same shape already covers this.
    pending = await queue.list_jobs(pool, kind=KIND, status="queued", limit=50,
                                    tour_id=tour_id if scope == "tour" else None)
    for j in pending:
        p = j.get("payload") or {}
        if p.get("jev_release"):     # AA-1083: a released job keeps the scope staff approved
            continue
        if p.get("scope") == scope and (scope == "platform" or p.get("tour_id") == tour_id):
            logger.info("recompute_debounced", reused_job=j["id"], scope=scope, tour_id=tour_id,
                        reason=reason)
            return j["id"], False

    payload = {"scope": scope, "reason": reason}
    if scope == "tour":
        payload["tour_id"] = str(tour_id)
    job_id, created = await enqueue(pool, KIND, payload, created_by=created_by)
    return job_id, created


def lock_busy_outcome(ctx: JobContext, *, now: Optional[datetime] = None) -> Exception:
    """S282 — what a busy platform lock ends this attempt with: a Reschedule (RELEASE_DELAY_SECONDS later, the attempt
    not counted, `progress.lock_busy` = {attempt, since}) while this attempt has found the lock busy for less than
    lock_max_wait_seconds(), else a RecomputeLockTimeout (the holder looks stuck; retryable, so the next attempt gets
    its own window, like the in-process wait before)."""
    now = now or datetime.now(timezone.utc)
    seen = (ctx.job.progress or {}).get("lock_busy") or {}
    since = now
    if isinstance(seen, dict) and seen.get("attempt") == ctx.job.attempt and seen.get("since"):
        try:
            since = datetime.fromisoformat(str(seen["since"]))
        except ValueError:
            since = now
    waited = max(0.0, (now - since).total_seconds())
    if waited >= lock_max_wait_seconds():
        logger.warning("recompute_lock_stuck", job_id=ctx.job_id, attempt=ctx.job.attempt, busy_seconds=int(waited))
        return RecomputeLockTimeout(f"another run held the platform recompute lock for at least {int(waited)} s "
                                    "(this attempt was rescheduled meanwhile)")
    logger.info("recompute_lock_busy", job_id=ctx.job_id, attempt=ctx.job.attempt, busy_seconds=int(waited),
                delay_seconds=RELEASE_DELAY_SECONDS)
    return Reschedule(RELEASE_DELAY_SECONDS, reason=LOCK_BUSY,
                      progress={"phase": "lock_busy",
                                "lock_busy": {"attempt": ctx.job.attempt, "since": since.isoformat()}})


def settle_recompute_error(ctx: JobContext, exc: RecomputeError) -> Exception:
    """The exception `run` ends with for a RecomputeError out of the thread: lock_busy_outcome for a busy lock, else
    the error itself (S282)."""
    return lock_busy_outcome(ctx) if isinstance(exc, RecomputeLockBusy) else exc


@job_kind(KIND, concurrency=1, max_attempts=2, expected_seconds=EXPECTED_SECONDS,
          release_delay_seconds=RELEASE_DELAY_SECONDS)
async def run(ctx: JobContext) -> dict:
    from services.export.handler import (
        recompute_rankings_and_routes, recompute_segment_score_route,
    )

    p = ctx.payload or {}
    scope = p.get("scope")
    tour_id = p.get("tour_id")
    reason = p.get("reason") or ""
    segment_ids = p.get("segment_ids")            # AA-743: None = every Segment
    if scope not in ("tour", "platform"):
        raise NonRetryable(f"{BAD_PAYLOAD}: payload.scope must be 'tour' or 'platform', got {scope!r}")
    if scope == "tour" and not tour_id:
        raise NonRetryable(f"{BAD_PAYLOAD}: scope='tour' needs tour_id")

    await ctx.progress(phase="recomputing", scope=scope, tour_id=tour_id, reason=reason)
    worker_loop = asyncio.get_running_loop()
    stop = threading.Event()        # AA-1056: set when this handler is cancelled
    stage: dict = {"name": "lock"}  # the step running now (named in a stage failure); the lock comes first

    def _log_failure(future) -> None:
        if not future.cancelled() and future.exception() is not None:
            logger.warning("recompute_progress_write_failed", job_id=ctx.job_id,
                           error=str(future.exception()))

    def _report(fields: dict) -> None:
        # Sub-steps use "step", never "phase", so a late write never overwrites phase="done". AA-1056: nothing once
        # the handler was cancelled (the row may already belong to the attempt that re-claimed it).
        if stop.is_set():
            return
        asyncio.run_coroutine_threadsafe(ctx.progress(**fields), worker_loop).add_done_callback(_log_failure)

    def _on_stage(name: str) -> None:
        stage["name"] = name

    result: dict = {}
    jev: dict = {}           # AA-1083: scope, estimate, cap, held, then the real spend

    def _in_own_loop() -> None:
        from services.export.handler import open_job_pool

        async def _body():
            # AA-1056: the lock first (a waiting run holds no pool), for the whole run.
            async with recompute_lock(stop.is_set, max_wait_seconds=0, timeout_error=RecomputeLockBusy):
                # S219: a real pool, not one shared connection — concurrent decide() calls collided.
                own_pool = await open_job_pool()
                try:
                    stage["name"] = "jev_estimate"
                    jev.update(await jev_scope.plan_run(own_pool, scope=scope, tour_id=tour_id,
                                                        segment_ids=segment_ids, released=p.get("jev_release")))
                    if jev.get("held"):
                        return None
                    if scope == "tour":
                        out = await recompute_segment_score_route(
                            tour_id, own_pool, log_tour_id=tour_id, progress=_report,
                            should_stop=stop.is_set, on_stage=_on_stage)
                    else:
                        out = await recompute_rankings_and_routes(own_pool, log_reason=reason,
                                                                   segment_ids=segment_ids,
                                                                   should_stop=stop.is_set, on_stage=_on_stage)
                    jev["spend"] = await jev_scope.job_jev_spend(own_pool, ctx.job_id)
                    return out
                finally:
                    await own_pool.close()

        result.update(asyncio.run(_body()) or {})

    try:
        await asyncio.to_thread(_in_own_loop)
    except asyncio.CancelledError:
        # The thread cannot be cancelled; tell it to stop at its next boundary (stage, Segment of score, lock poll).
        stop.set()
        logger.warning("recompute_thread_stop_requested", job_id=ctx.job_id, scope=scope, stage=stage["name"])
        raise
    except RecomputeError as e:
        # S282: a busy lock becomes its Reschedule / timeout here, outside the thread (a Reschedule raised inside it
        # would be wrapped as a stage failure); every other recompute error goes up unchanged.
        raise settle_recompute_error(ctx, e)
    except Exception as e:
        logger.warning("recompute_stage_failed", job_id=ctx.job_id, scope=scope, stage=stage["name"],
                       error=f"{type(e).__name__}: {str(e)[:300]}")
        raise RecomputeStageFailed.for_stage(stage["name"], f"{type(e).__name__}: {str(e)[:700]}") from e
    base = {"scope": scope, "tour_id": tour_id, "reason": reason, "coalesced": p.get("coalesced", 0),
            "segments_relanded": None if segment_ids is None else len(segment_ids)}
    if jev.get("held"):
        # AA-1083: above the Jev cap — the runner ends the job stopped_budget with this result; staff release it.
        ctx.set_result({**base, "held": True, "jev": jev})
        await ctx.progress(phase="held")
        await jev_scope.ring_held_bell(ctx.pool, ctx.job_id, jev["held"], jev)
        logger.warning("recompute_jev_held", job_id=ctx.job_id, scope=scope, reason=reason,
                       estimate_usd=(jev.get("estimate") or {}).get("usd"), cap_usd=jev.get("cap_usd"))
        raise BudgetExceeded(jev["held"], jev_scope.CAP_PROVIDER, "per_run")
    await ctx.progress(phase="done")
    logger.info("recompute_job_done", job_id=ctx.job_id, scope=scope, tour_id=tour_id, reason=reason,
                jev_calls=(jev.get("spend") or {}).get("calls"), jev_usd=(jev.get("spend") or {}).get("usd"))
    return {**base, **result, "jev": jev}
