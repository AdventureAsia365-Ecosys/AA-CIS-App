"""Which text of an agency's own tour versions may be shown, and which one is served: the rule as SQL for cis_app.

The database applies the rule in ``catalog.v_tenant_tour_v1`` (CIS 404) under the policy
``catalog_owner_tenant_text_read`` (CIS 521), which only TripPlanner may read. The readers inside CIS restate it from
the fragments here, on the main pool:

* ``services/tenant_account/site_state.py`` (AA-1372): the Content studio's state per version;
* ``services/catalog_http/tenant_text.py`` (AA-1486): the agency's text of one tour for the hosted tour page.

The rule:

* publishable = status approved, OR pending with edit_source tenant_edit (the agency's own edit), OR status
  ai_generated with qa_status passed when the agency does NOT require approval; the text is a JSON object;
* the requirement is the value in force of ``cis.content.t2_requires_agency_approval`` for the tenant (approved tenant
  value in force, else approved platform value in force, else the definition default): only the JSON boolean false
  lets AI text through; a missing definition or any other value = approval required (fail closed, as the policy);
* the served version of a catalogue key (raw_tours.source_key) = the agency's own text first, then the latest
  (created_at, then version_number, then id): the view's DISTINCT ON order.

Keep the fragments in step with CIS 404 / 521 (tests/integration/test_aa1372_site_state_sql.py and
test_aa1486_tenant_text_pg.py compare both readers with the view).

The two fragments are items of a WITH list, ``APPROVAL_CTE`` first. The statement binds $1 = the tenant id and $3 = the
setting key, and defines before ``SERVED_CTES`` a CTE ``page`` with a column ``source_key``: the catalogue keys to look
at. They give ``approval`` (ai_without_approval), ``cand`` (the tenant's versions of those keys) and ``served``
(source_key, id: at most one version per key). Every version read is filtered on $1.
"""
from __future__ import annotations

# On shared.tenants aliased t: an agency whose account is in service (the view's tenant filter, subscription aside).
AGENCY_IN_SERVICE_SQL = "t.kind <> 'internal' AND t.account_status IN ('trial', 'active', 'past_due')"

APPROVAL_CTE = """approval AS (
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
)"""

SERVED_CTES = """cand AS (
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
)"""

__all__ = ["AGENCY_IN_SERVICE_SQL", "APPROVAL_CTE", "SERVED_CTES"]
