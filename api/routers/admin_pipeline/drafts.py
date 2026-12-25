# api/routers/admin_pipeline/drafts.py — AA-1146 (S285): a person's draft version of a tour's wording, its diff
# against the live version, its publish through the one gate, the Master's hand-edit lock and the source tour's history.
"""Routes (prefix /admin, POLICY in api/core/staff_authz.py):

  GET    /tours/{tour_id}/draft          the open draft (if any), the live version, the per-field diff, the lock and
                                         whether two-person publishing is on (content.read)
  PUT    /tours/{tour_id}/draft          create the draft (a copy of the live version, or of base_version_num) or save
                                         fields into the open one; a reason is required (content.write). AA-1404:
                                         a save whose page text no longer offers elephant riding clears the policy
                                         marker of the pending review row of its base version (audited).
                                         AA-1428: with ``expected`` a field another person changed in the meantime
                                         is refused (409 ``stale_fields`` with their text), nothing is saved
  DELETE /tours/{tour_id}/draft          discard the open draft (status rejected, kept for history) (content.write)
  POST   /tours/{tour_id}/draft/send     AA-1406: send the open draft for approval: mark it (metadata
                                         sent_for_approval, its text hash and last save) and audit it; never
                                         publishes. The next save clears the mark. AA-1407 PR 3: only a draft
                                         whose checks passed (409 ``checks_not_passed``) (content.write).
                                         AA-1429 A10i: PUT draft and this route are the only writes of the
                                         Dev-only Content Team E2E session, on a SYNTHETIC tour only (403
                                         ``e2e_read_only`` before any write: api/core/e2e_staff.py)
  POST   /tours/{tour_id}/draft/withdraw AA-1407 PR 3: take the send back (the mark removed, one audit row
                                         ``tour_version.send_withdrawn``; 409 ``not_sent``) (content.write)
  POST   /tours/{tour_id}/draft/publish  publish it: the re-check gate (a passing re-validation, or AA-1377 the
                                         human-attest structural checks while cis.content.human_attest_publish is
                                         on), the two-person rule, then process_export (exit human_publish), which
                                         locks the Master (content.publish | review.act)
  POST   /tours/{tour_id}/unlock         lift the hand-edit lock so automatic reruns may replace the Master again
                                         (master.admin)
  GET    /tours/{tour_id}/raw-revisions  the source tour's edit and Excel-merge history (content.read)

One open draft per tour (status 'draft', origin 'human'); every save is audited (acp_shared.audit_log, before / after of
the fields) and recorded as a writing signal of the field (AA-916 WM-05), like the inline edit it replaces. Before CIS
457 is applied every route answers 503 ``versions_not_ready``.
"""
import json
from typing import Any, Optional

import asyncpg
from fastapi import Body, Header, HTTPException, Request
from pydantic import BaseModel, Field, field_validator

from api.core import e2e_staff
from api.core.staff_authz import request_staff_identity
from api.routers.admin import verify_admin_secret
from api.routers.admin_pipeline._publish import (enforce_publish_gate, facts_editors, human_attest_gate,
                                                 publish_refusal_of, refusal_fields, request_actor)
from api.routers.admin_pipeline._shared import logger, router
from api.routers.admin_pipeline.tour_detail import _record_field_edit_signals
from api.routers.admin_pipeline.uploads import _lifecycle_http
from api.services import content_publish_gate as gate
from services.acp_shared.audit_log import write_audit_log
from services.content_generation import human_lock
from services.content_generation import send_marks, to_publish
from services.content_generation import tour_draft as td
from services.quality import final_contract_store as _fc_store
from services.quality import human_attest
from services.quality import review_days as day_checks
from shared.tour_liveness import SOURCE_NOT_LIVE, SourceNotLiveError, source_not_live_message, source_state

MASTER_TENANT = "00000000-0000-0000-0000-000000000001"
NOT_READY = {"code": "versions_not_ready",
             "message": "Tour versions are not available yet: the database update (CIS 457) is not applied"}
RESOURCE = "tour_version"


CUTS_MAX = 100              # technical-constant: removals named in one save's audit row
CUT_CHARS_MAX = 1000        # technical-constant: one removed sentence as the audit row keeps it
CUTS_CHARS_MAX = 20_000     # technical-constant: every removed sentence of one save together


class DraftCut(BaseModel):
    """AA-1428: one sentence this save removes through "Remove this sentence" (for the audit row only)."""
    field: str
    day_index: Optional[int] = None
    item: Optional[int] = None
    sentence: str


def _cut_or_none(raw: Any) -> Optional[dict]:
    """One cut as the audit keeps it, shortened; None when it is not one (audit data never refuses a save)."""
    if not isinstance(raw, dict) or not isinstance(raw.get("field"), str) or not isinstance(raw.get("sentence"), str):
        return None
    index = {k: raw.get(k) if isinstance(raw.get(k), int) and raw.get(k) >= 0 else None for k in ("day_index", "item")}
    return {"field": raw["field"][:40], **index, "sentence": raw["sentence"][:CUT_CHARS_MAX]}


def audit_cuts(cuts: list[DraftCut], fields: dict) -> list[dict]:
    """The cuts the audit row names: only of a draft field this save writes, and at most CUTS_CHARS_MAX characters."""
    out, left = [], CUTS_CHARS_MAX
    for c in cuts:
        if c.field not in td.DRAFT_FIELDS or c.field not in fields or left <= 0:
            continue
        out.append({**c.model_dump(), "sentence": c.sentence[:left]})
        left -= len(out[-1]["sentence"])
    return out


class DraftSave(BaseModel):
    fields: dict = Field(default_factory=dict)
    reason: str = Field(min_length=td.REASON_MIN, max_length=td.REASON_MAX)
    base_version_num: Optional[int] = Field(None, ge=1)
    # AA-1428: {field: hash of the text this save was made on} (field_shas of GET .../findings); a field left out is
    # saved as before
    expected: dict[str, str] = Field(default_factory=dict)
    # AA-1428: the sentences "Remove this sentence" took out of this save's text, for the audit row (details.cuts)
    cuts: list[DraftCut] = Field(default_factory=list)

    @field_validator("cuts", mode="before")
    @classmethod
    def _lenient_cuts(cls, v: Any) -> list:
        """Never a 422 for audit data: the first CUTS_MAX well-formed cuts, shortened; anything else is dropped."""
        return [c for c in map(_cut_or_none, v[:CUTS_MAX] if isinstance(v, list) else []) if c]


class AttestBody(BaseModel):
    """AA-1377: the person's attestation of the text they read: its hash (from GET .../findings) and the confirmed
    codes (forbidden words, elephant riding, an unbacked meal or clock line)."""
    text_sha: str = Field(min_length=64, max_length=64)
    confirm: list[str] = Field(default_factory=list, max_length=len(day_checks.CONFIRM_CODES))


class DraftPublishBody(BaseModel):
    attest: Optional[AttestBody] = None


class UnlockBody(BaseModel):
    reason: str = Field(min_length=td.REASON_MIN, max_length=td.REASON_MAX)


_COLS = ", ".join(f"gc.{f}" for f in td.DRAFT_FIELDS)
_DRAFT_SQL = f"""
    SELECT gc.id::text AS id, gc.version_num, gc.status::text AS status, gc.tenant_id, gc.origin,
           gc.parent_version_num, gc.edit_reason, gc.author_id, gc.edit_diff, gc.revalidate_passed, gc.human_edited,
           gc.reviewed_by::text AS reviewed_by, gc.metadata,
           gc.created_at, gc.edited_at, {_COLS}
      FROM silver_aa_internal.generated_content gc
     WHERE gc.tour_id = $1::uuid AND gc.status = 'draft' AND gc.origin = 'human'
     ORDER BY gc.version_num DESC LIMIT 1
"""
_LIVE_SQL = f"""
    SELECT gc.id::text AS id, gc.version_num, p.human_lock_at, {_COLS}
      FROM gold_aa_internal.published_tours p
      JOIN silver_aa_internal.generated_content gc ON gc.id = p.generated_content_id
     WHERE p.tour_id = $1::uuid
"""


def _iso(v):
    return v.isoformat() if v is not None else None


def _draft_editors(d) -> list:
    """Everyone who wrote the draft: its author, the editors of its saves and a hand editor of the row (reviewed_by,
    set by an inline edit of a version), as versions._version_editors counts them for a promote."""
    editors = td.editors_of(d["edit_diff"], d["author_id"])
    if d["reviewed_by"]:
        editors.append(f"admin:{d['reviewed_by']}")
    return editors


def _draft_out(d) -> Optional[dict]:
    if d is None:
        return None
    return {"id": d["id"], "version_num": d["version_num"], "base_version_num": d["parent_version_num"],
            "reason": d["edit_reason"], "author": d["author_id"],
            "editors": _draft_editors(d),
            "checks_passed": d["revalidate_passed"], "created_at": _iso(d["created_at"]),
            "edited_at": _iso(d["edited_at"]), "fields": td.fields_of(d),
            # AA-1406: {by, at, current} once sent for approval (current: no save since), else None
            "sent_for_approval": to_publish.view(d)}


async def _read(conn, tour_id: str):
    """(draft row, live row) of the tour; 503 before CIS 457."""
    try:
        draft = await conn.fetchrow(_DRAFT_SQL, tour_id)
    except asyncpg.exceptions.UndefinedColumnError:
        raise HTTPException(status_code=503, detail=NOT_READY)
    live = await conn.fetchrow(_LIVE_SQL, tour_id)
    return draft, live


async def draft_refusal(conn, request: Optional[Request], tour_id: str, draft) -> Optional[str]:
    """AA-1407: the publish gate's refusal code for this caller on the tour's open draft (the editors the publish
    counts, :func:`_publish_gate`), or None (no draft, or no request)."""
    if draft is None or request is None:
        return None
    return await publish_refusal_of(conn, request, editors=_draft_editors(draft) + await facts_editors(conn, tour_id))


async def _state(conn, tour_id: str, request: Optional[Request] = None) -> dict:
    """The draft view of a tour. AA-1407: with ``request``, ``publish_refusal`` / ``publish_refusal_message`` say
    whether the caller's Publish of the open draft would be refused (null: no draft, or it would not)."""
    draft, live = await _read(conn, tour_id)
    live_fields = td.fields_of(live) if live else None
    return {
        **refusal_fields(await draft_refusal(conn, request, tour_id, draft)),
        "tour_id": tour_id,
        "live": ({"id": live["id"], "version_num": live["version_num"], "fields": live_fields} if live else None),
        "draft": _draft_out(draft),
        "diff": td.diff_fields(live_fields, td.fields_of(draft)) if draft else [],
        "lock": await human_lock.lock_of(conn, tour_id),
        "two_person_publish": await gate.switch_on(conn),
    }


async def _tour_exists(conn, tour_id: str) -> None:
    if not await conn.fetchval("SELECT 1 AS ok FROM silver_aa_internal.raw_tours WHERE tour_id = $1::uuid", tour_id):
        raise HTTPException(status_code=404, detail=f"Tour {tour_id} not found")


async def _refuse_e2e_tour(request: Request, conn, tour_id: str) -> None:
    """AA-1429 (root ADR 0006a A10i): the Content Team E2E session saves and sends a SYNTHETIC tour's draft only; any
    other Dev-only E2E session never (defence in depth behind the bearer middleware and the route policy). 403
    ``e2e_read_only`` before any write or audit row; a no-op without a DB read for every other caller."""
    reason = await e2e_staff.synthetic_tour_refusal(request_staff_identity(request), conn, tour_id)
    if reason is not None:
        logger.warning("tour_draft_e2e_refused", tour_id=tour_id, reason=reason)
        raise HTTPException(status_code=403, detail=e2e_staff.E2E_READ_ONLY)


@router.get("/tours/{tour_id}/draft")
async def get_tour_draft(tour_id: str, request: Request, x_admin_secret: str = Header(None)):
    verify_admin_secret(x_admin_secret)
    async with request.app.state.pool.acquire() as conn:
        await _tour_exists(conn, tour_id)
        return await _state(conn, tour_id, request)


_INSERT_DRAFT_SQL = """
    INSERT INTO silver_aa_internal.generated_content (
        tour_id, tenant_id, version_num,
        aa_name, aa_subtitle, aa_summary, aa_description, aa_highlights, aa_itineraries,
        mobile_card_text, seo_title, seo_meta, seo_keywords_used, og_tags,
        model_editorial, model_schema, prompt_version, brand_rules_version,
        status, retry_count, metadata, fallback_used, human_edited, edited_at, edit_diff, revalidate_passed,
        satellite_used, fs_id, origin, parent_version_num, edit_reason, author_id
    )
    SELECT g.tour_id, g.tenant_id,
           (SELECT MAX(x.version_num) + 1 FROM silver_aa_internal.generated_content x WHERE x.tour_id = g.tour_id),
           g.aa_name, g.aa_subtitle, g.aa_summary, g.aa_description, g.aa_highlights, g.aa_itineraries,
           g.mobile_card_text, g.seo_title, g.seo_meta, g.seo_keywords_used, g.og_tags,
           g.model_editorial, g.model_schema, g.prompt_version, g.brand_rules_version,
           'draft', 0,
           g.metadata - 'final_contract' - 'final_contract_log' - 's1_job_id' - 'recompose_of' - 'copy_repair_of'
           - 'sent_for_approval',
           false, true, now(), $3::jsonb, NULL,
           false, g.fs_id, 'human', g.version_num, $4, $5
      FROM silver_aa_internal.generated_content g
     WHERE g.id = $2::uuid AND g.tour_id = $1::uuid
    RETURNING id::text AS id
"""


async def _base_version(conn, tour_id: str, base_version_num: Optional[int]):
    if base_version_num is not None:
        row = await conn.fetchrow(
            "SELECT id::text AS id FROM silver_aa_internal.generated_content WHERE tour_id = $1::uuid "
            "AND version_num = $2 AND status <> 'draft'", tour_id, base_version_num)
        if row is None:
            raise HTTPException(status_code=404, detail=f"v{base_version_num} of this tour not found")
        return row["id"]
    live = await conn.fetchval("SELECT generated_content_id::text AS id FROM gold_aa_internal.published_tours "
                               "WHERE tour_id = $1::uuid", tour_id)
    if live:
        return live
    newest = await conn.fetchval(
        "SELECT id::text AS id FROM silver_aa_internal.generated_content WHERE tour_id = $1::uuid "
        "AND status <> 'draft' ORDER BY version_num DESC LIMIT 1", tour_id)
    if not newest:
        raise HTTPException(status_code=409, detail="This tour has no written version yet: run the rewrite first")
    return newest


async def _policy_reworded(conn, tour_id: str, base_version_num, fields: dict, actor: str) -> None:
    """AA-1404: a save whose page text no longer offers elephant riding marks the pending policy review row of its
    base version reworded (a plain Approve of it is refused: the edited copy is what gets published), and a later save
    that offers riding again makes it a policy row again (services/quality/policy_reword.after_draft_save, audited).
    In a savepoint and best-effort: a failure here is logged and never fails the save (the row then stays as it was
    until the next save)."""
    from services.quality import policy_reword
    try:
        async with conn.transaction():
            await policy_reword.after_draft_save(conn, tour_id=tour_id, base_version_num=base_version_num,
                                                 fields=fields, actor=actor)
    except Exception as e:  # noqa: BLE001 — best-effort by contract
        logger.warning("policy_reword_after_save_failed", tour_id=tour_id, error=repr(e)[:200])


async def _policy_reword_undone(conn, tour_id: str, base_version_num, actor: str) -> None:
    """AA-1404: the discarded draft was the rewording of a policy review row: the row is a policy row again (marker
    and summary back, audited; services/quality/policy_reword.after_draft_discard). Same savepoint, best-effort."""
    from services.quality import policy_reword
    try:
        async with conn.transaction():
            await policy_reword.after_draft_discard(conn, tour_id=tour_id, base_version_num=base_version_num,
                                                    actor=actor)
    except Exception as e:  # noqa: BLE001 — best-effort by contract
        logger.warning("policy_reword_after_discard_failed", tour_id=tour_id, error=repr(e)[:200])


_LAST_SAVE_SQL = """
    SELECT actor, created_at FROM acp_shared.audit_log
     WHERE resource_type = 'tour_version' AND resource_id = $1 AND action = 'tour_version.draft_saved'
       AND details -> 'after' ?| $2::text[]
     ORDER BY created_at DESC, chain_seq DESC NULLS LAST LIMIT 1
"""


def _named_saver(last, actor: str, edited_at) -> tuple[str, Any]:
    """(whose name the stale answer may give, when): the last saver of those fields, but not the caller (another tab of
    mine is "someone"), and not when that save is older than the draft's last change (the text changed some other way:
    then the time is that change)."""
    if last is None:
        return "", None
    if edited_at is not None and last["created_at"] is not None and last["created_at"] < edited_at:
        return "", edited_at
    return ("" if last["actor"] == actor else str(last["actor"]).partition(":")[2]), last["created_at"]


async def _refuse_stale(conn, draft, stored: dict, body: DraftSave, actor: str) -> None:
    """AA-1428: 409 ``stale_fields`` when a field of this save was changed by someone else since it was loaded: the
    page names the field, keeps the person's edits and shows the other text beside them. Another field's change is no
    reason to refuse."""
    stale = td.stale_fields(stored, body.fields, body.expected)
    if not stale:
        return
    from services.quality.sentence_answers import names_of
    last = await conn.fetchrow(_LAST_SAVE_SQL, draft["id"], [s["field"] for s in stale])
    by, at = _named_saver(last, actor, draft["edited_at"])
    raise HTTPException(status_code=409, headers={"X-Error-Code": "stale_fields"}, detail={
        "code": "stale_fields", "fields": stale, "by_name": (await names_of(conn, [by])).get(by) if by else None,
        "at": _iso(at) if at else None,
        "message": "Another person changed the same text since you opened it: " + ", ".join(
            s["field"] for s in stale)})


@router.put("/tours/{tour_id}/draft")
async def put_tour_draft(tour_id: str, request: Request, body: DraftSave = Body(...),
                         x_admin_secret: str = Header(None)):
    """Create the tour's draft or save fields into it. The draft is a new version (never an overwrite of the live one);
    every save resets the re-check (a publish needs a passing re-validation of what is saved now)."""
    verify_admin_secret(x_admin_secret)
    invalid = set(body.fields) - set(td.DRAFT_FIELDS)
    if invalid:
        raise HTTPException(status_code=400, detail=f"Fields not allowed: {sorted(invalid)}")
    reason = td.clean_reason(body.reason)
    if reason is None:
        raise HTTPException(status_code=422, detail=f"Say why you edit this tour ({td.reason_range()})")
    actor = request_actor(request)
    fields = list(body.fields)
    pool = request.app.state.pool
    async with pool.acquire() as conn:
        await _tour_exists(conn, tour_id)
        await _refuse_e2e_tour(request, conn, tour_id)
        async with conn.transaction():
            await conn.execute("SELECT pg_advisory_xact_lock(hashtextextended($1, 1146))", tour_id)
            draft, _live = await _read(conn, tour_id)
            created = draft is None
            if created:
                base_id = await _base_version(conn, tour_id, body.base_version_num)
                # the author is author_id (reviewed_by, an admin_users FK, stays NULL: the editors are in edit_diff)
                draft_id = await conn.fetchval(
                    _INSERT_DRAFT_SQL, tour_id, base_id, json.dumps(td.with_editor({}, actor, fields, reason)),
                    reason, actor)
                draft, _live = await _read(conn, tour_id)
            else:
                draft_id = draft["id"]
                if body.base_version_num is not None and draft["parent_version_num"] != body.base_version_num:
                    # AA-1376: the Review Queue edits one version; an open draft of another version is someone else's
                    raise HTTPException(status_code=409, headers={"X-Error-Code": "draft_other_base"}, detail={
                        "code": "draft_other_base", "base_version_num": draft["parent_version_num"],
                        "message": (f"This tour already has an open draft (v{draft['version_num']}, from "
                                    f"v{draft['parent_version_num']}): publish or discard it first")})
            before = td.fields_of(draft)
            await _refuse_stale(conn, draft, before, body, actor)
            # AA-1406: a save of the text takes back a sent-for-approval mark (the approver never publishes another
            # text); the writer sends it again
            mark_cleared = bool(fields) and to_publish.is_current(draft)
            if fields:
                cols = ", ".join(
                    f"{f} = ${i + 1}::jsonb" if f in td.JSONB_FIELDS else f"{f} = ${i + 1}"
                    for i, f in enumerate(fields))
                n = len(fields)
                await conn.execute(
                    f"UPDATE silver_aa_internal.generated_content SET {cols}, edit_reason = ${n + 1},"
                    f" edited_at = now(), metadata = {to_publish.WITHDRAW},"
                    f" edit_diff = ${n + 2}::jsonb, revalidate_passed = NULL, human_edited = true"
                    f" WHERE id = ${n + 3}::uuid AND status = 'draft'",
                    *[td.db_value(f, body.fields[f]) for f in fields], reason,
                    json.dumps(td.with_editor(draft["edit_diff"], actor, fields, reason)), draft_id)
                # AA-916 WM-05: one writing signal per changed writer-text field (same transaction as the save)
                sig_before = {"tenant_id": draft["tenant_id"],
                              **{f: td.db_value(f, before[f]) for f in fields}}
                await _record_field_edit_signals(conn, draft_id, sig_before, body.fields, fields, actor)
            await write_audit_log(
                conn, tenant_id=None, actor=actor, action="tour_version.draft_saved", resource_type=RESOURCE,
                resource_id=draft_id, details={
                    "tour_id": tour_id, "version_num": draft["version_num"], "created": created, "reason": reason,
                    "base_version_num": draft["parent_version_num"],
                    **({"sent_mark_cleared": True} if mark_cleared else {}),
                    "before": {f: before[f] for f in fields}, "after": {f: body.fields[f] for f in fields},
                    **({"cuts": cuts} if (cuts := audit_cuts(body.cuts, body.fields)) else {}),
                    # AA-1376: the before / after text of each itinerary day the save changed
                    **({"days": day_checks.day_diff(before["aa_itineraries"], body.fields["aa_itineraries"])}
                       if "aa_itineraries" in fields else {})})
            if fields:
                await _policy_reworded(conn, tour_id, draft["parent_version_num"], {**before, **body.fields}, actor)
    # AA-1047 W1: the saved text through the REPORT-mode final contract (recorded, never blocks); after the commit.
    async with pool.acquire() as conn:
        await _fc_store.record_s1_exit(conn, draft_id, "human_edit")
        state = await _state(conn, tour_id, request)
    logger.info("tour_draft_saved", tour_id=tour_id, version_id=draft_id, created=created, fields=fields)
    return {**state, "created": created, "checks_required": True}


@router.post("/tours/{tour_id}/draft/send")
async def send_tour_draft(tour_id: str, request: Request, x_admin_secret: str = Header(None)):
    """AA-1406: send the tour's open draft for approval. Marks the draft (``metadata.sent_for_approval``: who, when,
    the hash of its text and its last save) and writes one audit row ``tour_version.sent_for_approval``; an approver
    then finds it on Today (``content_to_publish``). Never publishes, never changes the status, never notifies.
    404 no open draft; 409 ``no_changes`` when the draft equals the live version; a draft already sent and not saved
    since answers 200 ``already_sent`` (no second audit row). The next save of the draft clears the mark."""
    verify_admin_secret(x_admin_secret)
    actor = request_actor(request)
    async with request.app.state.pool.acquire() as conn:
        await _tour_exists(conn, tour_id)
        await _refuse_e2e_tour(request, conn, tour_id)
        async with conn.transaction():
            await conn.execute("SELECT pg_advisory_xact_lock(hashtextextended($1, 1146))", tour_id)
            draft, live = await _read(conn, tour_id)
            if draft is None:
                raise HTTPException(status_code=404, detail="This tour has no open draft")
            if live is not None and not td.diff_fields(td.fields_of(live), td.fields_of(draft)):
                raise HTTPException(status_code=409, headers={"X-Error-Code": "no_changes"}, detail={
                    "code": "no_changes", "message": "This draft has no change from the live version yet"})
            already = to_publish.is_current(draft)
            if not already and draft["revalidate_passed"] is not True:
                # AA-1407 PR 3: the approver gets a draft whose checks passed on the text saved now (a save resets
                # them); the button says so before the call
                raise HTTPException(status_code=409, headers={"X-Error-Code": send_marks.CHECKS_NOT_PASSED},
                                    detail=send_marks.checks_refusal(
                                        "Run the checks on this draft and let them pass before you send it"))
            if not already:
                sha = human_attest.text_sha(draft)
                await conn.fetchval(to_publish.MARK_SQL, draft["id"], actor, sha)
                await write_audit_log(
                    conn, tenant_id=None, actor=actor, action="tour_version.sent_for_approval",
                    resource_type=RESOURCE, resource_id=draft["id"],
                    details={"tour_id": tour_id, "version_num": draft["version_num"], "text_sha": sha})
        state = await _state(conn, tour_id, request)
    logger.info("tour_draft_sent_for_approval", tour_id=tour_id, version_id=draft["id"], already_sent=already)
    return {**state, "already_sent": already}


@router.post("/tours/{tour_id}/draft/withdraw")
async def withdraw_tour_draft(tour_id: str, request: Request, x_admin_secret: str = Header(None)):
    """AA-1407 PR 3: take a Send for approval back. Removes the draft's mark and writes one audit row
    ``tour_version.send_withdrawn`` (who sent it and when); the approver's count drops. 404 no open draft, 409
    ``not_sent`` when the draft carries no mark. The draft itself is kept."""
    verify_admin_secret(x_admin_secret)
    actor = request_actor(request)
    async with request.app.state.pool.acquire() as conn:
        await _tour_exists(conn, tour_id)
        async with conn.transaction():
            await conn.execute("SELECT pg_advisory_xact_lock(hashtextextended($1, 1146))", tour_id)
            draft, _live = await _read(conn, tour_id)
            if draft is None:
                raise HTTPException(status_code=404, detail="This tour has no open draft")
            mark = to_publish.mark_of(draft["metadata"])
            if mark is None:
                raise HTTPException(status_code=409, headers={"X-Error-Code": send_marks.NOT_SENT}, detail={
                    "code": send_marks.NOT_SENT, "message": "This draft was not sent for approval"})
            await conn.execute(to_publish.UNMARK_SQL, draft["id"])
            await write_audit_log(
                conn, tenant_id=None, actor=actor, action="tour_version.send_withdrawn", resource_type=RESOURCE,
                resource_id=draft["id"], details={
                    "tour_id": tour_id, "version_num": draft["version_num"], "sent_by": mark.get("by"),
                    "sent_at": mark.get("at"), "was_current": to_publish.is_current(draft)})
        state = await _state(conn, tour_id, request)
    logger.info("tour_draft_send_withdrawn", tour_id=tour_id, version_id=draft["id"])
    return {**state, "withdrawn": True}


@router.delete("/tours/{tour_id}/draft")
async def discard_tour_draft(tour_id: str, request: Request, x_admin_secret: str = Header(None)):
    verify_admin_secret(x_admin_secret)
    actor = request_actor(request)
    async with request.app.state.pool.acquire() as conn:
        async with conn.transaction():
            draft, _live = await _read(conn, tour_id)
            if draft is None:
                raise HTTPException(status_code=404, detail="This tour has no open draft")
            await conn.execute("UPDATE silver_aa_internal.generated_content SET status = 'rejected' "
                               "WHERE id = $1::uuid AND status = 'draft'", draft["id"])
            await write_audit_log(conn, tenant_id=None, actor=actor, action="tour_version.draft_discarded",
                                  resource_type=RESOURCE, resource_id=draft["id"],
                                  details={"tour_id": tour_id, "version_num": draft["version_num"]})
            await _policy_reword_undone(conn, tour_id, draft["parent_version_num"], actor)
    return {"tour_id": tour_id, "discarded": draft["version_num"]}


async def _hand_made_complete(pool, conn, tour_id: str) -> None:
    """AA-1148: a hand-made tour (raw_tours.entry_origin 'manual', CIS 478) publishes only with its required list
    complete (409 ``required_missing``); a sheet tour is not checked here."""
    from services.content_workspace import store as cw
    try:
        await cw.publish_check(pool, conn, tour_id)
    except cw.WorkspaceError as e:
        raise HTTPException(status_code=e.status, detail=e.detail(), headers={"X-Error-Code": e.code})


_REOPEN_DRAFT_SQL = """
    UPDATE silver_aa_internal.generated_content g SET status = 'draft'
     WHERE g.id = $1::uuid AND g.status = 'hitl'
       AND NOT EXISTS (SELECT 1 FROM silver_aa_internal.generated_content o
                        WHERE o.tour_id = g.tour_id AND o.status = 'draft')
"""


async def _reopen_draft(pool, version_id: str) -> None:
    """AA-1148: the required list became incomplete between the check and process_export (a race), which moved the
    open draft approved -> hitl: put it back to 'draft' so the person keeps editing it (unless another draft opened)."""
    async with pool.acquire() as conn:
        await conn.execute(_REOPEN_DRAFT_SQL, version_id)


@router.post("/tours/{tour_id}/draft/publish")
async def publish_tour_draft(tour_id: str, request: Request, body: Optional[DraftPublishBody] = Body(None),
                             x_admin_secret: str = Header(None)):
    """Make the open draft the tour's live version. The one gate: the human-edit rule (services/quality/human_attest:
    a passing re-validation of the saved text, or AA-1377 with a body ``attest`` {text_sha, confirm} and
    cis.content.human_attest_publish on, the structural checks of the human-attest publish, no AI re-validation: 409
    ``revalidate_required`` / ``human_attest_off`` / ``stale_text``, 422 ``structural_errors`` /
    ``confirmation_required``), the two-person rule while cis.content.publish_two_person is on (403
    ``two_person_required`` / ``same_person``), a hand-made tour's complete required list (409 ``required_missing``,
    AA-1148), a live source (409 ``source_not_live``); then process_export with exit
    ``human_publish`` (atomize, segment, source fan-out) locks the Master against automatic reruns."""
    verify_admin_secret(x_admin_secret)
    attest = body.attest if isinstance(body, DraftPublishBody) else None   # a direct call passes the Body default
    return await publish_open_draft(request, tour_id, attest=attest)


async def publish_open_draft(request: Request, tour_id: str, *, attest: Optional[AttestBody],
                             review: Optional["ReviewPublish"] = None) -> dict:
    """The publish of a tour's open draft (the route above, and AA-1377 the Review Queue's Publish to Master, which
    passes ``review``: the draft must be an edit of the review's version, and the review rows are closed in the same
    transaction so the elephant-riding policy sees the person's approval of the published version)."""
    actor = request_actor(request)
    pool = request.app.state.pool
    async with pool.acquire() as conn:
        async with conn.transaction():
            draft, live = await _locked_draft(conn, tour_id, review)
            stamp = await _publish_gate(conn, request, pool, tour_id, draft, attest, review, actor)
            await conn.execute(
                "UPDATE silver_aa_internal.generated_content SET status = 'approved',"
                " metadata = CASE WHEN $2::jsonb IS NULL THEN metadata"
                " ELSE COALESCE(metadata, '{}'::jsonb) || jsonb_build_object('human_attest', $2::jsonb) END"
                " WHERE id = $1::uuid AND status = 'draft'", draft["id"], json.dumps(stamp) if stamp else None)
            if review is not None:
                await review.close(conn, draft, actor)
            await _audit_publish(conn, actor, tour_id, draft, live, stamp, review)
    exported = await _export_draft(pool, draft, actor, review, contract_exit="human_publish")
    logger.info("tour_draft_published", tour_id=tour_id, version_id=draft["id"], version_num=draft["version_num"],
                atomize_job_id=exported.get("atomize_job_id"), human_attest=stamp is not None,
                review_id=getattr(review, "review_id", None))
    return {"published": True, "tour_id": tour_id, "version_num": draft["version_num"], "version_id": draft["id"],
            "published_tour_id": exported.get("catalog_id"), "atomize_job_id": exported.get("atomize_job_id"),
            "locked": True, "human_attest": stamp}


async def _locked_draft(conn, tour_id: str, review):
    """(draft, live) with the draft row locked; 404 no draft; AA-1377 with ``review``: 409 when the review is closed
    or the open draft is not an edit of the review's version."""
    draft, _live = await _read(conn, tour_id)
    if review is not None:
        await review.lock(conn)
        if draft is None or draft["parent_version_num"] != review.version_num:
            raise HTTPException(status_code=409, headers={"X-Error-Code": "no_human_draft"}, detail={
                "code": "no_human_draft",
                "message": "Save your edits first: this version has no edited copy to publish"})
    if draft is None:
        raise HTTPException(status_code=404, detail="This tour has no open draft")
    await conn.execute(
        "SELECT 1 AS ok FROM silver_aa_internal.generated_content WHERE id = $1::uuid FOR UPDATE", draft["id"])
    return await _read(conn, tour_id)   # re-read under the row lock (a save may have just committed)


async def _publish_gate(conn, request: Request, pool, tour_id: str, draft, attest, review, actor: str):
    """The one gate (two-person rule, a hand-made tour's list, the human-edit rule, a live source). Returns the
    attestation to stamp (AA-1377), or None for the re-validation path."""
    # AA-1148: a hand-made tour's facts writers are writers of what goes live too
    await enforce_publish_gate(conn, request, editors=_draft_editors(draft) + await facts_editors(conn, tour_id))
    await _hand_made_complete(pool, conn, tour_id)   # AA-1148: the required list of a hand-made tour
    stamp = None
    if attest is not None:
        stamp = await human_attest_gate(
            conn, tour_id=tour_id, version=draft, text_sha_in=attest.text_sha, confirm=attest.confirm, actor=actor,
            review_id=getattr(review, "review_id", None), base_version_num=draft["parent_version_num"])
    elif not await human_attest.cleared_in(conn, draft):
        raise HTTPException(
            status_code=409, headers={"X-Error-Code": "revalidate_required"},
            detail={"code": "revalidate_required",
                    "message": "Run the checks on this draft and let them pass before you publish it"})
    src = await source_state(conn, tour_id)
    if not src.live:
        raise HTTPException(status_code=409, detail=source_not_live_message(src, "publish this draft"),
                            headers={"X-Error-Code": SOURCE_NOT_LIVE})
    return stamp


async def _audit_publish(conn, actor: str, tour_id: str, draft, live, stamp, review) -> None:
    diff = td.diff_fields(td.fields_of(live) if live else None, td.fields_of(draft))
    await write_audit_log(
        conn, tenant_id=None, actor=actor, action="tour_version.published", resource_type=RESOURCE,
        resource_id=draft["id"], details={
            "tour_id": tour_id, "version_num": draft["version_num"],
            "replaced_version_num": live["version_num"] if live else None, "reason": draft["edit_reason"],
            "fields": [d["field"] for d in diff],
            "before": {d["field"]: d["before"] for d in diff}, "after": {d["field"]: d["after"] for d in diff},
            # AA-1377: published on the person's attestation (structural checks only), from a Review Queue row
            "human_attest": stamp, "review_id": getattr(review, "review_id", None),
            # AA-1407 PR 3: the published text's hash and, when it was sent, whether it is the text that was sent
            "text_sha": human_attest.text_sha(draft), **_sent_note(draft)})


def _sent_note(draft) -> dict:
    """The publish audit's ``sent_for_approval`` (who sent the draft, when, its hash then, and ``matches_sent``), or
    nothing when it was never sent."""
    mark = to_publish.mark_of(draft["metadata"])
    if mark is None:
        return {}
    return {"sent_for_approval": {"sent_by": mark.get("by"), "sent_at": mark.get("at"),
                                  "text_sha": mark.get("text_sha"), "matches_sent": to_publish.is_current(draft)}}


async def _export_draft(pool, draft, actor: str, review, *, contract_exit: str) -> dict:
    """process_export with the caller's exit (human_publish: the hand-edit lock; A3 re-reads changed days); its
    refusals as 409."""
    from services.export.handler import process_export
    from services.tour_lifecycle import LifecycleError
    from services.tour_lifecycle.policy import POLICY_REVIEW_REQUIRED, PolicyReviewRequiredError
    from services.content_workspace.store import RequiredMissingError
    try:
        return await process_export(draft["id"], contract_exit=contract_exit,
                                    atomize_created_by="admin:review_publish" if review else "admin:publish_draft",
                                    lock_by=actor, lock_reason=draft["edit_reason"])
    except SourceNotLiveError as e:
        if review is not None:
            await review.undo(pool, draft["id"], reopen=False)
        raise HTTPException(status_code=409, detail=source_not_live_message(e.state, "publish this draft"),
                            headers={"X-Error-Code": SOURCE_NOT_LIVE})
    except PolicyReviewRequiredError as e:   # AA-1049: elephant riding, the version is now in the Review Queue
        raise HTTPException(status_code=409, detail=f"{e} (v{draft['version_num']} is now in the Review Queue)",
                            headers={"X-Error-Code": POLICY_REVIEW_REQUIRED})
    except RequiredMissingError as e:   # AA-1148: the required list changed between the check and the publish
        await _reopen_draft(pool, draft["id"])
        if review is not None:
            await review.undo(pool, draft["id"], reopen=True)
        raise HTTPException(status_code=409, detail=e.detail(), headers={"X-Error-Code": e.code})
    except LifecycleError as e:
        raise _lifecycle_http(e)


@router.post("/tours/{tour_id}/unlock")
async def unlock_tour(tour_id: str, request: Request, body: UnlockBody = Body(...),
                      x_admin_secret: str = Header(None)):
    """Lift the hand-edit lock: the next wave or S1 run may replace this Master again."""
    verify_admin_secret(x_admin_secret)
    reason = td.clean_reason(body.reason)
    if reason is None:
        raise HTTPException(status_code=422, detail=f"Say why you unlock this tour ({td.reason_range()})")
    actor = request_actor(request)
    async with request.app.state.pool.acquire() as conn:
        async with conn.transaction():
            old = await human_lock.clear_lock(conn, tour_id)
            if old is None:
                raise HTTPException(status_code=409, detail="This tour is not locked")
            await write_audit_log(conn, tenant_id=None, actor=actor, action="tour_version.unlocked",
                                  resource_type=RESOURCE, resource_id=tour_id,
                                  details={"tour_id": tour_id, "before": old, "after": None, "reason": reason})
    return {"tour_id": tour_id, "unlocked": True, "was": old}


@router.get("/tours/{tour_id}/raw-revisions")
async def list_raw_revisions(tour_id: str, request: Request, x_admin_secret: str = Header(None),
                             limit: int = 50):
    verify_admin_secret(x_admin_secret)
    limit = max(1, min(int(limit), 200))
    async with request.app.state.pool.acquire() as conn:
        try:
            rows = await conn.fetch(
                "SELECT revision_num, source, fields, before::text AS before, after::text AS after, actor, reason, "
                "resolutions::text AS resolutions, created_at FROM silver_aa_internal.raw_tour_revision "
                "WHERE tour_id = $1::uuid ORDER BY revision_num DESC LIMIT $2", tour_id, limit)
        except asyncpg.exceptions.UndefinedTableError:
            raise HTTPException(status_code=503, detail=NOT_READY)
    return {"tour_id": tour_id, "items": [
        {"revision_num": r["revision_num"], "source": r["source"], "fields": list(r["fields"]),
         "before": json.loads(r["before"]), "after": json.loads(r["after"]), "actor": r["actor"],
         "reason": r["reason"], "resolutions": json.loads(r["resolutions"]) if r["resolutions"] else None,
         "created_at": _iso(r["created_at"])} for r in rows]}
