"""AA-1127 (C1, S283 UI audit) — Photos › summary on real Postgres: "Tours with photos" counts the served tours.

A raw tour that is active but has no live Master Content row is not in the base, and a photo matched to it is not
covered; the served tour and its photo are. Runs in one transaction that is rolled back; invented names only."""
import os
import sys
import uuid
from contextlib import asynccontextmanager
from unittest.mock import MagicMock

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.insert(0, os.path.dirname(__file__))
from _constants import BATCH_ID, TENANT_ID as MASTER  # noqa: E402
from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402
from api.routers import admin_photos  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
COUNTRY = "Bhutan"   # a valid country (raw_tours CHECK); the test reads deltas, so other rows do not matter


class _OneConnPool:
    def __init__(self, conn):
        self.conn = conn

    @asynccontextmanager
    async def acquire(self, timeout=None):
        yield self.conn

    def __getattr__(self, name):     # pool.fetch(...) as the Tours list route calls it
        return getattr(self.conn, name)


@pytest_asyncio.fixture
async def conn():
    c = await asyncpg.connect(DSN)
    tr = c.transaction()
    await tr.start()
    try:
        yield c
    finally:
        await tr.rollback()
        await c.close()


async def _raw(c, name):
    tid = uuid.uuid4()
    await c.execute("INSERT INTO silver_aa_internal.raw_tours (tour_id, tenant_id, batch_id, src_name, country, "
                    "duration, source_status) VALUES ($1, $2, $3, $4, $5, '4 days', 'active')",
                    tid, MASTER, BATCH_ID, name, COUNTRY)
    return tid


async def _publish(c, tid, name, status="active"):
    await c.execute("INSERT INTO gold_aa_internal.published_tours (tour_id, generated_content_id, tenant_id, aa_name, "
                    "aa_summary, aa_highlights, master_status, published_at) VALUES ($1, $2, $3, $4, 'S', "
                    "'[]'::jsonb, $5, now())", tid, uuid.uuid4(), MASTER, name, status)


async def _photo(c, tid):
    await c.execute("INSERT INTO shared.place_photo (drive_file_id, drive_root_id, folder_path, country, file_name, "
                    "status, tour_id) VALUES ($1, 'zz-root-aa1127', 'x', $2, 'a.jpg', 'matched', $3)",
                    f"zz-{uuid.uuid4().hex[:8]}", COUNTRY, tid)


@pytest.mark.asyncio
async def test_base_and_covered_count_served_tours_only(conn):
    req = MagicMock()
    req.app.state.pool = _OneConnPool(conn)
    before = _row(await admin_photos.summary(req))
    served = await _raw(conn, "Zz Lantern Ridge Trek")
    await _publish(conn, served, "Zz Lantern Ridge Trek")
    unpublished = await _raw(conn, "Zz Quiet Harbour Walk")              # active raw, never published
    paused = await _raw(conn, "Zz Copper Valley Ride")
    await _publish(conn, paused, "Zz Copper Valley Ride", status="inactive")  # not live Master Content
    for tid in (served, unpublished, paused):
        await _photo(conn, tid)
    after = _row(await admin_photos.summary(req))
    delta = {k: after[k] - before[k] for k in ("active_tours", "tours_covered", "photos", "with_tour")}
    assert delta == {"active_tours": 1, "tours_covered": 1, "photos": 3, "with_tour": 3}


def _row(out):
    rows = [r for r in out["countries"] if r["country"] == COUNTRY]
    return rows[0] if rows else {"active_tours": 0, "tours_covered": 0, "photos": 0, "with_tour": 0}


async def _served_photo(c, tid, *, folder, country=COUNTRY, rendition=True):
    """A matched photo of a tour; with ``rendition`` it has its large rendition, so shared.v_tour_photos serves it."""
    pid = uuid.uuid4()
    await c.execute("INSERT INTO shared.place_photo (id, drive_file_id, drive_root_id, folder_path, country, "
                    "file_name, status, tour_id, s3_key_large) "
                    "VALUES ($1, $2, 'zz-root-aa1345', $3, $4, $5, 'matched', $6, $7)",
                    pid, f"zz-{pid.hex[:12]}", folder, country, f"{pid.hex[:8]}.jpg", tid,
                    "photos/zz-aa1345.jpg" if rendition else None)
    return pid


async def _hand_made(c, name, cover_id):
    """A live hand-made tour (CIS 478) whose cover is a library photo staff picked (CIS 505), not linked by tour_id."""
    import json
    tid = uuid.uuid4()
    await c.execute("INSERT INTO silver_aa_internal.raw_tours (tour_id, tenant_id, batch_id, src_name, country, "
                    "duration, source_status, entry_origin, manual_facts) VALUES ($1, $2, $3, $4, $5, '4 days', "
                    "'active', 'manual', $6::jsonb)", tid, MASTER, BATCH_ID, name, COUNTRY,
                    json.dumps({"v": 1, "name": name, "cover_photo": str(cover_id), "days": [{"title": "Day 1"}]}))
    await _publish(c, tid, name)
    return tid


@pytest.mark.asyncio
async def test_the_my_work_cover_tile_equals_the_overview_kpi(conn):
    """AA-1345: the My work tile "Live tours without a cover photo" and Photos › Overview "Tours with photos" read the
    same set, the cover travellers see (shared.v_tour_photos position 1, catalog.v_tour.cover_photo_path): a served
    tour without a photo adds one to the tile, a served tour with photos in two country folders is covered once, a
    hand-made tour with a picked library cover is covered, a matched photo with no rendition is no cover, and a tour
    that is not served moves neither."""
    from api.routers import admin_photos as ap
    req = MagicMock()
    req.app.state.pool = _OneConnPool(conn)
    before_tile = await ap.tours_without_cover_summary(conn)
    before = (await ap.summary(req))["totals"]
    bare = await _raw(conn, "Zz Amber Gorge Walk")
    await _publish(conn, bare, "Zz Amber Gorge Walk")                       # served, no photo
    two = await _raw(conn, "Zz Ostral Twin Lakes")
    await _publish(conn, two, "Zz Ostral Twin Lakes")                       # served, photos in two folders
    await _served_photo(conn, two, folder="x")
    await _served_photo(conn, two, folder="y", country="Nepal")
    no_rendition = await _raw(conn, "Zz Brindle Salt Flats")
    await _publish(conn, no_rendition, "Zz Brindle Salt Flats")             # served, matched photo, no rendition
    await _served_photo(conn, no_rendition, folder="z", rendition=False)
    library = await _served_photo(conn, None, folder="library")             # a library photo of no tour
    await _hand_made(conn, "Zz Velvet Fern Loop", library)                  # served hand-made tour, picked cover
    unpublished = await _raw(conn, "Zz Hollow Pine Trail")                  # not served
    await _served_photo(conn, unpublished, folder="w")
    tile = await ap.tours_without_cover_summary(conn)
    totals = (await ap.summary(req))["totals"]
    assert tile["total"] - before_tile["total"] == 4
    assert tile["count"] - before_tile["count"] == 2      # the bare tour and the one with no rendition
    assert totals["tours_covered"] - before["tours_covered"] == 2      # the two-folder tour and the hand-made one
    assert tile["count"] == totals["active_tours"] - totals["tours_covered"]
    assert tile["total"] == totals["active_tours"] and tile["oldest_at"] is None


@pytest.mark.asyncio
async def test_the_cover_tile_opens_a_list_whose_total_is_its_count(conn):
    """AA-1254 (S309 UAT D1): the Today tile "Live tours without a cover photo" opens Photos › Tours with
    ?cover=missing; that list holds exactly the tours the tile counts (same served set, same cover test), so its total
    is the tile's number, and the country filter narrows it to that country's part."""
    from api.routers import admin_photos as ap
    req = MagicMock()
    req.app.state.pool = _OneConnPool(conn)
    bare = await _raw(conn, "Zz Amber Gorge Walk")
    await _publish(conn, bare, "Zz Amber Gorge Walk")                       # served, no photo: listed
    no_rendition = await _raw(conn, "Zz Brindle Salt Flats")
    await _publish(conn, no_rendition, "Zz Brindle Salt Flats")             # served, photo with no rendition: listed
    await _served_photo(conn, no_rendition, folder="z", rendition=False)
    covered = await _raw(conn, "Zz Ostral Twin Lakes")
    await _publish(conn, covered, "Zz Ostral Twin Lakes")                   # served with a cover: not listed
    await _served_photo(conn, covered, folder="x")
    unpublished = await _raw(conn, "Zz Hollow Pine Trail")                  # not served: not listed
    tile = await ap.tours_without_cover_summary(conn)
    listed = await ap.tour_coverage(req, cover="missing")
    assert listed["cover"] == "missing" and listed["total"] == tile["count"] == len(listed["tours"])
    ids = {t["tour_id"] for t in listed["tours"]}
    assert {str(bare), str(no_rendition)} <= ids and not ids & {str(covered), str(unpublished)}
    mine = await ap.tour_coverage(req, country=COUNTRY, cover="missing")
    assert {t["tour_id"] for t in mine["tours"]} >= {str(bare), str(no_rendition)}
    assert all(t["country"] == COUNTRY and t["published"] for t in mine["tours"])
    row = next(t for t in mine["tours"] if t["tour_id"] == str(no_rendition))
    assert row["photos"] == 0     # the Tours tab counts photos with a small file; this one has none either
