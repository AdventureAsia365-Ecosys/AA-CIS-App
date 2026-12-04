"""AA-1372 (root ADR 0019 d10, S303 amendment) — agency approval before AI tour text goes live, the T2 routes' part.

* ``with_site_state``: GET /v1/tours/my-versions and /v1/tours/versions/{id} add ``site_state`` (live |
  waiting_approval | not_shown) and ``site_reason`` to each version (services/tenant_account/site_state.py), from one
  read on MAIN after the tenant block (the tenant pool cannot read the subscription or the settings tables).
  Informational: a failed read leaves both keys None and logs once; the list still answers.
* ``refuse_unfinished``: PATCH /v1/tours/versions/{id} approve ("Show on my site", CIS 521 makes an approved version
  publishable) / reject apply to a version AA's gate let through only (409 version_not_ready, before any change):
  one still being written by AI, or whose writing failed, has no text to show; one AA's gate holds (needs_review, QA
  not passed, a policy hold: site_state.gate_cleared) waits for AA's review, and approval adds the agency's step after
  that gate, never instead of it. A held version that is already approved (before AA-1372) may still be rejected. The
  same 409 for both, so the tenant never learns the QA verdict. The agency's own edit, and a rejected or approved
  version that cleared the gate, may be decided.
* ``audit_decision``: one tenant audit row per approve / reject, best effort on MAIN after the transaction (like the
  edit's row: a lost row is logged, the decision stands).
* ``purge_site`` (S304 finding): an approve, a reject or an edit changes what the agency's TripPlanner tour page may
  show, so one ``tripplanner_purge`` job tells TripPlanner to drop that agency's cached tour text (a tenant_text
  notice, services/jobs/tripplanner_purge_job.py), best effort on MAIN after the transaction; without it the page kept
  the old text for 78+ minutes.

The Content studio role check (owner / editor may decide, a viewer gets 403 studio_role_forbidden) is
api/middleware/tenant_role.py, enforced again by the route's get_tenant dependency.
"""
from __future__ import annotations

import uuid

import structlog
from fastapi import HTTPException

from services.acp_shared.audit_log import TenantAuditAction, write_audit_log
from services.tenant_account import site_state as _site_state

logger = structlog.get_logger()

VERSION_NOT_READY_DETAIL = "version_not_ready: this version cannot go on your site yet"
# The decision route's read of the caller's own version (v1_tours._VERSION_OWN_ROW_SQL, AA-859 W6; AA-1372 adds
# qa_status and the policy_hold mark for refuse_unfinished, admin-only values that never leave the route).
VERSION_OWN_ROW_SQL = """
            SELECT id, published_tour_id, version_number, rewritten_content, status, edit_source, qa_status,
                   COALESCE(judge_breakdown ? 'policy_hold', false) AS policy_hold
            FROM gold_aa_internal.tenant_tour_versions
            WHERE id = $1::uuid AND tenant_id = $2::uuid
        """
# The approve / reject statement of PATCH /v1/tours/versions/{id} (v1_tours._VERSION_STATUS_UPDATE_SQL, AA-859 W6),
# text unchanged; the tenant filter is what keeps it on the caller's own version on the admin pool.
VERSION_STATUS_UPDATE_SQL = """
                UPDATE gold_aa_internal.tenant_tour_versions
                SET status = $1, edited_at = NOW()
                WHERE id = $2::uuid AND tenant_id = $3::uuid
            """


async def with_site_state(pool, tenant_id, items: list) -> list:
    """Each version dict in ``items`` gains ``site_state`` / ``site_reason`` (None when unknown)."""
    ids = [d.get("id") for d in items]
    states: dict = {}
    try:
        if any(ids):
            async with pool.acquire() as conn:
                states = await _site_state.site_states(conn, str(tenant_id), ids)
    except Exception as exc:  # noqa: BLE001 - an annotation; never fail the tenant's own list for it
        logger.warning("aa1372_site_state_read_failed", tenant_id=str(tenant_id), error=repr(exc)[:200])
    for d in items:
        st = states.get(str(d.get("id"))) or {}
        d["site_state"] = st.get("site_state")
        d["site_reason"] = st.get("site_reason")
    return items


def refuse_unfinished(row) -> None:
    """409 version_not_ready when the version (its own row, VERSION_OWN_ROW_SQL) has nothing to show yet, or AA's gate
    holds its text (an already approved version stays decidable, so the agency can still take it down)."""
    status, edit_source = row.get("status"), row.get("edit_source")
    if status == "failed" or (status == "pending" and edit_source != "tenant_edit"):
        raise HTTPException(status_code=409, detail=VERSION_NOT_READY_DETAIL)
    if status != "approved" and not _site_state.gate_cleared(row):
        raise HTTPException(status_code=409, detail=VERSION_NOT_READY_DETAIL)


async def audit_decision(pool, out: dict, tenant: dict, actor: str, version_id: str) -> None:
    """One audit row when the route's result ``out`` is an approve or a reject (nothing otherwise); ``tenant`` is the
    verified token (``sub`` the tenant, ``mid`` the member), ``actor`` the member as the edit route writes it."""
    tenant_id, membership_id, status = tenant["sub"], tenant.get("mid"), out.get("status")
    if status not in ("approved", "rejected"):
        return
    action = (TenantAuditAction.TOUR_VERSION_APPROVED if status == "approved"
              else TenantAuditAction.TOUR_VERSION_REJECTED)
    try:
        await write_audit_log(pool, tenant_id=str(tenant_id), actor=actor[:64], action=action,
                              resource_type="tenant_tour_version", resource_id=str(version_id),
                              details={"membership_id": membership_id, "status": status})
    except Exception as exc:  # noqa: BLE001 - the decision already committed; never undo it for a log
        logger.warning("aa1372_version_decision_audit_failed", tenant_id=str(tenant_id), version_id=str(version_id),
                       error=str(exc)[:200])


# The route's result status -> the reason of the TripPlanner notice (TENANT_TEXT_REASONS).
_PURGE_REASON = {"approved": "version_approved", "rejected": "version_rejected", "edited": "version_edited"}


async def purge_site(pool, out: dict, tenant_id, version_id: str) -> bool:
    """One TripPlanner purge job for the tenant when ``out`` (the route's result) changed what its site may show.
    Never raises (enqueue_tenant_text is best effort); returns whether a job was created."""
    reason = _PURGE_REASON.get(out.get("status"))
    if reason is None:
        return False
    from services.jobs.tripplanner_purge_job import enqueue_tenant_text

    return await enqueue_tenant_text(pool, str(tenant_id), reason=reason, ref=f"{version_id}:{uuid.uuid4().hex}",
                                     trigger="version_decision", created_by=f"tenant:{tenant_id}"[:64])


__all__ = ["VERSION_NOT_READY_DETAIL", "VERSION_OWN_ROW_SQL", "VERSION_STATUS_UPDATE_SQL", "audit_decision",
           "purge_site", "refuse_unfinished", "with_site_state"]
