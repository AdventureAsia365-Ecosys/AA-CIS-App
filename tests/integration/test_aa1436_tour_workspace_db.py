"""AA-1436 — the tour workspace on the migrated test DB.

1. Every one-tour statement of the "missing data" list (the data coverage page's statements narrowed to one catalog
   key, api/services/data_coverage/tour.py) runs as ``cis_app``.
2. Three seeded synthetic live tours (invented names): for every per-tour row, the page's ``missing`` equals the sum of
   the per-tour ``missing`` over the live keys, so the workspace list says exactly what the data coverage page says.
3. The workspace read itself on a seeded tour: the response shape, and 404 for an unknown key.

Harness, stand-ins and the rolled-back transaction: tests/integration/test_aa992_data_coverage_sql.py. The page
side of 2 runs the page's own source functions (sources.run_source) on the same connection.
"""
from __future__ import annotations

import json
import os
import sys
import uuid
from contextlib import asynccontextmanager

import asyncpg
import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.insert(0, os.path.dirname(__file__))
from test_aa992_data_coverage_sql import (  # noqa: E402,F401 — conn is the fixture
    _missing_vector_relation, _NoTx, _run_as, conn,
)

import api.services.data_coverage.build as b  # noqa: E402
from api.services import tour_workspace as TW  # noqa: E402
from api.services import tour_workspace_waiting as WT  # noqa: E402
from api.services.data_coverage import sources as src  # noqa: E402
from api.services.data_coverage import tour as T  # noqa: E402
from api.services.data_coverage.defs import MASTER_TENANT  # noqa: E402

BATCH_ID = "00000000-0000-0000-0000-000000000002"
KEY = "6b0f4c1e-1436-4a00-9000-00000000aa09"
LIVE_KEYS = f"WITH {T.LIVE} SELECT DISTINCT source_key FROM live"


class _Pool:
    """The test connection as a pool, one savepoint per acquire, as the connecting (owner) role: the replay has no
    Dev grant set for cis_app (CIS 244 skipped), so seeded rows are read as the owner here; the statements themselves
    run as cis_app in test_one_tour_statement_runs_as_cis_app."""

    def __init__(self, c):
        self.c = c

    @asynccontextmanager
    async def acquire(self, timeout=None):
        async with self.c.transaction():
            yield _NoTx(self.c)


@pytest.mark.asyncio
@pytest.mark.parametrize("name", sorted(T.TOUR_SOURCES))
async def test_one_tour_statement_runs_as_cis_app(conn, name):  # noqa: F811 — the imported fixture
    sql, extra = T.TOUR_SOURCES[name]
    try:
        rows = await _run_as(conn, "cis_app", T.one_tour(sql, 2 + len(extra)), (MASTER_TENANT, *extra, KEY))
    except asyncpg.exceptions.UndefinedTableError as e:
        missing = await _missing_vector_relation(conn, e)
        if missing:
            pytest.skip(f"pgvector-only relation absent from this test DB: {missing}")
        raise
    assert len(rows) == 1


WORKSPACE_STATEMENTS = [("TOUR", TW.TOUR_SQL, (KEY, MASTER_TENANT)), ("PLACES", TW.PLACES_SQL, (KEY,)),
                        ("BUILD", TW.BUILD_SQL, (KEY,)), ("VERSIONS", TW.VERSIONS_SQL, (KEY, MASTER_TENANT)),
                        ("REVIEWS", TW.REVIEWS_SQL, (KEY,)), ("LIFECYCLE", TW.LIFECYCLE_SQL, (KEY,)),
                        ("PENDING", WT.PENDING_SQL, (KEY, MASTER_TENANT)),
                        ("DRAFT", WT.DRAFT_SQL, (KEY, MASTER_TENANT))]


@pytest.mark.asyncio
@pytest.mark.parametrize("name,sql,args", WORKSPACE_STATEMENTS, ids=[s[0] for s in WORKSPACE_STATEMENTS])
async def test_workspace_statement_runs_as_cis_app(conn, name, sql, args):  # noqa: F811 — the imported fixture
    try:
        await _run_as(conn, "cis_app", sql, args)
    except asyncpg.exceptions.UndefinedTableError as e:
        missing = await _missing_vector_relation(conn, e)
        if missing:
            pytest.skip(f"pgvector-only relation absent from this test DB: {missing}")
        raise


async def _tour(c, name: str, *, seo: bool) -> str:
    tour_id = str(uuid.uuid4())
    await c.execute("INSERT INTO silver_aa_internal.raw_tours (tour_id, tenant_id, batch_id, src_name, country, "
                    "duration, source_status, src_itineraries) VALUES ($1, $2, $3, $4, 'Vietnam', '3 days', "
                    "'active', 'Day 1 — Velmora\nWalk.')", tour_id, MASTER_TENANT, BATCH_ID, name)
    await c.execute("INSERT INTO gold_aa_internal.published_tours (tour_id, generated_content_id, tenant_id, aa_name, "
                    "aa_summary, aa_highlights, aa_itineraries, master_status, published_at) VALUES ($1, $2, $3, $4, "
                    "'S', '[]'::jsonb, 'Day 1 — Velmora\nWalk.\n\nDay 2 — Orsk\nBoat.', 'active', now())",
                    tour_id, uuid.uuid4(), MASTER_TENANT, name)
    if seo:
        await c.execute("INSERT INTO silver_aa_internal.seo_context (tour_id, tenant_id, keyword_search, "
                        "keyword_ideas, people_also_ask, related_keywords, cache_key, provider, fetched_at) "
                        "VALUES ($1, $2, $3, '[]'::jsonb, $4::jsonb, '[]'::jsonb, $5, 'dataforseo', now())",
                        tour_id, MASTER_TENANT, name.lower(), json.dumps(["Is the Velmora walk easy?"]),
                        f"seo:{name.lower()}:2840:ideas_v3")
    return tour_id


async def _seed_three(c) -> list[str]:
    tag = uuid.uuid4().hex[:6]
    return [await _tour(c, f"AA1436 {tag} Velmora Lakes", seo=True),
            await _tour(c, f"AA1436 {tag} Orsk Ridge", seo=False),
            await _tour(c, f"AA1436 {tag} Tamsk Valley", seo=True)]


@pytest.mark.asyncio
async def test_page_missing_is_the_sum_of_the_per_tour_missing(conn, monkeypatch):  # noqa: F811 — the imported fixture
    monkeypatch.setattr(src, "CIS_CONCURRENCY", 1)
    await _seed_three(conn)
    pool = _Pool(conn)
    ctx = src.Ctx(pool)
    page = {name: await src.run_source(name, ctx, "fast") for name in T.TOUR_SOURCES}
    keys = [r["source_key"] for r in await conn.fetch(LIVE_KEYS, MASTER_TENANT)]
    assert len(keys) >= 3
    per_tour = [T.gaps_of(await T.tour_sources(pool, k)) for k in keys]
    as_of = {"fast": "2026-12-20T00:00:00+00:00"}
    compared = 0
    for row in T.ROWS:
        p = b.evaluate(row, page, as_of)
        if p["status"] == "na":   # a pgvector-only source on this DB: both sides are n/a
            assert all(next(r for r in g["rows"] if r["id"] == row.id)["status"] == "na" for g in per_tour)
            continue
        total = sum(next(r for r in g["rows"] if r["id"] == row.id)["missing"] for g in per_tour)
        assert total == p["missing"], row.id
        compared += 1
    assert compared >= 8   # master, seo, atoms, rank, route rows at least


@pytest.mark.asyncio
async def test_the_seeded_tours_differ_where_seeded(conn, monkeypatch):  # noqa: F811 — the imported fixture
    monkeypatch.setattr(src, "CIS_CONCURRENCY", 1)
    ids = await _seed_three(conn)
    pool = _Pool(conn)
    keys = [await conn.fetchval("SELECT source_key FROM silver_aa_internal.raw_tours WHERE tour_id = $1::uuid", i)
            for i in ids]
    lists = [{i["id"] for i in T.gaps_of(await T.tour_sources(pool, k))["items"]} for k in keys]
    assert "seo.with_row" not in lists[0] and "seo.with_row" in lists[1] and "seo.with_row" not in lists[2]
    assert all("atoms.tours" in s for s in lists)   # no atoms seeded


@pytest.mark.asyncio
async def test_workspace_of_a_seeded_tour(conn, monkeypatch):  # noqa: F811 — the imported fixture
    monkeypatch.setattr(src, "CIS_CONCURRENCY", 1)
    ids = await _seed_three(conn)
    key = await conn.fetchval("SELECT source_key FROM silver_aa_internal.raw_tours WHERE tour_id = $1::uuid", ids[1])
    pool = _Pool(conn)
    out = await TW.build_workspace(pool, key, reference_price_read=True, visible=frozenset())
    assert out["summary"]["catalog_key"] == key and out["summary"]["state"] == "live"
    assert [d["day"] for d in out["days"]["days"]] == [1, 2]
    assert out["history"]["available"] and out["history"]["versions"] == []
    assert out["missing"]["available"] and out["missing"]["live"] is True
    assert "seo.with_row" in {i["id"] for i in out["missing"]["items"]}
    by_id = await TW.build_workspace(pool, ids[1], reference_price_read=True, visible=frozenset())
    assert by_id["summary"]["catalog_key"] == key
    with pytest.raises(TW.TourNotFound):
        await TW.build_workspace(pool, str(uuid.uuid4()), reference_price_read=True)


@pytest.mark.asyncio
async def test_the_tour_id_of_a_deleted_older_version_opens_the_live_version(conn, monkeypatch):  # noqa: F811
    """S317 post-deploy Visual: Master content linked the tour_id of an older, soft-deleted source version (404)."""
    monkeypatch.setattr(src, "CIS_CONCURRENCY", 1)
    ids = await _seed_three(conn)
    key = await conn.fetchval("SELECT source_key FROM silver_aa_internal.raw_tours WHERE tour_id = $1::uuid", ids[1])
    await conn.execute("UPDATE silver_aa_internal.raw_tours SET deleted_at = now() WHERE tour_id = $1::uuid", ids[1])
    newer = await conn.fetchval(
        "INSERT INTO silver_aa_internal.raw_tours (tour_id, tenant_id, batch_id, src_name, country, duration, "
        "source_status, src_itineraries, source_group_id, source_version) "
        "SELECT gen_random_uuid(), tenant_id, batch_id, src_name, country, duration, 'active', src_itineraries, "
        "$2::uuid, source_version + 1 FROM silver_aa_internal.raw_tours WHERE tour_id = $1::uuid "
        "RETURNING tour_id::text", ids[1], key)
    out = await TW.build_workspace(_Pool(conn), ids[1], reference_price_read=True, visible=frozenset())
    assert out["summary"]["catalog_key"] == key and out["summary"]["tour_id"] == newer


@pytest.mark.asyncio
async def test_a_taken_down_tour_with_no_live_source_opens_as_retired(conn, monkeypatch):  # noqa: F811
    """S317 post-deploy Visual: Master content lists a tour taken down (master inactive) whose only source version is
    soft-deleted; the workspace opens it read-only as retired instead of 404."""
    monkeypatch.setattr(src, "CIS_CONCURRENCY", 1)
    ids = await _seed_three(conn)
    await conn.execute("UPDATE silver_aa_internal.raw_tours SET deleted_at = now() WHERE tour_id = $1::uuid", ids[2])
    await conn.execute("UPDATE gold_aa_internal.published_tours SET master_status = 'inactive' WHERE tour_id = $1::uuid",
                       ids[2])
    out = await TW.build_workspace(_Pool(conn), ids[2], reference_price_read=True, visible=frozenset())
    assert out["summary"]["tour_id"] == ids[2] and out["summary"]["state"] == "retired"


@pytest.mark.asyncio
async def test_a_waiting_review_names_who_started_it(conn, monkeypatch):  # noqa: F811 — the imported fixture
    """AA-1304: the newest rewrite job of this tour queued before the review row; a later job and another tour's job
    never count."""
    monkeypatch.setattr(src, "CIS_CONCURRENCY", 1)
    tid = await _tour(conn, "AA1304 Velmora Lakes", seo=False)
    lan = await conn.fetchval("INSERT INTO shared.admin_users (username, display_name, role) VALUES "
                              "('aa1304-lan', 'Lan Vo', 'content') RETURNING id::text")
    version = await conn.fetchval(
        "INSERT INTO silver_aa_internal.generated_content (tour_id, tenant_id, version_num, aa_name, status) VALUES "
        "($1::uuid, $2::uuid, 4, 'AA1304 Velmora Lakes', 'hitl') RETURNING id::text", tid, MASTER_TENANT)
    for tour, by, ago in ((tid, f"admin:{lan}", 60), (tid, "admin:nobody", 120), (tid, "admin:later", -60),
                          (str(uuid.uuid4()), "admin:other", 30)):
        await conn.execute("INSERT INTO shared.job (kind, payload, created_by, created_at) VALUES ('s1_rewrite', "
                           "$1::jsonb, $2, now() - make_interval(mins => $3))", json.dumps({"tour_id": tour}), by, ago)
    rid = await conn.fetchval("INSERT INTO silver_aa_internal.review_queue (tour_id, generated_content_id, tenant_id, "
                              "review_status) VALUES ($1::uuid, $2::uuid, $3::uuid, 'pending') RETURNING id::text",
                              tid, version, MASTER_TENANT)
    out = await TW.build_workspace(_Pool(conn), tid, reference_price_read=True, visible=frozenset())
    waiting = out["history"]["waiting"]
    assert waiting["available"] and waiting["draft"] is None
    assert [(r["id"], r["sent_by"]) for r in waiting["reviews"]] == [(rid, "Lan Vo")]


@pytest.mark.asyncio
async def test_a_row_of_another_tenant_does_not_wait_here(conn):  # noqa: F811 — the imported fixture
    """AA-1304: the review page and its decisions read the master tenant only, so nothing else is announced."""
    tid = await _tour(conn, "AA1304 Orsk Ridge", seo=False)
    other = await conn.fetchval("INSERT INTO shared.tenants (tenant_id, name, slug, posts_per_week) VALUES "
                                "(gen_random_uuid(), 'AA1304 Other', $1, 3) RETURNING tenant_id::text",
                                f"aa1304-{uuid.uuid4().hex[:8]}")
    found = {}
    for n, tenant in ((4, other), (6, MASTER_TENANT)):
        version = await conn.fetchval(
            "INSERT INTO silver_aa_internal.generated_content (tour_id, tenant_id, version_num, aa_name, status) VALUES "
            "($1::uuid, $2::uuid, $3, 'AA1304 Orsk Ridge', 'hitl') RETURNING id::text", tid, tenant, n)
        await conn.execute("INSERT INTO silver_aa_internal.review_queue (tour_id, generated_content_id, tenant_id, "
                           "review_status) VALUES ($1::uuid, $2::uuid, $3::uuid, 'pending')", tid, version, tenant)
        await conn.execute("INSERT INTO silver_aa_internal.generated_content (tour_id, tenant_id, version_num, aa_name, "
                           "status, origin, parent_version_num) VALUES ($1::uuid, $2::uuid, $3, 'AA1304 Orsk Ridge', "
                           "'draft', 'human', $4)", tid, tenant, n + 1, n)
        found[tenant] = (len(await conn.fetch(WT.PENDING_SQL, tid, MASTER_TENANT)),
                         await conn.fetchval(WT.DRAFT_SQL, tid, MASTER_TENANT))
    assert found == {other: (0, None), MASTER_TENANT: (1, 7)}
