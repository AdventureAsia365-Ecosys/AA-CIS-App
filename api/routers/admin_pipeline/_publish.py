# api/routers/admin_pipeline/_publish.py — AA-1146 (S285): who is calling a content write, and the publish gate every
# route that makes a tour version live runs (Review Queue approve, promote, a draft's publish).
from __future__ import annotations

from typing import Any, Iterable, Optional
from uuid import UUID

from fastapi import HTTPException, Request

from api.core.staff_authz import principal_from_role, request_staff_identity
from api.services import content_publish_gate as gate


def request_actor(request: Request) -> str:
    """The audit actor of the caller: admin:<admin_users.id> from the verified identity, else the x-admin-user-id the
    BFF forwards (a well-formed UUID only), else "admin" (a secret session without a person)."""
    identity = request_staff_identity(request)
    admin_id = getattr(identity, "admin_id", None) if identity is not None else None
    if not admin_id:
        raw = (getattr(request, "headers", None) or {}).get("x-admin-user-id")
        try:
            admin_id = str(UUID(raw)) if raw else None
        except (ValueError, AttributeError):
            admin_id = None
    return f"admin:{admin_id}" if admin_id else "admin"


def _principal(request: Request) -> Any:
    return principal_from_role((getattr(request, "headers", None) or {}).get("x-admin-role"),
                               request_staff_identity(request))


def request_perms(request: Request) -> frozenset:
    """The caller's role capabilities (empty for the machine)."""
    return frozenset(_principal(request).perms)


def request_is_custom(request: Request) -> bool:
    """AA-1393: does the caller hold a CIS custom role (``custom_<name>``)? False for the machine and built-in roles."""
    from api.core import staff_roles
    return staff_roles.is_custom_code(_principal(request).role)


def request_is_machine(request: Request) -> bool:
    """AA-1429: is the caller the secret session without a role (scheduled jobs, ops scripts), not a person?"""
    return _principal(request).kind == "machine"


def hold_for_approval_of(request: Request) -> bool:
    """AA-1393 / AA-1429: does this caller send tour content for approval? True for every staff role without
    content.publish, built-in (the Content Team role ``content``) or custom (gate.needs_approval): an S1 run it starts
    goes to the Review Queue, never the S1 auto publish, and its publishes are refused, whatever the two-person
    switch, for a hand-made and a sheet tour alike. False for the machine. Derived from the verified principal, never
    a body."""
    return gate.needs_approval(request_perms(request), machine=request_is_machine(request))


# AA-1393: is this Review Queue row one an S1 run held for approval created (a policy review may prefix its summary)?
# AA-1468: $2 = list(gate.HELD_SUMMARIES): a pilot or sample hold of the cheap publish gate is held the same way.
_HELD_ROW_SQL = f"""
    SELECT {gate.HELD_ROW_MATCH.format(col="failure_summary", arr="$2")} AS held
      FROM silver_aa_internal.review_queue WHERE id = $1::uuid
"""


async def refuse_closing_held(conn: Any, request: Request, review_id: str) -> None:
    """AA-1393: a role that sends tour content for approval never dismisses or supersedes a held Review Queue row (403
    ``held_for_approval``): only an approver closes it, so the version cannot vanish before they see it. She withdraws
    her own submission with a reject (a recorded reason). No read for any other caller."""
    if not hold_for_approval_of(request):
        return
    if await conn.fetchval(_HELD_ROW_SQL, review_id, list(gate.HELD_SUMMARIES)):
        code = gate.HELD_FOR_APPROVAL
        raise HTTPException(status_code=403, detail={"code": code, "message": gate.MESSAGES[code]},
                            headers={"X-Error-Code": code})


LIVE_CHANGE_APPROVAL_MESSAGE = ("Your staff role sends tour content for approval: this tour was published, so an "
                                "administrator or a content lead restores it or changes its live version.")
LIVE_FACTS_APPROVAL_MESSAGE = ("Your staff role sends tour content for approval: this tour was published, so an "
                               "administrator or a content lead changes its source facts.")
LIVE_REPLACE_APPROVAL_MESSAGE = ("Your staff role sends tour content for approval: this tour was published, so an "
                                 "administrator or a content lead replaces it. Choose Merge (your changes wait for "
                                 "approval) or Keep both (the sheet is kept as an extra version).")
HELD_REPLACE_APPROVAL_MESSAGE = ("A version of this tour waits for an administrator or a content lead, so one of them "
                                 "replaces it. Choose Merge (your changes wait for approval) or Keep both (the sheet "
                                 "is kept as an extra version).")


async def refuse_live_change(request: Request, tour_id: Any, conn: Any = None,
                             message: str = LIVE_CHANGE_APPROVAL_MESSAGE) -> None:
    """AA-1393: restoring a trashed tour (PATCH /admin/tours/{id}/restore, the Restore decision of an upload staging
    row) or setting a version active (POST /admin/raw-tours/{id}/set-active) switches a Master back on, or the live
    version's off, when some version of the tour's key was ever published: that is publishing. A role that sends tour
    content for approval (gate.needs_approval) gets 403 ``approval_required`` there, before any write; a key never
    published (S0/A0 only, no Master) stays hers. No read for any other caller: administrators, content leads and the
    built-in roles keep their behaviour (the trash rule of the same key is admin.py _require_master_admin_if_published).
    Second pass: PATCH /admin/tours/{id}/raw and /country write the source facts the live view (catalog._live_tour,
    CIS 516) serves for a published tour, so they refuse the same way (``message`` LIVE_FACTS_APPROVAL_MESSAGE).
    AA-1401: the Replace / Update decision of an upload staging row (POST /admin/upload-staging/{id}/decide) supersedes
    the live version and switches its Master off, so it refuses the same way through :func:`refuse_replacing`.
    ``conn``: read in the caller's connection (inside its transaction); None acquires one from the pool."""
    if not hold_for_approval_of(request):
        return
    from services.tour_lifecycle import key_was_published
    if conn is None:
        async with request.app.state.pool.acquire() as own:
            published = await key_was_published(own, tour_id)
    else:
        published = await key_was_published(conn, tour_id)
    if published:
        code = gate.APPROVAL_REQUIRED
        raise HTTPException(status_code=403, detail={"code": code, "message": message},
                            headers={"X-Error-Code": code})


# AA-1401: does some version of the tour's key hold a pending Review Queue row an S1 run held for approval created
# (the _HELD_ROW_SQL test, over the key; services/tour_lifecycle KEY_EXPR)?
_KEY_HELD_ROWS_SQL = f"""
    SELECT EXISTS (
        SELECT 1 FROM silver_aa_internal.review_queue rq
          JOIN silver_aa_internal.raw_tours rt ON rt.tour_id = rq.tour_id
         WHERE COALESCE(rt.source_group_id, rt.tour_id) = (SELECT COALESCE(k.source_group_id, k.tour_id)
                                                             FROM silver_aa_internal.raw_tours k
                                                            WHERE k.tour_id = $1::uuid)
           AND rq.review_status = 'pending'
           AND {gate.HELD_ROW_MATCH.format(col="rq.failure_summary", arr="$2")}
    ) AS held
"""


async def refuse_replacing(conn: Any, request: Request, tour_id: Any) -> None:
    """AA-1401: the Replace / Update decision of an upload staging row by a role that sends tour content for approval.

    - a key that was ever published: 403 ``approval_required`` (LIVE_REPLACE_APPROVAL_MESSAGE) before any write; the
      replace would switch the live Master off and dismiss the key's pending reviews (a policy review
      included). Merge (a fact draft for an approver) and Keep both (an extra version, nothing live changes) stay hers;
    - a key never published whose versions still hold a pending held row (an S1 submission waiting for an approver,
      ``gate.HELD_SUMMARIES``): 403 ``held_for_approval`` (HELD_REPLACE_APPROVAL_MESSAGE), so the replace never
      dismisses a row only an approver closes (the rule of :func:`refuse_closing_held`, at key level). A policy review
      is not refused here: since AA-1404 the content writer rewords it, and a new version runs the policy check again.

    No read for any other caller. Runs in the decide route's transaction (a refusal rolls it back)."""
    if not hold_for_approval_of(request):
        return
    await refuse_live_change(request, tour_id, conn, message=LIVE_REPLACE_APPROVAL_MESSAGE)
    if await conn.fetchval(_KEY_HELD_ROWS_SQL, str(tour_id), list(gate.HELD_SUMMARIES)):
        code = gate.HELD_FOR_APPROVAL
        raise HTTPException(status_code=403, detail={"code": code, "message": HELD_REPLACE_APPROVAL_MESSAGE},
                            headers={"X-Error-Code": code})


def may_edit_price(request: Request) -> bool:
    """AA-1146 D5: may the caller change a source tour's price text (reference_price.write: admin, customer_success)?
    A secret session without a role (the machine) may; a staff role without the capability may not."""
    from api.core.staff_authz import REFERENCE_PRICE_WRITE
    if (getattr(request, "headers", None) or {}).get("x-admin-role") is None:
        return True
    return REFERENCE_PRICE_WRITE in request_perms(request)


def price_read_only() -> HTTPException:
    """403 price_read_only: the D5 refusal of a price change (PATCH /raw, a merge, a fact draft's publish)."""
    return HTTPException(status_code=403, headers={"X-Error-Code": "price_read_only"},
                         detail="Prices are entered by the pricing team (Reference prices), not on the tour")


async def publish_refusal_of(conn: Any, request: Request, *, editors: Iterable[Optional[str]] = ()) -> Optional[str]:
    """AA-1407: the refusal code :func:`enforce_publish_gate` would raise for this caller and these ``editors``, or
    None: ``approval_required`` (a staff role without content.publish, whatever the switch; AA-1429), and with
    cis.content.publish_two_person on, ``two_person_required`` (no content.publish) or ``same_person`` (the caller is
    one of ``editors``). Reads the switch in ``conn`` (fails closed). The GET payloads carry it as ``publish_refusal``
    so the UI shows who approves instead of a button the API refuses; the publish routes raise it."""
    perms, machine = request_perms(request), request_is_machine(request)
    switch = await gate.switch_on(conn)
    if not switch and not gate.needs_approval(perms, machine=machine):
        return None
    actor = request_actor(request)
    wrote = actor if actor != "admin" and actor in {e for e in editors if e} else None
    return gate.refusal(switch=switch, perms=perms, actor=actor, author=wrote, machine=machine)


def refusal_fields(code: Optional[str]) -> dict:
    """AA-1407: the two display fields of a refusal code: ``publish_refusal`` and ``publish_refusal_message``."""
    return {"publish_refusal": code, "publish_refusal_message": gate.MESSAGES[code] if code else None}


async def enforce_publish_gate(conn: Any, request: Request, *, editors: Iterable[Optional[str]] = ()) -> None:
    """403 when cis.content.publish_two_person is on and the caller may not publish this version: no content.publish
    (``two_person_required``), or the caller wrote it (``same_person``; ``editors`` = everyone who wrote it). Reads
    the switch in ``conn`` (fails closed). AA-1393 / AA-1429: a staff role without content.publish (built-in or
    custom) gets ``approval_required`` whatever the switch. AA-1407: the decision is :func:`publish_refusal_of` (one
    rule for the 403 and the flag)."""
    code = await publish_refusal_of(conn, request, editors=editors)
    if code is not None:
        raise HTTPException(status_code=403, detail={"code": code, "message": gate.MESSAGES[code]},
                            headers={"X-Error-Code": code})


async def facts_editors(conn: Any, tour_id: Any) -> list:
    """AA-1148: the writers of a hand-made tour's facts since its last publish (services/content_workspace/store.py
    facts_editors); a publish of that tour puts their facts live too, so the two-person rule counts them. [] for a
    sheet tour, and no read while the two-person switch is off (the gate then counts nobody)."""
    if not await gate.switch_on(conn):
        return []
    from services.content_workspace import store as cw
    return await cw.facts_editors(conn, str(tour_id))


async def review_publish_gate(conn: Any, request: Request, review_id: str, tenant_id: str,
                              gate_row: Any = None) -> None:
    """The publish gate of a Review Queue approve (api/routers/v1_pipeline.py approve_review): the editors are the
    version's draft editors, its last hand editor (reviewed_by) and, for a hand-made tour, the writers of its facts
    since the last publish (AA-1148). No extra read while the switch is off (AA-1393: the custom-role rule still
    runs). Then AA-1404: :func:`refuse_reworded` on the approve's gate row."""
    await _review_publish_editors(conn, request, review_id, tenant_id)
    refuse_reworded(gate_row, review_id)


def refuse_reworded(gate_row: Any, review_id: str) -> None:
    """AA-1404: 409 ``reworded_copy_waiting`` (no override) for a row whose elephant riding was reworded in an edited
    copy (services/quality/policy_reword.refusal on the row's ``escalate_detail``): the approve would publish the
    unreworded version and lift the hold; the Review Queue's Publish to Master publishes the edited copy."""
    from services.quality import policy_reword
    reworded = policy_reword.refusal(gate_row.get("escalate_detail")) if gate_row is not None else None
    if reworded:
        import structlog
        structlog.get_logger().info("approve_refused_reworded", review_id=review_id)
        raise HTTPException(status_code=409, detail=reworded, headers={"X-Error-Code": reworded["code"]})


async def _review_publish_editors(conn: Any, request: Request, review_id: str, tenant_id: str) -> None:
    await enforce_publish_gate(conn, request, editors=await review_editors(conn, review_id, tenant_id))


async def review_editors(conn: Any, review_id: str, tenant_id: str) -> list:
    """The editors the publish gate counts for a Review Queue row's version (its draft editors, its last hand editor,
    and a hand-made tour's facts writers since the last publish); [] and no read while the two-person switch is off
    (the gate then counts nobody). Shared by the approve (:func:`review_publish_gate`) and the AA-1407 flag."""
    from services.content_generation import tour_draft as td
    if not await gate.switch_on(conn):
        return []
    row = await conn.fetchrow("""
        SELECT gc.reviewed_by::text AS reviewed_by, gc.edit_diff, rq.tour_id::text AS tour_id
          FROM silver_aa_internal.review_queue rq
          JOIN silver_aa_internal.generated_content gc ON gc.id = rq.generated_content_id
         WHERE rq.id = $1::uuid AND rq.tenant_id = $2::uuid
    """, review_id, tenant_id)
    editors = td.editors_of(row["edit_diff"], None) if row is not None else []
    if row is not None and row["reviewed_by"]:
        editors.append(f"admin:{row['reviewed_by']}")
    if row is not None:
        editors += await facts_editors(conn, row["tour_id"])
    return editors


_REVIEW_DISMISS_SQL = """
    UPDATE silver_aa_internal.review_queue SET review_status = 'dismissed', reviewed_at = NOW()
     WHERE id = $1::uuid AND review_status = 'approved'
"""
_REVIEW_REOPEN_SQL = """
    UPDATE silver_aa_internal.review_queue SET review_status = 'pending', reviewed_at = NULL
     WHERE id = $1::uuid AND review_status = 'approved'
"""


async def approve_export(pool: Any, request: Request, review_id: str, version_id: str) -> None:
    """The publish of a claimed Review Queue approve (api/routers/v1_pipeline.py approve_review, admin path):
    process_export with exit ``approve``. Its expected refusals become the reviewer's 409 with the review row set
    right (process_export already moved the version approved -> hitl, nothing is published):

    - the source was trashed between the claim and the export (race): the review is closed 'dismissed' (the
      _enqueue_review state for a dead source), so no row says "approved" without a Master;
    - AA-1148: a hand-made tour whose required list is not complete: the review goes back to 'pending', so it can be
      approved once the tour's facts are complete; the 409 carries the missing items (``required_missing``);
    - AA-1492: the page or a public source cell holds internal data nobody accepted yet: the export already put the row
      back to 'pending' with the cells named; the 409 carries them, and a second approve accepts them as they are."""
    import structlog

    from services.content_workspace.store import RequiredMissingError
    from services.export.handler import process_export
    from services.quality.internal_data_gate import InternalDataHeldError
    from shared.tour_liveness import SOURCE_NOT_LIVE, SourceNotLiveError, source_not_live_message

    log = structlog.get_logger()
    try:
        await process_export(version_id, contract_exit="approve", atomize_created_by="admin:review_approve",
                             **lock_kw(request))
        return
    except InternalDataHeldError as e:
        raise HTTPException(status_code=409, detail=e.detail(), headers={"X-Error-Code": e.code})
    except RequiredMissingError as e:
        log.warning("approve_export_required_missing", review_id=review_id, version_id=version_id,
                    missing=[g["key"] for g in e.gaps])
        sql = _REVIEW_REOPEN_SQL
        refusal = HTTPException(status_code=409, detail=e.detail(), headers={"X-Error-Code": e.code})
    except SourceNotLiveError as e:
        log.warning("approve_export_source_not_live", review_id=review_id, version_id=version_id,
                    reason=e.state.reason)
        sql = _REVIEW_DISMISS_SQL
        refusal = HTTPException(status_code=409, detail=source_not_live_message(e.state, "approve this review"),
                                headers={"X-Error-Code": SOURCE_NOT_LIVE})
    async with pool.acquire() as conn:
        await conn.execute(sql, review_id)
    raise refusal


def lock_kw(request: Request) -> dict:
    """Who published, for the hand-edit lock process_export sets on a hand-edited version."""
    return {"lock_by": request_actor(request)}


# ── AA-1377: the human-attest publish gate (structural checks only, no AI re-validation) ────────────────────────────

_ATTEST_SOURCE_SQL = """
    SELECT rt.src_name, rt.src_subtitle, rt.src_summary, rt.src_description, rt.src_highlights, rt.src_itineraries,
           rt.country, rt.duration, rt.price_raw, rt.inclusions, rt.exclusions
      FROM silver_aa_internal.raw_tours rt WHERE rt.tour_id = $1::uuid
"""
_BRAND_WORDS_SQL = """
    SELECT forbidden_words FROM shared.tenant_brand_rules
     WHERE tenant_id = $1::uuid AND is_active
     ORDER BY (brand_name = 'default') DESC, version DESC LIMIT 1
"""
MASTER_TENANT_ID = "00000000-0000-0000-0000-000000000001"


async def attest_inputs(conn: Any, tour_id: str) -> tuple[dict, list, Optional[str]]:
    """(raw source in grounding.tour_from_row shape, forbidden words (AA list + the brand's own), country) of a tour."""
    from services.content_generation import grounding as gr
    from services.content_generation.forbidden_words import VALIDATE_FORBIDDEN
    from api.routers.admin_pipeline._shared import _as_list
    row = await conn.fetchrow(_ATTEST_SOURCE_SQL, str(tour_id))
    source = gr.tour_from_row(row) if row is not None else {}
    brand = _as_list(await conn.fetchval(_BRAND_WORDS_SQL, MASTER_TENANT_ID))
    words = list(VALIDATE_FORBIDDEN) + [str(w) for w in brand]
    return source, words, source.get("country")


async def human_attest_gate(conn: Any, *, tour_id: str, version: Any, text_sha_in: str, confirm: Iterable[str],
                            actor: str, review_id: Optional[str], base_version_num: Optional[int]) -> dict:
    """The structural gate of a human-edited version (services/quality/review_days.publish_check), read in the publish
    transaction. Refusals: 409 ``human_attest_off`` (cis.content.human_attest_publish is off: re-validate instead),
    409 ``stale_text`` (the text changed since the person read it), 422 ``structural_errors`` and 422
    ``confirmation_required``, each with the findings (day + position); which findings a tick may clear is the setting
    cis.content.human_attest_confirm_codes, read here (a finding it leaves out is a structural error). Returns the
    attestation to stamp on the version (metadata.human_attest); never writes revalidate_passed."""
    from services.quality import human_attest, review_days
    if not await human_attest.attest_on(conn):
        raise HTTPException(status_code=409, headers={"X-Error-Code": "human_attest_off"}, detail={
            "code": "human_attest_off",
            "message": "Publishing an edited tour without the AI checks is switched off: run the checks first"})
    if (text_sha_in or "") != human_attest.text_sha(version):
        raise HTTPException(status_code=409, headers={"X-Error-Code": "stale_text"}, detail={
            "code": "stale_text", "message": "The text changed since you opened it: reload and check it again"})
    source, words, country = await attest_inputs(conn, tour_id)
    check = review_days.publish_check(version, source=source, confirmable=await human_attest.confirmable(conn),
                                      forbidden_words=words, country=country, confirmed=confirm)
    if check["blockers"]:
        raise HTTPException(status_code=422, headers={"X-Error-Code": "structural_errors"}, detail={
            "code": "structural_errors", "message": "Fix these problems before you publish",
            "findings": check["blockers"]})
    if check["unconfirmed"]:
        raise HTTPException(status_code=422, headers={"X-Error-Code": "confirmation_required"}, detail={
            "code": "confirmation_required", "message": "Confirm these points before you publish",
            "findings": check["unconfirmed"]})
    return human_attest.stamp(actor=actor, fields=version, confirmed=check["confirm_codes"], review_id=review_id,
                              base_version_num=base_version_num)
