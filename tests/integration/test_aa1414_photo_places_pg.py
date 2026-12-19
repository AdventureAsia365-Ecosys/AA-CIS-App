"""AA-1414 (S314) — the place of each photo and the photos of another country on real Postgres (CIS 548): the places and
flags parts of photo_match, the photo_sync after them, the answer route and the pickers. Invented names only.

  * the dry run writes nothing; the apply gives places, asks and hides; a flagged photo is in neither photo view nor the
    library, also after a sync, a folder decision and a whole-folder assign, and comes back when a person says so;
  * a photo of a cross-border tour is not flagged;
  * one answer for every photo of a label, followed by later photos; 409 when the group grew or the suggestion changed;
    a photo of another country leaves its tour and shows in that country's library;
  * a merge moves the suggestion; what a person answered is never asked again, what the matcher closed itself is;
  * the sync does the same once the setting is on; a photo assigned alone answers its own question.
"""
import json
import os
import sys
import uuid

import pytest
import pytest_asyncio
from fastapi import HTTPException

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.insert(0, os.path.abspath(os.path.dirname(__file__)))
from api.routers import admin_photo_folders as APF  # noqa: E402
from api.routers import admin_photos as AP  # noqa: E402
from services.content_workspace import images  # noqa: E402
from services.jobs import photo_match_job as J  # noqa: E402
from services.photos import folder_links as FL  # noqa: E402
from services.photos import photo_places as PP  # noqa: E402
from services.places import merges, validity_fix  # noqa: E402
from test_aa1414_folder_links_pg import COUNTRY, TAG, _id, w  # noqa: E402,F401

NEXT_DOOR = "Kyrgyzstan"
BOTH = ["places", "flags"]


class Places:
    """The world of the folder tests with places: two of the country, one next door."""

    def __init__(self, w):
        self.w, self.ids, self.made = w, {}, []

    async def place(self, name, country=COUNTRY) -> str:
        self.ids[name] = await self.w.pool.fetchval(
            "INSERT INTO shared.destinations (name, country, lat, lng, located_by, geo_status, name_norm, geo_precision) "
            "VALUES ($1, $2, 41.5, 64.5, 'manual', 'ok', geo.name_norm($1), 'point') RETURNING id::text", name, country)
        self.made.append(self.ids[name])
        return self.ids[name]

    async def visits(self, tour, name, country=COUNTRY):
        await self.w.pool.execute(
            """INSERT INTO geo.tour_place (component_id, source_id, tour_id, day_index, name, name_norm, country,
                                           country_norm, destination_id, activity, intensity_level, duration_hint,
                                           text_extract, text_hash)
               VALUES ($1::uuid, $2::text, $2::text::uuid, 1, $3, geo.name_norm($3), $4, lower($4), $5::uuid, 'cultural_heritage',
                       'leisurely', 'half_day', 't', 'h')""", str(uuid.uuid4()), tour, name, country, self.ids.get(name))

    async def photo(self, name) -> dict:
        r = await self.w.pool.fetchrow(
            """SELECT p.status, p.tour_id::text AS tour, p.match_source AS source, d.name AS place,
                      p.destination_match_source AS place_source,
                      EXISTS (SELECT 1 FROM shared.v_tour_photos v WHERE v.photo_id = p.id) AS on_tour,
                      EXISTS (SELECT 1 FROM shared.v_destination_photos v WHERE v.photo_id = p.id) AS on_place
                 FROM shared.place_photo p LEFT JOIN shared.destinations d ON d.id = p.destination_id
                WHERE p.file_name = $1 AND p.drive_source_id = $2::uuid""", name, self.w.source)
        return dict(r)

    async def question(self, name) -> tuple:
        r = await self.w.pool.fetchrow(
            """SELECT r.kind, r.state, d.name AS place, r.reason, r.decided_by FROM shared.photo_place_review r
                 LEFT JOIN shared.destinations d ON d.id = r.suggested_destination_id WHERE r.photo_id = $1::uuid""",
            await self.w.photo_id(name))
        return tuple(r) if r else None

    async def listed(self, kind="country", country=COUNTRY):
        return await APF.review(self.w.req, kind=kind, country=country, state=None, limit=50, offset=0)

    async def answer(self, item, action, **kw):
        suggestion = (item["suggestion"] or {}).get("destination_id") if action == "accept" else None
        body = {"country": item["country"], "kind": item["kind"], "label_key": item["label_key"], "action": action,
                "destination_id": suggestion, "expected": item["photos"], **kw}
        return await APF.decide_place(APF.PlaceDecisionRequest(**body), self.w.req, x_admin_user_id="zz1414")

    async def library(self, country) -> set:
        await self.w.pool.execute("UPDATE shared.place_photo SET sha256 = id::text WHERE drive_source_id = $1::uuid",
                                  self.w.source)                 # every test photo has the same bytes: one file each
        rows = await images.search(self.w.pool, TAG, country=country, limit=200)
        return {r["place_label"] for r in rows}

    async def cleanup(self):
        p, ids = self.w.pool, self.made
        await p.execute("DELETE FROM geo.tour_place WHERE source_id = ANY($1::text[])", self.w.tours)
        await p.execute("DELETE FROM shared.place_photo WHERE drive_source_id = $1::uuid", self.w.source)
        await p.execute("UPDATE shared.destinations SET duplicate_of = NULL WHERE id = ANY($1::uuid[])", ids)
        await p.execute("DELETE FROM shared.destinations WHERE id = ANY($1::uuid[])", ids)


@pytest_asyncio.fixture
async def x(w):  # noqa: F811
    places = Places(w)
    try:
        yield places
    finally:
        await places.cleanup()


async def _ready(x) -> tuple[str, str, str]:
    """(the tour folder, its tour, the folder of places): folders linked, places not looked at yet."""
    w = x.w
    await x.place(f"{TAG} Velmora")
    await x.place(f"{TAG} Tolvina Caves")
    await x.place(f"{TAG} Quillan Bay", NEXT_DOOR)
    tour = await w.tour(f"{TAG} Copper Loop", "4 days")
    await x.visits(tour, f"{TAG} Velmora")
    loop, pictures = _id("loop"), _id("pictures")
    w.add(loop, f"{TAG} Copper Loop - 4 days", "a1.jpg", f"{TAG} Quillan Bay 1.jpg", f"{TAG} Quillan Bay 2.jpg",
          f"{TAG} Tolvina Caves.jpg", f"Road to {TAG} Tolvina Caves.jpg")
    w.add(pictures, f"{TAG} pictures", "sunset.jpg", f"{TAG} Velmora 7.jpg", f"{TAG} Kyrgyzstan lake.jpg")
    await w.sync()
    await w.match(dry_run=False)
    assert (await w.link(loop))["tour_id"] == tour and (await w.link(pictures))["state"] == "library"
    return loop, tour, pictures


HIDDEN = {"status": "unmatched", "on_tour": False, "on_place": False}


def _has(row: dict, **want) -> bool:
    return {k: row[k] for k in want} == want


@pytest.mark.asyncio
async def test_dry_run_apply_and_the_flag_stays_through_every_writer(x):
    w = x.w
    loop, tour, _pictures = await _ready(x)
    dry = (await w.match(parts=BOTH))["places"]
    assert dry["placed"] == {"exact": 2} and dry["asked"] == {"no_place": 1, "place": 1, "wrong_country": 3}
    assert [(a["kind"], a["found_country"], a["photos"]) for a in dry["answers"][:2]] == [
        ("wrong_country", "KG", 2), ("wrong_country", "KG", 1)]
    assert await x.question(f"{TAG} Quillan Bay 1.jpg") is None
    assert _has(await x.photo(f"{TAG} Quillan Bay 1.jpg"), status="matched", on_tour=True)

    done = (await w.match(parts=BOTH, dry_run=False))["places"]["written"]
    assert done == {"placed": 2, "asked": 5, "hidden": 2, "closed": 0, "followed": 0}
    assert _has(await x.photo(f"{TAG} Velmora 7.jpg"), status="matched", on_place=True, place_source="auto")
    assert _has(await x.photo(f"{TAG} Tolvina Caves.jpg"), place=f"{TAG} Tolvina Caves", on_tour=True)
    assert await x.question(f"Road to {TAG} Tolvina Caves.jpg") == (
        "place", "open", f"{TAG} Tolvina Caves", "route", None)
    assert (await x.photo(f"Road to {TAG} Tolvina Caves.jpg"))["on_tour"]          # unsure of the place: still shown
    flagged = f"{TAG} Quillan Bay 1.jpg"
    assert _has(await x.photo(flagged), tour=tour, **HIDDEN)
    assert await x.question(flagged) == ("wrong_country", "open", f"{TAG} Quillan Bay", "place_abroad", None)
    assert f"{TAG} Quillan Bay" not in await x.library(COUNTRY) | await x.library(NEXT_DOOR)

    await w.sync()
    assert _has(await x.photo(flagged), tour=tour, **HIDDEN)
    await w.decide(loop, "link", tour_id=tour)
    assert _has(await x.photo(flagged), tour=tour, source="manual", **HIDDEN)
    await AP.assign(await w.photo_id("a1.jpg"), AP.AssignRequest(tour_id=tour), w.req, x_admin_secret=None,
                    x_admin_user_id="zz1414")
    assert _has(await x.photo(flagged), **HIDDEN)
    await w.pool.execute(AP.FOLDER_ASSIGN_SQL, COUNTRY, f"{TAG} Copper Loop - 4 days", tour, await w.photo_id("a1.jpg"))
    assert _has(await x.photo(flagged), **HIDDEN)
    again = (await w.match(parts=BOTH, dry_run=False))["places"]
    assert again["written"] == {"placed": 0, "asked": 0, "hidden": 0, "closed": 0, "followed": 0}

    item = next(i for i in (await x.listed())["items"] if i["photos"] == 2)
    assert (item["found_country"], item["suggestion"]["name"], item["tours"]) == (
        NEXT_DOOR, f"{TAG} Quillan Bay", [f"{TAG} Copper Loop"])
    assert (await x.answer(item, "dismiss"))["changed"] == 2
    assert _has(await x.photo(flagged), status="matched", tour=tour, on_tour=True)
    await w.sync()
    await w.match(parts=BOTH, dry_run=False)
    assert (await x.photo(flagged))["on_tour"] and (await x.question(flagged))[1] == "dismissed"


@pytest.mark.asyncio
async def test_a_tour_that_crosses_the_border_keeps_its_photos(x):
    w = x.w
    _loop, tour, _pictures = await _ready(x)
    await x.visits(tour, "Zz 1414 Other Town", NEXT_DOOR)
    dry = (await w.match(parts=BOTH))["places"]
    assert dry["asked"]["wrong_country"] == 1 and dry["unchanged"]["on_route"] == 2        # only the library photo


@pytest.mark.asyncio
async def test_an_accepted_country_moves_the_photos_and_later_ones_follow(x):
    w = x.w
    loop, tour, _pictures = await _ready(x)
    await w.pool.execute("UPDATE shared.place_photo SET photo_kind = 'body', sort_order = 1 WHERE id = $1::uuid",
                         await w.photo_id(f"{TAG} Quillan Bay 2.jpg"))
    await w.match(parts=BOTH, dry_run=False)
    item = next(i for i in (await x.listed())["items"] if i["photos"] == 2)
    with pytest.raises(HTTPException) as grown:
        await x.answer(item, "accept", expected=1)
    with pytest.raises(HTTPException) as changed:
        await x.answer(item, "accept", destination_id=x.ids[f"{TAG} Velmora"])
    assert (grown.value.status_code, changed.value.status_code) == (409, 409) and grown.value.detail["photos"] == 2
    done = await x.answer(item, "accept")
    assert (done["photos"], done["changed"], done["left_tour"], done["state"]) == (2, 2, 2, "accepted")
    got = await x.photo(f"{TAG} Quillan Bay 2.jpg")
    assert _has(got, status="matched", tour=None, source="manual", place_source="manual", on_place=True)
    assert await w.pool.fetchval("SELECT photo_kind FROM shared.place_photo WHERE id = $1::uuid",
                                 await w.photo_id(f"{TAG} Quillan Bay 2.jpg")) is None
    assert f"{TAG} Quillan Bay" in await x.library(NEXT_DOOR) and f"{TAG} Quillan Bay" not in await x.library(COUNTRY)
    with pytest.raises(HTTPException) as gone:
        await x.answer(item, "dismiss")
    assert gone.value.status_code == 404
    audit = await w.pool.fetch("SELECT actor, details::text AS d FROM acp_shared.audit_log WHERE action = "
                               "'photo_place.decided' AND resource_id = $1", f"UZ:wrong_country:{item['label_key']}")
    accepted = [(a["actor"], d["left_tour"]) for a in audit if (d := json.loads(a["d"]))["decision"] == "accept"]
    assert accepted and set(accepted) == {("admin:zz1414", 2)}

    w.add(loop, f"{TAG} Copper Loop - 4 days", f"{TAG} Quillan Bay 3.jpg")
    await w.sync()
    await w.decide(loop, "link", tour_id=tour)                        # a photo set alone does not follow the folder
    assert (await x.photo(f"{TAG} Quillan Bay 2.jpg"))["tour"] is None
    later = (await w.match(parts=BOTH, dry_run=False))["places"]
    assert later["followed"] == 1 and later["written"]["followed"] == 1
    assert _has(await x.photo(f"{TAG} Quillan Bay 3.jpg"), tour=None, place=f"{TAG} Quillan Bay", on_place=True)
    assert (await x.question(f"{TAG} Quillan Bay 3.jpg"))[1] == "accepted"
    await w.sync()
    assert _has(await x.photo(f"{TAG} Quillan Bay 3.jpg"), tour=None, place=f"{TAG} Quillan Bay", on_place=True)


@pytest.mark.asyncio
async def test_the_same_words_about_two_countries_are_two_questions(x):
    w = x.w
    _loop, _tour, pictures = await _ready(x)
    w.add(pictures, f"{TAG} pictures", "Happy guests Maldives.jpg", "Happy guests Cambodia.jpg")
    await w.sync()
    await w.match(parts=BOTH, dry_run=False)
    cards = {i["found_country"]: i for i in (await x.listed())["items"]}
    assert (cards["Maldives"]["photos"], cards["Cambodia"]["photos"]) == (1, 1)
    await x.answer(cards["Maldives"], "dismiss")
    w.add(pictures, f"{TAG} pictures", "Happy guests Maldives 2.jpg", "Happy guests Cambodia 2.jpg")
    await w.sync()
    later = (await w.match(parts=BOTH, dry_run=False))["places"]["written"]
    assert (later["followed"], later["asked"]) == (0, 1)                 # "right here" changes no photo without a tour
    assert (await x.question("Happy guests Maldives 2.jpg"))[1] == "dismissed"
    assert (await x.question("Happy guests Cambodia 2.jpg"))[1] == "open"
    await x.answer(next(i for i in (await x.listed())["items"] if i["found_country"] == "Cambodia"), "set",
                   destination_id=x.ids[f"{TAG} Quillan Bay"])
    assert (await x.photo("Happy guests Cambodia.jpg"))["place"] == f"{TAG} Quillan Bay"
    assert (await x.photo("Happy guests Maldives.jpg"))["place"] is None


@pytest.mark.asyncio
async def test_a_label_says_which_of_its_photos_are_on_a_live_tour(x):
    w = x.w
    _loop, tour, _pictures = await _ready(x)
    await w.match(parts=BOTH, dry_run=False)

    async def live() -> dict:
        items = (await x.listed("place"))["items"] + (await x.listed())["items"]
        assert all(i["country_iso2"] == "UZ" for i in items)
        return {(i["kind"], i["photos"]): i["live"] for i in items}
    nothing = {"photos": 0, "tours": [], "tour_count": 0}
    assert set(map(str, (await live()).values())) == {str(nothing)}                          # the tour is not published
    await w.pool.execute("INSERT INTO gold_aa_internal.published_tours (tour_id, generated_content_id, aa_name, "
                         "aa_highlights, master_status) VALUES ($1::uuid, $1::uuid, $2, '[]'::jsonb, 'active')",
                         tour, f"{TAG} Copper Loop")
    try:
        got = await live()
        assert got["place", 1] == {"photos": 1, "tours": [f"{TAG} Copper Loop"], "tour_count": 1}
        assert got["no_place", 1] == got["wrong_country", 2] == nothing                      # no tour; hidden already
        card = next(i for i in (await x.listed("place"))["items"] if i["kind"] == "place")
        assert card["suggestion"]["country_iso2"] == "UZ"
        await w.pool.execute("UPDATE gold_aa_internal.published_tours SET deleted_at = now() "
                             "WHERE tour_id = $1::uuid", tour)
        assert (await live())["place", 1] == nothing
    finally:
        await w.pool.execute("DELETE FROM gold_aa_internal.published_tours WHERE tour_id = $1::uuid", tour)
    found = (await AP.destinations(w.req, country=None, q=f"{TAG} quillan"))["destinations"]
    assert [d["country_iso2"] for d in found] == ["KG"]


@pytest.mark.asyncio
async def test_a_later_photo_a_person_gave_its_tour_stays_there(x):
    """An answer about other photos of the label is not followed off a tour that a person gave this photo alone; a
    person's own answer takes it off."""
    w = x.w
    loop, tour, _pictures = await _ready(x)
    await w.match(parts=BOTH, dry_run=False)
    card = next(i for i in (await x.listed("place"))["items"] if i["kind"] == "place")
    done = await x.answer(card, "set", destination_id=x.ids[f"{TAG} Quillan Bay"])
    assert (done["photos"], done["left_tour"]) == (1, 1)
    alone, late, other = (f"Road to {TAG} Tolvina Caves {n}.jpg" for n in (2, 3, 4))
    w.add(loop, f"{TAG} Copper Loop - 4 days", alone, late, other)
    await w.sync()
    await w.assign(alone, tour_id=tour)
    await w.pool.execute("UPDATE shared.place_photo SET photo_kind = 'body', sort_order = 1 WHERE id = $1::uuid",
                         await w.photo_id(alone))
    async with w.pool.acquire() as conn:
        plans, world = await PP.plan_sources(conn, [w.source], BOTH)
        await w.assign(late, tour_id=tour)                               # between the plan and the write
        assert (await PP.apply_plans(conn, plans, world))["followed"] == 1
    assert _has(await x.photo(other), tour=None, place=f"{TAG} Quillan Bay")
    for name in (alone, late):
        assert _has(await x.photo(name), tour=tour, source="manual", status="matched", on_tour=True, place=None)
    again = (await w.match(parts=BOTH, dry_run=False))["places"]
    assert again["unchanged"]["by_hand"] == 2 and again["written"]["followed"] == 0
    assert await w.pool.fetchval("SELECT photo_kind FROM shared.place_photo WHERE id = $1::uuid",
                                 await w.photo_id(alone)) == "body"


@pytest.mark.asyncio
async def test_a_country_without_a_place_a_rejection_and_the_place_questions(x):
    w = x.w
    _loop, _tour, pictures = await _ready(x)
    await w.match(parts=BOTH, dry_run=False)
    listed = await x.listed()
    assert listed["counts"] == {"folder": {"items": 0, "photos": 0}, "place": {"items": 2, "photos": 2},
                                "country": {"items": 2, "photos": 3}} and listed["total"] == 2
    lake = next(i for i in listed["items"] if i["photos"] == 1)
    assert lake["suggestion"] is None and lake["found_country"] == NEXT_DOOR
    assert (await x.answer(lake, "accept"))["place"] is None
    assert _has(await x.photo(f"{TAG} Kyrgyzstan lake.jpg"), status="unmatched", place=None)

    labels = {i["kind"]: i for i in (await x.listed("place"))["items"]}
    assert labels["no_place"]["label_key"] == f"sunset @ {pictures}"
    with pytest.raises(HTTPException) as nothing:
        await x.answer(labels["no_place"], "accept")
    with pytest.raises(HTTPException) as which:
        await x.answer(labels["no_place"], "set")
    assert (nothing.value.status_code, which.value.status_code) == (422, 422)
    await x.answer(labels["no_place"], "set", destination_id=x.ids[f"{TAG} Velmora"])
    assert _has(await x.photo("sunset.jpg"), place=f"{TAG} Velmora", place_source="manual", status="matched")
    await x.answer(labels["place"], "reject")
    assert (await x.photo(f"Road to {TAG} Tolvina Caves.jpg"))["status"] == "rejected"
    w.add(pictures, f"{TAG} pictures", "sunset 2.jpg")
    w.add(_id("more"), f"{TAG} more pictures", "sunset 3.jpg", f"Road to {TAG} Tolvina Caves 2.jpg")
    await w.sync()
    await w.match(parts=["folders", *BOTH], dry_run=False)
    assert (await x.photo("sunset 2.jpg"))["place"] == f"{TAG} Velmora"                  # the same folder
    assert (await x.question("sunset 3.jpg"))[:2] == ("no_place", "open")                # another folder: asked
    assert (await x.question(f"Road to {TAG} Tolvina Caves 2.jpg"))[:2] == ("place", "open")   # a rejection is not followed


@pytest.mark.asyncio
async def test_a_merge_moves_the_suggestion_and_a_new_place_closes_the_question(x):
    w = x.w
    await _ready(x)
    keeper = await x.place(f"{TAG} Quillan Bay Harbour", NEXT_DOOR)
    await w.match(parts=BOTH, dry_run=False)
    async with w.pool.acquire() as conn:       # geo.place_merge (257) is not in this replay: the pointers are what counts
        await conn.execute("UPDATE shared.destinations SET duplicate_of = $2::uuid WHERE id = $1::uuid",
                           x.ids[f"{TAG} Quillan Bay"], keeper)
        assert (await merges.repoint_dangling(conn))["shared.photo_place_review"] == 2
    assert ("shared.photo_place_review", ("photo_id",), "suggested_destination_id") in validity_fix.REPOINT
    assert (await x.question(f"{TAG} Quillan Bay 1.jpg"))[2] == f"{TAG} Quillan Bay Harbour"
    # the country gets a place of that name: the question answers itself and the photo shows again
    await w.pool.execute("UPDATE shared.destinations SET name = $2, name_norm = geo.name_norm($2) WHERE id = $1::uuid",
                         x.ids[f"{TAG} Quillan Bay"], f"{TAG} Quillan Bay old")
    await x.place(f"{TAG} Quillan Bay")
    done = (await w.match(parts=BOTH, dry_run=False))["places"]["written"]
    assert (done["placed"], done["closed"]) == (2, 2)
    assert _has(await x.photo(f"{TAG} Quillan Bay 1.jpg"), status="matched", on_tour=True, on_place=True)
    assert (await x.question(f"{TAG} Quillan Bay 1.jpg"))[1::2] == ("dismissed", PP.R_RESOLVED)


@pytest.mark.asyncio
async def test_the_sync_matches_places_once_the_setting_is_on(x, monkeypatch):
    w = x.w
    loop, _tour, _pictures = await _ready(x)
    assert (await w.sync())["place_match"] is None and await x.question("sunset.jpg") is None

    async def on():
        return True
    monkeypatch.setattr("services.photos.policy.place_match_on_sync", on)
    w.add(loop, f"{TAG} Copper Loop - 4 days", f"{TAG} Tolvina Caves 9.jpg")
    out = (await w.sync())["place_match"]
    assert out["written"]["placed"] == 3 and out["written"]["hidden"] == 2
    assert (await x.photo(f"{TAG} Tolvina Caves 9.jpg"))["on_place"]
    assert (await w.sync(limit=1)).get("place_match") is None                            # a trial run writes no place

    async def broken(*_a):
        raise RuntimeError("zz")
    monkeypatch.setattr(PP, "plan_sources", broken)
    assert (await w.sync())["place_match"] == {"error": "RuntimeError"}                  # the photos are synced anyway


@pytest.mark.asyncio
async def test_a_source_without_folder_links_waits(x):
    w = x.w
    await x.place(f"{TAG} Velmora")
    w.add(_id("pictures"), f"{TAG} pictures", f"{TAG} Velmora 7.jpg")
    await w.sync()
    res = await w.match(parts=BOTH, dry_run=False)
    assert res["places"]["sources"][0]["stopped"] == J.FOLDERS_FIRST and res["places"]["photos"] == 0
    assert (await x.photo(f"{TAG} Velmora 7.jpg"))["place"] is None


@pytest.mark.asyncio
async def test_a_place_library_source_is_matched_without_folder_links(x):
    """S316: a place library has no tour to know first. Its photos get a place, a question or a flag with no link row,
    also a photo stored without its Drive folder (synced before the links existed)."""
    w = x.w
    await x.place(f"{TAG} Velmora")
    await x.place(f"{TAG} Quillan Bay", NEXT_DOOR)
    await x.place("Zzqorvath", NEXT_DOOR)                     # a one-word place of the country next door
    flat = _id("flat")
    w.add(flat, "", f"{TAG} Velmora 7.jpg", "sunset.jpg", f"{TAG} Quillan Bay 3.jpg", "Zzqorvath Airport 2.jpg",
          "Sunset Maldives 4.jpg")
    await w.sync()
    await w.pool.execute("UPDATE shared.drive_source SET kind = 'place_library' WHERE id = $1::uuid", w.source)
    await w.pool.execute("UPDATE shared.place_photo SET drive_folder_id = NULL WHERE file_name = 'sunset.jpg' "
                         "AND drive_source_id = $1::uuid", w.source)
    async with w.pool.acquire() as conn:
        assert await PP.places_open(conn, w.source) and not await FL.source_open(conn, w.source)

    res = (await w.match(parts=BOTH, dry_run=False))["places"]
    assert res["sources"][0]["stopped"] is None and res["photos"] == 5
    assert res["written"] == {"placed": 1, "asked": 4, "hidden": 0, "closed": 0, "followed": 0}
    assert _has(await x.photo(f"{TAG} Velmora 7.jpg"), place=f"{TAG} Velmora", on_place=True)
    assert await x.question("sunset.jpg") == ("no_place", "open", None, "no_place_of_country", None)
    assert await x.question(f"{TAG} Quillan Bay 3.jpg") == (
        "wrong_country", "open", f"{TAG} Quillan Bay", "place_abroad", None)
    assert await x.question("Zzqorvath Airport 2.jpg") == ("wrong_country", "open", "Zzqorvath", "place_abroad", None)
    assert (await x.question("Sunset Maldives 4.jpg"))[:2] == ("wrong_country", "open")
    assert await w.pool.fetchval("SELECT count(*) FROM shared.photo_folder_link WHERE drive_source_id = $1::uuid",
                                 w.source) == 0


@pytest.mark.asyncio
async def test_the_night_sync_leaves_a_place_library_nobody_applied_alone(x, monkeypatch):
    """S316 review: only the administrator's photo_match (dry run read, then apply) opens a place library without folder
    links; the night photo_sync with the setting on writes no place, question or flag there."""
    w = x.w
    await x.place(f"{TAG} Velmora")
    await x.place("Zzqorvath", NEXT_DOOR)
    w.add(_id("flat"), "", f"{TAG} Velmora 7.jpg", "Zzqorvath Airport 2.jpg")
    await w.sync()
    await w.pool.execute("UPDATE shared.drive_source SET kind = 'place_library' WHERE id = $1::uuid", w.source)

    async def on():
        return True
    monkeypatch.setattr("services.photos.policy.place_match_on_sync", on)
    async with w.pool.acquire() as conn:
        assert await PP.places_open(conn, w.source) and await PP.sync_source(conn, w.source) is None
    w.add(_id("flat"), "", "Zzqorvath Airport 3.jpg")
    assert (await w.sync())["place_match"] is None
    assert (await x.photo(f"{TAG} Velmora 7.jpg"))["place"] is None
    assert await x.question("Zzqorvath Airport 2.jpg") is None and await x.question("Zzqorvath Airport 3.jpg") is None


@pytest.mark.asyncio
async def test_a_photo_assigned_alone_answers_its_own_question(x):
    w = x.w
    _loop, tour, _pictures = await _ready(x)
    await w.match(parts=BOTH, dry_run=False)
    one, two = f"{TAG} Quillan Bay 1.jpg", f"{TAG} Quillan Bay 2.jpg"
    await w.assign(one, tour_id=tour)
    assert _has(await x.photo(one), status="matched", on_tour=True)
    assert (await x.question(one))[1:4:2] == ("dismissed", PP.R_ONE_PHOTO) and (await x.photo(two))["status"] == "unmatched"
    await w.assign(two, reject=True)
    assert (await x.question(two))[1:4:2] == ("dismissed", PP.R_REJECTED)
    await w.assign(f"Road to {TAG} Tolvina Caves.jpg", tour_id=tour)
    assert (await x.question(f"Road to {TAG} Tolvina Caves.jpg"))[1] == "open"             # its place is still unknown
    await w.match(parts=BOTH, dry_run=False)
    assert (await x.photo(one))["on_tour"]


@pytest.mark.asyncio
async def test_the_assign_route_across_countries_and_the_pickers(x):
    w = x.w
    _loop, tour, _pictures = await _ready(x)
    abroad = await w.tour(f"{TAG} Quillan Ride", "9 days", country=NEXT_DOOR)
    pid, bay = await w.photo_id("a1.jpg"), x.ids[f"{TAG} Quillan Bay"]

    async def assign(**kw):
        try:
            await AP.assign(pid, AP.AssignRequest(whole_folder=False, **kw), w.req, x_admin_secret=None,
                            x_admin_user_id="zz1414")
            return 200
        except HTTPException as e:
            return e.status_code
    assert await assign(tour_id=abroad) == 422 and await assign(destination_id=bay) == 422
    assert await assign(tour_id=str(uuid.uuid4())) == 422 and await assign(tour_id=tour, destination_id=bay) == 422
    assert await assign(destination_id=bay, allow_other_country=True) == 200
    await x.visits(abroad, f"{TAG} Velmora")                              # that tour also goes to the photo's country
    assert await assign(tour_id=abroad) == 200
    await x.visits(tour, f"{TAG} Quillan Bay", NEXT_DOOR)                 # this tour goes next door
    assert await assign(tour_id=tour, destination_id=bay) == 200

    found = (await AP.tours(w.req, country=None, q=f"{TAG} 9 quillan"))["tours"]
    assert [(t["id"], t["country"], t["duration"]) for t in found] == [(abroad, NEXT_DOOR, "9 days")]
    assert tour in [t["id"] for t in (await AP.tours(w.req, country=COUNTRY, q=None))["tours"]]
    found = (await AP.destinations(w.req, country=None, q=f"{TAG} quillan"))["destinations"]
    assert [(d["id"], d["country"]) for d in found] == [(bay, NEXT_DOOR)]
    with pytest.raises(HTTPException) as vague:
        await AP.tours(w.req, country=None, q="a")
    assert vague.value.status_code == 422


@pytest.mark.asyncio
async def test_who_follows_a_persons_folder_decision(x):
    """A photo set by hand to the folder's old tour leaves it when a person moves the folder, not when the matcher does;
    a photo without a tour that a person placed stays."""
    w = x.w
    loop, tour, _pictures = await _ready(x)
    other = await w.tour(f"{TAG} Misty Ridge Trek", "3 days")
    await w.assign("a1.jpg", tour_id=tour)
    await w.assign(f"{TAG} Tolvina Caves.jpg", reject=True)
    await w.pool.execute("UPDATE shared.place_photo SET status = 'unmatched' WHERE id = $1::uuid",
                         await w.photo_id(f"{TAG} Tolvina Caves.jpg"))
    async with w.pool.acquire() as conn:      # the matcher switches the folder
        await FL.move_photos(conn, loop, "auto", other, "exact", was_hand=False, previous_tour=tour)
        assert (await x.photo("a1.jpg"))["tour"] == tour
        await FL.move_photos(conn, loop, "auto", tour, "exact", was_hand=False, previous_tour=other)
    done = await w.decide(loop, "link", tour_id=other)
    assert (await x.photo("a1.jpg"))["tour"] == other and done["photos_kept"] == 0
    await w.decide(loop, "no_tour")
    assert _has(await x.photo(f"{TAG} Tolvina Caves.jpg"), tour=None, source="manual")


@pytest.mark.asyncio
async def test_an_empty_folder_claims_no_tour(x):
    w = x.w
    loop, tour, _pictures = await _ready(x)
    await w.decide(loop, "link", tour_id=tour)
    async with w.pool.acquire() as conn:
        assert tour in [h["tour_id"] for h in await conn.fetch(FL.HELD_SQL)]
        await conn.execute("UPDATE shared.photo_folder_link SET photos = 0 WHERE drive_folder_id = $1", loop)
        assert tour not in [h["tour_id"] for h in await conn.fetch(FL.HELD_SQL)]
