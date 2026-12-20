"""AA-1460 (C4.3 W52) — the status page's "newest sample per subject" reads on a real Postgres. Both LATEST_SQL
statements (api/services/ops_status/store.py over acp_shared.ops_sample, external.py over
acp_shared.ops_external_check) now walk the unique index per subject instead of sorting the history window with
DISTINCT ON. They must return exactly the rows the DISTINCT ON statements returned (kept here as the reference): a
subject whose newest sample is older than the cut-off is left out, a later sample wins, a kind or source asked twice
or with no rows changes nothing, and the order is kind/subject (source/target). Invented subjects and hosts only; the
rows are removed by the test's own prefix."""
import json
import os
import sys
from datetime import datetime, timedelta, timezone

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402
from api.services.ops_status import external, store  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
NOW = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)

REF_SAMPLE_SQL = """
    SELECT DISTINCT ON (kind, subject) sampled_at, kind, subject, app, state, value
      FROM acp_shared.ops_sample
     WHERE kind = ANY($1::text[]) AND sampled_at >= $2
     ORDER BY kind, subject, sampled_at DESC
"""
REF_EXTERNAL_SQL = """
    SELECT DISTINCT ON (source, target) source, checked_at, target, app, host, state, dns_ok, tls_ok, cert_not_after,
           http_status, latency_ms, error
      FROM acp_shared.ops_external_check
     WHERE checked_at >= $1 AND source = ANY($2::text[])
     ORDER BY source, target, checked_at DESC
"""


@pytest_asyncio.fixture
async def pool():
    p = await asyncpg.create_pool(DSN, min_size=1, max_size=2)
    try:
        await _seed(p)
        yield p
    finally:
        await p.execute("DELETE FROM acp_shared.ops_sample WHERE subject LIKE 'zz1460%'")
        await p.execute("DELETE FROM acp_shared.ops_external_check WHERE target LIKE 'zz1460%'")
        await p.close()


async def _seed(p: asyncpg.Pool) -> None:
    samples = []
    # every 30 minutes for 3 days, one state flip on the newest sample of each subject
    for kind, subject, app in (("ecs_service", "zz1460-api", "cis"), ("ecs_service", "zz1460-worker", "cis"),
                               ("app_health", "zz1460-web", "crm"), ("database", "zz1460-db", "shared")):
        for i in range(144):
            at = NOW - timedelta(minutes=30 * i)
            samples.append((at, kind, subject, app, "warn" if i == 0 else "ok", f'{{"tick": {i}}}'))
    # a subject that stopped reporting 10 days ago: left out of a 3-day cut-off, present in a 14-day one
    samples.append((NOW - timedelta(days=10), "ecs_service", "zz1460-retired", "cis", "down", '{"tick": -1}'))
    await p.executemany(
        "INSERT INTO acp_shared.ops_sample (sampled_at, kind, subject, app, state, value) "
        "VALUES ($1, $2, $3, $4, $5, $6::jsonb)", samples)
    checks = []
    for source, offset in (("worker", 0), ("github", 7)):
        for target in ("zz1460-api", "zz1460-admin", "zz1460-web"):
            for i in range(48):
                at = NOW - timedelta(minutes=60 * i, seconds=offset)
                checks.append((at, f"{target}-{source}", "cis", f"{target}.example.test", "ok" if i else "degraded",
                               200 if i else 503, 100 + i, source))
    checks.append((NOW - timedelta(days=9), "zz1460-gone-worker", "cis", "zz1460-gone.example.test", "down", None, None,
                   "worker"))
    await p.executemany(
        "INSERT INTO acp_shared.ops_external_check (checked_at, target, app, host, state, dns_ok, tls_ok, "
        "http_status, latency_ms, source) VALUES ($1, $2, $3, $4, $5, true, true, $6, $7, $8)", checks)


def _rows(rows) -> list[dict]:
    return [dict(r) for r in rows]


@pytest.mark.integration
@pytest.mark.asyncio
@pytest.mark.parametrize(("kinds", "days"), [
    (["ecs_service", "app_health"], 3),
    (["ecs_service", "app_health"], 14),
    (["database"], 3),
    (["ecs_service", "ecs_service", "queue"], 14),
    (["alarms"], 14),
    (["app_health", "database", "ecs_service"], 1),
])
async def test_latest_samples_match_distinct_on(pool, kinds, days):
    since = NOW - timedelta(days=days)
    new = _rows(await pool.fetch(store.LATEST_SQL, kinds, since))
    assert new == _rows(await pool.fetch(REF_SAMPLE_SQL, kinds, since))
    ours = {(r["kind"], r["subject"]): r for r in new if r["subject"].startswith("zz1460")}
    if "ecs_service" in kinds:
        assert ours[("ecs_service", "zz1460-api")]["sampled_at"] == NOW
        assert ours[("ecs_service", "zz1460-api")]["state"] == "warn"
        assert (("ecs_service", "zz1460-retired") in ours) is (days >= 10)


@pytest.mark.integration
@pytest.mark.asyncio
@pytest.mark.parametrize(("sources", "days"), [
    (["worker", "github"], 14),
    (["worker"], 1),
    (["github", "github"], 3),
    (["worker", "github"], 30),
])
async def test_latest_external_checks_match_distinct_on(pool, sources, days):
    since = NOW - timedelta(days=days)
    new = _rows(await pool.fetch(external.LATEST_SQL, since, sources))
    assert new == _rows(await pool.fetch(REF_EXTERNAL_SQL, since, sources))
    ours = {(r["source"], r["target"]): r for r in new if r["target"].startswith("zz1460")}
    if "worker" in sources:
        assert ours[("worker", "zz1460-api-worker")]["state"] == "degraded"
        assert (("worker", "zz1460-gone-worker") in ours) is (days >= 9)


@pytest.mark.integration
@pytest.mark.asyncio
async def test_latest_reads_write_no_temp_files(pool):
    """The W52 finding: DISTINCT ON sorted the window and spilled to disk. The new plan sorts only the result rows."""
    async with pool.acquire() as conn:
        plan = await conn.fetchval("EXPLAIN (FORMAT JSON) " + store.LATEST_SQL, ["ecs_service", "app_health"],
                                   NOW - timedelta(days=14))
    nodes, stack = [], [json.loads(plan)[0]["Plan"]]
    while stack:
        node = stack.pop()
        nodes.append(node)
        stack.extend(node.get("Plans", []))
    assert any("ops_sample_kind_subject" in (n.get("Index Name") or "") for n in nodes)
    # no sort over the samples themselves (the old DISTINCT ON sort key ended in sampled_at DESC)
    assert not any("sampled_at" in key for n in nodes for key in n.get("Sort Key", []))
