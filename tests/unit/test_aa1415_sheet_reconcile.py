"""AA-1415 — services/ingestion/sheet_reconcile.py and its offline command scripts/aa1415/sheets_reconcile.py on invented
sheet and CIS records: title normalising, the score (never an exact string alone), which countries are compared (the
row's own country or any country it names), one-to-one assignment with active CIS tours before retired and trashed ones,
the CIS state, field differences, the removal list, live overlap pairs, per-country counts, the reason of every row of
the admin report, the export-output parser (a cut output is refused) and the command. No network, no database."""
from __future__ import annotations

import csv
import importlib.util
import io
import json
from pathlib import Path

import pytest

from services.ingestion import sheet_reconcile as sr

_PATH = Path(__file__).resolve().parents[2] / "scripts" / "aa1415" / "sheets_reconcile.py"
_spec = importlib.util.spec_from_file_location("aa1415_sheets_reconcile", _PATH)
cmd = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cmd)


def s_tour(key, title, country="Bhutan", days=5, itin=5, countries=None, aliases=(), removal=False, **fields):
    f = {k: fields.get(k, False) for k in sr.COMPARED_FIELDS}
    return dict(key=key, country=country, countries=countries or [country], title=title, aliases=list(aliases),
                days=days, itinerary_day_count=itin, fields=f, removal=removal,
                source={"file": "INVENTED/SHEET", "file_id": "f1", "tab": "Tour Data", "row": 2})


def c_tour(tid, title, country="Bhutan", days=5, itin=5, state="active", published=True, lifecycle_stage="active",
           master_status="", **flags):
    t = dict(tour_id=tid, country=country, country_iso2=None, title=title, days=days, itinerary_day_count=itin,
             has_itinerary=True, source_status=state if state in ("trashed", "superseded") else "active",
             deleted=state == "trashed", lifecycle_stage=lifecycle_stage,
             master_status=master_status if master_status != "" else ("active" if published else None),
             published=published,
             pipeline_status="published" if published else "ingested", source_file="INVENTED.xlsx",
             entry_origin="sheet")
    for k in sr.CIS_FLAG.values():
        t[k] = flags.get(k, False)
    return t


def sheets_doc(tours, pairs=()):
    return {"schema": sr.SHEETS_SCHEMA, "tours": tours, "removal_list": [], "overlap_pairs": list(pairs)}


def cis_doc(tours):
    return {"schema": sr.CIS_SCHEMA, "tours": tours}


def run(sheet_tours, cis_tours, pairs=(), min_score=0.75):
    sheets = sr.prepare_sheets(json.loads(json.dumps(sheets_doc(sheet_tours, pairs))))
    return sr.reconcile(sheets, cmd.parse_cis_text(json.dumps(cis_doc(cis_tours))), min_score, 0.95)


def test_title_normalising():
    assert sr.norm_title("Café Ridge & Lake – Walk") == "cafe ridge and lake walk"
    assert sr.norm_title("Misty Ridge Walk - 3 Days / 2 Nights (Guided)", True) == "misty ridge walk"
    assert sr.norm_title("Misty​Ridge") == "mistyridge"
    assert sr.norm_title(None) == ""


def test_country_code():
    assert sr.country_code("South Korea") == "KR"
    assert sr.country_code("Sri_Lanka") == "LK"
    assert sr.country_code("Nowhere") is None
    assert sr.country_code("Bhutan", "bt") == "BT"


def test_title_score_kinds():
    assert sr.title_score(["Misty Ridge Walk"], "misty ridge walk") == (1.0, "exact")
    assert sr.title_score(["Other", "Misty Ridge Walk"], "Misty Ridge Walk")[1] == "exact_alias"
    assert sr.title_score(["Misty Ridge Walk 3 days"], "Misty Ridge Walk - 3 Days")[0] == 1.0
    assert sr.title_score(["Misty Ridge Walk 3 days"], "Misty Ridge Walk")[1] == "equal_without_duration"
    assert sr.title_score(["Misty Ridge Walk Through The Pines"], "Misty Ridge Walk")[1] == "prefix"
    score, how = sr.title_score(["Golden Hill Loop"], "Silver Bay Cruise")
    assert score < 0.5
    assert how == "similar"


def test_days_change_the_score():
    s = s_tour("K1", "Misty Ridge Walk", days=5)
    s["_cc"] = "BT"
    same = sr.match_score(s, dict(c_tour("c1", "Misty Ridge Walk", days=5), _cc="BT"))[0]
    unknown = sr.match_score(s, dict(c_tour("c1", "Misty Ridge Walk", days=None), _cc="BT"))[0]
    other = sr.match_score(s, dict(c_tour("c1", "Misty Ridge Walk", days=9), _cc="BT"))[0]
    assert same == 1.0
    assert same > unknown
    assert unknown > other


def test_match_missing_and_cis_only():
    res = run([s_tour("BT-1", "Misty Ridge Walk"), s_tour("BT-2", "Cloud Pass Trek", days=9, itin=9)],
              [c_tour("c1", "MISTY RIDGE WALK"), c_tour("c2", "Lantern Valley Drive", days=3)])
    assert [m["sheet_key"] for m in res["matched"]] == ["BT-1"]
    assert [m["sheet_key"] for m in res["missing_in_cis"]] == ["BT-2"]
    assert [c["cis_tour_id"] for c in res["cis_not_in_sheets"]] == ["c2"]
    row = res["per_country"][0]
    assert (row["sheet_tours"], row["cis_active"], row["matched_active"], row["missing_in_cis"],
                      row["cis_not_in_sheets"]) == (2, 2, 1, 1, 1)


def test_same_title_tours_are_told_apart_by_days():
    res = run([s_tour("LA-1", "Southern Loop", country="Laos", days=5),
               s_tour("LA-2", "Southern Loop", country="Laos", days=8)],
              [c_tour("c8", "Southern Loop", country="Laos", days=8),
               c_tour("c5", "Southern Loop", country="Laos", days=5)])
    pairs = {m["sheet_key"]: m["cis_tour_id"] for m in res["matched"]}
    assert pairs == {"LA-1": "c5", "LA-2": "c8"}


def test_one_to_one_leaves_the_extra_sheet_copy_missing():
    res = run([s_tour("LA-1", "Southern Loop", country="Laos"), s_tour("LA-2", "Southern Loop", country="Laos")],
              [c_tour("c1", "Southern Loop", country="Laos")])
    assert len(res["matched"]) == 1
    assert len(res["missing_in_cis"]) == 1


def test_active_before_trashed_and_trash_only():
    res = run([s_tour("BT-1", "Misty Ridge Walk"), s_tour("BT-2", "Cloud Pass Trek")],
              [c_tour("old", "Misty Ridge Walk", state="trashed"), c_tour("new", "Misty Ridge Walk"),
               c_tour("t2", "Cloud Pass Trek", state="trashed", published=False)])
    by = {m["sheet_key"]: m for m in res["matched"]}
    assert by["BT-1"]["cis_tour_id"] == "new"
    assert by["BT-2"]["cis_state"] == "trashed"
    row = res["per_country"][0]
    assert (row["matched_active"], row["matched_trash_only"], row["cis_trashed"]) == (1, 1, 2)


def test_superseded_versions_are_ignored():
    res = run([s_tour("BT-1", "Misty Ridge Walk")],
              [c_tour("v1", "Misty Ridge Walk", state="superseded"), c_tour("v2", "Misty Ridge Walk")])
    assert res["matched"][0]["cis_tour_id"] == "v2"
    assert res["cis_not_in_sheets"] == []


def test_cross_border_sheet_tour_matches_a_tour_filed_under_the_other_country():
    res = run([s_tour("LA-9", "River Border Ride", country="Laos", countries=["Laos", "Thailand"], days=10)],
              [c_tour("th1", "River Border Ride", country="Thailand", days=10)])
    assert res["matched"][0]["cis_country"] == "Thailand"
    th = [r for r in res["per_country"] if r["country"] == "Thailand"][0]
    assert th["cis_not_in_sheets"] == 0


def test_other_country_is_never_a_candidate():
    res = run([s_tour("BT-1", "Misty Ridge Walk")], [c_tour("c1", "Misty Ridge Walk", country="Mongolia")])
    assert res["matched"] == []


def test_low_score_is_not_a_match_and_the_limit_is_the_callers():
    sheet, cis = [s_tour("BT-1", "Misty Ridge Walk Through Pines", days=5)], [c_tour("c1", "Misty Ridge Hike", days=7)]
    strict = run(sheet, cis)
    assert strict["matched"] == [] and strict["missing_in_cis"][0]["closest"]["cis_tour_id"] == "c1"
    loose = run(sheet, cis, min_score=0.3)
    assert [m["confidence"] for m in loose["matched"]] == ["low"]


def test_a_row_that_names_only_another_country_matches_the_tour_filed_under_its_own():
    """S313: 8 rows of the Sri Lanka file name only the Maldives; they were loaded as Sri Lanka tours and read as
    missing. The row's own country counts next to every country it names."""
    row = s_tour("LK-9", "Coral Atoll Hop", country="Sri Lanka", countries=["Maldives"])
    assert sr.country_set(row) == {"LK", "MV"}
    own = run([row], [c_tour("c1", "Coral Atoll Hop", country="Sri Lanka")])
    assert [m["cis_tour_id"] for m in own["matched"]] == ["c1"]
    named = run([row], [c_tour("c2", "Coral Atoll Hop", country="Maldives")])
    assert [m["cis_tour_id"] for m in named["matched"]] == ["c2"]
    assert run([row], [c_tour("c3", "Coral Atoll Hop", country="Nepal")])["matched"] == []


def test_country_set_without_countries_or_with_an_unknown_name():
    assert sr.country_set({"country": "Laos"}) == {"LA"}
    assert sr.country_set({"country": "Laos", "countries": None}) == {"LA"}
    assert sr.country_set({"country": "Laos", "countries": ["Atlantis", "Thailand"]}) == {"LA", "TH"}


def test_the_score_shortcut_never_changes_a_match():
    """match_score may skip the slow ratio below the limit; at or above it the score is exact."""
    titles = ["Misty Ridge Walk", "Misty Ridge Walk Through Pines", "Ridge Walk of Mist", "Cloud Pass Trek",
              "Mist Ridge Walks 4 days", "Pass of Clouds Trek"]
    for a in titles:
        for b in titles:
            s, c = dict(s_tour("K", a), _cc="BT"), dict(c_tour("c", b, days=None), _cc="BT")
            full = sr.match_score(s, c)
            for limit in (0.5, 0.75, 0.95):
                quick = sr.match_score(s, c, limit)
                assert quick == full if full[0] >= limit else quick[0] < limit, (a, b, limit)


def test_field_differences():
    s = s_tour("BT-1", "Misty Ridge Walk Through Pines", days=6, itin=7, best_time_to_go=True, inclusions=True)
    c = c_tour("c1", "Misty Ridge Walk", days=5, itin=5, has_inclusions=True, has_price=True)
    diffs = sr.field_diffs(s, c)
    assert "title" in diffs
    assert "days: sheet 6 / CIS 5" in diffs
    assert "itinerary days: sheet 7 / CIS 5" in diffs
    assert "best_time_to_go: sheet only" in diffs
    assert "price_text: CIS only" in diffs
    assert "inclusions: sheet only" not in diffs


def test_itinerary_without_day_headings_is_not_called_missing():
    s = s_tour("BT-1", "Misty Ridge Walk", itin=4)
    no_heads = c_tour("c1", "Misty Ridge Walk", itin=0)
    empty = dict(c_tour("c2", "Misty Ridge Walk", itin=0), has_itinerary=False)
    assert "itinerary days: sheet 4 / CIS no day headings" in sr.field_diffs(s, no_heads)
    assert "itinerary: sheet only" in sr.field_diffs(s, empty)


def test_alias_title_is_not_a_title_difference():
    s = s_tour("BT-1", "Misty Ridge Walk", aliases=["Misty Ridge"])
    assert "title" not in sr.field_diffs(s, c_tour("c1", "Misty Ridge"))


def test_removal_list_and_live_overlap_pairs():
    res = run([s_tour("CN-1", "Lotus Plain Tour", country="China", removal=True),
               s_tour("CN-2", "Lotus Plain Highlights", country="China", days=7, itin=7),
               s_tour("CN-3", "Jade Gorge Hike", country="China", removal=True)],
              [c_tour("c1", "Lotus Plain Tour", country="China"),
               c_tour("c2", "Lotus Plain Highlights", country="China", days=7, itin=7),
               c_tour("c3", "Jade Gorge Hike", country="China", state="trashed")],
              pairs=[{"country": "China", "a": "CN-1", "b": "CN-2", "kind": "overlap_tab"},
                     {"country": "China", "a": "CN-1", "b": "CN-3", "kind": "overlap_tab"}])
    assert [r["sheet_key"] for r in res["removal_still_active"]] == ["CN-1"]
    assert [(p["a"], p["b"]) for p in res["overlap_pairs_live"]] == [("CN-1", "CN-2")]
    assert res["overlap_pairs_live"][0]["both_published"]
    assert res["totals"]["removal_still_active"] == 1


def test_cis_state_reads_lifecycle_stage_and_master_status():
    assert sr.cis_state(c_tour("c1", "A")) == "active"
    assert sr.cis_state(c_tour("c1", "A", lifecycle_stage="retired")) == "retired"
    assert sr.cis_state(c_tour("c1", "A", master_status="inactive")) == "retired"
    assert sr.cis_state(c_tour("c1", "A", lifecycle_stage="phasing_out")) == "active"
    assert sr.cis_state(c_tour("c1", "A", state="trashed", lifecycle_stage="retired")) == "trashed"
    assert sr.cis_state(c_tour("c1", "A", master_status="trashed")) == "trashed"
    assert sr.cis_state(c_tour("c1", "A", state="superseded", master_status="inactive")) == "superseded"
    # An export without the lifecycle field (older shape) still reads as active.
    assert sr.cis_state({"tour_id": "c1", "source_status": "active"}) == "active"


def test_retired_or_inactive_tour_is_not_still_active():
    res = run([s_tour("CN-1", "Lotus Plain Tour", country="China", removal=True),
               s_tour("CN-2", "Jade Gorge Hike", country="China")],
              [c_tour("c1", "Lotus Plain Tour", country="China", lifecycle_stage="retired",
                      master_status="inactive"),
               c_tour("c2", "Jade Gorge Hike", country="China", master_status="inactive"),
               c_tour("c3", "Amber Lake Ride", country="China", lifecycle_stage="retired")],
              pairs=[{"country": "China", "a": "CN-1", "b": "CN-2", "kind": "overlap_tab"}])
    assert res["removal_still_active"] == []
    assert res["removal_phasing_out"] == []
    assert res["overlap_pairs_live"] == []
    assert {m["sheet_key"]: m["cis_state"] for m in res["matched"]} == {"CN-1": "retired", "CN-2": "retired"}
    assert [(c["cis_tour_id"], c["cis_state"]) for c in res["cis_not_in_sheets"]] == [("c3", "retired")]
    row = res["per_country"][0]
    assert (row["cis_active"], row["cis_retired"], row["matched_active"], row["matched_retired_only"],
                      row["cis_not_in_sheets"], row["removal_still_active"]) == (0, 3, 0, 2, 0, 0)


def test_assignment_order_active_then_retired_then_trashed():
    res = run([s_tour("BT-1", "Misty Ridge Walk"), s_tour("BT-2", "Cloud Pass Trek")],
              [c_tour("t1", "Misty Ridge Walk", state="trashed"),
               c_tour("r1", "Misty Ridge Walk", lifecycle_stage="retired"),
               c_tour("a1", "Misty Ridge Walk"),
               c_tour("t2", "Cloud Pass Trek", state="trashed"),
               c_tour("r2", "Cloud Pass Trek", master_status="inactive")])
    assert {m["sheet_key"]: m["cis_tour_id"] for m in res["matched"]} == {"BT-1": "a1", "BT-2": "r2"}
    row = res["per_country"][0]
    assert (row["matched_active"], row["matched_retired_only"], row["matched_trash_only"],
                      row["cis_retired"], row["cis_trashed"]) == (1, 1, 0, 2, 2)


def test_phasing_out_tour_is_live_but_flagged():
    res = run([s_tour("CN-1", "Lotus Plain Tour", country="China", removal=True),
               s_tour("CN-2", "Lotus Plain Highlights", country="China", days=7, itin=7),
               s_tour("CN-3", "Jade Gorge Hike", country="China", removal=True)],
              [c_tour("c1", "Lotus Plain Tour", country="China", lifecycle_stage="phasing_out"),
               c_tour("c2", "Lotus Plain Highlights", country="China", days=7, itin=7),
               c_tour("c3", "Jade Gorge Hike", country="China")],
              pairs=[{"country": "China", "a": "CN-1", "b": "CN-2", "kind": "overlap_tab"}])
    assert [r["sheet_key"] for r in res["removal_still_active"]] == ["CN-3"]
    assert [r["sheet_key"] for r in res["removal_phasing_out"]] == ["CN-1"]
    assert len(res["overlap_pairs_live"]) == 1
    assert res["overlap_pairs_live"][0]["phasing_out"]
    by = {m["sheet_key"]: m for m in res["matched"]}
    assert (by["CN-1"]["cis_state"], by["CN-1"]["phasing_out"]) == ("active", True)
    row = res["per_country"][0]
    assert (row["cis_active"], row["cis_phasing_out"], row["removal_still_active"],
                      row["removal_phasing_out"]) == (3, 1, 1, 1)
    md = cmd.render_markdown(res)
    assert "Removal-list tours already phasing out in CIS: 1" in md
    rows = list(csv.DictReader(io.StringIO(cmd.render_csv(res))))
    assert {r["sheet_key"]: r["phasing_out"] for r in rows} == {"CN-1": "yes", "CN-2": "", "CN-3": ""}


def test_stable_result():
    a = run([s_tour("BT-1", "Misty Ridge Walk"), s_tour("BT-2", "Misty Ridge Walk")],
            [c_tour("c1", "Misty Ridge Walk"), c_tour("c2", "Misty Ridge Walk")])
    b = run([s_tour("BT-2", "Misty Ridge Walk"), s_tour("BT-1", "Misty Ridge Walk")],
            [c_tour("c2", "Misty Ridge Walk"), c_tour("c1", "Misty Ridge Walk")])
    assert a["matched"] == b["matched"]


def test_export_output_lines():
    lines = ["noise", "TOUR_JSON=" + json.dumps(c_tour("c1", "Misty Ridge Walk")) + "\r",
             "TOUR_JSON=" + json.dumps(c_tour("c2", "Cloud Pass Trek")), "COUNT=2", "DONE"]
    assert [t["tour_id"] for t in cmd.parse_cis_text("\n".join(lines))["tours"]] == ["c1", "c2"]


def test_cut_or_unfinished_output_is_refused():
    line = "TOUR_JSON=" + json.dumps(c_tour("c1", "Misty Ridge Walk"))
    with pytest.raises(sr.InputError, match="output was cut"):
        cmd.parse_cis_text(line + "\nCOUNT=2\n")
    with pytest.raises(sr.InputError, match="did not finish"):
        cmd.parse_cis_text(line + "\n")


def test_bad_schema_missing_field_and_duplicates_are_refused():
    with pytest.raises(sr.InputError, match="schema"):
        cmd.parse_cis_text(json.dumps({"schema": "other", "tours": []}))
    with pytest.raises(sr.InputError, match="duplicate"):
        sr.prepare_cis(cis_doc([c_tour("c1", "A"), c_tour("c1", "B")]))
    with pytest.raises(sr.InputError, match="schema"):
        sr.prepare_sheets([])
    with pytest.raises(sr.InputError, match="no title"):
        sr.prepare_sheets({"schema": sr.SHEETS_SCHEMA, "tours": [{"key": "K", "country": "Bhutan"}]})
    with pytest.raises(sr.InputError, match="duplicate key"):
        sr.prepare_sheets(sheets_doc([s_tour("K", "A"), s_tour("K", "B")]))


def test_markdown_csv_and_the_command(tmp_path, capsys):
    (tmp_path / "s.json").write_text(json.dumps(sheets_doc([
        s_tour("BT-1", "Misty Ridge Walk", best_time_to_go=True), s_tour("BT-2", "Cloud Pass Trek")])))
    (tmp_path / "c.json").write_text(json.dumps(cis_doc([
        c_tour("c1", "Misty Ridge Walk"), c_tour("c9", "Lantern Valley Drive")])))
    args = ["--sheets", str(tmp_path / "s.json"), "--cis", str(tmp_path / "c.json")]
    assert cmd.main([*args, "--out-json", str(tmp_path / "r.json"), "--out-md", str(tmp_path / "r.md"),
                     "--out-csv", str(tmp_path / "r.csv")]) == 0
    md = (tmp_path / "r.md").read_text()
    assert "| Bhutan | 2 | 2 | 0 | 0 | 0 | 1 | 0 | 0 | 1 | 1 | 1 | 0 | 0 | 0 |" in md
    assert "best_time_to_go (sheet only) 1" in md
    rows = list(csv.DictReader(io.StringIO((tmp_path / "r.csv").read_text())))
    assert sorted(r["status"] for r in rows) == ["cis_only", "matched", "sheet_only"]
    assert json.loads((tmp_path / "r.json").read_text())["schema"] == "aa1415.reconcile.v1"
    (tmp_path / "s.json").write_text(json.dumps({"schema": "x"}))
    assert cmd.main(args) == 2
    assert "schema" in capsys.readouterr().err


# ── day counts ─────────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("text,days", [
    ("5 Days / 4 Nights", 5), ("4 nights", 5), ("Half-day", 1), ("3 hours", 1), ("7", 7), ("flexible", None), (None, None),
])
def test_days_from_duration(text, days):
    assert sr.days_from_duration(text) == days


@pytest.mark.parametrize("text,days", [
    ("Day 1: Arrive.\nDay 2: Walk.", 2), ("Days 5-6: The lake.", 2), ("DAY 01 | Arrive\nDay Two - Walk", 2),
    ("Day 1: a\nDay 1: b", 1), ("We walk for two days.", 0), (None, 0),
])
def test_itinerary_day_count(text, days):
    assert sr.itinerary_day_count(text) == days


# ── the admin report ───────────────────────────────────────────────────────────────────────────────────────────────

def _report(sheet_tours, cis_tours):
    return sr.report(run(sheet_tours, cis_tours))


def test_report_counts_add_up_and_leave_out_countries_without_a_sheet():
    rep = _report(
        [s_tour("BT-1", "Misty Ridge Walk"), s_tour("BT-2", "Cloud Pass Trek"), s_tour("BT-3", "Amber Lake Ride"),
         s_tour("BT-4", "Jade Gorge Hike", removal=True)],
        [c_tour("c1", "Misty Ridge Walk"), c_tour("c2", "Cloud Pass Trek", state="trashed"),
         c_tour("c4", "Jade Gorge Hike"), c_tour("c5", "Lantern Valley Drive"),
         c_tour("c6", "Lotus Plain Tour", country="Nepal"), c_tour("c7", "Old Tour", lifecycle_stage="retired")])
    (bt,) = rep["per_country"]
    assert (bt["country"], bt["in_sheets"], bt["matched"], bt["off_sale"], bt["missing"]) == ("Bhutan", 4, 2, 1, 1)
    assert bt["matched"] + bt["off_sale"] + bt["missing"] == bt["in_sheets"]
    assert (bt["in_cis"], bt["cis_only"], bt["removal_active"]) == (3, 1, 1)
    assert rep["totals"]["in_sheets"] == 4 and "country" not in rep["totals"]
    assert rep["countries_without_sheet"] == [{"country": "Nepal", "cis_active": 1}]
    by_status = {}
    for r in rep["rows"]:
        by_status.setdefault(r["status"], []).append(r["id"])
    assert by_status == {"matched": ["BT-4", "BT-1"], "missing": ["BT-3"], "off_sale": ["BT-2"], "cis_only": ["c5"]}
    assert rep["rows"][0]["reason"] == "removal_still_active", "what needs an action comes first"


def test_every_row_has_its_reason():
    rep = _report(
        [s_tour("BT-1", "Misty Ridge Walk"),
         s_tour("BT-2", "Cloud Pass Trek", inclusions=True),
         s_tour("BT-3", "Amber Lake Ride Along The Shore", days=4),
         s_tour("BT-4", "Jade Gorge Hike", removal=True),
         s_tour("BT-5", "Silver Bay Loop", removal=True),
         s_tour("BT-6", "Retired Tour Alpha"),
         s_tour("BT-7", "Trashed Tour Beta"),
         s_tour("BT-8", "Harbour Day", days=1, itin=0),
         s_tour("BT-9", "Misty Ridge Walk"),
         s_tour("BT-10", "Quillon Spire Ascent", days=12, itin=12),
         s_tour("NP-1", "Orrin Pass Ride", country="Nepal")],
        [c_tour("c1", "Misty Ridge Walk"), c_tour("c2", "Cloud Pass Trek"), c_tour("c3", "Amber Lake Ride", days=4),
         c_tour("c4", "Jade Gorge Hike"), c_tour("c5", "Silver Bay Loop", lifecycle_stage="phasing_out"),
         c_tour("c6", "Retired Tour Alpha", lifecycle_stage="retired"), c_tour("c7", "Trashed Tour Beta", state="trashed"),
         c_tour("c8", "Lantern Valley Drive", days=2)])
    assert {r["id"]: r["reason"] for r in rep["rows"]} == {
        "BT-1": "match", "BT-2": "fields_differ", "BT-3": "low_confidence", "BT-4": "removal_still_active",
        "BT-5": "removal_phasing_out", "BT-6": "cis_retired", "BT-7": "cis_trashed", "BT-8": "no_itinerary",
        "BT-9": "closest_taken", "BT-10": "no_similar_tour", "NP-1": "no_tour_in_country", "c8": "no_sheet_row"}
    rows = {r["id"]: r for r in rep["rows"]}
    assert rows["BT-2"]["diffs"] == [{"field": "inclusions", "kind": "sheet_only", "sheet": None, "cis": None}]
    assert rows["BT-9"]["cis_tour_id"] == "c1" and rows["BT-9"]["score"] == 1.0
    assert rows["BT-8"]["cis_tour_id"] is None, "the closest tour explains nothing when the sheet has no itinerary"


def test_a_similar_tour_matched_to_another_row_is_not_called_a_duplicate():
    """Only a sure pair (the high score) reads as a duplicate row; between the two limits it may be a different tour."""
    sheet = [s_tour("BT-1", "Amber Lake Day Tour By Private Helicopter", days=1, itin=1),
             s_tour("BT-2", "Cedar Lake Day Tour By Private Helicopter", days=1, itin=1),
             s_tour("BT-3", "Amber Lake Day Tour By Private Helicopter", days=1, itin=1)]
    cis = [c_tour("c1", "Amber Lake Day Tour By Private Helicopter", days=1, itin=1)]
    rows = {r["id"]: r for r in _report(sheet, cis)["rows"]}
    assert 0.85 < rows["BT-2"]["score"] < 0.95, rows["BT-2"]["score"]
    assert {k: (r["status"], r["reason"], r["cis_tour_id"]) for k, r in rows.items()} == {
        "BT-1": ("matched", "match", "c1"), "BT-2": ("missing", "similar_taken", "c1"),
        "BT-3": ("missing", "closest_taken", "c1")}


@pytest.mark.parametrize("score,reason", [
    (0.7499, "no_similar_tour"), (0.75, "similar_taken"), (0.8856, "similar_taken"), (0.9499, "similar_taken"),
    (0.95, "closest_taken"), (1.0, "closest_taken")])
def test_missing_reason_follows_the_two_limits(score, reason):
    row = {"has_itinerary": True, "closest": {"matched": True, "score": score}}
    assert sr._missing_reason(row, 0.75, 0.95) == reason


def test_report_rows_never_carry_the_file_id():
    rep = _report([s_tour("BT-1", "Misty Ridge Walk"), s_tour("BT-2", "Cloud Pass Trek")], [c_tour("c1", "Misty Ridge Walk")])
    assert "f1" not in json.dumps(rep)
    assert {(r["file"], r["tab"], r["row"]) for r in rep["rows"]} == {("INVENTED/SHEET", "Tour Data", 2)}
