"""AA-1427 (S313) — the SQL of the tour SKU backfill on real Postgres (lesson S231: new SQL needs an integration test).
Everything is seeded inside one transaction that is rolled back. Invented tour names and SKUs only.

  * TOURS_SQL reads the active tours with their latest rewritten name; a deleted tour is not a candidate;
  * the route: DRY RUN writes nothing; apply fills the empty SKU, never overwrites a different one, writes one
    acp_shared.audit_log row per tour; a re-run is unchanged;
  * UPDATE_SQL never overwrites a SKU written between the plan and the write (changed_meanwhile).
"""
import json
import os
import sys
import uuid

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
from conftest import BATCH_ID, DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402
from api.routers import admin_photos as AP  # noqa: E402
from services.photos import sku_backfill as SB  # noqa: E402

MASTER = "00000000-0000-0000-0000-000000000001"


@pytest_asyncio.fixture
async def conn():
    c = await asyncpg.connect(f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}")
    tx = c.transaction()
    await tx.start()
    try:
        await c.execute("SELECT set_config('app.tenant_id', $1, true)", MASTER)
        yield c
    finally:
        await tx.rollback()
        await c.close()


async def _tour(c, name, sku=None, deleted=False):
    tid = str(uuid.uuid4())
    await c.execute("""INSERT INTO silver_aa_internal.raw_tours (tour_id, tenant_id, batch_id, src_name, country, sku,
                                                                 deleted_at)
                       VALUES ($1::uuid, $2::uuid, $3::uuid, $4, 'Vietnam', $5, CASE WHEN $6 THEN now() END)""",
                    tid, MASTER, BATCH_ID, name, sku, deleted)
    return tid


def _req(c):
    class _Acquire:
        async def __aenter__(self):
            return c

        async def __aexit__(self, *exc):
            return False

    class _Pool:
        def acquire(self):
            return _Acquire()

    class _Req:
        class app:
            class state:
                pool = _Pool()
    return _Req()


def _rows(*rows):
    return [AP.SkuBackfillRow(country="Vietnam", tour_name=n, sku=s, status=st) for n, s, st in rows]


@pytest.mark.asyncio
async def test_tours_sql_reads_active_tours_only(conn):
    live = await _tour(conn, "Zz1427 Quiet Harbour Walk")
    gone = await _tour(conn, "Zz1427 Hidden Gone Walk", deleted=True)
    ids = {t["tour_id"] for t in await SB.load_tours(conn)}
    assert live in ids and gone not in ids
    row = next(t for t in await SB.load_tours(conn) if t["tour_id"] == live)
    assert set(row) == {"tour_id", "country", "country_iso2", "src_name", "sku", "aa_name"}
    assert row["country_iso2"] == "VN"


@pytest.mark.asyncio
async def test_route_dry_run_apply_and_rerun(conn):
    empty = await _tour(conn, "Zz1427 Quiet Harbour Walk")
    other = await _tour(conn, "Zz1427 Amber Terrace Ride", sku="ZZ1427-OLD")
    rows = _rows(("Zz1427 Quiet Harbour Walk", "ZZ1427-QHW", "Match"),
                 ("Zz1427 Amber Terrace Ride", "ZZ1427-NEW", "Match"),
                 ("Zz1427 Quiet Harbour Walk", "ZZ1427-QHW", "Check"))
    dry = await AP.sku_backfill(AP.SkuBackfillBody(rows=rows), _req(conn), "tester")
    assert [r["outcome"] for r in dry["rows"]] == [SB.SET, SB.TOUR_HAS_OTHER_SKU, SB.SKIPPED_STATUS]
    assert await conn.fetchval("SELECT sku FROM silver_aa_internal.raw_tours WHERE tour_id = $1::uuid", empty) is None

    out = await AP.sku_backfill(AP.SkuBackfillBody(rows=rows, dry_run=False, source="zz1427 test"), _req(conn),
                                "tester")
    assert out["applied"] == 1
    skus = dict(await conn.fetch("SELECT tour_id::text, sku FROM silver_aa_internal.raw_tours "
                                 "WHERE tour_id = ANY($1::uuid[])", [empty, other]))
    assert skus == {empty: "ZZ1427-QHW", other: "ZZ1427-OLD"}       # the different SKU is never overwritten
    audit = await conn.fetch("SELECT actor, resource_type, resource_id, details FROM acp_shared.audit_log "
                             "WHERE action = $1 AND resource_id = ANY($2::text[])", SB.AUDIT_ACTION, [empty, other])
    assert len(audit) == 1 and audit[0]["resource_id"] == empty and audit[0]["actor"] == "tester"
    details = json.loads(audit[0]["details"]) if isinstance(audit[0]["details"], str) else audit[0]["details"]
    assert details["sku"] == "ZZ1427-QHW" and details["source"] == "zz1427 test" and details["match"] == SB.SET

    again = await AP.sku_backfill(AP.SkuBackfillBody(rows=rows, dry_run=False), _req(conn), "tester")
    assert again["applied"] == 0 and again["rows"][0]["outcome"] == SB.UNCHANGED


@pytest.mark.asyncio
async def test_update_never_overwrites_a_sku_written_meanwhile(conn):
    tid = await _tour(conn, "Zz1427 Cedar Gate Trail")
    plan = SB.plan_rows([{"country": "Vietnam", "tour_name": "Zz1427 Cedar Gate Trail", "sku": "ZZ1427-CGT",
                          "status": "Match"}], await SB.load_tours(conn))
    assert plan.rows[0].outcome == SB.SET
    await conn.execute("UPDATE silver_aa_internal.raw_tours SET sku = 'ZZ1427-ELSE' WHERE tour_id = $1::uuid", tid)
    assert await SB.apply_plan(conn, plan, include_similar=False, actor="tester", source=None) == 0
    assert plan.rows[0].outcome == SB.CHANGED_MEANWHILE
    assert await conn.fetchval("SELECT sku FROM silver_aa_internal.raw_tours WHERE tour_id = $1::uuid",
                               tid) == "ZZ1427-ELSE"


@pytest.mark.asyncio
async def test_a_sku_another_tour_holds_is_refused_by_the_plan(conn):
    # raw_tours has no unique index on sku, so the plan refuses a SKU an active tour already carries
    # (sku_on_other_tour) instead of relying on the database.
    a = await _tour(conn, "Zz1427 Twin One", sku="ZZ1427-TWN")
    b = await _tour(conn, "Zz1427 Twin Two")
    plan = SB.plan_rows([{"country": "Vietnam", "tour_name": "Zz1427 Twin Two", "sku": "ZZ1427-TWN",
                          "status": "Match"}], await SB.load_tours(conn))
    assert plan.rows[0].outcome == SB.SKU_ON_OTHER_TOUR and plan.rows[0].other_tours == [a]
    assert await SB.apply_plan(conn, plan, include_similar=False, actor="tester", source=None) == 0
    assert await conn.fetchval("SELECT sku FROM silver_aa_internal.raw_tours WHERE tour_id = $1::uuid", b) is None
