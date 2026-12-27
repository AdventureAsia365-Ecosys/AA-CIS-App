"""AA-1414 (S314) — a photo folder is never linked to a same-named tour of another length (services/photos/match.py
match_tour, services/photos/tour_length.py). The eight wrong links found on Dev on 16/12/2026, as invented names of the
same shape: the folder's length picks among same-named tours, a tie or a tour more than one day off links nothing."""
import itertools

import pytest

from services.content_workspace.sku_alias import ALIAS_ROWS_SQL
from services.photos import match as M
from services.photos import sync as S
from services.photos import tour_length as L

# (tour id, catalogue name, rewritten name, duration)
TOURS = [
    ("border-10", "Zalm-Orrin Explorer", None, "10 days"),
    ("border-12", "Zalm-Orrin Explorer", None, "12 days"),
    ("border-16", "Zalm-Orrin Explorer", None, "16 days"),
    ("river-4", "Quillport - Vessa Falls", "Quillport to Vessa Falls by Bicycle", "4 days\n3 nights"),
    ("river-6", "Quillport - Vessa Falls", None, "6 days"),
    ("loop-4", "THE COPPER LOOP", None, "4 days"),
    ("loop-5", "The Copper Loop", None, "5 days"),
    ("classic-6", "CLASSIC ZALM", None, "6 DAYS"),
    ("classic-8", "CLASSIC ZALM", None, "8 DAYS"),
    ("classic-10a", "CLASSIC ZALM", None, "10 days"),
    ("classic-10b", "CLASSIC ZALM", None, "10 days"),
    ("north-4", "NORTHERN ZALM", None, "4 DAYS"),
    ("north-8", "NORTHERN ZALM", None, "8 DAYS"),
    ("bike-16", "Orrin by Bike", None, "16 days"),
    ("lake-9", "Lantern Lake Escape", None, "9 days"),
    ("walk", "Pebble Coast Walk", None, None),
]
ROWS = [(t, n, o) for t, n, o, _d in TOURS]
DAYS = {t: L.tour_days(d, n) for t, n, _o, d in TOURS}


@pytest.mark.parametrize("folder,expected", [
    ("Zalm–Orrin Explorer - 10 days", "border-10"),                    # was the 12-day tour
    ("Zalm–Orrin Explorer - 16 days", "border-16"),                    # was the 12-day tour
    ("Quillport-Vessa Falls - 6 days", "river-6"),                     # was the 4-day tour
    ("The Copper Loop - 4 DAYS", "loop-4"),                            # was the 5-day tour
    ("Classic Zalm: Eight Days", "classic-8"),                         # was the 6-day tour
    ("Classic Zalm: Ten Days", None),                                  # two tours of 10 days: a person picks
    ("Orrim by Bike: Eight Days Across the Island - 8 days", None),    # a similar name, 8 days against 16
    ("northern zalm", None),                                           # no length, two tours of that name
])
def test_the_eight_wrong_links(folder, expected):
    assert M.match_tour(folder, ROWS, DAYS) == expected


def test_right_links_stay():
    assert M.match_tour("Zalm–Orrin Explorer - 12 days", ROWS, DAYS) == "border-12"
    assert M.match_tour("Classic Zalm: Six Days", ROWS, DAYS) == "classic-6"
    assert M.match_tour("Lantern Lake Escape", ROWS, DAYS) == "lake-9"              # no length, one tour of that name
    assert M.match_tour("Lantern Lake Escape - 10 days", ROWS, DAYS) == "lake-9"    # one day off: a travel day
    assert M.match_tour("Lantern Lake Escape - 11 days", ROWS, DAYS) is None
    assert M.match_tour("Lantern Lakes Escape - 9 days", ROWS, DAYS) == "lake-9"    # similar name, same length
    assert M.match_tour("Lantern Lakes Escape - 12 days", ROWS, DAYS) is None
    assert M.match_tour("Pebble Coast Walk - 3 days", ROWS, DAYS) == "walk"         # the tour's length is not known


def test_a_tie_without_lengths_links_nothing_and_order_never_matters():
    assert M.match_tour("Classic Zalm", ROWS) is None
    some = [r for r in ROWS if r[0].startswith(("classic", "north"))][:5]
    for folder in ("Classic Zalm: Eight Days", "Classic Zalm: Ten Days", "Northern Zalm - 8 days"):
        assert len({M.match_tour(folder, list(p), DAYS) for p in itertools.permutations(some)}) == 1, folder


def test_a_sku_still_wins_over_the_length():
    index = M.build_sku_index([("border-12", "ZO-12")])
    found = M.match_folder("ZO-12 Zalm-Orrin Explorer - 16 days", index, ROWS, True, DAYS)
    assert (found.rule, found.tour_id) == (M.SKU, "border-12")
    found = M.match_folder("Zalm-Orrin Explorer - 16 days", index, ROWS, True, DAYS)
    assert (found.rule, found.tour_id) == (M.NAME, "border-16")


@pytest.mark.parametrize("text,days", [
    ("Lantern Lake - 9 days", 9), ("Lantern Lake: Nine Days", 9), ("Lantern Lake 3D2N", 3), ("Ridge Trek 2d 1n", 2),
    ("Ridge Trek 3 Day / 2 Night (Guided)", 3), ("ZQ-01 OLD TOWN and SUBURBS - 4 hours", 1), ("Day Tour to Vessa", 1),
    ("Half-day cooking class", 1), ("Ridge Trek - two nights", 3), ("8 days - Copper Valley", 8),
    ("Two Days in Quillport and Beyond - 8 days", 8), ("Vessa Falls", None), ("Holidays in Quillport", None), ("", None),
    (None, None), ("0 days", None)])
def test_name_days(text, days):
    assert L.name_days(text) == days


def test_tour_days_reads_the_duration_then_the_name():
    assert L.tour_days("8 days + 2 days optional", "X") == 8
    assert L.tour_days("5 DAYS\n4 NIGHTS", "X") == 5
    assert L.tour_days(None, "Lantern Lake 8 Days") == 8
    assert L.tour_days("", None) is None
    assert L.split_length("Copper  Valley - 8 Days")[1] == "copper valley -"


@pytest.mark.asyncio
async def test_the_sync_matcher_reads_the_lengths():
    assert "rt.duration" in S.NAME_TOURS_SQL

    class Conn:
        async def fetch(self, sql, *args):
            return [] if sql in (S.SKU_TOURS_SQL, ALIAS_ROWS_SQL) else [
                {"tour_id": t, "src_name": n, "aa_name": o, "duration": d} for t, n, o, d in TOURS]
    match = await S.folder_matcher(Conn(), "Zalm", name_fallback=True)
    assert match("The Copper Loop - 4 DAYS").tour_id == "loop-4"
    assert match("Classic Zalm: Ten Days").rule == M.UNMATCHED
