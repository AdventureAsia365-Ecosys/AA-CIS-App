"""AA-1243 (S327) — GET /admin/tour-options (names of stored tour ids) and the catalogue key in the picker's search, GET
/admin/photos/tours, on real Postgres:

- an id is a tour id or a catalogue key (raw_tours.source_key); the active version answers, under the id as asked;
- a replaced tour and one in the trash still have a name; an unknown id is left out;
- no id, an id that is not a UUID and more than IDS_MAX ids are a 422;
- a search row carries both keys, which differ for a tour that has a source group (AA content stores the second one).

Each test runs in one transaction that is rolled back. Invented names only."""
import os
import sys
import uuid
from types import SimpleNamespace

import asyncpg
import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.insert(0, os.path.dirname(__file__))
from conftest import BATCH_ID, DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402

from api.core.staff_authz import staff_policy  # noqa: E402
from api.routers.admin import verify_admin_secret  # noqa: E402
from api.routers import admin_photos, admin_tour_options  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
MASTER = "00000000-0000-0000-0000-000000000001"
URL = "/admin/tour-options"


@pytest_asyncio.fixture
async def conn():
    c = await asyncpg.connect(DSN)
    tr = c.transaction()
    await tr.start()
    try:
        await c.execute("SELECT set_config('app.tenant_id', $1, true)", MASTER)
        yield c
    finally:
        await tr.rollback()
        await c.close()


@pytest_asyncio.fixture
async def client(conn):
    app = FastAPI()
    app.include_router(admin_tour_options.router)
    app.include_router(admin_photos.router)
    # Who may read them: tests/unit/test_aa882_*, test_aa1035_*.
    for guard in (staff_policy, verify_admin_secret):
        app.dependency_overrides[guard] = lambda: None
    app.state.pool = SimpleNamespace(fetch=conn.fetch)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        yield c


async def _tour(c, name, *, group=None, version=1, status="active", trashed=False):
    tour_id = str(uuid.uuid4())
    await c.execute(
        """INSERT INTO silver_aa_internal.raw_tours (tour_id, tenant_id, batch_id, src_name, country, duration,
                                                    source_group_id, source_version, source_status, deleted_at)
           VALUES ($1::uuid, $2::uuid, $3::uuid, $4, 'Vietnam', '4 days', $5::uuid, $6,
                   $7::text::silver_aa_internal.source_status_enum, CASE WHEN $8 THEN now() END)""",
        tour_id, MASTER, BATCH_ID, name, group, version, status, trashed)
    return tour_id


async def _names(client, *ids):
    res = await client.get(URL, params=[("ids", i) for i in ids])
    assert res.status_code == 200, res.text
    return {t["id"]: t["name"] for t in res.json()["tours"]}


async def test_a_tour_id_and_a_catalogue_key_both_name_the_tour(conn, client):
    group = str(uuid.uuid4())
    old = await _tour(conn, "zz1243 Corran Ridge, first text", group=group, version=1, status="superseded")
    new = await _tour(conn, "zz1243 Corran Ridge", group=group, version=2)
    alone = await _tour(conn, "zz1243 Quillmoor Harbour")
    assert await _names(client, group, old, new, alone) == {
        group: "zz1243 Corran Ridge",   # the active version
        old: "zz1243 Corran Ridge, first text", new: "zz1243 Corran Ridge", alone: "zz1243 Quillmoor Harbour",
    }
    row = (await client.get(URL, params={"ids": alone.upper()})).json()["tours"]
    assert row == [{"id": alone, "name": "zz1243 Quillmoor Harbour", "country": "Vietnam", "duration": "4 days"}]


async def test_replaced_and_trashed_tours_have_a_name_and_an_unknown_id_is_left_out(conn, client):
    replaced = await _tour(conn, "zz1243 Replaced walk", status="superseded")
    trashed = await _tour(conn, "zz1243 Trashed walk", trashed=True)
    names = await _names(client, replaced, trashed, str(uuid.uuid4()), replaced)
    assert names == {replaced: "zz1243 Replaced walk", trashed: "zz1243 Trashed walk"}


async def test_no_id_a_bad_id_and_too_many_ids_are_refused(client):
    ids = [str(uuid.UUID(int=n)) for n in range(admin_tour_options.IDS_MAX + 1)]
    assert await _names(client, *ids[:-1]) == {}
    for params in ([], [("ids", "T-1")], [("ids", ids[0]), ("ids", "")], [("ids", i) for i in ids]):
        assert (await client.get(URL, params=params)).status_code == 422, len(params)


async def test_a_search_row_carries_the_catalogue_key_beside_the_tour_id(conn, client):
    group = str(uuid.uuid4())
    grouped = await _tour(conn, "zz1243search Corran Ridge", group=group)
    alone = await _tour(conn, "zz1243search Quillmoor Harbour")
    res = await client.get("/admin/photos/tours", params={"q": "zz1243search"})
    assert res.status_code == 200, res.text
    assert [(t["id"], t["source_key"]) for t in res.json()["tours"]] == [(grouped, group), (alone, alone)]
