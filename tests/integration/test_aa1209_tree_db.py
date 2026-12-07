"""AA-1209 (S307, C4.3 W50 finding 2) against real Postgres: the External Spend tree statement
(``api/services/llm_usage_tree.TREE_SQL``, the router's ``_TREE_SQL``) returns the same rows in the same order as the
statement before S307 (kept verbatim below), and no sort or aggregate node of its plan carries ``quality_signal``.

Invented values only, fixture days in March 2021, tenants ``0aa12090-…``. Each test empties the ledger inside its own
transaction, which is rolled back.
"""
import json
import os
import sys
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402

from api.routers import admin_llm_ops  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
UTC = timezone.utc
STAGE = "aa1209_tree_probe"
INTERNAL = "00000000-0000-0000-0000-000000000001"
TENANT = "0aa12090-0000-4000-8000-000000000001"
OTHER = "0aa12090-0000-4000-8000-000000000002"
THIRD = "0aa12090-0000-4000-8000-000000000003"
D = [date(2021, 3, 10) + timedelta(days=i) for i in range(11)]

# The statement before AA-1209 (api/routers/admin_llm_ops.py up to S306), verbatim: the parity reference.
OLD_TREE_SQL = """
    SELECT
        -- AA-702: internal work is logged both as NULL and as the aa_internal UUID; fold them into
        -- one NULL key so External Spend shows one "aa_internal" row, not two.
        NULLIF(l.tenant_id, '00000000-0000-0000-0000-000000000001'::uuid)::text AS tenant_id,
        COALESCE(t.slug, 'aa_internal') AS tenant_label,
        l.model, l.stage, l.role,
        -- AA-617: account (acc2/acc3, NULL for OpenAI/legacy; older rows may hold the AA-998
        -- retired fallback account) + provider so the tree can split satellite spend per account,
        -- which l.model alone can't (model no longer carries
        -- the "satellite-" prefix). COALESCE keeps legacy NULL rows grouped under a visible label.
        COALESCE(l.account, 'unknown') AS account,
        COALESCE(l.provider, 'unknown') AS provider,
        COUNT(*) FILTER (WHERE l.fallback_used) AS fallback_count,
        COUNT(*) AS call_count,
        COALESCE(SUM(l.cost_usd), 0)::float AS total_cost_usd,
        -- AA-622: token totals so the External Spend UI can show cost/1K-token per model
        -- (the standard unit for "is this model expensive per unit of work"). Only /calls had
        -- per-call tokens before; the tree never rolled them up.
        COALESCE(SUM(l.tokens_in), 0)  AS tokens_in_total,
        COALESCE(SUM(l.tokens_out), 0) AS tokens_out_total,
        -- "ok" = any of the boolean-shaped success keys this task's 16 stages actually log
        -- (see docs/implementation-notes/AA-518.md's per-stage quality_signal table) — a
        -- generic OR across all of them since different stages name their own signal
        -- differently (judge stages: "passed"; heuristic stages: "landed_in_clamp"/
        -- "meta_landed_in_band"/"required_markers_present"/"produced_statement"/"json_parsed";
        -- brand_audit: status='pass').
        COUNT(*) FILTER (WHERE
            (l.quality_signal->>'passed') = 'true'
            OR (l.quality_signal->>'landed_in_clamp') = 'true'
            OR (l.quality_signal->>'meta_landed_in_band') = 'true'
            OR (l.quality_signal->>'required_markers_present') = 'true'
            OR (l.quality_signal->>'produced_statement') = 'true'
            OR (l.quality_signal->>'json_parsed') = 'true'
            OR (l.quality_signal->>'output_parsed') = 'true'
            OR (l.quality_signal->>'status') = 'pass'
        ) AS ok_count,
        COUNT(*) FILTER (WHERE
            l.quality_signal ? 'passed' OR l.quality_signal ? 'landed_in_clamp'
            OR l.quality_signal ? 'meta_landed_in_band' OR l.quality_signal ? 'required_markers_present'
            OR l.quality_signal ? 'produced_statement' OR l.quality_signal ? 'json_parsed'
            OR l.quality_signal ? 'output_parsed' OR l.quality_signal ? 'status'
        ) AS ok_eligible_count,
        AVG((l.quality_signal->>'atoms_extracted')::numeric) AS avg_atoms_extracted,
        AVG((l.quality_signal->>'output_len_chars')::numeric) AS avg_output_len_chars,
        -- AA-493: how many of this branch's calls were cut off at the token limit rather than
        -- finishing normally — the whole point of persisting stop_reason. NULL stop_reason
        -- (any row written before migration 141, or a call site not yet threaded through) is
        -- correctly excluded here, not counted as truncated.
        COUNT(*) FILTER (WHERE l.stop_reason = 'max_tokens') AS truncated_count,
        MAX(l.created_at) AS last_call_at
    FROM shared.llm_call_log l
    LEFT JOIN shared.tenants t
           ON t.tenant_id = NULLIF(l.tenant_id, '00000000-0000-0000-0000-000000000001'::uuid)
    WHERE l.created_at >= $1 AND l.created_at < $2
    GROUP BY 1, t.slug, l.model, l.stage, l.role, l.account, l.provider
    ORDER BY tenant_label, l.account, l.model, l.stage
"""


def _at(day: date, h=0, m=0, s=0, us=0) -> datetime:
    return datetime(day.year, day.month, day.day, h, m, s, us, tzinfo=UTC)


@pytest_asyncio.fixture
async def conn():
    c = await asyncpg.connect(DSN)
    tr = c.transaction()
    await tr.start()
    try:
        await c.execute("DELETE FROM shared.llm_call_log")
        for tid, slug in ((INTERNAL, "aa1209-internal"), (TENANT, "aa1209-tenant"), (OTHER, "aa1209-other"),
                          (THIRD, "aa1209-third")):
            await c.execute("INSERT INTO shared.tenants (tenant_id, name, slug, posts_per_week) "
                            "VALUES ($1, $2, $3, 3) ON CONFLICT (tenant_id) DO NOTHING", tid, slug, slug)
        yield c
    finally:
        await tr.rollback()
        await c.close()


async def _log(c, when: datetime, cost, *, tenant=None, provider="bedrock", account="acc1", model="m-a",
               stage=STAGE, role="writer", qs=None, fallback=False, stop=None, tokens=(10, 5)):
    await c.execute(
        "INSERT INTO shared.llm_call_log (id, tenant_id, stage, role, model, tokens_in, tokens_out, cost_usd, "
        "quality_signal, created_at, provider, account, fallback_used, stop_reason, app, status, latency_ms) "
        "VALUES ($1, $2::uuid, $3, $4, $5, $6, $7, $8, $9::jsonb, $10, $11, $12, $13, $14, 'cis', 'ok', 900)",
        uuid.uuid4(), tenant, stage, role, model, tokens[0], tokens[1], cost, json.dumps(qs or {}), when, provider,
        account, fallback, stop)


# ── External Spend tree ───────────────────────────────────────────────────────────────────────────────────────────

async def _tree_ledger(c):
    signals = (
        {"passed": True, "atoms_extracted": 7, "output_len_chars": 1200},
        {"passed": False, "atoms_extracted": 3},
        {"json_parsed": True, "output_len_chars": 800},
        {"status": "pass"}, {"status": "fail"}, {"landed_in_clamp": "true"}, {"app": "cis"}, {},
        {"output_parsed": True, "produced_statement": False, "meta_landed_in_band": True},
        {"required_markers_present": True, "atoms_extracted": 0.5},
    )
    i = 0
    for day in D[2:8]:
        for tenant in (TENANT, OTHER, THIRD, INTERNAL, None):
            for model, stage, role, account, provider in (
                    ("m-a", "s1", "writer", "acc1", "bedrock"), ("m-b", "s2", "judge", None, "anthropic"),
                    ("m-b", "s2", "judge", "unknown", "anthropic"), ("m-c", "s3", "validate", "acc3", None)):
                i += 1
                await _log(c, _at(day, i % 24, i % 60), Decimal(i) / 1000, tenant=tenant, model=model, stage=stage,
                           role=role, account=account, provider=provider, qs=signals[i % len(signals)],
                           fallback=(i % 7 == 0), stop=("max_tokens" if i % 5 == 0 else None), tokens=(i, i // 2))


def _rows(rows):
    return [dict(r) for r in rows]


@pytest.mark.asyncio
async def test_tree_returns_the_same_rows_in_the_same_order(conn):
    await _tree_ledger(conn)
    for since, until in ((_at(D[0]), _at(D[-1])), (_at(D[3], 12), _at(D[6], 6)), (_at(D[9]), _at(D[10]))):
        old = _rows(await conn.fetch(OLD_TREE_SQL, since, until))
        new = _rows(await conn.fetch(admin_llm_ops._TREE_SQL, since, until))
        assert len(old) == len(new) and all(list(o) == list(n) for o, n in zip(old, new))  # same columns, in order
        key = lambda r: (r["tenant_label"], r["account"], r["model"], r["stage"])  # noqa: E731 — the ORDER BY
        # Only the ORDER BY keys are compared position by position: rows tied on them (role, provider, tenant_id
        # differ) may come in any order in either statement, so the full rows are compared as sorted lists below.
        assert [key(r) for r in new] == [key(r) for r in old]
        tie = lambda r: (r["tenant_id"] or "", r["role"], r["provider"], str(r["last_call_at"]))  # noqa: E731
        assert sorted(old, key=lambda r: (key(r), tie(r))) == sorted(new, key=lambda r: (key(r), tie(r)))
    assert len(new) == 0 and len(old) == 0
    rows = _rows(await conn.fetch(admin_llm_ops._TREE_SQL, _at(D[0]), _at(D[-1])))
    labels = {r["tenant_label"] for r in rows}
    assert {"aa1209-tenant", "aa1209-other", "aa_internal"} <= labels
    assert not any(r["tenant_id"] == INTERNAL for r in rows)                    # folded into the NULL key
    assert sum(1 for r in rows if r["account"] == "unknown" and r["tenant_label"] == "aa1209-tenant"
               and r["model"] == "m-b") == 2                                    # NULL and 'unknown' stay two groups


@pytest.mark.asyncio
async def test_tree_sort_and_aggregate_never_carry_quality_signal(conn):
    await _tree_ledger(conn)
    plan = json.loads(await conn.fetchval("EXPLAIN (VERBOSE, COSTS OFF, FORMAT JSON) " + admin_llm_ops._TREE_SQL,
                                          _at(D[0]), _at(D[-1])))

    def walk(node):
        yield node
        for child in node.get("Plans", []):
            yield from walk(child)

    nodes = list(walk(plan[0]["Plan"]))
    assert any(n["Node Type"] == "Aggregate" for n in nodes)
    for n in nodes:
        if n["Node Type"] in ("Sort", "Aggregate", "Incremental Sort", "Gather Merge"):
            assert not any("quality_signal" in o for o in n.get("Output", [])), n["Node Type"]
