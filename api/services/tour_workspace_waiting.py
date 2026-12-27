"""AA-1304: who sent the version of a tour that waits for review, and when (History & approvals of the tour workspace).

Two things can wait: a pending Review Queue row (the time is the row's; the person is who started the rewrite, from
the newest ``s1_rewrite`` job of the tour queued before the row, null when that job is gone or no person started it)
and an open hand-edited draft a writer sent for approval (the draft's own send mark,
services/content_generation/to_publish.py).
Read only, and only the AA master tenant's rows, as the review page and its decisions. Whether and by whom the version
may be decided is not here: the page asks the Review Queue's own reads.
"""
from __future__ import annotations

from typing import Any, Optional

from api.services.data_coverage.defs import MASTER_TENANT
from services.content_generation import to_publish
from services.content_generation import tour_draft as td

PENDING_SQL = """
SELECT rq.id::text AS id, rq.created_at,
       (SELECT j.created_by FROM shared.job j
         WHERE j.kind = 's1_rewrite' AND j.payload->>'tour_id' = rq.tour_id::text AND j.created_at <= rq.created_at
         ORDER BY j.created_at DESC LIMIT 1) AS started_by
  FROM silver_aa_internal.review_queue rq
 WHERE rq.tour_id = $1::uuid AND rq.tenant_id = $2::uuid AND rq.review_status = 'pending'
 ORDER BY rq.created_at DESC"""

DRAFT_SQL = f"""
SELECT gc.version_num, gc.parent_version_num, gc.metadata, gc.edited_at,
       {", ".join(f"gc.{f}" for f in td.DRAFT_FIELDS)}
  FROM silver_aa_internal.generated_content gc
 WHERE gc.tour_id = $1::uuid AND gc.tenant_id = $2::uuid AND gc.status = 'draft' AND gc.origin = 'human'
 ORDER BY gc.version_num DESC LIMIT 1"""


def staff_id(actor: Optional[str]) -> Optional[str]:
    """The staff id of an ``admin:<id>`` actor; None for a machine or an unknown one."""
    kind, _, ident = (actor or "").partition(":")
    return ident if kind == "admin" and ident else None


def _sent_draft(row: Any) -> Optional[dict]:
    mark = to_publish.view(row) if row is not None else None
    if mark is None:
        return None
    return {"version_num": row["version_num"], "base_version_num": row["parent_version_num"], **mark}


async def read(conn: Any, tour_id: str) -> dict:
    """``{reviews: [{id, sent_at, sent_by}], draft}``; draft: ``{version_num, base_version_num, sent_at, sent_by,
    current}`` or None. ``sent_by`` is the person's name, or None."""
    from services.quality.sentence_answers import names_of

    pending = list(await conn.fetch(PENDING_SQL, tour_id, MASTER_TENANT))
    draft = _sent_draft(await conn.fetchrow(DRAFT_SQL, tour_id, MASTER_TENANT))
    actors = [r["started_by"] for r in pending] + ([draft["by"]] if draft else [])
    names = await names_of(conn, [i for i in map(staff_id, actors) if i])

    def name(actor: Optional[str]) -> Optional[str]:
        return names.get(staff_id(actor) or "")

    return {
        "reviews": [{"id": r["id"], "sent_at": r["created_at"].isoformat(), "sent_by": name(r["started_by"])}
                    for r in pending],
        "draft": draft and {"version_num": draft["version_num"], "base_version_num": draft["base_version_num"],
                            "sent_at": draft["at"], "sent_by": name(draft["by"]), "current": draft["current"]},
    }
