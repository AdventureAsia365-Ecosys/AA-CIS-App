"""AA-1468 (D6 b) — a day-oracle code enforces only on the tech lead's labelled precision, read against the two
settings; agent pre-labels never count; the report reads the precision offline from saved files. No DB, $0."""
from __future__ import annotations

import json

import pytest

from scripts.aa925 import day_oracle_report as report
from services.quality import day_oracle, day_oracle_gate as gate, publish_gate_settings


@pytest.fixture(autouse=True)
def defaults(monkeypatch):
    monkeypatch.setattr(publish_gate_settings, "precision_floor", lambda: 0.7)
    monkeypatch.setattr(publish_gate_settings, "min_labels", lambda: 30)


@pytest.mark.parametrize("right,labelled,ok", [(21, 30, True), (20, 30, False), (25, 25, False), (40, 50, True)])
def test_the_verdict_needs_enough_labels_and_precision(right, labelled, ok):
    v = gate.verdict("DAY_OUTPUT_GAP", {"tl_right": right, "tl_labelled": labelled})
    assert v["may_enforce"] is ok and v["floor"] == 0.7 and v["min_labels"] == 30
    assert v["wilson_lower_95"] is not None and v["wilson_lower_95"] < v["precision"]


def test_agent_prelabels_are_listed_and_never_counted():
    labels = ([{"code": "DAY_OUTPUT_GAP", "correct": True, "by": "agent"}] * 40
              + [{"code": "DAY_OUTPUT_GAP", "correct": True, "by": "tech_lead"}] * 5
              + [{"code": "DAY_OUTPUT_GAP", "correct": None, "by": None}] * 3)
    c = gate.count_labels(labels)["DAY_OUTPUT_GAP"]
    assert c == {"tl_right": 5, "tl_labelled": 5, "agent_prelabels": 40}
    v = gate.verdict("DAY_OUTPUT_GAP", c)
    assert not v["may_enforce"] and v["agent_prelabels_note"] == "not counted for TL-10"


def test_a_code_set_to_enforce_without_a_record_stays_in_shadow(monkeypatch):
    monkeypatch.setitem(day_oracle.DAY_ORACLE_MODES, day_oracle.DAY_OUTPUT_GAP, "enforce")
    monkeypatch.setattr(gate, "records", lambda: {})
    assert day_oracle.enforced_codes() == frozenset()
    monkeypatch.setattr(gate, "records", lambda: {day_oracle.DAY_OUTPUT_GAP: {"tl_right": 27, "tl_labelled": 30}})
    assert day_oracle.enforced_codes() == {day_oracle.DAY_OUTPUT_GAP}


def test_every_enforced_code_cites_its_tech_lead_precision():
    """The CI guard: a PR that flips a code to enforce carries its passing record (compiled default settings)."""
    floor, n = publish_gate_settings.SEED[publish_gate_settings.PRECISION_FLOOR][0], \
        publish_gate_settings.SEED[publish_gate_settings.MIN_LABELS][0]
    recs = gate.records()
    for code, mode in day_oracle.DAY_ORACLE_MODES.items():
        if mode == "enforce":
            v = gate.verdict(code, recs.get(code, {}), floor=floor, min_labels=n)
            assert v["may_enforce"] and v["evidence"], f"{code} enforces without a passing tech-lead record: {v}"


def test_the_record_file_is_counts_only():
    data = json.loads(gate.RECORD_PATH.read_text(encoding="utf-8"))
    assert set(data) == {"_doc", "codes"}
    for code, rec in data["codes"].items():
        assert code in day_oracle.DAY_ORACLE_MODES
        assert set(rec) <= {"tl_right", "tl_labelled", "agent_prelabels", "labelled_on", "evidence"}


SAVED = {"modes": {"DAY_OUTPUT_GAP": "shadow", "DAY_OUTPUT_EXTRA": "shadow", "DAY_SUBDAY_SPLIT": "shadow"},
         "sets": [{"set": "A_published", "rows": 200, "counts": {"DAY_OUTPUT_GAP": 10, "DAY_OUTPUT_EXTRA": 4},
                   "samples": {"DAY_OUTPUT_GAP": [{"tour_id": "t-1", "gc_id": "g-1", "detail": "gap 3"}]}},
                  {"set": "B_latest_unpublished", "rows": 50, "counts": {"DAY_OUTPUT_EXTRA": 1}, "samples": {}}]}


def test_the_report_writes_a_label_template_and_reads_the_precision():
    tpl = report.labels_template(SAVED)
    assert tpl == [{"set": "A_published", "code": "DAY_OUTPUT_GAP", "tour_id": "t-1", "gc_id": "g-1",
                    "detail": "gap 3", "correct": None, "by": None}]
    labels = [{"code": "DAY_OUTPUT_GAP", "correct": True, "by": "tech_lead"}] * 24 + \
        [{"code": "DAY_OUTPUT_GAP", "correct": False, "by": "tech_lead"}] * 6
    out = report.precision_read(SAVED, labels, wave_size=50)
    gap = next(c for c in out["codes"] if c["code"] == "DAY_OUTPUT_GAP")
    assert gap["may_enforce"] and gap["precision"] == 0.8 and gap["hit_rate"] == 0.05
    assert gap["expected_rewrites_per_wave"] == 2.5
    assert out["never_fired"] == ["DAY_SUBDAY_SPLIT"]
