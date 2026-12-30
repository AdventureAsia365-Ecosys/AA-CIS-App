"""AA-1491 — which tour of CIS an imported row is held against, the match list, and what Duplicate Review shows. Invented
tours only. The queries run on Postgres in tests/integration/test_aa1491_duplicate_review_pg.py."""
from __future__ import annotations

import pytest

from services.ingestion import match_list, near_duplicate as nd, policy, tour_match, upload_preview as up

DAYS = [
    "Day 1 arrive in the orchard village of Orrin, meet the miller and share a welcome supper beside the old water wheel.",
    "Day 2 climb the granite ridge above Velmora, rest at the shepherd hut and picnic where the two valleys open.",
    "Day 3 paddle a cedar canoe across Lake Zorvane, land on heron island and camp under the lantern trees.",
    "Day 4 cycle the salt road to Kavora harbour, visit the rope makers and taste smoked perch at the quay.",
    "Day 5 ride the narrow railway through nine tunnels, stop at the copper mine museum and sleep in a station house.",
    "Day 6 walk the marsh boardwalk at dawn, listen for bitterns and drive home along the amber dunes.",
]
FULL = "\n".join(DAYS)
SHORT = "\n".join(DAYS[:2])
OTHER = ("Day 1 land at the glacier strip and sort crampons. Day 2 rope up for the blue icefall. Day 3 storm day in the tent "
         "with cards and cocoa. Day 4 summit push by moonlight, then descend to the hot springs for a long soak.")


def _tour(name="Orrin Orchard Loop", itinerary=FULL, tour_id="old", **over):
    return {"tour_id": tour_id, "src_name": name, "src_itineraries": itinerary, "duration": "6 days",
            "provider": "Kavora Trails Co", "country": "Laos", "src_subtitle": None, "sku": None, **over}


def _held(row, *tours, **kw):
    return nd.classify(row, list(tours), **kw).duplicate


def test_a_shorter_copy_waits_beside_the_long_tour_and_a_different_tour_does_not():
    found = _held(_tour("Miller And Ridge", SHORT, duration="2 days"), _tour())
    assert (found.how, found.tour_id) == (nd.PART, "old") and found.itinerary_sim < 0.5
    assert _held(_tour("Icefall Days", OTHER), _tour()) is None
    assert _held(_tour("Miller And Ridge", SHORT), _tour(), in_file=True) is None      # versions of one supplier's trips


def test_a_few_words_prove_nothing():
    """A one-line itinerary stands word for word in many tours."""
    assert _held(_tour("Miller Supper", "share a welcome supper beside the old water wheel"), _tour()) is None
    assert _held(_tour("Miller Supper"), _tour(itinerary="welcome supper")) is None


def test_a_reworded_itinerary_waits_as_similar(monkeypatch):
    reworded = FULL.replace("miller", "baker").replace("picnic", "lunch").replace("heron", "otter").replace(
        "perch", "trout").replace("bitterns", "cranes").replace("rope makers", "weavers").replace("cocoa", "tea")
    monkeypatch.setattr(policy, "near_duplicate_limits",
                        lambda: policy.NearDuplicateLimits(0.9, 0.8, 0.6, 0.8, 1.0, 0.5))
    found = nd.classify(_tour("Baker Loop", reworded), [_tour()], policy.near_duplicate_limits())
    assert found.duplicate.how == nd.ALIKE and "Nearly the same itinerary" in found.message()


def test_the_older_shares_decide_what_their_guides_say():
    """The words of the two CIS 583 settings (NEXT_cis): same itinerary, then name, in NearDuplicateLimits."""
    def limits(same=0.9, name=0.8):
        return policy.NearDuplicateLimits(same, name, 0.6, 0.8, 0.7, 0.5)

    row, tour = _tour("Baker Loop", FULL.replace("miller", "baker")), _tour()
    assert [_held(row, tour, limits=limits(same=s)).how for s in (0.9, 1.0)] == [nd.SAME, nd.PART]   # it still waits
    assert _held(row, tour, limits=limits(), in_file=True) is not None
    assert _held(row, tour, limits=limits(same=1.0), in_file=True) is None
    abroad = _tour("Orrin Orchard Valley Loop", country="Vietnam")                   # name share 0.75
    assert _held(_tour(), abroad, limits=limits()) is None
    assert _held(_tour(), abroad, limits=limits(name=0.7)).how == nd.SAME


def test_a_deleted_tour_without_an_itinerary_is_found_by_its_route_and_days():
    from datetime import datetime, timezone
    route = "Orrin - Velmora - Zorvane - Kavora"
    gone = _tour("Old Lake Road", None, src_subtitle=route, key_deleted_at=datetime(2026, 10, 2, tzinfo=timezone.utc))
    row = _tour("Overland To Kavora", src_subtitle="Orrin → Velmora → Zorvane → Kavora")
    got = nd.classify(row, [gone])
    assert got.duplicate.how == nd.ROUTE and "deleted on 2026-10-02" in got.message()
    assert _held({**row, "duration": "9 days"}, gone) is None
    # a live tour that only holds a part of the text gives way to the whole route (the staff workbook has this case)
    longer = _tour("Six Days And More", FULL + "\n" + OTHER + " Day 15 cross the tundra plateau by reindeer sled, " 
                   "mend snowshoes, brew juniper tea and watch auroras above frozen fjords before flying south again."
                   , tour_id="long", duration="16 days")
    assert _held(row, longer, gone).how == nd.ROUTE


def test_among_equal_texts_the_same_days_then_a_live_tour_win():
    row = _tour("New Name")
    assert _held(row, _tour(tour_id="a", duration="9 days"), _tour(tour_id="b")).tour_id == "b"
    assert _held(row, _tour(tour_id="a", live=False), _tour(tour_id="b", itinerary=FULL + " Extra.")).tour_id == "b"


class _Conn:
    def __init__(self, tours):
        self.tours = tours

    async def fetch(self, sql, *args):
        return self.tours


def _found(tour_id, itinerary, duration, live=True):
    return {"tour_id": tour_id, "source_group_id": None, "src_name": "Orrin Orchard Loop", "provider": "Kavora Trails Co",
            "country": "Laos", "duration": duration, "src_itineraries": itinerary, "same_provider": True, "live": live,
            "key_deleted_at": None}


@pytest.mark.asyncio
async def test_a_same_name_match_takes_the_tour_with_the_same_itinerary_not_the_newest():
    newest, right = _found("newest", OTHER, "10 days"), _found("right", FULL, "6 days")
    match = await tour_match.match_existing(_Conn([newest, right]), "t", _tour())
    assert match["tour_id"] == "right"
    # no itinerary is alike: the number of days decides, then the newest
    match = await tour_match.match_existing(
        _Conn([_found("newest", OTHER, "10 days"), _found("days", OTHER, "6 days")]), "t", _tour())
    assert match["tour_id"] == "days"
    match = await tour_match.match_existing(
        _Conn([_found("newest", OTHER, "10 days"), _found("older", OTHER, "9 days")]), "t", _tour())
    assert match["tour_id"] == "newest"


async def _place(monkeypatch, row, same_name=None, tours=(), listed=None):
    async def match(*_a):
        return same_name

    monkeypatch.setattr(up, "match_existing", match)
    placer = up.RowPlacer(None, "t", nd.Checker(_Conn(list(tours)), "t"), listed)
    return (await placer.place_all([row], {}))[0]


@pytest.mark.asyncio
async def test_a_tour_of_the_same_name_gives_way_to_the_tour_with_the_itinerary(monkeypatch):
    limits = policy.near_duplicate_limits()
    weak = {**_found("name-only", OTHER, "6 days"), "fit": nd.fit(nd.Likeness(0.1), True, limits)}
    same = {**_found("name-only", FULL, "6 days"), "fit": nd.fit(nd.Likeness(1.0), True, limits)}
    other = _tour("Another Name", tour_id="itinerary")
    assert (await _place(monkeypatch, _tour(), weak, [other])).tour_id == "itinerary"
    assert (await _place(monkeypatch, _tour(), same, [other])).tour_id == "name-only"
    assert (await _place(monkeypatch, _tour(), weak)).tour_id == "name-only"


LISTED = {"tour_id": "listed", "source_group_id": "group", "src_name": "Old Icefall", "duration": "4 days",
          "provider": "Kavora Trails Co", "live": True, "key_deleted_at": None}


@pytest.mark.asyncio
async def test_a_listed_pair_wins_over_every_likeness_but_not_over_a_missing_itinerary(monkeypatch):
    listed = {"LA-ORR-26001": LISTED}
    row = _tour("New Orrin", sku=" la-orr-26001 ")
    placed = await _place(monkeypatch, row, tours=[_tour("Another Name")], listed=listed)
    assert (placed.kind, placed.tour_id, placed.group_id) == ("review", "listed", "group")
    assert placed.entry["reason"] == "match_list" and "Old Icefall" in placed.entry["message"]
    placed = await _place(monkeypatch, {**row, "src_itineraries": "To follow."}, listed=listed)
    assert placed.kind == "blocked"


ID = "aa149100-0000-4000-8000-000000000001"


@pytest.mark.asyncio
@pytest.mark.parametrize("pairs,problem", [
    ([{"sku": " ", "tour_id": ID}], "line 1: the SKU is missing"),
    ([{"sku": "LA-ORR-26001", "tour_id": "aa149100"}], "the tour id is not valid"),
    ([{"sku": "LA-ORR-26001", "tour_id": ID}, {"sku": "la-orr-26001", "tour_id": ID[:-1] + "2"}], "two different tours"),
    ([{"sku": "LA-ORR-26001", "tour_id": ID}], "no tour in CIS has the id given for LA-ORR-26001"),
])
async def test_a_wrong_match_list_is_refused(pairs, problem):
    with pytest.raises(ValueError, match=problem):
        await match_list.load(_Conn([]), "t", pairs)


@pytest.mark.asyncio
async def test_the_match_list_is_optional_bounded_and_reports_the_skus_not_in_the_file(monkeypatch):
    assert await match_list.load(None, "t", None) == {}
    assert match_list.unused({"LA-ORR-26001": LISTED, "LA-ORR-26002": LISTED}, [{"sku": "la-orr-26002"}, {}]) == [
        "LA-ORR-26001"]
    monkeypatch.setattr(policy, "upload_max_tours", lambda: 1)
    with pytest.raises(ValueError, match="The limit is 1"):
        await match_list.load(None, "t", [{"sku": f"LA-ORR-2600{n}", "tour_id": ID} for n in (1, 2)])


def _compared(new, old, matched="old"):
    from api.routers.admin_pipeline.uploads import _compare_itineraries
    return _compare_itineraries({"src_itineraries": new}, {"src_itineraries": old, "matched_tour_id": matched})


def test_duplicate_review_says_how_alike_the_itineraries_are():
    same = _compared(FULL, FULL)
    assert (same["likeness"], same["low_likeness"], same["much_shorter"]) == (1.0, False, False)
    other = _compared(OTHER, FULL)
    assert other["likeness"] < 0.5 and other["low_likeness"] and not other["is_copy"]
    cut = _compared(SHORT, FULL)                      # few common words, yet the same trip: not "low likeness"
    assert cut["is_copy"] and cut["much_shorter"] and not cut["low_likeness"]
    none = _compared(FULL, None)
    assert none["likeness"] is None and none["low_likeness"] and not none["much_shorter"]
    assert not _compared(FULL, None, matched=None)["low_likeness"]


def test_the_warnings_follow_the_settings(monkeypatch):
    monkeypatch.setattr(policy, "much_shorter_share", lambda: 0.0)
    monkeypatch.setattr(policy, "near_duplicate_limits",
                        lambda: policy.NearDuplicateLimits(0.9, 0.8, 0.6, 0.8, 0.7, 0.0))
    assert not _compared(SHORT, FULL)["much_shorter"] and not _compared(OTHER, FULL)["low_likeness"]
