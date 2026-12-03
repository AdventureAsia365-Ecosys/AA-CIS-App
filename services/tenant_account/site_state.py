"""AA-1372 (S303; root ADR 0019 d10 S303 amendment) — where a tenant's T2 tour version stands on its TripPlanner site.

The Content studio (AA-Partner My Tours) shows, per version, one of:

* ``live``             — this version is the text the agency's site serves for the tour (catalog.v_tenant_tour_v1);
* ``waiting_approval`` — a finished AI rewrite AA's gate cleared that the site does not serve; Approve ("Show on my
  site") would put it there;
* ``not_shown``        — anything else, with ``site_reason``: ``no_site`` (no TripPlanner subscription, or the account
  is not in service), ``tour_not_live`` (Adventure Asia no longer serves or has paused the tour), ``rejected``,
  ``replaced`` (the agency's own text, but a newer approved or edited version of the tour is the one served),
  ``not_ready`` (still being written, the writing failed, or AA's gate holds the text: see ``gate_cleared``).

The rule is the one the database applies (CIS 404's view under CIS 521's policy ``catalog_owner_tenant_text_read``),
restated in one read-only SQL on the main pool (role cis_app: the tenant pool cannot read shared.tenants, the
subscription or the settings tables):

* publishable = status approved, OR pending with edit_source tenant_edit (the agency's own edit), OR status
  ai_generated with qa_status passed when the agency does NOT require approval; the text is a JSON object;
* the requirement is the value in force of ``cis.content.t2_requires_agency_approval`` for the tenant (approved tenant
  value in force, else approved platform value in force, else the definition default): AI text goes up without a click
  only when that value is the JSON boolean false; a missing definition or any other value = approval required (fail
  closed, as the policy);
* the served version of a catalogue key (raw_tours.source_key) = the agency's own text first, then the latest
  (created_at, then version_number, then id) — the view's DISTINCT ON order;
* the site exists when the tenant is not internal, its account is trial / active / past_due and it holds a TripPlanner
  subscription (the view's tenant filter); the tour is live when gold_aa_internal.v_tour_liveness says ``served`` for
  the key (the view joins catalog.v_tour, AA's live tours, on the same key).

Approval adds the agency's step after AA's gate, never instead of it (``gate_cleared``): only text AA's gate let
through can be approved, i.e. the agency's own edit, or an AI rewrite whose T3 QA passed that is neither needs_review
(below the pass line, a T3 hard code left, a policy hold) nor marked ``judge_breakdown.policy_hold``. The check reads
the stored qa_status and the mark, which an approve or a reject never changes, so a held version stays held after a
reject. A held version the site does not serve reads ``not_shown`` / ``not_ready``, the same words as one still being
written, and the decision route refuses it with the same 409 version_not_ready: the QA verdict never reaches the
tenant (needs_review reads as ai_generated in its lists, AA-796). Keep this SQL and CIS 521's policy text in step
(docs/implementation-notes/AA-1372.md).
"""
from __future__ import annotations

from typing import Any, Iterable, Optional

from services.tenant_account.agency_approval_settings import T2_REQUIRES_AGENCY_APPROVAL

LIVE = "live"
WAITING_APPROVAL = "waiting_approval"
NOT_SHOWN = "not_shown"
SITE_STATES = (LIVE, WAITING_APPROVAL, NOT_SHOWN)
REASONS = ("no_site", "tour_not_live", "rejected", "replaced", "not_ready")


# $1 tenant id, $2 the version ids to classify (the page), $3 the setting key. Every table read is filtered on $1.
SITE_STATE_SQL = """
WITH site AS (
    SELECT COALESCE(bool_or(t.kind <> 'internal' AND t.account_status IN ('trial', 'active', 'past_due')
                            AND EXISTS (SELECT 1 FROM shared.tenant_subscription s
                                         WHERE s.tenant_id = t.tenant_id AND s.product = 'tripplanner')),
                    false) AS has_site
      FROM shared.tenants t
     WHERE t.tenant_id = $1::uuid
),
approval AS (
    SELECT COALESCE((SELECT eff.value = 'false'::jsonb
                       FROM (SELECT sv.value, 1 AS rank, sv.effective_from AS at, sv.version
                               FROM shared.setting_value sv
                              WHERE sv.key = $3 AND sv.tenant_id = $1::uuid
                                AND sv.status = 'approved' AND sv.effective_from <= now()
                             UNION ALL
                             SELECT sv.value, 2, sv.effective_from, sv.version
                               FROM shared.setting_value sv
                              WHERE sv.key = $3 AND sv.tenant_id IS NULL
                                AND sv.status = 'approved' AND sv.effective_from <= now()
                             UNION ALL
                             SELECT d.default_value, 3, NULL::timestamptz, NULL::integer
                               FROM shared.setting_definition d
                              WHERE d.key = $3) eff
                      ORDER BY eff.rank, eff.at DESC NULLS LAST, eff.version DESC NULLS LAST
                      LIMIT 1), false) AS ai_without_approval
),
page AS (
    SELECT v.id, rt.source_key
      FROM gold_aa_internal.tenant_tour_versions v
      JOIN gold_aa_internal.published_tours pt ON pt.id = v.published_tour_id
      JOIN silver_aa_internal.raw_tours rt ON rt.tour_id = pt.tour_id
     WHERE v.tenant_id = $1::uuid AND v.id = ANY($2::uuid[])
),
cand AS (
    SELECT v.id, rt.source_key, v.status, v.edit_source, v.qa_status, v.created_at, v.version_number,
           jsonb_typeof(v.rewritten_content) = 'object' AS has_text,
           COALESCE(v.judge_breakdown ? 'policy_hold', false) AS policy_hold
      FROM gold_aa_internal.tenant_tour_versions v
      JOIN gold_aa_internal.published_tours pt ON pt.id = v.published_tour_id
      JOIN silver_aa_internal.raw_tours rt ON rt.tour_id = pt.tour_id
     WHERE v.tenant_id = $1::uuid AND rt.source_key IN (SELECT p.source_key FROM page p)
),
served AS (
    SELECT DISTINCT ON (c.source_key) c.source_key, c.id
      FROM cand c CROSS JOIN approval a
     WHERE c.has_text
       AND (c.status = 'approved'
            OR (c.status = 'pending' AND c.edit_source = 'tenant_edit')
            OR (c.status = 'ai_generated' AND c.qa_status = 'passed' AND a.ai_without_approval))
     ORDER BY c.source_key, (c.status = 'approved' OR c.edit_source = 'tenant_edit') DESC,
              c.created_at DESC, c.version_number DESC, c.id
)
SELECT c.id::text AS id, c.status, c.edit_source, c.has_text, c.qa_status, c.policy_hold,
       (s.id IS NOT NULL) AS served,
       EXISTS (SELECT 1 FROM gold_aa_internal.v_tour_liveness l
                WHERE l.source_id = c.source_key AND l.state = 'served') AS tour_live,
       site.has_site,
       approval.ai_without_approval
  FROM cand c
  JOIN page p ON p.id = c.id
  LEFT JOIN served s ON s.id = c.id
 CROSS JOIN site
 CROSS JOIN approval
"""


def gate_cleared(row: Any) -> bool:
    """True when AA's gate let this version's text through, so the agency may approve it: its own edit, or an AI
    rewrite with qa_status passed that is not needs_review and carries no policy_hold mark. ``row`` has status,
    edit_source, qa_status and policy_hold (a SITE_STATE_SQL row, or the decision route's own-row read)."""
    if row.get("edit_source") == "tenant_edit":
        return True
    return row.get("qa_status") == "passed" and row.get("status") != "needs_review" and not row.get("policy_hold")


def classify(row: Any) -> dict:
    """One SITE_STATE_SQL row -> {"site_state", "site_reason"} (reason None when live or waiting)."""
    if not row["has_site"]:
        return _state(NOT_SHOWN, "no_site")
    if not row["tour_live"]:
        return _state(NOT_SHOWN, "tour_not_live")
    if row["served"]:
        return _state(LIVE)
    return _not_served(row)


def _not_served(row: Any) -> dict:
    status, edit_source = row["status"], row["edit_source"]
    if status == "approved" or (status == "pending" and edit_source == "tenant_edit"):
        return _state(NOT_SHOWN, "replaced")
    if not gate_cleared(row):
        return _state(NOT_SHOWN, "not_ready")   # held by AA's gate, or not written yet: the same words for the tenant
    if status == "rejected":
        return _state(NOT_SHOWN, "rejected")
    if status == "ai_generated" and row["has_text"]:
        return _state(WAITING_APPROVAL)
    return _state(NOT_SHOWN, "not_ready")


def _state(state: str, reason: Optional[str] = None) -> dict:
    return {"site_state": state, "site_reason": reason}


async def site_states(conn: Any, tenant_id: str, version_ids: Iterable[Any]) -> dict[str, dict]:
    """{version id: {"site_state", "site_reason"}} for the tenant's versions in ``version_ids`` (one read on ``conn``,
    a main-pool connection). Ids of other tenants are simply absent. No ids -> no query.

    The read runs in its own transaction (a savepoint when ``conn`` is already in one), so a failed read never leaves
    the caller's connection aborted: the annotation is best effort and must not break what the caller does next."""
    ids = sorted({str(v) for v in version_ids if v})
    if not ids:
        return {}
    async with conn.transaction():
        rows = await conn.fetch(SITE_STATE_SQL, str(tenant_id), ids, T2_REQUIRES_AGENCY_APPROVAL)
    return {str(r["id"]): classify(r) for r in rows}


__all__ = ["LIVE", "NOT_SHOWN", "REASONS", "SITE_STATES", "SITE_STATE_SQL", "WAITING_APPROVAL", "classify",
           "gate_cleared", "site_states"]
