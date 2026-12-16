"""AA-1414 (S314) — GET /admin/photos/coverage on real Postgres: each live tour under one cover level (the chain the pool
serves) in its country, and the folders and photos of each Drive source. Invented names only; the world of
test_aa1414_photo_places_pg.py."""
import os
import sys

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.insert(0, os.path.abspath(os.path.dirname(__file__)))
from api.routers import admin_photo_folders as APF  # noqa: E402
from services.photos import coverage  # noqa: E402
from test_aa1414_folder_links_pg import COUNTRY, MASTER, TAG, _id, w  # noqa: E402,F401
from test_aa1414_photo_places_pg import BOTH, NEXT_DOOR, _ready, x  # noqa: E402,F401


async def _publish(w, tour):  # noqa: F811
    await w.pool.execute(
        """INSERT INTO gold_aa_internal.published_tours (tour_id, generated_content_id, tenant_id, aa_name, aa_summary,
                                                         aa_highlights, master_status, published_at)
           VALUES ($1::uuid, gen_random_uuid(), $2::uuid, 'Zz', 'S', '[]'::jsonb, 'active', now())""", tour, MASTER)


@pytest.mark.asyncio
async def test_tours_per_cover_level_and_folders_and_photos_per_source(x):  # noqa: F811
    w = x.w  # noqa: F811
    loop, own, _pictures = await _ready(x)
    by_place, bare = await w.tour(f"{TAG} Misty Ridge Trek", "3 days"), await w.tour(f"{TAG} Heron Cruise", "9 days")
    abroad = await w.tour(f"{TAG} Quillan Ride", "9 days", country=NEXT_DOOR)
    await x.visits(by_place, f"{TAG} Velmora")
    for tour in (own, by_place, bare, abroad):
        await _publish(w, tour)
    try:
        await w.match(parts=BOTH, dry_run=False)
        w.add(_id("odd"), f"{TAG} Misty Ridge Trek - 8 days", "o1.jpg")                # the length differs: to review
        await w.sync()
        got = await APF.coverage(w.req, country=COUNTRY)
        assert [c["country"] for c in got["countries"]] == [COUNTRY]
        tours = got["countries"][0]["tours"]
        assert tours == {"live": 3, "tour": 1, "place": 1, "nearby": 0, "country": 0, "none": 1}
        source = next(s for s in got["countries"][0]["sources"] if s["source_id"] == w.source)
        assert {k: source[k] for k in coverage.SOURCE_NUMBERS} == {
            "folders": 3, "folders_linked": 1, "folders_waiting": 1, "folders_unlinked": 0, "folders_places": 1,
            "photos": 9, "photos_with_place": 2, "photos_flagged": 3} and source["matched"] is True
        assert got["totals"]["tours"]["live"] == 3 and got["totals"]["photos_flagged"] == 3
        everywhere = await APF.coverage(w.req, country=None)
        next_door = next(c for c in everywhere["countries"] if c["country"] == NEXT_DOOR)
        assert next_door["tours"]["none"] >= 1 and next_door["sources"] == []
        await w.decide(loop, "no_tour")
        source = next(s for s in (await APF.coverage(w.req, country=COUNTRY))["countries"][0]["sources"]
                      if s["source_id"] == w.source)
        assert (source["folders_linked"], source["folders_unlinked"]) == (0, 1)
    finally:
        await w.pool.execute("DELETE FROM gold_aa_internal.published_tours WHERE tour_id = ANY($1::uuid[])", w.tours)
