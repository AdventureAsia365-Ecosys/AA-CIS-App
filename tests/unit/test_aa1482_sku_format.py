"""AA-1482 (S322) — the new tour SKU format CC-AAA-YYNNN without a database: the format and its settings, the place
codes (never guessed), the dry run (a proposal, or the reason a person must decide) and the old SKU as an alias in the
folder match. Invented tours; the only real names are cities and airports of the public airport list."""
from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from api.core import readiness
from api.services import settings_registry
from services.content_workspace import sku as S, sku_format as F, sku_places as P, sku_proposal as SP
from services.photos import match as M, sku_backfill as SB
from shared import settings

FMT = F.SkuFormat("CC-AAA-YYNNN", 26)
AIRPORTS = {("ZA", "velmora"): frozenset({"VLM"}), ("ZA", "corran"): frozenset({"CRN", "CRX"}),
            ("ZA", "orrin"): frozenset({"ORR"})}
COUNTRIES = {"zalm": "ZA"}
MIGRATIONS = Path(__file__).resolve().parents[2] / "api" / "migrations"
T1, T2, T3 = (f"{c * 8}-0000-4000-8000-000000000000" for c in "123")


# ── format ────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_the_new_format_is_built_and_accepted_everywhere_a_sku_is_checked():
    assert FMT.build("TH", "BKK", 1) == "TH-BKK-26001"
    assert FMT.matches("TH-BKK-26001") and S.problem_of(S.normal(" th-bkk-26001 ")) is None
    for older in ("LA-ABC-028", "BT-09", "TH-BKK-2600", "TH-BKK-260011", "", None):
        assert not FMT.matches(older)


@pytest.mark.parametrize("sku,order", [("ZA-ABC-028", 28), ("ZA-09", 9), ("ZA-ABC-000", None), ("ZA-ABC-1234", None),
                                       ("ZA-ABC", None), ("ZAABC028", None), (None, None)])
def test_the_order_is_the_number_that_ends_the_old_sku(sku, order):
    assert FMT.old_order(sku) == order


@pytest.mark.parametrize("value,ok", [({"pattern": "CC-AAA-YYNNN"}, True), ({"pattern": "CCAAA-YYNNNN"}, True),
                                      ({"pattern": "AAA-CC-YYNNN"}, False), ({"pattern": "CC-AAA-YYN"}, False),
                                      ({}, False), ("CC-AAA-YYNNN", False)])
def test_a_pattern_keeps_the_four_parts_in_order(value, ok):
    assert (settings_registry.shape_problem(F.FORMAT_KEY, value) is None) == ok


@pytest.mark.parametrize("value,ok", [
    ([], True), ([{"country": "ZA", "place": "Velmora", "code": "VLM"}], True),
    ([{"country": "za", "place": "Velmora", "code": "VLM"}], False),
    ([{"country": "ZA", "place": "Velmora", "code": "VL"}], False),
    ([{"country": "ZA", "place": " ", "code": "VLM"}], False),
    ([{"country": "ZA", "place": "Velmora", "code": "VLM"}, {"country": "ZA", "place": "velmora city", "code": "VLX"}],
     False)])
def test_a_confirmed_place_has_one_code(value, ok):
    assert (settings_registry.shape_problem(F.PLACE_CODES_KEY, value) is None) == ok


def test_the_settings_ship_with_their_defaults_and_a_broken_value_falls_back(monkeypatch):
    values = {k: settings.definition(k).default_value for k in F.KEYS}

    async def aget(key, *_a, **_k):
        return values[key]
    monkeypatch.setattr(settings, "aget", aget)
    assert asyncio.run(F.sku_format()) == FMT
    values[F.FORMAT_KEY] = {"pattern": "nonsense"}
    assert asyncio.run(F.sku_format()) == FMT
    values[F.PLACE_CODES_KEY] = [{"place": "x"}]
    assert asyncio.run(F.place_codes()) == [{"country": "TH", "place": "Bangkok", "code": "BKK"}]


# ── places ────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_a_city_name_gives_its_airport_only_in_its_own_country():
    codes = P.PlaceCodes()
    assert codes.find("VN", ["Đà Nẵng"]) == (frozenset({"DAD"}), P.AIRPORTS)
    assert codes.find("TH", ["Đà Nẵng"]) == (frozenset(), None)
    assert codes.find("VN", ["A lane near Da Nang"]) == (frozenset(), None)      # no similar name, no nearest airport
    assert codes.find("TH", ["Bangkok"])[0] == {"BKK", "DMK"}                      # two airports: a person decides


def test_a_confirmed_code_wins_over_the_airport_list():
    codes = P.PlaceCodes([{"country": "TH", "place": "Bangkok", "code": "BKK"}])
    assert codes.find("TH", ["bangkok"]) == (frozenset({"BKK"}), P.SETTING)


def test_the_airport_list_has_well_formed_rows():
    index = P.airport_index()
    assert len(index) > 1000
    assert all(len(c) == 2 and k and all(len(x) == 3 and x.isupper() for x in v) for (c, k), v in index.items())


# ── the dry run ───────────────────────────────────────────────────────────────────────────────────────────────────
def _tour(tid, sku):
    return {"tour_id": tid, "group_key": tid, "sku_key": sku}


def _place(tid, name, locality=None, country="Zalm"):
    return {"tour_id": tid, "place_name": name, "place_display_name": None, "destination_name": None,
            "locality": locality, "country": country}


def _plan(tours, places, confirmed=(), held=None):
    held = held if held is not None else {t["sku_key"]: {t["group_key"]} for t in tours if t["sku_key"]}
    return SP.plan(tours, places, countries=COUNTRIES, codes=P.PlaceCodes(confirmed, AIRPORTS), fmt=FMT, held=held)


def test_a_tour_keeps_its_number_under_the_code_of_its_first_day():
    row, = _plan([_tour(T1, "ZA-VLM-028")], [_place(T1, "Old Mill", "Velmora"), _place(T1, "Velmora")])
    assert (row.state, row.proposed_sku, row.reason) == (SP.PROPOSED, "ZA-VLM-26028", None)
    assert row.detail["code_source"] == P.AIRPORTS and row.current_sku == "ZA-VLM-028"


@pytest.mark.parametrize("sku,places,reason", [
    ("ZA-VLM-028", [], SP.NO_PLACE),
    ("ZA-VLM-028", [("Velmora", None, "Nowhere")], SP.NO_COUNTRY),
    ("ZA-VLM-028", [("Quiet Hollow", None, "Zalm")], SP.NO_CODE),
    ("ZA-VLM-028", [("Quiet Hollow", None, "Zalm"), ("Velmora", None, "Zalm")], SP.NO_CODE),   # only the first place
    ("ZA-CRN-028", [("Corran", None, "Zalm")], SP.SEVERAL_CODES),
    ("ZA-VLM-028", [("Velmora", None, "Zalm"), ("Orrin", None, "Zalm")], SP.SEVERAL_CODES),
    ("ZA-QQQ-028", [("Velmora", None, "Zalm")], SP.CODE_DIFFERS),
    (None, [("Velmora", None, "Zalm")], SP.NO_ORDER),
    ("ZA-VLM", [("Velmora", None, "Zalm")], SP.NO_ORDER)])
def test_a_tour_that_cannot_be_decided_waits_with_its_reason(sku, places, reason):
    row, = _plan([_tour(T1, sku)], [_place(T1, *p) for p in places])
    assert (row.state, row.reason, row.proposed_sku) == (SP.UNDECIDED, reason, None)


def test_a_confirmed_place_code_settles_two_airports_and_another_old_code():
    confirmed = [{"country": "ZA", "place": "Corran", "code": "CRX"}]
    row, = _plan([_tour(T1, "ZA-QQQ-7")], [_place(T1, "Corran")], confirmed)
    assert (row.state, row.proposed_sku) == (SP.PROPOSED, "ZA-CRX-26007")


def test_two_tours_that_would_share_a_sku_are_both_undecided():
    rows = _plan([_tour(T1, "ZA-VLM-028"), _tour(T2, "ZA-28"), _tour(T3, "ZA-VLM-029")],
                 [_place(t, "Velmora") for t in (T1, T2, T3)])
    assert [r.reason for r in rows] == [SP.CLASH, SP.CLASH, None]
    assert rows[0].detail["wanted"] == "ZA-VLM-26028" and rows[0].detail["clashes_with"] == [T2]
    assert SP.counts(rows) == {"tours": 3, "undecided": 2, "proposed": 1, "current": 0, "reasons": {SP.CLASH: 2}}


def test_a_sku_another_tour_has_is_a_clash_and_a_new_sku_is_left_alone():
    rows = _plan([_tour(T1, "ZA-VLM-028"), _tour(T2, "ZA-VLM-26028")], [_place(T1, "Velmora")])
    assert [(r.state, r.reason) for r in rows] == [(SP.UNDECIDED, SP.CLASH), (SP.CURRENT, None)]


# ── the old SKU as an alias ───────────────────────────────────────────────────────────────────────────────────────
def test_a_folder_matches_by_the_new_and_the_old_sku():
    index = M.build_sku_index([(T1, "ZA-VLM-26028"), (T2, "ZA-VLM-26029"), (T1, "ZA-VLM-028")])
    for name in ("ZA-VLM-28 Mill Walk", "Orrin Ride"):
        assert M.find_folder_sku(name, index).sku is None
    for name in ("ZA-VLM-028 Mill Walk", "Mill Walk - ZA-VLM-26028", "ZA-VLM-26028 Mill Walk ZA-VLM-028"):
        found = M.match_folder(name, index, [], False)
        assert (found.rule, found.tour_id) == (M.SKU, T1), name
    assert M.match_folder("ZA-VLM-028 Ride ZA-VLM-26029", index, [], False).rule == M.SKU_CONFLICT


def test_the_mapping_import_gives_no_tour_another_tours_old_sku():
    tours = [{"tour_id": T1, "country": "Zalm", "country_iso2": "ZA", "src_name": "Mill Walk", "sku": "ZA-VLM-26028",
              "aa_name": None},
             {"tour_id": T2, "country": "Zalm", "country_iso2": "ZA", "src_name": "Orrin Ride", "sku": None,
              "aa_name": None}]
    rows = [{"country": "Zalm", "tour_name": "Orrin Ride", "sku": "ZA-VLM-028", "status": "Match"}]
    assert SB.plan_rows(rows, tours, [(T1, "ZA-VLM-028")]).rows[0].outcome == SB.SKU_ON_OTHER_TOUR


# ── readiness ─────────────────────────────────────────────────────────────────────────────────────────────────────
def test_readiness_requires_the_number_the_tables_shipped_under():
    """The tables ship first, in their own PR, and get their number then. Until that file is on main there is nothing to
    compare (the migration preflight refuses a readiness key without a file)."""
    files = [f.name for f in MIGRATIONS.glob("[0-9]*_aa1482_tour_sku_alias_proposal.sql")]
    if not files:
        pytest.skip("the tour SKU tables migration is not on main yet")
    assert len(files) == 1, files
    number = int(files[0].split("_", 1)[0])
    assert number in readiness.REQUIRED_CIS_ABOVE_GAP, (
        f"the tour SKU tables are CIS {number}: set that number (and its comment) in api/core/readiness.py")
    settings_files = [f.name for f in MIGRATIONS.glob("[0-9]*_aa1482_tour_sku_settings.sql")]
    assert not {int(n.split("_", 1)[0]) for n in settings_files} & set(readiness.REQUIRED_CIS_ABOVE_GAP), (
        "readiness names the settings file, which it does not need")
