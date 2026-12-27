"""AA-1305: the tours of one rewrite run in the job queue: how many run at once, and stopping the ones that wait.

A rewrite run (services/content_generation/s1_rewrite_run.py) is a set of `s1_rewrite` jobs that carry the same
``rewrite_run_id`` in their payload. All of them are queued at the start; the claim (queue.claim) leaves a job of a run
in the queue while ``cis.ops.rewrite_run_parallel_tours`` tours of the same run are running (lanes.rewrite_run_parallel,
read at every claim). The claim holds one advisory lock over every worker, so the limit is exact. Jobs without a run
(a rerun wave, Regenerate) keep the kind's own cap only."""
from __future__ import annotations

from typing import Any

RUN_KEY = "rewrite_run_id"          # payload key of every job of a run (the rewrites and their SEO prefetch)
REWRITE_KIND = "s1_rewrite"
PREFETCH_KIND = "s1_seo_prefetch"

_RUNNING_OF_RUN = (f"SELECT 1 FROM shared.job s WHERE s.kind = '{REWRITE_KIND}' AND s.status = 'running' "
                   f"AND s.payload ->> '{RUN_KEY}' = j.payload ->> '{RUN_KEY}'")
_OF_RUN = f"j.kind = '{REWRITE_KIND}' AND j.payload ? '{RUN_KEY}'"
# A queued job (alias `j`) that waits behind the running tours of its own run: by design, never "starved" (backlog.py).
WAITS_BEHIND_RUN_SQL = f"({_OF_RUN} AND EXISTS ({_RUNNING_OF_RUN}))"


def hold_full_runs_sql(limit: str) -> str:
    """The claim's condition: not a tour of a run that already runs ``limit`` (a SQL expression) tours."""
    return (f"AND NOT ({_OF_RUN} AND (SELECT count(*) FROM ({_RUNNING_OF_RUN}) running_of_run) >= {limit})")


# Only a tour that never started: one a deploy released (`started_at` set, back in the queue) goes on and finishes, and
# a cancelled job without `started_at` does not count towards a person's daily limit (s1_daily_cap.USAGE_SQL).
_STOP_TOURS_SQL = f"""
    UPDATE shared.job j SET status = 'cancelled', cancel_requested = true, finished_at = now(), updated_at = now(),
           error = 'stopped by staff before it started'
     WHERE {_OF_RUN} AND j.payload ->> '{RUN_KEY}' = $1 AND j.status = 'queued' AND j.started_at IS NULL
 RETURNING j.id
"""
# A prefetch that has not started buys only for the tours that go on; with none left it is cancelled.
_TRIM_PREFETCH_SQL = f"""
    WITH left_over AS (
        SELECT coalesce(jsonb_agg(r.payload ->> 'tour_id'), '[]'::jsonb) AS ids
          FROM shared.job r
         WHERE r.kind = '{REWRITE_KIND}' AND r.payload ->> '{RUN_KEY}' = $1 AND r.status IN ('queued', 'running')
    ), trimmed AS (
        SELECT p.id, coalesce((SELECT jsonb_agg(t.id ORDER BY t.o)
                                 FROM jsonb_array_elements_text(p.payload -> 'tour_ids') WITH ORDINALITY AS t(id, o)
                                WHERE left_over.ids ? t.id), '[]'::jsonb) AS keep
          FROM shared.job p, left_over
         WHERE p.kind = '{PREFETCH_KIND}' AND p.payload ->> '{RUN_KEY}' = $1 AND p.status = 'queued'
    )
    UPDATE shared.job j SET payload = CASE WHEN keep = '[]'::jsonb THEN j.payload
                                           ELSE jsonb_set(j.payload, '{{tour_ids}}', keep) END,
           status = CASE WHEN keep = '[]'::jsonb THEN 'cancelled' ELSE j.status END,
           cancel_requested = (keep = '[]'::jsonb),
           finished_at = CASE WHEN keep = '[]'::jsonb THEN now() ELSE j.finished_at END, updated_at = now()
      FROM trimmed WHERE j.id = trimmed.id AND j.status = 'queued'
"""


async def stop_waiting(pool: Any, run_id: str) -> int:
    """Cancels the tours of the run that have not started; returns how many. Running tours are left alone."""
    async with pool.acquire() as conn, conn.transaction():
        stopped = await conn.fetch(_STOP_TOURS_SQL, run_id)
        if stopped:
            await conn.execute(_TRIM_PREFETCH_SQL, run_id)
    return len(stopped)
