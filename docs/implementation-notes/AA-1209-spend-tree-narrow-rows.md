# AA-1209 (S307) — External Spend tree: aggregate narrow per-call rows

Source: the weekly DB review C4.3 W50 (root `docs/audits/2026-12-07-S307-session/c43-w50/`, finding 2). The External
Spend tree (`GET /admin/llm-usage/tree`, `_TREE_SQL`) was the slowest CIS admin read of the week: mean 768 ms, p95 about
1.5 s, about 41 MB of temp per call (91 % of `cis_app`'s temp writes). Epic AA-1209 ("act on what we measure").
The Tenant 360 and Jev spend reads of the same finding ship separately (branch `s307/perf-cis-crm-bk-1-cis-cost-rollup`,
note `AA-1209-cost-rollup-reads.md`).

## Decisions

- **No rollup for the tree (yet).** The tree shows quality counts, averages of `quality_signal` numbers, the truncated
  count and the last call time per branch; `shared.llm_call_daily` has none of them, and the lane allowed no migration
  except for an index.
- **Narrow rows before the GROUP BY.** One row per call with its `quality_signal` read once into booleans and numbers,
  `OFFSET 0` so the planner does not flatten that level back into the aggregate, then the GROUP BY, then the tenant
  label join. The sort under the aggregate no longer carries every row's whole `quality_signal`.
- **Ships only on a Dev win.** `OFFSET 0` also turns off the parallel sequential scan. On the local 541k-row stand-in
  (fast CPU, warm cache) the new statement is slower; on Dev the old one reads about 10,000 blocks from disk and spills
  to temp per call, so the Dev measurement (`measure_cis_cost_reads.py`, row "external spend tree 30d") decides. This
  is why it is its own PR: the CIS merge queue squashes a PR into one commit.
- **Statement moved to `api/services/llm_usage_tree.py`** for the code-health file-size ratchet of
  `api/routers/admin_llm_ops.py`; the router keeps `_TREE_SQL` as an alias, so callers and tests are unchanged.

## Changed

- `api/services/llm_usage_tree.py` (new, `TREE_SQL`), `api/routers/admin_llm_ops.py` (`_TREE_SQL` alias).
- `tests/integration/test_aa1209_tree_db.py` (new): the old statement verbatim against the new one over three windows
  (same columns, same ORDER BY key sequence, same rows as sorted lists), and a plan check that no Sort, Aggregate or
  Gather Merge node outputs `quality_signal`.
- `tests/unit/test_aa702_admin_audit_fixes.py`: SQL-shape pins follow the new text.

## Tradeoffs

- **Local stand-in (one run each, jit off):** temp 7,200 → 2,100 blocks written (14,400 → 4,200 read + written), shared
  buffers 28,500 → 9,200 (the scan becomes a `created_at` index range), time about 170 → 240–275 ms across runs (no
  parallel workers). The local numbers are a plan sanity check, not the target: Dev reads from disk where the stand-in
  hits cache.
- A rollup with quality counts would make the tree fast for good, but needs a migration and a second invariant; left for
  a later issue if this rewrite is not enough.

## Should know

- Rows tied on the ORDER BY (`tenant_label, account, model, stage`) but differing in role, provider or tenant id come in
  any order, in the old statement and the new one alike; the UI groups them itself. The parity test compares those
  rows as sorted lists, only the ORDER BY keys position by position.
- If the Dev row "external spend tree 30d" is not faster, close this PR and keep the finding open under AA-1209 (next
  option: a quality-aware daily rollup).
