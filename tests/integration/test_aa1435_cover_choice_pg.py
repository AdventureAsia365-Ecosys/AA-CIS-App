"""AA-1435 (S315) — choosing a tour's cover photo and its undo on real Postgres (services/photos/tour_cover.py):

- a choice sets place_photo.photo_kind 'tour_cover' on the photo and clears it on the previous one (the one-cover-per-
  tour index never refuses), with one audit row; the undo restores the previous photo or the automatic cover;
- an undo over a newer choice, a photo of another tour, an unserved photo, the country's cover and a hand-made tour are
  refused;
- a photo the sheet put in the article ('body' + sort_order) gets that role back when the choice is undone;
- describe lists the chosen photo first; the photo sync's rule keeps the choice (a sync of the same tour leaves
  photo_kind alone; covered by the sync's own tests), a reject clears it (ASSIGN_SQL).

Each test runs in one transaction that is rolled back. Invented names only."""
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

from services.photos import tour_cover as TC  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
MASTER = "00000000-0000-0000-0000-000000000001"
BASE = "https://img.example"


@pytest_asyncio.fixture
async def conn():
    c = await asyncpg.connect(DSN)
    if not await c.fetchval("SELECT count(*) FROM information_schema.columns WHERE table_schema = 'shared' "
                            "AND table_name = 'place_photo' AND column_name = 'photo_kind'"):
        await c.close()
        pytest.skip("migration 528 (place_photo.photo_kind) is not on this database")
    tr = c.transaction()
    await tr.start()
    try:
        await c.execute("SELECT set_config('app.tenant_id', $1, true)", MASTER)
        yield c
    finally:
        await tr.rollback()
        await c.close()


async def _tour(c, *, manual=False):
    tour_id = str(uuid.uuid4())
    facts = json.dumps({"v": 1, "name": "zz1435", "days": []}) if manual else None
    await c.execute(
        """INSERT INTO silver_aa_internal.raw_tours (tour_id, tenant_id, batch_id, src_name, country, source_status,
                                                    entry_origin, manual_facts)
           VALUES ($1::uuid, $2::uuid, $3::uuid, 'zz1435 Corran Ridge walk', 'Vietnam', 'active', $4, $5::jsonb)""",
        tour_id, MASTER, BATCH_ID, "manual" if manual else "sheet", facts)
    return tour_id


async def _photo(c, tour_id, file_name, *, served=True, kind=None, order=None, country="Vietnam"):
    pid = str(uuid.uuid4())
    await c.execute(
        """INSERT INTO shared.place_photo (id, drive_file_id, drive_root_id, folder_path, country, file_name, tour_id,
               match_source, status, s3_key_large, s3_key_small, photo_kind, sort_order)
           VALUES ($1::uuid, $2, 'root', 'Vietnam/zz1435c', $6, $3, $4::uuid, 'auto', 'matched', $5, $5, $7, $8)""",
        pid, f"zz1435c-{pid}", file_name, tour_id, "photos/k.jpg" if served else None, country, kind, order)
    return pid


async def _kinds(c, tour_id):
    return {str(r["id"]): r["photo_kind"] for r in await c.fetch(
        "SELECT id, photo_kind FROM shared.place_photo WHERE tour_id = $1::uuid", tour_id)}


async def _audit(c, tour_id):
    return [json.loads(r["details"]) if isinstance(r["details"], str) else dict(r["details"]) for r in await c.fetch(
        "SELECT details FROM acp_shared.audit_log WHERE action = 'photo_tour_cover.chosen' AND resource_id = $1 "
        "ORDER BY chain_seq NULLS LAST, id", tour_id)]


@pytest.mark.asyncio
async def test_choose_then_undo(conn):
    c = conn
    tour = await _tour(c)
    a = await _photo(c, tour, "a.jpg")
    b = await _photo(c, tour, "b.jpg")
    first = await TC.choose(c, tour, b, actor="admin:zz1435")
    assert first == {"tour_id": tour, "chosen_photo_id": b, "previous_photo_id": None, "changed": True}
    second = await TC.choose(c, tour, a, actor="admin:zz1435")
    assert second["previous_photo_id"] == b and await _kinds(c, tour) == {a: "tour_cover", b: None}
    view = await TC.describe(c, tour, base=BASE)
    assert view["chosen_photo_id"] == a and view["photos"][0]["photo_id"] == a
    await TC.choose(c, tour, b, actor="admin:zz1435", expect=True, expected_photo_id=a)          # undo
    assert await _kinds(c, tour) == {a: None, b: "tour_cover"}
    await TC.choose(c, tour, None, actor="admin:zz1435", expect=True, expected_photo_id=b)       # undo the first
    assert await _kinds(c, tour) == {a: None, b: None}
    # one transaction: created_at ties, so the rows are compared as a set
    assert sorted(((d["before"], d["after"]) for d in await _audit(c, tour)), key=str) == sorted(
        [(None, b), (b, a), (a, b), (b, None)], key=str)


@pytest.mark.asyncio
async def test_refusals(conn):
    c = conn
    tour, other = await _tour(c), await _tour(c)
    a = await _photo(c, tour, "a.jpg")
    unserved = await _photo(c, tour, "u.jpg", served=False)
    foreign = await _photo(c, other, "f.jpg")
    await TC.choose(c, tour, a, actor="admin:zz1435")
    for pid in (unserved, foreign):
        with pytest.raises(TC.CoverError) as err:
            await TC.choose(c, tour, pid, actor="admin:zz1435")
        assert err.value.code == "not_a_tour_photo"
    with pytest.raises(TC.CoverError) as err:
        await TC.choose(c, tour, None, actor="admin:zz1435", expect=True, expected_photo_id=unserved)
    assert err.value.code == "cover_changed"
    land = await _photo(c, tour, "c.jpg", kind="country_cover", country="Zz1435land")
    with pytest.raises(TC.CoverError) as err:
        await TC.choose(c, tour, land, actor="admin:zz1435")
    assert (err.value.status, err.value.code) == (422, "country_cover")
    assert [p["kind"] for p in (await TC.describe(c, tour, base=BASE))["photos"] if p["photo_id"] == land] == [
        "country_cover"]
    hand = await _tour(c, manual=True)
    with pytest.raises(TC.CoverError) as err:
        await TC.choose(c, hand, None, actor="admin:zz1435")
    assert err.value.code == "hand_made"
    assert await _kinds(c, tour) == {a: "tour_cover", unserved: None, land: "country_cover"}


async def _orders(c, tour_id):
    return {str(r["id"]): (r["photo_kind"], r["sort_order"]) for r in await c.fetch(
        "SELECT id, photo_kind, sort_order FROM shared.place_photo WHERE tour_id = $1::uuid", tour_id)}


@pytest.mark.asyncio
async def test_an_article_photo_gets_its_role_back(conn):
    c = conn
    tour = await _tour(c)
    a = await _photo(c, tour, "a.jpg")
    body = await _photo(c, tour, "b.jpg", kind="body", order=3)
    await TC.choose(c, tour, a, actor="admin:zz1435")
    done = await TC.choose(c, tour, body, actor="admin:zz1435")
    assert await _orders(c, tour) == {a: (None, None), body: ("tour_cover", None)}
    await TC.choose(c, tour, a, actor="admin:zz1435", expect=True, expected_photo_id=done["chosen_photo_id"])
    assert await _orders(c, tour) == {a: ("tour_cover", None), body: ("body", 3)}            # undo: role back
    await TC.choose(c, tour, body, actor="admin:zz1435")
    await TC.choose(c, tour, None, actor="admin:zz1435")                                     # automatic again
    assert await _orders(c, tour) == {a: (None, None), body: ("body", 3)}
    rows = await _audit(c, tour)
    assert {"kind": "body", "sort_order": 3} in [d["replaced"] for d in rows]
    assert [d["restored"] for d in rows].count({"kind": "body", "sort_order": 3}) == 2


@pytest.mark.asyncio
async def test_a_reject_clears_the_choice(conn):
    from api.routers.admin_photos import ASSIGN_SQL
    c = conn
    tour = await _tour(c)
    a = await _photo(c, tour, "a.jpg")
    await TC.choose(c, tour, a, actor="admin:zz1435")
    await c.execute(ASSIGN_SQL, a, None, None, "rejected")
    assert (await TC.describe(c, tour, base=BASE))["chosen_photo_id"] is None
