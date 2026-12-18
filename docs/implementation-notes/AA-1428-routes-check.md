# AA-1428 — the routes check of the tour sync check finishes in time (S315)

Follow-up of `AA-1428-tour-sync-check.md`. On Dev every `tour_sync_check` run of 18/12/2026 (02:03Z and 05:42Z)
showed `routes_of_todays_moments` in state `error` with `n` null, so each run ended `not_ready` and the Review Queue
sync line could never reach PASS. The same SQL run by hand was cancelled (57014) after about 60 s, the default of
`cis.ops.tour_sync_check_timeout_s`.

## Root cause (reproduced locally on invented data)

The check built a day table (`dd`, islands, positions, spans) from a `MATERIALIZED` moment CTE and then joined that
day table back to the same CTE. `acp_contract.atom_ranking` is rewritten by every recompute (new current rows, the old
ones superseded), so its statistics are often stale: right after a swap the planner believes there is almost no
current row. It then guessed 1 moment where there are ~17,000, and planned the join back as a nested loop whose inner
side re-sorted and re-windowed every moment for each moment: quadratic.

Reproduced on a Dev-sized catalogue of invented tours (1,000 tours, 63,000 atoms, 12,700 Segments, 19,000 members,
~96,000 ranking rows, the Dev row counts of the schema reference) on local Postgres 16:

| ranking statistics | old SQL | new SQL |
|---|---|---|
| fresh | 0.1 to 0.4 s | 0.15 s |
| stale (analysed while no row was current) | cancelled at 55 to 57 s (timeout 60 s) | 0.7 s |
| stale, hash and merge joins off | — | 2.7 s |

With fresh statistics the old SQL is fast, which is why the S314 tests passed and why it fails on Dev only.

## Decisions

- **Query rewrite, no index, no migration.** The plan showed the time goes into the pairwise loop over two derived row
  sets, not into a missing index: the moment read itself uses the existing primary keys (`atom_segment_pkey`,
  `atom_segment_member_pkey`, `tour_atoms_pkey`, `raw_tours_pkey`, `published_tours_tour_id_key`).
- **Islands and spans are window functions over the moments, joined to nothing.** `g = day - dense_rank()` per tour
  (the islands of consecutive days, = `route_detection._runs`), `rn = dense_rank()` per island, `len = max(rn)` per
  island, then one `GROUP BY tour, island, span` (= `_spans`). A wrong row guess can no longer turn into a loop.
- **Same meaning.** The moment read is `run_route_detection`'s own read, unchanged. The span rule now takes
  `MOST_DAYS`, `LEAST_DAYS` and `LEAST_PLACES` from `services/acp_contract/route_detection.py` instead of the literals
  5 / 2 / 2, so the twin cannot drift. `have` and the comparison are unchanged. The other checks are unchanged.
- **Not raising the timeout setting** (the lane brief forbids it, and 0.7 s against 60 s needs no raise).

## Changed

- `services/tour_sync/checks/text.py`: `ROUTE_WANT` (the moments, islands, spans and wanted journeys) and the check
  `routes_of_todays_moments` built on it.
- `tests/integration/_tour_sync_scale.py` (new): the Dev-sized invented catalogue.
- `tests/integration/test_aa1428_routes_check_db.py` (new):
  1. the routes `run_route_detection` writes for six invented tours (a 7-day run cut 1-5 / 6-7, a 6-day run kept
     whole, two islands, one place on two days, an excluded day, an 11-day run cut 1-5 / 6-11, two moments on one day
     in byte order) are exactly what the check expects (`n = 0`);
  2. a missing route and a route nobody should have are both found;
  3. every check of the registry ends in less than a quarter of the seeded default of
     `cis.ops.tour_sync_check_timeout_s` on the Dev-sized catalogue with stale ranking statistics.
  Proven against the old SQL: tests 1 and 2 pass with it (same meaning), test 3 fails with it
  (`routes_of_todays_moments`, `QueryCanceledError` at 14 s).

## Tradeoffs

- The timing test builds ~200,000 rows and takes about 30 s on a laptop; it is one test, and it guards every check.
- A quarter of the default (15 s) leaves CI room on a slower runner; the new SQL needs about 1 s.

## Should know

- On Dev the proof is the next `tour_sync_check` run after the deploy: `routes_of_todays_moments` in state `ok` or
  `differs` with a number, never `error`.
- `run_route_detection` reads the moments with the same join; it is not changed here (its read has no join back).
