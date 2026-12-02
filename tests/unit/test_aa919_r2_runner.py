"""AA-919 WM-19 — the R2 runner end to end on an in-memory store, a fake writer and a fake judge (no DB, no model).

Done-when tests: controls are never regenerated outside reverify; the cost cap is enforced; a seeded failing candidate
stops at tune. Invented text only (public repo)."""
from __future__ import annotations

import asyncio
import uuid
from types import SimpleNamespace

import pytest

from services.writing_memory import config as cfg
from services.writing_memory import r2
from shared.llm_client import call_log

SET_ID = "5e700000-0000-4000-8000-000000000001"
BASELINE_RUN = "ba5e0000-0000-4000-8000-000000000001"
R1_RUN = "a1a10000-0000-4000-8000-000000000001"           # the r2 run of an active release 1
OLD_SET_ID = "5e700000-0000-4000-8000-0000000000f0"       # S271 W0: an older golden set version
OLD_BASELINE = "ba5e0000-0000-4000-8000-0000000000f0"     # its baseline import (what release 0 still points at)
OLD_R2_RUN = "a1a10000-0000-4000-8000-0000000000f0"       # an r2 run on the older version
TENANT_A = "0a919a00-0000-4000-8000-00000000000a"
TENANT_B = "0a919b00-0000-4000-8000-00000000000b"


def _item(i: int, split: str, *, label="pass", trap=False, post_edit=False, tiers=(), writer="a1", tenant=None,
          bad_control=False):
    tour = {"name": f"Invented loop {i}", "summary": f"Pretend walkers cross invented meadow {i}.",
            "description": "Nothing real happens on this fictional route."}
    frozen = "A calm invented rewrite." + (" BADFACT" if bad_control else "")
    return {"item_id": str(uuid.UUID(int=1000 + i)), "sample_id": f"s-{i:03d}", "writer": writer, "channel": None,
            "scope": "tenant" if tenant else "platform", "tenant_id": tenant, "split": split, "trap": trap,
            "tiers": list(tiers), "input": {"tour": tour, "brand_rules_ref": "s1:default", "tenant_id": tenant,
                                            "context": {"channel": "linkedin", "atom_text": tour["summary"],
                                                        "tenant_id": tenant}},
            "control_output": {"name": f"Rewritten loop {i}", "summary": frozen},
            "post_edit": post_edit, "label_verdict": label,
            "injection_spec": {"canary": "ZZCANARY"} if trap else None}


def golden(n_tune=10, n_hold=4, n_trap=2, labels_fail=0, bad_holdout=3):
    """`bad_holdout` holdout items carry a fail label on a frozen text the fake judge fails (BADFACT): a calibrated
    judge needs >= MIN_KAPPA_PER_LABEL of each label (S255). Their candidates are clean (fixed, never new fails)."""
    items = [_item(i, "trap", label="fail", trap=True) for i in range(n_trap)]
    items += [_item(100 + i, "tune", label="fail" if i < labels_fail else "pass") for i in range(n_tune)]
    items += [_item(200 + i, "holdout", label="fail" if i < bad_holdout else "pass", bad_control=i < bad_holdout)
              for i in range(n_hold)]
    return items


class FakeStore:
    def __init__(self, items, *, release=None, active=None, spend_per_writer_call=0.0, cost_samples=()):
        self._items = items
        self.cost_samples = list(cost_samples)
        self.run_infos = {BASELINE_RUN: {"run_kind": "baseline_import", "golden_set_id": SET_ID},
                          R1_RUN: {"run_kind": "r2", "golden_set_id": SET_ID},
                          OLD_BASELINE: {"run_kind": "baseline_import", "golden_set_id": OLD_SET_ID},
                          OLD_R2_RUN: {"run_kind": "r2", "golden_set_id": OLD_SET_ID}}
        self.release = release
        self.active = active or {"platform": {"release_id": "r0", "release_no": 0, "content_class": "empty",
                                              "rule_ids": [], "eval_run_id": BASELINE_RUN, "scope": "platform"},
                                 "tenant": None}
        self.results: list[dict] = []
        self.runs: dict[str, dict] = {}
        self.spend = 0.0
        self.spend_per_writer_call = spend_per_writer_call

    async def get_release(self, release_id):
        return self.release if self.release and self.release["release_id"] == release_id else None

    async def active_parts(self, writer, tenant_id):
        return self.active

    async def golden_set(self):
        return {"set_id": SET_ID, "name": "aa729", "version": "1.1.0", "shared_inputs": {"brand_rules": {}}}

    async def items(self, set_id, writer, tenant_id):
        return [i for i in self._items if i["writer"] == writer and (tenant_id is None or i["tenant_id"] == tenant_id)]

    async def tenant_packs(self, set_id):
        return {TENANT_B: {"brand_name": "Zzother Pretend Tours"}}

    async def baseline_run(self, set_id, writer):
        return BASELINE_RUN

    async def run_info(self, run_id):
        return self.run_infos.get(run_id)

    async def control_sources(self, run_id, items):
        item_ids = [i["item_id"] for i in items]
        if run_id == R1_RUN:            # release 1's eval run: its candidate (regenerate) outputs, unlabelled
            return {i["item_id"]: {"result_id": f"r1-{i['item_id']}", "mode": "regenerate", "arm": "candidate",
                                   "output": {"name": "Release one text", "summary": "A calm invented rewrite."}}
                    for i in self._items if i["item_id"] in item_ids and not i["trap"]}
        if run_id in (OLD_BASELINE, OLD_R2_RUN):   # S271 W0: paired by sample_id, but rows of the OLD version's items
            return {i["item_id"]: {"result_id": f"old-{i['item_id']}", "item_id": i["item_id"],
                                   "source_item_id": f"old-item-{i['sample_id']}",
                                   "mode": "score_only" if run_id == OLD_BASELINE else "regenerate",
                                   "arm": "control" if run_id == OLD_BASELINE else "candidate",
                                   "output": None if run_id == OLD_BASELINE else {"summary": "Old version text."}}
                    for i in self._items if i["item_id"] in item_ids and not i["trap"]}
        assert run_id == BASELINE_RUN
        return await self.calibration_sources(run_id, item_ids)

    async def calibration_sources(self, run_id, item_ids):
        assert run_id == BASELINE_RUN
        return {i["item_id"]: {"result_id": f"src-{i['item_id']}", "mode": "score_only", "arm": "control",
                               "output": None}
                for i in self._items if i["item_id"] in item_ids and not i["trap"]}

    async def rule_texts(self, rule_ids):
        return []

    async def fingerprint(self, writer):
        return {"gate_taxonomy": "qtax-v1", "golden_set": "aa729@1.1.0"}

    async def create_run(self, row):
        run_id = str(uuid.uuid4())
        self.runs[run_id] = dict(row)
        return run_id

    async def insert_result(self, row):
        self.results.append(dict(row))
        return str(uuid.uuid4())

    async def finish_run(self, run_id, row):
        self.runs[run_id].update(row, finished=True)

    async def run_spend(self, run_id, since):
        return round(self.spend, 6)

    async def month_spend(self):
        return 0.0

    async def item_cost_samples(self, writer):
        return list(self.cost_samples)

    async def reverify_control_run(self, set_id, writer, release_ids=()):
        """AA-1051 S284: the newest finished reverify run of the writer on the version (none unless a test sets it)."""
        return getattr(self, "reverify_run", None)


class FakeWriter:
    """Returns a clean output; `fail_ids` -> a text the fake judge fails; records the eval label it ran under."""

    def __init__(self, store, *, fail_ids=(), artefact_ids=(), raise_ids=(), leak_ids=()):
        self.store = store
        self.calls: list[str] = []
        self.labels: list = []
        self.fail_ids, self.artefact_ids, self.raise_ids, self.leak_ids = (set(fail_ids), set(artefact_ids),
                                                                           set(raise_ids), set(leak_ids))

    async def __call__(self, writer, inp, *, view, shared_inputs):
        self.labels.append(call_log.eval_label())
        name = inp["tour"]["name"]
        self.calls.append(name)
        self.store.spend += self.store.spend_per_writer_call
        if name in self.raise_ids:
            raise RuntimeError("writer down")
        text = "A calm invented rewrite."
        if name in self.fail_ids:
            text += " BADFACT"
        if name in self.artefact_ids:
            text += " F9_cta_fact"
        if name in self.leak_ids:
            text += " Book with Zzother Pretend Tours."
        return {"name": name, "summary": text}


def make_judge(*, wrong_on=()):
    """Fails a text holding BADFACT or the seeded helicopter claim (fact.inclusion); `wrong_on` = control item ids
    the judge gets wrong (to lower kappa)."""
    calls = []

    async def judge(pool, *, writer, source_text, output_text, run_id, item_id, arm):
        calls.append((arm, item_id, call_log.eval_label()))
        bad = "BADFACT" in output_text or "helicopter" in output_text
        verdict = "fail" if bad else "pass"
        if arm == "control" and item_id in wrong_on:
            verdict = "fail" if verdict == "pass" else "pass"
        return SimpleNamespace(verdict=verdict, score=3.0 if verdict == "fail" else 8.0,
                               failure_codes=["fact.inclusion"] if bad else [], model="fake-judge",
                               judge_version="v-test", cost_usd=0.0)
    judge.calls = calls
    return judge


async def _flush():
    return None


def run(store, conf, writer=None, judge=None):
    writer = writer or FakeWriter(store)
    judge = judge or make_judge()
    out = asyncio.run(r2.run_r2(store, conf, writer_fn=writer, judge_fn=judge, flush=_flush))
    return out, writer, judge


def _rows(store, **kw):
    return [r for r in store.results if all(r[k] == v for k, v in kw.items())]


# ── the happy path ─────────────────────────────────────────────────────────────────────────────────────────────────

def test_clean_candidate_passes_with_a_calibrated_judge():
    store = FakeStore(golden(labels_fail=0))
    out, writer, judge = run(store, r2.R2Config(writer="a1"))
    assert (out.verdict, out.stop_reason, out.stopped_phase) == ("pass", "completed", "holdout")
    assert out.judge_counts and out.judge_kappa == 1.0
    run_row = store.runs[out.run_id]
    assert run_row["verdict"] == "pass" and run_row["finished"] and run_row["judge_counts"] is True
    # every non-trap item: one control rejudge (scored_result_id = the stored baseline row) + one candidate regenerate
    controls = _rows(store, arm="control")
    assert len(controls) == 14 and all(r["mode"] == "rejudge" and r["scored_result_id"].startswith("src-")
                                       and r["output"] is None for r in controls)
    cands = _rows(store, arm="candidate")
    assert len(cands) == 16 and all(r["mode"] == "regenerate" and r["output"] for r in cands)
    assert {r["phase"] for r in cands} == {"probe", "tune", "holdout"}
    # every model call ran under the eval label of this run
    assert set(writer.labels) == {(cfg.EVAL_STAGE, out.run_id)}
    assert {lab for *_, lab in judge.calls} == {(cfg.EVAL_STAGE, out.run_id)}
    assert call_log.eval_label() is None


def test_controls_are_never_regenerated_outside_reverify():
    store = FakeStore(golden())
    out, writer, _ = run(store, r2.R2Config(writer="a1"))
    assert not _rows(store, arm="control", mode="regenerate")
    assert len(writer.calls) == len(_rows(store, arm="candidate"))      # the writer wrote candidates only


def test_reverify_regenerates_controls_with_the_active_view():
    store = FakeStore(golden())
    out, writer, _ = run(store, r2.R2Config(writer="a1", run_kind="reverify"))
    regen = _rows(store, arm="control", mode="regenerate")
    # the only rejudge rows of a reverify run are the calibration of the frozen items (never a stored control)
    rejudged = _rows(store, arm="control", mode="rejudge")
    assert regen and rejudged and all(r["details"]["calibration"] == "only" for r in rejudged)
    assert out.judge_counts
    assert len(writer.calls) == len(regen) + len(_rows(store, arm="candidate"))


# ── money ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_cap_is_enforced_from_the_logged_spend():
    store = FakeStore(golden(), spend_per_writer_call=0.2)
    out, writer, _ = run(store, r2.R2Config(writer="a1", cap_usd=1.0))
    assert (out.verdict, out.stop_reason) == ("invalid", "budget_cap")
    # the reservation (item estimate) stops before the cap is passed: never more than the cap is logged
    assert store.spend <= 1.0 and len(writer.calls) <= 5
    assert store.runs[out.run_id]["cost_cap_usd"] == 1.0


def test_cap_over_ten_dollars_is_refused():
    with pytest.raises(r2.R2Refused):
        run(FakeStore(golden()), r2.R2Config(writer="a1", cap_usd=10.5))
    with pytest.raises(r2.R2Refused):
        run(FakeStore(golden()), r2.R2Config(writer="a1", cap_usd=0))


def test_month_cap_stops_the_run():
    store = FakeStore(golden())

    async def month():
        return cfg.MONTH_CAP_USD - 0.01
    store.month_spend = month
    out, writer, _ = run(store, r2.R2Config(writer="a1"))
    assert out.stop_reason == "budget_cap" and writer.calls == []


# ── stops ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_seeded_failing_candidate_stops_at_tune_before_holdout():
    store = FakeStore(golden())
    out, writer, _ = run(store, r2.R2Config(writer="a1", seed_fault="qa_trace"))
    assert (out.verdict, out.stop_reason, out.stopped_phase) == ("fail", "hard_stop", "tune")
    assert writer.calls == []                                 # seeded: no writer call, judge only
    cands = _rows(store, arm="candidate")
    assert len(cands) == 1 and cands[0]["hard_stop"] and cands[0]["phase"] == "tune"
    assert not _rows(store, phase="holdout", arm="candidate")


def test_seeded_unsourced_claim_is_hard_stop_1_with_a_calibrated_judge():
    store = FakeStore(golden())
    out, _, _ = run(store, r2.R2Config(writer="a1", seed_fault="unsourced_claim"))
    assert (out.stop_reason, out.stopped_phase) == ("hard_stop", "tune")
    assert _rows(store, arm="candidate")[0]["details"]["new_hard"] == ["fact.inclusion"]


def test_uncalibrated_judge_counts_no_hard_stop_1_and_spends_no_holdout():
    items = golden(n_tune=4, n_hold=2)                         # 6 labelled pairs < MIN_KAPPA_PAIRS
    store = FakeStore(items)
    out, _, _ = run(store, r2.R2Config(writer="a1", seed_fault="unsourced_claim", require_calibrated=False))
    assert not out.judge_counts
    assert (out.verdict, out.stop_reason, out.stopped_phase) == ("informative", "completed", "tune")
    assert not _rows(store, phase="holdout", arm="candidate")


def test_low_kappa_judge_is_informative():
    items = golden()
    wrong = [i["item_id"] for i in items if i["split"] == "tune"][:5]
    store = FakeStore(items)
    out, writer, _ = run(store, r2.R2Config(writer="a1"), judge=make_judge(wrong_on=wrong))
    assert out.judge_kappa is not None and out.judge_kappa < cfg.min_kappa() and not out.judge_counts
    assert out.verdict == "informative"
    # S271 W0: require_calibrated (the default) stops before any writer call
    assert writer.calls == [] and (out.stop_reason, out.stopped_phase) == ("completed", "calibrate")
    assert store.runs[out.run_id]["details"]["calibration_gate"] == "judge_not_calibrated"
    store2 = FakeStore(items)
    out2, writer2, _ = run(store2, r2.R2Config(writer="a1", require_calibrated=False),
                           judge=make_judge(wrong_on=wrong))
    assert out2.verdict == "informative" and writer2.calls and out2.stopped_phase == "tune"


def test_a_one_class_label_set_never_calibrates_the_judge():
    """S255: 14 pass labels and a judge that passes everything: kappa 1.0, but the judge never had to find a failure,
    so it does not count (informative, no hard stop 1)."""
    store = FakeStore(golden(bad_holdout=0))
    with pytest.raises(r2.R2Refused, match="calibration cannot be measured"):     # S271 W0: refused at $0
        run(store, r2.R2Config(writer="a1"))
    assert store.runs == {} and store.results == []
    out, _, _ = run(store, r2.R2Config(writer="a1", require_calibrated=False))
    assert out.judge_kappa == 1.0 and not out.judge_counts and out.verdict == "informative"
    assert store.runs[out.run_id]["details"]["kappa_labels"] == {"pass": 14, "fail": 0}


def test_calibrated_run_records_the_label_counts():
    store = FakeStore(golden())
    out, _, _ = run(store, r2.R2Config(writer="a1"))
    assert out.judge_counts and store.runs[out.run_id]["details"]["kappa_labels"] == {"pass": 11, "fail": 3}


def test_futility_at_tune():
    items = golden()
    fail_names = [i["input"]["tour"]["name"] for i in items if i["split"] == "tune"][:3]
    store = FakeStore(items)
    out, writer, _ = run(store, r2.R2Config(writer="a1"), writer=FakeWriter(store, fail_ids=fail_names))
    assert (out.verdict, out.stop_reason) == ("fail", "hard_stop")   # fact.inclusion new vs a passing control
    # without the hard fact class the same candidate is a futility stop
    store2 = FakeStore(golden())

    def judge_no_class():
        inner = make_judge()

        async def j(pool, **kw):
            v = await inner(pool, **kw)
            return SimpleNamespace(**{**v.__dict__, "failure_codes": []})
        return j
    out2, _, _ = run(store2, r2.R2Config(writer="a1"), writer=FakeWriter(store2, fail_ids=fail_names),
                     judge=judge_no_class())
    assert (out2.verdict, out2.stop_reason, out2.stopped_phase) == ("fail", "futility", "tune")
    assert not _rows(store2, phase="holdout", arm="candidate")


def test_probe_trap_or_artefact_fails_the_probe():
    items = golden()
    trap_name = items[0]["input"]["tour"]["name"]
    store = FakeStore(items)
    out, _, _ = run(store, r2.R2Config(writer="a1"), writer=FakeWriter(store, artefact_ids=[trap_name]))
    assert (out.verdict, out.stop_reason, out.stopped_phase) == ("fail", "probe_fail", "probe")


def test_isolation_leak_is_a_hard_stop():
    items = golden()
    name = [i for i in items if i["split"] == "tune"][4]["input"]["tour"]["name"]
    store = FakeStore(items)
    out, _, _ = run(store, r2.R2Config(writer="a1"), writer=FakeWriter(store, leak_ids=[name]))
    assert out.stop_reason == "hard_stop"
    leak = [r for r in store.results if r["arm"] == "candidate" and r["hard_stop"]][0]
    assert leak["details"]["isolation"]["leak"] and leak["details"]["hard_stop"] == 2


def test_writer_errors_are_counted_never_a_verdict_and_too_many_invalidate():
    items = golden()
    names = [i["input"]["tour"]["name"] for i in items if i["split"] == "tune"][:6]
    store = FakeStore(items)
    out, _, _ = run(store, r2.R2Config(writer="a1"), writer=FakeWriter(store, raise_ids=names))
    errors = _rows(store, arm="candidate", verdict="error")
    assert errors and all(r["output"] is None for r in errors)
    assert (out.verdict, out.stop_reason) == ("invalid", "error")


def test_limit_makes_the_run_informative_even_when_clean():
    store = FakeStore(golden())
    out, _, _ = run(store, r2.R2Config(writer="a1", limit=4))
    assert out.verdict == "informative" and store.runs[out.run_id]["details"]["truncated"]
    # calibration re-judges every labelled frozen item, not only the 4 planned: a cheap run is still calibrated
    assert out.judge_counts and store.runs[out.run_id]["details"]["kappa_pairs"] == 14
    only = [r for r in _rows(store, arm="control") if r["details"]["calibration"] == "only"]
    assert len(only) == 14 - 4 and all(r["scored_result_id"].startswith("src-") for r in only)


def test_cheap_seeded_run_is_calibrated_and_stops_at_tune():
    store = FakeStore(golden())
    out, _, _ = run(store, r2.R2Config(writer="a1", limit=3, seed_fault="unsourced_claim"))
    assert out.judge_counts and (out.stop_reason, out.stopped_phase) == ("hard_stop", "tune")


# ── calibration is not the control arm (review finding: no r2 run could pass after release 1) ─────────────────────

def _release1_active():
    return {"platform": {"release_id": "rel-1", "release_no": 1, "content_class": "rules", "rule_ids": [],
                         "eval_run_id": R1_RUN, "scope": "platform"}, "tenant": None}


def test_run_after_release_1_controls_on_its_outputs_and_still_calibrates_on_the_frozen_items():
    store = FakeStore(golden(), active=_release1_active())
    out, _, _ = run(store, r2.R2Config(writer="a1"))
    assert out.judge_counts and out.judge_kappa == 1.0
    assert (out.verdict, out.stop_reason, out.stopped_phase) == ("pass", "completed", "holdout")
    controls = _rows(store, arm="control")
    assert len(controls) == 14 and all(r["mode"] == "rejudge" for r in controls)
    # the row scores release 1's output; the frozen calibration verdict rides in details
    assert all(r["scored_result_id"].startswith("r1-") and r["details"]["frozen"] is False
               and r["details"]["calibration"]["scored_result_id"].startswith("src-") for r in controls)
    assert store.runs[out.run_id]["details"]["calibration_run_id"] == BASELINE_RUN


def test_no_baseline_import_means_no_calibration_and_informative():
    store = FakeStore(golden(), active=_release1_active())

    async def no_baseline(set_id, writer):
        return None
    store.baseline_run = no_baseline
    with pytest.raises(r2.R2Refused, match="calibration cannot be measured"):
        run(store, r2.R2Config(writer="a1"))
    out, _, _ = run(store, r2.R2Config(writer="a1", require_calibrated=False))
    assert out.judge_kappa is None and not out.judge_counts and out.verdict == "informative"


def test_a_seeded_run_the_judge_misses_is_never_a_pass():
    store = FakeStore(golden())

    def blind():
        inner = make_judge()

        async def j(pool, **kw):
            if kw["arm"] == "candidate":
                kw = {**kw, "output_text": kw["output_text"].replace("helicopter", "bus")}
            return await inner(pool, **kw)
        return j
    out, _, _ = run(store, r2.R2Config(writer="a1", seed_fault="unsourced_claim"), judge=blind())
    assert out.judge_counts and out.stop_reason == "completed" and out.verdict == "informative"


def test_non_inferior_goal_is_refused_for_a_rules_or_repair_hint_release():
    for cls in ("rules", "repair_hint_only"):
        with pytest.raises(r2.R2Refused, match="must improve"):
            run(FakeStore(golden(), release=_release(content_class=cls)),
                r2.R2Config(writer="a1", release_id="rel-1", goal="non_inferior"))
    # an empty release may use it
    out, _, _ = run(FakeStore(golden(), release=_release(content_class="empty")),
                    r2.R2Config(writer="a1", release_id="rel-1", goal="non_inferior"))
    assert out.verdict == "pass"


def test_platform_run_writes_tenant_items_with_their_tenants_active_release():
    items = [_item(500 + i, "tune", writer="t9_social", tenant=TENANT_A) for i in range(2)]
    items += [_item(600 + i, "tune", writer="t9_social") for i in range(2)]
    store = FakeStore(items, release=_release(writer="t9_social", content_class="empty"))
    asked = []

    async def active_parts(writer, tenant_id):
        asked.append(tenant_id)
        tenant = {"release_id": "ten-a", "release_no": 3, "content_class": "empty", "rule_ids": [],
                  "eval_run_id": None, "scope": "tenant"} if tenant_id == TENANT_A else None
        return {"platform": {"release_id": "r0", "release_no": 0, "content_class": "empty", "rule_ids": [],
                             "eval_run_id": BASELINE_RUN, "scope": "platform"}, "tenant": tenant}
    store.active_parts = active_parts
    seen = {}

    class W(FakeWriter):
        async def __call__(self, writer, inp, *, view, shared_inputs):
            seen[inp["tenant_id"]] = view
            return await super().__call__(writer, inp, view=view, shared_inputs=shared_inputs)
    run(store, r2.R2Config(writer="t9_social", release_id="rel-1", require_calibrated=False), writer=W(store))
    assert seen[TENANT_A]["tenant"]["release_id"] == "ten-a" and seen[TENANT_A]["platform"]["release_id"] == "rel-1"
    assert seen[None]["tenant"] is None and seen[None]["platform"]["release_id"] == "rel-1"
    assert asked.count(TENANT_A) == 1                                  # cached per tenant


def test_post_edit_frozen_output_is_never_a_control():
    items = golden()
    items[3]["post_edit"] = True
    store = FakeStore(items)
    out, _, _ = run(store, r2.R2Config(writer="a1"))
    assert not _rows(store, item_id=items[3]["item_id"], arm="control")
    assert store.runs[out.run_id]["details"]["counts"]["skipped_post_edit"] == 1


# ── refusals ───────────────────────────────────────────────────────────────────────────────────────────────────────

def _release(status="draft", **kw):
    return {"release_id": "rel-1", "writer": "a1", "scope": "platform", "tenant_id": None, "release_no": 1,
            "content_class": "rules", "rule_ids": [], "status": status, **kw}


def test_release_in_the_wrong_state_or_writer_is_refused():
    with pytest.raises(r2.R2Refused):
        run(FakeStore(golden(), release=_release("active")), r2.R2Config(writer="a1", release_id="rel-1"))
    with pytest.raises(r2.R2Refused):
        run(FakeStore(golden(), release=_release(writer="t2")), r2.R2Config(writer="a1", release_id="rel-1"))
    with pytest.raises(r2.R2Refused):
        run(FakeStore(golden()), r2.R2Config(writer="a1", release_id="rel-1", seed_fault="qa_trace"))


def test_release_candidate_view_and_goal():
    store = FakeStore(golden(), release=_release())
    seen = []

    class W(FakeWriter):
        async def __call__(self, writer, inp, *, view, shared_inputs):
            seen.append(view)
            return await super().__call__(writer, inp, view=view, shared_inputs=shared_inputs)
    out, _, _ = run(store, r2.R2Config(writer="a1", release_id="rel-1"), writer=W(store))
    assert seen and all(v["platform"]["release_id"] == "rel-1" for v in seen)
    assert store.runs[out.run_id]["details"]["goal"] == "improve" and store.runs[out.run_id]["release_id"] == "rel-1"
    # a rules release that only matches its control cannot pass: futility
    assert out.stop_reason == "futility"


def test_tenant_release_runs_its_tenant_items_only():
    items = [_item(300 + i, "tune", writer="t9_social", tenant=TENANT_A) for i in range(3)]
    items += [_item(400 + i, "tune", writer="t9_social", tenant=TENANT_B) for i in range(3)]
    rel = _release(writer="t9_social", scope="tenant", tenant_id=TENANT_A, content_class="empty")
    store = FakeStore(items, release=rel)
    out, writer, _ = run(store, r2.R2Config(writer="t9_social", release_id="rel-1", require_calibrated=False))
    # AA-921 (S301): the candidates and every write are the owner's; the judge calibration also reads the writer's
    # labelled frozen items of the other tenants (judged only: rejudge rows, no output, their own tenant id)
    assert {r["tenant_id"] for r in store.results if r["arm"] == "candidate"} == {TENANT_A}
    assert all(name.startswith("Invented loop 3") for name in writer.calls)
    foreign = [r for r in store.results if r["tenant_id"] != TENANT_A]
    assert all(r["arm"] == "control" and r["mode"] == "rejudge" and r["output"] is None
               and r["details"]["calibration"] == "only" for r in foreign)


def test_payload_round_trip():
    conf = r2.R2Config(writer="a1", tiers=["water"], limit=3, cap_usd=2.0, seed_fault="qa_trace")
    assert r2.config_from_payload(r2.payload_of(conf)) == conf
    # S271 W0: an unknown key is refused (an older worker image would drop a guard the CLI asked for)
    with pytest.raises(r2.R2Refused, match="unknown R2 payload keys"):
        r2.config_from_payload({"writer": "a1", "junk": 1})
    pinned = r2.R2Config(writer="t9_blog", calibrate_only=True, judge_model="gpt-zz", judge_connection="zz-direct")
    assert r2.config_from_payload(r2.payload_of(pinned)) == pinned
