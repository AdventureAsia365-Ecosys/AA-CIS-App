# AA-1209 (S307 → S308) — CIS admin cost reads: closed days from the daily rollup

Source: the weekly DB review C4.3 W50 (root `docs/audits/2026-12-07-S307-session/c43-w50/`, finding 2). The CIS admin
cost pages missed their C1.2 target for the first time: the External Spend tree (`_TREE_SQL`, mean 768 ms, p95 about
1.5 s, about 41 MB of temp per call) and the two Tenant 360 cost sums (new-call means 271 ms and 162 ms, about 19,900
buffers per call, together 91 % of `cis_app`'s disk reads in the week). Epic AA-1209 ("act on what we measure").

S307 wrote a first version (branches `s307/perf-cis-crm-bk-1-cis-cost-rollup` and `s307/perf-cis-crm-bk-1b-spend-tree`,
not shipped). It stopped on two blockers: the rollup check found 17/09 with 2,676 calls in the rollup and 2,476 in the
raw ledger, and the new Tenant 360 internal total was slower than the old one while the rollup was empty
(118 → 300 ms on Dev). S308 ports that work onto a fresh branch from `main`, explains and guards the first blocker and
replaces the read path so the second one cannot happen.

This change ships as two PRs: the migration-only PR (CIS 527) first, then the code PR.

## Decisions

- **CIS 527 adds the External Spend tree's own columns to `shared.llm_call_daily`**: `ok_calls`, `ok_eligible_calls`,
  `truncated_calls`, `atoms_extracted_sum` / `_count`, `output_len_chars_sum` / `_count` (averages are sum / count,
  so they add up across days and raw rows) and `last_call_at`. Constant defaults, no rewrite. Contract class (ALTER of
  an existing table, root ADR 0017 d3), applied by hand with the job tables idle.
- **Rows rolled before 527 keep 0 / NULL.** On Dev that is one day, 17/09/2026 (5 rows, the S239 retention proof run).
  Its raw rows are partly deleted (see "17/09" below), so a backfill from raw would be wrong; the tree shows no
  ok-rate or average for that day (its eligible count is 0, so it does not move the rate) and its calls, tokens and
  cost stay right. It is 82 days old, outside the tree's default 30-day window.

## Changed

- `api/migrations/527_aa1209_llm_call_daily_tree_counts.sql` (new), `tests/integration/test_aa1209_migration_527.py`
  (new: types, defaults, registration, re-run).

## Tradeoffs

- **Columns on the existing rollup vs. a second "tree" rollup table.** A separate table would double the "rolled
  once, from complete raw rows" invariant and every writer. One rollup row already has the tree's grouping keys
  (plus app and shadow, which the tree sums over), so the counts ride along.

## Should know

- Docs-impact of 527 on the root pages the hook names (ai-gateway, ai-use-register, catalogue, schema-ownership):
  none, none of them lists `llm_call_daily` columns.
