"""AA-1414 (S314) — which place a photo's file name shows (services/photos/place_match.py) on a golden file of invented
places and file names, the labels that point to another country and what a tour's route clears, and what each photo of a
run gets (services/photos/photo_places.py plan_photo): the order hand, tour, country, other country, question."""
import asyncio
import json
import random
from pathlib import Path

import pytest

from services.photos import folder_links as FL
from services.photos import folder_score as fs
from services.photos import photo_places as PP
from services.photos import place_decisions as PD
from services.photos import place_match as M
from services.photos import policy as P

GOLDEN = json.loads((Path(__file__).parent / "fixtures" / "aa1414_place_golden.json").read_text(encoding="utf-8"))
HOME = "UZ"
PLACES = [M.CatalogPlace(i, n, HOME, tuple(a)) for i, n, a in GOLDEN["home"]]
ABROAD = [M.CatalogPlace(i, n, c, tuple(a)) for i, n, c, a in GOLDEN["abroad"]]
POLICY = M.PlacePolicy()


def _answer(name, folder, index):
    place = M.folder_place(folder.split(" › "), index, POLICY) if folder else None
    return M.with_folder(M.resolve(name, index, POLICY, place), place)


def test_the_golden_labels_in_any_order():
    for seed in range(3):
        places = PLACES[:]
        random.Random(seed).shuffle(places)
        index, wrong = M.PlaceIndex(places), []
        for name, folder, *want in GOLDEN["labels"]:
            a = _answer(name, folder, index)
            got = [a.band, a.place.destination_id if a.place else None, a.rule, a.reason]
            if got != want:
                wrong.append((name, folder, "expected", want, "got", got, a.label))
        assert not wrong, "\n".join(map(str, wrong))


def test_the_golden_labels_of_another_country():
    world, own, wrong = M.WorldIndex(PLACES + ABROAD), M.PlaceIndex(PLACES), []
    for name, *want in GOLDEN["foreign"]:
        f = M.foreign(name, HOME, world, own, POLICY)
        got = [f.country_iso2, f.place.destination_id if f.place else None, f.reason] if f else [None, None, None]
        if got != want:
            wrong.append((name, "expected", want, "got", got))
    assert not wrong, "\n".join(map(str, wrong))
    assert M.foreign("Harbour Quay of Tarn.jpg", "CN", world) is None          # sold with the tours of China


def test_the_settings_decide_the_bands():
    index = M.PlaceIndex(PLACES)
    assert M.resolve("sunset over Misk.jpg", index, M.PlacePolicy(min_chars=4)).band == M.AUTO
    assert M.resolve("Khellavash.jpg", index, M.PlacePolicy(auto_min=0.99)).band == M.REVIEW
    assert M.resolve("Khelawish.jpg", index, M.PlacePolicy(review_min=0.95, auto_min=0.95)).band == M.NONE


def test_two_rows_of_one_place_are_no_tie_but_two_names_as_near_are():
    twins = M.PlaceIndex([M.CatalogPlace("b", "Othril Lake", HOME), M.CatalogPlace("a", "Lake Othril", HOME)])
    assert M.resolve("boats on Othril lake.jpg", twins, POLICY).band == M.AUTO
    shared = M.PlaceIndex([M.CatalogPlace("a", "Grand Pass", HOME, ("Quelm Gap",)),
                           M.CatalogPlace("b", "Small Pass", HOME, ("Quelm Gap",))])
    a = M.resolve("Quelm Gap.jpg", shared, POLICY)
    assert (a.band, a.reason) == (M.REVIEW, M.R_SEVERAL) and {c.destination_id for c in a.candidates} == {"a", "b"}


@pytest.mark.parametrize("days,titles,covered", [
    ([{"destination_id": "phon", "name": "Phon Pelh", "country_iso2": "KH"}], ["Two Rivers"], True),   # the place
    ([{"destination_id": "x", "name": "Other Town", "country_iso2": "KH"}], ["Two Rivers"], True),      # the country
    ([{"destination_id": "x", "name": "Phon Pelh", "country_iso2": None}], ["Two Rivers"], True),       # the name
    ([{"destination_id": "v", "name": "Velmora", "country_iso2": HOME}], ["Uzbekistan and Cambodia"], True),
    ([{"destination_id": "v", "name": "Velmora", "country_iso2": HOME}], ["Classic Uzbekistan"], False),
])
def test_a_tour_that_goes_there_clears_the_photo(days, titles, covered):
    found = M.foreign("phon pelh.jpg", HOME, M.WorldIndex(ABROAD))
    assert M.route_of(days, titles, HOME).covers(found) is covered


@pytest.mark.parametrize("name,iso2,title,covered", [
    ("Ormel Dunes.jpg", "CN", "Two Rivers", True),                      # a place name two countries have: the first
    ("Ormel Dunes.jpg", "MN", "Two Rivers", True),                      # the second one
    ("Ormel Dunes.jpg", "KH", "Two Rivers", False),
    ("Ormel Dunes.jpg", HOME, "Uzbekistan and Mongolia", True),         # the second one, in the title only
    ("Cambodia Vietnam border.jpg", "KH", "Two Rivers", True),
    ("Cambodia Vietnam border.jpg", "VN", "Two Rivers", True),
    ("Cambodia Vietnam border.jpg", "MN", "Two Rivers", False),
])
def test_a_label_of_two_countries_is_right_when_the_tour_goes_to_one_of_them(name, iso2, title, covered):
    found = M.foreign(name, HOME, M.WorldIndex(ABROAD))
    route = M.route_of([{"destination_id": "x", "name": "Other Town", "country_iso2": iso2}], [title], HOME)
    assert route.covers(found) is covered
    assert _plan(_photo(name), routes={"t1": route})[:2] == (
        (PP.KEEP, "on_route") if covered else (PP.ASK, PP.WRONG_COUNTRY))


def test_every_country_of_a_place_name_counts_not_only_the_places_offered():
    many = [M.CatalogPlace(f"p{i}", "Ormel Dunes", c) for i, c in enumerate(["CN", "CN", "CN", "KH", "MN"])]
    found = M.foreign("Ormel Dunes.jpg", HOME, M.WorldIndex(many))
    assert len(found.candidates) == M.MAX_CANDIDATES and found.countries == {"CN", "KH", "MN"}
    assert M.route_of([{"destination_id": "x", "name": "y", "country_iso2": "MN"}], [], HOME).covers(found)
    assert M.route_of([], [], "CN").covers(M.Foreign("HK", ""))                    # sold with the tours of China


@pytest.mark.parametrize("name,want", [
    ("Keshgarr Airport.jpg", "kesh"),                       # a one-word place of another country and a kind word
    ("Brenna_Keshgarr_River_Bridge.jpg", "kesh"),           # inside a longer label, in any place
    ("Dawn-River-Tolmek-Keshgarr.jpg", "kesh"),             # at the end of a dashed label
    ("Velmora Keshgarr.jpg", None),                         # a label that names a place at home is not asked abroad
])
def test_a_one_word_place_of_another_country_inside_a_longer_label(name, want):
    world, own = M.WorldIndex(PLACES + ABROAD), M.PlaceIndex(PLACES)
    f = M.foreign(name, HOME, world, own, POLICY) if M.names_no_place(M.resolve(name, own, POLICY)) else None
    assert (f.place.destination_id if f else None) == want
    if want:
        assert (f.country_iso2, f.reason) == ("CN", M.R_PLACE_ABROAD)
        assert M.foreign(name, HOME, world) is None              # without the country's places: two words or more only


def test_a_one_word_name_abroad_needs_its_letters_and_no_word_of_home():
    tarv = [M.CatalogPlace("tarv", "Tarvo", "CN"), M.CatalogPlace("grove", "Ilsen", "KH")]
    world = M.WorldIndex(PLACES + ABROAD + tarv)
    home = M.PlaceIndex(PLACES + [M.CatalogPlace("ils", "Ilsen Gorge", HOME)])
    assert M.foreign("misty Tarvo hills.jpg", HOME, world, home, POLICY).place.destination_id == "tarv"
    assert M.foreign("misty Tarvo hills.jpg", HOME, world, home, M.PlacePolicy(min_chars=6)) is None   # the setting
    assert M.foreign("misty Ilsen hills.jpg", HOME, world, home, POLICY) is None   # a word of a place name at home


def test_a_one_word_name_abroad_is_a_whole_place_name_not_the_core_of_a_longer_one():
    lake = M.CatalogPlace("lake", "Glassen Lake", "CN")               # core key "glassen", never a whole name
    world, home = M.WorldIndex(PLACES + ABROAD + [lake]), M.PlaceIndex(PLACES)
    assert M.foreign("Glassen clear water 2.jpg", HOME, world, home, POLICY) is None
    assert M.foreign("sunset at the glassen pool.jpg", HOME, world, home, POLICY) is None
    assert M.foreign("Glassen Lake at dawn.jpg", HOME, world, home, POLICY).place.destination_id == "lake"   # whole
    assert M.foreign("Keshgarr Airport.jpg", HOME, world, home, POLICY).place.destination_id == "kesh"      # one word


def test_label_keys():
    key = M.label_key
    assert key("Velmora (2).jpg", "f1", HOME) == key("velmora_3.JPG", "f2", HOME) == "velmora"
    assert key("Temple.jpg", "f1", HOME) != key("Temple.jpg", "f2", HOME)        # says nothing outside its folder
    assert key("IMG_1.jpg", "f1", HOME) == "- @ f1"
    assert key("Temple Maldives.jpg", "f1", HOME) == key("Temple Maldives 2.jpg", "f2", HOME) == "temple maldives"
    assert key("Temple Uzbekistan.jpg", "f1", HOME).endswith("@ f1")
    for words in ("Sunset", "Happy guests", "Velmora"):                          # another country: another question
        keys = {key(f"{words}{c}.jpg", "f1", HOME) for c in ("", " Maldives", " Cambodia")}
        assert len(keys) == 3, keys
        assert key(f"{words} Maldives 2.jpg", "f2", HOME) in keys


# ── what a photo gets ─────────────────────────────────────────────────────────────────────────────────────────────
def _world(**kw):
    return PP.World(POLICY, {p.destination_id: p for p in PLACES + ABROAD}, M.WorldIndex(PLACES + ABROAD), **kw)


def _photo(name, **kw):
    base = {"id": "p1", "source_id": "s1", "iso2": HOME, "drive_folder_id": "f1", "folder_path": "A tour - 4 days",
            "file_name": name, "tour_id": "t1", "destination_id": None, "status": "matched", "folder_state": fs.AUTO,
            "folder_reason": None, "folder_tour": "t1", "match_source": "auto", "review_kind": None, "review_state": None, "review_label": None, "review_by": None,
            "review_reason": None, "review_place": None, "review_found": None}
    return {**base, **kw}


ROUTE = {"t1": M.route_of([{"destination_id": "velmora", "name": "Velmora", "country_iso2": HOME}], ["A tour"], HOME)}
LIBRARY = {"tour_id": None, "folder_state": fs.LIBRARY, "folder_path": "Pictures", "status": "unmatched"}
BOTH = (PP.PLACES, PP.FLAGS)


def _plan(photo, parts=BOTH, **kw):
    p = PP.plan_photo(photo, _world(**{"routes": ROUTE, **kw}), parts)
    return p.action, p.note or p.kind, p.place.destination_id if p.place else None


def test_a_place_library_source_without_folder_links_is_a_folder_of_places():
    """S316: the photos of a place library source get a place, a question or a flag even with no link row; a photo
    stored without its Drive folder is answered in its source."""
    flat = {"tour_id": None, "folder_state": None, "folder_reason": None, "folder_tour": None, "folder_path": "",
            "status": "unmatched", "source_kind": PP.PLACE_LIBRARY_SOURCE}
    assert PP.is_library(_photo("x.jpg", **flat))
    assert not PP.is_library(_photo("x.jpg", **{**flat, "source_kind": "auto"}))
    assert _plan(_photo("Velmora.jpg", **flat)) == (PP.AUTO, None, "velmora")
    assert _plan(_photo("Happy guests.jpg", **flat)) == (PP.ASK, PP.NO_PLACE, None)
    assert _plan(_photo("phon pelh.jpg", **flat)) == (PP.ASK, PP.WRONG_COUNTRY, "phon")
    assert _plan(_photo("Sunset Maldives 2.jpg", **flat))[:2] == (PP.ASK, PP.WRONG_COUNTRY)
    assert _plan(_photo("Keshgarr Airport.jpg", **flat)) == (PP.ASK, PP.WRONG_COUNTRY, "kesh")
    assert _plan(_photo("Happy guests.jpg", **{**flat, "source_kind": "auto"})) == (PP.KEEP, "nothing", None)
    loose = PP.plan_photo(_photo("Happy guests.jpg", drive_folder_id=None, **flat), _world(), BOTH)
    assert loose.label_key == "happy guests @ source:s1"
    linked = {**flat, "folder_state": fs.HAND, "folder_tour": "t1", "tour_id": "t1", "status": "matched"}
    assert not PP.is_library(_photo("x.jpg", **linked))      # a person made this folder of the library a tour folder


def test_the_order_of_the_answers():
    tour = {"t1": [("zarn-falls", "Zarn Falls"), ("zarn-falls", "Khelavash")]}      # the tour's own spelling wins
    assert _plan(_photo("Khelavash.jpg"), tour_places=tour) == (PP.AUTO, None, "zarn-falls")
    assert _plan(_photo("Khelavash.jpg")) == (PP.AUTO, None, "khelavash")
    assert _plan(_photo("Khelavash.jpg", destination_id="misk")) == (PP.KEEP, "has_place", None)
    assert _plan(_photo("phon pelh.jpg")) == (PP.ASK, PP.WRONG_COUNTRY, "phon")
    assert _plan(_photo("Road to Velmora.jpg")) == (PP.ASK, PP.PLACE, "velmora")
    assert _plan(_photo("Happy guests.jpg")) == (PP.KEEP, "nothing", None)           # it belongs to its tour already
    assert _plan(_photo("Happy guests.jpg", **LIBRARY)) == (PP.ASK, PP.NO_PLACE, None)
    asked = PP.plan_photo(_photo("Happy guests.jpg", **LIBRARY), _world(), BOTH)
    assert asked.label_key == "happy guests @ f1"                # an answer holds in this folder only
    by_hand = {**LIBRARY, "folder_state": fs.HAND, "folder_reason": fs.LIBRARY}
    assert _plan(_photo("Happy guests.jpg", **by_hand)) == (PP.ASK, PP.NO_PLACE, None)
    assert _plan(_photo("phon pelh.jpg", **LIBRARY)) == (PP.ASK, PP.WRONG_COUNTRY, "phon")


def test_a_photo_is_not_judged_before_its_tour_and_route_are_known():
    there = {"t1": M.route_of([{"destination_id": None, "name": "x", "country_iso2": "KH"}], [], HOME)}
    assert _plan(_photo("phon pelh.jpg"), routes=there) == (PP.KEEP, "on_route", None)
    assert _plan(_photo("phon pelh.jpg"), routes={}) == (PP.KEEP, "waiting", None)
    assert _plan(_photo("phon pelh.jpg", tour_id=None, folder_state=fs.REVIEW)) == (PP.KEEP, "waiting", None)
    asked = _photo("phon pelh.jpg", tour_id=None, folder_state=fs.REVIEW, review_kind=PP.WRONG_COUNTRY,
                   review_state=PP.OPEN, review_label="phon pelh")
    assert _plan(asked) == (PP.KEEP, "waiting", None)                                # an open flag is not dropped


def test_a_photo_a_person_gave_its_tour_is_not_hidden():
    by_hand = {"match_source": "manual"}
    assert _plan(_photo("phon pelh.jpg", **by_hand)) == (PP.KEEP, "by_hand", None)
    with_its_folder = {**by_hand, "folder_state": fs.HAND}                           # nobody looked at each photo
    assert _plan(_photo("phon pelh.jpg", **with_its_folder)) == (PP.ASK, PP.WRONG_COUNTRY, "phon")
    assert _plan(_photo("phon pelh.jpg", **with_its_folder, **{"folder_tour": "t2"})) == (PP.KEEP, "by_hand", None)


def test_each_part_leaves_the_other_one_alone():
    flag = _photo("phon pelh.jpg", review_kind=PP.WRONG_COUNTRY, review_state=PP.OPEN, review_label="phon pelh",
                  review_place="phon", review_found="KH", review_reason=M.R_PLACE_ABROAD)
    assert _plan(flag, (PP.PLACES,)) == (PP.KEEP, "asked", None)
    assert _plan(flag) == (PP.KEEP, "asked", "phon")                                 # the same question: no write
    assert _plan(_photo("phon pelh.jpg", **LIBRARY), (PP.PLACES,)) == (PP.KEEP, "abroad", None)
    assert _plan(_photo("Khelavash.jpg"), (PP.FLAGS,)) == (PP.KEEP, "other_part", None)
    assert _plan({**flag, "file_name": "Khelavash.jpg"}) == (PP.AUTO, None, "khelavash")
    assert _plan({**flag, "file_name": "Khelavash.jpg"}, (PP.FLAGS,)) == (PP.CLOSE, "other_part", None)


def test_a_persons_answer_holds_for_the_label():
    answered = {"review_kind": PP.PLACE, "review_label": "road to velmora", "review_by": "admin:a"}
    for state in (PP.DISMISSED, PP.ACCEPTED, PP.SET):
        assert _plan(_photo("Road to Velmora.jpg", review_state=state, **answered)) == (PP.KEEP, "decided", None)
    # the matcher closed it itself, or the file was renamed: asked (again)
    closed = {**answered, "review_by": PP.MATCHER, "review_state": PP.DISMISSED}
    assert _plan(_photo("Road to Velmora.jpg", **closed))[0] == PP.ASK
    assert _plan(_photo("Road to Misk.jpg", review_state=PP.SET, **answered))[0] == PP.ASK
    decided = {"kind": PP.PLACE, "state": PP.SET, "destination_id": "misk"}
    key = (HOME, PP.PLACE, "road to velmora")
    assert _plan(_photo("Road to Velmora.jpg"), decided={key: decided})[0] == PP.FOLLOW
    for gone in (None, "deleted"):                                                   # the chosen place does not exist
        assert _plan(_photo("Road to Velmora.jpg"), decided={key: {**decided, "destination_id": gone}})[0] == PP.ASK
    only_country = {"kind": PP.WRONG_COUNTRY, "state": PP.ACCEPTED, "destination_id": None, "found_iso2": "MV"}
    key = (HOME, PP.WRONG_COUNTRY, "maldives")
    assert _plan(_photo("Maldives 3.jpg"), decided={key: only_country})[0] == PP.FOLLOW


def test_an_answer_about_one_country_is_not_followed_for_another():
    answers = [{"kind": PP.WRONG_COUNTRY, "state": PP.ACCEPTED, "destination_id": None},
               {"kind": PP.WRONG_COUNTRY, "state": PP.DISMISSED, "destination_id": None}]
    for a in answers:
        decided = {(HOME, PP.WRONG_COUNTRY, "happy guests maldives"): {**a, "found_iso2": "MV"}}
        assert _plan(_photo("Happy guests Maldives 2.jpg"), decided=decided)[0] == PP.FOLLOW
        assert _plan(_photo("Happy guests Cambodia.jpg"), decided=decided)[:2] == (PP.ASK, PP.WRONG_COUNTRY)
        # the same words are a place of another country now
        decided = {(HOME, PP.WRONG_COUNTRY, "phon pelh"): {**a, "found_iso2": "VN"}}
        assert _plan(_photo("phon pelh.jpg"), decided=decided)[:2] == (PP.ASK, PP.WRONG_COUNTRY)


def test_following_an_answer_never_takes_a_photo_off_the_tour_a_person_gave_it():
    """The answer was given for other photos of the label; only a person's answer for this photo does that."""
    def follow(destination_id, state=PP.SET, **kw):
        d = {"kind": PP.PLACE, "state": state, "destination_id": destination_id}
        return _plan(_photo("Road to Velmora.jpg", **kw), decided={(HOME, PP.PLACE, "road to velmora"): d})[:2]
    by_hand, asked = {"match_source": "manual"}, {"review_kind": PP.PLACE, "review_state": PP.OPEN,
                                                  "review_label": "road to velmora"}
    assert follow("phon")[0] == PP.FOLLOW                                            # on its tour by the matcher
    assert follow("phon", **by_hand) == (PP.KEEP, "by_hand")
    assert follow("phon", **by_hand, **asked) == (PP.CLOSE, "by_hand")
    assert follow("phon", **by_hand, folder_state=fs.HAND)[0] == PP.FOLLOW           # with its folder
    assert follow("misk", **by_hand)[0] == PP.FOLLOW                                 # the photo stays on its tour
    assert follow(None, PP.DISMISSED, **by_hand)[0] == PP.FOLLOW


def test_who_leaves_the_tour():
    phon, velmora = ABROAD[0], PLACES[0]
    there = {"t1": M.route_of([{"destination_id": None, "name": "x", "country_iso2": "KH"}], [], HOME)}
    assert PP.leaves_tour(_photo("a.jpg"), phon, ROUTE) and PP.leaves_tour(_photo("a.jpg"), None, ROUTE)
    assert not PP.leaves_tour(_photo("a.jpg"), phon, there) and not PP.leaves_tour(_photo("a.jpg"), velmora, ROUTE)
    assert not PP.leaves_tour(_photo("a.jpg", tour_id=None), phon, ROUTE)


def test_the_suggestion_of_a_group():
    assert PD.most_suggested([{"suggested": x} for x in ("b", None, "a", "b")]) == "b"
    assert PD.most_suggested([{"suggested": x} for x in ("b", "a", None, None, None)]) == "a"
    assert PD.most_suggested([{"suggested": None}]) is None


# ── settings ──────────────────────────────────────────────────────────────────────────────────────────────────────
def test_a_review_limit_above_the_automatic_one_counts_as_the_automatic_one(monkeypatch):
    from shared import settings
    values = {P.MATCH_AUTO_MIN_KEY: 0.7, P.MATCH_REVIEW_MIN_KEY: 0.8, P.PLACE_AUTO_MIN_KEY: 0.8,
              P.PLACE_REVIEW_MIN_KEY: 0.95}

    async def aget(key, *_a, **_k):
        return values.get(key, settings.definition(key).default_value)
    monkeypatch.setattr(settings, "aget", aget)
    folder, place = asyncio.run(P.match_policy()), asyncio.run(P.place_policy())
    assert (folder.auto_min, folder.review_min) == (0.7, 0.7) and (place.auto_min, place.review_min) == (0.8, 0.8)
    values.clear()
    assert asyncio.run(P.place_policy()) == M.PlacePolicy() and asyncio.run(P.match_policy()) == fs.MatchPolicy()
    assert asyncio.run(P.place_match_on_sync()) is False


def test_every_status_writer_keeps_a_flagged_photo_hidden():
    from api.routers.admin_photos import FOLDER_ASSIGN_SQL
    from services.photos.sync import UPSERT_SQL
    assert FL.open_flag("p") in FL.MOVE_PHOTOS_SQL
    assert FL.open_flag("place_photo") in UPSERT_SQL and FL.open_flag("place_photo") in FOLDER_ASSIGN_SQL
