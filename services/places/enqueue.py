"""AA-712 — enqueue the place-pipeline jobs (ADR 0003 layer A: triggers only enqueue).

  place_extract     per tour; from the end of A3 atomize (key place_extract:<version_id>:<atomize
                    job>), set-active / restore (reuses a queued job of the same tour) and the admin
                    backfill (key per batch).
  place_geocode     platform, debounced: ONE queued job absorbs every enqueue; its start slides to
                    now + debounce, capped at created_at + MAX_WAIT_S (the recompute pattern, AA-743).
  tour_graph_build  platform, debounced the same way.
                    AA-990: after a Geoapify credit stop it is queued ONCE for the next credit reset
                    (enqueue_after_credit_reset: next 00:00 UTC + 10 min + jitter, key per reset day, suffixed with the
                    stopping job when that row is no longer queued); later
                    debounced enqueues coalesce into that row and GREATEST() keeps its run_after.
  place_shape       AA-847, platform, debounced the same way: geometry of line places (rivers, roads, trails),
                    enqueued by place_geocode when it stored a new line, and by the admin shapes backfill.

Every trigger is best-effort: callers wrap these in try/except — a place job must never fail a
publish, an atomize or an admin action.
"""
from __future__ import annotations

import os
import random
from datetime import datetime, timedelta, timezone
from typing import Optional

import structlog

from shared.jobs.registry import enqueue

logger = structlog.get_logger()

# S236 (Nghiệp, paid-run rule): automatic triggers (end of A3 atomize, place-card relink) only enqueue
# place_extract when this env var is on. Default off until the 3-tour trial and the first country
# pass; the admin backfill endpoint is not gated (it is the controlled way to run batches).
AUTO_ENV = "PLACE_PIPELINE_AUTO"
_ON_VALUES = {"1", "true", "on", "yes"}


def auto_enabled() -> bool:
    return os.environ.get(AUTO_ENV, "").strip().lower() in _ON_VALUES


# AA-989 (S252 decision 1, "maintain what exists"): with PLACE_PIPELINE_AUTO off, an automatic trigger still queues
# place_extract for a tour whose source ALREADY has a place build — keeping the built layer in step with its atoms
# (re-sync is small and budget-guarded: days call only when the text changed and the rules miss an overnight, embeds
# only for new texts, debounced geocode under its own budget). Coverage expansion (a source never built) stays gated.
_BUILT_SQL = """
    SELECT EXISTS (
        SELECT 1 FROM silver_aa_internal.raw_tours rt
          JOIN geo.tour_build b ON b.source_id = COALESCE(rt.source_group_id, rt.tour_id)::text
         WHERE rt.tour_id = $1::uuid AND b.status <> 'retired') AS built
"""


async def source_is_built(db, tour_id: str) -> bool:
    """Whether the tour's source has a place build (not retired). raw_tours is FORCE-RLS: read with app.tenant_id
    pinned to the AA master tenant for this transaction (store._catalog_fetch)."""
    from services.places import store
    async with db.acquire() as conn:
        rows = await store._catalog_fetch(conn, _BUILT_SQL, str(tour_id))
    return bool(rows and rows[0]["built"])


async def auto_allowed(db, tour_id: str) -> tuple[bool, str]:
    """(allowed, why) for an automatic place_extract of this tour."""
    if auto_enabled():
        return True, "auto"
    if await source_is_built(db, tour_id):
        return True, "maintain_built"
    return False, f"{AUTO_ENV} off and the source has no place build"


EXTRACT_KIND = "place_extract"
GEOCODE_KIND = "place_geocode"
GRAPH_KIND = "tour_graph_build"
SHAPE_KIND = "place_shape"
DEBOUNCE_S = 180      # = recompute WAVE_DEBOUNCE_S
MAX_WAIT_S = 1200     # = recompute MAX_WAIT_S

# The oldest QUEUED job of a platform kind absorbs this enqueue (FOR UPDATE SKIP LOCKED + status
# re-check: a job being claimed right now is left alone and a new one is queued instead).
_COALESCE_SQL = """
    UPDATE shared.job j SET
        payload = j.payload || jsonb_build_object('coalesced', coalesce((j.payload->>'coalesced')::int, 0) + 1),
        run_after = GREATEST(j.run_after,
                             LEAST(j.created_at + make_interval(secs => $3), now() + make_interval(secs => $2)))
    WHERE j.id = (SELECT id FROM shared.job WHERE kind = $1 AND status = 'queued'
                  ORDER BY created_at LIMIT 1 FOR UPDATE SKIP LOCKED)
      AND j.status = 'queued'
    RETURNING j.id
"""


async def enqueue_debounced(db, kind: str, *, reason: str, created_by: str = "system",
                            debounce_s: int = DEBOUNCE_S) -> tuple[str, bool]:
    """(job_id, created) — created False when a queued job absorbed it."""
    reused = await db.fetchval(_COALESCE_SQL, kind, debounce_s, MAX_WAIT_S)
    if reused is not None:
        return str(reused), False
    run_after = datetime.now(timezone.utc) + timedelta(seconds=debounce_s) if debounce_s else None
    return await enqueue(db, kind, {"reason": reason}, created_by=created_by, run_after=run_after)


async def enqueue_place_extract(db, *, tour_id: str, version_id: Optional[str], reason: str,
                                created_by: str, idempotency_key: Optional[str] = None,
                                force: bool = False) -> tuple[str, bool]:
    """One tour. Without a key, a QUEUED place_extract of the same tour is reused (a burst of
    set-active / restore clicks queues one job)."""
    if idempotency_key is None:
        existing = await db.fetchval(
            "SELECT id FROM shared.job WHERE kind = $1 AND status = 'queued' AND payload->>'tour_id' = $2 "
            "ORDER BY created_at LIMIT 1", EXTRACT_KIND, str(tour_id))
        if existing is not None:
            return str(existing), False
    payload = {"tour_id": str(tour_id), "version_id": str(version_id) if version_id else None,
               "reason": reason, "force": bool(force)}
    return await enqueue(db, EXTRACT_KIND, payload, idempotency_key=idempotency_key, created_by=created_by)


async def after_atomize(db, *, tour_id: str, version_id: str, atomize_job_id: Optional[str]) -> dict:
    """End of A3 atomize (publish, re-upload, admin re-atomize). Keyed on the content version and
    the atomize job, so a retried atomize job does not queue twice, while an admin re-atomize of
    the same version (new atomize job) does rebuild — its atoms may have changed."""
    allowed, why = await auto_allowed(db, tour_id)
    if not allowed:
        logger.info("place_extract_auto_off", tour_id=str(tour_id), version_id=str(version_id))
        return {"place_extract_job": None, "place_extract_skipped": why}
    key = f"{EXTRACT_KIND}:{version_id}" + (f":{atomize_job_id}" if atomize_job_id else "")
    job_id, created = await enqueue_place_extract(
        db, tour_id=tour_id, version_id=version_id, reason="a3_atomize", created_by="a3_atomize",
        idempotency_key=key)
    return {"place_extract_job": job_id, "place_extract_job_reused": not created, "place_extract_trigger": why}


async def after_atom_curation(db, *, tour_id: str, atom_id: str, created_by: str) -> Optional[str]:
    """AA-1428: a person deleted an atom or brought it back: the tour's places are built on its atoms, so they follow
    (one queued job per tour; the same gate as after an atomize). Best effort, never raises. The job id, or None."""
    try:
        allowed, _why = await auto_allowed(db, tour_id)
        if not allowed:
            return None
        job_id, _ = await enqueue_place_extract(db, tour_id=tour_id, version_id=None, reason=f"atom_curated:{atom_id}",
                                                created_by=created_by)
        return job_id
    except Exception as exc:  # noqa: BLE001
        logger.warning("place_extract_after_curation_failed", tour_id=str(tour_id), error=type(exc).__name__)
        return None


async def after_liveness_change(db, *, tour_id: str, new_status: str, created_by: str) -> dict:
    """Master status change / trash / restore / set-active. Views filter liveness themselves, so a
    tour leaving needs only a graph rebuild; a tour (re-)entering also gets its places extracted
    (free when its hashes are unchanged)."""
    out: dict = {}
    if new_status == "active":
        job_id, _ = await enqueue_place_extract(
            db, tour_id=tour_id, version_id=None, reason=f"status:{new_status}", created_by=created_by)
        out["place_extract_job"] = job_id
    job_id, _ = await enqueue_debounced(db, GRAPH_KIND, reason=f"status:{new_status}:{tour_id}",
                                        created_by=created_by)
    out["graph_job"] = job_id
    return out


# ── AA-847 Problem 2: the automatic duplicate-place merge ───────────────────────────────────────────────────────────
# place_dedupe  platform, debounced the same way: enqueued by place_geocode when it wrote or moved a destination, by
#               place_shape when a shape is drawn (the lines lane calls enqueue_dedupe), by a merge undo and by the
#               admin run endpoint. Default payload mode "apply" (writes only for allow-listed countries in mode apply).
DEDUPE_KIND = "place_dedupe"


# AA-997: re-locate model-placed destinations through the geocoder-only path (admin POST /admin/places/relocate; dry
# run first). Background, cap 1, shares the Geoapify lock with place_geocode / place_shape.
RELOCATE_KIND = "place_relocate"


async def enqueue_dedupe(db, *, reason: str, created_by: str = "system") -> tuple[str, bool]:
    return await enqueue_debounced(db, DEDUPE_KIND, reason=reason, created_by=created_by)


# ── AA-990: resume geocoding after the Geoapify daily credit limit ──────────────────────────────────────────────────
# The credit guard counts per UTC day (store.geocoder_requests_today). A place_geocode run that stops on it queues the
# next run for just after the reset, so the pending names drain without a person (before AA-990 nothing ran until the
# next place_extract). 10 min after midnight leaves Geoapify's own day switch some slack; the jitter spreads it.
CREDIT_RESET_DELAY_S = 600
CREDIT_RESET_JITTER_S = 300

# Every QUEUED geocode job (e.g. one a place_extract queued during the run) waits for the reset too: run now it would
# find no credits, defer every name and relink for nothing (the "names 400, resolved 0" runs every 20 min, RC2).
_DEFER_QUEUED_SQL = """
    UPDATE shared.job SET run_after = $2
     WHERE kind = $1 AND status = 'queued' AND run_after < $2
    RETURNING id
"""
_QUEUED_SQL = "SELECT id FROM shared.job WHERE kind = $1 AND status = 'queued' ORDER BY created_at LIMIT 1"


def next_credit_reset(now: Optional[datetime] = None, *, jitter_s: Optional[int] = None) -> datetime:
    """The next UTC midnight + CREDIT_RESET_DELAY_S + jitter (0..CREDIT_RESET_JITTER_S s; pass jitter_s to pin it)."""
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    midnight = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    jitter = random.randint(0, CREDIT_RESET_JITTER_S) if jitter_s is None else jitter_s
    return midnight + timedelta(seconds=CREDIT_RESET_DELAY_S + jitter)


_STATUS_SQL = "SELECT status FROM shared.job WHERE id = $1::uuid"


async def enqueue_after_credit_reset(db, *, reason: str, created_by: str = GEOCODE_KIND,
                                     now: Optional[datetime] = None,
                                     caller_job_id: Optional[str] = None) -> tuple[str, datetime, bool]:
    """(job_id, run_after, created). Queued geocode jobs are moved to the reset; when one exists it is the next run,
    otherwise one job is enqueued with the idempotency key `place_geocode:credit_reset:<reset day>` (a second stop the
    same day returns the same row).

    The key's row is reused only while it is still QUEUED and is not the caller: a cancelled one (an operator cleared
    it) or the reset row itself running out of credits again (an admin retry or release ran it early) would otherwise
    leave nothing queued. Then the key is suffixed with the caller's job id, and as a last resort no key is used
    (place_geocode runs at concurrency 1, so the queued-row check above already keeps it to one row)."""
    at = next_credit_reset(now)
    moved = await db.fetch(_DEFER_QUEUED_SQL, GEOCODE_KIND, at)
    existing = moved[0]["id"] if moved else await db.fetchval(_QUEUED_SQL, GEOCODE_KIND)
    if existing is not None:
        return str(existing), at, False
    day_key = f"{GEOCODE_KIND}:credit_reset:{at:%Y-%m-%d}"
    keys: list[Optional[str]] = [day_key] + ([f"{day_key}:{caller_job_id}"] if caller_job_id else []) + [None]
    for key in keys:
        job_id, created = await enqueue(db, GEOCODE_KIND, {"reason": reason}, created_by=created_by, run_after=at,
                                        idempotency_key=key)
        if created or key is None:
            return job_id, at, created
        if job_id != str(caller_job_id) and await db.fetchval(_STATUS_SQL, job_id) == "queued":
            return job_id, at, False
        logger.info("place_geocode_reset_key_used", key=key, job=job_id)
    raise AssertionError("unreachable: the keyless enqueue always returns")
