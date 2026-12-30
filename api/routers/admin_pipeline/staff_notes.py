# api/routers/admin_pipeline/staff_notes.py — AA-1488: what a person has to check on a waiting row, written on the row.
"""AA-1488 routes: the note a staff member reads on the record itself, so no list lives in a file beside CIS.

  POST /admin/review-queue/{review_id}/note     the note of a pending Review Queue row (review.act), kept in
                                                review_queue.reviewer_notes; a later reject note is added under it
  POST /admin/upload-staging/{staging_id}/note  the note of a row waiting in Duplicate Review (content.write, like its
                                                decision), kept in the staged row's payload beside ``twice_in_file``:
                                                a tour made from the row takes named fields only, so the note
                                                never reaches a tour. It goes away with the row; the audit row keeps it

A blank ``note`` removes it. A row that is closed or decided is refused (404 / 409). One audit row per change.
"""
from typing import Optional

from fastapi import Header, HTTPException, Request
from pydantic import BaseModel, Field

from api.core.tenant_scope import staff_id_of
from api.routers.admin import verify_admin_secret
from api.routers.admin_pipeline._shared import _is_uuid, logger, router


class NoteBody(BaseModel):
    note: str = Field(max_length=2000)


def _checked(row_id: str, body: NoteBody) -> Optional[str]:
    """The note as stored (trimmed, None when blank); 422 for an id that is not a UUID."""
    if not _is_uuid(row_id):
        raise HTTPException(status_code=422, detail="the row id must be a UUID")
    return body.note.strip() or None


async def _audit(conn, request: Request, action: str, resource: str, row_id: str, before, after) -> None:
    from services.acp_shared.audit_log import write_audit_log
    await write_audit_log(conn, tenant_id=None, actor=f"admin:{staff_id_of(request) or 'unknown'}", action=action,
                          resource_type=resource, resource_id=row_id, details={"before": before, "after": after})


@router.post("/review-queue/{review_id}/note", summary="Write what to check on a pending review")
async def set_review_note(review_id: str, body: NoteBody, request: Request, x_admin_secret: str = Header(None)):
    from api.routers.admin_pipeline.review import _REVIEW_TENANT_ID
    verify_admin_secret(x_admin_secret)
    note = _checked(review_id, body)
    async with request.app.state.pool.acquire() as conn:
        async with conn.transaction():
            row = await conn.fetchrow("""
                SELECT review_status::text AS status, reviewer_notes FROM silver_aa_internal.review_queue
                 WHERE id = $1::uuid AND tenant_id = $2::uuid FOR UPDATE
            """, review_id, _REVIEW_TENANT_ID)
            if row is None:
                raise HTTPException(status_code=404, detail="Review row not found")
            if row["status"] != "pending":
                raise HTTPException(status_code=409, detail="This review is closed: its note can no longer change")
            if note != row["reviewer_notes"]:
                await conn.execute("UPDATE silver_aa_internal.review_queue SET reviewer_notes = $2 WHERE id = $1::uuid",
                                   review_id, note)
                await _audit(conn, request, "review.note_set", "review_queue", review_id, row["reviewer_notes"], note)
    logger.info("review_note_set", review_id=review_id, has_note=note is not None)
    return {"review_id": review_id, "note": note}


@router.post("/upload-staging/{staging_id}/note", summary="Write what to check on a row of Duplicate Review")
async def set_staging_note(staging_id: str, body: NoteBody, request: Request, x_admin_secret: str = Header(None)):
    verify_admin_secret(x_admin_secret)
    note = _checked(staging_id, body)
    async with request.app.state.pool.acquire() as conn:
        async with conn.transaction():
            row = await conn.fetchrow("""
                SELECT parsed_payload ->> 'staff_note' AS note FROM silver_aa_internal.upload_staging
                 WHERE id = $1::uuid AND decision = 'pending' FOR UPDATE
            """, staging_id)
            if row is None:
                raise HTTPException(status_code=404, detail="Staging row not found or already decided")
            if note != row["note"]:
                await conn.execute("""
                    UPDATE silver_aa_internal.upload_staging
                       SET parsed_payload = CASE WHEN $2::text IS NULL THEN parsed_payload - 'staff_note'
                                                 ELSE parsed_payload || jsonb_build_object('staff_note', $2::text) END
                     WHERE id = $1::uuid
                """, staging_id, note)
                await _audit(conn, request, "upload_staging.note_set", "upload_staging", staging_id, row["note"], note)
    logger.info("staging_note_set", staging_id=staging_id, has_note=note is not None)
    return {"staging_id": staging_id, "note": note}
