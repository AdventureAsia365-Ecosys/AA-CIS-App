"""AA-1181 (S299) slice (c) — the catalog place picker on real Postgres: the search over shared.destinations (exact
name first, then names that start with the query, then the tour's country; merged rows never offered; accent-blind
through name_norm) and the recognition of catalog places that the required list uses for typed places.

Each test runs in one transaction that is rolled back. Needs shared.destinations.country_iso2 (CIS 279's trigger);
skipped on an older database. Invented names only."""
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

from services.content_workspace import facts as F  # noqa: E402
from services.content_workspace import places as P  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"


class _OneConnPool:
    def __init__(self, conn):
        self.conn = conn

    @asynccontextmanager
    async def acquire(self, timeout=None):
        yield self.conn


async def _place(conn, name: str, country: str, *, duplicate_of=None) -> str:
    pid = str(uuid.uuid4())
    await conn.execute(
        """INSERT INTO shared.destinations (id, name, country, lat, lng, created_at, geo_status, name_norm,
                                            locality_norm, duplicate_of, located_by)
           VALUES ($1::uuid, $2, $3, 10.0, 106.0, now(), 'ok', $4, '', $5::uuid, 'manual')""",
        pid, name, country, P.key(name), duplicate_of)
    return pid


@pytest_asyncio.fixture
async def conn():
    c = await asyncpg.connect(DSN)
    ready = await c.fetchval("SELECT count(*) AS n FROM information_schema.columns WHERE table_schema = 'shared' "
                             "AND table_name = 'destinations' AND column_name = 'country_iso2'")
    if not ready:
        await c.close()
        pytest.skip("shared.destinations.country_iso2 is not on this database")
    tr = c.transaction()
    await tr.start()
    try:
        yield c
    finally:
        await tr.rollback()
        await c.close()


@pytest.mark.asyncio
async def test_the_search_ranks_exact_then_prefix_then_country_and_hides_merged(conn):
    keeper = await _place(conn, "Zzquill Bay", "Vietnam")
    await _place(conn, "Zzquill Bay Pier", "Laos")
    await _place(conn, "Old Zzquill Bay Market", "Vietnam")
    await _place(conn, "Zzquill Bay Old Name", "Vietnam", duplicate_of=keeper)
    pool = _OneConnPool(conn)

    out = await P.search(pool, "zzquill  BAY", country="VN", limit=10)
    names = [r["name"] for r in out]
    assert names[0] == "Zzquill Bay" and out[0]["country_iso2"] == "VN"
    assert names.index("Zzquill Bay Pier") < names.index("Old Zzquill Bay Market")    # a prefix before a contains
    assert {r["kind"] for r in out} == {"place"}
    assert "Zzquill Bay Old Name" not in names                                       # merged: its keeper is offered
    assert len(await P.search(pool, "zzquill bay", country=None, limit=2)) == 2


@pytest.mark.asyncio
async def test_known_places_are_recognised_accent_blind_and_typed_ones_listed(conn):
    await _place(conn, "Zzhội Zzan", "Vietnam")
    await _place(conn, "Zzombre Market", "Vietnam")
    pool = _OneConnPool(conn)
    facts = F.normalize(F.FactsIn(name="Zz", days=[
        {"title": "A", "places": ["zzhoi zzan", "Zz Nowhere Cove"]}, {"title": "B", "places": ["Zzombre Market"]}]))

    catalog = await P.known(pool, P.day_places(facts))
    assert catalog == {"zzhoi zzan": "Zzhội Zzan", "zzombre market": "Zzombre Market"}
    assert P.typed(facts, catalog) == ([1], ["Zz Nowhere Cove"])
