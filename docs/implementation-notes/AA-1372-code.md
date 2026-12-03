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
- **The QA verdict never reaches the tenant.** A finished AI version the site does not serve reads `waiting_approval`
  whatever its QA state (needs_review reads as ai_generated, AA-796), because approving it would serve it.
- **Approve / Reject only on a finished version.** A version still being written by AI (`pending`, not a tenant edit)
  or whose writing failed answers 409 `version_not_ready` before any change. The agency's own edit (`pending`,
  `tenant_edit`), a rejected version (changed mind) and an approved one may be decided.
- **One audit row per decision** (`tenant_tour_version.approved` / `.rejected`, actor = the member in the token), best
  effort on MAIN after the transaction, like the edit's audit row.
- **Roles: no new code.** `api/middleware/tenant_role.py` already refuses every non-read method to a viewer (403
  `studio_role_forbidden`) and lets owner and editor through; the unit test pins it for this route.
- **No TripPlanner change.** The view keeps its shape; the policy under it changes (CIS 521).

## Changed

- `services/tenant_account/site_state.py` (new), `services/tenant_account/agency_approval_settings.py` (same file as the
  migration PR; identical add, no conflict).
- `api/routers/_agency_approval.py` (new) — `with_site_state`, `refuse_unfinished` (409), `audit_decision`, and the
  approve / reject statement moved there unchanged (`v1_tours._VERSION_STATUS_UPDATE_SQL` still names it): v1_tours.py
  is a code-health baseline file that may not grow (1426 lines), so the new code lives beside it.
- `api/routers/v1_tours.py` — calls the three helpers; `_VERSION_OWN_ROW_SQL` also reads `status`, `edit_source`.
- `services/acp_shared/audit_log.py` — two `TenantAuditAction` values.
- `docs/api/openapi.json` — regenerated (docstrings only; the response models are untyped).
- `docs/context/contracts.md` — the tenant tour text row (CIS 404 + 521).
- Tests: `tests/unit/test_aa1372_site_state_route.py` (33), `tests/integration/test_aa1372_site_state_sql.py` (5,
  skipped until `test_aa1372_migration_521.py` exists, i.e. once the migration PR is on main); existing tests adjusted:
  `test_aa859_reentrancy_d5.py` (two MAIN acquires, both outside the tenant block), `test_aa859_t2_version_reads.py`
  (site state patched to a pass-through, covered in its own file), `test_aa1144_t2_fact_lock.py` (an approve writes a
  decision row, never an edit row).

## Tradeoffs

- Restating the rule in SQL means two places to keep in step (521's policy and `SITE_STATE_SQL`). The parity
  integration test fails if they drift. Reading the view instead would need a new grant to cis_app on a catalog view,
  against the catalog contract's consumer-only grants.
- One extra MAIN query per studio list / detail call (indexed, one tenant, at most one page of ids).

## Should know

- Ship after the migration PR and the DB Migrate apply: before 521 the view still serves AI text whose QA passed while
  the studio would already say "Waiting for your approval".
- The integration test runs only when the 521 test module is present; in the merge queue (main with 521) it runs.
