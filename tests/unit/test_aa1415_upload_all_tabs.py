"""AA-1415 phase 2 (S313) — the Upload reads every tab of a supplier workbook (root audit
docs/audits/2026-12-15-S313-aa1415-sheets-reconcile/ section 5, items 1-6 and 9).

One invented workbook (names and places made up) holds what the content team's 27 files hold: a supplier tab first,
a template tab whose header sits on row 3 under a title block, a block tab with an INCLUSIONS & EXCLUSIONS column and
highlights written over several rows, a tour without an itinerary, a price tab, a copy of the template tab and an
overlap list. No DB, no AWS, no model call (the column mapper's LLM path is refused by a fake)."""
from __future__ import annotations

import json
from unittest.mock import patch

import pytest
from openpyxl import Workbook

from services.ingestion import policy
from services.ingestion.excel_parser import (BLOCK, COPY, DUPLICATES, PRICES, REFERENCE, SUPPLIERS, TEMPLATE,
                                             ExcelParser, split_inclusions_exclusions)
from shared.repository.raw_tour_repository import raw_data_json, source_columns

ITIN_A = "Day 1: Arrive in Kavora town.\nDay 2: Walk the Zephyr ridge to Lumen lake."
ITIN_B = "Day 1: Boat to Orrin island."


def _no_llm(*_a, **_k):
    raise AssertionError("the LLM column mapper must not be called for a workbook with known headers")


def _workbook(path) -> None:
    wb = Workbook()
    sup = wb.active
    sup.title = "Suppliers"
    sup.append(["NAME", "EMAIL", "PHONE", "WEBSITE"])
    sup.append(["Kavora Trails Co", "desk@kavora.invalid", "+00 000 000", "kavora.invalid"])

    tpl = wb.create_sheet("Tour Data")
    tpl.append(["Kavora tours 2027"])
    tpl.append([])
    tpl.append(["NAME", "COUNTRY", "DURATION", "SUMMARY", "HIGHLIGHTS", "ITINERARIES", "PRICE (USD)", "SKU",
                "MYSTERY NOTES", None])
    tpl.append(["Zephyr Ridge Trek", "Laos", "2 days", "A ridge walk.", "Lumen lake", ITIN_A, "From $410", "KV-01",
                "keep dry", "loose cell"])
    tpl.append(["Orrin Island Day", "Laos", "1 day", "A boat day.", None, None, "From $90", "KV-02", None, None])

    blk = wb.create_sheet("Classic (2)")
    blk.append(["NAME", "DURATION", "HIGHLIGHTS", "ITINERARY", "INCLUSIONS & EXCLUSIONS", "TYPE"])
    blk.append(["Lumen Lake Loop", "3 days", "Sunrise at Lumen lake", "Day 1: Kavora to Lumen.",
                "INCLUSIONS", "Classic"])
    blk.append([None, None, "Night market of Orrin", "Day 2: Lumen lake by kayak.", "Guide and boat", None])
    blk.append([None, None, None, "Day 3: Back to Kavora.", "EXCLUSIONS", None])
    blk.append([None, "4 days", None, None, "Flights", None])
    blk.append(["Orrin Coast Ride", "2 days", None, ITIN_B, "Bikes included", "Cycling"])
    blk.append([None, None, None, "Day 2: Coast road home.", None, None])

    price = wb.create_sheet("Hotel Rates")
    price.append(["HOTEL", "ROOM TYPE", "SINGLE", "DOUBLE"])
    price.append(["Kavora Inn", "Deluxe", 40, 55])

    cp = wb.create_sheet("Copy of Tour Data")
    cp.append(["NAME", "SUMMARY", "ITINERARIES"])
    cp.append(["Zephyr Ridge Trek", "A ridge walk.", ITIN_A])

    ov = wb.create_sheet("Overlapping")
    ov.append(["Tour 1", "Tour 2", "Overlap Type"])
    ov.append(["Zephyr Ridge Trek", "Lumen Lake Loop", "route"])
    wb.save(path)


@pytest.fixture
def book(tmp_path):
    p = tmp_path / "zz_kavora_multi_tab.xlsx"
    _workbook(p)
    return str(p)


def _parse(path, tabs=None):
    with patch("shared.llm_client.column_mapper.detect_column_mapping", _no_llm):
        parser = ExcelParser(path, source_file="raw-inbox/x/zz_kavora_multi_tab.xlsx", tabs=tabs)
        return parser.parse_workbook()


def test_every_tab_is_read_and_classified(book):
    _, tabs = _parse(book)
    kinds = {t.name: t.kind for t in tabs}
    assert kinds == {"Suppliers": SUPPLIERS, "Tour Data": TEMPLATE, "Classic (2)": BLOCK, "Hotel Rates": PRICES,
                     "Copy of Tour Data": COPY, "Overlapping": DUPLICATES}
    assert [t.name for t in tabs if t.selected] == ["Tour Data", "Classic (2)"]
    assert all(not t.importable for t in tabs if t.kind in (SUPPLIERS, PRICES, DUPLICATES, REFERENCE))


def test_the_header_row_is_found_below_a_title_block(book):
    _, tabs = _parse(book)
    tpl = next(t for t in tabs if t.name == "Tour Data")
    assert tpl.header_row == 3 and tpl.tours == 2


def test_a_header_lower_than_the_scan_window_is_reported(book):
    with patch.object(policy, "header_scan_rows", return_value=2):
        records, tabs = _parse(book)
    tpl = next(t for t in tabs if t.name == "Tour Data")
    assert tpl.header_row is None and tpl.kind == REFERENCE and not tpl.selected
    assert "no header" in tpl.note
    # without the template tab the copy is no longer a copy of anything: it is read as the tour tab it is
    assert {r["source_tab"] for r in records} == {"Classic (2)", "Copy of Tour Data"}


def test_columns_left_out_are_listed_never_silent(book):
    records, tabs = _parse(book)
    tpl = next(t for t in tabs if t.name == "Tour Data")
    assert tpl.unmatched == ["MYSTERY NOTES", "(no header, column J)"]
    assert tpl.mapped["PRICE (USD)"] == "price_raw" and tpl.mapped["SKU"] == "sku"
    zephyr = next(r for r in records if r["src_name"] == "Zephyr Ridge Trek")
    cells = zephyr["raw_data"]["cells"][0]
    assert cells["MYSTERY NOTES"] == "keep dry" and cells["(no header, column J)"] == "loose cell"
    assert zephyr["raw_data"]["unmatched"] == ["MYSTERY NOTES", "(no header, column J)"]


def test_template_rows_keep_sku_tab_and_rows(book):
    records, _ = _parse(book)
    zephyr = next(r for r in records if r["src_name"] == "Zephyr Ridge Trek")
    assert zephyr["sku"] == "KV-01" and zephyr["price_raw"] == "From $410" and zephyr["country"] == "Laos"
    assert (zephyr["source_tab"], zephyr["source_row_from"], zephyr["source_row_to"]) == ("Tour Data", 4, 4)
    assert zephyr["src_itineraries"] == ITIN_A


def test_block_continuation_rows_merge_every_column(book):
    records, tabs = _parse(book)
    loop = next(r for r in records if r["src_name"] == "Lumen Lake Loop")
    assert loop["src_itineraries"].splitlines() == ["Day 1: Kavora to Lumen.", "Day 2: Lumen lake by kayak.",
                                                    "Day 3: Back to Kavora."]
    assert loop["src_highlights"] == "Sunrise at Lumen lake\nNight market of Orrin"
    assert (loop["source_row_from"], loop["source_row_to"]) == (2, 5)
    # a single-value column keeps the tour row's value; the other one is recorded, not lost
    assert loop["duration"] == "3 days"
    assert loop["raw_data"]["conflicts"] == [{"field": "duration", "row": 5, "value": "4 days"}]
    assert len(loop["raw_data"]["cells"]) == 4
    assert loop["trip_type"] == "Classic" and loop["raw_data"]["extra"] == {"trip_type": "Classic"}
    assert next(t for t in tabs if t.name == "Classic (2)").mapped["TYPE"] == "trip_type"


def test_inclusions_and_exclusions_column_is_split(book):
    records, _ = _parse(book)
    loop = next(r for r in records if r["src_name"] == "Lumen Lake Loop")
    assert loop["inclusions"] == "Guide and boat" and loop["exclusions"] == "Flights"
    assert loop["raw_data"]["inclusions_exclusions"] == "split"
    ride = next(r for r in records if r["src_name"] == "Orrin Coast Ride")
    assert ride["inclusions"] == "Bikes included" and ride.get("exclusions") is None
    assert ride["raw_data"]["inclusions_exclusions"] == "unsplit"


def test_split_inclusions_exclusions_shapes():
    assert split_inclusions_exclusions("Inclusions:\n- guide\nExclusions: tips") == ("- guide", "tips", True)
    assert split_inclusions_exclusions("Included: boat\nNot included:\n- lunch") == ("boat", "- lunch", True)
    assert split_inclusions_exclusions("guide, boat") == ("guide, boat", None, False)
    assert split_inclusions_exclusions(None) == (None, None, False)


def test_tours_without_itinerary_are_listed_per_tab(book):
    _, tabs = _parse(book)
    tpl = next(t for t in tabs if t.name == "Tour Data")
    assert tpl.no_itinerary == [{"src_name": "Orrin Island Day", "row": 5}]
    assert tpl.as_dict()["no_itinerary_count"] == 1


def test_supplier_contacts_never_reach_raw_data(book):
    records, _ = _parse(book, tabs=["Tour Data", "Suppliers"])
    assert {r["source_tab"] for r in records} == {"Tour Data"}
    assert "desk@kavora.invalid" not in json.dumps([r["raw_data"] for r in records])


def test_chosen_tabs_only_and_never_a_price_tab(book):
    records, tabs = _parse(book, tabs=["Copy of Tour Data", "Hotel Rates"])
    assert [r["source_tab"] for r in records] == ["Copy of Tour Data"]
    rates = next(t for t in tabs if t.name == "Hotel Rates")
    assert not rates.selected and "never imported" in rates.note


def test_an_unknown_tab_is_refused(book):
    with pytest.raises(ValueError, match="not in this workbook"):
        _parse(book, tabs=["No Such Tab"])


def test_source_columns_fit_the_545_checks():
    rec = {"raw_data": {"tab": "T"}, "source_tab": "  Tour Data ", "source_row_from": 4, "source_row_to": 6}
    raw, tab, lo, hi = source_columns(rec)
    assert json.loads(raw) == {"tab": "T"} and (tab, lo, hi) == ("Tour Data", 4, 6)
    assert source_columns({"source_row_from": 5, "source_row_to": 2})[2:] == (None, None)
    assert source_columns({"source_tab": "x" * 140})[1] == "x" * 100
    assert source_columns({}) == (None, None, None, None)
    assert raw_data_json(json.dumps({"a": 1})) == '{"a": 1}' and raw_data_json("[1]") is None


def test_policy_seeded_values_equal_the_compiled_defaults():
    """The seeded fallbacks of services/ingestion/policy.py are the migration's defaults (checked once the compiled
    defaults hold the keys, i.e. with CIS 545 in the checkout; tests/unit/test_aa1415_upload_policy.py of the migration
    PR also compares them with the 545 seed rows)."""
    from shared import settings
    assert set(policy.SEEDED) == set(policy.KEYS)
    known = set(settings.READER.keys())
    for key, value in policy.SEEDED.items():
        if key in known:
            assert settings.definition(key).default_value == value, key
    assert policy.header_scan_rows() == policy.SEEDED[policy.HEADER_SCAN_ROWS_KEY]
    assert policy.llm_column_map_min_ratio() == pytest.approx(policy.SEEDED[policy.LLM_COLUMN_MAP_MIN_PCT_KEY] / 100)
    assert policy.backfill_min_score() == pytest.approx(policy.SEEDED[policy.BACKFILL_MIN_SCORE_KEY])
    assert policy.backfill_max_items() == policy.SEEDED[policy.BACKFILL_MAX_ITEMS_KEY]


def test_a_one_tab_file_with_odd_headers_still_asks_the_llm(tmp_path):
    wb = Workbook()
    ws = wb.active
    ws.append(["Programme", "Nation", "Plan"])
    ws.append(["Kavora Hills", "Laos", "Day 1: hills."])
    p = tmp_path / "zz_odd.xlsx"
    wb.save(p)
    calls = []

    def fake(cols):
        calls.append(cols)
        return {"Programme": "src_name", "Nation": "country", "Plan": "src_itineraries"}
    with patch("shared.llm_client.column_mapper.detect_column_mapping", fake):
        records, tabs = ExcelParser(str(p), source_file="zz_odd.xlsx").parse_workbook()
    assert calls == [["Programme", "Nation", "Plan"]] and tabs[0].llm_used
    assert records[0]["src_name"] == "Kavora Hills" and records[0]["src_itineraries"] == "Day 1: hills."


def test_the_llm_share_is_the_admin_setting(tmp_path):
    wb = Workbook()
    ws = wb.active
    ws.append(["Name", "Programme", "Nation", "Plan"])
    ws.append(["Kavora Hills", "x", "Laos", "Day 1: hills."])
    p = tmp_path / "zz_share.xlsx"
    wb.save(p)
    with patch.object(policy, "llm_column_map_min_ratio", return_value=0.0), \
            patch("shared.llm_client.column_mapper.detect_column_mapping", _no_llm):
        records, tabs = ExcelParser(str(p), source_file="zz_share.xlsx").parse_workbook()
    assert not tabs[0].llm_used and tabs[0].unmatched == ["Programme", "Nation", "Plan"]


def test_a_workbook_tab_with_odd_headers_never_asks_the_llm(book, tmp_path):
    from openpyxl import load_workbook
    wb = load_workbook(book)
    odd = wb.create_sheet("Notes")
    odd.append(["Programme", "Nation"])
    odd.append(["Kavora Hills", "Laos"])
    p = tmp_path / "zz_more.xlsx"
    wb.save(p)
    _, tabs = _parse(str(p))   # _no_llm raises if the mapper asks the model
    assert next(t for t in tabs if t.name == "Notes").kind == REFERENCE
