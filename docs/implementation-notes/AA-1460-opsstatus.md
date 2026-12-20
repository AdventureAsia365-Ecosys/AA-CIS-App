# AA-1460 (part 3) — status page "newest sample" reads without the sort spill

One of the four W52 DB review fixes (root audit `docs/audits/2026-12-20-S317-session/c43-w52/`, finding 4). The other
CIS parts ship in their own PRs with notes `AA-1460-jobcost.md` and `AA-1460-breaker.md`.

## Decisions

- **Skip scan + one probe per subject.** `store.LATEST_SQL` (newest `acp_shared.ops_sample` row per kind and subject
  since the history cut-off) used `DISTINCT ON (kind, subject) ... ORDER BY kind, subject, sampled_at DESC`. With the
  14-day window that sorts every sample of the asked kinds with its jsonb value (~44,000 rows): an external merge
  sort, ~92 % of the database's temp writes in W52 (6,363 calls, 71 ms mean). It now lists each kind's subjects with a
  recursive CTE over the index on `(kind, subject, sampled_at)` (one probe per subject) and reads each subject's
  newest sample since the cut-off with a `LATERAL ... ORDER BY sampled_at DESC LIMIT 1`. `external.LATEST_SQL`
  (`acp_shared.ops_external_check`, per source and target) gets the same shape on
  `ops_external_check_source_target_at_key`.
- **Same rows, same order.** A subject whose newest sample is older than the cut-off is still left out (CROSS JOIN
  LATERAL), a kind asked twice is deduplicated (`SELECT DISTINCT` over `unnest`), the result is ordered by kind,
  subject (source, target) as DISTINCT ON ordered it. The callers and the cut-off (`cis.ops.status_history_days`) are
  unchanged; the "or `since = fresh_since()`" option of the audit was not taken because it would change what the
  page shows for a subject that went quiet.
- **No migration, no index.** Both unique indexes already exist.

## Changed

- `api/services/ops_status/store.py`, `api/services/ops_status/external.py`: `LATEST_SQL`.
- `tests/unit/test_aa1142_external_worker.py`: its fake pool told the latest read apart by the text "DISTINCT ON";
  it now compares with `external.LATEST_SQL`.
- `tests/integration/test_aa1460_ops_latest_db.py`: new; compares both statements with the DISTINCT ON reference
  over several kinds / sources / cut-offs and checks the plan has no Unique-over-sort step.

## Tradeoffs

- The skip scan visits every subject ever sampled for the kind (retention bounds that to a few dozen); a subject
  without a recent sample costs one extra index probe.

## Should know

- EXPLAIN (ANALYZE, BUFFERS) on a throwaway PostgreSQL 16 (work_mem 4 MB as on RDS), 101,102 synthetic samples
  (13 subjects, 27 days at 5 minutes, ~420-byte jsonb), kinds `ecs_service` + `app_health`, 14 days: before
  72.3 ms, 7,595 buffers, temp written 2,746 blocks (external merge, 21.9 MB); after 1.4 ms, 169 buffers, no temp.
  External checks (23,056 rows, two sources): 17.5 ms / 367 buffers / 2.8 MB in-memory sort before, 0.6 ms /
  199 buffers after.
