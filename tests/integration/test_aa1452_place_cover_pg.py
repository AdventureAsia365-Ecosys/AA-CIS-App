"""AA-1452 (S320) — a place's cover chosen by staff on real Postgres (migration 562):

- the photo in shared.destinations.cover_photo_id is position 1 of shared.v_destination_photos, the rest keep 290's
  order behind it; without a choice the rows and positions are exactly 290's;
- the clear trigger empties the choice (photo, who, when) when the photo leaves the place, is rejected (hidden) or
  gone; a change of another column keeps it;
- a choice needs who and when (CHECK), one place per photo (unique index);
- the file's guard catches a changed gallery of a place without a choice; re-applying the file is a no-op.

Each test runs in one transaction that is rolled back. Invented names only."""
import os
import sys
import uuid

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.insert(0, os.path.dirname(__file__))
from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
VERSION = "562"
MIGRATION = os.path.join(os.path.dirname(__file__), "..", "..", "api", "migrations",
                         "562_aa1452_place_cover_choice.sql")


@pytest_asyncio.fixture
async def conn():
    c = await asyncpg.connect(DSN)
    if not await c.fetchval("SELECT count(*) FROM shared.schema_versions WHERE version = $1", VERSION):
        await c.close()
        pytest.skip(f"migration {VERSION} is not on this database")
    tr = c.transaction()
    await tr.start()
    try:
        yield c
    finally:
        await tr.rollback()
        await c.close()


async def _place(c, name="zz1452 Torvane Cove"):
    did = str(uuid.uuid4())
    await c.execute(
        """INSERT INTO shared.destinations (id, name, country, lat, lng, geo_status, locality_norm, name_norm)
           VALUES ($1::uuid, $2, 'Vietnam', 10.5, 106.5, 'ok', '', $3)""", did, f"{name} {did[:8]}", f"zz{did}")
    return did


async def _photo(c, did, file_name, *, match_source="auto", served=True):
    pid = str(uuid.uuid4())
    await c.execute(
        """INSERT INTO shared.place_photo (id, drive_file_id, drive_root_id, folder_path, country, file_name,
               destination_id, match_source, status, s3_key_large, s3_key_small)
           VALUES ($1::uuid, $2, 'root', 'Vietnam/zz1452', 'Vietnam', $3, $4::uuid, $5, 'matched', $6, $6)""",
        pid, f"zz1452-{pid}", file_name, did, match_source, "photos/k.jpg" if served else None)
    return pid


async def _order(c, did):
    return [str(r["photo_id"]) for r in await c.fetch(
        "SELECT photo_id FROM shared.v_destination_photos WHERE destination_id = $1::uuid ORDER BY position", did)]


async def _choose(c, did, pid):
    await c.execute("UPDATE shared.destinations SET cover_photo_id = $2::uuid, cover_chosen_by = 'admin:zz1452', "
                    "cover_chosen_at = now() WHERE id = $1::uuid", did, pid)


async def _choice(c, did):
    return await c.fetchrow("SELECT cover_photo_id::text AS photo, cover_chosen_by AS who, cover_chosen_at AS at "
                            "FROM shared.destinations WHERE id = $1::uuid", did)


@pytest.mark.asyncio
async def test_the_chosen_photo_is_first_and_the_rest_keep_their_order(conn):
    did = await _place(conn)
    a = await _photo(conn, did, "a-harbour.jpg")
    b = await _photo(conn, did, "b-cliff.jpg")
    m = await _photo(conn, did, "c-market.jpg", match_source="manual")
    assert await _order(conn, did) == [m, a, b]
    await _choose(conn, did, b)
    assert await _order(conn, did) == [b, m, a]


@pytest.mark.asyncio
async def test_an_unserved_chosen_photo_does_not_show(conn):
    did = await _place(conn)
    a = await _photo(conn, did, "a-harbour.jpg")
    b = await _photo(conn, did, "b-cliff.jpg", served=False)
    await _choose(conn, did, b)
    assert await _order(conn, did) == [a]


@pytest.mark.asyncio
@pytest.mark.parametrize("change", [
    "destination_id = NULL", "status = 'rejected'", "status = 'gone', gone_at = now()", "status = 'unmatched'"])
async def test_the_choice_is_cleared_when_the_photo_leaves_or_is_hidden(conn, change):
    did = await _place(conn)
    a = await _photo(conn, did, "a-harbour.jpg")
    b = await _photo(conn, did, "b-cliff.jpg")
    await _choose(conn, did, b)
    await conn.execute(f"UPDATE shared.place_photo SET {change} WHERE id = $1::uuid", b)
    row = await _choice(conn, did)
    assert (row["photo"], row["who"], row["at"]) == (None, None, None)
    assert await _order(conn, did) == [a]


@pytest.mark.asyncio
async def test_a_move_to_another_place_clears_the_choice(conn):
    did, other = await _place(conn), await _place(conn, "zz1452 Elsmar Ridge")
    b = await _photo(conn, did, "b-cliff.jpg")
    await _choose(conn, did, b)
    await conn.execute("UPDATE shared.place_photo SET destination_id = $2::uuid WHERE id = $1::uuid", b, other)
    assert (await _choice(conn, did))["photo"] is None


@pytest.mark.asyncio
async def test_other_column_changes_keep_the_choice(conn):
    did = await _place(conn)
    b = await _photo(conn, did, "b-cliff.jpg")
    await _choose(conn, did, b)
    await conn.execute("UPDATE shared.place_photo SET place_label = 'zz cliff', status = 'matched', "
                       "updated_at = now() WHERE id = $1::uuid", b)
    assert (await _choice(conn, did))["photo"] == b


@pytest.mark.asyncio
async def test_a_choice_needs_who_and_when(conn):
    did = await _place(conn)
    b = await _photo(conn, did, "b-cliff.jpg")
    with pytest.raises(asyncpg.CheckViolationError):
        await conn.execute("UPDATE shared.destinations SET cover_photo_id = $2::uuid WHERE id = $1::uuid", did, b)


@pytest.mark.asyncio
async def test_one_photo_is_the_choice_of_one_place(conn):
    did, other = await _place(conn), await _place(conn, "zz1452 Elsmar Ridge")
    b = await _photo(conn, did, "b-cliff.jpg")
    await _choose(conn, did, b)
    with pytest.raises(asyncpg.UniqueViolationError):
        await _choose(conn, other, b)


async def _own_view(c):
    """This file's view: NEXT_cis (AA-1480) appended the url_* columns, which CREATE OR REPLACE cannot drop again (rolled
    back with the test's transaction)."""
    text = open(MIGRATION, encoding="utf-8").read()
    start = text.index("CREATE OR REPLACE VIEW shared.v_destination_photos")
    await c.execute("DROP VIEW shared.v_destination_photos CASCADE")
    await c.execute(text[start:text.index("COMMENT ON VIEW shared.v_destination_photos")])


@pytest.mark.asyncio
async def test_reapplying_the_file_is_a_no_op(conn):
    await _own_view(conn)
    did = await _place(conn)
    b = await _photo(conn, did, "b-cliff.jpg")
    await _choose(conn, did, b)
    sql = open(MIGRATION, encoding="utf-8").read().replace("BEGIN;", "", 1).replace("COMMIT;", "")
    await conn.execute(sql)
    assert (await _choice(conn, did))["photo"] == b
    assert await _order(conn, did) == [b]


@pytest.mark.asyncio
async def test_the_guard_refuses_a_changed_gallery(conn):
    await _own_view(conn)
    did = await _place(conn)
    await _photo(conn, did, "a-harbour.jpg")
    await _photo(conn, did, "b-cliff.jpg")
    sql = open(MIGRATION, encoding="utf-8").read().replace("BEGIN;", "", 1).replace("COMMIT;", "")
    broken = sql.replace("ORDER BY (ch.id IS NOT NULL) DESC, (p.match_source = 'manual') DESC, p.file_name",
                         "ORDER BY (ch.id IS NOT NULL) DESC, (p.match_source = 'manual') DESC, p.file_name DESC")
    assert broken != sql
    with pytest.raises(asyncpg.RaiseError, match="migration 562"):
        await conn.execute(broken)
