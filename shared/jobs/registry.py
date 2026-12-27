"""AA-650 — job kinds and their handlers.

A handler is `async def handler(ctx: JobContext) -> dict | None`; the returned dict is stored as
the job's `result`. Register with the decorator, next to the code it runs (services/jobs/):

    @job_kind("segment_research", concurrency=1, max_attempts=3)
    async def run(ctx): ...

Raise `NonRetryable` for failures a retry cannot fix (bad payload); raise
`shared.cost_guard.BudgetExceeded` to stop with status `stopped_budget`.

`on_terminal(pool, job_row)` (optional) runs once a job ends without success — failed,
stopped_budget or cancelled — whoever ended it (the worker, the reaper, or an admin cancelling a
queued job). Use it to mark the domain row (e.g. a tour version) so no UI waits forever.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Optional

from shared.aa_llm.errors import LLM_ACCESS_DENIED_REASON

from . import queue


class NonRetryable(Exception):
    """The job fails at once, without using its remaining attempts."""


# AA-1076: the longest a handler may push its own job back (the deploy gate assumes every scheduled run_after in the
# runner is <= 20 min, queue.DEPLOY_GATE_HORIZON_S) and how many times one job may do it (a polling job that never ends
# is failed instead of looping forever: 600 reschedules at the 10-minute ceiling is ~4 days).
RESCHEDULE_MAX_DELAY_SECONDS = 600
RESCHEDULE_MAX_COUNT = 600


class Reschedule(Exception):
    """AA-1076: "not done yet, look again later". The handler's job goes back to ``queued`` with ``run_after = now() +
    delay_seconds`` (1..RESCHEDULE_MAX_DELAY_SECONDS), the attempt is not counted, and ``progress`` is merged into the
    row first (the state a polling handler needs on its next run, e.g. a provider batch id). The row keeps its id, so a
    long-running remote operation (a provider batch) is ONE job on the Jobs page and survives every worker restart:
    nothing waits in process. After RESCHEDULE_MAX_COUNT reschedules the job fails."""

    def __init__(self, delay_seconds: int, progress: Optional[dict] = None, reason: str = "waiting"):
        super().__init__(delay_seconds, progress, reason)
        self.delay_seconds = max(1, min(int(delay_seconds), RESCHEDULE_MAX_DELAY_SECONDS))
        self.progress = dict(progress or {})
        self.reason = reason


class OutputFailed(NonRetryable):
    """AA-1078: the handler ran to its end but its output failed (a T9 piece the writer stored as 'failed'). The job
    fails at once and its error starts with ``code`` (a typed reason the Jobs page filter and the failed counts read),
    instead of a green job over a failed output. ``detail``: the output's own reason (e.g. the exception class)."""

    def __init__(self, code: str, detail: str = ""):
        self.code = code
        self.detail = detail
        super().__init__(f"{code}: {detail}" if detail else code)


class Refused(NonRetryable):
    """S282 (Sentry AA-CIS-API-1D): the handler refused the request on a business rule (a slug already taken, the one
    pilot tenant already there). Like OutputFailed: the job fails at once and its error starts with ``code``; the
    runner logs it as a warning (a handled outcome), never as an error event with a traceback."""

    def __init__(self, code: str, detail: str = ""):
        self.code = code
        self.detail = detail
        super().__init__(f"{code}: {detail}" if detail else code)


# Typed, handled ends of a job: written as `<code>: <detail>` (reason = code) and logged at warning (S282).
HANDLED_FAILURES = (OutputFailed, Refused)

# The typed code a HANDLED_FAILURES error starts with (`<code>: <detail>`). Every other handler error starts with its
# Python class name, and the runner's own texts ("lease expired (worker stopped) ...") are plain words.
# One plain character class, matched on the text before the first colon: linear on any error text (CodeQL).
_TYPED_CODE = re.compile(r"[a-z][a-z0-9_]*")


def _class_names(cls: type) -> set[str]:
    return {cls.__name__}.union(*(_class_names(c) for c in cls.__subclasses__()))


def failed_non_retryable(status: Optional[str], error: Optional[str]) -> bool:
    """AA-1311: did this job end on a NonRetryable (or a subclass)? The runner keeps no column for it: it is read back
    from the error text worker.failure_outcome wrote, `<class>: <message>`, or `<code>: <detail>` for a typed end. An
    account-level LLM refusal has a code too but is not one: that job works once the provider answers again.
    Read-only, for the job reads; the retry route does not use it. Pure (a subclass counts once its module loaded)."""
    if status != "failed" or not error:
        return False
    head = error.split(":", 1)[0]
    if "_" in head and _TYPED_CODE.fullmatch(head):
        return head != LLM_ACCESS_DENIED_REASON
    return head in _class_names(NonRetryable)


# AA-993 G3 / AA-1056: the worker container's ECS stopTimeout (AA-CIS-Infra modules/ecs). A kind whose handler runs in
# a thread that outlives its cancel (a3_atomize, recompute) sets release_delay_seconds to this, so the old task is gone
# before another worker re-claims the released row.
WORKER_STOP_TIMEOUT_SECONDS = 120


@dataclass(frozen=True)
class JobKind:
    name: str
    handler: Callable[["JobContext"], Awaitable[Optional[dict]]]
    concurrency: int = 1
    max_attempts: int = 3
    on_terminal: Optional[Callable[[Any, dict], Awaitable[None]]] = None
    # AA-687: a running job older than this is flagged on the Jobs page (not stopped).
    expected_seconds: int = 600
    # AA-712: a background kind never takes one of the worker's last BACKGROUND_RESERVE free
    # slots (worker.claim_caps), so it cannot starve the pipeline kinds of a wave (S217 lesson).
    background: bool = False
    # AA-832: the deploy gate (GET /admin/job-runner/deploy-gate) leaves this kind's queued/running rows out of its
    # `active` count. Since AA-993 G5 that count is information only (it no longer blocks); the flag still keeps
    # always-queued kinds out of it. Used by the test-only noop_sleep (AA-993 G1).
    deploy_gate_exempt: bool = False
    # AA-839: POST /admin/job-runner/jobs/{id}/retry asks this first; a message = refused (409). For kinds whose
    # job must never run twice from the same payload (an approved, destructive apply).
    retry_refusal: Optional[Callable[[dict], Optional[str]]] = None
    # AA-993 G1 (ADR 0016 D1): a job of this kind released on shutdown is due again only this many seconds later
    # (queue.release run_after). For kinds whose work outlives the cancelled handler (a thread keeps running on the
    # draining task until the process ends): set it to the ECS stopTimeout so the old task is gone before a new
    # worker re-claims. 0 = due at once (the default).
    release_delay_seconds: int = 0
    # AA-993 G1/G5: a kind that a deploy must not interrupt (not safe to re-run after a release). The deploy gate
    # (worker.deploy_gate_status) is unsafe while a row of such a kind is RUNNING or QUEUED and due within 15 min (the
    # old task would claim it before its SIGTERM); a queued row due later does not block.
    # Today: data_erasure, s1_batch_ingest, writing_memory_r2, writing_memory_shadow (AA-919), golden_weekly_eval,
    # photo_sync (AA-1425). A kind with expected_seconds >= 900 is blocking or listed with a reason in
    # tests/unit/test_aa1425_long_jobs_deploy_blocking.py.
    deploy_blocking: bool = False
    # AA-1178: a short periodic monitoring kind (status sampler, route / quality watchers, usage rollup, connection
    # probe, ...). It is also background (never takes the worker's last BACKGROUND_RESERVE free slots), but it runs in
    # its own lane: never counted toward, nor held by, the background group cap, with its own running cap
    # (worker.claim_caps_for; settings cis.ops.jobs_background_max_running / cis.ops.jobs_monitor_max_running).
    monitor: bool = False
    # AA-1413: the kind's running cap read at every claim (a settings reader, sync, never raising), bounded by
    # ``concurrency`` (the ceiling registered at start). None = ``concurrency`` alone. photo_sync:
    # cis.photos.sync_max_parallel_sources.
    concurrency_cap: Optional[Callable[[], int]] = None

    def cap(self) -> int:
        """The running cap in force: ``concurrency_cap()`` within 1..``concurrency``; ``concurrency`` when it fails."""
        if self.concurrency_cap is None:
            return self.concurrency
        try:
            return max(1, min(self.concurrency, int(self.concurrency_cap())))
        except Exception:  # noqa: BLE001 — a cap read never stops the claim loop
            return self.concurrency


_KINDS: dict[str, JobKind] = {}

# Kinds whose handler was removed -> why (shown on the Jobs page as the cancelled row's error: plain words, no issue
# ID, AA-994). No worker can claim their rows, so
# the api's ops metrics sampler (api/core/ops_metrics_sampler.py) cancels any queued/running row of
# them on every tick (queue.cancel_retired_kinds), while the kind is not registered. Keeps a row
# left over from a rolling deploy from paging `*-jobs-queue-age` and blocking Deploy Dev. Drop an
# entry once no row of it can appear any more (its scheduler is gone and a deploy has passed).
RETIRED_KINDS: dict[str, str] = {
    "ops_rds_role_connections": "replaced by the ops metrics sampler",   # AA-751; AA-832 Lambda -> job chain
}


def job_kind(name: str, *, concurrency: int = 1, max_attempts: int = 3,
             on_terminal: Optional[Callable[[Any, dict], Awaitable[None]]] = None,
             expected_seconds: int = 600, background: bool = False, deploy_gate_exempt: bool = False,
             retry_refusal: Optional[Callable[[dict], Optional[str]]] = None,
             release_delay_seconds: int = 0, deploy_blocking: bool = False, monitor: bool = False,
             concurrency_cap: Optional[Callable[[], int]] = None):
    if release_delay_seconds < 0:
        raise ValueError(f"job kind {name!r}: release_delay_seconds must be >= 0")
    if deploy_blocking and deploy_gate_exempt:
        raise ValueError(f"job kind {name!r}: deploy_blocking and deploy_gate_exempt contradict each other")
    if monitor and (not background or deploy_blocking):
        # AA-1178: the monitoring lane is a lane of the background slots (the wave reserve applies) for short runs a
        # deploy may interrupt; a deploy-blocking or foreground kind does not belong in it.
        raise ValueError(f"job kind {name!r}: monitor=True needs background=True and not deploy_blocking")

    def deco(fn):
        _KINDS[name] = JobKind(name, fn, concurrency, max_attempts, on_terminal, expected_seconds, background,
                               deploy_gate_exempt, retry_refusal, release_delay_seconds, deploy_blocking, monitor,
                               concurrency_cap)
        return fn
    return deco


async def run_terminal_hook(pool, job_id: str) -> None:
    """Calls the kind's on_terminal for a job that ended without success. Never raises."""
    import structlog
    log = structlog.get_logger()
    try:
        row = await queue.get(pool, job_id)
        if row is None or row["status"] not in ("failed", "stopped_budget", "cancelled"):
            return
        kind = _KINDS.get(row["kind"])
        if kind is not None and kind.on_terminal is not None:
            await kind.on_terminal(pool, row)
    except Exception as e:
        log.warning("job_terminal_hook_failed", job_id=job_id, error=str(e)[:300])


def kinds() -> dict[str, JobKind]:
    return dict(_KINDS)


def get_kind(name: str) -> Optional[JobKind]:
    return _KINDS.get(name)


class JobContext:
    """What a handler sees: the job, the pool, and ways to report progress and cost."""

    def __init__(self, pool, job: queue.Job, resources: Optional[dict] = None):
        self.pool = pool
        self.job = job
        # Shared clients the worker owns (e.g. "redis" for live-writing progress, ADR 0004).
        self.resources: dict = resources or {}
        self.payload: dict = job.payload
        # AA-1078: the handler's own spend so far (shared.job.cost_usd also holds the stamped LLM part, which the
        # runner adds again from the ledger at each save: starting from the column would count it twice)
        self.cost_usd: float = queue.handler_cost(job)
        self.result: Optional[dict] = None

    @property
    def job_id(self) -> str:
        return self.job.id

    def add_cost(self, usd: Optional[float]) -> None:
        """Adds the handler's own NON-LLM spend (DataForSEO, Geoapify credits, Cost Explorer requests, ...).

        LLM and embedding spend never goes here: every gateway call inside a job writes a shared.llm_call_log row
        tagged with the job id (the worker binds it, call_log.bind_job), and the runner adds that ledger sum to
        shared.job.cost_usd at each save (AA-1078 cost stamp). Passing an LLM result's cost here counts it twice
        (AA-1051 follow-up, S286: the W5 proofs showed exactly twice the ledger). A cap that needs the job's LLM
        spend so far reads ``llm_spend()``. Guard: tests/unit/test_aa1051_add_cost_non_llm_only.py."""
        self.cost_usd += float(usd or 0.0)

    async def llm_spend(self) -> float:
        """The job's LLM spend so far: its shared.llm_call_log rows, every attempt (AA-1051 follow-up: what a per-job
        cap counts, since a handler no longer reports LLM spend through add_cost)."""
        sql = f"SELECT {queue._ledger_sum_sql('$1::uuid')}::float"
        return float(await self.pool.fetchval(sql, str(self.job.id)) or 0.0)

    async def progress(self, **fields: Any) -> None:
        """Merges `fields` into the job's progress (shown on the Jobs page) and saves the cost."""
        await queue.set_progress(self.pool, self.job.id, fields, round(self.cost_usd, 6))

    def set_result(self, result: dict) -> None:
        """Kept even when the handler then stops on a budget breach."""
        self.result = result


async def enqueue(pool, kind: str, payload: dict, **kw) -> tuple[str, bool]:
    """Enqueue with the kind's registered defaults (max_attempts) unless overridden. AA-1126 G4: a run-capped kind
    (``run_cap.STAMPED_KINDS``: s1_rewrite) gets ``cap_usd`` = its Platform › Settings run cap when the payload has
    none, so the job keeps the cap it was queued with."""
    k = _KINDS.get(kind)
    if k is None:
        # AA-1425 (lesson S255): a bare script (ECS exec) that enqueues without importing the handlers had an empty
        # registry and got "unknown job kind" for a real one. Load the kinds once, then look again.
        from shared.jobs.worker import load_kinds   # lazy: worker imports this module
        load_kinds()
        k = _KINDS.get(kind)
    if k is None:
        raise ValueError(f"unknown job kind {kind!r}")
    kw.setdefault("max_attempts", k.max_attempts)
    from shared.llm_client import run_cap   # lazy: the registry stays import-light
    return await queue.enqueue(pool, kind, run_cap.stamp(kind, payload), **kw)
