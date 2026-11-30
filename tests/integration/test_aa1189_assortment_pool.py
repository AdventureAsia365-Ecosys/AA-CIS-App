"""AA-1189 D2 — the Content studio follows the agency's AA assortment (AA-Booking, contract booking.assortment.v1),
against real Postgres.

Checked here: with no row every tour is in the pool; a denied country takes its tours out of GET /v1/tours/pool (both
pools, the total and the country list) and out of "In my catalog" (GET /v1/marketplace), and adding such a tour
(POST /v1/tours/pool/{id}/rewrite) is 409 tour_not_offered; a tour rule beats the country rule; the allow-list mode
keeps only allowed countries and tours; another tenant is untouched; the view not there (bk-079 not applied) means no
restriction and leaves the caller's transaction usable. The SQL fragment is checked against the Python rule on every
combination.

booking.v_tenant_assortment_v1 is a stand-in table with the contract's exact columns (the CIS replay has no Booking
schema), created inside the test transaction and rolled back.
Harness: tests/integration/test_aa859_t2_version_reads_pool.py.
"""
import itertools
import os
import sys
import uuid
from types import SimpleNamespace

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.insert(0, os.path.dirname(__file__))
from _rls_fixture_helpers import migration_body  # noqa: E402
from test_aa859_t2_version_reads_pool import (  # noqa: E402
    BATCH_ID, DSN, MASTER, TTV_LIVE_STANDIN_DDL, _OneConnPool, _request, _tenant,
)
from api.routers import v1_marketplace, v1_tours  # noqa: E402
from shared import booking_assortment as ba  # noqa: E402
from shared import tour_liveness as _tl  # noqa: E402

# booking.assortment.v1 columns (root docs/contracts/booking.assortment.v1.md), in the view's order.
ASSORTMENT_STANDIN_DDL = """
    CREATE TABLE booking.v_tenant_assortment_v1 (
        tenant_id uuid NOT NULL, mode text NOT NULL, scope text, country_code text, source_system text,
        source_id text, effect text, approved_at timestamptz
    )
"""
RULE_SQL = "INSERT INTO booking.v_tenant_assortment_v1 VALUES ($1::uuid, $2, $3, $4, 'cis', $5, $6, now())"


async def _tour(conn, name, country):
    tour_id = uuid.uuid4()
    await conn.execute("INSERT INTO silver_aa_internal.raw_tours (tour_id, tenant_id, batch_id, src_name, country, "
                       "duration, source_status) VALUES ($1, $2, $3, $4, $5, '5 days', 'active')",
                       tour_id, MASTER, BATCH_ID, name, country)
    pt = await conn.fetchval(
        "INSERT INTO gold_aa_internal.published_tours (tour_id, generated_content_id, tenant_id, aa_name, "
        "aa_summary, aa_highlights, master_status, published_at) VALUES ($1, $2, $3, $4, 'S', '[]'::jsonb, 'active', "
        "now()) RETURNING id", tour_id, uuid.uuid4(), MASTER, name)
    return str(tour_id), str(pt)


@pytest_asyncio.fixture
async def ctx():
    conn = await asyncpg.connect(DSN)
    tr = conn.transaction()
    await tr.start()
    try:
        await conn.execute("DROP TABLE IF EXISTS gold_aa_internal.tenant_tour_versions")
        await conn.execute(TTV_LIVE_STANDIN_DDL)
        await conn.execute(migration_body(229))
        await conn.execute("CREATE SCHEMA IF NOT EXISTS booking")
        await conn.execute("DROP TABLE IF EXISTS booking.v_tenant_assortment_v1")
        await conn.execute("DROP VIEW IF EXISTS booking.v_tenant_assortment_v1")
        tag = uuid.uuid4().hex[:8]
        a, b = await _tenant(conn), await _tenant(conn)
        vn_tour, vn = await _tour(conn, f"AA1189 {tag} Hanoi", "Vietnam")
        _th_tour, th = await _tour(conn, f"AA1189 {tag} Bangkok", "Thailand")
        _nowhere_tour, nowhere = await _tour(conn, f"AA1189 {tag} Nowhere", None)  # no country (country_iso2 NULL)
        for pt in (vn, th):  # both tours are "In my catalog" of tenant a
            await conn.execute("INSERT INTO gold_aa_internal.tenant_tour_versions (tenant_id, published_tour_id, "
                               "version_number, status) VALUES ($1::uuid, $2::uuid, 1, 'ready')", a, pt)
        yield SimpleNamespace(conn=conn, a=a, b=b, tag=tag, vn=vn, th=th, vn_tour=vn_tour, nowhere=nowhere)
    finally:
        await tr.rollback()
        await conn.close()


async def _browse(c, tenant, flag_on=True):
    return await v1_tours.browse_pool(_request(c.conn, flag_on), {"sub": tenant}, page=1, page_size=20, country=None,
                                      search=f"AA1189 {c.tag}", duration_min=None, duration_max=None, sort="newest")


def _ids(answer):
    return {str(d["id"]) for d in answer["data"]}


async def _rules(c, *rules):
    await c.conn.execute(ASSORTMENT_STANDIN_DDL)
    for mode, scope, country, source_id, effect in rules:
        await c.conn.execute(RULE_SQL, c.a, mode, scope, country, source_id, effect)


@pytest.mark.asyncio
async def test_without_the_view_every_tour_is_offered_and_the_transaction_stays_usable(ctx):
    assert _ids(await _browse(ctx, ctx.a)) == {ctx.vn, ctx.th, ctx.nowhere}
    assert await ctx.conn.fetchval("SELECT 1") == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("flag_on", [True, False], ids=["tenant pool", "admin pool"])
async def test_a_denied_country_leaves_the_pool_my_catalog_and_cannot_be_added(ctx, flag_on):
    await _rules(ctx, ("all", "country", "VN", None, "deny"))
    answer = await _browse(ctx, ctx.a, flag_on)
    # a tour without a country is left out too while a country is denied (fail closed)
    assert _ids(answer) == {ctx.th} and answer["pagination"]["total"] == 1
    assert "Vietnam" not in answer["countries"] and "Thailand" in answer["countries"]
    assert _ids(await _browse(ctx, ctx.b, flag_on)) == {ctx.vn, ctx.th, ctx.nowhere}  # another agency is untouched

    mine = await v1_marketplace.get_marketplace(_request(ctx.conn, flag_on), {"sub": ctx.a})
    assert {str(t["published_tour_id"]) for t in mine["tours"]} == {ctx.th} and mine["total_tours"] == 1
    assert all("country_iso2" not in t and "catalog_source_id" not in t for t in mine["tours"])

    with pytest.raises(_tl.TourNotOfferedError) as caught:
        await v1_tours.trigger_rewrite(ctx.vn, v1_tours.RewriteRequest(), _request(ctx.conn, flag_on), {"sub": ctx.a})
    assert caught.value.status_code == 409 and caught.value.code == ba.TOUR_NOT_OFFERED

    # New work on it (T8 goal, T9 write, retry, publish, put back) goes through ensure_served: refused the same way,
    # read on a cis_app connection (tenant_id) or with the offer loaded on MAIN (a tenant-pool route).
    with pytest.raises(_tl.TourNotOfferedError):
        await _tl.ensure_served(ctx.conn, ctx.vn_tour, "write new content", tenant_id=ctx.a)
    await _tl.ensure_served(ctx.conn, ctx.vn_tour, "write new content", tenant_id=ctx.b)  # another agency: fine
    offer = await _tl.load_offer(_OneConnPool(ctx.conn), ctx.a)
    with pytest.raises(_tl.TourNotOfferedError):
        await _tl.ensure_served(ctx.conn, ctx.vn_tour, "publish a new post", offer=offer)


@pytest.mark.asyncio
async def test_a_tour_rule_beats_the_country_rule_and_allow_list_keeps_only_allowed(ctx):
    await _rules(ctx, ("all", "country", "VN", None, "deny"), ("all", "trip_plan", None, ctx.vn_tour, "allow"))
    assert _ids(await _browse(ctx, ctx.a)) == {ctx.vn, ctx.th}
    await ctx.conn.execute("DELETE FROM booking.v_tenant_assortment_v1")
    await ctx.conn.execute(RULE_SQL, ctx.a, "allow_list", "country", "TH", None, "allow")
    assert _ids(await _browse(ctx, ctx.a)) == {ctx.th}  # the tour without a country: not in the allow list
    await ctx.conn.execute("DELETE FROM booking.v_tenant_assortment_v1")
    await ctx.conn.execute(RULE_SQL, ctx.a, "allow_list", None, None, None, None)
    assert _ids(await _browse(ctx, ctx.a)) == set()


@pytest.mark.asyncio
async def test_the_sql_fragment_is_the_python_rule(ctx):
    """Every mode x country rule x tour rule x tour (key, country) case: the SQL CASE and Assortment.offers agree."""
    effects = (None, "allow", "deny")
    for mode, c_rule, t_rule in itertools.product(("all", "allow_list"), effects, effects):
        offer = ba.Assortment(mode=mode, countries={"VN": c_rule} if c_rule else {},
                              tours={"k1": t_rule} if t_rule else {})
        for key, iso2 in (("k1", "VN"), ("k1", None), ("k2", "VN"), ("k2", "TH"), ("k2", None)):
            params = [key, iso2]
            sql = offer.sql_condition(params, "$1::text", "$2::text")
            # $1 / $2 always named, also when the fragment is a plain TRUE (no rule)
            query = f"SELECT ({sql}) AND ($1::text IS NULL OR TRUE) AND ($2::text IS NULL OR TRUE)"  # noqa: S608
            got = await ctx.conn.fetchval(query, *params)
            assert got is offer.offers(key, iso2), (mode, c_rule, t_rule, key, iso2)


@pytest.mark.asyncio
async def test_cis_app_reads_the_stand_in_view_only_once_granted(ctx):
    await _rules(ctx, ("all", "country", "VN", None, "deny"))
    main = _OneConnPool(ctx.conn, "cis_app")
    await ctx.conn.execute("REVOKE ALL ON SCHEMA booking FROM cis_app")
    assert await ba.load(main, ctx.a) is ba.OPEN
    await ctx.conn.execute("GRANT USAGE ON SCHEMA booking TO cis_app")
    await ctx.conn.execute("GRANT SELECT ON booking.v_tenant_assortment_v1 TO cis_app")
    assert await ba.load(main, ctx.a) == ba.Assortment(countries={"VN": "deny"})
