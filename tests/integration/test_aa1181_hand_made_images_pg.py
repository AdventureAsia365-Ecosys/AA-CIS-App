"""AA-1181 (S299) slice (f) — images on hand-made tours on real Postgres (migration 505):

- shared.v_tour_photos lists a hand-made tour's picks first (cover = position 1, then each day's photos in order, a
  file picked twice once, even through two rows of the same sha256), with the canonical path of the file and
  match_source manual, then the tour's own Drive photos (a Drive copy of a picked file once); a rejected or unserved
  pick and a malformed id are left out; a malformed manual_facts never fails the view;
- a sheet tour's rows and positions are exactly 290's, and the tour the library photo belongs to keeps it;
- the photo library reads of services/content_workspace/images.py: one row per file (the canonical copy chosen across
  every country, then the country filter), the day's places first, describe / check_picks against served rows;
- re-applying 505 is a no-op (its own guard passes).

Each test runs in one transaction that is rolled back (the re-apply test commits nothing new). Invented names only."""
import os
import sys
import uuid
from contextlib import asynccontextmanager
from datetime import timedelta

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.insert(0, os.path.dirname(__file__))
from conftest import BATCH_ID, DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402

from services.content_workspace import images as IMG  # noqa: E402
from services.places.names import name_norm  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
MASTER = "00000000-0000-0000-0000-000000000001"
MIGRATION = os.path.join(os.path.dirname(__file__), "..", "..", "api", "migrations",
                         "505_aa1181_hand_made_tour_images.sql")
# 290's ordering of a tour's Drive photos, the reference for every tour without picks
OLD_POSITIONS = """
    SELECT p.id AS photo_id, row_number() OVER (PARTITION BY p.tour_id
                                ORDER BY (p.match_source = 'manual') DESC, p.file_name) AS position
      FROM shared.place_photo p
     WHERE p.status = 'matched' AND p.tour_id = $1::uuid AND p.s3_key_large IS NOT NULL
"""


class _OneConnPool:
    def __init__(self, conn):
        self.conn = conn

    @asynccontextmanager
    async def acquire(self, timeout=None):
        yield self.conn

    async def fetch(self, sql, *args):
        return await self.conn.fetch(sql, *args)


@pytest_asyncio.fixture
async def conn():
    c = await asyncpg.connect(DSN)
    ready = await c.fetchval("SELECT count(*) FROM shared.schema_versions WHERE version = '505'")
    if not ready:
        await c.close()
        pytest.skip("migration 505 is not on this database")
    tr = c.transaction()
    await tr.start()
    try:
        await c.execute("SELECT set_config('app.tenant_id', $1, true)", MASTER)
        yield c
    finally:
        await tr.rollback()
        await c.close()


async def _tour(c, *, manual_facts=None, name="zz1181f tour"):
    tour_id = str(uuid.uuid4())
    await c.execute(
        """INSERT INTO silver_aa_internal.raw_tours (tour_id, tenant_id, batch_id, src_name, country, source_status,
                                                    entry_origin, manual_facts)
           VALUES ($1::uuid, $2::uuid, $3::uuid, $4, 'Vietnam', 'active', $5, $6::jsonb)""",
        tour_id, MASTER, BATCH_ID, name, "manual" if manual_facts is not None else "sheet", manual_facts)
    return tour_id


async def _photo(c, *, sha=None, tour_id=None, destination_id=None, status="matched", served=True,
                 age=timedelta(0), file_name=None, country="Vietnam", label=None, credit=None):
    pid = str(uuid.uuid4())
    await c.execute(
        """INSERT INTO shared.place_photo (id, drive_file_id, drive_root_id, folder_path, country, file_name, tour_id,
               destination_id, match_source, status, s3_key_large, s3_key_small, sha256, place_label, credit,
               created_at)
           VALUES ($1::uuid, $2, 'root', 'Vietnam/zz1181f', $3, $4, $5::uuid, $6::uuid, 'auto', $7, $8, $8, $9, $10,
                   $11, now() - $12::interval)""",
        pid, f"zz1181f-{pid}", country, file_name or f"{pid}.jpg", tour_id, destination_id, status,
        "photos/k.jpg" if served else None, sha, label, credit, age)
    return pid


def _facts(cover=None, *days):
    import json

    out = {"v": 1, "name": "zz1181f", "days": [{"title": f"Day {i + 1}", **({"photos": list(p)} if p else {})}
                                              for i, p in enumerate(days)]}
    if cover:
        out["cover_photo"] = cover
    return json.dumps(out)


async def _rows(c, tour_id):
    return [dict(r) for r in await c.fetch(
        "SELECT photo_id::text AS photo_id, path, match_source, position FROM shared.v_tour_photos "
        "WHERE tour_id = $1::uuid ORDER BY position", tour_id)]


@pytest.mark.asyncio
async def test_a_hand_made_tour_lists_its_picks_first_once_per_file_then_its_own_photos(conn):
    c = conn
    sheet = await _tour(c)
    canonical = await _photo(c, sha="c" * 64, tour_id=sheet, age=timedelta(days=2), file_name="b.jpg")
    copy = await _photo(c, sha="c" * 64, age=timedelta(days=1))           # same file, later row
    day1 = await _photo(c, sha="d" * 64, tour_id=sheet, file_name="a.jpg", age=timedelta(hours=1))
    day1_twin = await _photo(c, sha="d" * 64, tour_id=sheet, file_name="c.jpg")   # a Drive copy in the same tour
    rejected = await _photo(c, sha="e" * 64, status="rejected")
    unserved = await _photo(c, sha="f" * 64, served=False)
    hand = await _tour(c, manual_facts=_facts(copy, [day1, copy, rejected],
                                              ["zz-not-an-id", unserved, canonical, day1_twin]))
    own = await _photo(c, sha="9" * 64, tour_id=hand, file_name="own.jpg")
    await _photo(c, sha="c" * 64, tour_id=hand, file_name="dup.jpg")      # a Drive copy of the picked cover's file

    rows = await _rows(c, hand)
    assert [r["photo_id"] for r in rows] == [copy, day1, own]                 # each file once, first place wins
    assert [r["position"] for r in rows] == [1, 2, 3]
    assert rows[0]["path"] == f"/content/photos/{canonical}"              # one URL per file (290)
    assert rows[1]["path"] == f"/content/photos/{day1}"
    assert [r["match_source"] for r in rows] == ["manual", "manual", "auto"]

    # the sheet tour the library photos belong to keeps them, in 290's order (its two copies of one file included)
    sheet_rows = await _rows(c, sheet)
    old = {str(r["photo_id"]): r["position"] for r in await c.fetch(OLD_POSITIONS, sheet)}
    assert {r["photo_id"]: r["position"] for r in sheet_rows} == old == {day1: 1, canonical: 2, day1_twin: 3}


@pytest.mark.asyncio
async def test_a_pick_of_the_tours_own_photo_is_listed_once_as_a_pick(conn):
    c = conn
    hand = await _tour(c, manual_facts=_facts(None, []))
    own_a = await _photo(c, sha="1" * 64, file_name="a.jpg")
    own_b = await _photo(c, sha="2" * 64, file_name="b.jpg")
    await c.execute("UPDATE shared.place_photo SET tour_id = $1::uuid WHERE id = ANY($2::uuid[])", hand, [own_a, own_b])
    await c.execute("UPDATE silver_aa_internal.raw_tours SET manual_facts = $2::jsonb WHERE tour_id = $1::uuid",
                    hand, _facts(own_b))
    rows = await _rows(c, hand)
    assert [(r["photo_id"], r["match_source"]) for r in rows] == [(own_b, "manual"), (own_a, "auto")]


@pytest.mark.asyncio
@pytest.mark.parametrize("facts", ['{"days": "zz"}', '{"days": [1, "x", {"photos": "zz"}], "cover_photo": 7}',
                                   '{"days": [{"photos": [null, 3, {"a": 1}]}]}', '{}'])
async def test_a_malformed_form_never_fails_the_view(conn, facts):
    hand = await _tour(conn, manual_facts=facts)
    assert await _rows(conn, hand) == []
    assert await conn.fetchval("SELECT count(*) FROM shared.v_tour_photos") >= 0


@pytest.mark.asyncio
async def test_a_sheet_tour_with_picks_in_its_facts_is_not_read(conn):
    # only a hand-made tour's form is read: a sheet row never holds manual_facts, but if it did it would not count
    c = conn
    pick = await _photo(c, sha="3" * 64)
    sheet = await _tour(c)
    await c.execute("UPDATE silver_aa_internal.raw_tours SET manual_facts = $2::jsonb WHERE tour_id = $1::uuid",
                    sheet, _facts(pick))
    assert await _rows(c, sheet) == []


@pytest.mark.asyncio
async def test_the_library_lists_one_row_per_file_by_country_with_the_day_places_first(conn):
    c = conn
    dest = str(await c.fetchval(
        "INSERT INTO shared.destinations (name, country, lat, lng, name_norm) VALUES ('Zzquill Cove', 'Vietnam', 10, "
        "100, $1) RETURNING id", name_norm("Zzquill Cove")))
    first = await _photo(c, sha="4" * 64, age=timedelta(days=1), label="zzbeach morning", credit="Zz Studio")
    await _photo(c, sha="4" * 64, label="zzbeach morning")                 # a copy: not listed again
    on_place = await _photo(c, sha="5" * 64, destination_id=dest, label="zzbeach cove")
    far = await _photo(c, sha="6" * 64, country="Bhutan", label="zzbeach far")
    await _photo(c, sha="7" * 64, status="rejected", label="zzbeach rejected")
    # a file whose canonical (earliest) copy is filed under another country: listed for Vietnam under that id
    abroad = await _photo(c, sha="a2" * 32, country="Bhutan", age=timedelta(days=3), label="zzbeach shared")
    await _photo(c, sha="a2" * 32, label="zzbeach shared")
    pool = _OneConnPool(c)

    out = await IMG.search(pool, "zzbeach", country="VN", places=["Zzquill  Cove"], limit=10)
    assert [r["id"] for r in out][:2] == [on_place, first]
    assert {r["id"] for r in out} == {on_place, first, abroad}           # the view's path id, not the local copy
    assert out[1]["credit"] == "Zz Studio" and out[0]["place"] == "Zzquill Cove"
    every = await IMG.search(pool, "zzbeach", country=None, limit=10)
    assert len(every) == 4                                               # Bhutan too; never the rejected one
    bhutan = await IMG.search(pool, "zzbeach", country="BT", limit=10)
    assert {r["id"] for r in bhutan} == {abroad, far}
    assert len(await IMG.search(pool, "zzbeach", country=None, limit=1)) == 1


@pytest.mark.asyncio
async def test_the_library_lists_the_photos_nearest_to_the_tour_places_next(conn):
    """S300 (O8): no photo of the day's place itself; with "only this country" off the photos come nearest first
    (the place looked up in the tour's country), photos without a place last, each with its distance in km."""
    c = conn

    async def dest(name, country, lat, lng):
        return str(await c.fetchval(
            "INSERT INTO shared.destinations (name, country, lat, lng, name_norm) VALUES ($1, $2, $3, $4, $5) "
            "RETURNING id", name, country, lat, lng, name_norm(name)))

    await dest("Zzdoi Cove", "Thailand", 18.8, 98.9)                    # the tour's place, no photo of it
    near = await _photo(c, sha="c1" * 32, country="Laos", label="zzo8 near",
                        destination_id=await dest("Zzo8 Near", "Laos", 19.9, 102.1))
    far = await _photo(c, sha="c2" * 32, country="Taiwan", label="zzo8 far",
                       destination_id=await dest("Zzo8 Far", "Taiwan", 23.5, 120.8))
    none = await _photo(c, sha="c3" * 32, country="Taiwan", label="zzo8 none")
    pool = _OneConnPool(c)

    out = await IMG.search(pool, "zzo8", country=None, places=["Zzdoi Cove"], limit=10, near_country="TH")
    assert [r["id"] for r in out] == [near, far, none]
    assert 300 < out[0]["distance_km"] < 400 and out[1]["distance_km"] > 2000 and out[2]["distance_km"] is None
    only_th = await IMG.search(pool, "zzo8", country="TH", places=["Zzdoi Cove"], limit=10, near_country="TH")
    assert only_th == []                                                 # the country filter still applies
    elsewhere = await IMG.search(pool, "zzo8", country=None, places=["Zzdoi Cove"], limit=10, near_country="BT")
    assert all(r["distance_km"] is None for r in elsewhere)              # the place is looked up in the tour country
    plain = await IMG.search(pool, "zzo8", country=None, limit=10)
    assert {r["id"] for r in plain} == {near, far, none} and all(r["distance_km"] is None for r in plain)


@pytest.mark.asyncio
async def test_describe_and_check_picks_read_the_served_rows(conn):
    c = conn
    ok = await _photo(c, sha="8" * 64)
    gone = await _photo(c, sha="a1" * 32, status="rejected")
    pool = _OneConnPool(c)
    facts = {"cover_photo": ok, "days": [{"photos": [gone]}]}
    out = await IMG.describe(pool, facts)
    assert out[ok]["available"] is True and out[gone]["available"] is False
    assert await IMG.cover_available(pool, facts) is True
    await IMG.check_picks(c, {"cover_photo": ok, "days": []}, {})
    with pytest.raises(IMG.ImageError) as e:
        await IMG.check_picks(c, facts, {})
    assert e.value.code == "photo_unknown" and e.value.extra == {"photos": [gone]}
    await IMG.check_picks(c, facts, facts)                               # held before: not checked again


@pytest.mark.asyncio
async def test_a_published_hand_made_tour_shows_its_cover_in_the_catalog(conn):
    # where the catalog views exist (a DB Migrate replay; the CI replay skips the catalog recipe migrations)
    c = conn
    if not await c.fetchval("SELECT to_regclass('catalog.v_tour') IS NOT NULL AND "
                            "to_regclass('catalog.v_tour_photo') IS NOT NULL"):
        pytest.skip("the catalog views are not on this database")
    cover = await _photo(c, sha="b2" * 32)
    day = await _photo(c, sha="b3" * 32)
    hand = await _tour(c, manual_facts=_facts(cover, [day]))
    gc = await c.fetchval(
        "INSERT INTO silver_aa_internal.generated_content (tour_id, tenant_id, version_num, status, retry_count, "
        "metadata, aa_name) VALUES ($1::uuid, $2::uuid, 1, 'approved'::content_status_enum, 0, '{}'::jsonb, "
        "'zz1181f') RETURNING id", hand, MASTER)
    await c.execute(
        "INSERT INTO gold_aa_internal.published_tours (tour_id, generated_content_id, tenant_id, aa_name, "
        "master_status) VALUES ($1::uuid, $2, $3::uuid, 'zz1181f', 'active')", hand, gc, MASTER)
    row = await c.fetchrow("SELECT cover_photo_path, photo_count FROM catalog.v_tour WHERE tour_id = $1::uuid", hand)
    if row is None:
        pytest.skip("catalog.v_tour does not serve the test tour on this replay")
    assert row["cover_photo_path"] == f"/content/photos/{cover}" and row["photo_count"] == 2
    paths = [r["path"] for r in await c.fetch(
        "SELECT path FROM catalog.v_tour_photo WHERE tour_id = $1::uuid ORDER BY position", hand)]
    assert paths == [f"/content/photos/{cover}", f"/content/photos/{day}"]


def _guard_sql() -> str:
    text = open(MIGRATION).read()
    start = text.index("PERFORM set_config('aa.m505_before', (") + len("PERFORM set_config('aa.m505_before', (")
    return text[start:text.index("), true);", start)]


def _view_sql() -> str:
    text = open(MIGRATION).read()
    start = text.index("CREATE OR REPLACE VIEW shared.v_tour_photos")
    return text[start:text.index("COMMENT ON VIEW shared.v_tour_photos")]


@pytest.mark.asyncio
async def test_the_guard_catches_a_reordered_pipeline_gallery(conn):
    c = conn
    sheet = await _tour(c)
    await _photo(c, sha="b4" * 32, tour_id=sheet, file_name="a.jpg")
    await _photo(c, sha="b5" * 32, tour_id=sheet, file_name="b.jpg")
    guard = _guard_sql()
    before = await c.fetchval(guard)
    # NEXT_cis (AA-1480) appended the url_* columns, which CREATE OR REPLACE cannot drop again
    await c.execute("DROP VIEW shared.v_tour_photos CASCADE")
    await c.execute(_view_sql())                                       # the same statement: the guard passes
    assert await c.fetchval(guard) == before
    await c.execute(_view_sql().replace("(r.match_source = 'manual') DESC, r.file_name)",
                                        "(r.match_source = 'manual') DESC, r.file_name DESC)"))
    assert await c.fetchval(guard) != before                           # a reordered gallery (and cover) is caught


@pytest.mark.asyncio
async def test_reapplying_505_is_a_no_op():
    # own connection, no open transaction: the view replacement needs its lock
    c = await asyncpg.connect(DSN)
    try:
        if not await c.fetchval("SELECT count(*) FROM shared.schema_versions WHERE version = '505'"):
            pytest.skip("migration 505 is not on this database")
        if "AA-1435" in (await c.fetchval("SELECT obj_description('shared.v_tour_photos'::regclass)") or ""):
            # a later file (AA-1435, the chosen tour cover) owns the view now; re-applying 505 would undo it for every
            # later test, and that file's own re-apply test covers the idempotency
            pytest.skip("shared.v_tour_photos was replaced by a later migration")
        before = await c.fetchval("SELECT pg_get_viewdef('shared.v_tour_photos'::regclass)")
        await c.execute(open(MIGRATION).read())            # its own BEGIN … COMMIT; the guard runs again
        after = await c.fetchval("SELECT pg_get_viewdef('shared.v_tour_photos'::regclass)")
        keys = await c.fetchval(
            "SELECT count(*) FROM shared.setting_definition WHERE key IN ('cis.content.manual_tour.cover_required', "
            "'cis.content.manual_tour.max_day_photos', 'cis.content.manual_tour.photo_search_limit')")
    finally:
        await c.close()
    assert before == after and keys == 3
