"""The R2 runner's judge calibration (r2.py, re-exported there): which items calibrate the judge, which of them count,
whether the bar can be met at all ($0), and (AA-921 S302, root ADR 0020 Note S302) the writing-memory R1 record.

The bar is the one in force (`ec.kappa_bar`, AA-921 S302: the settings cis.writing_memory.judge_min_kappa /
judge_min_kappa_pairs / judge_min_kappa_per_label, CIS 518; their floors are the old constants 0.6 / 10 / 3).

`--run-kind r1` is a `--calibrate-only` run of ONE pinned judge (`--judge-model` AND `--judge-connection`: no route, no
fallback) on every labelled golden item of the writer (writer-wide scope), with no release, no seeded fault, no side,
fixed sample or claim instrument, logged under `writing_memory_eval`. It calls no writer, stops after the kappa block
like any calibrate-only run and finishes `pass` when the judge counts (`ec.judge_counts` on the bar in force: the
settings cis.writing_memory.judge_min_kappa / judge_min_kappa_pairs / judge_min_kappa_per_label, CIS 518), else
`fail` (`details.r1.reason`: too_few_pairs | too_few_labels | kappa_below); a budget stop or an error stays `invalid`
(r2._finish), and an R1 fail is never a regression (a judge failed, not a text).

`r1_gate` reads the newest passing r1 row per writer: it lifts the writing-memory freeze (mining, the
preference-summary drafter, the first activation of a release with content) for that writer only. It is not the
claim-instrument bar that lets a gate hold live content (ADR 0020 D7, services/ground_truth/r1.py). Pure ($0).
"""
from __future__ import annotations

from typing import Any, Optional

from services.writing_memory import config as cfg
from services.writing_memory import eval_checks as ec

KIND = "r1"
CALIBRATE_KINDS = ("r2", KIND)          # the run kinds a calibrate-only run may be


def calibration_items(items: list[dict], instrument: Optional[str] = None) -> list[dict]:
    """The items whose FROZEN output calibrates the judge: labelled pass / fail, not a trap, not human-edited
    (post_edit), with a frozen output. None for a claim instrument (S283: its calibration is its AA-1048 record)."""
    if instrument:
        return []
    return [it for it in items if not it.get("trap") and not it.get("post_edit")
            and it.get("label_verdict") in ("pass", "fail") and it.get("control_output") is not None]


def calibration_split(calib: list[dict], planned: list[dict], eval_split: Optional[str]
                      ) -> tuple[list[dict], set[str]]:
    """AA-1051: (the items judged against their label, the ids whose pairs decide `judge_counts`). Without a side:
    every calibration item, all counting (unchanged). With one: the CAL items count; the labelled planned items of the
    asked side are judged too (for release 0 their control is the same call) and only reported (kappa per side)."""
    if not eval_split:
        return calib, {it["item_id"] for it in calib}
    counting = [it for it in calib if it.get("eval_split") == "cal"]
    planned_ids = {it["item_id"] for it in planned}
    extra = [it for it in calib if it["item_id"] in planned_ids and it.get("eval_split") != "cal"]
    return counting + extra, {it["item_id"] for it in counting}


def calibration_ready(calib: list[dict], frozen_src: dict, instrument: Optional[str] = None,
                      bar: Optional[dict] = None) -> dict:
    """Whether calibration can be measured at all ($0): the labelled frozen items with a baseline row, by label. A claim
    instrument (AA-1051 S283) brings its AA-1048 record instead: no kappa block, never judge_counts (advisory)."""
    ready = [it for it in calib if it["item_id"] in frozen_src]
    labels = {v: sum(1 for it in ready if it["label_verdict"] == v) for v in ("pass", "fail")}
    bar = ec.kappa_bar(bar)
    ok = len(ready) >= bar["min_pairs"] and min(labels.values()) >= bar["min_per_label"]
    return {"pairs": len(ready), "labels": labels, "possible": ok or bool(instrument), "instrument": instrument}


def kind_problem(conf: Any) -> Optional[str]:
    """Why `conf` (an r2.R2Config) is not a valid calibrate-only / r1 run, None when it is."""
    if conf.calibrate_only and (conf.seed_fault or conf.run_kind not in CALIBRATE_KINDS):
        return "calibrate_only is an r2 or r1 run without a seeded fault (it writes nothing)"
    if conf.run_kind != KIND:
        return None
    if not conf.calibrate_only:
        return "an r1 run is a calibrate-only run (judge cost only, no writer call): add calibrate_only"
    if conf.release_id:
        return "an r1 run takes no release (it calibrates the judge, it is never a release's evidence)"
    if not (conf.judge_model and conf.judge_connection):
        return ("an r1 run pins the judge to one model AND one connection (judge_model, judge_connection): the record "
                "says which judge was calibrated")
    if conf.log_stage != cfg.EVAL_STAGE:
        return f"an r1 run logs under {cfg.EVAL_STAGE}"
    if conf.eval_split or conf.sample_ids or conf.judge_instrument:
        return ("an r1 run calibrates on every labelled item of the writer: no eval_split, sample_ids or "
                "judge_instrument")
    return None


def verdict(judge_counts: bool, stopped_phase: Optional[str]) -> str:
    """The verdict of an r1 run that was not stopped by its cap or an error: pass only when the judge counts."""
    return "pass" if judge_counts and stopped_phase == "calibrate" else "fail"


def record(judge_kappa: Optional[float], run_verdict: str, n_pairs: int, details: dict) -> dict:
    """What an R1 row records about its calibration (`details.r1`): the verdict and why, the kappa, the pairs and
    labels it was measured on, the bar in force, the pinned judge, the golden set version and the scope."""
    labels = details.get("kappa_labels") or {"pass": 0, "fail": 0}
    bar = details.get("calibration_bar")
    reason = None
    if run_verdict == "fail":
        reason = ec.counts_problem(judge_kappa, n_pairs, labels, bar) or "not_calibrated"
    elif run_verdict == "invalid":
        reason = details.get("error") or "stopped"
    return {"verdict": run_verdict, "reason": reason, "kappa": judge_kappa, "pairs": n_pairs, "labels": labels,
            "bar": bar, "judge": {k: (details.get("judge") or {}).get(k) for k in ("model_key", "connection")},
            "golden_set": details.get("golden_set"), "scope": details.get("calibration_scope"),
            "strata_below": details.get("kappa_strata_below") or [],
            "unlocks": "writing-memory freeze of this writer (mining, preference summaries, first activation)"}


def _bar(v: Any) -> Optional[dict]:
    """A recorded `calibration_bar`, shape-checked: {min_kappa: number, min_pairs: int, min_per_label: int}, else
    None."""
    if not isinstance(v, dict) or set(v) != {"min_kappa", "min_pairs", "min_per_label"}:
        return None
    if not isinstance(v["min_kappa"], (int, float)) or isinstance(v["min_kappa"], bool):
        return None
    if not all(isinstance(v[k], int) and not isinstance(v[k], bool) for k in ("min_pairs", "min_per_label")):
        return None
    return {"min_kappa": v["min_kappa"], "min_pairs": v["min_pairs"], "min_per_label": v["min_per_label"]}


def bar_view(recorded: Any, summary: dict) -> dict:
    """The Releases tab's `calibration_bar` for one run (releases.run_summary), so the copy renders the bar the run was
    decided on and never a number of its own. A run that recorded none but shows judge numbers ran before CIS 518 on
    the old constants, which are the settings floors (`cfg.kappa_bar_floor`). A run with no judge numbers: nothing."""
    bar = _bar(recorded)
    if bar is None and any(k in summary for k in ("kappa_pairs", "kappa_labels", "kappa_strata")):
        bar = cfg.kappa_bar_floor()
    return {"calibration_bar": bar} if bar is not None else {}


__all__ = ["CALIBRATE_KINDS", "KIND", "bar_view", "calibration_items", "calibration_ready", "calibration_split",
           "kind_problem", "record", "verdict"]
