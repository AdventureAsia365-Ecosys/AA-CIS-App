# api/routers/admin_pipeline/review_days.py — AA-1375 / AA-1376 / AA-1377 (S305): the Review Queue's per-day editing.
"""Routes (prefix /admin, POLICY in api/core/staff_authz.py):

  GET  /review-queue/{review_id}/findings  the review's CURRENT text (the person's open draft of the review's version,
                                           else the version itself) cut into days, every finding with its day and
                                           exact span, the source days beside them, the general remarks of the AI
                                           judge as tour-level notes, the text hash a publish attests (content.read).
                                           Recomputed on each call with no model call (services/quality/review_days).
  POST /review-queue/{review_id}/publish   Publish to Master: the person's draft of the review's version goes live
                                           through the human-attest gate (structural checks only, no AI
                                           re-validation, no score floor; cis.content.human_attest_publish), the
                                           review row is closed and the Master is locked against AI rewrites
                                           (content.publish | review.act, the roles that approve today).

Saving a day is the AA-1146 draft save (PUT /tours/{tour_id}/draft with base_version_num = the review's version): a new
human version, never an overwrite of the AI version, audited with the before / after text of each changed day.
"""
from __future__ import annotations

import json
from typing import Any, Optional

from fastapi import Body, Header, HTTPException, Request

from api.routers.admin import verify_admin_secret
from api.routers.admin_pipeline._publish import MASTER_TENANT_ID, attest_inputs, refusal_fields
from api.routers.admin_pipeline._shared import _as_list, _is_uuid, router
from api.routers.admin_pipeline.drafts import AttestBody, draft_refusal, publish_open_draft
from api.services import content_publish_gate as gate
from services.content_generation import tour_draft as td
from services.quality import human_attest
from services.quality import review_days as day_checks

_REVIEW_SQL = f"""
    SELECT rq.id::text AS review_id, rq.tour_id::text AS tour_id, rq.review_status::text AS review_status,
           rq.failure_summary, rq.escalate_detail::text AS escalate_detail,
           gc.id::text AS version_id, gc.version_num, gc.metadata, gc.human_edited, gc.revalidate_passed,
           {", ".join(f"gc.{f}" for f in td.DRAFT_FIELDS)},
           qs.issues
      FROM silver_aa_internal.review_queue rq
      JOIN silver_aa_internal.generated_content gc ON gc.id = rq.generated_content_id
      LEFT JOIN LATERAL (
          SELECT q.issues FROM silver_aa_internal.quality_scores q
           WHERE q.generated_content_id = gc.id ORDER BY q.evaluated_at DESC LIMIT 1
      ) qs ON true
     WHERE rq.id = $1::uuid AND rq.tenant_id = $2::uuid
"""
_OPEN_DRAFT_SQL = f"""
    SELECT gc.id::text AS id, gc.version_num, gc.parent_version_num, gc.edit_reason, gc.edited_at, gc.metadata,
           gc.human_edited, gc.revalidate_passed, gc.author_id, gc.edit_diff, gc.reviewed_by::text AS reviewed_by,
           {", ".join(f"gc.{f}" for f in td.DRAFT_FIELDS)}
      FROM silver_aa_internal.generated_content gc
     WHERE gc.tour_id = $1::uuid AND gc.status = 'draft' AND gc.origin = 'human'
     ORDER BY gc.version_num DESC LIMIT 1
"""


def _jsonish(value: Any, default):
    if value is None:
        return default
    if isinstance(value, (dict, list)):
        return value
    try:
        out = json.loads(value)
    except (TypeError, ValueError):
        return default
    return out if isinstance(out, type(default)) else default


def _notes(failure_summary: Optional[str], issues: Any) -> list[str]:
    """The tour-level remarks: the review's reason line and the AI judge's general issues (text only)."""
    out = [failure_summary.strip()] if failure_summary and failure_summary.strip() else []
    for i in _jsonish(issues, []):
        text = i if isinstance(i, str) else (i.get("issue") or i.get("message") or i.get("detail")
                                              if isinstance(i, dict) else None)
        if text and str(text).strip() and str(text).strip() not in out:
            out.append(str(text).strip())
    return out


async def _unsupported(conn: Any, source: dict, current: dict, stored_meta: Any) -> list[dict]:
    """The source-check sentences of the CURRENT text, read from what is stored (no Jev call): the grounding
    violations of the review's version, the newest logged Jev verdict of each sentence that is still in the text (a
    sentence the person rewrote has a new key and no verdict), and the reviewer's own 'not in the source' marks."""
    from services.content_generation import grounding as gr
    out: list[dict] = []
    grounding = _jsonish(stored_meta, {}).get("grounding")
    for v in (grounding.get("violations") or []) if isinstance(grounding, dict) else []:
        if isinstance(v, dict) and v.get("sentence"):
            out.append({"field": v.get("field"), "day": v.get("day"), "sentence": v["sentence"],
                        "code": v.get("code") or "UNSUPPORTED_CLAIM",
                        "message": "The source check found this sentence unsupported by the source"})
    generated = {"subtitle": current.get("aa_subtitle"), "summary": current.get("aa_summary"),
                 "highlights": _as_list(current.get("aa_highlights")), "itineraries": current.get("aa_itineraries")}
    units = gr.review_units(source, generated)
    if not units:
        return out
    verdicts = await gr.latest_verdicts(conn, [u["subject_key"] for u in units])
    for u in units:
        v = verdicts.get((gr.QUESTION, u["subject_key"]))
        if v is None:
            continue
        label = v.get("outcome") or {}
        if label.get("source") == gr.REVIEW_UNSUPPORTED_SOURCE:
            out.append({**u, "code": "MARKED_UNSUPPORTED", "message": "A reviewer marked this sentence as not in "
                                                                      "the source"})
        elif v.get("zone") == "reject":
            out.append({**u, "code": "UNSUPPORTED_CLAIM", "message": "The source check found no support for this "
                                                                     "sentence"})
        elif v.get("zone") == "grey" and v.get("probability") is not None and v["probability"] < 0.5:
            out.append({**u, "code": "CLAIM_UNCERTAIN", "message": "The source check was not sure the source "
                                                                   "supports this sentence"})
    return out


def _source_days(source: dict) -> list[dict]:
    from services.content_generation.s1_writer_v2 import source_day_blocks
    from services.quality.s1_facts import field_text
    return [{"day": first, "last_day": last, "text": text}
            for first, last, text in source_day_blocks(field_text(source.get("itineraries")))]


async def _workspace(conn: Any, review_id: str, request: Optional[Request] = None) -> dict:
    """The review workspace. AA-1407: ``publish_refusal`` / ``publish_refusal_message`` say whether the caller's
    Publish to Master of this review's edited copy would be refused (the gate of publish_open_draft, with the open
    draft's editors); null when it would not, or when there is no edited copy yet and the caller may publish."""
    if not _is_uuid(review_id):
        raise HTTPException(status_code=404, detail="review not found")
    row = await conn.fetchrow(_REVIEW_SQL, review_id, MASTER_TENANT_ID)
    if row is None:
        raise HTTPException(status_code=404, detail="review not found")
    draft = await conn.fetchrow(_OPEN_DRAFT_SQL, row["tour_id"])
    mine = draft is not None and draft["parent_version_num"] == row["version_num"]
    current = draft if mine else row
    source, words, country = await attest_inputs(conn, row["tour_id"])
    fields = td.fields_of(current)
    view = day_checks.findings(fields, source=source, confirmable=await human_attest.confirmable(conn),
                                forbidden_words=words, country=country,
                                unsupported=await _unsupported(conn, source, fields, row["metadata"]))
    return {
        "review_id": row["review_id"], "tour_id": row["tour_id"], "review_status": row["review_status"],
        "version": {"id": row["version_id"], "version_num": row["version_num"]},
        "draft": ({"id": draft["id"], "version_num": draft["version_num"],
                   "base_version_num": draft["parent_version_num"], "reason": draft["edit_reason"],
                   "checks_passed": draft["revalidate_passed"],
                   "edited_at": draft["edited_at"].isoformat() if draft["edited_at"] else None} if mine else None),
        # another person's open draft of a different version blocks saving here (PUT answers 409 draft_other_base)
        "draft_conflict": ({"version_num": draft["version_num"], "base_version_num": draft["parent_version_num"]}
                           if draft is not None and not mine else None),
        "text_from": "draft" if mine else "version",
        "text_sha": human_attest.text_sha(current),
        "fields": fields,
        **view,
        "source_days": _source_days(source),
        "notes": _notes(row["failure_summary"], row["issues"]),
        "human_attest_publish": await human_attest.attest_on(conn),
        "two_person_publish": await gate.switch_on(conn),
        **refusal_fields(await draft_refusal(conn, request, row["tour_id"], draft if mine else {
            "edit_diff": None, "author_id": None, "reviewed_by": None})),
    }


@router.get("/review-queue/{review_id}/findings",
            summary="The review's current text per day, with every finding's day and span (no model call)")
async def admin_review_findings(review_id: str, request: Request, x_admin_secret: str = Header(None)):
    verify_admin_secret(x_admin_secret)
    async with request.app.state.pool.acquire() as conn:
        return await _workspace(conn, review_id, request)


# ── Publish to Master ───────────────────────────────────────────────────────────────────────────────────────────

_LOCK_REVIEW_SQL = """
    SELECT rq.id::text AS id, rq.tour_id::text AS tour_id, rq.escalate_detail::text AS escalate_detail,
           gc.version_num, gc.id::text AS version_id
      FROM silver_aa_internal.review_queue rq
      JOIN silver_aa_internal.generated_content gc ON gc.id = rq.generated_content_id
     WHERE rq.id = $1::uuid AND rq.tenant_id = $2::uuid AND rq.review_status = 'pending'
       FOR UPDATE OF rq
"""
_SUPERSEDE_REVIEW_SQL = """
    UPDATE silver_aa_internal.review_queue
       SET review_status = 'superseded'::review_status_enum, reviewed_at = NOW(), reviewed_by = $2,
           reviewer_notes = CASE WHEN COALESCE(reviewer_notes, '') = '' THEN $3 ELSE reviewer_notes || E'\\n' || $3 END
     WHERE id = $1::uuid AND review_status = 'pending'
"""
# The person's approval of the published version: a closed row of its own, so the elephant-riding guard of the publish
# (tour_lifecycle: a version with riding becomes the Master only with a human approval of that version) sees it, and
# the policy marker is kept when the tour has riding.
_APPROVED_ROW_SQL = """
    INSERT INTO silver_aa_internal.review_queue (
        tour_id, generated_content_id, tenant_id, failure_summary, review_status, reviewer_notes, reviewed_by,
        reviewed_at, escalate_detail)
    VALUES ($1::uuid, $2::uuid, $3::uuid, $4, 'approved'::review_status_enum, $5, $6, NOW(), $7::jsonb)
    RETURNING id::text AS id
"""


class ReviewPublish:
    """The Review Queue side of a Publish to Master (drafts.publish_open_draft calls these in its transaction)."""

    def __init__(self, review_id: str):
        self.review_id = review_id
        self.version_num: Optional[int] = None
        self.tour_id: Optional[str] = None
        self.escalate_detail: Optional[str] = None
        self.approved_row: Optional[str] = None

    async def lock(self, conn: Any) -> None:
        row = await conn.fetchrow(_LOCK_REVIEW_SQL, self.review_id, MASTER_TENANT_ID)
        if row is None:
            raise HTTPException(status_code=409, detail="Review already processed or not found")
        self.version_num, self.tour_id = row["version_num"], row["tour_id"]
        self.escalate_detail = row["escalate_detail"]

    async def close(self, conn: Any, draft: Any, actor: str) -> None:
        from services.quality import policy_review
        from services.tour_lifecycle import policy as lifecycle_policy
        note = f"Edited by a person as v{draft['version_num']} and published to Master (structural checks only)"
        await conn.execute(_SUPERSEDE_REVIEW_SQL, self.review_id, actor, note)
        hits = await lifecycle_policy.version_hits(conn, draft["id"])
        detail = (json.dumps(policy_review.detail(hits)) if hits
                  else (self.escalate_detail if policy_review.is_policy_detail(self.escalate_detail) else None))
        self.approved_row = await conn.fetchval(
            _APPROVED_ROW_SQL, self.tour_id, draft["id"], MASTER_TENANT_ID,
            f"Human-edited v{draft['version_num']} of v{self.version_num}, published from the Review Queue",
            f"Published to Master by a person from review {self.review_id}", actor, detail)

    async def undo(self, pool: Any, draft_id: str, *, reopen: bool) -> None:
        """process_export refused after the commit: the approval row is dismissed; with ``reopen`` (the draft is a
        draft again) the review goes back to pending so the person can publish once the refusal is fixed."""
        async with pool.acquire() as conn:
            if self.approved_row:
                await conn.execute("UPDATE silver_aa_internal.review_queue SET review_status = 'dismissed' "
                                   "WHERE id = $1::uuid AND review_status = 'approved'", self.approved_row)
            if reopen:
                await conn.execute("UPDATE silver_aa_internal.review_queue SET review_status = 'pending', "
                                   "reviewed_at = NULL WHERE id = $1::uuid AND review_status = 'superseded'",
                                   self.review_id)


@router.post("/review-queue/{review_id}/publish",
             summary="Publish the person's edit of this review's version to Master (structural checks only)")
async def admin_review_publish(review_id: str, request: Request, body: AttestBody = Body(...),
                               x_admin_secret: str = Header(None)):
    """AA-1377: one Publish to Master per tour. The open draft of this review's version (saved day by day) goes live
    through the human-attest gate: 409 ``human_attest_off`` / ``stale_text`` / ``no_human_draft``, 422
    ``structural_errors`` / ``confirmation_required`` with each finding's day and position, then the two-person rule
    (unchanged; off on Dev), a live source, process_export with exit ``human_publish`` (the hand-edit lock; A3 atomize
    re-reads only the days whose text changed). No AI judge, no brand audit, no Jev call."""
    verify_admin_secret(x_admin_secret)
    if not _is_uuid(review_id):
        raise HTTPException(status_code=404, detail="review not found")
    async with request.app.state.pool.acquire() as conn:
        tour_id = await conn.fetchval(
            "SELECT tour_id::text AS tour_id FROM silver_aa_internal.review_queue WHERE id = $1::uuid "
            "AND tenant_id = $2::uuid", review_id, MASTER_TENANT_ID)
    if tour_id is None:
        raise HTTPException(status_code=404, detail="review not found")
    out = await publish_open_draft(request, tour_id, attest=body, review=ReviewPublish(review_id))
    from api.core.tenant_scope import staff_id_of   # AA-1368: a publish is the "sell" decision, one audit row
    from services.quality import review_assignment as ra
    await ra.record_decision(request.app.state.pool, review_id, "sell", actor=f"admin:{staff_id_of(request) or '-'}")
    return {**out, "review_id": review_id}
