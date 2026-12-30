"""AA-1415 (S314) — services/ingestion/upload_preview.py: the Upload preview names the outcome Commit gives each row. A row
with an empty field is saved (a warning), a row of a tour already in CIS is held for Duplicate Review, and only rows that
are neither saved nor held count as blocked. Invented tours only; no database (the two queries are patched)."""
from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from services.ingestion import upload_preview as up
from services.ingestion.jev_gates import RowVerdict
from services.ingestion.near_duplicate import Match, NearDup


def _row(name, **over):
    return {"src_name": name, "provider": "Kavora Trails Co", "country": "Laos", "duration": "3 days",
            "price_raw": "From $410", "src_itineraries": "Day 1: Kavora.", "source_tab": "Tour Data", **over}


class _NearDups:
    def __init__(self, found=None):
        self.found, self.accepted = found or {}, []

    async def check(self, row):
        return self.found.get(row.get("src_name"), NearDup())

    def in_file(self, row):
        return NearDup()

    def accept(self, row):
        self.accepted.append(row["src_name"])


@pytest.fixture
def existing(monkeypatch):
    """name -> the CIS tour the row matches."""
    tours: dict = {}

    async def match(_conn, _tenant, row):
        return tours.get(row.get("src_name"))

    monkeypatch.setattr(up, "match_existing", match)
    return tours


def _tour(**over):
    return {"tour_id": "11111111-1111-4111-8111-111111111111", "provider": "Kavora Trails Co", "country": "Laos",
            "same_provider": True, "live": True, "key_deleted_at": None, **over}


async def _preview(rows, jev=None, near=None):
    return (await up.preview_rows(None, "t", rows, jev or {}, near or _NearDups())).as_dict()


@pytest.mark.asyncio
async def test_a_row_with_an_empty_field_is_saved_and_only_warned_about(existing):
    """S313: 49 rows read as blocked, 43 of them only had no price and all 43 were loaded."""
    out = await _preview([_row("Zephyr Ridge Trek", price_raw=None), _row("Lumen Lake Walk", duration="", country=None),
                          _row("Orrin Pass Ride"), _row("Harbour Day", src_itineraries=" ")])
    assert (out["ready_count"], out["warning_count"], out["review_count"], out["blocked_count"]) == (3, 2, 0, 1)
    assert [t["missing_fields"] for t in out["tours"]] == [["price_raw"], ["country", "duration"], []]
    assert [(w["src_name"], w["reason"], w["missing_fields"]) for w in out["warning_tours"]] == [
        ("Zephyr Ridge Trek", "missing_fields", ["price_raw"]),
        ("Lumen Lake Walk", "missing_fields", ["country", "duration"])]
    assert [b["reason"] for b in out["blocked_tours"]] == ["empty_itinerary"]


@pytest.mark.asyncio
async def test_every_count_is_the_length_of_its_list(existing):
    existing["Orrin Pass Ride"] = _tour()
    out = await _preview([_row("Zephyr Ridge Trek", price_raw=None), _row("Orrin Pass Ride"), _row("X", src_itineraries="")])
    for count, rows in (("ready_count", "tours"), ("review_count", "review_tours"), ("blocked_count", "blocked_tours"),
                        ("warning_count", "warning_tours")):
        assert out[count] == len(out[rows]), count


@pytest.mark.asyncio
async def test_a_tour_already_in_cis_is_held_not_skipped(existing):
    existing["Orrin Pass Ride"] = _tour(live=False, key_deleted_at=datetime(2026, 10, 20, tzinfo=timezone.utc))
    existing["Lumen Lake Walk"] = _tour()
    out = await _preview([_row("Orrin Pass Ride"), _row("Lumen Lake Walk", price_raw=None)])
    assert (out["ready_count"], out["blocked_count"], out["warning_count"]) == (0, 0, 0)
    assert [(r["reason"], r["deleted_at"]) for r in out["review_tours"]] == [
        ("duplicate_tour", "2026-10-20T00:00:00+00:00"), ("duplicate_tour", None)]


@pytest.mark.asyncio
async def test_a_near_duplicate_is_held_for_a_person_never_skipped(existing):
    def dup(deleted_at):
        return NearDup(duplicate=Match("t1", "Zephyr Ridge Trek", "3 days", 0.9, 0.9, deleted_at=deleted_at))

    near = _NearDups({"A": dup(None), "B": dup(datetime(2026, 10, 20, tzinfo=timezone.utc))})
    out = await _preview([_row("A"), _row("B")], near=near)
    assert out["blocked_tours"] == []
    assert [(r["src_name"], r["reason"]) for r in out["review_tours"]] == [
        ("A", "duplicate_of_existing"), ("B", "duplicate_of_existing")]
    assert near.accepted == ["A", "B"]         # AA-1488: a held row is compared with the later rows too


@pytest.mark.asyncio
async def test_a_second_copy_of_a_row_with_an_empty_field_is_held(existing):
    """The first copy is saved, so the second waits for a person (AA-1488); the preview says the same."""
    near = _NearDups()
    out = await _preview([_row("Zephyr Ridge Trek", price_raw=None), _row(" zephyr ridge trek ", price_raw=None)], near=near)
    assert (out["ready_count"], out["warning_count"]) == (1, 1)
    assert out["blocked_tours"] == []
    assert [(b["reason"], b["twice_in_file"]) for b in out["review_tours"]] == [("duplicate_in_file", True)]
    assert near.accepted == ["Zephyr Ridge Trek", " zephyr ridge trek "]


@pytest.mark.asyncio
async def test_a_jev_drop_wins_over_an_empty_field(existing):
    """Commit drops the row whatever its fields hold; before, the preview called it a missing field."""
    out = await _preview([_row("Harbour Museum", price_raw=None)],
                         jev={0: RowVerdict(drop_reason="not_a_tour", kind="point_of_interest")})
    assert [b["reason"] for b in out["blocked_tours"]] == ["not_a_tour"]
    assert out["warning_count"] == 0


@pytest.mark.asyncio
async def test_a_row_without_a_name_is_blocked(existing):
    out = await _preview([_row(None)])
    assert [(b["src_name"], b["reason"]) for b in out["blocked_tours"]] == [("(no name)", "missing_name")]


@pytest.mark.asyncio
async def test_jevs_country_guess_is_a_note_never_the_country(existing):
    jev = SimpleNamespace(notes=["seen"], country="India", drop_reason=None, kind=None)
    out = await _preview([_row("Zephyr Ridge Trek", country=None)], jev={0: jev})
    (tour,), (warning,) = out["tours"], out["warning_tours"]
    assert tour["country"] is None and tour["missing_fields"] == ["country"]
    assert warning["jev_notes"] == tour["jev_notes"] == [
        "seen", "Jev suggests India; not written: the source row and file name state no country"]
    assert jev.notes == ["seen"], "the verdict itself is not changed"


# ── AA-1488: a held row is compared with the other rows of its file, wherever it stands ───────────────────────────────
GROVE = "Day 1 cedar grove lanterns. Day 2 valley bridge fireflies supper."
QUARRY = "Day 1 slate quarry echo songs. Day 2 juniper terrace bakery picnic."


class _NoTours:
    async def fetch(self, *_a):
        return []


async def _place(rows):
    from services.ingestion.near_duplicate import Checker

    conn = _NoTours()
    return await up.RowPlacer(conn, "t", Checker(conn, "t")).place_all(rows, {})


@pytest.mark.asyncio
@pytest.mark.parametrize("copy_first", [False, True])
async def test_a_renamed_copy_of_a_held_row_is_held_against_the_same_tour(existing, copy_first):
    existing["Pale Cedar Walk"] = _tour(source_group_id="22222222-2222-4222-8222-222222222222")
    rows = [_row("Pale Cedar Walk", src_itineraries=GROVE), _row("Lantern Valley Days", src_itineraries=GROVE)]
    placed = await _place(rows[::-1] if copy_first else rows)
    assert [p.kind for p in placed] == ["review", "review"]
    assert {(p.tour_id, p.group_id) for p in placed} == {(_tour()["tour_id"], "22222222-2222-4222-8222-222222222222")}
    assert all(p.twice_in_file and p.earlier is None for p in placed)
    renamed = placed[0 if copy_first else 1].entry
    assert (renamed["src_name"], renamed["reason"]) == ("Lantern Valley Days", "same_itinerary")
    assert renamed["matched_tour_id"] == _tour()["tour_id"]


@pytest.mark.asyncio
@pytest.mark.parametrize("other_first", [False, True])
async def test_the_name_of_a_row_held_for_its_itinerary_is_remembered(existing, other_first):
    """Two rows with one name and provider; only one of them has the itinerary of a tour in CIS."""
    from services.ingestion.near_duplicate import Checker

    class Conn:
        async def fetch(self, *_a):
            return [{"tour_id": "t1", "src_name": "Echo Terrace", "provider": "Other Co", "country": "Laos",
                     "duration": "3 days", "src_itineraries": GROVE, "source_group_id": "g1", "key_deleted_at": None}]

    rows = [_row("Windmill Clay Days", src_itineraries=GROVE), _row("windmill clay days", src_itineraries=QUARRY)]
    rows = rows[::-1] if other_first else rows
    placed = await up.RowPlacer(Conn(), "t", Checker(Conn(), "t")).place_all(rows, {})
    assert [(p.kind, p.tour_id, p.group_id, p.twice_in_file) for p in placed] == [("review", "t1", "g1", True)] * 2


@pytest.mark.asyncio
async def test_two_rows_of_two_tours_with_one_itinerary_are_both_marked(existing):
    existing["Pale Cedar Walk"], existing["Amber Dune Ride"] = _tour(), _tour(tour_id="t2")
    placed = await _place([_row("Pale Cedar Walk", src_itineraries=GROVE), _row("Quiet Bay", src_itineraries=QUARRY),
                           _row("Amber Dune Ride", src_itineraries=GROVE)])
    assert [(p.kind, p.tour_id, p.twice_in_file) for p in placed] == [
        ("review", _tour()["tour_id"], True), ("ready", None, False), ("review", "t2", True)]


@pytest.mark.asyncio
async def test_a_third_copy_of_a_new_tour_waits_against_the_row_that_is_saved(existing):
    rows = [_row(n, src_itineraries=GROVE) for n in ("Pale Cedar Walk", "Lantern Valley Days", "lantern valley days")]
    placed = await _place(rows)
    assert [p.kind for p in placed] == ["ready", "review", "review"]
    assert placed[1].earlier is rows[0] and placed[2].earlier is rows[0]
    assert placed[1].twice_in_file and placed[2].twice_in_file


@pytest.fixture(autouse=True)
def _short_itineraries_are_enough(monkeypatch):
    """The rows here have one-line itineraries; the least number of words is tested in test_aa1490_row_checks.py."""
    monkeypatch.setattr("services.ingestion.policy.itinerary_min_words", lambda: 0)
