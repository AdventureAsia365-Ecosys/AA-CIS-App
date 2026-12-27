"""AA-1442 — the agency copies a follow left out: list, then queue the follow of their tours again.

The repair of the tour sync check ``agency_copy_not_followed`` (services/tour_sync/checks/people.py; it reads the same
rows). Orchestrator only, in the CIS api container like scripts/aa1428/ (DATABASE_URL = cis_app).

    (no variable)          # DRY RUN ($0): every tour with the copies the follow left out, and the pin
    APPLY=1 PIN=<pin>      # queues one source_fanout re-check of the Master per tour, with follow_copies

The queued job marks the copies ($0) and then follows them (services/quality/t2_follow.follow): a copy the agency
edited by hand is kept and the agency told, a copy whose facts did not change is left, the others are rewritten as paid
T2 jobs within cis.content.t2_rerun_monthly_cap_usd (past it: marked and the agency told). APPLY=1 needs the PIN of a
DRY RUN: when the rows changed since, it stops with nothing queued.

Exit codes: 0 done or nothing to do, 2 refused, 3 the pin moved.
"""
from __future__ import annotations

import asyncio
import os
import sys
from typing import Callable

from scripts.aa1428.double_segment_atoms import refusal
from scripts.aa1428.pins import pin_of
from services.tour_sync.checks.people import NOT_FOLLOWED_CTE, NOT_FOLLOWED_FROM

ROWS_SQL = f"""
    WITH {NOT_FOLLOWED_CTE}
    SELECT l.tour_id::text AS tour_id, count(*)::int AS copies,
           (array_agg(c.id::text ORDER BY c.id::text)) AS version_ids
      {NOT_FOLLOWED_FROM} GROUP BY l.tour_id ORDER BY l.tour_id"""
ACTOR = "script:aa1442_follow_copies"


async def run(pool, env: dict, *, out: Callable = print) -> int:
    from services.quality import source_fanout
    from shared.jobs import queue

    async with pool.acquire() as conn:
        rows = [dict(r) for r in await conn.fetch(ROWS_SQL)]
        now = await conn.fetchval("SELECT now() AS ok")
    pin = pin_of(f"{r['tour_id']} {' '.join(r['version_ids'])}" for r in rows)
    for r in rows:
        out(f"  tour={r['tour_id']} copies_left_out={r['copies']}")
    out(f"tours_with_copies_left_out={len(rows)}")
    if env.get("APPLY") != "1":
        out(f"DRY RUN: nothing queued. PIN={pin}")
        return 0
    code, why = refusal(env, pin)
    if code:
        out(why)
        return code
    queued = 0
    for r in rows:
        change = source_fanout.Change(source_kind=source_fanout.MASTER, reason="manual_recheck", changed_at=now,
                                      tour_id=r["tour_id"])
        job_id, created = await queue.enqueue(pool, source_fanout.KIND,
                                              {**change.payload(), "dry_run": False, "follow_copies": True},
                                              max_attempts=3, created_by=ACTOR)
        queued += int(bool(created))
        out(f"  queued tour={r['tour_id']} job={job_id}")
    out(f"applied: follow_jobs_queued={queued}")
    return 0


async def main() -> int:
    import asyncpg

    pool = await asyncpg.create_pool(os.environ["DATABASE_URL"], ssl="require", min_size=1, max_size=2)
    try:
        return await run(pool, dict(os.environ), out=lambda line: print(line, flush=True))
    finally:
        await pool.close()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
