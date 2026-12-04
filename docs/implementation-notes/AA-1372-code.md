# AA-1372 (code PR) — Content studio site state, approve / reject guard and audit

The migration PR (CIS 521) has its own notes file, `AA-1372.md` (separate files so the two parallel PRs never conflict,
lesson "PR song song cùng sửa một file ghi chú"). This file covers the code PR only.

## Decisions

- **Site state per version, computed in one read-only SQL on MAIN** (`services/tenant_account/site_state.py`):
  `live` (the text the agency's site serves), `waiting_approval` (a finished AI rewrite the site does not serve; an
  approve would put it there), `not_shown` with a reason (`no_site`, `tour_not_live`, `rejected`, `replaced`,
  `not_ready`). The SQL restates CIS 521's policy rule and CIS 404's tenant / liveness filters instead of reading
  `catalog.v_tenant_tour_v1`: cis_app has no grant on that view (catalog views are for consumer roles) and the tenant
  pool cannot read the subscription or the settings tables. The integration test proves "live in the studio" equals
  "served by TripPlanner" on real Postgres for every scenario.
- **MAIN read after the tenant block, best effort.** `GET /v1/tours/my-versions` and `GET /v1/tours/versions/{id}` add
  `site_state` / `site_reason` after the tenant connection is released (same pattern as the job status, AA-859 D2); a
  failed read leaves both `null` and logs `aa1372_site_state_read_failed` — the tenant's own list never fails for an
  annotation. The read filters every table on the caller's tenant id.
- **Approval comes after AA's gate, never instead of it (review fix).** Only text AA's gate let through can be
  approved (`site_state.gate_cleared`): the agency's own edit, or an AI rewrite with `qa_status = 'passed'` that is not
  `needs_review` and has no `judge_breakdown.policy_hold` mark. The first version showed every finished AI version as
  `waiting_approval` and let an approve publish a needs_review / QA-escalated / policy-hold version (for example an
  elephant-riding hold) under the agency's brand with one click, past AA's human review; that contradicted the v1.1
  contract ("never served: needs_review ...") and the issue's "an agency step after QA".
- **The check reads stored values an approve or a reject never changes** (qa_status, the policy_hold mark, plus the
  status needs_review), so reject-then-approve cannot re-open a held version: the decision route also refuses a
  reject on held text (status stays needs_review). An already `approved` held version (approved through the API
  before AA-1372) stays decidable, so the agency can take it down.
- **The QA verdict never reaches the tenant.** Held text reads `not_shown` / `not_ready` (the same words as a version
  still being written) and the route answers the same 409 `version_not_ready` ("this version cannot go on your site
  yet"). No new reason value: the tenant projection rule keeps scores and holds in the Writing Lab only.
- **Approve / Reject only on a finished version.** A version still being written by AI (`pending`, not a tenant edit)
  or whose writing failed answers 409 `version_not_ready` before any change. The agency's own edit (`pending`,
  `tenant_edit`), a rejected version that cleared the gate (changed mind) and an approved one may be decided.
- **Public site delay (review fix, docs only).** TripPlanner caches the tenant tour reads for up to 30 minutes and only
  a CIS lifecycle event purges them, so a decision reaches the public site within 30 minutes. Purging on a decision
  needs a new purge event type in the `catalog.tour.lifecycle.v1` outbox (a CHECK change, a TripPlanner route change
  and a migration number this issue does not hold); the docs and the studio say "within 30 minutes" instead.
  **Superseded (S304):** the S304 live check found the cached page outliving 30 minutes (78+ min); a decision and a
  setting change now enqueue a TripPlanner purge without an outbox or a migration (`AA-1372-purge.md`), and TripPlanner
  bounds the fallback to 30 minutes.
- **One audit row per decision** (`tenant_tour_version.approved` / `.rejected`, actor = the member in the token), best
  effort on MAIN after the transaction, like the edit's audit row.
- **Roles: no new code.** `api/middleware/tenant_role.py` already refuses every non-read method to a viewer (403
  `studio_role_forbidden`) and lets owner and editor through; the unit test pins it for this route.
- **No TripPlanner change.** The view keeps its shape; the policy under it changes (CIS 521).

- **The site-state read runs in its own transaction (a savepoint inside a caller's one)** (review fix pass). The
  integration tests that drive the version routes on one shared connection (`test_aa859_t2_version_reads_pool`,
  `test_aa986_l3_tenant_served`) showed that a failed best-effort read left the connection aborted, so the next query
  of the caller failed. On the live pool each acquire is a fresh connection, but an annotation must never break what
  comes after it.

## Changed

- `services/tenant_account/site_state.py` (new), `services/tenant_account/agency_approval_settings.py` (same file as the
  migration PR; identical add, no conflict).
- `api/routers/_agency_approval.py` (new) — `with_site_state`, `refuse_unfinished` (409), `audit_decision`, and the
  approve / reject statement moved there unchanged (`v1_tours._VERSION_STATUS_UPDATE_SQL` still names it): v1_tours.py
  is a code-health baseline file that may not grow (1426 lines), so the new code lives beside it.
- `api/routers/v1_tours.py` — calls the three helpers; `_VERSION_OWN_ROW_SQL` now names
  `_agency_approval.VERSION_OWN_ROW_SQL`, which also reads `status`, `edit_source`, `qa_status` and the policy_hold
  mark (values that never leave the route).
- `services/acp_shared/audit_log.py` — two `TenantAuditAction` values.
- `docs/api/openapi.json` — regenerated (docstrings only; the response models are untyped).
- `docs/context/contracts.md` — the tenant tour text row (CIS 404 + 521).
- Tests: `tests/unit/test_aa1372_site_state_route.py` (now 67 with the gate cases), `tests/integration/test_aa1372_site_state_sql.py` (5,
  skipped until `test_aa1372_migration_521.py` exists, i.e. once the migration PR is on main); existing tests adjusted:
  `test_aa859_reentrancy_d5.py` (two MAIN acquires, both outside the tenant block), `test_aa859_t2_version_reads.py`
  (site state patched to a pass-through, covered in its own file), `test_aa1144_t2_fact_lock.py` (an approve writes a
  decision row, never an edit row); own-row fixtures in `test_aa859_t2_version_write.py`, `test_aa859_reentrancy_d6.py`,
  `test_aa1144_t2_fact_lock.py` and the integration `test_aa859_t2_version_write.py` now carry `qa_status` passed.

## Tradeoffs

- The fallback-writer mark (`judge_breakdown.fallback_writer.held`) is not part of the gate check: it never changes the
  status and the setting-off path serves such text too (ai_generated + QA passed), so approval follows the same gate
  as "approval off". A rejected low-score version (needs_review with QA passed) rejected through the API before
  AA-1372 reads as a cleared rejected version (its needs_review status is gone); no UI offered reject before, so this is
  an API-only legacy case.

- Restating the rule in SQL means two places to keep in step (521's policy and `SITE_STATE_SQL`). The parity
  integration test fails if they drift. Reading the view instead would need a new grant to cis_app on a catalog view,
  against the catalog contract's consumer-only grants.
- One extra MAIN query per studio list / detail call (indexed, one tenant, at most one page of ids).

## Should know

- Integration stand-ins: `tests/integration/_ttv_live_standin.py` now has the live `generation_meta`, `judge_breakdown`
  and `fs_id` columns (db-schema-reference.md), and `test_aa1372_site_state_sql.py` adds `judge_breakdown` to the 404
  stand-in in its transaction: the gate reads the policy_hold mark. Proven locally with the 521 files copied in
  (130 integration tests over every file that drives v1_tours), then removed.

- Ship after the migration PR and the DB Migrate apply: before 521 the view still serves AI text whose QA passed while
  the studio would already say "Waiting for your approval".
- The integration test runs only when the 521 test module is present; in the merge queue (main with 521) it runs.
