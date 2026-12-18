"""AA-1428 (S314 tour sync) — reviews an agency waits for that were closed although nobody answered: list, then reopen.

Until this issue every publish of a tour also closed the waiting reviews of the agencies' own copies. The publish no
longer does (services/export/handler.process_export); this script is the repair of the check
``agency_review_closed_by_publish`` and reads the same rows (services/tour_sync/checks/people.py). Orchestrator only, in
the CIS api container like double_segment_atoms.py next to it (DATABASE_URL = cis_app); $0, no model call, no mail.

    (no variable)                             # DRY RUN: every row with its agency and tour, and the pin
    APPLY=1 PIN=<pin> [KEEP_CLOSED=<id,...>]  # puts the rows back to pending

Before S314 the Dismiss button did not store who pressed it, so a row a person closed on purpose looks the same. Name it
in KEEP_CLOSED: it stays closed and is marked as answered, and the check no longer counts it. One audit row per row
(``review.reopened`` or ``review.kept_closed``); no row is deleted and no text changes.

APPLY=1 needs the PIN of a DRY RUN: when the rows changed since, it stops with nothing written. All in one transaction.

Exit codes: 0 done or nothing to do, 2 refused, 3 the pin moved.
"""
from __future__ import annotations

import asyncio
import os
import sys
from typing import Callable

from scripts.aa1428.double_segment_atoms import refusal
from scripts.aa1428.pins import pin_of
from services.tour_sync.checks.people import UNANSWERED_CTE, UNANSWERED_FROM

ACTOR = "script:aa1428"
ROWS_SQL = f"""
    WITH {UNANSWERED_CTE}, hit AS (SELECT rq.id {UNANSWERED_FROM})
    SELECT r.id::text AS id, r.tenant_id::text AS tenant_id, r.tour_id::text AS tour_id, r.reviewed_at,
           left(COALESCE(r.failure_summary, ''), 120) AS why
      FROM silver_aa_internal.review_queue r JOIN hit ON hit.id = r.id ORDER BY r.id"""
REOPEN_SQL = """
    UPDATE silver_aa_internal.review_queue
       SET review_status = 'pending'::review_status_enum, reviewed_at = NULL
     WHERE id = ANY($1::uuid[]) AND review_status = 'dismissed' AND reviewed_by IS NULL"""
KEEP_SQL = """
    UPDATE silver_aa_internal.review_queue SET reviewed_by = $2
     WHERE id = ANY($1::uuid[]) AND review_status = 'dismissed' AND reviewed_by IS NULL"""


async def _write(conn, rows: list[dict], kept: set[str]) -> dict:
    from services.acp_contract.segment_members import rows_affected
    from services.acp_shared.audit_log import write_audit_log

    back = [r["id"] for r in rows if r["id"] not in kept]
    done = {"reopened": rows_affected(await conn.execute(REOPEN_SQL, back)),
            "kept_closed": rows_affected(await conn.execute(KEEP_SQL, sorted(kept), ACTOR))}
    if sum(done.values()) != len(rows):
        raise RuntimeError(f"{done} written, {len(rows)} planned: rolled back")
    for r in rows:
        action = "review.kept_closed" if r["id"] in kept else "review.reopened"
        await write_audit_log(conn, tenant_id=r["tenant_id"], actor=ACTOR, action=action, resource_type="review_queue",
                              resource_id=r["id"], details={"tour_id": r["tour_id"], "reason": "closed by a publish"})
    return done


async def run(pool, env: dict, *, out: Callable = print) -> int:
    kept = {x.strip() for x in (env.get("KEEP_CLOSED") or "").split(",") if x.strip()}
    async with pool.acquire() as conn, conn.transaction():
        rows = [dict(r) for r in await conn.fetch(ROWS_SQL)]
        pin = pin_of(f"{r['id']} {r['reviewed_at']}" for r in rows)
        for r in rows:
            out(f"  review={r['id']} agency={r['tenant_id']} tour={r['tour_id']} closed={r['reviewed_at']} {r['why']}")
        out(f"reviews_closed_without_an_answer={len(rows)}")
        if env.get("APPLY") != "1":
            out(f"DRY RUN: nothing written. PIN={pin}")
            return 0
        code, why = refusal(env, pin)
        unknown = kept - {r["id"] for r in rows}
        if not code and unknown:
            code, why = 2, f"refused: KEEP_CLOSED names rows that are not in the list: {sorted(unknown)}"
        if code:
            out(why)
            return code
        out(f"applied: {await _write(conn, rows, kept)}" if rows else "nothing to do")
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
