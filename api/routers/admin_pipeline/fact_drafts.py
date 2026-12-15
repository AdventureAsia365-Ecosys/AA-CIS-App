# api/routers/admin_pipeline/fact_drafts.py — AA-1146 T1 (S285): the draft an Excel re-import merge becomes, and its
# publish through the gate.
"""Routes (prefix /admin, POLICY in api/core/staff_authz.py):

  GET    /tours/{tour_id}/fact-draft          the open draft of the tour's facts (if any): per field the value it was
                                              merged from, the value publishing writes and the tour's value now
                                              (content.read)
  POST   /tours/{tour_id}/fact-draft/publish  publish it: the two-person rule (cis.content.publish_two_person),
                                              the price rule (D5: price_raw only with reference_price.write), a live
                                              source and a stale check (409 ``fact_draft_stale`` when the tour changed
                                              since the merge); then the facts are written, with one history row
                                              (excel_merge) and one audit row, and the source fan-out marks what was
                                              written from the old facts (content.publish | review.act)
                                              AA-1181: a tour whose key has a hand-made version (content workspace,
                                              entry_origin 'manual') is refused first (409 ``fact_draft_hand_made``):
                                              its facts are rendered from raw_tours.manual_facts and change only in
                                              the workspace
  DELETE /tours/{tour_id}/fact-draft          discard it (kept as history) (content.write)
  POST   /tours/{tour_id}/fact-draft/send     AA-1407 PR 3: send it for approval (one audit row, the mark of
                                              services/content_generation/send_marks.py); only while its checks pass
                                              (not stale, a sheet draft not on a hand-made key, a workspace draft's
                                              required list): 409 ``checks_not_passed``. Never publishes
                                              (content.write)
  POST   /tours/{tour_id}/fact-draft/withdraw AA-1407 PR 3: take the send back (one audit row; 409 ``not_sent``)
                                              (content.write)

AA-1181 slice (d): the same routes carry the facts draft of a published hand-made tour (a content workspace save,
services/content_workspace/facts_draft.py; ``kind`` workspace in the GET). Its publish runs that module's gate (the
two-person rule over everyone who saved the draft, the version the reviewer saw (``expected_version``, 409
``fact_draft_changed``), a live source, a stale check, the required list) instead of the sheet checks; the hand-made
refusal below applies to sheet drafts only. Lock order of every facts write: the raw_tours row, then the draft (the
workspace save does the same); a deadlock anyway is a 409 ``fact_draft_busy`` to retry.

The draft is written by POST /admin/upload-staging/{id}/decide with decision ``merge`` (uploads.py,
:func:`create_fact_draft`): the tour is not touched until a person publishes. One open draft per tour (CIS 457 partial
unique index); before CIS 457 every route answers 503 ``versions_not_ready``. The merge and merge-preview refuse a
hand-made key too (uploads.py ``_merge_inputs`` calls :func:`refuse_hand_made`), so such a draft is only found when it
was opened before the check or before a hand-made version joined the key; it can still be discarded. The rule is per
key (services/tour_lifecycle/hand_made.py ``key_is_hand_made``), the same as the Duplicate Review list and
supersede / set-active: any hand-made version of the key refuses, not only the matched row.
"""
import json
from typing import Optional

import asyncpg
from fastapi import Header, HTTPException, Request

from api.routers.admin import verify_admin_secret
from api.routers.admin_pipeline._publish import (enforce_publish_gate, may_edit_price, price_read_only,
                                                 publish_refusal_of, refusal_fields, request_actor)
from api.routers.admin_pipeline._shared import logger, router
from api.services import content_publish_gate as gate
from services.acp_shared.audit_log import write_audit_log
from services.content_generation import send_marks
from services.content_workspace import facts_draft as cw_draft
from services.ingestion import excel_merge as em
from services.tour_lifecycle import key_is_hand_made
from shared.tour_liveness import SOURCE_NOT_LIVE, source_not_live_message, source_state

FACT_DRAFT_NOT_READY = {"code": "versions_not_ready",
                        "message": "Sheet drafts are not available yet: the database update (CIS 457) is not applied"}
FACT_DRAFT_RESOURCE = "raw_tour"
# AA-1181: a supplier sheet never changes a hand-made tour (its facts live in raw_tours.manual_facts, edited in the
# content workspace with its own draft, required list and two-person publish); a sheet write would leave them stale.
FACT_DRAFT_HAND_MADE = "fact_draft_hand_made"
_HAND_MADE_MESSAGES = {
    "publish": "This tour was made by hand in the content workspace: a supplier sheet never changes it. Discard this "
               "sheet draft and change the tour in the content workspace",
    "merge": "This tour was made by hand in the content workspace: a supplier sheet never merges into it. Choose "
             "Bypass, or Create a new tour to keep the sheet's tour as a separate tour",
}
_FD_OPEN_SQL = """
    SELECT id, tour_id::text AS tour_id, staging_id::text AS staging_id, fields, before::text AS before,
           after::text AS after, resolutions::text AS resolutions, author, reason, created_at
      FROM silver_aa_internal.raw_tour_fact_draft
     WHERE tour_id = $1::uuid AND status = 'draft'
"""
_FD_INSERT_SQL = """
    INSERT INTO silver_aa_internal.raw_tour_fact_draft (tour_id, staging_id, fields, before, after, resolutions,
                                                        author, reason)
    VALUES ($1::uuid, $2::uuid, $3::text[], $4::jsonb, $5::jsonb, $6::jsonb, $7, $8)
    RETURNING id
"""
_FD_DECIDE_SQL = """
    UPDATE silver_aa_internal.raw_tour_fact_draft
       SET status = $2, decided_by = $3, decided_at = now(), revision_num = $4
     WHERE id = $1 AND status = 'draft'
"""


def _fd_json(text) -> dict:
    return json.loads(text) if isinstance(text, str) else dict(text or {})


def _fd_value(value):
    """A raw tour value as the API shows it (asyncpg hands jsonb back as JSON text)."""
    if isinstance(value, str) and value[:1] in "[{":
        try:
            return json.loads(value)
        except ValueError:
            return value
    return value


async def open_fact_draft(conn, tour_id: str, *, lock: bool = False):
    """The open draft row of the tour, or None; 503 before CIS 457."""
    try:
        return await conn.fetchrow(_FD_OPEN_SQL + (" FOR UPDATE" if lock else ""), tour_id)
    except asyncpg.exceptions.UndefinedTableError:
        raise HTTPException(status_code=503, detail=FACT_DRAFT_NOT_READY)


async def create_fact_draft(conn, *, tour_id: str, staging_id: str, before: dict, after: dict, resolutions: dict,
                            author: str, reason: str) -> int:
    """Hold a merge's changes as the tour's open draft (in the caller's transaction). 409 ``fact_draft_open`` when the
    tour already has one: publish or discard it first."""
    if await open_fact_draft(conn, tour_id) is not None:
        raise _open_draft_conflict()
    try:
        async with conn.transaction():
            return await conn.fetchval(_FD_INSERT_SQL, tour_id, staging_id, sorted(after),
                                       json.dumps(before, default=str), json.dumps(after, default=str),
                                       json.dumps(resolutions), author[:64], reason)
    except asyncpg.exceptions.UniqueViolationError:
        raise _open_draft_conflict()


async def refuse_hand_made(conn, tour_id: str, action: str) -> None:
    """409 ``fact_draft_hand_made`` when the tour's key has a hand-made version (``action``: publish | merge, the
    message's advice). Per key, not per row: a key whose live version came from a sheet but which holds a hand-made
    version is refused too (services/tour_lifecycle/hand_made.py)."""
    if await key_is_hand_made(conn, tour_id):
        raise HTTPException(status_code=409, headers={"X-Error-Code": FACT_DRAFT_HAND_MADE},
                            detail={"code": FACT_DRAFT_HAND_MADE, "message": _HAND_MADE_MESSAGES[action]})


def _open_draft_conflict() -> HTTPException:
    return HTTPException(status_code=409, headers={"X-Error-Code": "fact_draft_open"},
                         detail={"code": "fact_draft_open",
                                 "message": "This tour already has a sheet draft waiting: publish or discard it in the "
                                            "tour drawer first"})


def _fd_out(d, current: dict) -> dict:
    before, after = _fd_json(d["before"]), _fd_json(d["after"])
    stale = em.stale_fields(current, before)
    return {"id": d["id"], "staging_id": d["staging_id"], "author": d["author"], "reason": d["reason"],
            "created_at": d["created_at"].isoformat() if d["created_at"] else None,
            "resolutions": _fd_json(d["resolutions"]), "stale": stale,
            "fields": [{"field": f, "before": before.get(f), "after": after.get(f), "current": current.get(f),
                        "stale": f in stale} for f in em.MERGE_FIELDS if f in after]}


async def _fd_current(conn, tour_id: str, fields, *, lock: bool = False) -> Optional[dict]:
    cols = ", ".join(f for f in em.MERGE_FIELDS if f in set(fields)) or "tour_id"
    row = await conn.fetchrow(f"SELECT {cols} FROM silver_aa_internal.raw_tours WHERE tour_id = $1::uuid"
                              + (" FOR UPDATE" if lock else ""), tour_id)
    return None if row is None else {k: _fd_value(v) for k, v in dict(row).items()}


@router.get("/tours/{tour_id}/fact-draft")
async def get_fact_draft(tour_id: str, request: Request, x_admin_secret: str = Header(None)):
    verify_admin_secret(x_admin_secret)
    async with request.app.state.pool.acquire() as conn:
        d = await open_fact_draft(conn, tour_id)
        current = await _fd_current(conn, tour_id, list(d["fields"]) if d else [])
        if current is None:
            raise HTTPException(status_code=404, detail=f"Tour {tour_id} not found")
        return {"tour_id": tour_id, "draft": await _fd_draft_out(conn, tour_id, d, current),
                "two_person_publish": await gate.switch_on(conn), "price_editable": may_edit_price(request),
                "hand_made": await key_is_hand_made(conn, tour_id),
                **refusal_fields(await fact_draft_refusal(conn, request, d))}


async def fact_draft_refusal(conn, request: Request, d) -> Optional[str]:
    """AA-1407: the publish gate's refusal code for this caller on the open fact draft ``d`` (the editors its publish
    counts: a sheet draft's author, a workspace draft's editors), or None (no draft, or it would not refuse)."""
    if d is None:
        return None
    wrote = await cw_draft.editors(conn, d) if cw_draft.is_workspace(d) else [d["author"]]
    return await publish_refusal_of(conn, request, editors=wrote)


async def _fd_draft_out(conn, tour_id: str, d, current: dict) -> Optional[dict]:
    """The open draft as the GET shows it: a sheet draft's fields, or a workspace draft's diff (AA-1181 d). AA-1407
    PR 3: with its send mark (``sent_for_approval`` {by, at, current}) and ``send_problem`` (why Send is refused now,
    or None; the required list of a workspace draft is checked by the send itself)."""
    if d is None:
        return None
    if not cw_draft.is_workspace(d):
        out = {**_fd_out(d, current), "kind": "sheet"}
        hand_made = await key_is_hand_made(conn, tour_id)
    else:
        from services.content_workspace import store as cw_store
        out = await cw_draft.describe(conn, await conn.fetchrow(cw_store._TOUR_SQL, tour_id), d)
        hand_made = False
    return {**out, "sent_for_approval": await send_marks.view(conn, send_marks.FACTS, d["id"]),
            "send_problem": send_problem_of(out.get("stale") or [], hand_made)}


def send_problem_of(stale: list, hand_made: bool) -> Optional[dict]:
    """Why the checks of a fact draft do not pass (the send's 409 body), or None."""
    if hand_made:
        return send_marks.checks_refusal(_HAND_MADE_MESSAGES["publish"])
    if stale:
        return send_marks.checks_refusal("The tour changed since this draft was made: discard it and make the change "
                                         "again before you send it", stale)
    return None


async def _fd_send_checks(pool, conn, tour_id: str, d) -> None:
    """AA-1407 PR 3: the checks a fact draft must pass before it is sent (409 ``checks_not_passed``): the publish's
    own checks that do not depend on who publishes (stale fields; a sheet draft on a hand-made key; a workspace
    draft's required list)."""
    from services.content_workspace import policy, store as cw_store
    if cw_draft.is_workspace(d):
        row = await conn.fetchrow(cw_store._TOUR_SQL, tour_id)
        problem = send_problem_of(cw_draft.stale(row, d), False)
        if problem is None:
            target = {**dict(row), **cw_draft._own(d)}
            try:
                await cw_store._refuse_incomplete_live(pool, conn, tour_id, cw_draft.facts_of(d), target["country"],
                                                       target["supplier_id"], await policy.limits())
            except cw_store.WorkspaceError as e:
                problem = send_marks.checks_refusal(e.message, e.extra.get("items"))
    else:
        current = await _fd_current(conn, tour_id, list(d["fields"])) or {}
        problem = send_problem_of(em.stale_fields(current, _fd_json(d["before"])),
                                await key_is_hand_made(conn, tour_id))
    if problem is not None:
        raise HTTPException(status_code=409, headers={"X-Error-Code": send_marks.CHECKS_NOT_PASSED}, detail=problem)


@router.post("/tours/{tour_id}/fact-draft/send")
async def send_fact_draft(tour_id: str, request: Request, x_admin_secret: str = Header(None)):
    """AA-1407 PR 3: send the tour's open fact draft for approval (see the module doc). 404 no draft, 409
    ``checks_not_passed``; a draft already sent and unchanged since answers ``already_sent`` (no second row)."""
    verify_admin_secret(x_admin_secret)
    actor = request_actor(request)
    pool = request.app.state.pool
    async with pool.acquire() as conn:
        async with conn.transaction():
            d = await open_fact_draft(conn, tour_id)
            if d is None:
                raise HTTPException(status_code=404, detail="This tour has no draft of its facts")
            await _fd_send_checks(pool, conn, tour_id, d)
            out = await send_marks.send(conn, kind=send_marks.FACTS, item_id=d["id"], actor=actor, details={
                "tour_id": tour_id, "fields": list(d["fields"]),
                "draft_kind": "workspace" if cw_draft.is_workspace(d) else "sheet"})
        mark = await send_marks.view(conn, send_marks.FACTS, d["id"])
    logger.info("fact_draft_sent_for_approval", tour_id=tour_id, fact_draft_id=d["id"],
                already_sent=out["already_sent"])
    return {"tour_id": tour_id, "fact_draft_id": d["id"], "already_sent": out["already_sent"],
            "sent_for_approval": mark}


@router.post("/tours/{tour_id}/fact-draft/withdraw")
async def withdraw_fact_draft(tour_id: str, request: Request, x_admin_secret: str = Header(None)):
    """AA-1407 PR 3: take the send of the open fact draft back (one audit row). 404 no draft, 409 ``not_sent``."""
    verify_admin_secret(x_admin_secret)
    actor = request_actor(request)
    async with request.app.state.pool.acquire() as conn:
        async with conn.transaction():
            d = await open_fact_draft(conn, tour_id)
            if d is None:
                raise HTTPException(status_code=404, detail="This tour has no draft of its facts")
            if not await send_marks.withdraw(conn, kind=send_marks.FACTS, item_id=d["id"], actor=actor,
                                             details={"tour_id": tour_id}):
                raise HTTPException(status_code=409, headers={"X-Error-Code": send_marks.NOT_SENT}, detail={
                    "code": send_marks.NOT_SENT, "message": "This draft was not sent for approval"})
    return {"tour_id": tour_id, "fact_draft_id": d["id"], "withdrawn": True, "sent_for_approval": None}


async def _publish_workspace(pool, conn, request: Request, tour_id: str, d, expected_version=None) -> dict:
    """AA-1181 d: publish a content workspace facts draft (services/content_workspace/facts_draft.py), its refusals
    as the workspace's HTTP answers."""
    from services.content_workspace import store as cw_store

    async def _gate(c, editors):
        await enforce_publish_gate(c, request, editors=editors)
    try:
        return await cw_draft.publish(pool, conn, tour_id, d, actor=request_actor(request), gate=_gate,
                                      expected_version=expected_version, audit_extra=await _fact_sent_note(conn, d))
    except cw_store.WorkspaceError as e:
        raise HTTPException(status_code=e.status, detail=e.detail(), headers={"X-Error-Code": e.code})


async def _fd_publish_checks(conn, request: Request, tour_id: str, d) -> dict:
    """The gate of a fact draft's publish, in the publish transaction; returns the tour's current values."""
    fields = list(d["fields"])
    await refuse_hand_made(conn, tour_id, "publish")
    await enforce_publish_gate(conn, request, editors=[d["author"]])
    if set(fields) & em.PRICE_FIELDS and not may_edit_price(request):
        raise price_read_only()
    src = await source_state(conn, tour_id)
    if not src.live:
        raise HTTPException(status_code=409, detail=source_not_live_message(src, "publish this sheet draft"),
                            headers={"X-Error-Code": SOURCE_NOT_LIVE})
    current = await _fd_current(conn, tour_id, fields, lock=True)
    stale = em.stale_fields(current or {}, _fd_json(d["before"]))
    if stale:
        raise HTTPException(status_code=409, headers={"X-Error-Code": "fact_draft_stale"}, detail={
            "code": "fact_draft_stale", "fields": stale,
            "message": "The tour changed since this sheet was merged: discard the draft and merge the sheet again"})
    return current or {}


_LOCK_TOUR_SQL = "SELECT 1 AS locked FROM silver_aa_internal.raw_tours WHERE tour_id = $1::uuid FOR UPDATE"
_BUSY = {"code": "fact_draft_busy", "message": "Someone else is changing this tour right now: try again"}


async def _publish_locked(pool, request: Request, tour_id: str, expected_version) -> tuple:
    """(the publish result, the draft) in one transaction: the tour row is locked before the draft (one lock order)."""
    async with pool.acquire() as conn:
        async with conn.transaction():
            await conn.fetchval(_LOCK_TOUR_SQL, tour_id)
            d = await open_fact_draft(conn, tour_id, lock=True)
            if d is None:
                raise HTTPException(status_code=404, detail="This tour has no draft of its facts")
            if cw_draft.is_workspace(d):
                return await _publish_workspace(pool, conn, request, tour_id, d, expected_version), d
            return await _publish_sheet(pool, conn, request, tour_id, d), d


@router.post("/tours/{tour_id}/fact-draft/publish")
async def publish_fact_draft(tour_id: str, request: Request, x_admin_secret: str = Header(None),
                             expected_version: Optional[str] = None):
    """Write the open draft into the tour through the gate (see the module doc). ``expected_version``: the version of
    a content workspace draft the reviewer saw (required for such a draft; a sheet draft does not change)."""
    from api.routers.admin_pipeline.tour_detail import _source_fanout_raw
    verify_admin_secret(x_admin_secret)
    pool = request.app.state.pool
    try:
        out, d = await _publish_locked(pool, request, tour_id, expected_version)
    except asyncpg.exceptions.DeadlockDetectedError:
        raise HTTPException(status_code=409, detail=_BUSY, headers={"X-Error-Code": _BUSY["code"]})
    changed_at, fanout = out.pop("changed_at"), out.pop("fanout")
    await _source_fanout_raw(pool, tour_id, changed_at, fanout)
    logger.info("fact_draft_published", tour_id=tour_id, fact_draft_id=d["id"], fields=out["updated"])
    return out


async def _publish_sheet(pool, conn, request: Request, tour_id: str, d) -> dict:
    """Publish a sheet draft (an Excel re-import merge) in the caller's transaction."""
    from api.routers.admin_pipeline.tour_detail import record_raw_revision
    actor = request_actor(request)
    current = await _fd_publish_checks(conn, request, tour_id, d)
    sent = await _fact_sent_note(conn, d)   # read while the draft is still open (the decide below ends it)
    after, before = _fd_json(d["after"]), _fd_json(d["before"])
    fields = [f for f in em.MERGE_FIELDS if f in after]
    cols = ", ".join(f"{f} = ${i + 1}::jsonb" if f in em.JSONB_FIELDS else f"{f} = ${i + 1}"
                     for i, f in enumerate(fields))
    changed_at = await conn.fetchval(
        f"UPDATE silver_aa_internal.raw_tours SET {cols} WHERE tour_id = ${len(fields) + 1}::uuid "
        "RETURNING now() AS changed_at", *[em.db_value(f, after[f]) for f in fields], tour_id)
    # the history row names the person who chose the values (the merge's author); the audit row the publisher
    revision = await record_raw_revision(conn, tour_id, source="excel_merge", before=before, after=after,
                                         actor=d["author"], reason=d["reason"],
                                         resolutions=_fd_json(d["resolutions"]))
    await conn.execute(_FD_DECIDE_SQL, d["id"], "published", actor[:64], revision)
    await write_audit_log(conn, tenant_id=None, actor=actor, action="raw_tour.sheet_draft_published",
                          resource_type=FACT_DRAFT_RESOURCE, resource_id=tour_id, details={
                              "fact_draft_id": d["id"], "fields": fields, "author": d["author"],
                              "reason": d["reason"], "before": {f: current.get(f) for f in fields},
                              "after": after, "revision_num": revision, **sent})
    return {"published": True, "tour_id": tour_id, "fact_draft_id": d["id"], "updated": fields,
            "revision_num": revision, "changed_at": changed_at, "fanout": fields}


async def _fact_sent_note(conn, d) -> dict:
    """AA-1407 PR 3: the publish audit's ``sent_for_approval`` (``matches_sent`` false = a draft changed since it
    was sent), or nothing when it was never sent. Call it before the publish ends the draft: the stamp is read from
    the open draft only, so after the decide every note would say ``matches_sent`` false."""
    note = await send_marks.publish_note(conn, send_marks.FACTS, d["id"])
    return {"sent_for_approval": note} if note else {}


@router.delete("/tours/{tour_id}/fact-draft")
async def discard_fact_draft(tour_id: str, request: Request, x_admin_secret: str = Header(None)):
    verify_admin_secret(x_admin_secret)
    actor = request_actor(request)
    async with request.app.state.pool.acquire() as conn:
        async with conn.transaction():
            d = await open_fact_draft(conn, tour_id, lock=True)
            if d is None:
                raise HTTPException(status_code=404, detail="This tour has no sheet draft")
            if cw_draft.is_workspace(d):          # AA-1181 d: a content workspace facts draft
                await cw_draft.discard(conn, tour_id, d, actor=actor)
                return {"tour_id": tour_id, "discarded": d["id"]}
            await conn.execute(_FD_DECIDE_SQL, d["id"], "discarded", actor[:64], None)
            await write_audit_log(conn, tenant_id=None, actor=actor, action="raw_tour.sheet_draft_discarded",
                                  resource_type=FACT_DRAFT_RESOURCE, resource_id=tour_id,
                                  details={"fact_draft_id": d["id"], "fields": list(d["fields"])})
    return {"tour_id": tour_id, "discarded": d["id"]}
