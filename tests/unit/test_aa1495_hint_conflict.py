"""AA-1495 — a place's point against the model's hint, in both directions: a wrong point far from a right hint is refused
or repaired; a right point far from a wrong hint is reported and stays where it is. Real places with their public
coordinates; invented names elsewhere. No call: the map search and the model are fakes."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from services.places import geocoder as gc
from services.places import geomatch, guards, hint_gap, hint_recheck, locate, lookup_detail, policy, relookup, validity

KM = policy.SEEDED[policy.HINT_CONFLICT_KEY]
RULES = locate.SearchRules(town_search=True, partial_route=True, hint_km=KM)
OLD_RULES = locate.SearchRules(town_search=True, partial_route=True)

MAHESHWAR, MAHESHWAR_WRONG = (22.18, 75.59), (24.45, 76.31)
DELHI, AHMEDABAD_GATE, BHOPAL = (28.61, 77.21), (23.04, 72.59), (23.26, 77.40)
KOCHI, KOCHI_ROAD = (9.94, 76.26), (9.62, 76.33)
CHICKEN, CHIANG_MAI, KRABI = (7.92, 98.93), (18.78, 98.99), (8.06, 98.92)
UDAIPUR, LAKE_PALACE, LAKE_PALACE_HINT = (24.58, 73.69), (24.575, 73.68), (24.58, 74.58)
BUNDI, TARAGARH, TARAGARH_HINT = (25.44, 75.64), (25.45, 75.64), (25.45, 74.63)
BILASPUR, BILASPUR_HINT = (31.34, 76.76), (22.08, 82.14)          # two towns of one name, 1,121 km apart
INDORE, UJJAIN, GOPAL, GOPAL_HINT = (22.72, 75.86), (23.18, 75.78), (22.72, 75.85), (23.18, 75.78)


def _route(*stops, own=True):
    return guards.TourRoute(stops, tour="t", anchored=own)


def _res(name, at, rtype="city", cc="in"):
    return {"lat": at[0], "lon": at[1], "country_code": cc, "name": name, "result_type": rtype, "place_id": name,
            "rank": {"confidence": 1, "match_type": "full_match"}}


class _Http:
    """Geoapify by (text, type), or by (text, "near") for a repeated search biased to the hint ("near city": of towns)."""

    def __init__(self, answers, hint):
        self.answers, self.calls = answers, []
        self.near = None if hint is None else f"proximity:{hint[1]:.5f},{hint[0]:.5f}"

    async def get(self, _url, params):
        text, kind = params["text"], params.get("type")
        again = any(t == text for t, _ in self.calls)       # the route of a test may pass at the hint itself
        where = " ".join(filter(None, ("near", kind))) if again and params.get("bias") == self.near else kind
        self.calls.append((text, where))
        body = {"results": self.answers.get((text, where), [])}
        return SimpleNamespace(status_code=200, json=lambda: body, headers={})


@pytest.fixture
def geo(monkeypatch):
    async def quiet(*_a, **_k):
        return None
    for name in ("check_circuit", "circuit_outcome", "note_access"):
        monkeypatch.setattr(gc, name, quiet)
    monkeypatch.setattr(gc, "check_switch", lambda: None)

    def make(results, hint):
        g = gc.GeoapifyGeocoder(http=_Http(results, hint), api_key="k", sleep=quiet)
        g._throttle = SimpleNamespace(wait=quiet)
        return g
    return make


@pytest.fixture
def lookup(geo):
    async def go(name, hint, town, results, routes, rules=RULES, country="India"):
        g = geo(results, hint)

        async def generate(_system, _user):
            return json.dumps({name: [*hint, country, town]})
        item = locate.Item((name.lower(),), name, country, routes=routes)
        return (await locate.locate_many([item], generate, g, rules))[item.key], g._http.calls
    return go


# ── the distance ────────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("name,limit", [("Maheshwar", KM), ("Chicken Island", KM), ("Galoya National Park", 2 * KM),
                                        ("Jait Sagar Lake", 2 * KM), ("the Keralan coast", 2 * KM),
                                        ("Chao Phraya River", None)])
def test_the_distance_follows_the_kind_of_place(name, limit):
    assert hint_gap.limit_km(name, KM) == limit


def test_over_needs_both_points_and_the_setting():
    assert round(hint_gap.over("Maheshwar", *MAHESHWAR_WRONG, *MAHESHWAR, KM)) == 263
    assert hint_gap.over("Maheshwar", *MAHESHWAR_WRONG, *MAHESHWAR, None) is None
    assert hint_gap.over("Maheshwar", *MAHESHWAR_WRONG, None, None, KM) is None
    assert hint_gap.over("Rizong Gompa", 34.28, 77.11, 34.33, 76.91, KM) is None


# ── a new lookup ────────────────────────────────────────────────────────────────────────────────────────────────────

MAHESHWAR_MAP = {("Maheshwar", None): [_res("Maheshwar", MAHESHWAR_WRONG, "suburb"), _res("Maheshwar", MAHESHWAR)]}


@pytest.mark.asyncio
async def test_a_town_on_the_route_but_far_from_the_hint_loses_to_the_one_both_sources_name(lookup):
    routes = (_route((24.58, 76.17), own=False),)
    old, _ = await lookup("Maheshwar", MAHESHWAR, "Maheshwar", MAHESHWAR_MAP, routes, OLD_RULES)
    assert (old.point.lat, old.point.lng) == MAHESHWAR_WRONG                 # what the route alone took
    out, calls = await lookup("Maheshwar", MAHESHWAR, "Maheshwar", MAHESHWAR_MAP, routes)
    assert (out.point.lat, out.point.lng, out.point.review_reason) == (*MAHESHWAR, "partial_route")
    assert calls == [("Maheshwar", None)]                                    # the stored candidates answer it: free


@pytest.mark.asyncio
@pytest.mark.parametrize("name,hint,town,wrong,rtype,at", [
    ("Gandhi Smriti", (28.60, 77.21), "Delhi", _res("Delhi Gate", AHMEDABAD_GATE, "amenity"), "amenity", DELHI),
    ("Kochi's bazaars", (9.96, 76.26), "Kochi", _res("Salem - Kochi - Kanyakumari Road", KOCHI_ROAD, "street"), "street",
     KOCHI)])
async def test_the_town_of_a_site_is_a_town_never_a_shop_or_a_road(lookup, name, hint, town, wrong, rtype, at):
    routes = (_route(at), _route(AHMEDABAD_GATE))
    out, calls = await lookup(name, hint, town, {(town, None): [wrong], (town, "city"): [_res(town, at)]}, routes)
    assert (out.point.lat, out.point.lng, out.point.precision, out.point.review_reason) == (*at, "area", "centroid_fallback")
    assert calls[-2:] == [(town, None), (town, "city")]
    none, _ = await lookup(name, hint, town, {(town, None): [wrong]}, routes)
    assert none.point is None and none.reason == locate.REASON_UNCONFIRMED


@pytest.mark.parametrize("rtype,ok", [("city", True), ("suburb", True), ("district", True), ("amenity", False),
                                      ("street", False), ("building", False), ("unknown", False)])
def test_what_counts_as_a_town(rtype, ok):
    cands = geomatch.candidates({"results": [_res("Velmora", DELHI, rtype)]})
    assert (geomatch.accept("Velmora", cands, *DELHI, "in", settlement=True).accepted is not None) is ok
    assert geomatch.accept("Velmora", cands, *DELHI, "in").accepted is not None      # the name itself: as before


@pytest.mark.asyncio
async def test_one_more_search_near_the_hint_finds_the_place_that_fits_both(lookup):
    page = {("Chicken Island", None): [_res("Chicken Island", CHIANG_MAI, "amenity", "th")],
            ("Chicken Island", "near"): [_res("Chicken Island", CHICKEN, "unknown", "th")]}
    both = (_route(CHIANG_MAI), _route(KRABI))
    out, calls = await lookup("Chicken Island", CHICKEN, None, page, both, country="Thailand")
    assert (out.point.lat, out.point.lng) == CHICKEN and calls == [("Chicken Island", None), ("Chicken Island", "near")]
    # near the hint but on no route: neither point is taken
    out, _ = await lookup("Chicken Island", CHICKEN, None, page, (_route(CHIANG_MAI),), country="Thailand")
    assert out.point is None and out.final and out.reason == locate.REASON_HINT_CONFLICT


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["Kal Bhairava", "Rankoth Vehera", "Kal Bhairava Temple"])
async def test_the_search_near_the_hint_finds_a_site_whose_name_has_no_site_word(lookup, name):
    page = {(name, None): [_res(name, INDORE, "amenity")], (name, "near"): [_res(name, UJJAIN, "amenity")]}
    out, calls = await lookup(name, UJJAIN, None, page, (_route(INDORE), _route(UJJAIN)))
    assert (out.point.lat, out.point.lng) == UJJAIN and calls[-1] == (name, "near")
    item = locate.Item((name,), name, "India")
    assert len(calls) == relookup.credits_max(item, True, has_town=False)


@pytest.mark.parametrize("settlement,kind", [(False, None), (True, gc.TOWN_TYPE)])
def test_only_the_town_fallback_asks_near_the_hint_for_towns(settlement, kind):
    steps = gc._steps([("Velmora", "Velmora")], town_search=True, settlement=settlement)
    assert gc._near_step(("Velmora", "Velmora"), steps, DELHI, settlement) == ("Velmora", "Velmora", kind, DELHI)


@pytest.mark.asyncio
async def test_the_search_near_the_hint_asks_the_text_that_disagreed(geo):
    g = geo({("Kelda Camp", None): [_res("Kelda Camp", INDORE, "amenity")],
             ("Kelda Camp", "near"): [_res("Kelda Camp", UJJAIN, "amenity")]}, UJJAIN)
    plan = geomatch.normalise("Velmora to Kelda Camp")
    assert len(plan) > 1 and plan[0] != "Kelda Camp", plan
    got = await g.confirm("Velmora to Kelda Camp", *UJJAIN, "India", routes=(_route(INDORE), _route(UJJAIN)), hint_km=KM)
    assert (got.lat, got.lng) == UJJAIN and g._http.calls[-1] == ("Kelda Camp", "near")


@pytest.mark.asyncio
async def test_a_refusal_keeps_both_points(lookup):
    page = {("Taj Lake Palace", None): [_res("Taj Lake Palace", LAKE_PALACE, "amenity")]}
    out, calls = await lookup("Taj Lake Palace", LAKE_PALACE_HINT, None, page, (_route(UDAIPUR),))
    assert out.point is None and calls == [("Taj Lake Palace", None), ("Taj Lake Palace", "near")]
    d = lookup_detail.parse(out.stored_reason)
    assert lookup_detail.reason_of(out.stored_reason) == "hint_conflict" == lookup_detail.HINT_CONFLICT
    assert (d["hint"], d["at"]) == ("24.58 74.58", "24.57 73.68") or (d["hint"], d["at"]) == ("24.58 74.58", "24.58 73.68")
    words = lookup_detail.in_words(out.stored_reason)
    assert words.startswith("The map search found: Taj Lake Palace (amenity) is 91 km from where the place should be.")
    assert "expected at 24.58, 74.58." in words
    assert relookup.group_of(out.stored_reason) == locate.REASON_UNCONFIRMED and len(out.stored_reason) <= 500


@pytest.mark.asyncio
async def test_no_conflict_no_extra_search(lookup):
    out, calls = await lookup("Velmora Fort", DELHI, None, {}, (_route(DELHI),))
    assert out.reason == locate.REASON_UNCONFIRMED and calls == [("Velmora Fort", None)]


def test_a_name_in_the_local_script_is_judged_the_same_way():
    cands = geomatch.candidates({"results": [_res("城山", CHIANG_MAI, "amenity", "tw")]})
    kw = {"ref_name": "Velmora Temple", "routes": (_route(CHIANG_MAI),)}
    assert gc._accept_native("城山", cands, *KRABI, "tw", **kw).accepted is not None
    assert gc._accept_native("城山", cands, *KRABI, "tw", hint_km=KM, **kw).reasons == ["0:hint_conflict"]


# ── a place on the map, asked again ─────────────────────────────────────────────────────────────────────────────────

def _row(name, at, hint, **meta):
    return {"id": "d1", "name": name, "country": "India", "lat": at[0], "lng": at[1], "hint_lat": hint[0],
            "hint_lng": hint[1], "name_norm": name.lower(), "locality_norm": "",
            "geocoder_meta": json.dumps({"outcome": "accepted", "result_type": "amenity", "hint": list(hint), **meta})}


GATE = {"outcome": "town_fallback", "result_type": "amenity", "town": "Delhi"}
ROAD = {"outcome": "town_fallback", "result_type": "street", "town": "Kochi"}


@pytest.mark.asyncio
@pytest.mark.parametrize("row,page,routes,why", [
    # the night of the day is not located; the one before (Bhopal) is far from the old point
    (_row("Maheshwar", MAHESHWAR_WRONG, MAHESHWAR, result_type="suburb"), MAHESHWAR_MAP,
     (_route(BHOPAL, own=False),), "town_agrees"),
    # its town is right now, so the fort's old point is off the route
    (_row("Maheshwar Fort", MAHESHWAR_WRONG, MAHESHWAR, outcome="town_fallback", result_type="suburb", town="Maheshwar"),
     MAHESHWAR_MAP, (_route(MAHESHWAR),), "old_off_route"),
    (_row("Gandhi Smriti", AHMEDABAD_GATE, (28.60, 77.21), **GATE), {("Delhi", "city"): [_res("Delhi", DELHI)]},
     (_route(DELHI), _route(AHMEDABAD_GATE)), "old_not_a_town"),
    (_row("Kochi's bazaars", KOCHI_ROAD, (9.96, 76.26), **ROAD), {("Kochi", "city"): [_res("Kochi", KOCHI)]},
     (_route(KOCHI),), "old_not_a_town"),
])
async def test_a_wrong_point_is_moved(geo, row, page, routes, why):
    hint = (row["hint_lat"], row["hint_lng"])
    out = await locate.resolve_stored(hint_recheck.item_of(row, routes), hint, hint_recheck.town_of(row), geo(page, hint),
                                      RULES)
    assert hint_recheck.verdict(row, routes, out) == (True, why)
    assert hint_gap.over(row["name"], out.point.lat, out.point.lng, *hint, KM) is None


@pytest.mark.asyncio
@pytest.mark.parametrize("row,page,routes,why", [
    (_row("Taj Lake Palace", LAKE_PALACE, LAKE_PALACE_HINT),
     {("Taj Lake Palace", None): [_res("Taj Lake Palace", LAKE_PALACE, "amenity")]}, (_route(UDAIPUR),), "hint_conflict"),
    (_row("Taragarh Fort", TARAGARH, TARAGARH_HINT),
     {("Taragarh Fort", None): [_res("Taragarh Fort", TARAGARH, "amenity")]}, (_route(BUNDI),), "hint_conflict"),
    # a temple of the same name near the hint, in another town of the same tour: no evidence against the one in use
    (_row("Gopal Mandir", GOPAL, GOPAL_HINT),
     {("Gopal Mandir", None): [_res("Gopal Mandir", GOPAL, "amenity")],
      ("Gopal Mandir", "near"): [_res("Gopal Mandir", UJJAIN, "amenity")]}, (_route(INDORE), _route(UJJAIN)), "both_fit"),
    # nothing but the hint against it: no stop of the tour is located
    (_row("Gopal Mandir", GOPAL, GOPAL_HINT), {("Gopal Mandir", None): [_res("Gopal Mandir", UJJAIN, "amenity")]}, (),
     "both_fit"),
    (_row("Gopal Mandir", GOPAL, GOPAL_HINT), {}, (_route(INDORE),), "unconfirmed_by_geocoder"),
    # the old point near the night before, or on the line between two nights: a person decides
    (_row("Maheshwar", MAHESHWAR_WRONG, MAHESHWAR, result_type="suburb"), MAHESHWAR_MAP, (_route((24.58, 76.17), own=False),), "both_fit"),
    (_row("Maheshwar", MAHESHWAR_WRONG, MAHESHWAR, result_type="suburb"), MAHESHWAR_MAP,
     (_route((25.18, 75.83), BHOPAL, own=False),), "both_fit"),
    # within a day trip of a located night, which is no proof against the old point
    (_row("Maheshwar", MAHESHWAR_WRONG, MAHESHWAR, result_type="suburb"), MAHESHWAR_MAP,
     (_route(INDORE, DELHI, own=False),), "both_fit"),
    # only the night before is located, in the other town: the day's own night may well be where the point is
    (_row("Gopal Mandir", GOPAL, GOPAL_HINT),
     {("Gopal Mandir", None): [_res("Gopal Mandir", GOPAL, "amenity"), _res("Gopal Mandir", UJJAIN, "amenity")]},
     (_route(UJJAIN, own=False),), "both_fit"),
    # one tour sleeps in the other town, a second tour only passes by this one: the point is near a stop of that tour
    (_row("Gopal Mandir", GOPAL, GOPAL_HINT),
     {("Gopal Mandir", None): [_res("Gopal Mandir", GOPAL, "amenity"), _res("Gopal Mandir", UJJAIN, "amenity")]},
     (_route(UJJAIN), _route(INDORE, own=False)), "both_fit"),
    # a town stored as a suburb or a district, between two located nights
    *[(_row("Bilaspur", BILASPUR, BILASPUR_HINT, result_type=kind),
       {("Bilaspur", None): [_res("Bilaspur", BILASPUR, "city"), _res("Bilaspur", BILASPUR_HINT)]},
       (_route((31.10, 77.17), (31.63, 76.50), own=False),), "both_fit") for kind in ("suburb", "district")],
    # the same, on the line from Delhi to Manali, and near one located night
    *[(_row("Bilaspur", BILASPUR, BILASPUR_HINT, result_type="suburb"),
       {("Bilaspur", None): [_res("Bilaspur", BILASPUR, "city"), _res("Bilaspur", BILASPUR_HINT)]},
       (_route(*stops, own=False),), "both_fit") for stops in ((DELHI, (32.24, 77.19)), ((31.10, 77.17),))],
    # the area of a town with no stored type: nothing says it is not the town
    (_row("Bilaspur market", BILASPUR, BILASPUR_HINT, outcome="town_fallback", result_type=None, town="Bilaspur"),
     {("Bilaspur", None): [_res("Bilaspur", BILASPUR_HINT)]}, (), "both_fit"),
    # the night of a tour, between two located nights; the hint is on the other town of that name
    (_row("Bilaspur", BILASPUR, BILASPUR_HINT, result_type="city"),
     {("Bilaspur", None): [_res("Bilaspur", BILASPUR), _res("Bilaspur", BILASPUR_HINT)]},
     (_route((31.10, 77.17), (31.63, 76.50), own=False),), "both_fit"),
    # the same with one located night, far away: still nothing against the point
    (_row("Bilaspur", BILASPUR, BILASPUR_HINT, result_type="city"),
     {("Bilaspur", None): [_res("Bilaspur", BILASPUR_HINT)]}, (_route(DELHI, own=False),), "both_fit"),
])
async def test_a_right_point_stays_whatever_the_hint_says(geo, row, page, routes, why):
    hint = (row["hint_lat"], row["hint_lng"])
    out = await locate.resolve_stored(hint_recheck.item_of(row, routes), hint, hint_recheck.town_of(row), geo(page, hint),
                                      RULES)
    assert hint_recheck.verdict(row, routes, out) == (False, why)


def test_the_same_point_and_another_country_move_nothing():
    row = _row("Taj Lake Palace", LAKE_PALACE, LAKE_PALACE_HINT)
    near = locate.Located(24.60, 73.70, "India", "geoapify")
    assert hint_recheck.verdict(row, (), locate.Outcome(near)) == (False, "same_point")
    assert hint_recheck.verdict(row, (), locate.Outcome(locate.Located(*DELHI, "Nepal", "geoapify"))) == (
        False, "other_country")


@pytest.mark.parametrize("stored,move", [("suburb", True), ("amenity", True), ("city", False), ("unknown", False),
                                         ("district", False), (None, False)])
def test_a_town_moves_only_from_a_point_that_is_no_town(stored, move):
    row = _row("Maheshwar", MAHESHWAR_WRONG, MAHESHWAR, result_type=stored)
    new = locate.Located(*MAHESHWAR, "India", "geoapify", meta={"result_type": "city", "choice": geomatch.HINT_AGREES})
    got = hint_recheck.verdict(row, (_route(BHOPAL, own=False),), locate.Outcome(new))
    assert got == ((True, "town_agrees") if move else (False, "both_fit"))


@pytest.mark.asyncio
async def test_without_a_map_search_nothing_is_asked_again():
    assert await hint_recheck.run_queued(None, gc.ModelOnlyGeocoder(), limit=5) == {}


# ── Places > To fix ─────────────────────────────────────────────────────────────────────────────────────────────────

def _comp(day, name, dest, at, hint, precision="point"):
    return {"source_id": "s1", "day_index": day, "name": name, "name_norm": name.lower(), "destination_id": dest,
            "destination_name": name, "country": "Zedland", "lat": at[0], "lng": at[1], "precision": precision,
            "review_reason": None, "result_type": "city", "hint_lat": hint[0], "hint_lng": hint[1]}


TOURS = [{"source_id": "s1", "tour_id": "s1", "title": "s1", "country": "Zedland", "duration_raw": "3 days",
          "itinerary": "Day 1 — Velmora\nVelmora.\nDay 2 — Kelda\nKelda.\nDay 3 — Ostrand\nVelmora and Ostrand."}]


def test_a_pin_far_from_its_hint_is_listed_once_and_blocks_nothing():
    comps = [_comp(3, "Velmora", "d1", MAHESHWAR_WRONG, MAHESHWAR), _comp(1, "Velmora", "d1", MAHESHWAR_WRONG, MAHESHWAR),
             _comp(2, "Kelda", "d2", DELHI, (28.70, 77.21)), _comp(2, "Brack", "d3", DELHI, (None, None)),
             _comp(3, "Ostrand", "d4", DELHI, MAHESHWAR, "line")]
    before = validity.evaluate(TOURS, comps)
    items = validity.evaluate(TOURS, comps, hint_km=KM)
    (item,) = [i for i in items if i not in before]
    assert (item.check, item.reason, item.day, item.names, item.destination_ids, item.km) == (
        "pin_to_check", "far_from_hint", 1, ["Velmora"], ["d1"], 263)
    assert (item.point, item.hint) == ([24.45, 76.31], [22.18, 75.59]) and "263 km away" in item.detail
    gate = validity.summarize(TOURS, before)["catalog"]["gate"]
    assert validity.summarize(TOURS, items)["catalog"]["gate"] == gate and "far_from_hint" not in validity.GATE_REASONS
    night = [_comp(2, "Velmora", "d1", MAHESHWAR_WRONG, MAHESHWAR)]          # a town the tour only sleeps in
    assert [i.reason for i in validity.evaluate(TOURS, [], nights=night, hint_km=KM) if i.check == "pin_to_check"] == [
        "far_from_hint"]


# ── the request and the price ───────────────────────────────────────────────────────────────────────────────────────

def test_far_places_are_asked_again_only_when_named():
    from api.routers.admin_places import RelocateRequest
    assert hint_recheck.INCLUDE not in RelocateRequest(mode="relookup", country="India").include
    assert relookup.include_list(None) == sorted(relookup.REASONS)
    sent = RelocateRequest(mode="relookup", country="India", include=["far_from_hint"]).include
    assert relookup.include_list(sent) == ["far_from_hint"]


def test_the_price_counts_the_search_near_the_hint_and_no_model_call():
    site, town = hint_recheck.item_of(_row("Velmora Fort", DELHI, DELHI)), hint_recheck.item_of(_row("Velmora", DELHI, DELHI))
    assert relookup.credits_max(site, True, has_town=False) == 2             # the name, then near the hint
    assert relookup.credits_max(town, True, has_town=False) == 3
    assert relookup.credits_max(site, True) == 5                             # and its town three ways
    e = relookup.estimate([], avg_cost=0.02, cost_per_request=0.0, credits_left=100, daily_limit=100, town_search=True,
                          place_credits=7)
    assert (e["model_calls"], e["model_cost_usd"], e["geoapify_credits_max"], e["days"]) == (0, 0.0, 7, 1)


@pytest.mark.asyncio
async def test_the_setting_reaches_the_lookup():
    from shared import settings
    d = settings.definition(policy.HINT_CONFLICT_KEY)
    assert (d.default_value, d.unit, float(d.min_value)) == (30, "km", geomatch.ACCEPT_KM)
    assert await policy.search_rules() == RULES
