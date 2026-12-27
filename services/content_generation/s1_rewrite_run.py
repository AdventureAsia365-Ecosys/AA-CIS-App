"""AA-1305: a tour rewrite run that lives on the server.

One request queues every chosen tour; nothing of the run is kept in the browser. A run is not a table of its own: it is
the `s1_rewrite` jobs (and their one `s1_seo_prefetch` job) that carry the same ``rewrite_run_id`` in `shared.job`, so
the run is always what the jobs say, for as long as the job rows are kept.

- **All or none.** The tours are checked and queued in one transaction under one advisory lock (two starts cannot take
  the same tour). One tour that cannot be rewritten refuses the run and names the reason of each (:func:`refusals`).
- **Never paid twice.** The run id comes from the person and the ``client_key`` of the request (:func:`run_id_of`): a
  double click or a retry returns the run that exists. A tour with a queued or running rewrite is refused.
- **Limits.** Tours per run = ``cis.spend.rerun_wave_max_tours`` (the size limit a rerun wave already has); tours at
  once = ``cis.ops.rewrite_run_parallel_tours``, enforced where jobs are claimed (shared/jobs/run_slots.py).
- **Unchanged.** Each tour is the same job the single route queues: the daily AI limit, the run cap, the approval rule
  and the hand-edit lock apply as there.
"""
from __future__ import annotations

import uuid
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, AsyncIterator, Optional, Sequence

import structlog

from services.content_generation import human_lock
from shared import settings
from shared.jobs import lanes
from shared.jobs.registry import enqueue
from shared.jobs.run_slots import PREFETCH_KIND, REWRITE_KIND, RUN_KEY

logger = structlog.get_logger()

MAX_TOURS_SETTING = "cis.spend.rerun_wave_max_tours"
NO_SEO_MODE = "minimal"             # the SEO mode that buys no keyword data, so no prefetch

NOT_AVAILABLE, LOCKED, IN_PROGRESS = "not_available", "locked", "in_progress"

_NAMESPACE = uuid.UUID("a1305000-0000-4000-8000-000000000001")
_LOCK_SQL = "SELECT pg_advisory_xact_lock(hashtextextended('s1_rewrite_run_start', 1305))"

# The same floor as the tour list of the page (GET /admin/tours): active, not deleted, with an itinerary.
_TOURS_SQL = """
    SELECT tour_id::text AS tour_id, src_name, batch_id::text AS batch_id,
           (source_status = 'active' AND deleted_at IS NULL AND btrim(coalesce(src_itineraries, '')) <> '') AS available
      FROM silver_aa_internal.raw_tours WHERE tour_id = ANY($1::uuid[])
"""
# A rewrite of the tour on its way, by every job that writes one: the rewrite itself, or a batch that lists the tour.
# $2: the caller's own job key, never counted against itself (a double click finds its own job); NULL counts every job.
_IN_PROGRESS_SQL = """
    SELECT DISTINCT t.id FROM shared.job j
      JOIN unnest($1::text[]) AS t(id)
        ON j.payload ->> 'tour_id' = t.id
        OR (jsonb_typeof(j.payload -> 'tour_ids') = 'array' AND j.payload -> 'tour_ids' ? t.id)
     WHERE j.status IN ('queued', 'running') AND ($2::text IS NULL OR j.idempotency_key IS DISTINCT FROM $2)
       AND (j.kind IN ('s1_rewrite', 's1_batch_ingest')
            OR (j.kind = 'llm_batch' AND j.payload ->> 'consumer' = 's1_attempt1'))
"""

_RUN_JOBS_SQL = f"""
    SELECT j.id::text AS job_id, j.payload ->> '{RUN_KEY}' AS run_id, j.payload ->> 'tour_id' AS tour_id,
           (j.payload ->> 'rewrite_run_position')::int AS position, j.payload ->> 'seo_mode' AS seo_mode,
           j.status, j.created_by, j.created_at, j.started_at, j.finished_at, left(j.error, 60) AS error,
           j.progress ->> 'current_stage' AS stage, coalesce((j.progress ->> 'writer_retries')::int, 0) AS retries,
           j.result ->> 'version_id' AS version_id, (j.result ->> 'quality_score')::float8 AS quality_score,
           j.result ->> 'outcome' AS outcome, coalesce((j.result ->> 'skipped')::boolean, false) AS skipped,
           rt.src_name AS name, rt.country, coalesce(au.display_name, au.username) AS started_by_name
      FROM shared.job j
      LEFT JOIN silver_aa_internal.raw_tours rt ON rt.tour_id = (j.payload ->> 'tour_id')::uuid
      LEFT JOIN shared.admin_users au ON j.created_by = 'admin:' || au.id::text
     WHERE j.kind = '{REWRITE_KIND}' AND j.payload ->> '{RUN_KEY}' = ANY($1::text[])
     ORDER BY j.created_at DESC, position
"""
_PREFETCH_SQL = f"""
    SELECT payload ->> '{RUN_KEY}' AS run_id, status FROM shared.job
     WHERE kind = '{PREFETCH_KIND}' AND payload ->> '{RUN_KEY}' = ANY($1::text[])
"""
# The runs a person may want to see: every run still going, the newest run, and the caller's own newest run.
_CURRENT_SQL = f"""
    SELECT payload ->> '{RUN_KEY}' AS run_id FROM shared.job
     WHERE kind = '{REWRITE_KIND}' AND status IN ('queued', 'running') AND payload ? '{RUN_KEY}'
    UNION
    (SELECT payload ->> '{RUN_KEY}' FROM shared.job WHERE kind = '{REWRITE_KIND}' AND payload ? '{RUN_KEY}'
      ORDER BY created_at DESC LIMIT 1)
    UNION
    (SELECT payload ->> '{RUN_KEY}' FROM shared.job
      WHERE kind = '{REWRITE_KIND}' AND payload ? '{RUN_KEY}' AND created_by = $1 ORDER BY created_at DESC LIMIT 1)
"""


class RunRefused(Exception):
    """The run was not started and nothing was queued. ``tours``: the tours at fault, each with its reason."""

    def __init__(self, code: str, message: str, status: int = 409, extra: Optional[dict] = None) -> None:
        super().__init__(code, message, status, extra)    # every arg, so pickle / copy rebuild it (B042)
        self.status = status
        self.detail = {"code": code, "message": message, **(extra or {})}

    def __str__(self) -> str:
        return self.detail["message"]


@dataclass(frozen=True)
class RunRequest:
    client_key: str
    tour_ids: tuple[str, ...]       # clean: lower-case ids, each once, in the order chosen
    actor: str                      # request_actor: who starts it
    base: dict                      # the job payload every tour shares (TourRunRequest fields, set by the route)

    @property
    def run_id(self) -> str:
        return run_id_of(self.actor, self.client_key)


def run_id_of(actor: str, client_key: str) -> str:
    """The run of this person's key. Two people with the same key have two runs."""
    return str(uuid.uuid5(_NAMESPACE, f"{actor}:{client_key}"))


async def limits() -> dict:
    return {"max_tours": int(await settings.aget(MAX_TOURS_SETTING)), "parallel": lanes.rewrite_run_parallel()}


def check_size(n: int, max_tours: int) -> None:
    if n == 0:
        raise RunRefused("no_tours", "Choose at least one tour.", status=422)
    if n > max_tours:
        raise RunRefused("too_many_tours", f"One run takes at most {max_tours} tours. Choose fewer tours.", status=422,
                         extra={"max_tours": max_tours, "setting": MAX_TOURS_SETTING})


async def existing(db: Any, req: RunRequest) -> bool:
    """True when the run of this key was queued before. The same key with other tours is refused."""
    rows = await db.fetch(f"SELECT payload ->> 'tour_id' AS tour_id FROM shared.job "
                          f"WHERE kind = '{REWRITE_KIND}' AND payload ->> '{RUN_KEY}' = $1", req.run_id)
    if not rows:
        return False
    if {r["tour_id"] for r in rows} != set(req.tour_ids):
        raise RunRefused("client_key_used", "This start was already used for other tours. Start the run again.")
    return True


async def in_progress(conn: Any, tour_ids: Sequence[str], own_key: Optional[str] = None) -> set[str]:
    """The tours among ``tour_ids`` that a queued or running job is rewriting, the job of ``own_key`` left out."""
    return {r["id"] for r in await conn.fetch(_IN_PROGRESS_SQL, list(tour_ids), own_key)}


async def refusals(conn: Any, tour_ids: Sequence[str]) -> tuple[list[dict], dict[str, dict]]:
    """(the tours that cannot be rewritten now, each with its reason; the row of every tour that exists)."""
    ids = list(tour_ids)
    rows = {r["tour_id"]: dict(r) for r in await conn.fetch(_TOURS_SQL, ids)}
    locked = await human_lock.locks_of(conn, ids)
    busy = await in_progress(conn, ids)
    out = []
    for tid in ids:
        row = rows.get(tid)
        reason = (NOT_AVAILABLE if row is None or not row["available"] else LOCKED if tid in locked
                  else IN_PROGRESS if tid in busy else None)
        if reason:
            out.append({"tour_id": tid, "name": row["src_name"] if row else None, "reason": reason})
    return out, rows


async def _queue(conn: Any, req: RunRequest, rows: dict[str, dict], fallback_batch: str) -> None:
    """The jobs of the run, in order: the SEO prefetch first (a rewrite waits for its row), then the tours."""
    base_time = await conn.fetchval("SELECT now()")     # the claim orders by run_after: one microsecond per tour
    if req.base.get("seo_mode") != NO_SEO_MODE:
        await enqueue(conn, PREFETCH_KIND, {"tour_ids": list(req.tour_ids), "tenant_id": req.base["tenant_id"],
                                            RUN_KEY: req.run_id},
                      idempotency_key=f"s1_run:{req.run_id}:seo", created_by=req.actor, run_after=base_time)
    for n, tid in enumerate(req.tour_ids, start=1):
        payload = {**req.base, "tour_id": tid, "batch_id": rows[tid]["batch_id"] or fallback_batch,
                   RUN_KEY: req.run_id, "rewrite_run_position": n}
        await enqueue(conn, REWRITE_KIND, payload, idempotency_key=f"s1_run:{req.run_id}:{tid}", created_by=req.actor,
                      run_after=base_time + timedelta(microseconds=n))


@asynccontextmanager
async def _transaction(db: Any) -> AsyncIterator[Any]:
    """One transaction on ``db``: a pool, or the connection s1_daily_cap.reserve holds the person's limit on."""
    if hasattr(db, "acquire"):
        async with db.acquire() as conn, conn.transaction():
            yield conn
    else:
        async with db.transaction():
            yield db


async def start(db: Any, req: RunRequest, *, fallback_batch: str) -> bool:
    """Queues the whole run, or nothing. False: the run of this key was there already."""
    async with _transaction(db) as conn:
        await conn.execute(_LOCK_SQL)
        if await existing(conn, req):
            return False
        refused, rows = await refusals(conn, req.tour_ids)
        if refused:
            raise RunRefused("tours_refused", f"{len(refused)} of {len(req.tour_ids)} tours cannot be rewritten now, "
                                              "so the run was not started.", extra={"tours": refused})
        await _queue(conn, req, rows, fallback_batch)
    logger.info("s1_rewrite_run_started", run_id=req.run_id, tours=len(req.tour_ids), actor=req.actor)
    return True


def _canonical(tour_id: str) -> str:
    """The one spelling of an id a run queues; a text that is no UUID stays as it is."""
    try:
        return str(uuid.UUID(tour_id))
    except ValueError:
        return tour_id


@asynccontextmanager
async def one_tour(db: Any, tour_id: str, *, own_key: str) -> AsyncIterator[Any]:
    """The connection to queue a single tour's rewrite on (Regenerate), under the lock of a run start: the check and the
    insert are one step, so neither a run nor another Regenerate can take the tour in between. Refuses a tour another
    job is rewriting; a tour whose job ended, failed or was cancelled is free."""
    async with _transaction(db) as conn:
        await conn.execute(_LOCK_SQL)
        if await in_progress(conn, sorted({tour_id, _canonical(tour_id)}), own_key):
            name = await conn.fetchval("SELECT src_name FROM silver_aa_internal.raw_tours WHERE tour_id::text = $1",
                                       _canonical(tour_id))
            raise RunRefused("tours_refused", "This tour is already being rewritten, so nothing was started. Try again "
                                              "when that rewrite has ended.",
                             extra={"tours": [{"tour_id": tour_id, "name": name, "reason": IN_PROGRESS}]})
        yield conn


# ── the run as the page shows it ─────────────────────────────────────────────────────────────────────────────────

def tour_status(row: Any) -> str:
    """queued / running / done / failed / stopped / skipped. A tour a deploy put back in the queue after it had
    started goes on by itself, so it still reads as running."""
    status = row["status"]
    if status == "queued":
        return "running" if row["started_at"] else "queued"
    if status == "succeeded":
        return "skipped" if row["skipped"] else "done"
    return {"running": "running", "cancelled": "stopped"}.get(status, "failed")


def _failure(row: Any, status: str) -> Optional[str]:
    """Why a tour failed, as a code the page has words for (the job's own text stays on the Jobs page)."""
    if status != "failed":
        return None
    if row["status"] == "stopped_budget":
        return "budget"
    return "ai_refused" if str(row["error"] or "").startswith("llm_access_denied") else "error"


def _tour(row: Any) -> dict:
    status = tour_status(row)
    return {"tour_id": row["tour_id"], "job_id": row["job_id"], "name": row["name"], "country": row["country"],
            "status": status, "stage": row["stage"] if status == "running" else None,
            "retrying": status == "running" and row["retries"] > 0, "failure": _failure(row, status),
            "quality_score": row["quality_score"], "version_id": row["version_id"], "outcome": row["outcome"]}


def run_view(rows: Sequence[Any], prefetch: Optional[str], *, actor: str, may_stop_any: bool) -> dict:
    """One run from its job rows. ``can_stop``: a tour still waits and the caller may stop this run."""
    first = rows[0]
    tours = [_tour(r) for r in rows]
    counts = {s: 0 for s in ("queued", "running", "done", "failed", "stopped", "skipped")}
    for t in tours:
        counts[t["status"]] += 1
    active = counts["queued"] + counts["running"] > 0
    mine = first["created_by"] == actor
    ended = [r["finished_at"] for r in rows if r["finished_at"]]
    return {"run_id": first["run_id"], "active": active, "mine": mine, "started_by": first["started_by_name"],
            "started_at": first["created_at"].isoformat(), "seo_mode": first["seo_mode"], "seo_data": prefetch,
            "finished_at": max(ended).isoformat() if ended and not active else None,
            "can_stop": counts["queued"] > 0 and (mine or may_stop_any),
            "total": len(tours), "counts": counts, "tours": tours}


async def views(db: Any, run_ids: Sequence[str], *, actor: str, may_stop_any: bool) -> list[dict]:
    """The runs, going ones first, then newest first."""
    ids = [r for r in dict.fromkeys(run_ids) if r]
    if not ids:
        return []
    by_run: dict[str, list] = {}
    for row in await db.fetch(_RUN_JOBS_SQL, ids):
        by_run.setdefault(row["run_id"], []).append(row)
    seo = {r["run_id"]: r["status"] for r in await db.fetch(_PREFETCH_SQL, ids)}
    out = [run_view(rows, seo.get(rid), actor=actor, may_stop_any=may_stop_any) for rid, rows in by_run.items()]
    return sorted(out, key=lambda v: not v["active"])       # stable: the rows come newest first


async def current(db: Any, *, actor: str, may_stop_any: bool) -> list[dict]:
    rows = await db.fetch(_CURRENT_SQL, actor)
    return await views(db, [r["run_id"] for r in rows], actor=actor, may_stop_any=may_stop_any)


__all__ = ["IN_PROGRESS", "LOCKED", "MAX_TOURS_SETTING", "NOT_AVAILABLE", "NO_SEO_MODE", "RunRefused", "RunRequest",
           "check_size", "current", "existing", "in_progress", "limits", "one_tour", "refusals", "run_id_of", "run_view", "start", "tour_status",
           "views"]
