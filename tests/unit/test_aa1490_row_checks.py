"""AA-1490 — services/ingestion/row_checks.py: which imported rows are not ready, and what the preview says of the others.
Invented tours only; every date is computed from the day the test gives or from today."""
from __future__ import annotations

import json
from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from services.content_workspace.sku_format import SkuFormat
from services.ingestion import row_checks as rc
from services.ingestion.period import MAX_CHARS, period_is_past
from shared.country_resolver import country_from_tab

DAY = date(2031, 6, 15)
LONG = ("Day 1: arrive in Kavora and walk the orchard terraces with a guide before a village supper. Day 2: climb the granite "
        "ridge, picnic at the viewpoint and return by canoe at dusk.")


def _checks(*blocking, min_words=25, today=DAY):
    return rc.RowChecks(min_words, frozenset(blocking), SkuFormat("CC-AAA-YYNNN", 31), 5, today)


def _row(**over):
    return {"src_name": "Zephyr Ridge Trek", "sku": "LA-KAV-31001", "provider": "Velmora Trails Ltd", "country": "Laos",
            "duration": "2 days", "price_raw": "From $410", "src_itineraries": LONG, **over}


def _found(row, *blocking):
    return {f.check: f for f in _checks(*blocking).run(row)}


def test_a_ready_row_has_no_finding():
    assert _checks().run(_row()) == [] and rc.itinerary_problem(_row(), 25) is None


@pytest.mark.parametrize("text,problem", [
    ("", "empty_itinerary"), (None, "empty_itinerary"), ("  \n ", "empty_itinerary"),
    ("The day-by-day programme of this trip will follow later.", "needs_itinerary"),
    ("word " * 24, "needs_itinerary"), ("word " * 25, None), ("第一天抵达" * 10, None)])
def test_the_itinerary_needs_enough_words(text, problem):
    assert rc.itinerary_problem(_row(src_itineraries=text), 25) == problem


def test_the_least_number_of_words_is_a_setting(monkeypatch):
    short = _row(src_itineraries="Day 1 arrive. Day 2 depart.")
    assert rc.itinerary_problem(short) == "needs_itinerary"
    monkeypatch.setattr(rc.policy, "itinerary_min_words", lambda: 0)
    assert rc.itinerary_problem(short) is None and rc.itinerary_problem(_row(src_itineraries="")) == "empty_itinerary"


@pytest.mark.parametrize("over,check,cells", [
    ({"src_subtitle": "x" * 501}, "cell_too_long", ("src_subtitle",)),
    ({"provider": "x" * 256, "best_time_to_go": "x" * 501}, "cell_too_long", ("provider", "best_time_to_go")),
    ({"sku": "LAKAV1"}, "sku_format", ("sku",)),
    ({"sku": "VN-KAV-31001"}, "sku_country", ("sku", "country")),
    ({"period": "Update: tour temporarily unavailable"}, "unavailable", ("period",)),
    ({"period": "May to June 2030"}, "period_past", ("period",)),
    ({"price_raw": "USD 40 net per person"}, "net_price", ("price_raw",)),
    ({"exclusions": "Agent rate on request"}, "net_price", ("exclusions",)),
    ({"inclusions": "Guide. Call us: +99 555 010 2030"}, "contact", ("inclusions",)),
    ({"best_time_to_go": "See www.velmora-trails.example.com"}, "contact", ("best_time_to_go",)),
    ({"src_summary": "A walk with Velmora Trails in the hills"}, "supplier_name", ("src_summary",)),
    ({"src_description": "Hill walk. BOOK NOW (opens in a new tab)"}, "web_scraps", ("src_description",)),
    ({"src_name": "Kavora Riverside Hotel"}, "not_a_tour", ("src_name",)),
    ({"src_name": "Kavora Airport Transfer"}, "not_a_tour", ("src_name",)),
    ({"src_summary": "Then ride an elephant to the river"}, "elephant", ("src_summary",)),
    ({"src_name": "Elephant Valley Visit", "src_itineraries": "To follow."}, "elephant", ("src_name", "src_itineraries")),
    ({"country_raw_unresolved": "Vietnam, Laos"}, "country_from_tab", ("country",)),
])
def test_each_check_names_its_columns(over, check, cells):
    found = _found(_row(**over))
    assert set(found) == {check}
    assert found[check].cells == cells and found[check].blocking is (check == "cell_too_long")
    assert check in rc.CHECKS


@pytest.mark.parametrize("over", [
    {"period": "Not available in July"}, {"period": "Unavailable during the rains"}, {"sku": None},
    {"src_summary": "Learn more about the old quarter and read more about its caves"},
    {"src_name": "Orrin Trek & Homestay"}, {"src_name": "Kavora Day Tour with Private Transfers"},
    {"src_name": "Elephant Valley Visit"}, {"src_itineraries": LONG + " Sleep under a mosquito net."},
    {"sku": "VN-KAV-31001", "country_raw_unresolved": None, "country": None}])
def test_ordinary_rows_are_left_alone(over):
    assert _found(_row(**over)) == {}


def test_a_sku_of_any_listed_country_fits_a_row_with_several():
    assert "sku_country" not in _found(_row(sku="VN-KAV-31001", country_raw_unresolved="Vietnam, Laos"))


def test_a_check_blocks_only_when_the_setting_names_it():
    row = _row(price_raw="USD 40 net", period="2029")
    assert {k: f.blocking for k, f in _found(row, "period_past").items()} == {"net_price": False, "period_past": True}


def test_a_finding_never_carries_the_text_it_found():
    row = _row(inclusions="Mail zoe@velmora.example.com or +99 555 010 2030", price_raw="USD 4321 net",
               src_summary="By Velmora Trails")
    said = json.dumps([f.as_dict() for f in _checks().run(row)])
    assert not any(x in said for x in ("zoe", "555", "4321", "Velmora"))


@pytest.mark.parametrize("text,past", [
    ("", False), ("April to October", False), ("2030", True), ("2031", False), ("2030-31", False), ("2029-30", True),
    ("Year-round (brochure 2029)", False), ("1 Jan 2030 onwards", False), ("Valid till: 31/05/2031", True),
    ("Valid till 30/06/2031", False), ("Until 2031-05-31", True), ("1 Dec 2030 to 28 Feb 2031", True),
    ("1 Dec 2030 to 31 Aug 2031", False), ("2031 March 3 - March 9, May 4 - May 10", True),
    ("March 2031, November 2031", False), ("2031, dates may change", False), ("June 1 to June 5, 2031", False),
    ("March 30 - April 15, 2031 / 2032", False)])
def test_a_period_is_past_only_when_every_date_is(text, past):
    assert period_is_past(text, DAY) is past


@pytest.mark.parametrize("text,today,past", [
    # a start and no end: the tour is on sale
    *((t, date(2026, 12, 30), False) for t in (
        "From March 2026", "Available from March 2025", "from 1 Jan 2026", "Valid from 01/02/2026", "Starting June 2026", "Since 2024",
        "Since 2024, April to October", "Nov 2025 to present", "Nov 2025 - now", "Nov 2025 -", "2025+",
        "Effective 1-Oct-2024", "From 2025-03-01", "Valid from: 10/2025", "From mid-March 2025", "After May 2025",
        "From March 2025, up to 10 guests", "From 2025, April to October", "Until 31 Mar 2025, then from 1 May 2025",
        "Valid from 1 Jan 2025 until further notice")),
    # the year dates the text, not the tour
    ("April to October (updated 2025)", date(2026, 12, 30), False),
    ("April to October (updated 10/2025)", date(2026, 12, 30), False),
    ("Valid till 31/03/2025 (updated Jan 2026)", date(2026, 12, 30), True),
    # the last month has no year: it is the next one when it comes before the start month
    ("October 2025 - April", date(2026, 1, 15), False), ("October 2025 - April", date(2026, 4, 30), False),
    ("October 2025 - April", date(2026, 5, 1), True), ("2025 October to April", date(2026, 1, 15), False),
    ("From 1 October 2025 to end of April", date(2026, 1, 15), False), ("15/10/2025 - April", date(2026, 1, 15), False),
    ("October 2026 - April", date(2026, 12, 30), False), ("15/10/2025 - 15/04", date(2026, 1, 15), False),
    ("March 2025 - November", date(2026, 1, 15), True),
    # a start and an end, both over
    *((t, date(2026, 12, 30), True) for t in (
        "1-Oct-2024 to 30-Sep-2025", "Valid till 31/03/2025", "From 1-Oct-2024 to 30-Sep-2025", "From March 2025 - May 2025",
        "From March 1-April 30, 2025", "from 1/3 to 31/5/2025", "Valid from 01/02/2025 until 30/09/2025", "From 2024 to 2025",
        "Start date: 1 Mar 2025, end date: 31 May 2025", "from 1 to 5 March 2025", "Departs from the old town, March 2025",
        "From now until 31 March 2025"))])
def test_an_open_period_is_never_past(text, today, past):
    assert period_is_past(text, today) is past


def test_a_very_long_period_cell_is_not_read():
    text = "Valid till 31/03/2025"
    assert period_is_past(text.ljust(MAX_CHARS, "."), date(2026, 12, 30)) is True
    assert period_is_past(text.ljust(MAX_CHARS + 1, "."), date(2026, 12, 30)) is False


def test_the_day_is_today_by_default():
    checks = rc.RowChecks(25, frozenset(), SkuFormat("CC-AAA-YYNNN", 31), 5)
    today = date.today()
    assert [f.check for f in checks.run(_row(period=f"until {(today - timedelta(days=400)).isoformat()}"))] == ["period_past"]
    assert checks.run(_row(period=f"until {(today + timedelta(days=40)).isoformat()}")) == []


@pytest.mark.parametrize("cell,tab,country", [
    ("Vietnam, Laos", "laos", "Laos"), ("Laos, Vietnam", "VIETNAM", "Vietnam"), ("Nepal, Tibet (China)", "NEPAL", "Nepal"),
    ("Vietnam, Laos", "Laos tours 2031", "Laos"), ("Vietnam, Laos", "cambodia", None), ("Vietnam, Laos", "Sheet1", None),
    ("Vietnam", "laos", None), ("", "laos", None), (None, "laos", None), ("Himalayas", "nepal", None)])
def test_the_tab_decides_between_the_countries_of_a_cell(cell, tab, country):
    assert country_from_tab(cell, tab) == country


@pytest.mark.asyncio
async def test_load_reads_the_settings_in_force(monkeypatch):
    monkeypatch.setattr(rc.policy, "blocking_checks", lambda: frozenset({"contact"}))
    checks = await rc.load()
    assert (checks.min_words, checks.blocking) == (25, frozenset({"contact"}))
    assert checks.sku_format.matches("LA-KAV-31001")


def test_the_setting_offers_exactly_the_configurable_checks():
    from shared import settings
    allowed = settings.definition(rc.policy.BLOCKING_CHECKS_KEY).allowed_values
    assert tuple(allowed) == rc.CONFIGURABLE and set(rc.policy.SEEDED[rc.policy.BLOCKING_CHECKS_KEY]) <= set(allowed)


@pytest.mark.asyncio
async def test_a_row_that_is_not_ready_is_skipped_before_any_comparison(monkeypatch):
    from services.ingestion import upload_preview as up

    async def compared(_conn, _tenant, row):
        raise AssertionError(row["src_name"])

    monkeypatch.setattr(up, "match_existing", compared)
    rows = [_row(src_itineraries="To follow.", src_subtitle="x" * 501), _row(period="2020"),
            _row(src_itineraries="To follow.", price_raw="USD 40 net")]
    out = await up.preview_rows(None, "t", rows, {}, SimpleNamespace())
    assert [b["reason"] for b in out.blocked] == ["needs_itinerary", "period_past", "needs_itinerary"]
    assert all(b["sku"] == "LA-KAV-31001" for b in out.blocked) and not out.review
    assert [c["check"] for c in out.blocked[0]["checks"]] == ["cell_too_long"]
    assert "501 characters" in out.blocked[0]["message"]
    assert [(c["reason"], c["outcome"]) for c in out.checks] == [("net_price", "blocked")]
