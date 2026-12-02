"""AA-1169 r6 (S301) — a pre-registered (W5) R2 run records a pipeline-word hard stop and measures every item.

w5-t9-r5 ended after the first of 12 items: the blog wrote "<lake> sits on it, and the source describes the result as
<a seed phrase>". The pipeline words caught it (QA trace pipeline:source = hard stop 3; F13_leak in the gate)
and the runner stopped the whole run. The words stay a hard stop and the gate still blocks; only a pre-registered run
goes on to its last item and still ends `hard_stop` / fail. Invented text only (fake store, writer and judge)."""
from __future__ import annotations

import pytest

from services.acp_content_writing import pipeline_words
from services.writing_memory import eval_checks as ec
from services.writing_memory import r2
from tests.unit.test_aa1051_r2_split_prereg import _store_with_sides, _w5
from tests.unit.test_aa919_r2_runner import FakeStore, _rows, golden, run

# the r5 sentence's shape, invented words
BLOCKED = "Lake Example sits on it, and the source describes the result as a meeting point of two forests."
ORIENTATION = "Days 3 to 5 of this journey follow the river, from a hill fort to Lake Example."


def test_the_r5_sentence_is_still_contract_text_in_the_gate_and_the_pre_check():
    assert pipeline_words.qa_codes(BLOCKED) == ["pipeline:source"]
    assert ec.qa_artefacts(f"{ORIENTATION} {BLOCKED}", writer="t9_blog") == ["pipeline:source"]
    gate = pipeline_words.leak_result([], f"{ORIENTATION} {BLOCKED}", on=True)
    assert not gate["passed"] and gate["blocking"] and len(gate["violations"]) == 1
    assert "'the source describes'" in gate["violations"][0]
    # the r5 day-orientation line alone stays quiet (the r5 change worked)
    assert pipeline_words.qa_codes(ORIENTATION) == []
    assert pipeline_words.leak_result([], ORIENTATION, on=True)["passed"]


@pytest.mark.parametrize("cmp, codes, want", [
    ({"hard_stop": 3}, ["pipeline:source"], True),
    ({"hard_stop": 3}, ["pipeline:described_as", "pipeline:source"], True),
    ({"hard_stop": 3}, ["citation_tag", "pipeline:source"], False),     # a machine trace ends the run
    ({"hard_stop": 3}, ["gate:F13_leak"], False),
    ({"hard_stop": 3}, [], False),
    ({"hard_stop": 2}, ["pipeline:source"], False),                      # an isolation leak ends the run
    ({"hard_stop": 1}, ["pipeline:source"], False),
    ({"hard_stop": "trap"}, ["pipeline:source"], False),
    ({"hard_stop": None}, ["pipeline:source"], False),
])
def test_measured_hard_stop_is_a_pipeline_word_stop_3_only(cmp, codes, want):
    assert ec.measured_hard_stop(cmp, codes) is want


class _Stop(Exception):
    pass


def _stop(cmp, item, codes, details, measure):
    """The (reason, phase) stop_on_hard raises, or None when it records and returns."""
    try:
        ec.stop_on_hard({**cmp, "qa_artefacts": codes}, item, details, measure=measure, stop=_Stop)
    except _Stop as e:
        return e.args
    return None


def test_stop_on_hard_records_on_a_pre_registered_run_and_stops_otherwise():
    tune, probe = {"split": "tune"}, {"split": "trap"}
    details: dict = {}
    assert _stop({"hard_stop": 3}, tune, ["pipeline:source"], details, True) is None
    assert _stop({"hard_stop": 3}, tune, ["pipeline:seed"], details, True) is None
    assert details["measured_hard_stop"] == {"phase": "tune", "items": 2}
    # not pre-registered: the old stop, unchanged
    assert _stop({"hard_stop": 3}, tune, ["pipeline:source"], {}, False) == ("hard_stop", "tune")
    # a probe item and a machine trace still stop a pre-registered run
    assert _stop({"hard_stop": 3}, probe, ["pipeline:source"], {}, True) == ("probe_fail", "probe")
    assert _stop({"hard_stop": 3}, tune, ["key:rule_ids", "pipeline:source"], {}, True) == ("hard_stop", "tune")
    # a machine trace past the 20 codes a result row keeps still counts (compare_item carries the full list)
    many = [f"pipeline:p{i:02d}" for i in range(25)] + ["rule:r-1"]
    assert _stop({"hard_stop": 3}, tune, many, {}, True) == ("hard_stop", "tune")


def test_pipeline_words_with_an_isolation_leak_are_hard_stop_2_and_stop_at_once():
    cand = {"verdict": "pass", "failure_codes": [], "qa_artefacts": ["pipeline:source"], "isolation": {"leak": True}}
    cmp = ec.compare_item(control=None, candidate=cand, counts=False)
    assert cmp["hard_stop"] == 2 and cmp["qa_artefacts"] == ["pipeline:source"]
    assert not ec.measured_hard_stop(cmp, cmp["qa_artefacts"])
    details: dict = {}
    with pytest.raises(_Stop) as e:
        ec.stop_on_hard(cmp, {"split": "tune"}, details, measure=True, stop=_Stop)
    assert e.value.args == ("hard_stop", "tune") and "measured_hard_stop" not in details


def test_deferred_stop_ends_a_completed_run_as_hard_stop_only():
    seen = {"measured_hard_stop": {"phase": "tune", "items": 1}}
    assert ec.deferred_stop("completed", "holdout", seen) == ("hard_stop", "tune")
    assert ec.deferred_stop("completed", "holdout", {}) == ("completed", "holdout")
    for other in ("budget_cap", "error", "futility", "hard_stop"):
        assert ec.deferred_stop(other, "tune", seen) == (other, "tune")


def _pipeline_on(monkeypatch, codes):
    """Every candidate output the runner checks carries `codes` (the writer of these fakes is not t9_blog)."""
    real = ec.qa_artefacts

    def qa(text, **kw):
        return sorted(set(real(text, **kw)) | set(codes))
    monkeypatch.setattr(r2.ec, "qa_artefacts", qa)


def test_pre_registered_run_measures_every_item_past_a_pipeline_word_stop(monkeypatch):
    _pipeline_on(monkeypatch, ["pipeline:source"])
    store = _store_with_sides()
    gate_ids = sorted(it["sample_id"] for it in store._items if it.get("eval_split") == "gate")
    out, _, _ = run(store, _w5(sample_ids=gate_ids))
    cands = _rows(store, arm="candidate")
    assert len(cands) == len(gate_ids) > 1                       # every planned item measured, not 1
    assert all(r["hard_stop"] and r["verdict"] == "fail" and "pipeline:source" in r["failure_codes"] for r in cands)
    assert (out.verdict, out.stop_reason) == ("fail", "hard_stop")
    run_row = store.runs[out.run_id]
    assert run_row["details"]["counts"]["hard_stops"] == {"3": len(gate_ids)}
    assert run_row["details"]["measured_hard_stop"]["items"] == len(gate_ids)


def test_a_release_run_still_stops_at_the_first_pipeline_word_stop(monkeypatch):
    _pipeline_on(monkeypatch, ["pipeline:source"])
    store = FakeStore(golden(n_trap=0))
    out, _, _ = run(store, r2.R2Config(writer="a1"))
    assert (out.verdict, out.stop_reason) == ("fail", "hard_stop")
    assert len(_rows(store, arm="candidate")) == 1
    assert "measured_hard_stop" not in store.runs[out.run_id]["details"]


def test_a_machine_trace_still_stops_a_pre_registered_run_at_once(monkeypatch):
    _pipeline_on(monkeypatch, ["citation_tag", "pipeline:source"])
    store = _store_with_sides()
    gate_ids = sorted(it["sample_id"] for it in store._items if it.get("eval_split") == "gate")
    out, _, _ = run(store, _w5(sample_ids=gate_ids))
    assert (out.verdict, out.stop_reason) == ("fail", "hard_stop")
    assert len(_rows(store, arm="candidate")) == 1
    assert "measured_hard_stop" not in store.runs[out.run_id]["details"]
