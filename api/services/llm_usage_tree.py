"""AA-1209 (S308, C4.3 W50 finding 2) — the External Spend tree (GET /admin/llm-usage/tree): closed days from the daily
rollup, the rest from the raw ledger.

The tree's raw statement (``admin_llm_ops._TREE_SQL``) grouped 30 days of shared.llm_call_log rows and read every row's
quality_signal: mean 768 ms, p95 about 1.5 s and about 41 MB of temp per call in W50. Since CIS 527 the daily rollup
shared.llm_call_daily keeps the tree's counts and sums per rollup row (ok, ok-eligible, truncated, the atoms and output
length sums and counts, the last call), written by services/retention/rollups.py with the same SQL fragments as the
raw branch below. ``read_tree`` plans with api/services/llm_cost_split.py: nothing rolled in the window (or 527 not
applied) runs ``_TREE_SQL`` verbatim; otherwise the rolled days come from the rollup and the rest from the ledger,
added per branch. Same rows, columns and order as ``_TREE_SQL`` (tests/integration/test_aa1209_cost_rollup_reads_db.py
compares them); the averages are sum / count, equal to AVG over the same rows.
"""
from __future__ import annotations

from datetime import datetime

from api.services import llm_cost_split as split
from services.retention import rollups

INTERNAL_UUID = "00000000-0000-0000-0000-000000000001"

_ATOMS = rollups.tree_number_sql("atoms_extracted")
_OUT_LEN = rollups.tree_number_sql("output_len_chars")

# One raw branch per source: rows of the ledger restricted by {where} (and {join} for the index ranges), grouped by
# the tree's keys before the union, so the outer GROUP BY adds a few hundred rows, not every call.
_RAW = f"""
        SELECT NULLIF(l.tenant_id, '{INTERNAL_UUID}'::uuid) AS tenant_key,
               l.model, l.stage, l.role, l.account, l.provider,
               COUNT(*) FILTER (WHERE l.fallback_used) AS fallback_count,
               COUNT(*) AS call_count,
               SUM(l.cost_usd) AS cost_usd,
               SUM(l.tokens_in) AS tokens_in,
               SUM(l.tokens_out) AS tokens_out,
               COUNT(*) FILTER (WHERE {rollups.TREE_OK_SQL}) AS ok_count,
               COUNT(*) FILTER (WHERE {rollups.TREE_OK_ELIGIBLE_SQL}) AS ok_eligible_count,
               SUM({_ATOMS}) AS atoms_sum, COUNT({_ATOMS}) AS atoms_count,
               SUM({_OUT_LEN}) AS out_len_sum, COUNT({_OUT_LEN}) AS out_len_count,
               COUNT(*) FILTER (WHERE l.stop_reason = 'max_tokens') AS truncated_count,
               MAX(l.created_at) AS last_call_at
          FROM {{source}}
         GROUP BY 1, 2, 3, 4, 5, 6"""
# Index ranges: one LATERAL group-by per range, so each range is a created_at index range (a plain JOIN of the ranges
# onto the ledger let the planner seq-scan every row with the ranges as a join filter).
_SRC_RANGE = ("shared.llm_call_log l\n"
              "         WHERE l.created_at >= g.lo AND l.created_at < g.hi")
_RANGES = ("\n        SELECT r.* FROM unnest({lo}::timestamptz[], {hi}::timestamptz[]) g(lo, hi)\n"
           "         CROSS JOIN LATERAL (" + _RAW.format(source=_SRC_RANGE) + "\n        ) r")
_SRC_SCAN = ("shared.llm_call_log l\n"
             "         WHERE l.created_at >= {s} AND l.created_at < {u}\n"
             "           AND NOT (l.created_at >= {a} AND l.created_at < {b})")
_ROLLED = f"""
        SELECT NULLIF(d.tenant_id, '{INTERNAL_UUID}'::uuid) AS tenant_key,
               d.model, d.stage, d.role, d.account, d.provider,
               d.fallback_calls AS fallback_count, d.calls AS call_count, d.cost_usd,
               d.tokens_in, d.tokens_out,
               d.ok_calls AS ok_count, d.ok_eligible_calls AS ok_eligible_count,
               d.atoms_extracted_sum AS atoms_sum, d.atoms_extracted_count AS atoms_count,
               d.output_len_chars_sum AS out_len_sum, d.output_len_chars_count AS out_len_count,
               d.truncated_calls AS truncated_count, d.last_call_at
          FROM shared.llm_call_daily d
         WHERE d.day >= {{rf}} AND d.day <= {{rt}}"""
_OUTER = """
    SELECT x.tenant_key::text AS tenant_id,
           COALESCE(t.slug, 'aa_internal') AS tenant_label,
           x.model, x.stage, x.role,
           COALESCE(x.account, 'unknown') AS account,
           COALESCE(x.provider, 'unknown') AS provider,
           SUM(x.fallback_count)::bigint AS fallback_count,
           SUM(x.call_count)::bigint AS call_count,
           COALESCE(SUM(x.cost_usd), 0)::float AS total_cost_usd,
           COALESCE(SUM(x.tokens_in), 0)::bigint AS tokens_in_total,
           COALESCE(SUM(x.tokens_out), 0)::bigint AS tokens_out_total,
           SUM(x.ok_count)::bigint AS ok_count,
           SUM(x.ok_eligible_count)::bigint AS ok_eligible_count,
           SUM(x.atoms_sum) / NULLIF(SUM(x.atoms_count), 0) AS avg_atoms_extracted,
           SUM(x.out_len_sum) / NULLIF(SUM(x.out_len_count), 0) AS avg_output_len_chars,
           SUM(x.truncated_count)::bigint AS truncated_count,
           MAX(x.last_call_at) AS last_call_at
      FROM ({parts}
      ) x
      LEFT JOIN shared.tenants t ON t.tenant_id = x.tenant_key
     GROUP BY x.tenant_key, t.slug, x.model, x.stage, x.role, x.account, x.provider
     ORDER BY tenant_label, x.account, x.model, x.stage
"""


def _build(scan: bool) -> str:
    parts = [_ROLLED, _RANGES]
    if scan:
        parts.append(_RAW.format(source=_SRC_SCAN))
    sql = _OUTER.format(parts="\n        UNION ALL".join(parts))
    return sql.format(**split.placeholders(1, scan=scan))


TREE_SPLIT_SQL = _build(scan=False)
TREE_SPLIT_SCAN_SQL = _build(scan=True)

_tree_columns_seen = False


async def _tree_columns_ready(conn) -> bool:
    """CIS 527 applied? Cached once seen (columns are never dropped while this code runs)."""
    global _tree_columns_seen
    if not _tree_columns_seen:
        _tree_columns_seen = await rollups._tree_columns_ready(conn)
    return _tree_columns_seen


async def read_tree(conn, since: datetime, until: datetime, raw_sql: str) -> list:
    """The tree's rows over [since, until): ``raw_sql`` (the router's ``_TREE_SQL``) when nothing is rolled."""
    async with split.snapshot(conn):
        p = await split.load(conn, since, until) if await _tree_columns_ready(conn) else None
        if p is None:
            return await conn.fetch(raw_sql, since, until)
        if p.scan:
            return await conn.fetch(TREE_SPLIT_SCAN_SQL, *p.scan_args())
        return await conn.fetch(TREE_SPLIT_SQL, *p.range_args())


def branch(row) -> dict:
    """One tree row as the route returns it: JSON-ready timestamp and averages, plus the ok rate."""
    d = dict(row)
    d["last_call_at"] = d["last_call_at"].isoformat() if d["last_call_at"] else None
    d["avg_atoms_extracted"] = float(d["avg_atoms_extracted"]) if d["avg_atoms_extracted"] is not None else None
    d["avg_output_len_chars"] = float(d["avg_output_len_chars"]) if d["avg_output_len_chars"] is not None else None
    d["ok_rate"] = (d["ok_count"] / d["ok_eligible_count"]) if d["ok_eligible_count"] else None
    return d
