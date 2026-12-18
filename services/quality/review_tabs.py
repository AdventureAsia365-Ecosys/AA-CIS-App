"""AA-1302 (S315) — the Review Queue's three tabs and its "updating TripPlanner / Booking / agencies" line.

Tabs (``GET /admin/review-queue?tab=``; ``all`` = no tab):

- ``policy``: the elephant-riding policy reviews (:func:`services.quality.policy_review.row_is_policy_sql`), a person
  decides, never a Regenerate.
- ``ready``: any other row a reviewer can approve as it is, the page's own Approve rule (frontend canApprove): an edited
  version whose re-validation passed, or an unedited one at or above the pass line (setting ``review.approve_floor``,
  the ``pass_line`` of /admin/quality/thresholds) whose newest evaluation left no failure code, no brand code and no
  brand ``manual_check``.
- ``fix``: every other row (it needs an edit, a Regenerate or a Reject first).

The three are disjoint and cover every row, so their counts add up to the queue's total for the same filters. One SQL
expression per tab, so the tab counts and the rows of a tab come from the same WHERE.

The sync line: tours approved from the queue (``review_status = 'approved'``) after the newest passing run of the tour
sync check (services/tour_sync/, AA-1428) started are not proved in step in TripPlanner, Booking and the agencies yet.
The line shows until a run passes after them. No window: before any run passed, the first run is the line's start.
"""
from __future__ import annotations

from typing import Optional

from services.quality.registry import threshold_reader

ALL = "all"
FIX, READY, POLICY = "fix", "ready", "policy"
TABS: tuple[str, ...] = (FIX, READY, POLICY)
FILTERS: tuple[str, ...] = (ALL, *TABS)

_approve_floor = threshold_reader("review.approve_floor")   # the page's pass line, read per call (S279 L2)

# sync states: nothing waits | runs have not proved it yet | a run after the publish found data out of step
IN_STEP, UPDATING, NOT_IN_STEP, UNKNOWN = "in_step", "updating", "not_in_step", "unknown"


def _no_codes(column: str) -> str:
    return f"({column} IS NULL OR {column} IN ('[]'::jsonb, 'null'::jsonb))"


def ready_sql(alias: str = "rq") -> str:
    """SQL boolean (never NULL): the row ``alias`` can be approved as it is (the page's Approve rule; see above)."""
    floor = float(_approve_floor())
    clean = (f"EXISTS (SELECT 1 FROM silver_aa_internal.quality_scores tq WHERE tq.generated_content_id = tg.id"
             f" AND tq.evaluated_at = (SELECT max(tq2.evaluated_at) FROM silver_aa_internal.quality_scores tq2"
             f" WHERE tq2.generated_content_id = tg.id)"
             f" AND {_no_codes('tq.failure_codes')} AND {_no_codes('tq.brand_audit_codes')}"
             f" AND tq.brand_audit_status IS DISTINCT FROM 'manual_check')")
    return (f"COALESCE((SELECT CASE WHEN tg.human_edited THEN tg.revalidate_passed IS TRUE"
            f" ELSE ({alias}.score_overall >= {floor:g} AND {clean}) END"
            f" FROM silver_aa_internal.generated_content tg WHERE tg.id = {alias}.generated_content_id), false)")


def tab_sql(tab: Optional[str], alias: str = "rq") -> Optional[str]:
    """The WHERE clause of a tab (None for ``all`` or no tab)."""
    from services.quality import policy_review

    policy = policy_review.row_is_policy_sql(alias)
    if tab == POLICY:
        return policy
    if tab == READY:
        return f"(NOT {policy} AND {ready_sql(alias)})"
    if tab == FIX:
        return f"(NOT {policy} AND NOT {ready_sql(alias)})"
    return None


def clauses(tab: Optional[str]) -> list[str]:
    """The tab's WHERE clause as a list to add to the queue's clauses (empty for ``all``)."""
    sql = tab_sql(tab)
    return [sql] if sql else []


def counts_sql(where_sql: str) -> str:
    """One row: how many rows of the queue's WHERE (aliases rq, rt; without the tab clause) each tab holds."""
    return ("SELECT " + ", ".join(f"COUNT(*) FILTER (WHERE {tab_sql(t)}) AS {t}" for t in TABS) +
            " FROM silver_aa_internal.review_queue rq JOIN silver_aa_internal.raw_tours rt ON rt.tour_id = rq.tour_id"
            f" WHERE {where_sql}")


async def counts(conn, where_sql: str, params: list) -> dict[str, int]:
    row = await conn.fetchrow(counts_sql(where_sql), *params)
    return {t: int((row or {}).get(t) or 0) for t in TABS}


SYNC_SQL = """
    WITH anchor AS (SELECT COALESCE((SELECT max(p.started_at) FROM shared.tour_sync_run p WHERE p.status = 'passed'),
                                    (SELECT min(f.started_at) FROM shared.tour_sync_run f)) AS at),
         pub AS (SELECT count(*)::int AS n, min(rq.reviewed_at) AS since
                   FROM silver_aa_internal.review_queue rq, anchor
                  WHERE rq.tenant_id = $1::uuid AND rq.review_status = 'approved' AND rq.reviewed_at > anchor.at),
         newest AS (SELECT r.status, r.started_at FROM shared.tour_sync_run r ORDER BY r.started_at DESC LIMIT 1)
    SELECT pub.n, pub.since, newest.status AS run_status, newest.started_at AS run_started_at
      FROM pub LEFT JOIN newest ON true"""


def sync_state(n: int, since, run_status: Optional[str], run_started_at) -> str:
    """Pure: the line's state for ``n`` tours approved since ``since`` and the newest run."""
    if not n:
        return IN_STEP
    if run_status == "failed" and run_started_at is not None and since is not None and run_started_at > since:
        return NOT_IN_STEP
    return UPDATING


def _iso(v) -> Optional[str]:
    return v.isoformat() if v is not None else None


async def sync(conn, tenant_id: str) -> dict:
    """{state, published, since, run: {status, started_at} | null} for the Review Queue's sync line."""
    import asyncpg

    try:
        row = await conn.fetchrow(SYNC_SQL, tenant_id)
    except asyncpg.UndefinedTableError:   # the tour sync check is not there yet (CIS 552)
        return {"state": UNKNOWN, "published": 0, "since": None, "run": None}
    n = int(row["n"] or 0)
    run = None if row["run_status"] is None else {"status": row["run_status"],
                                                  "started_at": _iso(row["run_started_at"])}
    return {"state": sync_state(n, row["since"], row["run_status"], row["run_started_at"]), "published": n,
            "since": _iso(row["since"]), "run": run}


__all__ = ["ALL", "FILTERS", "FIX", "IN_STEP", "NOT_IN_STEP", "POLICY", "READY", "TABS", "UNKNOWN", "UPDATING",
           "clauses", "counts", "counts_sql", "ready_sql", "sync", "sync_state", "tab_sql"]
