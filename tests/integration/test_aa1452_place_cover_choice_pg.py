"""AA-1452 (S320) — choosing a place's cover photo and its undo on real Postgres (services/photos/place_cover.py):

- a choice stores the photo, who and when, and the place's stored cover; a refill (the photo sync's
  fill_destination_covers, also run by the destination match job) keeps it, even when a new photo sorts first;
- the undo restores the previous choice, and going back to the automatic cover restores the stored cover from before
  the choices (a cover set outside the photo library stays as it was);
- unlinking or hiding the chosen photo clears the choice, and the next refill takes the automatic order;
- the choice pins its photo to the place (destination_match_source 'manual'), so the photo sync's re-match and
  tour-change rules and the place recheck's move leave it where it is; when the choice leaves the photo, a photo pinned
  from 'auto' is 'auto' again and a photo set by hand stays 'manual';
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
from conftest import BATCH_ID, DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402

from services.photos import place_cover as PC  # noqa: E402
from services.photos import place_recheck as R  # noqa: E402
from services.photos import sync as S  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
BASE = "https://img.example.invalid"
FOREIGN = "https://images.example.invalid/zz1452-cove.jpg"
MASTER = "00000000-0000-0000-0000-000000000001"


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


async def _photo(c, did, file_name, *, served=True, tour=None, source="auto"):
    pid = str(uuid.uuid4())
    await c.execute(
        """INSERT INTO shared.place_photo (id, drive_file_id, drive_root_id, folder_path, country, file_name,
               destination_id, match_source, status, s3_key_large, s3_key_small, tour_id, destination_match_source)
           VALUES ($1::uuid, $2, 'root', 'Vietnam/zz1452', 'Vietnam', $3, $4::uuid, 'auto', 'matched', $5, $5,
                   $6::uuid, $7)""",
        pid, f"zz1452-{pid}", file_name, did, "photos/k.jpg" if served else None, tour, source)
    return pid


async def _tour(c):
    tid = str(uuid.uuid4())
    await c.execute("SELECT set_config('app.tenant_id', $1, true)", MASTER)
    await c.execute("""INSERT INTO silver_aa_internal.raw_tours (tour_id, tenant_id, batch_id, src_name, country,
                                                                source_status)
                       VALUES ($1::uuid, $2::uuid, $3::uuid, 'zz1452 tour', 'Vietnam', 'active')""",
                    tid, MASTER, BATCH_ID)
    return tid


async def _where(c, pid):
    return tuple(await c.fetchrow("SELECT destination_id::text AS d, destination_match_source AS s "
                                  "FROM shared.place_photo WHERE id = $1::uuid", pid))


async def _chosen(c, did):
    return await c.fetchval("SELECT cover_photo_id::text FROM shared.destinations WHERE id = $1::uuid", did)


async def _sync(c, pid, *, tour, answer, rematch):
    """One photo sync upsert of an unchanged file (no download), as tests/integration/test_aa671 sends it: $8 the
    folder's tour, $9 this run's place answer, $19 keep the tour (false: an automatic tour), $20 re-match."""
    row = await c.fetchrow("SELECT drive_file_id, match_source, tour_id FROM shared.place_photo WHERE id = $1::uuid",
                           pid)
    await c.execute(S.UPSERT_SQL, row["drive_file_id"], "root", "Vietnam/zz1452", "Vietnam", "zz1452", "p.jpg", "p",
                    tour, answer, "matched", None, None, None, None, None, None, None, None, False, rematch,
                    None, None, None, "sku", None, None, None, None, row["match_source"], row["tour_id"])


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


@pytest.mark.asyncio
@pytest.mark.parametrize("move", ["rematch", "tour_change"])
async def test_the_photo_sync_never_moves_a_chosen_photo(conn, move):
    did, other = await _place(conn), await _place(conn)
    tour, next_tour = await _tour(conn), await _tour(conn)
    a = await _photo(conn, did, "a-harbour.jpg", tour=tour)
    b = await _photo(conn, did, "b-cliff.jpg", tour=tour)
    await _choose(conn, did, b)
    assert await _where(conn, b) == (did, "manual")
    to = tour if move == "rematch" else next_tour
    for pid in (a, b):
        await _sync(conn, pid, tour=to, answer=other, rematch=(move == "rematch"))
    assert await _where(conn, a) == (other, "auto")           # the rule still moves an automatic photo
    assert await _where(conn, b) == (did, "manual")
    assert await _chosen(conn, did) == b
    await S.fill_destination_covers(conn)
    assert await _stored(conn, did) == _url(b)


@pytest.mark.asyncio
async def test_the_place_recheck_never_moves_a_chosen_photo(conn):
    did, other = await _place(conn), await _place(conn)
    tour = await _tour(conn)
    a = await _photo(conn, did, "a-harbour.jpg", tour=tour)
    b = await _photo(conn, did, "b-cliff.jpg", tour=tour)
    await _choose(conn, did, b)
    moved = await conn.fetch(R.MOVE_SQL, [a, b], [did, did], [other, other], [tour, tour])
    assert [r["id"] for r in moved] == [a]
    assert await _where(conn, b) == (did, "manual") and await _chosen(conn, did) == b


@pytest.mark.asyncio
async def test_the_choice_gives_a_photo_back_to_the_matchers_when_it_leaves(conn):
    did = await _place(conn)
    a = await _photo(conn, did, "a-harbour.jpg")
    b = await _photo(conn, did, "b-cliff.jpg")
    by_hand = await _photo(conn, did, "c-quay.jpg", source="manual")
    await _choose(conn, did, a)
    await _choose(conn, did, b)
    assert (await _where(conn, a), await _where(conn, b)) == ((did, "auto"), (did, "manual"))
    await _choose(conn, did, a, expect=True, expected_photo_id=b)          # the undo
    assert (await _where(conn, a), await _where(conn, b)) == ((did, "manual"), (did, "auto"))
    await _choose(conn, did, by_hand)
    await _choose(conn, did, None, expect=True, expected_photo_id=by_hand)
    assert await _where(conn, a) == (did, "auto")
    assert await _where(conn, by_hand) == (did, "manual")                  # set by hand before the choice
