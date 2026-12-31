"""AA-1490 — the import lists the rows that are not ready, on real Postgres and a real workbook: the preview and the save say
the same of every row, a row without a usable itinerary is never a tour nor a Duplicate Review row, and a row that lists
several countries takes the one of its tab. The workbook and the two calls are the fixture of
test_aa1488_import_nothing_lost_pg.py. Invented tours only; dates are computed from today."""
import json
import os
import re
import sys
from datetime import date, timedelta

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.insert(0, os.path.dirname(__file__))
from test_aa1488_import_nothing_lost_pg import _hint, imports  # noqa: E402,F401

from services.content_workspace import sku_format  # noqa: E402
from services.ingestion import policy, row_checks  # noqa: E402
from shared import settings  # noqa: E402

HEADERS = ["NAME", "SKU", "COUNTRY", "DURATION", "PROVIDER", "PRICE", "ITINERARIES", "SUBTITLE", "PERIOD", "INCLUDES"]
# check -> the cells of a row that has this problem and no other
PROBLEMS = {
    "cell_too_long": {"SUBTITLE": "long " * 101},
    "sku_format": {"SKU": "KAVORA1"},
    "sku_country": {"SKU": "VN-KAV-26077"},
    "unavailable": {"PERIOD": "Tour temporarily unavailable"},
    "period_past": {"PERIOD": "May to June 2020"},
    "net_price": {"PRICE": "USD 40 net per person"},
    "contact": {"INCLUDES": "Guide and lunch. Call us: +99 555 010 2030"},
    "supplier_name": {"SUBTITLE": "A walk with Velmora Trails"},
    "web_scraps": {"SUBTITLE": "Hill walk. BOOK NOW"},
    "not_a_tour": {"NAME": "Kavora Riverside Hotel"},
    "elephant": {"SUBTITLE": "Then ride an elephant to the river"},
}


def _text(word):
    """An itinerary of 40 words no other row has."""
    return " ".join(f"{word}{chr(97 + i // 26)}{chr(97 + i % 26)}" for i in range(40))


def _row(n, **cells):
    word = "".join(chr(97 + int(d)) for d in f"{n:03d}") + "zu"
    row = {"NAME": f"Orrin {word} Trek", "SKU": f"LA-KAV-26{n:03d}", "COUNTRY": "Laos", "DURATION": "3 days",
           "PROVIDER": "Velmora Trails Ltd", "PRICE": "From $410", "ITINERARIES": _text(word), **cells}
    return [row.get(h) for h in HEADERS]


def _said(entries):
    return [(e["src_name"], e["sku"], e["reason"], [c["check"] for c in e.get("checks") or []], e.get("outcome"))
            for e in entries]


@pytest.mark.asyncio
async def test_a_placeholder_itinerary_is_neither_a_tour_nor_a_duplicate(imports):  # noqa: F811
    placeholder = "The day-by-day programme of this trip will follow later."
    rows = [_row(1, ITINERARIES=placeholder), _row(2, ITINERARIES=placeholder), _row(3, ITINERARIES=None), _row(4)]
    key = imports.workbook({"laos": rows}, HEADERS)
    plan = await imports.preview(key)
    assert (plan["ready_count"], plan["review_count"], plan["blocked_count"]) == (1, 0, 3)
    done = await imports.commit(key)
    assert (done["tours_written"], done["tours_staged"], done["rows_dropped"]) == (1, 0, 3)
    want = [("needs_itinerary", "LA-KAV-26001"), ("needs_itinerary", "LA-KAV-26002"), ("empty_itinerary", "LA-KAV-26003")]
    for said in (plan["blocked_tours"], done["skipped"]):
        assert [(e["reason"], e["sku"]) for e in said] == want
    assert await imports.pool.fetchval("SELECT count(*) AS n FROM silver_aa_internal.raw_tours WHERE sku = ANY($1)",
                                       [s for _r, s in want]) == 0
    details = json.loads(await imports.pool.fetchval(
        "SELECT ingest_details::text AS d FROM shared.pipeline_runs WHERE batch_id = $1::uuid", done["source_id"]))
    assert [(e["reason"], e["sku"]) for e in details["skipped"]] == want


@pytest.mark.asyncio
@pytest.mark.parametrize("blocking", [False, True])
async def test_the_preview_and_the_save_say_the_same_for_each_check(imports, monkeypatch, blocking):  # noqa: F811
    assert set(PROBLEMS) == {row_checks.CELL_TOO_LONG, *row_checks.CONFIGURABLE}
    monkeypatch.setattr(policy, "blocking_checks", lambda: frozenset(row_checks.CONFIGURABLE if blocking else ()))
    first = 200 if blocking else 100
    key = imports.workbook({"laos": [_row(first + i, **cells) for i, cells in enumerate(PROBLEMS.values())]}, HEADERS)
    plan, done = await imports.preview(key), await imports.commit(key)
    assert _said(plan["blocked_tours"]) == _said(done["skipped"])
    assert _said(plan["check_tours"]) == _said(done["checks"])
    assert (plan["ready_count"], plan["review_count"]) == (done["tours_written"], done["tours_staged"])
    stopped = list(PROBLEMS) if blocking else ["cell_too_long"]
    assert [e["reason"] for e in plan["blocked_tours"]] == stopped
    assert [[c["check"] for c in e["checks"]] for e in plan["check_tours"]] == [[c] for c in PROBLEMS if c not in stopped]
    stored = await imports.pool.fetchval("SELECT ingest_details::text AS d FROM shared.pipeline_runs "
                                         "WHERE batch_id = $1::uuid", done["source_id"])
    assert len(json.loads(stored)["checks"]) == len(plan["check_tours"])
    # a random tour id may hold the same digits
    assert not re.search(r"555|USD|Velmora", re.sub(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}", "", stored))


@pytest.mark.asyncio
async def test_the_country_of_the_tab_is_saved_and_the_full_text_kept(imports):  # noqa: F811
    key = imports.workbook({"laos": [_row(301, COUNTRY="Vietnam, Laos")], "cambodia": [_row(302, COUNTRY="Vietnam, Laos")]},
                           HEADERS)
    plan, done = await imports.preview(key), await imports.commit(key)
    assert [t["country"] for t in plan["tours"]] == ["Laos", None]
    assert [e["reason"] for e in plan["check_tours"]] == ["country_from_tab"] == [e["reason"] for e in done["checks"]]
    rows = await imports.pool.fetch("SELECT country, country_raw_unresolved FROM silver_aa_internal.raw_tours "
                                    "WHERE sku IN ('LA-KAV-26301', 'LA-KAV-26302') ORDER BY sku")
    assert [tuple(r) for r in rows] == [("Laos", "Vietnam, Laos"), (None, "Vietnam, Laos")]


@pytest.mark.asyncio
async def test_a_trip_in_the_tabs_of_two_countries_is_still_one_tour(imports):  # noqa: F811
    """Its saved country is only the one of its tab, so it is compared with the tours of every country."""
    itinerary = _text("shared")
    first = imports.workbook({"laos": [_row(401, COUNTRY="Vietnam, Laos", ITINERARIES=itinerary)]}, HEADERS)
    assert (await imports.commit(first))["tours_written"] == 1
    again = imports.workbook({"vietnam": [
        _row(402, SKU="VN-KAV-26402", COUNTRY="Vietnam, Laos", ITINERARIES=itinerary),
        _row(403, SKU="VN-KAV-26403", NAME=_row(401)[0], PROVIDER="Harbour Fox Tours", COUNTRY="Laos, Vietnam")]}, HEADERS)
    plan = await imports.preview(again)
    assert [e["reason"] for e in plan["review_tours"]] == ["same_itinerary", "duplicate_tour"]
    single = imports.workbook({"vietnam": [_row(404, SKU="VN-KAV-26404", COUNTRY="Vietnam", ITINERARIES=itinerary)]},
                              HEADERS)
    assert (await imports.preview(single))["review_count"] == 1


@pytest.mark.asyncio
async def test_a_period_that_ends_later_is_saved(imports):  # noqa: F811
    until = date.today() + timedelta(days=60)
    key = imports.workbook({"laos": [_row(501, PERIOD=f"until {until.isoformat()}")]}, HEADERS)
    assert (await imports.preview(key))["ready_count"] == 1


@pytest.mark.asyncio
async def test_the_column_limits_are_the_ones_of_the_table(imports):  # noqa: F811
    """Only the four: on Dev every other text column has no length (the replayed schema still has older ones)."""
    rows = await imports.pool.fetch(
        "SELECT column_name AS c, character_maximum_length AS n FROM information_schema.columns WHERE table_schema = "
        "'silver_aa_internal' AND table_name = 'raw_tours' AND character_maximum_length IS NOT NULL")
    limits = {r["c"]: r["n"] for r in rows}
    assert {c: limits.get(c) for c in row_checks.COLUMN_LIMITS} == row_checks.COLUMN_LIMITS


@pytest.mark.asyncio
async def test_the_two_settings_are_the_compiled_defaults(imports):  # noqa: F811
    for key in (policy.ITINERARY_MIN_WORDS_KEY, policy.BLOCKING_CHECKS_KEY):
        row = await imports.pool.fetchrow(
            "SELECT default_value::text AS d, allowed_values::text AS a, approval, enforced, "
            "shared.setting_guide_complete(guide) AS guided FROM shared.setting_definition WHERE key = $1", key)
        d = settings.definition(key)
        assert json.loads(row["d"]) == d.default_value == policy.SEEDED[key], key
        assert json.loads(row["a"] or "null") == (list(d.allowed_values) if d.allowed_values is not None else None), key
        assert (row["approval"], row["enforced"], row["guided"]) == ("single", True, True), key
    assert (await sku_format.sku_format()).matches("LA-KAV-26001")
