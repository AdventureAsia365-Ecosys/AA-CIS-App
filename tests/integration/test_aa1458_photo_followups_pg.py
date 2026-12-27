"""AA-1458 (S321) — follow-ups of AA-1414 on real Postgres. Invented Drive ids ('zz1414…'), tours, places and file
names only.

  * a place name of a tour's days that has no located place (geo.tour_place without destination) tells that a photo
    belongs to that country: the photo is flagged without a place suggestion; a name that is no place, or that is a
    usable place of the same country already, is not read;
  * a SYNTHETIC folder whose name matches no tour: linked to a tour by hand, synced again with a later photo (both
    follow the hand link), then unlinked ("no tour": the photos leave the tour, and a later sync keeps them off), then
    given back to the matcher (which finds nothing).
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
from services.photos import photo_places as PP  # noqa: E402
from test_aa1414_folder_links_pg import TAG, _id, w  # noqa: E402,F401
from test_aa1414_photo_places_pg import BOTH, HIDDEN, NEXT_DOOR, _has, x  # noqa: E402,F401


@pytest.mark.asyncio
async def test_an_unlocated_place_of_a_tour_abroad_flags_a_photo_without_a_suggestion(x):  # noqa: F811
    ws = x.w
    await x.place(f"{TAG} Velmora")
    await x.place("Brennic Falls", NEXT_DOOR)
    tour = await ws.tour(f"{TAG} Copper Loop", "4 days")
    await x.visits(tour, f"{TAG} Velmora")
    abroad = await ws.tour(f"{TAG} Highland Circuit", "5 days", country=NEXT_DOOR)
    await x.visits(abroad, "Draskhan Ridge", NEXT_DOOR)                 # no destination: the geocoder never placed it
    await x.visits(abroad, "transfer to the airport", NEXT_DOOR)        # no place at all
    await x.visits(abroad, "Brennic Falls", NEXT_DOOR)                  # a usable place of that country already
    async with ws.pool.acquire() as conn:
        named = {(p.name, p.country_iso2, p.destination_id) for p in await PP.load_unlocated(
            conn, (await PP.load_places(conn)).values())}
    assert ("Draskhan Ridge", "KG", "") in named
    assert not {n for n in named if n[0] in ("transfer to the airport", "Brennic Falls")}

    loop = _id("loop")
    ws.add(loop, f"{TAG} Copper Loop - 4 days", "a1.jpg", "Draskhan Ridge at dawn.jpg")
    await ws.sync()
    await ws.match(dry_run=False)
    assert (await ws.link(loop))["tour_id"] == tour
    dry = (await ws.match(parts=BOTH))["places"]
    assert dry["asked"] == {"wrong_country": 1}
    await ws.match(parts=BOTH, dry_run=False)
    flagged = "Draskhan Ridge at dawn.jpg"
    assert await x.question(flagged) == ("wrong_country", "open", None, "place_abroad", None)
    assert _has(await x.photo(flagged), tour=tour, **HIDDEN)
    item = next(i for i in (await x.listed())["items"] if i["label"].lower().startswith("draskhan"))
    assert (item["found_country"], item["suggestion"]) == (NEXT_DOOR, None)


@pytest.mark.asyncio
async def test_a_synthetic_folder_linked_by_hand_synced_and_unlinked(w):  # noqa: F811
    tour = await w.tour(f"{TAG} Saffron Steppe Walk", "3 days")
    folder, path = _id("synth"), "Zz1458 Synthetic Hand Link - 3 days"
    w.add(folder, path, "zz1458-a1.png")
    await w.sync()
    await w.match(dry_run=False)
    first = await w.link(folder)
    assert first["tour_id"] is None and first["state"] in ("unlinked", "review")
    assert await w.photos(folder) == {"zz1458-a1.png": (None, "auto", "unmatched")}

    linked = await w.decide(folder, "link", tour_id=tour)
    assert (linked["folder"]["state"], linked["folder"]["tour_id"], linked["photos_moved"]) == ("hand", tour, 1)
    version = linked["folder"]["version"]
    w.add(folder, path, "zz1458-a2.png")                                  # added in Drive after the hand link
    out = await w.sync()
    assert out["folders_by_hand"] == 1
    assert await w.photos(folder) == {"zz1458-a1.png": (tour, "manual", "matched"),
                                      "zz1458-a2.png": (tour, "manual", "matched")}
    assert (await w.link(folder))["version"] == version

    unlinked = await w.decide(folder, "no_tour")
    assert (unlinked["folder"]["state"], unlinked["folder"]["reason"], unlinked["folder"]["tour_id"]) == (
        "hand", "no_tour", None)
    gone = await w.photos(folder)
    assert {n: t for n, (t, _s, _st) in gone.items()} == {"zz1458-a1.png": None, "zz1458-a2.png": None}
    await w.sync()
    assert all(t is None for t, _s, _st in (await w.photos(folder)).values())
    assert (await w.link(folder))["state"] == "hand"

    back = await w.decide(folder, "reopen")
    assert back["folder"]["tour_id"] is None and back["folder"]["state"] != "hand"
    await w.sync()
    assert all(t is None for t, _s, _st in (await w.photos(folder)).values())
