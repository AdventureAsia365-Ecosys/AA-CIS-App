# api/routers/admin_pipeline/sheet_backfill.py — AA-1415 item 10 (S313): fill the empty source fields of tours already
# in CIS from their reconciled supplier sheet rows.
"""Routes (prefix /admin, POLICY in api/core/staff_authz.py):

  POST /raw-tours/sheet-backfill   {items: [{tour_id, score, sheet_key, source, fields}], apply, reason}
                                   DRY RUN by default (``apply`` false): nothing is written; the answer counts, per
                                   country and per field, what an apply would fill, and lists the ``differs`` pairs
                                   (both hold different text: for the content staff, never written), the low-confidence
                                   pairs (score below cis.content.sheet_backfill.min_match_score, CIS 546) and every
                                   skipped tour or field with its reason. ``apply`` true writes the same plan, re-read
                                   under a row lock per tour (master.admin: admin, content_lead). A body with
                                   more items than cis.content.sheet_backfill.max_items (CIS 546, default 200) is
                                   refused with 422 ``too_many_items`` before anything is read: one request never
                                   locks and rewrites the whole catalogue or outlasts the request timeout (send one
                                   body per country: scripts/aa1415/sheets_to_cis.py backfill-body --country).

The match ``score`` is the one the request carries (the reconcile tool computes it; this route does not recompute
it), so the min_match_score gate is advisory: it stops a body built from the reconcile file from writing its
low-confidence pairs, not a master.admin caller who edits the scores. Each written tour's audit row records both the
score the request gave and the min_match_score in force, so a reviewer can compare them with the reconcile file. A
score outside 0..1 is refused (422).

Per tour written, in one transaction: one UPDATE of the empty fields only, one history row
(silver_aa_internal.raw_tour_revision, source ``excel_merge``: the values came from the supplier sheet; every field's
resolution "incoming", ``before`` the empty values) and one audit row ``raw_tour.sheet_backfill``; after the commit the
source fan-out marks the writer objects written from the old facts (job source_fanout, $0, marks only). A tour is
skipped (listed, nothing written) when it is not live (retired, trashed, superseded), its key has a hand-made version
(its facts live in the content workspace), or it holds an open facts draft (publishing that draft would find the tour
changed). The planning rules (empty fields only, hand edits, price text, country never touched):
services/ingestion/sheet_backfill.py. The request body is built by scripts/aa1415_sheet_backfill_payload.py from the
reconcile JSON of scripts/aa1415/sheets_reconcile.py.
"""
from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any, Optional

import asyncpg
from fastapi import Header, HTTPException, Request
from pydantic import BaseModel, Field

from api.routers.admin import verify_admin_secret
from api.routers.admin_pipeline._publish import may_edit_price, request_actor
from api.routers.admin_pipeline._shared import _is_uuid, logger, router
from services.acp_shared.audit_log import write_audit_log
from services.ingestion import policy as sb_policy
from services.ingestion import sheet_backfill as sb

SB_AUDIT_ACTION = "raw_tour.sheet_backfill"
_SB_COLS = ", ".join(sb.BACKFILL_FIELDS)
_SB_READ_SQL = f"""
    SELECT tour_id::text AS tour_id, country, src_name, {_SB_COLS}
      FROM silver_aa_internal.raw_tours WHERE tour_id = $1::uuid
"""
_SB_REVISIONS_SQL = """
    SELECT revision_num, source, fields, resolutions::text AS resolutions
      FROM silver_aa_internal.raw_tour_revision WHERE tour_id = $1::uuid
"""
_SB_OPEN_DRAFT_SQL = """
    SELECT 1 AS open FROM silver_aa_internal.raw_tour_fact_draft WHERE tour_id = $1::uuid AND status = 'draft'
"""


class SheetBackfillItem(BaseModel):
    tour_id: str
    score: float = Field(ge=0, le=1)    # caller-supplied (the reconcile file's), advisory: see the module doc
    sheet_key: Optional[str] = None
    source: Optional[dict] = None       # {file, tab, row} of the sheet row the values came from
    fields: dict[str, Any] = Field(default_factory=dict)


class SheetBackfillRequest(BaseModel):
    items: list[SheetBackfillItem]
    apply: bool = False


async def _sb_revisions(conn, tour_id: str) -> list[dict]:
    try:
        return [dict(r) for r in await conn.fetch(_SB_REVISIONS_SQL, tour_id)]
    except asyncpg.exceptions.UndefinedTableError:
        return []


async def _sb_has_open_draft(conn, tour_id: str) -> bool:
    try:
        return await conn.fetchval(_SB_OPEN_DRAFT_SQL, tour_id) is not None
    except asyncpg.exceptions.UndefinedTableError:
        return False


async def _sb_refusal(conn, tour_id: str) -> Optional[str]:
    """Why the tour is not filled at all (None = it may be)."""
    from services.tour_lifecycle import key_is_hand_made
    from shared.tour_liveness import source_state
    if not (await source_state(conn, tour_id)).live:
        return "not_live"
    if await key_is_hand_made(conn, tour_id):
        return "hand_made"
    if await _sb_has_open_draft(conn, tour_id):
        return "open_draft"
    return None


async def _sb_plan(conn, item: SheetBackfillItem, may_price: bool, *, lock: bool):
    """(row, plan, refusal) of one item in the caller's transaction."""
    from services.ingestion import excel_merge as em
    row = await conn.fetchrow(_SB_READ_SQL + (" FOR UPDATE" if lock else ""), item.tour_id)
    if row is None:
        return None, None, "not_found"
    refusal = await _sb_refusal(conn, item.tour_id)
    if refusal:
        return dict(row), None, refusal
    owned = em.hand_edited_fields(await _sb_revisions(conn, item.tour_id))
    return dict(row), sb.plan_tour(item.tour_id, dict(row), item.fields, hand_edited=owned,
                                   may_edit_price=may_price), None


async def _sb_write(conn, row: dict, plan: sb.TourPlan, item: SheetBackfillItem, actor: str, *,
                    min_score: float) -> Optional[int]:
    """Write one tour's fills, its history row and its audit row (the caller's transaction); the revision number.

    ``min_score`` is the min_match_score in force for this run: the audit row keeps it next to the caller's score."""
    from api.routers.admin_pipeline.tour_detail import record_raw_revision
    fields = [f for f in sb.BACKFILL_FIELDS if f in plan.fills]
    cols = ", ".join(f"{f} = ${i + 1}::jsonb" if f in sb.LIST_FIELDS else f"{f} = ${i + 1}"
                     for i, f in enumerate(fields))
    await conn.execute(f"UPDATE silver_aa_internal.raw_tours SET {cols} WHERE tour_id = ${len(fields) + 1}::uuid",
                       *[sb.db_value(f, plan.fills[f]) for f in fields], item.tour_id)
    before = {f: row.get(f) for f in fields}
    reason = sb.reason_of(item.source, item.score, item.sheet_key)
    revision = await record_raw_revision(conn, item.tour_id, source="excel_merge", before=before, after=plan.fills,
                                         actor=actor, reason=reason, resolutions={f: "incoming" for f in fields})
    await write_audit_log(conn, tenant_id=None, actor=actor, action=SB_AUDIT_ACTION, resource_type="raw_tour",
                          resource_id=item.tour_id, details={
                              "fields": fields, "before": before, "after": plan.fills, "score": item.score,
                              "score_from": "request", "min_score": min_score, "sheet_key": item.sheet_key,
                              "source": item.source, "revision_num": revision,
                              "differs": [d["field"] for d in plan.differs]})
    return revision


@asynccontextmanager
async def _sb_internal_data_skips(summary: sb.Summary, ident: dict):
    """AA-1492: a fill that would put a supplier name, a contact or a net price into a public cell of a live tour is
    skipped (its transaction rolled back); the other tours of the request go on."""
    from services.quality.internal_data_gate import LIVE_CODE
    try:
        yield
    except HTTPException as e:
        if (e.headers or {}).get("X-Error-Code") != LIVE_CODE:
            raise
        summary.skipped.append({**ident, "reason": LIVE_CODE})


@router.post("/raw-tours/sheet-backfill")
async def raw_tours_sheet_backfill(body: SheetBackfillRequest, request: Request, x_admin_secret: str = Header(None)):
    """Dry-run (default) or apply the sheet backfill (see the module doc)."""
    from api.routers.admin_pipeline.tour_detail import _source_fanout_raw
    verify_admin_secret(x_admin_secret)
    max_items = sb_policy.backfill_max_items()
    if len(body.items) > max_items:
        raise HTTPException(status_code=422, detail={"code": "too_many_items", "items": len(body.items),
                                                     "max_items": max_items})
    bad = [i.tour_id for i in body.items if not _is_uuid(i.tour_id)]
    if bad:
        raise HTTPException(status_code=422, detail={"code": "bad_tour_id", "tour_ids": bad[:20]})
    min_score = sb_policy.backfill_min_score()
    may_price = may_edit_price(request)
    actor = request_actor(request)
    summary = sb.Summary(min_score=min_score, items=len(body.items))
    pool = request.app.state.pool
    fanout: list[tuple[str, Any, list[str]]] = []
    for item in body.items:
        ident = {"tour_id": item.tour_id, "sheet_key": item.sheet_key}
        if item.score < min_score:
            summary.low_confidence.append({**ident, "score": item.score})
            continue
        async with pool.acquire() as conn, _sb_internal_data_skips(summary, ident):
            async with conn.transaction():
                row, plan, refusal = await _sb_plan(conn, item, may_price, lock=body.apply)
                if refusal:
                    summary.skipped.append({**ident, "reason": refusal})
                    continue
                ident = {**ident, "country": row.get("country"), "cis_name": row.get("src_name")}
                revision = None
                if body.apply and plan.fills:
                    revision = await _sb_write(conn, row, plan, item, actor, min_score=min_score)
                summary.add(row.get("country"), plan, ident)
                if body.apply and plan.fills:
                    changed_at = await conn.fetchval("SELECT now() AS changed_at")
                    summary.written.append({"tour_id": item.tour_id, "fields": sorted(plan.fills),
                                            "revision_num": revision})
                    fanout.append((item.tour_id, changed_at, sorted(plan.fills)))
    for tour_id, changed_at, fields in fanout:
        await _source_fanout_raw(pool, tour_id, changed_at, fields)
    out = summary.as_dict(dry_run=not body.apply)
    logger.info("sheet_backfill", dry_run=not body.apply, items=summary.items, tours_filled=summary.tours_filled,
                fields_filled=summary.fields_filled, differs=len(summary.differs),
                low_confidence=len(summary.low_confidence), skipped=len(summary.skipped))
    return out
