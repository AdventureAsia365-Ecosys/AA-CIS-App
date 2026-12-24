"""AA-1458 (S321) — a place name of a tour's days that has no located place yet (no shared.destinations row: a region
the geocoder refuses, a town never located) still tells that a photo belongs to another country
(services/photos/place_match.py WorldIndex(named=...)), with the country the tour source gives it, and never becomes a
place suggestion. Invented names only."""
from services.photos import folder_score as fs
from services.photos import photo_places as PP
from services.photos import place_match as M

HOME = "UZ"
POLICY = M.PlacePolicy()
PLACES = [M.CatalogPlace("velmora", "Velmora", HOME), M.CatalogPlace("zarn", "Zarn Falls", HOME)]
ABROAD = [M.CatalogPlace("ostrik", "Ostrik Bridge", "CN")]
UNLOCATED = [M.CatalogPlace("", "Draskhan", "IN"), M.CatalogPlace("", "Quellin Gorge", "CN"),
             M.CatalogPlace("", "Velmora", "KH")]          # a home place name that a tour abroad also uses


def _foreign(name, named=UNLOCATED, places=PLACES + ABROAD):
    world, own = M.WorldIndex(places, named), M.PlaceIndex(PLACES)
    return M.foreign(name, HOME, world, own, POLICY) if M.names_no_place(M.resolve(name, own, POLICY)) else None


def test_an_unlocated_name_tells_the_country_and_suggests_no_place():
    f = _foreign("Shore_of_Draskhan_20251026.jpg")
    assert (f.country_iso2, f.reason, f.place, f.candidates) == ("IN", M.R_PLACE_ABROAD, None, ())
    assert f.countries == frozenset({"IN"})
    g = _foreign("Quellin Gorge at dawn.jpg")                    # a two-word name inside a longer label
    assert (g.country_iso2, g.place) == ("CN", None)


def test_without_unlocated_names_nothing_changes():
    assert _foreign("Shore_of_Draskhan_20251026.jpg", named=()) is None
    assert _foreign("Ostrik Bridge.jpg", named=()).place.destination_id == "ostrik"
    assert _foreign("Ostrik Bridge.jpg").place.destination_id == "ostrik"      # the same answer with them


def test_a_located_place_comes_first_and_is_the_suggestion():
    named = UNLOCATED + [M.CatalogPlace("", "Ostrik Bridge", "MN")]
    f = _foreign("Ostrik Bridge.jpg", named=named)
    assert (f.country_iso2, f.place.destination_id) == ("CN", "ostrik")
    assert [c.destination_id for c in f.candidates] == ["ostrik"] and f.countries == frozenset({"CN", "MN"})


def test_a_name_of_home_or_of_a_home_place_is_not_asked_abroad():
    assert _foreign("Velmora.jpg") is None                       # a place at home answers the label first
    home = [M.CatalogPlace("", "Draskhan", HOME)]
    assert _foreign("Shore_of_Draskhan.jpg", named=home) is None


def test_a_name_unlocated_both_at_home_and_abroad_is_known_at_home():
    both = [M.CatalogPlace("", "Draskhan", HOME), M.CatalogPlace("", "Draskhan", "IN")]
    assert _foreign("Shore_of_Draskhan.jpg", named=both) is None
    assert _foreign("Shore_of_Draskhan.jpg", named=both[::-1]) is None             # the order does not matter
    assert _foreign("Ostrik Bridge.jpg", named=[M.CatalogPlace("", "Ostrik Bridge", HOME)]) is None


def test_a_located_place_at_home_keeps_only_located_places_abroad():
    world = M.WorldIndex([M.CatalogPlace("d1", "Draskhan", HOME), M.CatalogPlace("d2", "Draskhan", "NP")],
                         [M.CatalogPlace("", "Draskhan", "IN")])
    assert [p.destination_id for p in world.abroad("draskhan", HOME)] == ["d2"]      # as without the names
    assert [p.destination_id for p in M.WorldIndex([M.CatalogPlace("d1", "Draskhan", HOME)],
                                                    [M.CatalogPlace("", "Draskhan", "IN")]).abroad("draskhan", HOME)] == []


def test_the_own_tour_visiting_an_unlocated_name_covers_the_photo():
    f = _foreign("Shore_of_Draskhan.jpg")
    assert f.names == ("draskhan",) and f.place is None
    day = M.route_of([{"destination_id": None, "name": "Draskhan", "country_iso2": None}], ["A tour"], HOME)
    assert day.covers(f)
    assert not M.route_of([{"destination_id": None, "name": "Zarn", "country_iso2": None}], ["A tour"], HOME).covers(f)


def test_the_order_of_the_unlocated_names_does_not_matter():
    a = _foreign("Shore_of_Draskhan.jpg", named=UNLOCATED + [M.CatalogPlace("", "Draskhan", "NP")])
    b = _foreign("Shore_of_Draskhan.jpg", named=[M.CatalogPlace("", "Draskhan", "NP")] + UNLOCATED[::-1])
    assert (a.country_iso2, a.countries) == (b.country_iso2, b.countries) == ("IN", frozenset({"IN", "NP"}))


def _photo(name, **kw):
    base = {"id": "p1", "source_id": "s1", "iso2": HOME, "drive_folder_id": "f1", "folder_path": "A tour - 4 days",
            "file_name": name, "tour_id": "t1", "destination_id": None, "status": "matched", "folder_state": fs.AUTO,
            "folder_reason": None, "folder_tour": "t1", "match_source": "auto", "review_kind": None,
            "review_state": None, "review_label": None, "review_by": None, "review_reason": None,
            "review_place": None, "review_found": None}
    return {**base, **kw}


def test_a_photo_named_after_an_unlocated_place_abroad_is_flagged_without_a_place():
    route = {"t1": M.route_of([{"destination_id": "velmora", "name": "Velmora", "country_iso2": HOME}], ["A tour"],
                              HOME)}
    world = PP.World(POLICY, {p.destination_id: p for p in PLACES + ABROAD}, M.WorldIndex(PLACES + ABROAD, UNLOCATED),
                     routes=route)
    plan = PP.plan_photo(_photo("Draskhan valley.jpg"), world, (PP.PLACES, PP.FLAGS))
    assert (plan.action, plan.kind, plan.place, plan.found_iso2, plan.candidates) == (
        PP.ASK, PP.WRONG_COUNTRY, None, "IN", ())
    there = {"t1": M.route_of([{"destination_id": None, "name": "Draskhan", "country_iso2": "IN"}], ["A tour"], HOME)}
    world_there = PP.World(POLICY, world.places, world.abroad, routes=there)
    assert PP.plan_photo(_photo("Draskhan valley.jpg"), world_there, (PP.PLACES, PP.FLAGS)).note == "on_route"
