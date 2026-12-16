"""AA-1414 (S314) — the photo folder scorer (services/photos/folder_score.py) on a golden file of invented folders and
tours: the band, the tour and the reason of each, the hard rules (no automatic link across a length gap, another
supplier, two equal tours, one tour claimed twice), and that no answer depends on the order of the input."""
import json
import random
from collections import Counter
from pathlib import Path

import pytest

from services.photos import folder_links as FL
from services.photos import folder_score as F
from services.photos import policy as P

GOLDEN = json.loads((Path(__file__).parent / "fixtures" / "aa1414_folder_golden.json").read_text(encoding="utf-8"))
ISO2, COUNTRY = GOLDEN["country"]
POLICY = F.MatchPolicy()


def _tours(rows=None):
    return [F.Tour(tid, f"key-{tid}", tuple(names), days, iso2, supplier, None, F.place_text(places, names))
            for tid, names, days, iso2, supplier, places in (rows or GOLDEN["tours"])]


def _folder(path, files=(), current=None, **kw):
    parts = tuple(p for p in path.split(" › ") if p)
    return F.Folder(f"zz-{path}", parts, ISO2, COUNTRY, tuple(files), current=current, **kw)


def _decide(folders, tours=None, skus=None, **kw):
    index = F.TourIndex(tours or _tours())
    answers = F.decide(folders, index, skus or F.sku_index_of(index.tours), kw.pop("policy", POLICY), **kw)
    return {a.folder.folder_id: F.settle(a, POLICY) for a in answers}


def test_the_golden_folders():
    folders = [_folder(path, files, current) for path, files, current, *_ in GOLDEN["folders"]]
    got = _decide(folders)
    wrong = []
    for path, _files, _current, action, state, tour, reason in GOLDEN["folders"]:
        s = got[f"zz-{path}"]
        answer = (s.action, s.state, s.tour.tour_id if s.tour else None, s.reason)
        if answer != (action, state, tour, reason):
            wrong.append((path, "expected", (action, state, tour, reason), "got", answer, s.score,
                          [(c.tour.tour_id, c.tier, c.score) for c in s.candidates]))
    assert not wrong, "\n".join(map(str, wrong))


def test_a_review_folder_shows_at_most_three_tours_with_their_evidence():
    s = _decide([_folder("classic › Classic Zalm: Ten Days")])["zz-classic › Classic Zalm: Ten Days"]
    assert [c.tour.tour_id for c in s.candidates[:2]] == ["classic-10a", "classic-10b"] and len(s.candidates) == 3
    first = s.candidates[0].as_dict()
    assert first == {"tour_id": "classic-10a", "name": "CLASSIC ZALM", "days": 10, "country": "ZZ", "score": 0.9,
                     "rule": "exact", "name_score": 1.0, "days_off": 0, "supplier": "unknown", "places": None}


def test_no_automatic_link_across_a_length_gap_of_two_days():
    """Every tour name x every length: a folder of another length is never linked on its own."""
    tours = _tours()
    for t in tours:
        if not t.days:
            continue
        others = {x.days for x in tours if x.name.lower() == t.name.lower()}
        for days in range(2, 22):
            name = f"{t.name} - {days} days" if not any(ch.isdigit() for ch in t.name) else f"Cycle Maroo - {days} days"
            s = _decide([_folder(name)], tours)[f"zz-{name}"]
            if s.state == F.AUTO:
                assert abs(s.tour.days - days) <= 1, (name, s.tour.tour_id)
                assert s.tour.days == days or days not in others, (name, s.tour.tour_id)


def test_the_answer_does_not_depend_on_the_order():
    rows = [r for r in GOLDEN["folders"]]
    base = None
    for seed in (1, 2, 3):
        rng = random.Random(seed)
        tours, folders = _tours(), [_folder(r[0], r[1], r[2]) for r in rows]
        rng.shuffle(tours)
        rng.shuffle(folders)
        got = {k: (s.action, s.state, s.tour and s.tour.tour_id, s.score, s.reason) for k, s in
               _decide(folders, tours).items()}
        base = base or got
        assert got == base


def test_two_similar_folders_never_share_a_tour_on_their_own():
    a, b = "Zalmland Explorer: Quillport to Orrin, 11 Days", "Zalmland Explorer: the Long Way, 11 Days"
    got = _decide([_folder(a), _folder(b)])
    assert {(s.state, s.reason) for s in got.values()} == {(F.REVIEW, F.R_CLAIMED_TWICE)}
    # the one that is linked already is kept, to be confirmed; the new one waits
    got = _decide([_folder(a, current="discover-11"), _folder(b)])
    assert got[f"zz-{a}"].state == F.CONFIRM and got[f"zz-{a}"].tour.tour_id == "discover-11"
    assert got[f"zz-{b}"].state == F.REVIEW
    # a tour a person gave another folder, or that another source's folder holds by a similar name
    assert _decide([_folder(a)], taken_by_hand=["discover-11"])[f"zz-{a}"].reason == F.R_CLAIMED_HAND
    assert _decide([_folder(a)], wanted_elsewhere=["discover-11"])[f"zz-{a}"].reason == F.R_CLAIMED_TWICE
    # an exact name is not contested by it: two folders of one tour are normal
    assert _decide([_folder("Gourmet Zalmland - 11 days")], taken_by_hand=["gourmet-11"])[
        "zz-Gourmet Zalmland - 11 days"].state == F.AUTO


def test_a_rejected_tour_is_never_offered_again():
    name = "Lantern Lake Escape - 9 days"
    s = _decide([_folder(name, rejected=frozenset({"lake-9"}))])[f"zz-{name}"]
    assert s.state != F.AUTO and "lake-9" not in [c.tour.tour_id for c in s.candidates]


def test_a_product_code_folder_is_asked_about_from_the_setting_on():
    """cis.photos.match_code_name_min decides it, match_review_min does not."""
    name, tours = "ZQ-01 Copper Town Street Food - 1 day", [F.Tour("t1", "k1", ("Copper Town Food Walk",), 1, ISO2)]

    def state(folder, **policy):
        s = _decide([_folder(folder)], tours, policy=F.MatchPolicy(**policy))[f"zz-{folder}"]
        return s.state, s.reason
    assert state(name) == state(name, review_min=0.2) == (F.UNLINKED, F.R_NOT_IN_CATALOGUE)
    assert state(name, code_name_min=0.5)[0] == F.REVIEW
    assert state(name[6:]) == state(name[6:], code_name_min=1.0) and state(name[6:])[0] == F.REVIEW    # no code


def test_a_sku_decides_before_any_score():
    tours = [F.Tour("t1", "k1", ("Copper Loop",), 4, ISO2, None, "ZQ-PBH-001"),
             F.Tour("t2", "k2", ("Misty Ridge",), 3, ISO2, None, "ZQ-PBH-002"),
             F.Tour("t3", "k3", ("Misty Ridge",), 5, ISO2, None, "ZQ-PBH-002"),
             F.Tour("t4", "k4", ("Maple Road",), 5, "OR", None, "OR-PBH-009")]
    got = _decide([_folder("Misty Ridge - 3 days ZQ-PBH-001"), _folder("Misty Ridge - 3 days ZQ-PBH-002"),
                   _folder("ZQ-PBH-001 Misty Ridge OR-PBH-009"), _folder("Anything OR-PBH-009")], tours)
    one, shared, two, abroad = got.values()
    assert (one.state, one.rule, one.tour.tour_id) == (F.AUTO, F.RULE_SKU, "t1")
    assert (shared.state, shared.reason) == (F.REVIEW, F.R_SKU_DUPLICATE)
    assert {c.tour.tour_id for c in shared.candidates} == {"t2", "t3"}
    assert (two.state, two.reason) == (F.REVIEW, F.R_SKU_CONFLICT)
    assert (abroad.rule, abroad.tour.tour_id) == (F.RULE_SKU, "t4")


@pytest.mark.parametrize("state, tour, rule", [
    (F.AUTO, "t1", F.RULE_SKU), (F.AUTO, "t1", F.EXACT), (F.CONFIRM, "t1", F.EXACT), (F.CONFIRM, "t1", None),
    (F.HAND, "t1", F.RULE_HAND), (F.HAND, None, None), (F.REVIEW, None, None), (F.UNLINKED, None, None),
    (F.LIBRARY, None, None)])
@pytest.mark.parametrize("conflict", [None, "sku_duplicate", "sku_conflict"])
def test_the_sync_gives_the_photos_the_tour_and_rule_of_the_link_row(state, tour, rule, conflict):
    plan = FL.Plan(None, state, tour, tour, rule, None, conflict, [], "keep", conflict=conflict, sku="ZQ-1")
    written = plan.folder_match()
    photo_tour, source, photo_rule = FL.photo_values(state, tour, rule)
    assert written.tour_id == photo_tour == tour
    assert (written.rule if written.rule in ("sku", "name") else None) == photo_rule
    assert (written.rule == FL.HAND_RULE and bool(tour)) == (source == "manual")


def test_the_name_match_switch_leaves_only_the_sku():
    tours = [F.Tour("t1", "k1", ("Copper Loop",), 4, ISO2, None, "ZQ-PBH-001")]
    got = _decide([_folder("Copper Loop - 4 days", current="t1"), _folder("Copper Loop ZQ-PBH-001")], tours,
                  name_match=False)
    assert (got["zz-Copper Loop - 4 days"].action, got["zz-Copper Loop - 4 days"].reason) == ("remove",
                                                                                             F.R_NAME_MATCH_OFF)
    assert got["zz-Copper Loop ZQ-PBH-001"].tour.tour_id == "t1"


def test_a_place_library_source_links_nothing():
    s = _decide([_folder("Copper Loop - 4 days", place_library=True)])["zz-Copper Loop - 4 days"]
    assert (s.state, s.reason, s.tour) == (F.LIBRARY, F.R_PLACE_LIBRARY, None)


@pytest.mark.parametrize("file_name,label", [
    ("Olkhara Island1.jpeg", "Olkhara Island"), ("IMG_20260101 Quillport-Harbour (2).JPG", "Quillport Harbour"),
    ("SilverCanal_1920x1080.webp", "Silver Canal"), ("12 - Heron Monastery copy.png", "Heron Monastery"),
    ("shutterstock_99887766.jpg", "")])
def test_file_label(file_name, label):
    assert F.file_label(file_name) == label


def test_weights_must_be_the_four_parts_that_add_up_to_one():
    good = {"name": 0.6, "days": 0.2, "supplier": 0.08, "places": 0.12}
    assert P.weights_problem(good) is None
    for bad in ({**good, "name": 0.5}, {k: v for k, v in good.items() if k != "days"}, {**good, "extra": 0}, [], None,
                {**good, "name": True}, {"name": 1.2, "days": -0.2, "supplier": 0, "places": 0}):
        assert P.weights_problem(bad), bad
    from api.services.settings_registry import shape_problem
    assert shape_problem(P.MATCH_WEIGHTS_KEY, good) is None and "add up" in shape_problem(
        P.MATCH_WEIGHTS_KEY, {**good, "name": 0.5})


@pytest.mark.asyncio
async def test_the_policy_is_the_compiled_default_and_ignores_broken_weights(monkeypatch):
    from shared import settings

    values = {k: settings.definition(k).default_value for k in P.MATCH_KEYS}

    async def aget(key, *_a, **_k):
        return values[key]
    monkeypatch.setattr(settings, "aget", aget)
    assert await P.match_policy() == POLICY
    values[P.MATCH_WEIGHTS_KEY] = {"name": 5}
    assert await P.match_policy() == POLICY
    values[P.MATCH_AUTO_MIN_KEY] = 0.9
    values[P.MATCH_CODE_NAME_MIN_KEY] = 0.7
    policy = await P.match_policy()
    assert (policy.auto_min, policy.code_name_min, policy.as_dict()["code_name_min"]) == (0.9, 0.7, 0.7)


def test_the_golden_file_covers_every_band():
    bands = Counter((a, s) for _p, _f, _c, a, s, _t, _r in GOLDEN["folders"])
    assert len(GOLDEN["folders"]) >= 55 and {a for a, _s in bands} == {"keep", "link", "switch", "remove", "confirm",
                                                                         "none"}
    assert {s for _a, s in bands} == {F.AUTO, F.CONFIRM, F.REVIEW, F.UNLINKED, F.LIBRARY}
    assert sum(1 for r in GOLDEN["folders"] if not r[5]) >= 20      # folders that get no tour
