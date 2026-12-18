"""AA-1428 — the stored runs of the tour sync check and how each rerun wave was closed (CIS 552)."""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Iterable, Optional

from services.tour_sync.runner import Run

INSERT_SQL = """
    INSERT INTO shared.tour_sync_run (trigger, job_id, requested_by, started_at, finished_at, status, queue_open,
                                      failing, checks)
    VALUES ($1, $2::uuid, $3, $4, $5, $6, $7, $8, $9::jsonb) RETURNING run_id::text"""
LATEST_SQL = """
    SELECT run_id::text AS run_id, trigger, job_id::text AS job_id, requested_by, started_at, finished_at, status,
           queue_open, failing, checks
      FROM shared.tour_sync_run ORDER BY started_at DESC LIMIT 1"""
# The newest run stays whatever its age: Today and the wave gate read it.
PRUNE_SQL = """
    DELETE FROM shared.tour_sync_run r WHERE r.started_at < now() - make_interval(days => $1)
       AND r.run_id <> (SELECT x.run_id FROM shared.tour_sync_run x ORDER BY x.started_at DESC LIMIT 1)"""
CLOSE_SQL = """
    INSERT INTO shared.rerun_wave_close (wave_id, closed_by, run_id, override_reason, failing)
    VALUES ($1::uuid, $2, $3::uuid, $4, $5::jsonb) ON CONFLICT (wave_id) DO NOTHING"""
CLOSES_SQL = """
    SELECT wave_id::text AS wave_id, closed_at, closed_by, run_id::text AS run_id, override_reason, failing
      FROM shared.rerun_wave_close WHERE wave_id = ANY($1::uuid[])"""
# The last waves an administrator closed without a passing run, for the page.
OVERRIDES_SQL = """
    SELECT w.name, c.closed_at, c.override_reason AS reason, jsonb_array_length(c.failing) AS failing
      FROM shared.rerun_wave_close c JOIN shared.rerun_wave w ON w.id = c.wave_id
     WHERE c.override_reason IS NOT NULL ORDER BY c.closed_at DESC LIMIT 5"""
# Today's row: the newest run that proved something, when it failed, and since when every such run has failed; and since
# when nothing has been proved at all (the first run when none ever did), when that is longer than $1 hours.
OPEN_SQL = """
    WITH proved AS (SELECT failing, status, started_at FROM shared.tour_sync_run WHERE status <> 'not_ready'
                     ORDER BY started_at DESC LIMIT 1),
         last AS (SELECT COALESCE((SELECT started_at FROM proved),
                                  (SELECT min(started_at) FROM shared.tour_sync_run)) AS at)
    SELECT CASE WHEN p.status = 'failed' THEN p.failing ELSE 0 END AS count,
           CASE WHEN p.status = 'failed' THEN (
                SELECT min(f.started_at) FROM shared.tour_sync_run f WHERE f.status = 'failed'
                   AND f.started_at > COALESCE((SELECT max(g.started_at) FROM shared.tour_sync_run g
                                                 WHERE g.status = 'passed'), '-infinity'))
               END AS oldest_at,
           CASE WHEN last.at < now() - make_interval(hours => $1) THEN last.at END AS unproven_since
      FROM last LEFT JOIN proved p ON true"""


def _loads(value: Any) -> Any:
    return json.loads(value) if isinstance(value, str) else value


async def save(conn, run: Run, *, trigger: str, job_id: Optional[str], requested_by: Optional[str]) -> str:
    return await conn.fetchval(INSERT_SQL, trigger, job_id, requested_by, run.started_at, run.finished_at, run.status,
                               run.queue_open, len(run.failing), json.dumps(run.results))


async def latest(conn) -> Optional[dict]:
    row = await conn.fetchrow(LATEST_SQL)
    return {**dict(row), "checks": _loads(row["checks"])} if row else None


async def prune(conn, keep_days: int) -> int:
    return int((await conn.execute(PRUNE_SQL, keep_days)).split()[-1])


async def open_summary(conn, unproven_hours: int) -> Optional[dict]:
    """{count, oldest_at} of the checks that fail now and ``unproven_since`` (no run has proved anything for longer
    than ``unproven_hours``), or None when there is neither. A run that proves nothing does not hide the last one that
    did."""
    row = await conn.fetchrow(OPEN_SQL, unproven_hours)
    return dict(row) if row and (row["count"] or row["unproven_since"]) else None


async def record_close(conn, wave_id: str, *, closed_by: str, run_id: Optional[str], reason: Optional[str],
                       failing: Iterable[dict]) -> None:
    await conn.execute(CLOSE_SQL, wave_id, closed_by[:128], run_id, reason, json.dumps(list(failing)))


async def closes(conn, wave_ids: Iterable[str]) -> dict[str, dict]:
    """wave id -> how it was closed."""
    def view(r) -> dict:
        d = {**dict(r), "failing": _loads(r["failing"])}
        d["closed_at"] = d["closed_at"].isoformat() if isinstance(d["closed_at"], datetime) else d["closed_at"]
        return d
    return {r["wave_id"]: view(r) for r in await conn.fetch(CLOSES_SQL, list(wave_ids))}


async def overrides(conn) -> list[dict]:
    return [dict(r) for r in await conn.fetch(OVERRIDES_SQL)]


__all__ = ["closes", "latest", "open_summary", "overrides", "prune", "record_close", "save"]
