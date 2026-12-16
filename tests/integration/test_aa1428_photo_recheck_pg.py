"""AA-1428 (S314) on real Postgres: the automatic photo places and the stored place covers follow a tour whose places
were built again (photo_match part ``recheck``). Invented names only.

  * the dry run writes nothing; the apply moves a photo to the tour's new place, clears a place nothing confirms, keeps
    one the file name still shows, places a photo the tour names now; a person's place, a place of a tour whose places
    are unknown and a second run change nothing;
  * a cover this system set on a place that lost its last photo is emptied, a cover a person set stays;
  * the automatic run waits for a running photo_sync, and one queued run absorbs the next request without ever touching
    the run an administrator asked for.
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.insert(0, os.path.abspath(os.path.dirname(__file__)))
from services.jobs import photo_match_job as J  # noqa: E402
from services.photos import place_recheck as R  # noqa: E402
from services.photos import sync as S  # noqa: E402
from shared.jobs.registry import Reschedule  # noqa: E402
from test_aa1414_folder_links_pg import TAG, _id, w  # noqa: E402,F401
from test_aa1414_photo_places_pg import x  # noqa: E402,F401


async def _built(x, tour, *names):
    """The tour's places after a place build."""
    await x.w.pool.execute("DELETE FROM geo.tour_place WHERE source_id = $1", tour)
    for name in names:
        await x.visits(tour, name)


async def _cover(x, name):
    return await x.w.pool.fetchval("SELECT cover_image_url FROM shared.destinations WHERE id = $1::uuid", x.ids[name])


async def _set(x, file, place, source):
    await x.w.pool.execute("UPDATE shared.place_photo SET destination_id = $2::uuid, destination_match_source = $3 "
                           "WHERE file_name = $1 AND drive_source_id = $4::uuid", file, x.ids[place], source,
                           x.w.source)


@pytest.fixture
def names():
    return [f"{TAG} {n}" for n in ("Velmora", "Corran Ridge", "Tolvina Caves", "Old Mill")]


async def _world(x, names):
    velmora, ridge, caves, mill = names
    for n in names:
        await x.place(n)
    tour = await x.w.tour(f"{TAG} Copper Loop", "4 days")
    await _built(x, tour, velmora, mill)
    folder = _id("loop")
    x.w.add(folder, f"{TAG} Copper Loop - 4 days", f"{velmora} 1.jpg", "view from the road.jpg", f"{ridge} top.jpg",
            f"{mill} 3.jpg", f"{caves} 4.jpg")
    await x.w.sync()
    await x.w.match(dry_run=False)
    await _set(x, "view from the road.jpg", mill, "auto")       # given while the tour still named the mill
    await _set(x, f"{mill} 3.jpg", mill, "auto")
    await _set(x, f"{caves} 4.jpg", velmora, "manual")           # a person's choice
    return tour


async def _recheck(x, **kw):
    return await x.w.match(parts=["recheck"], **kw)


@pytest.mark.asyncio
async def test_the_places_of_the_photos_follow_the_tour(x, names):  # noqa: F811
    velmora, ridge, caves, mill = names
    tour = await _world(x, names)
    await _built(x, tour, velmora, ridge, caves)                  # the new text names the ridge, not the mill

    dry = await _recheck(x)
    assert dry["dry_run"] is True and "written" not in dry["recheck"] and "purge_job" not in dry["recheck"]
    assert (await x.photo("view from the road.jpg"))["place"] == mill

    done = (await _recheck(x, dry_run=False))["recheck"]
    assert done["written"] == {"changed": 1, "placed": 1} and done["clear"] == 1 and done["move"] == 0, done
    assert (await x.photo("view from the road.jpg"))["place"] is None       # nothing in its name shows the mill
    assert (await x.photo("view from the road.jpg"))["on_tour"] is True     # and it stays on its tour
    assert (await x.photo(f"{mill} 3.jpg"))["place"] == mill                # its own name still does
    assert (await x.photo(f"{ridge} top.jpg"))["place"] == ridge            # the tour names it now
    assert (await x.photo(f"{caves} 4.jpg"))["place"] == velmora            # set by a person
    assert done["purge_job"] and (await _recheck(x, dry_run=False))["recheck"]["written"] == {"changed": 0, "placed": 0}


@pytest.mark.asyncio
async def test_a_merged_place_moves_and_an_unknown_tour_waits(x, names):  # noqa: F811
    velmora, ridge, caves, mill = names
    tour = await _world(x, names)
    await x.w.pool.execute("UPDATE shared.destinations SET duplicate_of = $2::uuid WHERE id = $1::uuid",
                           x.ids[velmora], x.ids[caves])
    await _built(x, tour)                                          # the new build has not landed yet
    assert (await _recheck(x, dry_run=False))["recheck"]["checked"] == 0
    await x.w.pool.execute(
        "UPDATE shared.place_photo SET file_name = $2 WHERE file_name = $1", f"{velmora} 1.jpg", f"{caves} 9.jpg")
    await _built(x, tour, caves)
    done = (await _recheck(x, dry_run=False))["recheck"]
    assert done["move"] == 1 and (await x.photo(f"{caves} 9.jpg"))["place"] == caves


@pytest.mark.asyncio
async def test_the_covers_follow_the_photos(x, names):  # noqa: F811
    velmora, ridge, caves, mill = names
    tour = await _world(x, names)
    await _built(x, tour, velmora, ridge, mill)
    await _recheck(x, dry_run=False)
    assert (await _cover(x, mill) or "").startswith(S.public_base() + "/content/photos/")
    await x.w.pool.execute("UPDATE shared.destinations SET cover_image_url = 'https://example.test/by-hand.jpg' "
                           "WHERE id = $1::uuid", x.ids[caves])
    await x.w.pool.execute("UPDATE shared.place_photo SET status = 'rejected' WHERE destination_id = $1::uuid",
                           x.ids[mill])
    await _recheck(x, dry_run=False)
    assert await _cover(x, mill) is None and await _cover(x, caves) == "https://example.test/by-hand.jpg"


@pytest.mark.asyncio
async def test_the_automatic_run_waits_for_a_sync_and_is_one_job(x, monkeypatch):  # noqa: F811
    pool = x.w.pool
    clear = "DELETE FROM shared.job WHERE kind = ANY($1::text[])"
    kinds = [J.KIND, "photo_sync"]
    await pool.execute(clear, kinds)
    try:
        asked = await pool.fetchval("INSERT INTO shared.job (kind, payload) VALUES ('photo_match', "
                                    "'{\"dry_run\": true, \"parts\": [\"folders\"]}') RETURNING id::text")
        first = await R.enqueue_after_places(pool, reason="tour_graph_build")
        assert await R.enqueue_after_places(pool, reason="photo_sync") == first != asked
        assert await pool.fetchval("SELECT payload ? 'coalesced' FROM shared.job WHERE id = $1::uuid", asked) is False
        await pool.execute("INSERT INTO shared.job (kind, status, locked_by, locked_until) "
                           "VALUES ('photo_sync', 'running', 'w', now() + interval '1 minute')")
        assert (await _recheck(x, dry_run=False))["stopped"] == "photo_sync_running"
        with pytest.raises(Reschedule):
            await _recheck(x, dry_run=False, trigger=R.TRIGGER)
    finally:
        await pool.execute(clear, kinds)


@pytest.mark.asyncio
@pytest.mark.parametrize("on_sync,trigger,moved", [(False, R.TRIGGER, False), (True, R.TRIGGER, True), (False, None, True)])
async def test_the_automatic_run_searches_the_country_only_when_the_setting_is_on(  # noqa: F811
        x, names, monkeypatch, on_sync, trigger, moved):
    """The photo is named after a place of the country its tour does not visit."""
    velmora, ridge, caves, mill = names
    tour = await _world(x, names)
    await x.w.pool.execute("UPDATE shared.place_photo SET file_name = $2 WHERE file_name = $1", "view from the road.jpg",
                           f"{ridge} 7.jpg")                       # its place is the mill, an automatic one
    await _built(x, tour, velmora, caves)                          # the tour left the mill; the ridge is not on it either

    async def setting():
        return on_sync
    monkeypatch.setattr("services.photos.policy.place_match_on_sync", setting)
    kw = {"trigger": trigger} if trigger else {}
    done = (await _recheck(x, dry_run=False, **kw))["recheck"]
    assert (done["move"], done["wait"], done["country_wide"]) == ((1, 0, True) if moved else (0, 1, False)), done
    assert (await x.photo(f"{ridge} 7.jpg"))["place"] == (ridge if moved else mill)
