"""AA-1428 — one queued job per subject: later enqueues fold into it and push its start back.

The same sliding debounce as the platform `recompute` (AA-743) and the place kinds (services/places/enqueue.py), for a
kind whose queue also holds other jobs: ``match`` names the payload keys of the jobs that may be folded into, so a purge
of one lifecycle event or a run an administrator asked for is never absorbed. A job that is being claimed, or already
runs, is left alone: what changed after it started needs its own run.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Optional

from shared.jobs import queue

DEBOUNCE_S = 180    # technical-constant: = recompute WAVE_DEBOUNCE_S; a burst of one wave folds into one job
MAX_WAIT_S = 1200   # technical-constant: = recompute MAX_WAIT_S and the deploy gate horizon (DEPLOY_GATE_HORIZON_S)

COALESCE_SQL = """
    UPDATE shared.job j SET
        payload = j.payload || jsonb_build_object('coalesced', coalesce((j.payload->>'coalesced')::int, 0) + 1),
        run_after = GREATEST(j.run_after,
                             LEAST(j.created_at + make_interval(secs => $4), now() + make_interval(secs => $3)))
    WHERE j.id = (SELECT id FROM shared.job WHERE kind = $1 AND status = 'queued' AND payload @> $2::jsonb
                  ORDER BY created_at LIMIT 1 FOR UPDATE SKIP LOCKED)
      AND j.status = 'queued'
    RETURNING j.id
"""


async def enqueue_coalesced(db, kind: str, payload: dict, *, match: dict, created_by: str,
                            debounce_s: int = DEBOUNCE_S, max_wait_s: int = MAX_WAIT_S,
                            max_attempts: Optional[int] = None) -> tuple[str, bool]:
    """(job id, created). ``match`` must be part of ``payload``; created False: a queued job absorbed this one."""
    reused = await db.fetchval(COALESCE_SQL, kind, json.dumps(match), debounce_s, max_wait_s)
    if reused is not None:
        return str(reused), False
    kw = {"max_attempts": max_attempts} if max_attempts else {}
    return await queue.enqueue(db, kind, payload, created_by=created_by,
                               run_after=datetime.now(timezone.utc) + timedelta(seconds=debounce_s), **kw)


__all__ = ["COALESCE_SQL", "DEBOUNCE_S", "MAX_WAIT_S", "enqueue_coalesced"]
