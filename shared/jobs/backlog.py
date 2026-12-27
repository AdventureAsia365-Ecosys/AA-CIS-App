"""AA-751 (C2) — capacity-aware backlog metrics of shared.job, for CloudWatch `AA/Jobs/CIS`.

Published every 5 minutes by the api's ops metrics sampler (api/core/ops_metrics_sampler.py), never
by the worker: the sample must not depend on the queue it measures. Two values, no dimensions:

  OldestQueuedAgeSeconds  how long the longest-STARVED due queued row has been starved (0 if none)
  OverdueRunningJobs      running rows whose CURRENT attempt is older than 2 x the kind's
                          expected_seconds (registry; 600 for a kind this process does not know)

A plain "oldest queued" would page in every wave: per-kind caps, per-worker slots and the background
lane keep due rows queued by design (plan F13). A due queued row (not cancel_requested) counts only
when it is starved:

  (a) no live worker at all (shared.job_worker: stopped_at IS NULL and last_seen_at within
      queue.WORKER_ALIVE_SECONDS, the Jobs page rule), or no live worker has the kind in its caps
      (unregistered: never claimable, a bug or a dropped kind);
  (b) or some live, non-yielding worker would claim it right now: it has a free slot
      (max_parallel - running rows locked_by it outside the monitoring lane; a monitoring kind: a free slot of that
      lane, AA-1178), the kind survives that worker's claim rule
      (worker.claim_caps_for, the same function Worker.claim_caps runs), and the kind's global
      running count is below that worker's cap for it (AA-1474: the cap in force for a settings-driven kind).

How long it has been starved: (a) since the last worker was seen alive (or since run_after when no
worker row exists; since run_after for an unregistered kind); (b) since the capacity last freed up
— the latest job finish or re-queue, or the worker's start — never earlier than the row's
run_after. Without that bound a sample taken in the ~5 s between a wave job finishing and the
worker's next poll would report the full queue wait of the next row of that kind and page (the
deviation from plan §5's plain `now - run_after`, recorded in docs/implementation-notes/AA-751.md).
A wave that fills every slot gives 0; stuck slots show up as overdue-running instead.

`attempt_started_at` is merged into progress by queue.claim() (plan F18); rows claimed before that
change fall back to started_at (the first attempt's start).
"""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Iterable, Mapping, Optional

from . import lanes, queue
from .run_slots import WAITS_BEHIND_RUN_SQL
from .wave_items import HELD_SQL, leave_a_slot
from .worker import claim_caps_for

DEFAULT_EXPECTED_SECONDS = 600


def overdue_factor() -> float:
    """AA-1171 (D3, CIS 469): a running attempt older than this many times its kind's expected seconds is overdue
    (setting cis.ops.jobs_overdue_factor, default 2; the in-app check jobs_overdue and the Jobs page read it)."""
    from shared import ops_thresholds

    return ops_thresholds.jobs_overdue_factor()

# One round trip each; all read-only, all on indexed or tiny sets (job_queued_due_idx,
# job_running_idx, job_finished_idx; shared.job_worker is pruned to 7 days).
CLOCK_SQL = """
    SELECT now() AS now,
           greatest((SELECT max(finished_at) FROM shared.job WHERE finished_at IS NOT NULL),
                    (SELECT max(updated_at) FROM shared.job WHERE status = 'queued' AND attempt > 0))
               AS last_freed_at
"""

# AA-1474: a wave item the DB-time cap holds (shared/jobs/db_budget.py) waits by design, it is not starved. AA-1305: nor
# is a tour of a rewrite run that waits behind the running tours of its run (run_slots.py).
QUEUED_DUE_SQL = f"""
    SELECT kind, count(*)::int AS n, min(run_after) AS oldest_run_after
      FROM shared.job j
     WHERE status = 'queued' AND run_after <= now() AND NOT cancel_requested
       AND NOT {HELD_SQL} AND NOT {WAITS_BEHIND_RUN_SQL}
     GROUP BY kind
"""

RUNNING_SQL = """
    SELECT id, kind, locked_by, started_at, progress ->> 'attempt_started_at' AS attempt_started_at
      FROM shared.job
     WHERE status = 'running'
"""

WORKERS_SQL = f"""
    SELECT worker_id, started_at, last_seen_at, max_parallel, caps, task_revision,
           (stopped_at IS NULL AND last_seen_at > now() - interval '{queue.WORKER_ALIVE_SECONDS} seconds')
               AS alive,
           (stopped_at IS NULL AND last_seen_at > now() - interval '{queue.NEWER_WORKER_SECONDS} seconds')
               AS fresh
      FROM shared.job_worker
"""


def _caps(v: Any) -> dict[str, int]:
    if isinstance(v, str):
        v = json.loads(v)
    return {str(k): int(c) for k, c in (v or {}).items()}


def _caps_in_force(w: Mapping, now_caps: Mapping[str, int]) -> dict[str, int]:
    """AA-1474: a worker's caps as its next claim reads them. shared.job_worker holds the caps of the worker's start;
    a kind with a settings-driven cap (JobKind.concurrency_cap) takes the cap in force now instead."""
    return {kind: now_caps.get(kind, cap) for kind, cap in _caps(w["caps"]).items()}


def _ts(v: Any) -> Optional[datetime]:
    """A timestamptz from the row, or the ISO string jsonb_build_object wrote; None if unparsable."""
    if v is None or isinstance(v, datetime):
        return v
    try:
        return datetime.fromisoformat(str(v))
    except ValueError:
        return None


def _age(now: datetime, since: Optional[datetime]) -> float:
    return max(0.0, (now - since).total_seconds()) if since is not None else 0.0


def _latest(*ts: Optional[datetime]) -> Optional[datetime]:
    known = [t for t in ts if t is not None]
    return max(known) if known else None


def _yielding(w: Mapping, workers: Iterable[Mapping]) -> bool:
    """queue.newer_worker_alive from the sampler's side: a live worker of a newer task revision makes
    this one stop claiming (AA-711). Unknown revision never yields."""
    rev = w.get("task_revision")
    if rev is None:
        return False
    return any(o.get("fresh") and o.get("task_revision") is not None and o["task_revision"] > rev
               for o in workers)


def attempt_started(row: Mapping) -> Optional[datetime]:
    return _ts(row.get("attempt_started_at")) or _ts(row.get("started_at"))


def backlog_sample(queued: Iterable[Mapping], running: Iterable[Mapping], workers: Iterable[Mapping],
                   kinds: Mapping[str, Any], now: datetime,
                   last_freed_at: Optional[datetime] = None, held: Iterable[str] = ()) -> dict:
    """Pure. `queued`: rows of QUEUED_DUE_SQL (per kind); `running`: RUNNING_SQL; `workers`:
    WORKERS_SQL; `kinds`: the registry (name -> JobKind: background, monitor, expected_seconds); `now` and
    `last_freed_at`: CLOCK_SQL (the DB clock, so ages never mix two clocks). AA-1025 H2: `held` = the kinds the
    workers hold back now (capacity backpressure): their due rows wait by design and are not starved."""
    held = frozenset(held)
    queued, running, workers = list(queued), list(running), list(workers)

    # ── overdue running ──
    overdue = []
    factor = overdue_factor()
    for r in running:
        k = kinds.get(r["kind"])
        expected = int(getattr(k, "expected_seconds", None) or DEFAULT_EXPECTED_SECONDS)
        age = _age(now, attempt_started(r))
        if age > factor * expected:
            overdue.append({"id": str(r["id"]), "kind": r["kind"], "age_s": round(age), "expected_s": expected})

    # ── starved queued ──
    background = frozenset(name for name, k in kinds.items() if getattr(k, "background", False))
    # AA-1178: the monitoring lane (its own slots and running cap, outside the background group cap); the caps in
    # force are read once per sample, so every worker of this sample is judged on the same values.
    monitor = frozenset(name for name in background if getattr(kinds[name], "monitor", False))
    background_max, monitor_max = lanes.background_max_running(), lanes.monitor_max_running()
    now_caps = {name: k.cap() for name, k in kinds.items() if getattr(k, "concurrency_cap", None) is not None}
    running_by_kind: dict[str, int] = {}
    for r in running:
        running_by_kind[r["kind"]] = running_by_kind.get(r["kind"], 0) + 1
    live = [w for w in workers if w.get("alive")]
    claimers = []   # (worker, caps it would pass to claim() now, when its capacity last freed)
    for w in live:
        if _yielding(w, workers):
            continue
        mine = [r for r in running if r.get("locked_by") == w["worker_id"]]
        running_mon = sum(1 for r in mine if r["kind"] in monitor)
        running_bg = sum(1 for r in mine if r["kind"] in background and r["kind"] not in monitor)
        free = int(w["max_parallel"]) - (len(mine) - running_mon)      # main slots (AA-1178: monitors have their own)
        claim_caps = claim_caps_for(int(w["max_parallel"]), _caps_in_force(w, now_caps), free, running_bg, background,
                                    running_monitor=running_mon, monitor=monitor,
                                    background_max=background_max, monitor_max=monitor_max)
        claim_caps = leave_a_slot(claim_caps, int(w["max_parallel"]), [r["kind"] for r in mine])   # AA-1474
        if not claim_caps:
            continue
        claimers.append((w, claim_caps, _latest(last_freed_at, _ts(w.get("started_at")))))
    live_kinds = set().union(*(_caps(w["caps"]) for w in live)) if live else set()
    last_seen = _latest(*(_ts(w.get("last_seen_at")) for w in workers))

    starved = {}
    for q in queued:
        kind, oldest = q["kind"], _ts(q["oldest_run_after"])
        if not live:
            reason, since = "no_live_worker", _latest(oldest, last_seen)
        elif kind not in live_kinds:
            reason, since = "unregistered", oldest
        elif kind in held:
            continue   # AA-1025 H2: the capacity backpressure holds it (a prod circuit, the bulk pause): by design
        else:
            frees = [freed for _w, cc, freed in claimers
                     if kind in cc and running_by_kind.get(kind, 0) < cc[kind]]
            if not frees:
                continue   # every worker that could take it is full or at the kind's cap: by design
            # the worker whose capacity has been free the longest; unknown = since run_after
            earliest = min(frees, key=lambda t: t or datetime.min.replace(tzinfo=now.tzinfo))
            reason, since = "claimable", _latest(oldest, earliest)
        starved[kind] = {"reason": reason, "ready": int(q["n"]), "age_s": round(_age(now, since))}

    return {
        "oldest_queued_age_seconds": float(max((s["age_s"] for s in starved.values()), default=0)),
        "overdue_running_jobs": len(overdue),
        "starved": starved,
        "overdue": overdue[:10],
        "queued_due": sum(int(q["n"]) for q in queued),
        "running": len(running),
        "live_workers": len(live),
        "held": sorted(held & {q["kind"] for q in queued}),
    }


async def sample(pool, kinds: Mapping[str, Any]) -> dict:
    """Reads the four sets on one connection and returns backlog_sample()."""
    async with pool.acquire() as conn:
        clock = await conn.fetchrow(CLOCK_SQL)
        queued = await conn.fetch(QUEUED_DUE_SQL)
        running = await conn.fetch(RUNNING_SQL)
        workers = await conn.fetch(WORKERS_SQL)
    from shared.llm_client import capacity  # lazy: the gateway package is heavy
    hold = await capacity.claim_hold(pool, with_pressure=False)   # never raises; the workers' TPM pressure not seen
    return backlog_sample([dict(r) for r in queued], [dict(r) for r in running], [dict(r) for r in workers],
                          kinds, clock["now"], clock["last_freed_at"], capacity.held_kinds(hold.lines(), kinds))
