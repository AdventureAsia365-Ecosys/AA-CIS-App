# AA-1443 — the synthetic marker on TripPlanner's tenant view (CIS part, S321 lane l19)

Go-live gate GL-28 (customer data erase). The Booking part of the issue lives in AA-Booking; the TripPlanner erase
job lives in AA-TripPlanner-Web. This note covers the CIS migration only.

## Decisions

- Live on Dev (S321) TripPlanner's `tp_traveller_erase` apply was refused `tenant_markers_unknown`: outside prod it
  erases only rows of a tenant CIS marks synthetic, and the role `tripplanner` could read the marker only from
  `catalog.v_tenant_erasure_v1` (a row per erasure request) or `catalog.v_tenant_account_v1` (Booking's only).
- Fix: `catalog.v_tenant_tripplanner_v1` appends `is_synthetic = (is_canary IS TRUE AND NOT is_pilot)`, exactly 401's
  rule. Contract tenant.entitlements.v1 1.15 (additive). Chosen over a new narrow view: the view is already granted to
  `tripplanner` only and carries `is_pilot` (560); one boolean column, no new grant, the 560 recipe. Never the whole
  account view.
- Class contract (a view change under the catalog recipe; no migrate directive line). Number at ship
  (`NEXT_cis`, root `tools/github/mig_number.py`).
- No new setting, threshold or code path in CIS.

## Changed

- `api/migrations/NEXT_cis_aa1443_tp_synthetic_marker.sql` (560's view statement + `is_synthetic`; preconditions
  401 and 560; closing check of the exact columns, owner, barrier, tripplanner only).
- `tests/integration/test_aa1443_migration_tp_synthetic_marker.py` (on 474's chain + 560 + 401; columns, consumers,
  the marker as `tripplanner` with TripPlanner's own statement, the 401 precondition), `tests/integration/conftest.py`
  (the replay skips the file).
- `docs/contracts/tenant.entitlements.v1.openapi.yaml` (byte copy of the root 1.15) and its sha pin in
  `tests/unit/test_aa1028_tenant_account_contract.py`; `docs/context/tenancy.md`.

## Tradeoffs

- The view lists only tenants with a TripPlanner subscription (kind internal excluded): a tenant without one keeps no
  marker for TripPlanner (its erase apply stays refused outside prod until an erasure request exists).

## Should know

- Order: root contract PR, then this migration-only PR (Infra copy + Migration Apply), then the AA-TripPlanner-Web
  code PR may deploy at any time (its reader is feature-detected by column).
- The drill subject on Dev must be `is_canary` true, not the pilot and subscribed to TripPlanner.
