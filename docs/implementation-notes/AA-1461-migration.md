# AA-1461: stored per-tour place read model, CIS migration (S317, lane l9-tour-place-read-model)

TripPlanner country browse read `catalog.v_tour_place` for every listed tour of a country (`COUNTRY_PLACES_SQL`,
mean 278 ms, p95 ~745 ms on Dev, C4.3 W52 finding 1; target 50 ms). This note covers the migration-only PR. The refresh
job and its tour sync check are in `AA-1461.md` (CIS code PR); the TripPlanner read is in AA-TripPlanner-Web.

## Decisions

- **A table kept by CIS, not a materialized view**: `REFRESH MATERIALIZED VIEW` rebuilds every tour and needs the
  owner (`catalog_owner`, no login); a table lets the CIS job rewrite only the tours that differ, as `cis_app`.
- **`gold_aa_internal.tour_place_read`**, key `(tour_id, ord)`: `ord` is the row's place in its tour (`day_number`
  NULLS LAST, `position`, the view's order). `day_number` cannot be a key column: `acp_contract.tour_atoms.itinerary_day`
  is nullable, so the view may give NULL days. Only rows with a destination are stored (what browse reads).
- **Exactly the nine columns browse reads** (`destination_id`, `destination_name`, `lat`, `lng`, `tour_id`,
  `activity_types`, `located_by`, `precision`, `day_number`), row for row with the view, so the per-row activity counts
  and the fallback cover ranking of TripPlanner stay identical.
- **`catalog.v_tour_place_browse_v1`** (security_barrier, owner `catalog_owner`, SELECT to `tripplanner` only) filters
  by `catalog._live_tour`: a tour taken down leaves the read at once, before the job removes its rows.
- **`cis_app` gets USAGE on schema `catalog` and SELECT on `catalog.v_tour_place` only**: the worker has no tenant pool
  (the CIS catalog HTTP reader uses `aa_app_user` on the api's tenant pool), and the refresh and its check must read
  the view itself so the stored rows can never drift from its rule. `cis_app` already reads every base table of the
  view; no other catalog view is granted (the migration asserts `cis_app` cannot read the new view). The recipe forbids
  SECURITY DEFINER, so this is the smallest grant that works.
- **First fill in the migration, as `cis_app`**: the view answers the same rows as today the moment it exists, so the
  TripPlanner switch needs no data step. Re-runnable: the fill replaces all rows inside the transaction.
- **Contract class** (no directive line): grants on an existing view and schema, a catalog view and a data fill.

## Changed

- `api/migrations/NEXT_cis_aa1461_tour_place_read_model.sql` (number given at ship).
- `tests/integration/test_aa1461_migration_NEXT_cis.py`: on 432's seeded tours, the view answers exactly the rows of
  `COUNTRY_PLACES_SQL` (listed tours and the whole catalogue), the order key, the live rule, shape / owner / barrier,
  tripplanner-only grants, the table readable only through the view, `cis_app` rewrites a tour.
- `tests/integration/conftest.py`: the replay skips the file (catalog recipe over 432).

## Tradeoffs

- A full read of `catalog.v_tour_place` in the fill (seconds on Dev, ACCESS SHARE only).
- `cis_app` now has USAGE on `catalog` (documented in root `docs/database/schema-ownership.md`); it still reads no
  catalog view but `v_tour_place`.

## Should know

- EXPLAIN (ANALYZE, BUFFERS) on a throwaway Postgres (300 live tours, 80 in the largest country, 30 placed atoms each):
  `COUNTRY_PLACES_SQL` 183.7 ms (38,442 buffer hits) before, the same read on the new view 1.3 ms (186 hits) after.
- Order: this file is applied (Infra Migration Apply, class contract) and the DB Schema Dump PR merged before the CIS
  code PR and the TripPlanner PR ship (MIG-4).
