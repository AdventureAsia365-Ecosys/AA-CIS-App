"""AA-921 S302 (root ADR 0020 Note S302) — the writing-memory R1 record: `run_kind r1` is a calibrate-only run of one
pinned judge; it passes when the judge counts on the bar in force (three settings), else fails; an R1 fail is never a
regression. In-memory store, fake writer and judge (no DB, no model). Invented text only (public repo)."""
from __future__ import annotations

import asyncio

import pytest

from services.writing_memory import config as cfg
from services.writing_memory import eval_checks as ec
from services.writing_memory import mining, r1_gate, r2
from shared import settings
from tests.unit.test_aa919_r2_runner import FakeStore, _rows, golden, make_judge, run

PIN = {"judge_model": "gpt-zz", "judge_connection": "zz-direct"}


def r1_conf(**kw) -> r2.R2Config:
    return r2.R2Config(**{"writer": "a1", "run_kind": "r1", "calibrate_only": True, **PIN, **kw})


def _bar(monkeypatch, **over):
    """Serve other values for the calibration-bar settings (what an administrator's approved value does)."""
    keys = {"min_kappa": cfg.JUDGE_MIN_KAPPA_SETTING, "min_pairs": cfg.JUDGE_MIN_KAPPA_PAIRS_SETTING,
            "min_per_label": cfg.JUDGE_MIN_KAPPA_PER_LABEL_SETTING}
    values = {keys[k]: v for k, v in over.items()}
    real = settings.get
    monkeypatch.setattr(settings, "get", lambda key, tenant_id=None: values.get(key, real(key, tenant_id)))


# ── the verdict ────────────────────────────────────────────────────────────────────────────────────────────────────

def test_r1_passes_when_the_pinned_judge_counts_and_calls_no_writer():
    store = FakeStore(golden())
    out, writer, judge = run(store, r1_conf())
    assert (out.verdict, out.stop_reason, out.stopped_phase) == ("pass", "completed", "calibrate")
    assert out.judge_counts and out.judge_kappa == 1.0
    assert writer.calls == [] and not _rows(store, arm="candidate") and {c[0] for c in judge.calls} == {"control"}
    row = store.runs[out.run_id]
    assert row["run_kind"] == "r1" and row["release_id"] is None and row["verdict"] == "pass"
    assert row["judge_counts"] is True and row["regression_detected"] is False
    rec = row["details"]["r1"]
    assert rec["verdict"] == "pass" and rec["reason"] is None and rec["pairs"] == 14
    assert rec["labels"] == {"pass": 11, "fail": 3} and rec["scope"] == "writer"
    assert rec["judge"] == {"model_key": "gpt-zz", "connection": "zz-direct"}
    assert rec["bar"] == row["details"]["calibration_bar"] == {"min_kappa": 0.6, "min_pairs": 10, "min_per_label": 3}


def test_r1_fails_on_a_judge_that_disagrees_with_the_labels_and_it_is_no_regression():
    items = golden()
    wrong = [i["item_id"] for i in items if i["split"] == "tune"][:5]
    store = FakeStore(items)
    out, writer, _ = run(store, r1_conf(), judge=make_judge(wrong_on=wrong))
    assert out.judge_kappa is not None and out.judge_kappa < 0.6 and not out.judge_counts
    assert (out.verdict, out.stop_reason, out.stopped_phase) == ("fail", "completed", "calibrate")
    row = store.runs[out.run_id]
    assert row["verdict"] == "fail" and row["regression_detected"] is False and writer.calls == []
    assert row["details"]["r1"]["reason"] == "kappa_below"


def test_an_r2_calibrate_only_run_stays_informative():
    store = FakeStore(golden())
    out, _, _ = run(store, r2.R2Config(writer="a1", calibrate_only=True, **PIN))
    assert out.judge_counts and out.verdict == "informative"
    assert "r1" not in store.runs[out.run_id]["details"]


def test_a_stricter_bar_from_the_settings_decides_the_verdict(monkeypatch):
    """One judge, kappa ~0.86 (one wrong item of 14): it counts on the default bar and fails a 0.9 bar."""
    items = golden()
    wrong = [i["item_id"] for i in items if i["split"] == "tune"][:1]
    store = FakeStore(items)
    out, _, _ = run(store, r1_conf(), judge=make_judge(wrong_on=wrong))
    assert out.verdict == "pass" and 0.6 <= out.judge_kappa < 0.9
    _bar(monkeypatch, min_kappa=0.9)
    store2 = FakeStore(items)
    out2, _, _ = run(store2, r1_conf(), judge=make_judge(wrong_on=wrong))
    assert out2.verdict == "fail" and out2.judge_kappa == out.judge_kappa
    d = store2.runs[out2.run_id]["details"]
    assert d["calibration_bar"]["min_kappa"] == 0.9 and d["r1"]["reason"] == "kappa_below"


def test_a_bar_the_golden_set_cannot_meet_refuses_at_zero_dollars(monkeypatch):
    _bar(monkeypatch, min_pairs=20)
    store = FakeStore(golden())
    with pytest.raises(r2.R2Refused, match=r"calibration cannot be measured .*>= 20 with >= 3"):
        run(store, r1_conf())
    assert store.runs == {}
    _bar(monkeypatch, min_per_label=4)                  # 3 fail labels < 4
    with pytest.raises(r2.R2Refused, match="calibration cannot be measured"):
        run(FakeStore(golden()), r1_conf())


def test_a_budget_stop_is_invalid_not_a_fail():
    store = FakeStore(golden())
    out, _, _ = run(store, r1_conf(cap_usd=cfg.JUDGE_CALL_ESTIMATE_USD / 2))
    assert (out.verdict, out.stop_reason) == ("invalid", "budget_cap")
    assert store.runs[out.run_id]["details"]["r1"]["reason"] == "stopped"


def test_counts_problem_names_why_the_judge_does_not_count():
    bar = {"min_kappa": 0.6, "min_pairs": 10, "min_per_label": 3}
    assert ec.counts_problem(0.9, 9, {"pass": 6, "fail": 3}, bar) == "too_few_pairs"
    assert ec.counts_problem(0.9, 12, {"pass": 10, "fail": 2}, bar) == "too_few_labels"
    assert ec.counts_problem(0.5, 12, {"pass": 9, "fail": 3}, bar) == "kappa_below"
    assert ec.counts_problem(None, 12, {"pass": 9, "fail": 3}, bar) == "kappa_below"
    assert ec.counts_problem(0.7, 12, {"pass": 9, "fail": 3}, bar) is None
    assert ec.judge_counts(0.7, 12, {"pass": 9, "fail": 3}, bar)


# ── what an r1 run may be ──────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("kw", [
    {"calibrate_only": False},
    {"release_id": "00000000-0000-4000-8000-0000000000aa"},
    {"judge_model": None, "judge_connection": None},
    {"judge_connection": None},
    {"log_stage": "adhoc_aa900"},
    {"eval_split": "cal"},
    {"sample_ids": ["s-100"]},
    {"seed_fault": "qa_trace"},
])
def test_r1_refusals(kw):
    with pytest.raises(r2.R2Refused):
        r1_conf(**kw).validate()


def test_the_cli_and_the_job_payload_carry_an_r1_run():
    conf, a = r2._parse(["--writer", "t9_blog", "--calibrate-only", "--run-kind", "r1", "--judge-model",
                         "gpt-zz", "--judge-connection", "zz-direct", "--cap-usd", "0.5", "--requested-by", "s302-zz"])
    conf.validate()
    assert (conf.run_kind, conf.calibrate_only, conf.cap_usd, conf.triggered_by) == ("r1", True, 0.5, "cli:s302-zz")
    back = r2.config_from_payload(r2.payload_of(conf))
    assert back == conf and not a.enqueue


def test_the_dry_run_of_an_r1_run_refuses_nothing_and_shows_the_bar(monkeypatch):
    store = FakeStore(golden(), cost_samples=[0.134] * 10)

    async def family(writer, judge_model=None):
        return []
    monkeypatch.setattr(r2, "PgStore", lambda pool, **k: store)
    monkeypatch.setattr(r2, "check_judge_family", family)
    est = asyncio.run(r2.estimate(object(), r1_conf(cap_usd=0.5)))
    assert est["would_refuse"] == [] and est["run_kind"] == "r1" and est["calibrated_possible"]
    assert est["calibration_bar"] == {"min_kappa": 0.6, "min_pairs": 10, "min_per_label": 3}
    assert est["estimated_usd_max"] < 0.5


# ── the gate reads it ──────────────────────────────────────────────────────────────────────────────────────────────

def test_a_passing_r1_record_unfreezes_its_writer_only(monkeypatch):
    monkeypatch.delenv(r1_gate.R1_GATE_ENV, raising=False)
    recs = {"a1": {"run_id": "r", "finished_at": None}}
    assert r1_gate.problem("a1", recs) is None
    code, why = r1_gate.problem("t9_blog", recs)
    assert code == "r1_missing" and "writing-memory judge is calibrated" in why
    assert r1_gate.summary(recs)["frozen"] == ["t2", "t9_blog", "t9_social"]
    assert mining.decide_run("manual", new_pass=0, runs_this_month=0, auto_runs_this_month=0, open_waves=0,
                             r1_writers=0).startswith("mining is frozen until the writing-memory judge")


# ── the Releases tab shows the run's own bar (never a number in the copy) ──────────────────────────────────────────

def test_run_summary_passes_the_recorded_bar_through():
    from services.writing_memory import releases as rel

    bar = {"min_kappa": 0.7, "min_pairs": 20, "min_per_label": 4}
    out = rel.run_summary({"kappa_pairs": 20, "kappa_labels": {"pass": 12, "fail": 8}, "calibration_bar": bar})
    assert out["calibration_bar"] == bar


def test_run_summary_gives_the_settings_floors_to_a_run_without_a_recorded_bar():
    from services.writing_memory import releases as rel

    floor = cfg.kappa_bar_floor()
    assert floor == {"min_kappa": 0.6, "min_pairs": 10, "min_per_label": 3}       # = the old constants
    out = rel.run_summary({"kappa_pairs": 11, "kappa_labels": {"pass": 7, "fail": 4}})
    assert out["calibration_bar"] == floor
    # a malformed bar falls back the same way; a run with no judge numbers gets no bar
    bad = {"min_kappa": "0.7", "min_pairs": 20, "min_per_label": 4}
    assert rel.run_summary({"kappa_pairs": 11, "calibration_bar": bad})["calibration_bar"] == floor
    assert rel.run_summary({"kappa_pairs": 11, "calibration_bar": {**bad, "min_kappa": 0.7, "x": 1}}
                           )["calibration_bar"] == floor
    assert "calibration_bar" not in rel.run_summary({"inputs": 25, "byte_diffs": 0})
