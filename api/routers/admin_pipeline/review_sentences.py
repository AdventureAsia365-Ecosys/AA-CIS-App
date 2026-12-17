# api/routers/admin_pipeline/review_sentences.py — AA-1428: what "Remove this sentence" on the Review Queue would do.
"""Route (prefix /admin, POLICY in api/core/staff_authz.py):

  POST /review-queue/{review_id}/sentences/plan  the before / after of removing one sentence from the text in the editor
                                                 (unsaved edits included), by code only: the sentence itself, the other
                                                 places with the same sentence, figure or name, what cannot be cut and
                                                 why, the next sentence that leans on the one that goes
                                                 (content.write). WRITES NOTHING and calls no model: the person puts the
                                                 result into the editor and saves the draft as always
                                                 (services/quality/sentence_cut.py).
"""
from __future__ import annotations

import asyncio
import json
from typing import Any, Optional

from fastapi import Header, HTTPException, Request
from pydantic import BaseModel, Field, field_validator

from api.routers.admin import verify_admin_secret
from api.routers.admin_pipeline._publish import MASTER_TENANT_ID, attest_inputs
from api.routers.admin_pipeline._shared import _is_uuid, router
from services.quality import review_days as day_checks
from services.quality import sentence_cut

_TOUR_SQL = """
    SELECT tour_id::text AS tour_id FROM silver_aa_internal.review_queue WHERE id = $1::uuid AND tenant_id = $2::uuid
"""


class SentencePlace(BaseModel):
    """The text box the sentence is in, as a finding names it."""
    field: str = Field(..., max_length=40)
    day_index: Optional[int] = Field(None, ge=0)
    item: Optional[int] = Field(None, ge=0)


MAX_TEXT_CHARS = 120_000   # technical-constant: the whole text of one tour page is far below this; the plan is CPU work
MAX_LIST_ITEMS = 200       # technical-constant: highlights / keywords of one page


def _size(value: Any) -> int:
    if isinstance(value, str):
        return len(value)
    if isinstance(value, list):
        if len(value) > MAX_LIST_ITEMS:
            raise ValueError(f"a list holds at most {MAX_LIST_ITEMS} items")
        return sum(_size(v) for v in value)
    return len(json.dumps(value, default=str))


class SentencePlanBody(BaseModel):
    place: SentencePlace
    sentence: str = Field(..., min_length=1, max_length=4000)
    fields: dict[str, Any] = Field(..., max_length=40)
    take: Optional[list[str]] = Field(None, max_length=200)

    @field_validator("fields")
    @classmethod
    def _not_too_big(cls, v: dict[str, Any]) -> dict[str, Any]:
        if sum(_size(x) for x in v.values()) > MAX_TEXT_CHARS:
            raise ValueError(f"the text is longer than {MAX_TEXT_CHARS} characters")
        return v


@router.post("/review-queue/{review_id}/sentences/plan",
             summary="The before / after of removing one sentence from the text in the editor (writes nothing)")
async def admin_plan_sentence_cut(review_id: str, body: SentencePlanBody, request: Request,
                                  x_admin_secret: str = Header(None)):
    """``fields``: the text columns as they stand in the editor. ``take``: the ids of the changes to include (none sent:
    the sentence and its plain copies). 404 ``sentence_gone`` when the sentence is not in that text any more."""
    verify_admin_secret(x_admin_secret)
    unknown = set(body.fields) - set(day_checks.TEXT_FIELDS)
    if unknown:
        raise HTTPException(status_code=422, detail=f"Not text fields: {sorted(unknown)}")
    if not _is_uuid(review_id):
        raise HTTPException(status_code=404, detail="review not found")
    async with request.app.state.pool.acquire() as conn:
        tour_id = await conn.fetchval(_TOUR_SQL, review_id, MASTER_TENANT_ID)
        if tour_id is None:
            raise HTTPException(status_code=404, detail="review not found")
        source, _words, _country = await attest_inputs(conn, tour_id)
    try:
        # pure CPU work (regexes over the page): off the event loop
        out = await asyncio.to_thread(sentence_cut.plan, body.fields, source, body.place.model_dump(), body.sentence,
                                      body.take)
    except sentence_cut.SentenceGone as e:
        raise HTTPException(status_code=404, headers={"X-Error-Code": "sentence_gone"},
                            detail={"code": "sentence_gone", "message": str(e)})
    return {"review_id": review_id, **out}
