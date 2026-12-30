# api/routers/admin_pipeline/uploads.py — S0 upload routes: upload URL, ingest, staging decisions, raw tour
# lifecycle, upload history.
# Moved verbatim out of the single admin_pipeline.py module (AA-1097); see __init__.py.

import asyncio
import json
import os
from uuid import UUID
import asyncpg
import boto3 as _boto3
from fastapi import Header, HTTPException, Request
from pydantic import BaseModel
from typing import Optional
from api.routers.admin import verify_admin_secret
from shared.aws_client.bronze import bronze_bucket
from shared.tour_liveness import SOURCE_NOT_LIVE, source_not_live_message, source_state

from api.routers.admin_pipeline._publish import hold_for_approval_of, refuse_live_change, refuse_replacing
from api.routers.admin_pipeline._shared import IngestS3Request, UploadUrlRequest, UploadUrlResponse, logger, router
from api.services import content_publish_gate as _held_gate
from services.content_generation import tour_draft as td
from services.ingestion import upload_limits


# ── GET /admin/upload-limits (AA-1307) ────────────────────────────────────────

@router.get("/upload-limits")
async def get_upload_limits(x_admin_secret: str = Header(None)):
    """The limits of Import tours in force (Platform › Settings): the page shows these numbers and no others."""
    verify_admin_secret(x_admin_secret)
    return upload_limits.limits()


# ── POST /admin/upload-url ────────────────────────────────────────────────────

@router.post("/upload-url", response_model=UploadUrlResponse)
async def get_upload_url(body: UploadUrlRequest, x_admin_secret: str = Header(None)):
    verify_admin_secret(x_admin_secret)
    if body.size_bytes is not None:
        _refuse_over_limit(upload_limits.check_size, body.size_bytes)
    import uuid as _uuid
    import re as _re
    tenant_id = "00000000-0000-0000-0000-000000000001"
    bucket    = bronze_bucket()
    safe_filename = _re.sub(r'[^a-zA-Z0-9._-]', '_', body.filename)
    s3_key    = f"raw-inbox/{tenant_id}/{_uuid.uuid4()}_{safe_filename}"
    s3 = _boto3.client("s3", region_name=os.environ.get("AWS_REGION", "us-west-1"))
    upload_url = s3.generate_presigned_url(
        "put_object",
        Params={"Bucket": bucket, "Key": s3_key, "ContentType": body.content_type,
                "Metadata": {"seo-mode": body.seo_mode}},
        ExpiresIn=300,
    )
    return UploadUrlResponse(upload_url=upload_url, s3_key=s3_key, bucket=bucket)


# ── POST /admin/ingest-s3 ─────────────────────────────────────────────────────

def _refuse_over_limit(check, *args):
    """AA-1307: a file above the size limit is a 413, a number of tours above the limit a 422; both name the limit."""
    try:
        return check(*args)
    except upload_limits.FileTooLarge as e:
        raise HTTPException(status_code=413, detail=str(e))
    except upload_limits.TooManyTours as e:
        raise HTTPException(status_code=422, detail=str(e))


def _unprocessable_on_value_error(parse):
    """AA-1415: the parser's refusals (an unknown tab name, an exported/reviewed file) are a 422, not a 500."""
    try:
        return parse()
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))


def _match_pairs(req: IngestS3Request) -> list[dict]:
    return [m.model_dump() for m in req.matches or []]


async def _commit_upload(process_file, bucket: str, req: IngestS3Request) -> dict:
    """The Commit of an upload with the preview's tab choice; the parser's refusals are a 422 (AA-1415)."""
    try:
        return await process_file(bucket, req.s3_key, seo_mode=req.seo_mode, tabs=req.tabs, matches=_match_pairs(req))
    except upload_limits.FileTooLarge as e:   # AA-1307: the object changed after the route checked it
        raise HTTPException(status_code=413, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))


@router.post("/ingest-s3")
async def ingest_s3(
    req: IngestS3Request,
    request: Request,
    x_admin_secret: str = Header(None),
):
    verify_admin_secret(x_admin_secret)

    _bucket = req.bucket or bronze_bucket()
    # AA-1307: the limits hold for the preview and the save, before the file is read.
    _refuse_over_limit(upload_limits.tours_to_check, req.max_tours)
    s3_client = _boto3.client("s3", region_name=os.environ.get("AWS_REGION", "us-west-1"))
    _refuse_over_limit(upload_limits.check_stored_size, s3_client, _bucket, req.s3_key)

    # ── dry_run=True: parse-only preview, no DB write ─────────────────────────
    if req.dry_run:
        import tempfile as _tempfile
        import hashlib as _hashlib
        from services.ingestion.excel_parser import ExcelParser as _ExcelParser

        with _tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as tmp:
            s3_client.download_fileobj(_bucket, req.s3_key, tmp)
            tmp_path = tmp.name

        with open(tmp_path, "rb") as fh:
            file_bytes = fh.read()
        file_hash = _hashlib.sha256(file_bytes).hexdigest()

        import re as _re

        def _clean_filename(path: str) -> str:
            """Strip UUID prefix and path prefix from s3 key or filename."""
            basename = path.split("/")[-1]
            return _re.sub(r'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}_', '', basename)

        pool = request.app.state.pool
        async with pool.acquire() as conn:
            parser = _ExcelParser(tmp_path, source_file=req.s3_key, tabs=req.tabs)
            records = _unprocessable_on_value_error(parser.parse)

            from services.ingestion.excel_parser import preview_tabs as _preview_tabs
            from services.ingestion import import_key as _ik
            # AA-1488: the check of Commit (the same file and tabs, whatever its name); the tabs are answered too, so
            # the person can choose the others.
            before = await _ik.imported_before(conn, _ik.import_key(file_hash, parser.tabs))
            if before:
                return {"status": "blocked", "reason": "duplicate_file_hash", "dry_run": True,
                        "message": _ik.imported_message(before, parser.tabs), **_preview_tabs(parser.tabs)}

            # AA-1415: one function decides the outcome of every row, in the order of Commit (AA-490, AA-604, AA-1187).
            from services.ingestion.upload_preview import preview_rows as _preview_rows
            _tenant = "00000000-0000-0000-0000-000000000001"

            # AA-690 — Jev ingest gates (same function the Commit path uses). Asked only for rows
            # with a long enough itinerary (AA-1490); in shadow mode they only add notes, nothing is dropped.
            from services.ingestion.jev_gates import assess_rows as _jev_assess
            # AA-1488: every row Commit writes is checked (a file above the limit is refused by Commit).
            from services.ingestion import match_list as _match_list
            try:
                listed = await _match_list.load(conn, "00000000-0000-0000-0000-000000000001", _match_pairs(req))
            except ValueError as e:      # AA-1491: a wrong line, or a tour id CIS does not have
                raise HTTPException(status_code=422, detail=str(e))
            candidates = records[:upload_limits.limits()["max_tours"]]
            from services.ingestion.row_checks import itinerary_problem as _itinerary_problem
            jev_idx = [i for i, r in enumerate(candidates) if _itinerary_problem(r) is None]
            jev_list = await _jev_assess([candidates[i] for i in jev_idx], pool, _clean_filename(req.s3_key))
            # AA-690 A0-2 — the same near-duplicate rule the Commit path applies.
            from services.ingestion.near_duplicate import Checker as _NearDupChecker
            rows = await _preview_rows(conn, _tenant, candidates, dict(zip(jev_idx, jev_list)),
                                       _NearDupChecker(conn, _tenant), listed)

            sources = await conn.fetch("""
                SELECT filename, s3_path, row_count, parsed_at, parse_errors, file_hash
                FROM silver_aa_internal.raw_sources
                WHERE tenant_id = $1::uuid
                ORDER BY parsed_at DESC LIMIT 20
            """, UUID("00000000-0000-0000-0000-000000000001"))

            return {
                "status":         "parsed",
                "dry_run":        True,
                "batch_id":       None,
                # AA-1307: the tours in the chosen tabs and how many of them this preview checked (all, up to the limit)
                "tours_found":    len(records),
                "tours_checked":  len(candidates),
                # ready (written), review (held in Duplicate Review), blocked (skipped), warnings (written, empty field)
                **rows.as_dict(),
                "match_list_unused": _match_list.unused(listed, records),     # AA-1491: SKUs no row of these tabs has
                "upload_history": [dict(s) for s in sources],
                # AA-1415: every tab of the workbook, its kind and what the import leaves out (never silently).
                **_preview_tabs(parser.tabs),
            }

    # ── dry_run=False: insert raw_sources + raw_tours, no pipeline trigger ────
    from services.ingestion.handler import process_file
    result = await _commit_upload(process_file, _bucket, req)
    if result.get("status") == "skipped_duplicate":
        return {"status": "duplicate", "batch_id": None, "tour_count": 0}

    batch_id     = result.get("source_id")
    tours_staged = result.get("tours_staged", 0)
    staged_ids   = result.get("staged_ids", [])

    pool = request.app.state.pool
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT tour_id FROM silver_aa_internal.raw_tours WHERE batch_id = $1::uuid",
            batch_id,
        )

    return {
        "status":        "done",
        "batch_id":      str(batch_id),
        "tour_count":    len(rows),
        "tours_written": len(rows),
        "tours_staged":  tours_staged,
        "staged_ids":    staged_ids,
        "rows_parsed":   result.get("rows_parsed"),     # AA-1307: the counts of the file's result card
        "rows_dropped":  result.get("rows_dropped"),    # skipped and failed together; failed = the insert was refused
        "rows_failed":   result.get("rows_failed"),
        "skipped_rows":  result.get("skipped") or [],        # AA-1488: every row not saved, with its reason
        "check_rows":    result.get("checks") or [],         # AA-1490: rows with a finding (check_tours)
        "sku_refused":   result.get("sku_refused") or [],    # AA-1427: rows saved without their SKU
    }


# ── GET /admin/upload-staging — the imports with rows still waiting (AA-1488) ─

@router.get("/upload-staging")
async def list_waiting_staging(request: Request, x_admin_secret: str = Header(None)):
    """The imports whose Duplicate Review is not finished, newest first: a row nobody decided stays here until a person
    decides it, so the page can open it again after it was closed."""
    verify_admin_secret(x_admin_secret)
    async with request.app.state.pool.acquire() as conn:
        rows = await conn.fetch("""
            SELECT us.batch_id::text AS batch_id, count(*)::int AS waiting, min(us.created_at) AS created_at,
                   max(rs.filename) AS filename
            FROM silver_aa_internal.upload_staging us
            LEFT JOIN silver_aa_internal.raw_sources rs ON rs.batch_id = us.batch_id
            WHERE us.decision = 'pending'
            GROUP BY us.batch_id
            ORDER BY min(us.created_at) DESC
        """)
    return {"imports": [{"batch_id": r["batch_id"], "waiting": r["waiting"], "filename": r["filename"],
                         "created_at": r["created_at"].isoformat() if r["created_at"] else None} for r in rows],
            "total": sum(r["waiting"] for r in rows)}


# ── GET /admin/upload-staging/{batch_id} — list staged duplicates ────────────
# NOTE: these routes use /upload-staging/ and /raw-tours/ prefixes (not /tours/)
# so there is no FastAPI greedy-matching conflict with /tours/{tour_id}/...

class DecideRequest(BaseModel):
    decision: str  # bypass | replace | update | keep_both | restore | create_new | merge (AA-1146 T1)
    # merge only: {field: "incoming" | "current"} for every hand-edited field that differs, and why (3..500 characters)
    resolutions: Optional[dict] = None
    reason: Optional[str] = None


def _merge_cols() -> str:
    from services.ingestion import excel_merge as em
    return ", ".join(em.MERGE_FIELDS)


async def _merge_inputs(conn, staging_id: str) -> tuple:
    """(staging row, matched raw tour row, hand-edited fields, plan) of a staged re-import. 404 / 409 when it cannot
    merge: no pending row, no matched tour, the matched tour is not live (deleted: Restore or Create new) or its key
    has a hand-made version (409 ``fact_draft_hand_made``, AA-1181: Bypass or Create new; per key, as the list's
    ``matched_hand_made``)."""
    from api.routers.admin_pipeline.fact_drafts import refuse_hand_made
    from services.ingestion import excel_merge as em
    staging = await conn.fetchrow("""
        SELECT id::text AS id, parsed_payload, matched_tour_id::text AS matched_tour_id
          FROM silver_aa_internal.upload_staging WHERE id = $1::uuid AND decision = 'pending'
    """, staging_id)
    if staging is None:
        raise HTTPException(status_code=404, detail="Staging row not found or already decided")
    if not staging["matched_tour_id"]:
        raise HTTPException(status_code=409, detail="This row matches no existing tour: nothing to merge into")
    tour_id = staging["matched_tour_id"]
    src = await source_state(conn, tour_id)
    if not src.live:
        raise HTTPException(status_code=409, detail=source_not_live_message(src, "merge this sheet into it"),
                            headers={"X-Error-Code": SOURCE_NOT_LIVE})
    await refuse_hand_made(conn, tour_id, "merge")     # AA-1181: a supplier sheet never merges into a hand-made key
    current = await conn.fetchrow(
        f"SELECT tour_id::text AS tour_id, {_merge_cols()} FROM silver_aa_internal.raw_tours "
        "WHERE tour_id = $1::uuid FOR UPDATE", tour_id)
    try:
        revisions = await conn.fetch(
            "SELECT revision_num, source, fields, resolutions::text AS resolutions "
            "FROM silver_aa_internal.raw_tour_revision WHERE tour_id = $1::uuid", tour_id)
    except asyncpg.exceptions.UndefinedTableError:
        raise HTTPException(status_code=503, detail={
            "code": "versions_not_ready",
            "message": "The merge is not available yet: the database update (CIS 457) is not applied"})
    payload = staging["parsed_payload"]
    incoming = json.loads(payload) if isinstance(payload, str) else dict(payload or {})
    if incoming.get("country"):
        from shared import countries
        c = countries.resolve(incoming["country"] if isinstance(incoming["country"], str) else None)
        if c is None:
            incoming.pop("country")          # an unknown country never overwrites a valid one
        else:
            incoming["country"] = c.name
    owned = em.hand_edited_fields([dict(r) for r in revisions])
    # AA-1187: a row matched on Name + country may name another Provider (a typo, another spelling, or another
    # operator); the merge never changes the tour's Provider unless the person takes the sheet's value.
    # AA-1488: nor its name, when the row matched on its itinerary.
    from services.ingestion.tour_match import same_name, same_provider
    ask = tuple(f for f, same in (
        ("provider", same_provider(incoming.get("provider"), current["provider"])),
        ("src_name", same_name(incoming.get("src_name"), current.get("src_name")))) if not same)
    return staging, dict(current), owned, em.plan(dict(current), incoming, owned, ask=ask)


@router.get("/upload-staging/{staging_id}/merge-preview")
async def merge_preview(staging_id: str, request: Request, x_admin_secret: str = Header(None)):
    """AA-1146 T1: what a merge of this staged re-import into its tour would do, field by field: ``auto`` (nobody
    edited it by hand: the sheet's value is taken), ``conflicts`` (a person edited it: choose incoming or current),
    ``unchanged``. ``read_only``: fields the caller may not change (D5: the price text without reference_price.write);
    ``open_draft``: the tour already has a sheet draft waiting (a merge is refused until it is published or discarded).
    Nothing is written."""
    from services.ingestion import excel_merge as em
    from api.routers.admin_pipeline._publish import may_edit_price
    from api.routers.admin_pipeline.fact_drafts import open_fact_draft
    verify_admin_secret(x_admin_secret)
    async with request.app.state.pool.acquire() as conn:
        async with conn.transaction():
            staging, current, owned, merge_plan = await _merge_inputs(conn, staging_id)
            open_draft = await open_fact_draft(conn, current["tour_id"])
    return {"staging_id": staging_id, "tour_id": current["tour_id"], **merge_plan,
            "hand_edited": sorted(owned), "read_only": [] if may_edit_price(request) else sorted(em.PRICE_FIELDS),
            "open_draft": open_draft["id"] if open_draft else None}


def _merge_changes(request: Request, merge_plan: dict, resolutions_in) -> tuple:
    """(changes, resolutions, withheld) of a merge: the person's choices applied, then D5: without reference_price.write
    choosing the sheet's price is refused (403 price_read_only) and an untouched price change is held back (the tour
    keeps its price; the result names the sheet's value for the pricing team)."""
    from services.ingestion import excel_merge as em
    from api.routers.admin_pipeline._publish import may_edit_price, price_read_only
    try:
        changes, resolutions = em.resolve(merge_plan, resolutions_in)
    except ValueError as e:
        raise HTTPException(status_code=422, detail={"code": "merge_unresolved", "message": str(e),
                                                     "conflicts": merge_plan["conflicts"]})
    if may_edit_price(request):
        return changes, resolutions, {}
    if any(resolutions.get(f) == em.INCOMING for f in em.PRICE_FIELDS):
        raise price_read_only()
    changes, withheld = em.withhold(changes, em.PRICE_FIELDS)
    return changes, resolutions, withheld


async def _decide_merge(request: Request, staging_id: str, body: "DecideRequest", actor: str) -> dict:
    """AA-1146 T1: merge a staged re-import into its tour (same tour id), the hand edits winning unless the person
    takes the sheet's value. The result is a DRAFT of the tour's facts (silver_aa_internal.raw_tour_fact_draft): the
    tour is not touched; it changes only when a person publishes the draft through the gate (POST
    /admin/tours/{id}/fact-draft/publish, fact_drafts.py). One audit row, the staging row removed, in one
    transaction."""
    from services.ingestion import excel_merge as em
    from api.routers.admin_pipeline.fact_drafts import create_fact_draft
    from api.routers.admin_pipeline.tour_detail import _raw_json
    from services.acp_shared.audit_log import write_audit_log
    reason = td.clean_reason(body.reason)
    if reason is None:
        raise HTTPException(status_code=422, detail=f"Say why you merge this sheet ({td.reason_range()})")
    async with request.app.state.pool.acquire() as conn:
        async with conn.transaction():
            staging, current, owned, merge_plan = await _merge_inputs(conn, staging_id)
            changes, resolutions, withheld = _merge_changes(request, merge_plan, body.resolutions)
            tour_id = current["tour_id"]
            before = {f: _raw_json(current[f]) for f in changes}
            draft_id = None
            if changes:
                draft_id = await create_fact_draft(conn, tour_id=tour_id, staging_id=staging_id, before=before,
                                                   after=changes, resolutions=resolutions, author=actor, reason=reason)
            await write_audit_log(conn, tenant_id=None, actor=actor, action="raw_tour.excel_merge_drafted",
                                  resource_type="raw_tour", resource_id=tour_id, details={
                                      "staging_id": staging_id, "fields": sorted(changes), "reason": reason,
                                      "resolutions": resolutions, "auto": [a["field"] for a in merge_plan["auto"]],
                                      "withheld": withheld, "before": before, "after": changes,
                                      "fact_draft_id": draft_id})
            await conn.execute("DELETE FROM silver_aa_internal.upload_staging WHERE id = $1::uuid", staging_id)
    kept = sorted(f for f, c in resolutions.items() if c == em.CURRENT)
    logger.info("staging_merged_as_draft", staging_id=staging_id, tour_id=tour_id, fields=sorted(changes), kept=kept,
                withheld=sorted(withheld), fact_draft_id=draft_id)
    return {"staging_id": staging_id, "decision": "merge", "committed": True, "tour_id": tour_id,
            "fact_draft_id": draft_id, "pending": sorted(changes), "kept": kept, "withheld": withheld,
            "published": False}


# Q6 (ADR 0015): the deleted state of the matched key, per staging row. A key is deleted when none of its versions is
# live and one was trashed; replace / update / keep_both are refused then (no silent revival), restore / create_new
# are offered instead.
_STAGING_KEY_DELETED_SQL = """
    LEFT JOIN LATERAL (
        SELECT bool_or(k.source_status = 'active' AND k.deleted_at IS NULL) AS has_live,
               max(k.deleted_at) FILTER (WHERE k.source_status = 'trashed' OR k.deleted_at IS NOT NULL)
                   AS deleted_at
          FROM silver_aa_internal.raw_tours k
         WHERE COALESCE(k.source_group_id, k.tour_id) = COALESCE(us.matched_source_group_id, us.matched_tour_id)
    ) kd ON true
"""
# AA-1181: the matched key has a version made by hand in the content workspace (raw_tours.entry_origin 'manual', CIS
# 478; read through to_jsonb, so false before it): a supplier sheet never merges into, replaces or joins it, so the UI
# offers Bypass and Create a new tour only (services/tour_lifecycle supersede refuses the rest, 409 source_hand_made).
_STAGING_KEY_HAND_MADE_SQL = """
    LEFT JOIN LATERAL (
        SELECT bool_or(to_jsonb(h) ->> 'entry_origin' = 'manual') AS hand_made
          FROM silver_aa_internal.raw_tours h
         WHERE COALESCE(h.source_group_id, h.tour_id) = COALESCE(us.matched_source_group_id, us.matched_tour_id)
    ) hm ON true
"""

# AA-1401: was some version of the matched key ever published (a gold_aa_internal.published_tours row, the
# tour_lifecycle key_was_published test), and does one hold a pending Review Queue row waiting for an approver ($2 =
# list(content_publish_gate.HELD_SUMMARIES), the _publish._KEY_HELD_ROWS_SQL test; AA-1468 adds the pilot and sample
# holds)? Either one makes Replace an approver's step for a role that sends tour content for approval
# (_publish.refuse_replacing).
_STAGING_KEY_APPROVER_SQL = f"""
    LEFT JOIN LATERAL (
        SELECT EXISTS (SELECT 1 FROM silver_aa_internal.raw_tours k
                         JOIN gold_aa_internal.published_tours pt ON pt.tour_id = k.tour_id
                        WHERE COALESCE(k.source_group_id, k.tour_id)
                              = COALESCE(us.matched_source_group_id, us.matched_tour_id)) AS published,
               EXISTS (SELECT 1 FROM silver_aa_internal.review_queue rq
                         JOIN silver_aa_internal.raw_tours k ON k.tour_id = rq.tour_id
                        WHERE COALESCE(k.source_group_id, k.tour_id)
                              = COALESCE(us.matched_source_group_id, us.matched_tour_id)
                          AND rq.review_status = 'pending'
                          AND {_held_gate.HELD_ROW_MATCH.format(col="rq.failure_summary", arr="$2")}) AS held
    ) kp ON true
"""


def _compare_itineraries(incoming: dict, existing) -> dict:
    """AA-1491: what a person needs to tell the same tour from another one. `likeness`: the share of common itinerary
    words (null without two itineraries to compare); `is_copy`: the shorter itinerary stands in the longer one;
    `low_likeness`: neither, so the row may be another tour (the UI offers Create a new tour); `much_shorter`: Replace
    would lose text; the words of both itineraries. The thresholds are settings (services/ingestion/policy.py)."""
    from services.ingestion import near_duplicate, policy
    from services.ingestion.row_checks import itinerary_words
    old = {"src_itineraries": existing["src_itineraries"]}
    limits = policy.near_duplicate_limits()
    words, old_words = itinerary_words(incoming), itinerary_words(old)
    like = near_duplicate.likeness({"src_itineraries": incoming.get("src_itineraries")}, old, limits)
    return {"likeness": like.words if words and old_words else None, "is_copy": bool(like.contained),
            "low_likeness": bool(existing["matched_tour_id"]) and like.words < limits.low and not like.contained,
            "much_shorter": words < policy.much_shorter_share() * old_words,
            "incoming_words": words, "existing_words": old_words}


@router.get("/upload-staging/{batch_id}")
async def list_upload_staging(
    batch_id: str,
    request: Request,
    x_admin_secret: str = Header(None),
):
    """Return staging rows + existing tour fields for side-by-side comparison. AA-986 L2 (Q6): `existing` carries the
    matched row's source_status / deleted_at, and `matched_deleted` / `matched_deleted_at` say the matched tour was
    deleted at S0/A0 (the UI then offers Restore or Create a new tour). AA-1181: `matched_hand_made` says the matched
    tour was made by hand in the content workspace (the UI then offers Bypass or Create a new tour). AA-1187:
    `matched_other_provider` says the row names another Provider than the matched tour (it matched on Name + country):
    the UI then also offers Create a new tour (another operator's tour of the same name). AA-1401: `matched_published`
    says some version of the matched tour was published; `replace_needs_approver` says the caller's Replace / Update
    would be refused (a role that sends tour content for approval, on a published key or one holding a review that
    waits for an approver): the UI then leaves Replace out and explains Merge / Keep both. A display hint only: the
    decide route refuses on its own (_publish.refuse_replacing). AA-1488: `matched_other_name` says the row matched on
    its itinerary and has another name than the tour; `twice_in_file` says another row of the same file is the same
    tour, the preview's mark, stored with the row by Commit (the UI offers Create a new tour for both, and says the last
    Replace wins). AA-1491: ``_compare_itineraries`` adds how alike the two itineraries are; `existing.on_sale` says the
    matched tour is live in the catalogue now. `staff_note`: what a person has to check on the row (staff_notes.py)."""
    from services.ingestion.tour_match import same_name, same_provider
    verify_admin_secret(x_admin_secret)
    needs_approver = hold_for_approval_of(request)
    pool = request.app.state.pool
    async with pool.acquire() as conn:
        rows = await conn.fetch(f"""
            SELECT
                us.id::text         AS staging_id,
                us.parsed_payload,
                us.matched_tour_id::text,
                us.matched_source_group_id::text,
                us.decision,
                us.created_at,
                rt.src_name, rt.src_summary, rt.country, rt.price_raw,
                rt.provider, rt.ingest_at, rt.sku, rt.duration, rt.src_itineraries,
                (SELECT tl.state FROM gold_aa_internal.v_tour_liveness tl
                  WHERE tl.source_id = COALESCE(us.matched_source_group_id, us.matched_tour_id)::text) AS sale_state,
                rt.source_status::text AS source_status, rt.deleted_at,
                (kd.deleted_at IS NOT NULL AND NOT COALESCE(kd.has_live, false)) AS matched_deleted,
                kd.deleted_at AS key_deleted_at,
                COALESCE(hm.hand_made, false) AS matched_hand_made,
                COALESCE(kp.published, false) AS matched_published,
                COALESCE(kp.held, false) AS matched_held
            FROM silver_aa_internal.upload_staging us
            LEFT JOIN silver_aa_internal.raw_tours rt
                ON rt.tour_id = us.matched_tour_id
            {_STAGING_KEY_DELETED_SQL}
            {_STAGING_KEY_HAND_MADE_SQL}
            {_STAGING_KEY_APPROVER_SQL}
            WHERE us.batch_id = $1::uuid
              AND us.decision = 'pending'
            ORDER BY us.created_at, us.parsed_payload->>'source_tab',
                     (us.parsed_payload->>'source_row_from')::numeric NULLS LAST, us.id
        """, batch_id, list(_held_gate.HELD_SUMMARIES))

    def _incoming(r) -> dict:
        p = r["parsed_payload"]
        return json.loads(p) if isinstance(p, str) else dict(p or {})

    payloads = [_incoming(r) for r in rows]
    # AA-1491: the texts are compared off the event loop (an import can hold hundreds of long itineraries)
    compared = await asyncio.to_thread(
        lambda: [_compare_itineraries(incoming, r) for incoming, r in zip(payloads, rows)])
    return {
        "batch_id": batch_id,
        "items": [
            {
                "staging_id":              r["staging_id"],
                "matched_tour_id":         r["matched_tour_id"],
                "matched_source_group_id": r["matched_source_group_id"],
                "decision":                r["decision"],
                "created_at":              r["created_at"].isoformat() if r["created_at"] else None,
                "matched_deleted":         bool(r["matched_deleted"]),
                "matched_deleted_at":      (r["key_deleted_at"].isoformat()
                                            if r["matched_deleted"] and r["key_deleted_at"] else None),
                "matched_hand_made":       bool(r["matched_hand_made"]),
                "matched_published":       bool(r["matched_published"]),
                "replace_needs_approver":  (needs_approver and bool(r["matched_tour_id"])
                                            and bool(r["matched_published"] or r["matched_held"])),
                "matched_other_provider":  (bool(r["matched_tour_id"])
                                            and not same_provider(incoming.get("provider"), r["provider"])),
                "matched_other_name":      (bool(r["matched_tour_id"])
                                            and not same_name(incoming.get("src_name"), r["src_name"])),
                "twice_in_file":           bool(incoming.get("twice_in_file")),
                "staff_note":              incoming.pop("staff_note", None),
                **comparison,
                "incoming": incoming,
                "existing": {
                    "src_name":  r["src_name"],
                    "src_summary": r["src_summary"],
                    "country":   r["country"],
                    "price_raw": r["price_raw"],
                    "provider":  r["provider"],
                    "sku":       r["sku"],
                    "duration":  r["duration"],
                    "src_itineraries": r["src_itineraries"],
                    "on_sale":   r["sale_state"] == "served",
                    "ingest_at": r["ingest_at"].isoformat() if r["ingest_at"] else None,
                    "source_status": r["source_status"],
                    "deleted_at": r["deleted_at"].isoformat() if r["deleted_at"] else None,
                },
            }
            for r, incoming, comparison in zip(rows, payloads, compared)
        ],
        "total": len(rows),
    }


def _lifecycle_http(e) -> HTTPException:
    return HTTPException(status_code=e.status, detail=e.detail, headers={"X-Error-Code": e.code})


@router.post("/upload-staging/{staging_id}/decide")
async def decide_staging(
    staging_id: str,
    body: DecideRequest,
    request: Request,
    x_admin_secret: str = Header(None),
    x_admin_user_id: Optional[str] = Header(None),
):
    """Apply decision for one staged duplicate row.

    bypass     → discard incoming; delete staging row
    replace    → incoming INSERT as active; old active → superseded (its Master switched off); delete staging.
                 AA-1401: on a key that was ever published, a role that sends tour content for approval gets 403
                 approval_required before any write (Merge or Keep both instead; an approver replaces), and on a key
                 never published whose versions hold a review row waiting for an approver, 403 held_for_approval
    update     → same as replace (alias)
    keep_both  → incoming INSERT as superseded; active unchanged; delete staging
                 (replace / update / keep_both / merge on a hand-made match → 409, AA-1181: Bypass or Create new)
    restore    → (matched tour deleted at S0/A0 only) restore the deleted tour, discard incoming (Q6); AA-1393: on a
                 key that was ever published, a role that sends tour content for approval gets 403 approval_required
    create_new → incoming INSERT as a new tour (new key), the matched one untouched (Q6)

    AA-986 L2: every write goes through services/tour_lifecycle; replace / update / keep_both on a deleted tour → 409
    source_deleted (never a silent revival).
    """
    # S241: the header was declared but never checked, so this write was public on the API domain.
    verify_admin_secret(x_admin_secret)
    VALID = {"bypass", "replace", "update", "keep_both", "restore", "create_new", "merge"}
    if body.decision not in VALID:
        raise HTTPException(status_code=400, detail=f"decision must be one of {VALID}")
    if body.decision == "merge":   # AA-1146 T1: field by field into the existing tour, hand edits win
        from api.routers.admin_pipeline._publish import request_actor
        return await _decide_merge(request, staging_id, body, request_actor(request))
    from services.tour_lifecycle import LifecycleError, deleted_key_info, key_of, restore_source, run_after_commit
    from services.tour_lifecycle import supersede as _supersede
    actor = x_admin_user_id[:64] if isinstance(x_admin_user_id, str) and x_admin_user_id else "admin"

    pool = request.app.state.pool
    outcome = None
    async with pool.acquire() as conn:
        staging_row = await conn.fetchrow("""
            SELECT id, batch_id, tenant_id, parsed_payload,
                   matched_tour_id, matched_source_group_id
            FROM silver_aa_internal.upload_staging
            WHERE id = $1::uuid AND decision = 'pending'
        """, staging_id)

        if not staging_row:
            raise HTTPException(status_code=404, detail="Staging row not found or already decided")

        tenant_id = str(staging_row["tenant_id"])
        matched_tour_id = str(staging_row["matched_tour_id"]) if staging_row["matched_tour_id"] else None
        _msg = staging_row["matched_source_group_id"]
        matched_source_group_id = str(_msg) if _msg else None
        payload = (
            json.loads(staging_row["parsed_payload"])
            if isinstance(staging_row["parsed_payload"], str)
            else dict(staging_row["parsed_payload"] or {})
        )

        try:
            async with conn.transaction():
                if body.decision == "bypass":
                    await conn.execute(
                        "DELETE FROM silver_aa_internal.upload_staging WHERE id = $1::uuid",
                        staging_id,
                    )
                    return {"staging_id": staging_id, "decision": "bypass", "committed": False}

                new_tour_id = None
                if body.decision == "restore":
                    info = await deleted_key_info(conn, await key_of(conn, matched_tour_id)) \
                        if matched_tour_id else {"deleted": False}
                    if not info["deleted"]:
                        raise HTTPException(status_code=409, detail="not_deleted: the matched tour is not deleted; "
                                                                    "choose Replace, Keep both or Bypass",
                                            headers={"X-Error-Code": "not_deleted"})
                    await refuse_live_change(request, matched_tour_id, conn)   # AA-1393: published key, approver
                    outcome = await restore_source(conn, info["trashed_tour_id"], actor=actor)
                    restored_tour_id = outcome.tour_id
                else:
                    if body.decision in ("replace", "update") and matched_tour_id:
                        await refuse_replacing(conn, request, matched_tour_id)   # AA-1401: published key, approver
                    outcome = await _supersede(
                        conn, decision=body.decision, tenant_id=tenant_id, batch_id=str(staging_row["batch_id"]),
                        payload=payload, matched_tour_id=matched_tour_id, matched_group_id=matched_source_group_id,
                        actor=actor)
                    new_tour_id = outcome.tour_id
                    restored_tour_id = None

                await conn.execute(
                    "DELETE FROM silver_aa_internal.upload_staging WHERE id = $1::uuid",
                    staging_id,
                )
        except LifecycleError as e:
            raise _lifecycle_http(e)

    await run_after_commit(pool, outcome)
    logger.info("staging_decided", staging_id=staging_id, decision=body.decision,
                new_tour_id=new_tour_id, restored_tour_id=restored_tour_id)
    return {
        "staging_id": staging_id,
        "decision":   body.decision,
        "committed":  True,
        "new_tour_id": new_tour_id,
        "restored_tour_id": restored_tour_id,
        "lifecycle": outcome.summary(),
        # AA-1493: what the new version took over: supplier (carried | not_linked: other company | none), photos, cover
        "carried": (getattr(outcome, "extra", None) or {}).get("carried"),
        # AA-1427: the sheet's SKU was refused (another tour has it): the row named, the SKU the tour kept
        "sku_refused": (getattr(outcome, "extra", None) or {}).get("sku_refused"),
    }


@router.post("/raw-tours/{tour_id}/set-active")
async def set_tour_active(
    tour_id: str,
    request: Request,
    x_admin_secret: str = Header(None),
    x_admin_user_id: Optional[str] = Header(None),
):
    """Make this version the live one of its source group; the others are superseded (their Masters switched off).
    AA-986 L2: through services/tour_lifecycle; a trashed version → 409 source_trashed (restore it instead).
    AA-1393: on a key that was ever published, a role that sends tour content for approval gets 403 approval_required
    (it can switch a Master back on, or the live one off)."""
    verify_admin_secret(x_admin_secret)
    from services.tour_lifecycle import LifecycleError, run_after_commit, set_active
    actor = x_admin_user_id[:64] if isinstance(x_admin_user_id, str) and x_admin_user_id else "admin"
    pool = request.app.state.pool
    try:
        async with pool.acquire() as conn:
            await refuse_live_change(request, tour_id, conn)   # AA-1393: a published key's live version: approver
            outcome = await set_active(conn, tour_id, actor=actor)
    except LifecycleError as e:
        raise _lifecycle_http(e)
    logger.info("tour_set_active", tour_id=tour_id, source_id=outcome.source_id)
    await run_after_commit(pool, outcome)
    # AA-1427: this version's SKU is another tour's (it goes live without one)
    return {"tour_id": outcome.tour_id, "source_status": "active", "lifecycle": outcome.summary(),
            "sku_refused": (getattr(outcome, "extra", None) or {}).get("sku_refused")}


@router.delete("/raw-tours/{tour_id}")
async def soft_delete_raw_tour(
    tour_id: str,
    request: Request,
    x_admin_secret: str = Header(None),
    x_deleted_by: Optional[str] = Header(None),
    x_admin_role: Optional[str] = Header(None),
    x_admin_user_id: Optional[str] = Header(None),
):
    """Soft-delete raw_tours row (source_status='trashed'). AA-986 L2: the same retire as PATCH
    /admin/tours/{id}/trash (services/tour_lifecycle: Master switched off, reviews dismissed, queued tenant jobs
    cancelled, tenants warned). A published tour needs Master Content rights (Q8); before L2 it answered 409."""
    verify_admin_secret(x_admin_secret)
    from api.routers.admin import _require_master_admin_if_published
    from services.tour_lifecycle import LifecycleError, retire_source, run_after_commit
    await _require_master_admin_if_published(request, tour_id, x_admin_role)
    actor = x_admin_user_id[:64] if isinstance(x_admin_user_id, str) and x_admin_user_id else "admin"
    pool = request.app.state.pool
    try:
        async with pool.acquire() as conn:
            outcome = await retire_source(conn, tour_id, actor=actor, deleted_by=x_deleted_by or "admin")
    except LifecycleError as e:
        raise _lifecycle_http(e)
    await run_after_commit(pool, outcome)
    logger.info("tour_soft_deleted", tour_id=tour_id, deleted_by=x_deleted_by)
    return {"tour_id": outcome.tour_id, "source_status": "trashed", "lifecycle": outcome.summary()}


# ── GET /admin/upload-history ─────────────────────────────────────────────────

def _count_parse_errors(parse_errors) -> int:
    if not parse_errors:
        return 0
    if isinstance(parse_errors, list):
        return len(parse_errors)
    if isinstance(parse_errors, dict):
        return sum(len(v) if isinstance(v, list) else 1 for v in parse_errors.values())
    try:
        import json as _j
        parsed = _j.loads(parse_errors)
        return len(parsed) if isinstance(parsed, list) else 0
    except Exception:
        return 0


@router.get("/upload-history")
async def get_upload_history(request: Request, x_admin_secret: str = Header(None)):
    verify_admin_secret(x_admin_secret)
    pool = request.app.state.pool
    async with pool.acquire() as conn:
        # AA-344: LEFT JOIN shared.pipeline_runs on batch_id to surface the real
        # landed/dropped counts (migration 091, AA-343 Part C) alongside row_count (the
        # PARSED count only — the number that misleadingly read "30" while only 16 rows
        # actually landed, AA-343 P1.3). LEFT JOIN (not JOIN): any source ingested before
        # migration 091, or whose batch_id has no matching pipeline_runs row, must still
        # show up in Upload History with rows_landed/rows_dropped simply NULL — degrade
        # gracefully, per the issue's own proposal, not drop the row.
        sources = await conn.fetch("""
            SELECT rs.id::text, rs.filename, rs.file_size_kb, rs.row_count, rs.parsed_at,
                   rs.parse_errors, rs.batch_id::text,
                   pr.ingest_details->>'rows_landed'  AS rows_landed,
                   pr.ingest_details->>'rows_dropped' AS rows_dropped
            FROM silver_aa_internal.raw_sources rs
            LEFT JOIN shared.pipeline_runs pr ON pr.batch_id = rs.batch_id
            WHERE rs.tenant_id = '00000000-0000-0000-0000-000000000001'::uuid
            ORDER BY rs.parsed_at DESC LIMIT 20
        """)
    return {
        "sources": [
            {
                "id":                s["id"],
                "filename":          s["filename"],
                "file_size_kb":      float(s["file_size_kb"]) if s["file_size_kb"] else None,
                "row_count":         s["row_count"],
                "rows_landed":       int(s["rows_landed"]) if s["rows_landed"] is not None else None,
                "rows_dropped":      int(s["rows_dropped"]) if s["rows_dropped"] is not None else None,
                "parsed_at":         str(s["parsed_at"]) if s["parsed_at"] else None,
                "parse_error_count": _count_parse_errors(s["parse_errors"]),
                "batch_id":          s["batch_id"],
            }
            for s in sources
        ],
    }
