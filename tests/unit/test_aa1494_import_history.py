"""AA-1494 — the lines an import keeps, the CSV made of them, who may undo, and when. Invented tours only; the queries run
on Postgres in tests/integration/test_aa1494_import_history_pg.py."""
from __future__ import annotations

import csv
import io
from datetime import datetime, timedelta, timezone

import pytest

from api.core import staff_authz as sa
from services.ingestion import import_report as ir, import_undo as iu, jev_gates, policy, row_checks
from services.ingestion.row_checks import Finding
from services.ingestion.upload_preview import Placement

UNDO = ("POST", "/admin/upload-history/{batch_id}/undo")
DELETE_TOUR = ("DELETE", "/admin/raw-tours/{tour_id}")


def _rows(text):
    return list(csv.DictReader(io.StringIO(text.lstrip("\ufeff"))))


def _line(result=ir.NEW, **over):
    return {"src_name": "Orrin Loop", "sku": "LA-LPQ-26001", "source_tab": "Laos", "source_row_from": 2, "result": result,
            "reasons": [], "tour_id": "t1" if result == ir.NEW else None, **over}


def test_the_undo_needs_the_right_to_delete_a_tour():
    from tests.unit.test_aa1035_role_matrix import current_matrix

    matrix = current_matrix()
    may_undo = {role for role, routes in matrix.items() if " ".join(UNDO) in routes}
    may_delete = {role for role, routes in matrix.items() if " ".join(DELETE_TOUR) in routes}
    assert sa.POLICY[UNDO] == sa.POLICY[DELETE_TOUR]
    assert may_undo == may_delete and "admin" in may_undo and "viewer" not in may_undo and may_undo < set(matrix)


def test_a_line_per_row_with_the_sheets_sku_and_every_reason():
    rows = [{"src_name": "A", "sku": None, "tour_id": "t1", "source_tab": "Laos", "source_row_from": 2, "price_raw": "410",
             "provider": "Kavora Trails Co"},
            {"src_name": "B", "sku": "S2"}, {"src_name": "C", "sku": "S3"}, {"src_name": "D", "sku": "S4"}]
    placed = [Placement("ready", findings=[Finding("contact", False, ("inclusions",), "x")]),
              Placement("review", {"reason": "duplicate_tour"}),
              Placement("blocked", {"reason": "needs_itinerary"}, findings=[Finding("needs_itinerary", True, (), "x")]),
              Placement("ready")]
    lines = ir.lines(rows, ["S1", "S2", "S3", "S4"], placed, [rows[3]], [0])
    assert [(x["sku"], x["result"], x["reasons"], x["tour_id"]) for x in lines] == [
        ("S1", "new", ["sku_shared", "contact"], "t1"), ("S2", "review", ["duplicate_tour"], None),
        ("S3", "skipped", ["needs_itinerary"], None), ("S4", "skipped", ["insert_failed"], None)]
    assert ir.counts(lines) == {"new": 1, "review": 1, "skipped": 2}
    assert "410" not in str(lines) and "Kavora" not in str(lines)


def test_every_reason_code_has_words():
    codes = {*row_checks.CHECKS, *jev_gates.DROP_MESSAGES, row_checks.EMPTY_ITINERARY, row_checks.NEEDS_ITINERARY,
             "missing_name", "duplicate_tour", "duplicate_of_existing", "same_itinerary", "similar_itinerary",
             "duplicate_in_file", "match_list", ir.INSERT_FAILED, ir.SKU_SHARED}
    assert codes == set(ir.REASON_LABELS)


@pytest.mark.parametrize("lead", ["=", "+", "-", "@", "\t"])
def test_a_text_cell_is_never_a_formula(lead):
    out = _rows(ir.to_csv([_line(src_name=f"{lead}1+1", sku=f"{lead}2", source_tab=f"{lead}3")], decided={}, removed=[]))[0]
    assert all(out[c].startswith("'" + lead) for c in ("Name", "SKU", "Tab"))


def test_the_report_follows_decisions_and_the_undo():
    lines = [_line(), _line(ir.REVIEW, source_row_from=3), _line(ir.REVIEW, source_row_from=4),
             _line(ir.REVIEW, source_row_from=5), _line(ir.SKIPPED)]
    out = _rows(ir.to_csv(lines, decided={("Laos", 3): "t9"}, removed=["t1"], dropped=[["Laos", 4]]))
    assert [x["Tour ID"] for x in out] == ["t1", "t9", "", "", ""]
    # row 5: a person bypassed or merged it before the undo
    assert [x["Reason"] for x in out] == [ir.UNDONE, "", ir.WAITING_DROPPED, "", ""]


@pytest.mark.parametrize("days,age,status,details,state", [
    (30, 29, "ingesting", {"rows": [1]}, "open"),
    (30, 31, "ingesting", {"rows": [1]}, "expired"),
    (0, 0, "ingesting", {"rows": [1]}, "off"),
    (30, 0, "ingesting", {}, "not_recorded"),
    (30, 0, "ingest_failed", {}, "unfinished"),
    (30, 0, "ingesting", {"rows": [1], "undo": {"at": "x"}}, "undone"),
])
def test_when_an_import_can_be_undone(monkeypatch, days, age, status, details, state):
    monkeypatch.setattr(policy, "undo_days", lambda: days)
    parsed = datetime.now(timezone.utc) - timedelta(days=age)
    assert iu.state_of(status, details, parsed) == state
    assert state == iu.OPEN or iu.UndoRefused(state).message


def test_a_changed_sku_is_an_edit_a_refused_one_is_not():
    tour, line = {**{r: False for r in iu.REASONS}, "sku": None}, _line()
    assert iu.reason_of(tour, _line(reasons=[ir.SKU_SHARED])) is None          # saved without it: another tour has it
    assert iu.reason_of(tour, _line(sku=" ")) is None                          # the sheet had none
    assert iu.reason_of(tour, line) == "edited"                                # a person took it away
    assert iu.reason_of({**tour, "sku": "LA-LPQ-26001"}, _line(sku=" la-lpq-26001 ")) is None
    assert iu.reason_of({**tour, "sku": "LA-LPQ-26002"}, line) == "edited"
    assert iu.reason_of({**tour, "sku": "LA-LPQ-26002"}, _line(sku=None)) == "edited"
    assert iu.reason_of(tour, None) == "edited"                                # in doubt it stays
    assert iu.reason_of({**tour, "published": True, "edited": True}, line) == "published"


def test_a_tour_finds_its_own_line_when_two_tabs_differ_by_a_space():
    first, second = _line(tour_id="t1", sku="S1"), _line(ir.SKIPPED, source_tab="Laos ", sku="S2", tour_id=None)
    held = _line(ir.REVIEW, source_row_from=9, tour_id=None)
    line_of = iu.lines_by_tour([first, second, held])
    tour = {"source_tab": "Laos", "source_row_from": 2}
    assert line_of({**tour, "tour_id": "t1"}) is first
    assert line_of({**tour, "tour_id": "t2"}) is None                          # which of the two is not known
    assert line_of({**tour, "tour_id": "t3", "source_row_from": 9}) is held
