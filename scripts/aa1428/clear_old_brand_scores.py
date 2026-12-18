"""AA-1428 (S314 tour sync) — stored brand scores of an agency that are older than the facts of their moment: list, then
clear.

The scores of a Segment are cleared by every run that changes it (the atomize job, the tour recompute, the catch-up).
This script is the repair of the check ``brand_fit_older_than_moment`` for rows that stayed, and reads the same rows
(services/tour_sync/checks/people.py). Orchestrator only, in the CIS api container like double_segment_atoms.py next to
it (DATABASE_URL = cis_app); $0, no model call.

    (no variable)          # DRY RUN: every Segment with its number of old scores, and the pin
    APPLY=1 PIN=<pin>      # clears the scores of exactly these Segments and of the routes through them

What it clears is a cache: the agency's next plan scores the Segment again (cents). Nothing else is written. APPLY=1
needs the PIN of a DRY RUN: when the rows changed since, it stops with nothing written.

Exit codes: 0 done or nothing to do, 2 refused, 3 the pin moved.
"""
from __future__ import annotations

import asyncio
import os
import sys
from typing import Callable

from scripts.aa1428.double_segment_atoms import refusal
from scripts.aa1428.pins import pin_of
from services.tour_sync.checks.people import OLD_SCORE_CTE, OLD_SCORE_FROM

ROWS_SQL = f"""
    WITH {OLD_SCORE_CTE}
    SELECT b.segment_id, count(*)::int AS scores, count(DISTINCT b.tenant_id)::int AS agencies,
           max(b.computed_at) AS scored_at, max(n.at) AS facts_at
      {OLD_SCORE_FROM} GROUP BY b.segment_id ORDER BY b.segment_id"""


async def run(pool, env: dict, *, out: Callable = print) -> int:
    from services.export.handler import clear_brand_fit_cache

    async with pool.acquire() as conn, conn.transaction():
        rows = [dict(r) for r in await conn.fetch(ROWS_SQL)]
        pin = pin_of(f"{r['segment_id']} {r['scores']} {r['scored_at']}" for r in rows)
        for r in rows:
            out(f"  segment={r['segment_id']} scores={r['scores']} agencies={r['agencies']} "
                f"scored={r['scored_at']} newest_fact={r['facts_at']}")
        out(f"segments_with_old_scores={len(rows)}")
        if env.get("APPLY") != "1":
            out(f"DRY RUN: nothing written. PIN={pin}")
            return 0
        code, why = refusal(env, pin)
        if code:
            out(why)
            return code
        out(f"applied: scores_cleared={await clear_brand_fit_cache(conn, [r['segment_id'] for r in rows])}")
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
