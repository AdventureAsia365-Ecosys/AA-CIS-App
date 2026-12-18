"""AA-1435 (S315) — the chosen tour cover on real Postgres (migration NEXT_cis):

- a sheet tour's Drive photo with photo_kind 'tour_cover' is position 1 of shared.v_tour_photos, the rest keep 290's
  order behind it; without a chosen cover the rows and positions are exactly 290's;
- a chosen cover that is not served (rejected, no rendition) does not show, the automatic order takes over;
- a hand-made tour keeps its picks first (its cover is manual_facts.cover_photo), a chosen Drive photo follows them;
- the position 1 row names the chosen photo's path (catalog.v_tour cover_photo_path, what TripPlanner reads);
- the file's guard catches a changed gallery of a tour without a chosen cover; re-applying the file is a no-op.

Each test runs in one transaction that is rolled back (the re-apply test commits nothing new). Invented names only."""
import json
import os
import sys
import uuid

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.insert(0, os.path.dirname(__file__))
from conftest import BATCH_ID, DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
MASTER = "00000000-0000-0000-0000-000000000001"
VERSION = "NEXT_cis"
MIGRATION = os.path.join(os.path.dirname(__file__), "..", "..", "api", "migrations",
                         "NEXT_cis_aa1435_tour_cover_choice.sql")
GUARD_START = "PERFORM set_config('aa.mNEXT_cis_before', ("


@pytest_asyncio.fixture
async def conn():
    c = await asyncpg.connect(DSN)
    if not await c.fetchval("SELECT count(*) FROM shared.schema_versions WHERE version = $1", VERSION):
        await c.close()
        pytest.skip(f"migration {VERSION} is not on this database")
    tr = c.transaction()
    await tr.start()
    try:
        await c.execute("SELECT set_config('app.tenant_id', $1, true)", MASTER)
        yield c
    finally:
        await tr.rollback()
        await c.close()


async def _tour(c, *, manual_facts=None):
    tour_id = str(uuid.uuid4())
    await c.execute(
        """INSERT INTO silver_aa_internal.raw_tours (tour_id, tenant_id, batch_id, src_name, country, source_status,
                                                    entry_origin, manual_facts)
           VALUES ($1::uuid, $2::uuid, $3::uuid, 'zz1435 Velmora loop', 'Vietnam', 'active', $4, $5::jsonb)""",
        tour_id, MASTER, BATCH_ID, "manual" if manual_facts is not None else "sheet", manual_facts)
    return tour_id


async def _photo(c, tour_id, file_name, *, kind=None, status="matched", served=True):
    pid = str(uuid.uuid4())
    await c.execute(
        """INSERT INTO shared.place_photo (id, drive_file_id, drive_root_id, folder_path, country, file_name, tour_id,
               match_source, status, s3_key_large, s3_key_small, photo_kind)
           VALUES ($1::uuid, $2, 'root', 'Vietnam/zz1435', 'Vietnam', $3, $4::uuid, 'auto', $5, $6, $6, $7)""",
        pid, f"zz1435-{pid}", file_name, tour_id, status, "photos/k.jpg" if served else None, kind)
    return pid


async def _order(c, tour_id):
    return [str(r["photo_id"]) for r in await c.fetch(
        "SELECT photo_id FROM shared.v_tour_photos WHERE tour_id = $1::uuid ORDER BY position", tour_id)]


@pytest.mark.asyncio
async def test_the_chosen_photo_is_the_cover_and_the_rest_keep_their_order(conn):
    c = conn
    tour = await _tour(c)
    a = await _photo(c, tour, "a.jpg")
    b = await _photo(c, tour, "b.jpg")
    chosen = await _photo(c, tour, "c.jpg", kind="tour_cover")
    d = await _photo(c, tour, "d.jpg", kind="body")
    assert await _order(c, tour) == [chosen, a, b, d]
    path = await c.fetchval("SELECT path FROM shared.v_tour_photos WHERE tour_id = $1::uuid AND position = 1", tour)
    assert path == f"/content/photos/{chosen}"
    await c.execute("UPDATE shared.place_photo SET photo_kind = NULL WHERE id = $1::uuid", chosen)
    assert await _order(c, tour) == [a, b, chosen, d]             # no choice: 290's order (file name)


@pytest.mark.asyncio
async def test_an_unserved_choice_leaves_the_automatic_cover(conn):
    c = conn
    tour = await _tour(c)
    a = await _photo(c, tour, "a.jpg")
    await _photo(c, tour, "b.jpg", kind="tour_cover", served=False)
    assert await _order(c, tour) == [a]


@pytest.mark.asyncio
async def test_a_hand_made_tour_keeps_its_picks_first(conn):
    c = conn
    library = await _photo(c, None, "lib.jpg")
    hand = await _tour(c, manual_facts=json.dumps({"v": 1, "name": "zz1435", "cover_photo": library, "days": []}))
    own = await _photo(c, hand, "a.jpg")
    chosen = await _photo(c, hand, "b.jpg", kind="tour_cover")
    assert await _order(c, hand) == [library, chosen, own]


def _guard_sql() -> str:
    text = open(MIGRATION).read()
    start = text.index(GUARD_START) + len(GUARD_START)
    return text[start:text.index("), true);", start)]


@pytest.mark.asyncio
async def test_the_guard_sees_a_changed_gallery_of_a_tour_without_a_choice(conn):
    c = conn
    tour = await _tour(c)
    first = await _photo(c, tour, "a.jpg")
    await _photo(c, tour, "b.jpg")
    before = await c.fetchval(_guard_sql())
    await c.execute("UPDATE shared.place_photo SET file_name = 'c.jpg' WHERE id = $1::uuid", first)
    assert await c.fetchval(_guard_sql()) != before
    steady = await c.fetchval(_guard_sql())
    chosen_tour = await _tour(c)                                   # a tour with a choice is meant to change: not hashed
    await _photo(c, chosen_tour, "a.jpg")
    await _photo(c, chosen_tour, "b.jpg", kind="tour_cover")
    assert await c.fetchval(_guard_sql()) == steady


@pytest.mark.asyncio
async def test_reapplying_the_file_is_a_no_op():
    c = await asyncpg.connect(DSN)       # own connection, no open transaction: the view replacement needs its lock
    try:
        if not await c.fetchval("SELECT count(*) FROM shared.schema_versions WHERE version = $1", VERSION):
            pytest.skip(f"migration {VERSION} is not on this database")
        before = await c.fetchval("SELECT pg_get_viewdef('shared.v_tour_photos'::regclass)")
        await c.execute(open(MIGRATION).read())            # its own BEGIN … COMMIT; the guard runs again
        after = await c.fetchval("SELECT pg_get_viewdef('shared.v_tour_photos'::regclass)")
    finally:
        await c.close()
    assert before == after
