"""AA-1452 (S320) — choosing a place's cover photo and its undo on real Postgres (services/photos/place_cover.py):

- a choice stores the photo, who and when, and the place's stored cover; a refill (the photo sync's
  fill_destination_covers, also run by the destination match job) keeps it, even when a new photo sorts first;
- the undo restores the previous choice, and going back to the automatic cover restores the stored cover from before
  the choices (a cover set outside the photo library stays as it was);
- unlinking or hiding the chosen photo clears the choice, and the next refill takes the automatic order;
- an undo over a newer choice, a photo of another place and an unserved photo are refused.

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

from services.photos import place_cover as PC  # noqa: E402
from services.photos import sync as S  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
BASE = "https://img.example.invalid"
FOREIGN = "https://images.example.invalid/zz1452-cove.jpg"


@pytest_asyncio.fixture
async def conn(monkeypatch):
    monkeypatch.setenv("PUBLIC_API_BASE", BASE)
    c = await asyncpg.connect(DSN)
    if not await c.fetchval("SELECT count(*) FROM information_schema.columns WHERE table_schema = 'shared' "
                            "AND table_name = 'destinations' AND column_name = 'cover_photo_id'"):
        await c.close()
        pytest.skip("migration 562 (destinations.cover_photo_id) is not on this database")
    tr = c.transaction()
    await tr.start()
    try:
        yield c
    finally:
        await tr.rollback()
        await c.close()


async def _place(c, cover=None):
    did = str(uuid.uuid4())
    await c.execute(
        """INSERT INTO shared.destinations (id, name, country, lat, lng, geo_status, locality_norm, name_norm,
                                            cover_image_url)
           VALUES ($1::uuid, $2, 'Vietnam', 10.5, 106.5, 'ok', '', $3, $4)""",
        did, f"zz1452 Torvane Cove {did[:8]}", f"zz{did}", cover)
    return did


async def _photo(c, did, file_name, *, served=True):
    pid = str(uuid.uuid4())
    await c.execute(
        """INSERT INTO shared.place_photo (id, drive_file_id, drive_root_id, folder_path, country, file_name,
               destination_id, match_source, status, s3_key_large, s3_key_small)
           VALUES ($1::uuid, $2, 'root', 'Vietnam/zz1452', 'Vietnam', $3, $4::uuid, 'auto', 'matched', $5, $5)""",
        pid, f"zz1452-{pid}", file_name, did, "photos/k.jpg" if served else None)
    return pid


async def _stored(c, did):
    return await c.fetchval("SELECT cover_image_url FROM shared.destinations WHERE id = $1::uuid", did)


def _url(pid):
    return f"{BASE}/content/photos/{pid}?size=large"


async def _choose(c, did, pid, **kw):
    return await PC.choose(c, did, pid, actor="admin:zz1452", base=BASE, **kw)


@pytest.mark.asyncio
async def test_a_chosen_cover_survives_a_refill(conn):
    did = await _place(conn)
    a = await _photo(conn, did, "a-harbour.jpg")
    b = await _photo(conn, did, "b-cliff.jpg")
    await S.fill_destination_covers(conn, did)
    assert await _stored(conn, did) == _url(a)
    await _choose(conn, did, b)
    row = await conn.fetchrow("SELECT cover_photo_id::text AS p, cover_chosen_by AS who, cover_chosen_at AS at "
                              "FROM shared.destinations WHERE id = $1::uuid", did)
    assert (row["p"], row["who"]) == (b, "admin:zz1452") and row["at"] is not None
    assert await _stored(conn, did) == _url(b)
    await _photo(conn, did, "0-first-by-name.jpg")            # a new photo that sorts first
    await S.fill_destination_covers(conn)                      # the global refill (photo sync, destination match)
    assert await _stored(conn, did) == _url(b)


@pytest.mark.asyncio
async def test_the_undo_restores_the_previous_cover(conn):
    did = await _place(conn)
    a = await _photo(conn, did, "a-harbour.jpg")
    b = await _photo(conn, did, "b-cliff.jpg")
    await S.fill_destination_covers(conn, did)
    await _choose(conn, did, a)
    done = await _choose(conn, did, b)
    await _choose(conn, did, done["previous_photo_id"], expect=True, expected_photo_id=b)
    assert await _stored(conn, did) == _url(a)
    await _choose(conn, did, None, expect=True, expected_photo_id=a)
    assert await _stored(conn, did) == _url(a)               # the automatic cover again (first by name)
    assert await conn.fetchval("SELECT cover_photo_id FROM shared.destinations WHERE id = $1::uuid", did) is None
    audit = await conn.fetch("SELECT details->>'after' AS after FROM acp_shared.audit_log "
                             "WHERE action = 'photo_place_cover.chosen' AND resource_id = $1 ORDER BY chain_seq", did)
    assert [r["after"] for r in audit] == [a, b, a, None]


@pytest.mark.asyncio
async def test_back_to_automatic_restores_a_cover_set_outside_the_library(conn):
    did = await _place(conn, cover=FOREIGN)
    await _photo(conn, did, "a-harbour.jpg")
    b = await _photo(conn, did, "b-cliff.jpg")
    await _choose(conn, did, b)
    assert await _stored(conn, did) == _url(b)
    await _choose(conn, did, None, expect=True, expected_photo_id=b)
    assert await _stored(conn, did) == FOREIGN


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["destination_id = NULL", "status = 'rejected'"])
async def test_unlinking_or_hiding_the_photo_clears_the_choice(conn, change):
    did = await _place(conn)
    a = await _photo(conn, did, "a-harbour.jpg")
    b = await _photo(conn, did, "b-cliff.jpg")
    await _choose(conn, did, b)
    await conn.execute(f"UPDATE shared.place_photo SET {change} WHERE id = $1::uuid", b)
    assert (await PC.describe(conn, did, base=BASE))["chosen_photo_id"] is None
    await S.fill_destination_covers(conn)
    assert await _stored(conn, did) == _url(a)


@pytest.mark.asyncio
async def test_refusals(conn):
    did, other = await _place(conn), await _place(conn)
    b = await _photo(conn, did, "b-cliff.jpg")
    unserved = await _photo(conn, did, "c-dark.jpg", served=False)
    elsewhere = await _photo(conn, other, "d-ridge.jpg")
    await _choose(conn, did, b)
    for pid, code in ((unserved, "not_a_place_photo"), (elsewhere, "not_a_place_photo")):
        with pytest.raises(PC.CoverError) as exc:
            await _choose(conn, did, pid)
        assert exc.value.code == code
    with pytest.raises(PC.CoverError) as exc:
        await _choose(conn, did, None, expect=True, expected_photo_id=elsewhere)
    assert exc.value.code == "cover_changed"
