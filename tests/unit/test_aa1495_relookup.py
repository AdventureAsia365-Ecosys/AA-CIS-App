"""AA-1495 — refused place names are looked up again: the towns-only search, the town of a phrase, a partly located
route, the reason that is kept, the relookup request, its price and its place in the work queue. Real towns with their
public coordinates; invented names elsewhere. No call: the map search and the model are fakes."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from services.places import geocoder as gc
from services.places import geomatch, guards, locate, lookup_detail, policy, relookup, validity
from services.places.llm import ESTIMATE_USD, LOCATE_STAGE

INDORE, MAHESHWAR, HINDOLA = (22.72, 75.86), (22.18, 75.59), (22.33, 75.40)
BHOPAL, DELHI, MUMBAI, KOLKATA = (23.26, 77.41), (28.61, 77.21), (19.08, 72.88), (22.57, 88.36)
AURANGABAD, BHUBANESWAR, PURI, TEZPUR = (19.88, 75.34), (20.30, 85.82), (19.81, 85.83), (26.63, 92.80)
ON = locate.SearchRules(town_search=True, partial_route=True)


def _open(*stops):
    """The stops of the days before and after: the use day's own night is not located."""
    return guards.TourRoute(stops, tour="t", anchored=False)


def _res(name, at, rtype="city", cc="in"):
    return {"lat": at[0], "lon": at[1], "country_code": cc, "name": name, "result_type": rtype, "place_id": name,
            "rank": {"confidence": 1, "match_type": "full_match"}}


class _Http:
    """Geoapify by (text, type): a list of results each."""

    def __init__(self, answers):
        self.answers, self.calls = answers, []

    async def get(self, _url, params):
        self.calls.append((params["text"], params.get("type")))
        body = {"results": self.answers.get(self.calls[-1], [])}
        return SimpleNamespace(status_code=200, json=lambda: body, headers={})


@pytest.fixture
def lookup(monkeypatch):
    async def quiet(*_a, **_k):
        return None
    for name in ("check_circuit", "circuit_outcome", "note_access"):
        monkeypatch.setattr(gc, name, quiet)
    monkeypatch.setattr(gc, "check_switch", lambda: None)

    async def go(name, answer, results, *, routes=(), rules=ON, country="India"):
        http = _Http(results)
        g = gc.GeoapifyGeocoder(http=http, api_key="k", sleep=quiet)
        g._throttle = SimpleNamespace(wait=quiet)

        async def generate(_system, _user):
            return json.dumps({name: answer})
        item = locate.Item((name.lower(),), name, country, routes=routes)
        out = (await locate.locate_many([item], generate, g, rules))[item.key]
        return out, http.calls
    return go


# ── the towns-only search ───────────────────────────────────────────────────────────────────────────────────────────

SHOPS = [_res("Velmora Hospital", (23.9, 72.1), "amenity"), _res("Velmora Stores", (23.9, 72.1), "amenity"),
         _res("Velmora", (23.9, 72.2), "county")]
TOWN = (23.85, 72.11)


@pytest.mark.asyncio
async def test_a_town_hidden_behind_its_homonyms_is_found_by_the_towns_only_search(lookup):
    answer = [*TOWN, "India", "Velmora"]
    found = {("Velmora", None): [_res("Velmora", (23.9, 72.2), "county")] * 3, ("Velmora", "city"): [_res("Velmora", TOWN)]}
    out, calls = await lookup("Velmora", answer, found)
    assert (out.point.lat, out.point.lng, out.point.precision, out.point.review_reason) == (*TOWN, "point", None)
    assert calls == [("Velmora", None), ("Velmora", "city")]
    assert out.point.meta["searched_type"] == "city"
    off, calls = await lookup("Velmora", answer, found, rules=locate.SearchRules())
    assert off.point is None and calls == [("Velmora", None)]


@pytest.mark.asyncio
async def test_the_second_search_keeps_the_distance_rule(lookup):
    far = (TOWN[0] + 2.7, TOWN[1])        # a route 300 km away, with its own night located
    out, _ = await lookup("Velmora", [*TOWN, "India", "Velmora"], {("Velmora", "city"): [_res("Velmora", TOWN)]},
                          routes=(guards.TourRoute((far,), tour="t", anchored=True),))
    assert out.point is None and out.reason == locate.REASON_UNCONFIRMED


@pytest.mark.asyncio
@pytest.mark.parametrize("site", ["Velmora Fort", "Velmora Mandir", "Velmora Bazaar"])
async def test_a_site_gets_no_towns_only_search_of_its_own(lookup, site):
    out, calls = await lookup(site, [*TOWN, "India"], {(site, "city"): [_res(site, TOWN)]})
    assert out.point is None and calls == [(site, None)]


@pytest.mark.asyncio
async def test_a_null_answer_with_a_route_gets_it_too(lookup):
    out, calls = await lookup("Velmora", None, {("Velmora", "city"): [_res("Velmora", TOWN)]}, routes=(_open(TOWN),))
    assert out.point is not None and calls[-1] == ("Velmora", "city")


# ── the town of a phrase ────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["Velmora Fort", "temples of Velmora"])
async def test_a_phrase_that_holds_its_own_town_gets_the_towns_area(lookup, name):
    out, _ = await lookup(name, [*TOWN, "India", "Velmora"], {("Velmora", None): [_res("Velmora", TOWN)]})
    assert (out.point.lat, out.point.precision, out.point.review_reason) == (TOWN[0], "area", "centroid_fallback")


@pytest.mark.asyncio
async def test_a_town_is_not_searched_twice_as_its_own_town(lookup):
    _, calls = await lookup("Velmora", [*TOWN, "India", "velmora"], {}, rules=locate.SearchRules())
    assert calls == [("Velmora", None)]


# ── a partly located route (the cities of the C2 read, design section 11) ───────────────────────────────────────────

@pytest.mark.parametrize("name,at,routes", [
    ("Maheshwar", MAHESHWAR, (_open(DELHI),)),
    ("Indore", INDORE, (_open(BHOPAL),)),
    ("Aurangabad", AURANGABAD, (_open(MUMBAI),)),
    ("Bhubaneswar", BHUBANESWAR, (_open(KOLKATA), _open(KOLKATA))),
    ("Tezpur", TEZPUR, (_open(DELHI),)),
])
def test_a_town_off_a_partly_located_route_is_taken_when_both_sources_agree(name, at, routes):
    cand = geomatch.candidates({"results": [_res(name, at)]})

    def judge(hint=at, cands=cand, on=True, over=routes, **kw):
        return geomatch.accept(name, cands, *hint, "in", routes=over, partial_route=on, **kw)
    assert judge().choice == geomatch.HINT_AGREES
    assert judge(on=False).reasons == ["0:off_route"]                                   # today's answer
    assert judge(hint=(at[0] + 0.27, at[1])).accepted is None                           # the model 30 km off
    assert judge(cands=geomatch.candidates({"results": [_res(name, at, "suburb")]})).accepted is None
    assert judge(over=(*routes, guards.TourRoute(routes[0], anchored=True))).accepted is None
    assert judge(over=(tuple(routes[0]),)).accepted is None                             # a plain tuple is anchored
    assert judge(settlement=True).accepted is None                                      # the town of a site


@pytest.mark.parametrize("name,at,routes", [
    ("Bhubaneswar", BHUBANESWAR, (_open(PURI, KOLKATA),)),      # 35 km from the line between the two nights
    ("Maheshwar", MAHESHWAR, (_open(HINDOLA), _open(DELHI))),   # 28 km from Hindola Mahal, located since
    ("Allahabad", (25.44, 81.85), ()),                          # no night near it: the model's point decides
])
def test_these_pass_by_the_rule_of_today(name, at, routes):
    v = geomatch.accept(name, geomatch.candidates({"results": [_res(name, at)]}), *at, "in", routes=routes)
    assert v.accepted is not None and v.choice is None


@pytest.mark.asyncio
async def test_the_switch_reaches_the_search_and_flags_the_place(lookup):
    results = {("Indore", None): [_res("Indore", INDORE)]}
    out, _ = await lookup("Indore", [*INDORE, "India", "Indore"], results, routes=(_open(BHOPAL),))
    assert (out.point.lat, out.point.review_reason, out.point.precision) == (INDORE[0], "partial_route", "point")
    off, _ = await lookup("Indore", [*INDORE, "India", "Indore"], results, routes=(_open(BHOPAL),),
                          rules=locate.SearchRules(town_search=True))
    assert off.point is None


@pytest.mark.asyncio
async def test_a_site_of_another_city_stays_refused(lookup):
    beijing, xian = (39.90, 116.40), (34.34, 108.94)
    out, _ = await lookup("City Wall", [*beijing, "China", "Beijing"], {
        ("City Wall", None): [_res("City Wall", beijing, "amenity", "cn")],
        ("Beijing", None): [_res("Beijing", beijing, "city", "cn")]}, routes=(_open(xian),), country="China")
    assert out.point is None and out.reason == locate.REASON_UNCONFIRMED


# ── answers stay with their names ───────────────────────────────────────────────────────────────────────────────────

def test_an_answer_never_moves_to_another_name():
    labels = ["Velmora", "Kelda", "Ostrand", "Brack"]
    raw = ('{"Ostrand": [3, 3, "India"], "Velmora": [9, 9, "India"], "Velmora": [1, 1, "India"], '
           '"Nowhere": [5, 5, "India"], "Brack": null}')
    got = locate.read_answer(raw, labels)
    assert {k: v.lat for k, v in got.items() if not isinstance(v, str)} == {"Ostrand": 3.0, "Velmora": 1.0}
    assert (got["Kelda"], got["Brack"]) == (locate.REASON_MISSING, locate.REASON_NULL)


# ── the reason that is kept ─────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_a_refusal_keeps_its_evidence(lookup):
    routes = (_open(DELHI),)
    out, _ = await lookup("Maheshwar", [*MAHESHWAR, "India", "Maheshwar"], {
        ("Maheshwar", None): [_res("Other: place; x", MAHESHWAR, "amenity"), _res("Maheshwar", MAHESHWAR)]},
        routes=routes, rules=locate.SearchRules())
    assert out.final and out.reason == locate.REASON_UNCONFIRMED
    d = lookup_detail.parse(out.stored_reason)
    assert (d["v"], d["rt"], d["stops"], d["anchored"], d["hint"]) == (
        lookup_detail.RULE_VERSION, lookup_detail.route_hash(routes), "1", "0", "22.18 75.59")
    assert d["seen"].startswith("Maheshwar city off_route 733km hint 0km | Other place x amenity name")
    assert out.stored_reason.split(":")[0] == locate.REASON_UNCONFIRMED and out.stored_reason.count(":") == 1


@pytest.mark.asyncio
async def test_a_null_keeps_the_route_it_had(lookup):
    out, calls = await lookup("Velmora", None, {})
    d = lookup_detail.parse(out.stored_reason)
    assert calls == [] and (out.reason, d["stops"], "hint" in d) == (locate.REASON_NULL, "0", False)
    assert lookup_detail.refused_by_current_rule(out.stored_reason, ())
    assert not lookup_detail.refused_by_current_rule(out.stored_reason, (_open(DELHI),))


def test_the_strict_part_stays_first_and_the_text_fits():
    seen = [{"name": "V" * 200, "type": "amenity", "why": "name", "route_km": 9999.0, "hint_km": 9999.0}] * 9
    seen = [{**s, "name": s["name"] + str(i)} for i, s in enumerate(seen)] + [
        {"name": f"{i} " + "W" * 80, "type": "street", "why": "distance"} for i in range(5)]
    text = lookup_detail.join("unconfirmed_by_geocoder:strict=kind,match",
                              lookup_detail.build((_open(DELHI),), (1.0, 2.0), seen))
    assert text.startswith("unconfirmed_by_geocoder:strict=kind,match;v=") and len(text) <= 500
    assert lookup_detail.parse(text)["strict"] == "kind,match"


def test_the_route_hash_follows_the_stops_only():
    h = lookup_detail.route_hash
    assert h((_open(DELHI), _open(MUMBAI))) == h((_open(MUMBAI), _open(DELHI), _open(DELHI)))
    assert h((_open(DELHI),)) != h((_open(DELHI, MUMBAI),)) and h(()) != h((_open(DELHI),))


@pytest.mark.parametrize("stored,words", [
    ("unconfirmed_by_geocoder", "Looked up before the reasons were kept."),
    ("unconfirmed_by_geocoder:strict=kind", "Looked up before the reasons were kept."),
    ("unconfirmed_by_geocoder:v=a;rt=b;stops=1;anchored=0;seen=Velmora Kel county type 3km",
     "The map search found: Velmora Kel (district) has the name but is not the place itself."),
    ("unconfirmed_by_geocoder:v=a;rt=b;stops=1;anchored=0;seen=Velmora city off_route 734km hint 1km | Kel amenity name",
     "The map search found: Velmora (city) is 734 km from the tour's route; Kel (amenity) is another place."),
    ("unconfirmed_by_geocoder:v=a;rt=b;stops=0;anchored=0",
     "The map search found nothing with this name. No night near this day is on the map yet."),
    ("unknown_to_model:v=a;rt=b;stops=0;anchored=0",
     "The place is not known, and no night near this day is on the map yet to check a search against."),
    ("outside_country_bbox", "The lookup put this place outside the country, and no map search confirmed another point."),
    ("unknown_country:Zed", "The lookup gave a country that could not be read."),
    ("malformed_answer", "The lookup gave no usable answer for this name."),
    ("geoapify: HTTP 500", "The lookup failed before this place could be checked."),
    (None, "Looked up before the reasons were kept."),
    ("unknown_to_model:v=a;rt=b;stops=2;anchored=1", "The map search found nothing with this name."),
])
def test_the_reason_in_words(stored, words):
    assert lookup_detail.in_words(stored) == words


# ── the work queue ──────────────────────────────────────────────────────────────────────────────────────────────────

def test_an_unknown_name_is_one_finding_and_blocks_nothing():
    tours = [{"source_id": s, "tour_id": s, "title": s, "country": "Zedland", "duration_raw": "1 day",
              "itinerary": "Day 1 — Velo\nA walk."} for s in ("s1", "s2")]

    def name(source, day, n, error):
        return {"source_id": source, "day_index": day, "name": n, "name_norm": n.lower(), "country_norm": "zedland",
                "locality_norm": "", "last_error": error}
    names = [name("s1", 3, "Velmora", "unconfirmed_by_geocoder"), name("s1", 2, "Velmora", "unconfirmed_by_geocoder"),
             name("s2", 1, "Kelda", "unknown_to_model:v=a;rt=b;stops=0;anchored=0")]
    before = validity.summarize(tours, validity.evaluate(tours, []))
    items = validity.evaluate(tours, [], names)
    assert [(i.source_id, i.reason, i.day, i.names) for i in items] == [
        ("s1", "place_not_confirmed", 2, ["Velmora"]), ("s2", "place_not_known", 1, ["Kelda"])]
    after = validity.summarize(tours, items)
    assert after["catalog"]["gate"] == before["catalog"]["gate"] and after["catalog"]["gate"]["pass"]
    assert after["catalog"]["checks"]["not_located"]["items"] == 2
    assert set(relookup.REASONS.values()) - {relookup.OTHER} == {relookup.group_of(r) for r in locate.FINAL_REASONS}


@pytest.mark.parametrize("stored,group", [
    ("unconfirmed_by_geocoder:strict=kind", "unconfirmed_by_geocoder"), ("unknown_to_model", "unknown_to_model"),
    ("outside_country_polygon", "other"), ("unknown_country:Zed", "other"), ("locate: timeout", "other"),
    (None, "other"), ("non_place:generic", None)])
def test_every_reason_but_a_non_place_can_be_asked_again(stored, group):
    assert relookup.group_of(stored) == group


def test_a_town_accepted_on_a_partial_route_is_a_pin_to_check_and_blocks_nothing():
    tours = [{"source_id": "s1", "tour_id": "s1", "title": "s1", "country": "Zedland", "duration_raw": "2 days",
              "itinerary": "Day 1 — Velmora\nVelmora.\nDay 2 — Velmora\nVelmora and Kelda."}]

    def comp(day, n, dest, reason):
        return {"source_id": "s1", "day_index": day, "name": n, "name_norm": n.lower(), "destination_id": dest,
                "destination_name": n, "country": "Zedland", "lat": 10.0 + day, "lng": 50.0, "precision": "point",
                "review_reason": reason, "result_type": "city"}
    items = validity.evaluate(tours, [comp(2, "Velmora", "d1", "partial_route"), comp(1, "Velmora", "d1", "partial_route"),
                                      comp(2, "Kelda", "d2", "centroid_fallback")])
    (item,) = [i for i in items if i.check == "pin_to_check"]
    assert (item.reason, item.day, item.names, item.destination_ids) == ("partial_route", 1, ["Velmora"], ["d1"])
    assert "11.000, 50.000" in item.detail
    assert validity.summarize(tours, items)["catalog"]["gate"]["pass"]
    # a town the tour only sleeps in has no component: its night is enough, and it enters no other check
    nights = [comp(2, "Velmora", "d1", "partial_route"), comp(1, "Velmora", "d1", "partial_route")]
    plain = validity.evaluate(tours, [])
    with_night = validity.evaluate(tours, [], nights=nights)
    (night,) = [i for i in with_night if i not in plain]
    assert (night.check, night.day, night.names) == ("pin_to_check", 1, ["Velmora"])


# ── the request ─────────────────────────────────────────────────────────────────────────────────────────────────────

ID = "00000000-0000-0000-0000-0000000000a1"


@pytest.mark.parametrize("body", [
    {}, {"country": "India", "tour_ids": [ID]}, {"country": "Atlantis"}, {"country": ""}, {"tour_ids": []},
    {"tour_ids": ["not-a-uuid"]}, {"country": "India", "include": []}, {"country": "India", "include": ["non_place"]},
    {"mode": "join_known", "again": True}, {"mode": "join_known", "include": ["unconfirmed"]},
    {"mode": "dry_run", "tour_ids": [ID]}])
def test_a_wrong_request_is_refused(body):
    from pydantic import ValidationError

    from api.routers.admin_places import RelocateRequest
    with pytest.raises(ValidationError):
        RelocateRequest(**{"mode": "relookup", **body})


class _Db:
    def __init__(self, row):
        self.row = row

    def acquire(self):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_exc):
        return False

    async def fetchrow(self, *_args):
        return self.row


async def _post(monkeypatch, row, **body):
    from api.routers import admin_places
    from shared.jobs import registry
    queued = []

    async def enqueue(_conn, kind, payload, **_kw):
        queued.append((kind, payload))
        return "job-1", True
    monkeypatch.setattr(admin_places, "verify_admin_secret", lambda _s: None)
    monkeypatch.setattr(registry, "enqueue", enqueue)
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(pool=_Db(row))))
    await admin_places.relocate_run(admin_places.RelocateRequest(mode="relookup", **body), request, x_admin_secret="s")
    return queued


@pytest.mark.asyncio
async def test_the_job_reads_the_selection_of_the_request(monkeypatch):
    from services.jobs import place_relocate_job as job
    _, payload = (await _post(monkeypatch, None, country="india"))[0]
    got = job._payload(payload)
    both = sorted(relookup.REASONS)
    assert (got["mode"], got["confirm"]) == ("relookup", False) and "relookup" in job.NO_CALL_MODES
    assert got["selection"] == {"country": "India", "tour_ids": None, "include": both, "again": False}
    _, payload = (await _post(monkeypatch, None, tour_ids=[ID], include=["unconfirmed"], again=True))[0]
    assert job._payload(payload)["selection"] == {"country": None, "tour_ids": [ID], "include": ["unconfirmed"],
                                                  "again": True}


@pytest.mark.asyncio
@pytest.mark.parametrize("change,ok", [({}, True), ({"rule_version": "aa1495.0"}, False), ({"age_s": 1e9}, False),
                                       ({"selection": {"country": "Laos"}}, False), (None, False)])
async def test_a_confirm_needs_the_fresh_report_of_its_selection(monkeypatch, change, ok):
    from fastapi import HTTPException
    sel = relookup.selection(country="India", tour_ids=None, include=None, again=False)
    row = None if change is None else {"id": "r1", "age_s": 60.0, "rule_version": relookup.RULE_VERSION,
                                       "country": "India", "selection": json.dumps(sel), **change}
    if ok:
        assert (await _post(monkeypatch, row, country="India", confirm=True))[0][1]["dry_run_job"] == "r1"
        return
    with pytest.raises(HTTPException) as e:
        await _post(monkeypatch, row, country="India", confirm=True)
    assert e.value.status_code == 409


@pytest.mark.asyncio
async def test_more_tours_than_the_setting_are_refused(monkeypatch):
    from fastapi import HTTPException

    async def one():
        return 1
    monkeypatch.setattr(policy, "relookup_max_tours", one)
    with pytest.raises(HTTPException) as e:
        await _post(monkeypatch, None, tour_ids=[ID, ID[:-1] + "2"])
    assert e.value.status_code == 422


# ── the price and the settings ──────────────────────────────────────────────────────────────────────────────────────

def _items(n, name="Velmora", country="India"):
    return [locate.Item((f"{i}",), f"{name} {chr(97 + i // 26)}{chr(97 + i % 26)}", country) for i in range(n)]


def test_the_estimate():
    kw = {"cost_per_request": 0.0, "daily_limit": 2500, "town_search": True}
    e = relookup.estimate(_items(316), avg_cost=0.0177, credits_left=2500, **kw)
    # a town: itself, the towns-only search and one near the hint, then its town searched the same three ways
    assert (e["model_calls"], e["model_cost_usd"], e["geoapify_credits_max"], e["days"]) == (8, 0.1416, 316 * 6, 1)
    none = relookup.estimate(_items(1), avg_cost=None, credits_left=2500, **kw)
    assert none["model_cost_usd"] == ESTIMATE_USD[LOCATE_STAGE]
    assert relookup.estimate(_items(316), avg_cost=None, credits_left=100, **kw)["days"] == 2
    assert relookup.estimate([], avg_cost=None, credits_left=100, **kw)["days"] == 0
    assert relookup.credits_max(locate.Item(("x",), "Velmora to Kelda", "India"), True) == 7
    assert relookup.credits_max(locate.Item(("x",), "Velmora Fort", "India"), True) == 5
    assert relookup.credits_max(locate.Item(("x",), "Velmora", "India"), False) == 4


@pytest.mark.asyncio
async def test_the_settings_are_the_seeded_ones():
    from shared import settings
    assert {k: settings.definition(k).default_value for k in policy.SEEDED} == policy.SEEDED
    assert await policy.relookup_max_names() == 400 and await policy.relookup_max_tours() == 100
    assert await policy.town_search_enabled() is True and await policy.partial_route_hint_enabled() is True
