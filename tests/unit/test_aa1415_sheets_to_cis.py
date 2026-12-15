"""AA-1415 items 7 and 10 (S313) — scripts/aa1415/sheets_to_cis.py turns the sheet reconcile into an import file of the
tours missing in CIS (CIS template, read back by the Upload parser) and the body of the sheet backfill route.
Invented tours, places and values; no DB, no AWS."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from unittest.mock import patch

from services.ingestion.excel_parser import TEMPLATE, ExcelParser

_PATH = Path(__file__).resolve().parents[2] / "scripts" / "aa1415" / "sheets_to_cis.py"
_spec = importlib.util.spec_from_file_location("aa1415_sheets_to_cis", _PATH)
s2c = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(s2c)

T1 = "11111111-1111-4111-8111-111111111111"
T2 = "22222222-2222-4222-8222-222222222222"
SHEETS = {"schema": "aa1415.sheets.v1", "tours": [
    {"key": "KV-01", "country": "Laos", "title": "Zephyr Ridge Trek", "supplier": "Kavora Trails Co",
     "overview": "A ridge walk.", "highlights": "Lumen lake\nKavora market", "inclusions": ["Guide", "Boat"],
     "exclusions": "None", "price_text": "From $410", "best_time_to_go": None, "activities": {"inferred": ["hike"]},
     "links": ["https://kavora.invalid/zephyr"], "sku": "KV-01", "duration_text": "2 days",
     "itinerary_text": "Day 1: Kavora.\nDay 2: Lumen lake.",
     "source": {"file": "KAVORA", "tab": "Tour Data", "row": 2}},
    {"key": "KV-02", "country": "Laos", "title": "Orrin Island Day", "supplier": "Kavora Trails Co",
     "summary": "A boat day.", "itinerary_text": None, "price_text": "From $90"},
    {"key": "BT-09", "country": "Bhutan", "title": "Lumen Pass Trek", "itinerary_text": "Day 1: The pass."},
]}
RECONCILE = {"schema": "aa1415.reconcile.v1", "matched": [
    {"country": "Laos", "sheet_key": "KV-01", "cis_tour_id": T1, "cis_state": "active", "score": 1.0,
     "source": {"file": "KAVORA", "tab": "Tour Data", "row": 2}},
    {"country": "Laos", "sheet_key": "KV-02", "cis_tour_id": T2, "cis_state": "trashed", "score": 1.0},
], "missing_in_cis": [
    {"country": "Laos", "sheet_key": "KV-02", "sheet_title": "Orrin Island Day",
     "source": {"file": "KAVORA", "tab": "Tour Data", "row": 3}},
    {"country": "Bhutan", "sheet_key": "BT-09", "sheet_title": "Lumen Pass Trek",
     "source": {"file": "PASS", "tab": "tours", "row": 7}},
]}


def test_backfill_body_takes_active_pairs_and_source_text_only():
    body = s2c.backfill_body(RECONCILE, SHEETS)
    assert body["apply"] is False and len(body["items"]) == 1
    item = body["items"][0]
    assert item["tour_id"] == T1 and item["score"] == 1.0 and item["sheet_key"] == "KV-01"
    assert item["fields"] == {"src_summary": "A ridge walk.", "src_highlights": "Lumen lake\nKavora market",
                              "inclusions": "Guide\nBoat", "price_raw": "From $410",
                              "links": "https://kavora.invalid/zephyr", "sku": "KV-01", "duration": "2 days"}
    # the literal "None", an inferred dict and an empty value never become a field; the country is never sent
    assert "exclusions" not in item["fields"] and "activities" not in item["fields"]
    assert s2c.backfill_body(RECONCILE, SHEETS, country="Bhutan")["items"] == []


def test_missing_xlsx_round_trips_through_the_upload_parser(tmp_path):
    rows = s2c.missing_rows(RECONCILE, SHEETS)
    assert sorted(rows) == ["Bhutan", "Laos"]
    paths = s2c.write_xlsx(rows, str(tmp_path))
    assert sorted(p.name for p in paths) == ["BHUTAN_missing_in_cis.xlsx", "LAOS_missing_in_cis.xlsx"]
    laos = next(p for p in paths if p.name.startswith("LAOS"))
    with patch("shared.llm_client.column_mapper.detect_column_mapping", side_effect=AssertionError("no LLM")):
        records, tabs = ExcelParser(str(laos), source_file=laos.name).parse_workbook()
    assert tabs[0].kind == TEMPLATE and tabs[0].name == "Tour Data" and tabs[0].header_row == 1
    assert tabs[0].unmatched == ["SOURCE FILE", "SOURCE TAB", "SOURCE ROW"]
    rec = records[0]
    assert (rec["src_name"], rec["country"], rec["provider"], rec["price_raw"]) == (
        "Orrin Island Day", "Laos", "Kavora Trails Co", "From $90")
    assert rec["raw_data"]["cells"][0]["SOURCE ROW"] == "3"
    assert tabs[0].no_itinerary == [{"src_name": "Orrin Island Day", "row": 2}]


def test_cli_writes_the_body(tmp_path):
    r, s = tmp_path / "r.json", tmp_path / "s.json"
    r.write_text(json.dumps(RECONCILE))
    s.write_text(json.dumps(SHEETS))
    out = tmp_path / "body.json"
    assert s2c.main(["backfill-body", "--reconcile", str(r), "--sheets", str(s), "--out", str(out)]) == 0
    assert json.loads(out.read_text())["items"][0]["tour_id"] == T1
