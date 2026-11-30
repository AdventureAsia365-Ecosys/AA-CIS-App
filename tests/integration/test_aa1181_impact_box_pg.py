"""AA-1181 (S299) slice (e) — the impact box on real Postgres: a published hand-made tour held by four agencies (and the
AA internal tenant, not counted), two of them on TripPlanner, with two Booking trip plans; a site is online when
tp.hosted resolves (shared.v_tenant_entitlement_resolved). Where the catalog views exist (a DB Migrate replay; the CI
replay skips the catalog recipe migrations) the agency sites must equal catalog.v_tenant_tour_v1 and
catalog.v_tenant_tripplanner_v1.served, so the CIS-side evaluation cannot drift from the views.
A tour never published reaches no agency; Booking's views missing = "not available" with the other parts intact.

Booking's contract views (booking.v_ops_trip_plan_keys bk-025, booking.v_from_prices bk-040) are not in the CIS test
database: stand-in views with the contract's columns are created inside the test transaction. Each test runs in one
transaction that is rolled back. Invented names only."""
import os
import sys
import uuid
from contextlib import asynccontextmanager

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.insert(0, os.path.dirname(__file__))
from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402

from services.content_workspace import impact as IM  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
MASTER = "00000000-0000-0000-0000-000000000001"
BATCH_ID = "00000000-0000-0000-0000-000000000002"

_DROP_BOOKING = """
DO $$
DECLARE r record;
BEGIN
    FOR r IN SELECT c.relname, c.relkind FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
              WHERE n.nspname = 'booking' AND c.relname IN ('v_ops_trip_plan_keys', 'v_from_prices') LOOP
        EXECUTE format(CASE WHEN r.relkind = 'v' THEN 'DROP VIEW booking.%I' ELSE 'DROP TABLE booking.%I' END,
                       r.relname);
    END LOOP;
END $$"""


# gold_aa_internal.tenant_tour_versions comes from migration 001, which the CI replay skips (conftest TTV_STANDIN_DDL):
# where the live shape is missing, a stand-in with the live columns the impact read uses is created in the transaction.
_TTV_DDL = """
    CREATE TABLE gold_aa_internal.tenant_tour_versions (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(), tenant_id uuid NOT NULL, published_tour_id uuid NOT NULL,
        version_number integer NOT NULL, rewritten_content jsonb NOT NULL DEFAULT '{}'::jsonb,
        status text NOT NULL DEFAULT 'pending', edit_source text NOT NULL DEFAULT 'ai_generated',
        qa_status text NOT NULL DEFAULT 'pending', created_at timestamptz NOT NULL DEFAULT now(),
        UNIQUE (tenant_id, published_tour_id, version_number))"""


async def _ttv_shape(conn) -> None:
    cols = await conn.fetchval(
        "SELECT count(*) AS n FROM information_schema.columns WHERE table_schema = 'gold_aa_internal' AND table_name = "
        "'tenant_tour_versions' AND column_name IN ('version_number', 'qa_status', 'edit_source', 'published_tour_id')")
    if cols == 4:
        return
    await conn.execute("DROP TABLE IF EXISTS gold_aa_internal.tenant_tour_versions")
    await conn.execute(_TTV_DDL)


class _OneConnPool:
    def __init__(self, conn):
        self.conn = conn

    @asynccontextmanager
    async def acquire(self, timeout=None):
        yield self.conn


@pytest_asyncio.fixture
async def conn():
    c = await asyncpg.connect(DSN)
    ready = await c.fetchval(
        "SELECT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'silver_aa_internal' "
        "AND table_name = 'raw_tours' AND column_name = 'entry_origin') AS ok")
    if not ready:
        await c.close()
        pytest.skip("CIS 478 is not applied on this database")
    tr = c.transaction()
    await tr.start()
    try:
        await c.execute("CREATE SCHEMA IF NOT EXISTS booking")
        await c.execute(_DROP_BOOKING)
        await _ttv_shape(c)
        yield c
    finally:
        await tr.rollback()
        await c.close()


async def _tour(conn, *, published=True) -> str:
    tour_id = uuid.uuid4()
    await conn.execute(
        "INSERT INTO silver_aa_internal.raw_tours (tour_id, tenant_id, batch_id, src_name, country, duration, "
        "src_itineraries, entry_origin, source_group_id, source_version, source_status) VALUES ($1, $2, $3, "
        "'Zephyr Delta Three Days', 'Vietnam', '3 days', 'Day 1 — Arrive\nBoat.', 'manual', $1, 1, 'active')",
        tour_id, uuid.UUID(MASTER), uuid.UUID(BATCH_ID))
    if published:
        gc = await conn.fetchval(
            "INSERT INTO silver_aa_internal.generated_content (tour_id, tenant_id, version_num, status, retry_count, "
            "metadata, aa_name) VALUES ($1, $2, 1, 'approved'::content_status_enum, 0, '{}'::jsonb, "
            "'Zephyr Delta Three Days') RETURNING id", tour_id, uuid.UUID(MASTER))
        await conn.execute(
            "INSERT INTO gold_aa_internal.published_tours (tour_id, generated_content_id, tenant_id, aa_name, "
            "master_status) VALUES ($1, $2, $3, 'Zephyr Delta Three Days', 'active')", tour_id, gc, uuid.UUID(MASTER))
    return str(tour_id)


async def _tenant(conn, name, *, kind="agency", status="active", tripplanner=False) -> str:
    tid = uuid.uuid4()
    await conn.execute(
        "INSERT INTO shared.tenants (tenant_id, name, slug, plan_tier, posts_per_week, rate_limit_rpm, is_active, "
        "kind, account_status) VALUES ($1, $2, $3, 'starter'::plan_tier_enum, 3, 60, true, $4, $5)",
        tid, name, f"zz1181-{tid.hex[:12]}", kind, status)
    if tripplanner:
        await conn.execute(
            "INSERT INTO shared.tenant_subscription (tenant_id, product, plan_key, status, updated_by) "
            "VALUES ($1, 'tripplanner', 'tripplanner.hosted', 'active', 'test:1181')", tid)
    return str(tid)


async def _version(conn, tenant, tour, *, status="approved", edit_source="ai_generated", qa_status="pending"):
    await conn.execute(
        "INSERT INTO gold_aa_internal.tenant_tour_versions (tenant_id, published_tour_id, version_number, "
        "rewritten_content, status, edit_source, qa_status) SELECT $1::uuid, pt.id, "
        "1 + (SELECT count(*) FROM gold_aa_internal.tenant_tour_versions x WHERE x.tenant_id = $1::uuid "
        "AND x.published_tour_id = pt.id), '{\"name\": \"Zz agency title\"}'::jsonb, $3, $4, $5 "
        "FROM gold_aa_internal.published_tours pt WHERE pt.tour_id = $2::uuid",
        tenant, tour, status, edit_source, qa_status)


async def _booking(conn, key):
    await conn.execute(f"""
        CREATE VIEW booking.v_ops_trip_plan_keys AS
        SELECT v.source_system, v.source_id, v.sellable
          FROM (VALUES ('cis', '{key}', true), ('cis', '{key}', false), ('cis', 'zz-other-key', true),
                       ('tripplanner', '{key}', true)) AS v (source_system, source_id, sellable)""")
    await conn.execute(f"""
        CREATE VIEW booking.v_from_prices AS
        SELECT 'cis'::text AS source_system, '{key}'::text AS source_id, 120.00::numeric(12,2) AS amount,
               'USD'::text AS currency, 'per_person'::text AS basis, 2 AS pax, NULL::text AS season,
               NULL::date AS valid_from, NULL::date AS valid_to, 'rrp'::text AS price_kind, now() AS priced_at""")


@pytest.mark.asyncio
async def test_a_published_tour_reaches_the_agencies_and_sites_the_catalog_views_serve(conn):
    tour = await _tour(conn)
    zephyr = await _tenant(conn, "Zz Zephyr Trails", tripplanner=True)
    quill = await _tenant(conn, "Zz Quillmoor Travel", tripplanner=True)
    ombre = await _tenant(conn, "Zz Ombre Journeys")                          # no TripPlanner subscription
    fennel = await _tenant(conn, "Zz Fennel Tours", status="suspended", tripplanner=True)
    internal = await _tenant(conn, "Zz AA internal copy", kind="internal")
    await _version(conn, zephyr, tour)
    await _version(conn, zephyr, tour, status="pending", edit_source="tenant_edit")
    await _version(conn, quill, tour, status="ai_generated", qa_status="passed")
    await _version(conn, ombre, tour)
    await _version(conn, fennel, tour)
    await _version(conn, internal, tour)
    await _booking(conn, tour)

    out = await IM.impact(_OneConnPool(conn), tour, visible=None)

    assert out["state"] == "live" and out["catalog_key"] == tour
    t = out["tenants"]
    assert t["available"] and t["count"] == 4 and t["hidden"] == 0 and t["own_text"] == 1
    assert {i["tenant_id"]: i["versions"] for i in t["items"]} == {zephyr: 2, quill: 1, ombre: 1, fennel: 1}
    assert next(i for i in t["items"] if i["tenant_id"] == zephyr)["own_text"] is True

    tp = out["tripplanner"]
    assert tp["available"] and tp["aa_page"] == "updates"
    # Zephyr and Quillmoor: servable text, in service, subscribed. Ombre: no subscription; Fennel: suspended.
    assert {i["tenant_id"] for i in tp["items"]} == {zephyr, quill} and tp["agency_pages"] == 2
    hosted = {r["tenant_id"]: r["hosted"] for r in await conn.fetch(
        "SELECT t::text AS tenant_id, EXISTS (SELECT 1 FROM shared.v_tenant_entitlement_resolved r WHERE "
        "r.tenant_id = t AND r.feature_key = 'tp.hosted') AS hosted FROM unnest($1::uuid[]) AS t", [zephyr, quill])}
    assert {i["tenant_id"]: i["site_live"] for i in tp["items"]} == hosted
    assert tp["agency_pages_live"] == sum(1 for v in hosted.values() if v)
    # Where the catalog views TripPlanner reads exist (Dev, a DB Migrate replay; the CI replay skips the catalog
    # recipe migrations), the CIS-side evaluation must give their rows exactly.
    if await conn.fetchval("SELECT to_regclass('catalog.v_tenant_tour_v1') IS NOT NULL AND "
                           "to_regclass('catalog.v_tenant_tripplanner_v1') IS NOT NULL AS ok"):
        served_rows = {r["tenant_id"] for r in await conn.fetch(
            "SELECT tenant_id::text AS tenant_id FROM catalog.v_tenant_tour_v1 WHERE source_id = $1", tour)}
        assert served_rows == {i["tenant_id"] for i in tp["items"]}
        site = {r["tenant_id"]: r["served"] for r in await conn.fetch(
            "SELECT tenant_id::text AS tenant_id, served FROM catalog.v_tenant_tripplanner_v1 "
            "WHERE tenant_id = ANY($1::uuid[])", [zephyr, quill])}
        assert site == hosted

    assert out["booking"] == {"available": True, "plans": 2, "sellable": 1, "from_price": True}

    scoped = await IM.impact(_OneConnPool(conn), tour, visible=frozenset({quill}))
    assert [i["tenant_id"] for i in scoped["tenants"]["items"]] == [quill] and scoped["tenants"]["hidden"] == 3


@pytest.mark.asyncio
async def test_a_tour_never_published_reaches_nobody_and_booking_missing_is_not_available(conn):
    tour = await _tour(conn, published=False)

    out = await IM.impact(_OneConnPool(conn), tour, visible=None)

    assert out["state"] == "draft" and out["tripplanner"]["aa_page"] == "appears"
    assert out["tenants"]["available"] and out["tenants"]["count"] == 0
    assert out["tripplanner"]["available"] and out["tripplanner"]["agency_pages"] == 0
    # no Booking view on this database: the part says so, the failed read did not abort the transaction
    assert out["booking"] == {"available": False, "plans": 0, "sellable": 0, "from_price": None}
    assert await conn.fetchval("SELECT 1 AS ok") == 1


@pytest.mark.asyncio
async def test_an_unknown_tour_is_not_found(conn):
    with pytest.raises(IM.TourNotFound):
        await IM.impact(_OneConnPool(conn), str(uuid.uuid4()), visible=None)
