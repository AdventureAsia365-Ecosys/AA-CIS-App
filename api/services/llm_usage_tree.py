"""AA-505 — the External Spend tree statement (GET /admin/llm-usage/tree, api/routers/admin_llm_ops.py): Tenant ->
Model -> Stage cost and quality per branch over [$1, $2) of shared.llm_call_log.

AA-1209 (S307, C4.3 W50 finding 2): moved out of the router (code-health file size) and reshaped: one narrow row per
call (its quality_signal read once), then the GROUP BY, then the tenant label. The rows, columns and ORDER BY are the
statement's before S307 (tests/integration/test_aa1209_cost_rollup_reads_db.py compares them with the old text).
The tree has no rollup yet: shared.llm_call_daily has no quality counts, averages, truncated count or last call time.
"""
from __future__ import annotations

TREE_SQL = """
    SELECT
        -- AA-702: internal work is logged both as NULL and as the aa_internal UUID; fold them into
        -- one NULL key so External Spend shows one "aa_internal" row, not two.
        a.tenant_key::text AS tenant_id,
        COALESCE(t.slug, 'aa_internal') AS tenant_label,
        a.model, a.stage, a.role,
        -- AA-617: account (acc2/acc3, NULL for OpenAI/legacy; older rows may hold the AA-998
        -- retired fallback account) + provider so the tree can split satellite spend per account,
        -- which l.model alone can't (model no longer carries
        -- the "satellite-" prefix). COALESCE keeps legacy NULL rows grouped under a visible label.
        COALESCE(a.account, 'unknown') AS account,
        COALESCE(a.provider, 'unknown') AS provider,
        a.fallback_count, a.call_count, a.total_cost_usd, a.tokens_in_total, a.tokens_out_total,
        a.ok_count, a.ok_eligible_count, a.avg_atoms_extracted, a.avg_output_len_chars, a.truncated_count,
        a.last_call_at
    FROM (
        SELECT r.tenant_key, r.model, r.stage, r.role, r.account, r.provider,
               COUNT(*) FILTER (WHERE r.fallback_used) AS fallback_count,
               COUNT(*) AS call_count,
               COALESCE(SUM(r.cost_usd), 0)::float AS total_cost_usd,
               -- AA-622: token totals so the External Spend UI can show cost/1K-token per model
               -- (the standard unit for "is this model expensive per unit of work"). Only /calls had
               -- per-call tokens before; the tree never rolled them up.
               COALESCE(SUM(r.tokens_in), 0)  AS tokens_in_total,
               COALESCE(SUM(r.tokens_out), 0) AS tokens_out_total,
               COUNT(*) FILTER (WHERE r.ok) AS ok_count,
               COUNT(*) FILTER (WHERE r.ok_eligible) AS ok_eligible_count,
               AVG(r.atoms_extracted) AS avg_atoms_extracted,
               AVG(r.output_len_chars) AS avg_output_len_chars,
               -- AA-493: how many of this branch's calls were cut off at the token limit rather than
               -- finishing normally — the whole point of persisting stop_reason. NULL stop_reason
               -- (any row written before migration 141, or a call site not yet threaded through) is
               -- correctly excluded here, not counted as truncated.
               COUNT(*) FILTER (WHERE r.stop_reason = 'max_tokens') AS truncated_count,
               MAX(r.created_at) AS last_call_at
        FROM (
            -- AA-1209 (S307, C4.3 W50 finding 2): one narrow row per call, its quality_signal read once here.
            -- OFFSET 0 keeps this level from being flattened into the GROUP BY: flattened, the sort under the
            -- aggregate carried every row's whole quality_signal and spilled ~41 MB to temp per call (the
            -- External Spend tree was 91 % of cis_app's temp writes in W50). Same rows, same groups, same sums.
            SELECT NULLIF(l.tenant_id, '00000000-0000-0000-0000-000000000001'::uuid) AS tenant_key,
                   l.model, l.stage, l.role, l.account, l.provider, l.fallback_used, l.cost_usd,
                   l.tokens_in, l.tokens_out, l.stop_reason, l.created_at,
                   -- "ok" = any of the boolean-shaped success keys this task's 16 stages actually log
                   -- (see docs/implementation-notes/AA-518.md's per-stage quality_signal table) — a
                   -- generic OR across all of them since different stages name their own signal
                   -- differently (judge stages: "passed"; heuristic stages: "landed_in_clamp"/
                   -- "meta_landed_in_band"/"required_markers_present"/"produced_statement"/"json_parsed";
                   -- brand_audit: status='pass').
                   ((l.quality_signal->>'passed') = 'true'
                    OR (l.quality_signal->>'landed_in_clamp') = 'true'
                    OR (l.quality_signal->>'meta_landed_in_band') = 'true'
                    OR (l.quality_signal->>'required_markers_present') = 'true'
                    OR (l.quality_signal->>'produced_statement') = 'true'
                    OR (l.quality_signal->>'json_parsed') = 'true'
                    OR (l.quality_signal->>'output_parsed') = 'true'
                    OR (l.quality_signal->>'status') = 'pass') AS ok,
                   (l.quality_signal ? 'passed' OR l.quality_signal ? 'landed_in_clamp'
                    OR l.quality_signal ? 'meta_landed_in_band' OR l.quality_signal ? 'required_markers_present'
                    OR l.quality_signal ? 'produced_statement' OR l.quality_signal ? 'json_parsed'
                    OR l.quality_signal ? 'output_parsed' OR l.quality_signal ? 'status') AS ok_eligible,
                   (l.quality_signal->>'atoms_extracted')::numeric AS atoms_extracted,
                   (l.quality_signal->>'output_len_chars')::numeric AS output_len_chars
            FROM shared.llm_call_log l
            WHERE l.created_at >= $1 AND l.created_at < $2
            OFFSET 0
        ) r
        GROUP BY r.tenant_key, r.model, r.stage, r.role, r.account, r.provider
    ) a
    LEFT JOIN shared.tenants t ON t.tenant_id = a.tenant_key
    ORDER BY tenant_label, a.account, a.model, a.stage
"""
