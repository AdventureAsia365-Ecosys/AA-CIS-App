"""AA-1281 — the weekly golden-subset eval: the plan, the ISO week, the verdict against the stored baseline, the weekly
cap, the runner on fakes (no database, no model call), the job's weekly schedule and the admin read.

Invented sample ids, names and places only; every paid call is a fake that books its cost on the run it is bound to.
"""
from __future__ import annotations

import hashlib
import json
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from services.writer_proof import weekly as wk
from services.writer_proof import weekly_runner as wr
from services.writer_proof import weekly_settings as ws
from shared import settings

MON_0300 = datetime(2026, 12, 7, 3, 0, tzinfo=timezone.utc)      # ISO 2026-W50, Monday
MON_0100 = datetime(2026, 12, 7, 1, 0, tzinfo=timezone.utc)
SUN_2300 = datetime(2026, 12, 13, 23, 0, tzinfo=timezone.utc)
JV = "aa1048-two-step-v7-acc1:abc@gpt-6-luna"      # the weekly judge (AA-1212: the acc1 route sibling)


# ── the plan ───────────────────────────────────────────────────────────────────────────────────────────────────────

def test_the_plan_loads_one_stage_per_writer_on_the_pinned_instrument():
    plan = wk.load_plan()
    assert [s.writer for s in plan.stages] == ["a1", "t2", "t9_blog"]
    assert plan.instrument == "aa1048-two-step-v7-acc1" and all(len(s.sample_ids) == 10 for s in plan.stages)


def test_the_plan_samples_follow_the_seeded_rule_on_the_baseline_gate_sample():
    for sp in wk.load_plan().stages:
        doc = json.loads((wk.PREREG_DIR / f"{sp.baseline_preregs[0]}.json").read_text(encoding="utf-8"))
        want = sorted(doc["sample_ids"], key=lambda s: hashlib.sha256(f"aa1281-weekly:{s}".encode()).hexdigest())
        assert list(sp.sample_ids) == want[:10], sp.stage


def test_every_baseline_prereg_exists_and_names_a_decision():
    for sp in wk.load_plan().stages:
        for pre in sp.baseline_preregs:
            d = wk.prereg_decision(pre)
            assert d["metric"] == wk.METRIC and d["rule"] == "non_inferior"


@pytest.mark.parametrize("patch,why", [
    ({"format": 2}, "format"),
    ({"stages": []}, "one stage"),
    ({"judge": {"instrument": "zz-unknown", "model_key": "m", "connection": "c"}}, "judge"),
])
def test_a_bad_plan_is_refused(tmp_path, patch, why):
    raw = json.loads(wk.PLAN_PATH.read_text(encoding="utf-8"))
    p = tmp_path / "plan.json"
    p.write_text(json.dumps({**raw, **patch}), encoding="utf-8")
    with pytest.raises(wk.WeeklyRefused, match=why):
        wk.load_plan(p)


def test_a_stage_with_a_bad_sample_id_is_refused(tmp_path):
    raw = json.loads(wk.PLAN_PATH.read_text(encoding="utf-8"))
    raw["stages"][0]["sample_ids"] = ["Bad Id"]
    p = tmp_path / "plan.json"
    p.write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(wk.WeeklyRefused, match="sample ids"):
        wk.load_plan(p)


# ── the week and the cap ───────────────────────────────────────────────────────────────────────────────────────────

def test_iso_week_and_schedule():
    label, start = wk.iso_week(SUN_2300)
    assert label == "2026-W50" and start == datetime(2026, 12, 7, tzinfo=timezone.utc)
    assert wk.iso_week(MON_0100)[0] == "2026-W50"
    assert not wk.due(MON_0100) and wk.due(MON_0300) and wk.due(SUN_2300)
    assert wk.week_key("2026-W50") == "golden_weekly_eval:2026-W50"


@pytest.mark.parametrize("cap,spent,needs,share", [
    (1.0, 0.0, [0.3, 0.3, 0.3], 0.333333), (1.0, 0.4, [0.3, 0.3], 0.3), (1.0, 1.2, [0.3], 0.0),
    (1.0, 0.0, [0.6, 0.2, 0.2], 0.6), (1.0, 0.0, [0.0, 0.0], 0.5),
])
def test_each_writer_gets_its_part_of_what_the_week_has_left(cap, spent, needs, share):
    assert wk.stage_share(cap, spent, needs) == share


def test_the_expected_cost_need_and_fit_of_a_writer():
    measured = {"item_usd": 0.13, "reserve_usd": 0.14, "source": "ledger"}
    assert wk.expected_sample_usd(measured) == pytest.approx(0.1)
    assert wk.expected_sample_usd({"item_usd": 0.15, "reserve_usd": 0.16, "source": "config"}) == 0.16
    assert wk.stage_need(3, 0.14, 0.1) == pytest.approx(0.34)
    assert wk.fits_samples(0.34, 0.14, 0.1, 3) == 3 and wk.fits_samples(0.333, 0.14, 0.1, 3) == 2
    assert wk.fits_samples(0.1, 0.14, 0.1, 3) == 0 and wk.fits_samples(9.0, 0.14, 0.1, 3) == 3


def test_the_plan_view_of_a_week_skips_a_writer_that_cannot_reach_a_verdict():
    ests = {"s1": {"reserve_usd": 0.25, "expected_usd": 0.2, "need_usd": 0.65},
            "t2": {"reserve_usd": 0.1, "expected_usd": 0.08, "need_usd": 0.26}}
    view = wk.plan_week(0.6, 0.0, ests, n=3, floor=3)
    assert view["s1"]["fits_samples"] == 1 and not view["s1"]["runs"] and view["s1"]["spend_usd"] == 0
    assert view["t2"]["share_usd"] == 0.6 and view["t2"]["fits_samples"] == 3 and view["t2"]["runs"]


def test_the_stage_and_kind_names_agree():
    from services.jobs import golden_weekly_job as gj
    from services.writing_memory import config as cfg
    from shared.llm_client import central_budget as cb
    assert gj.KIND == wk.KIND and wk.WEEKLY_STAGE == cfg.WEEKLY_STAGE == "golden_weekly_eval"
    assert wk.WEEKLY_STAGE in cb.EVAL_STAGES and wk.WEEKLY_STAGE not in cfg.MEMORY_STAGES


# ── the verdict ────────────────────────────────────────────────────────────────────────────────────────────────────

def _rows(claims, *, verdict="fail", sha="h", jv=JV):
    return {f"zz-{i}": {"verdict": verdict if c else "pass", "claims": c, "input_sha256": sha, "judge_version": jv}
            for i, c in enumerate(claims)}


IDS = ["zz-0", "zz-1", "zz-2"]
DESIGN = {"alpha": 0.05, "noise_se_k": 2.0}


def test_same_as_baseline_is_non_inferior():
    rep = wk.decide_stage(IDS, _rows([2, 3, 1]), _rows([2, 3, 1]), margin=4, design=DESIGN, min_pairs=3)
    assert rep["verdict"] == "non_inferior" and rep["paired"] == 3 and rep["mean_diff"] == 0


def test_many_more_flagged_claims_is_inferior():
    rep = wk.decide_stage(IDS, _rows([9, 10, 11]), _rows([1, 1, 2]), margin=4, design=DESIGN, min_pairs=3)
    assert rep["verdict"] == "inferior" and rep["upper_bound"] > 4


def test_the_baseline_is_the_row_that_can_pair_with_this_week():
    week = _rows([1, 1, 1], jv="new-judge")
    prereg = _rows([2, 2, 2])                                       # the proof judged with the old judge
    weekly = {("zz-0", "h", "new-judge"): {"verdict": "fail", "claims": 3, "input_sha256": "h",
                                           "judge_version": "new-judge"},
              ("zz-1", "h", JV): {"verdict": "fail", "claims": 9, "input_sha256": "h", "judge_version": JV}}
    base = wk.choose_baseline(IDS, week, prereg, weekly)
    assert base["zz-0"]["source"] == "weekly" and base["zz-0"]["claims"] == 3
    assert "zz-1" not in base and "zz-2" not in base              # no row of the new judge: this week sets it
    same = wk.choose_baseline(IDS, _rows([1, 1, 1]), prereg, weekly)
    assert {b["source"] for b in same.values()} == {"prereg"} and len(same) == 3
    unmeasured = wk.choose_baseline(IDS, {}, prereg, weekly)
    assert {s: b["source"] for s, b in unmeasured.items()} == {s: "prereg" for s in IDS}


def test_a_changed_input_or_judge_never_pairs():
    base = {**_rows([1, 1, 1]), "zz-1": {**_rows([1])["zz-0"], "input_sha256": "other"},
            "zz-2": {**_rows([1])["zz-0"], "judge_version": "other-judge"}}
    rep = wk.decide_stage(IDS, _rows([1, 1, 1]), base, margin=4, design=DESIGN, min_pairs=3)
    assert rep["paired"] == 1 and rep["unpaired"] == ["zz-1", "zz-2"] and rep["verdict"] == "inconclusive"


def test_no_baseline_sets_one_and_no_result_says_so():
    assert wk.decide_stage(IDS, _rows([1, 2, 3]), {}, margin=4, design=DESIGN, min_pairs=3)["verdict"] == "baseline_set"
    errors = {s: {"verdict": "error"} for s in IDS}
    rep = wk.decide_stage(IDS, errors, _rows([1, 2, 3]), margin=4, design=DESIGN, min_pairs=3)
    assert rep["verdict"] == "no_result"


def test_the_margin_comes_from_the_setting():
    week, base = _rows([5, 5, 5]), _rows([2, 2, 2])
    assert wk.decide_stage(IDS, week, base, margin=4, design=DESIGN, min_pairs=3)["verdict"] == "non_inferior"
    assert wk.decide_stage(IDS, week, base, margin=2, design=DESIGN, min_pairs=3)["verdict"] == "inferior"


def test_min_pairs_is_the_settings_minimum():
    assert wk.min_pairs() == ws.items_floor() == 3


def test_the_seed_equals_the_compiled_definitions_once_cis_525_is_compiled():
    compiled = {d["key"]: d for d in settings.load_definitions() if d["key"] in ws.ALL}
    if not compiled:
        pytest.skip("CIS 525 is not compiled in this checkout (the code PR before its migration)")
    for key, (default, lo, hi) in ws.SEED.items():
        d = compiled[key]
        assert (d["default_value"], d["min_value"], d["max_value"]) == (default, lo, hi), key


# ── settings readers ───────────────────────────────────────────────────────────────────────────────────────────────

def test_the_defaults_are_the_approved_values():
    assert ws.enabled() is True and ws.cap_usd() == 1.0 and ws.items_per_stage() == 3 and ws.margin_claims() == 4.0


def test_a_value_is_clamped_and_an_unreadable_one_falls_back(monkeypatch):
    def fake(key, tenant_id=None):
        if key == ws.CAP_USD:
            return 50
        raise RuntimeError("down")
    monkeypatch.setattr(settings, "get", fake)
    assert ws.cap_usd() == 5.0 and ws.items_per_stage() == 3 and ws.enabled() is True


# ── the runner on fakes ────────────────────────────────────────────────────────────────────────────────────────────

class FakePg:
    def __init__(self, ledger, cost_samples=None):
        self.ledger = ledger
        self.cost_samples = cost_samples or {}
        self.runs: dict[str, dict] = {}
        self.rows: list[dict] = []

    async def golden_set(self):
        return {"set_id": "set-1", "name": "aa729", "version": "9.9.9", "shared_inputs": {}}

    async def items(self, set_id, writer, tenant_id):
        prefix = {"a1": "s1", "t2": "t2", "t9_blog": "t9b"}[writer]
        plan = next(s for s in wk.load_plan().stages if s.writer == writer)
        assert all(s.startswith(prefix) for s in plan.sample_ids)
        return [{"item_id": f"item-{s}", "sample_id": s, "input_sha256": "h", "scope": "platform", "tenant_id": None,
                 "split": "holdout", "trap": False, "input": {"name": "Lantern Hills of Norvale"}}
                for s in plan.sample_ids]

    async def active_parts(self, writer, tenant_id):
        return {"platform": None, "tenant": None}

    async def fingerprint(self, writer):
        return {"writer": writer}

    async def create_run(self, row):
        rid = f"run-{len(self.runs) + 1}"
        self.runs[rid] = {"create": row}
        return rid

    async def insert_result(self, row):
        self.rows.append(row)
        return f"res-{len(self.rows)}"

    async def finish_run(self, run_id, row):
        self.runs[run_id]["finish"] = row

    async def run_spend(self, run_id, since):
        return self.ledger.get(run_id, 0.0)

    async def item_cost_samples(self, writer):
        return [self.cost_samples.get(writer, 0.09)] * 10


class FakeStore:
    def __init__(self, *, baseline_claims=None, spent_before=0.0, cost_samples=None):
        self.ledger: dict[str, float] = {}
        self.pg = FakePg(self.ledger, cost_samples)
        self.baseline_claims = baseline_claims
        self.spent_before = spent_before

    async def week_spend(self, start):
        return self.spent_before + sum(self.ledger.values())

    async def prereg_run(self, prereg_id, writer):
        return f"proof-{prereg_id}" if self.baseline_claims is not None else None

    async def result_rows(self, run_id, sample_ids):
        return {s: {"sample_id": s, "input_sha256": "h", "verdict": "fail", "judge_version": JV,
                    "claims": self.baseline_claims} for s in sample_ids}

    async def weekly_first(self, writer, sample_ids, exclude_run):
        """The earliest stored weekly row per (sample, input hash, judge version), other runs (FakePg.rows in order)."""
        out: dict = {}
        for r in self.pg.rows:
            sid = r["item_id"].removeprefix("item-")
            key = (sid, "h", r["judge_version"])
            if (r["writer"] == writer and r["run_id"] != exclude_run and sid in sample_ids
                    and r["verdict"] in ("pass", "fail") and key not in out):
                out[key] = {"sample_id": sid, "input_sha256": "h", "verdict": r["verdict"],
                            "judge_version": r["judge_version"], "claims": r["details"].get("claims_flagged", 0)}
        return out


def _deps(store, *, writer_usd=0.06, judge_usd=0.03, claims=2, fail_writer=(),
          judge_version="aa1048-two-step-v7-acc1:abc", writer_cost=None):
    from shared.llm_client import call_log

    def book(usd):
        label = call_log.eval_label()
        assert label is not None and label[0] == "golden_weekly_eval"
        store.ledger[label[1]] = store.ledger.get(label[1], 0.0) + usd

    async def writer_fn(writer, inp, *, view, shared_inputs):
        book((writer_cost or {}).get(writer, writer_usd))
        if writer in fail_writer:
            raise RuntimeError("writer down")
        return {"content_text": "Day 1 starts at the Velin market."}

    async def judge_fn(_pool, **kw):
        assert kw["cap_usd"] > 0 and kw["arm"] == "candidate"
        book(judge_usd)
        claims_list = [{"class": "claim.unsupported", "claim": f"Invented line {i}.", "why": "not in source"}
                       for i in range(claims)]
        return SimpleNamespace(verdict="fail" if claims else "pass", score=8.0, failure_codes=[],
                               model="gpt-6-luna", judge_version=judge_version, claims=claims_list,
                               counts={"claims": 10, "flagged": claims}, model_key="gpt-6-luna",
                               connection="acc1", provider_model=None, evidence_sha=None)

    async def flush():
        return None
    return wr.Deps(writer_fn=writer_fn, judge_fn=judge_fn, flush=flush)


@pytest.fixture
def no_db(monkeypatch):
    from services.writing_memory import eval_judge, r2

    async def family(writer, judge_model=None):
        return []

    async def fresh(pool=None):
        return None
    monkeypatch.setattr(r2, "check_judge_family", family)
    monkeypatch.setattr(settings, "ensure_fresh", fresh)
    monkeypatch.setattr(eval_judge, "evidence_view",
                        lambda writer, inp, out, shared=None: SimpleNamespace(source="source", output="output"))
    return monkeypatch


@pytest.mark.asyncio
async def test_a_week_runs_every_writer_and_compares_with_the_baseline(no_db):
    store = FakeStore(baseline_claims=2)
    out = await wr.run_week(None, trigger="schedule", now=MON_0300, store=store, deps=_deps(store))
    assert out["week"] == "2026-W50" and [s["stage"] for s in out["stages"]] == ["s1", "t2", "t9_blog"]
    assert all(s["verdict"] == "non_inferior" and s["paired"] == 3 for s in out["stages"])
    assert out["run_cost_usd"] == pytest.approx(9 * 0.09) and out["run_cost_usd"] <= out["cap_usd"]
    assert len(store.pg.rows) == 9 and {r["arm"] for r in store.pg.rows} == {"candidate"}
    first = store.pg.runs["run-1"]
    assert first["create"]["run_kind"] == "r2" and first["create"]["release_id"] is None
    assert first["create"]["triggered_by"] == "golden_weekly:2026-W50:s1:schedule"
    assert first["finish"]["verdict"] == "informative" and first["finish"]["details"]["weekly"]["verdict"] == \
        "non_inferior"


@pytest.mark.asyncio
async def test_the_weekly_cap_stops_before_a_sample_that_would_pass_it(no_db, monkeypatch):
    monkeypatch.setattr(ws, "cap_usd", lambda: 0.5)
    store = FakeStore(baseline_claims=2)
    out = await wr.run_week(None, now=MON_0300, store=store, deps=_deps(store))
    assert out["spent_after_usd"] <= 0.5 + 1e-9
    assert any(s["stop_reason"] == "budget_cap" or s["verdict"] == "skipped" for s in out["stages"])


@pytest.mark.asyncio
async def test_a_spent_week_skips_every_writer_at_zero_cost_and_records_it(no_db):
    store = FakeStore(baseline_claims=2, spent_before=1.0)
    out = await wr.run_week(None, now=MON_0300, store=store, deps=_deps(store))
    assert [s["skipped_reason"] for s in out["stages"]] == ["budget_short"] * 3
    assert out["run_cost_usd"] == 0 and not store.pg.rows and not store.ledger
    assert len(store.pg.runs) == 3
    for run in store.pg.runs.values():
        fin = run["finish"]
        assert (fin["stop_reason"], fin["tour_count"], fin["cost_usd"], fin["verdict"]) == (
            "budget_cap", 0, 0.0, "informative")
        weekly = fin["details"]["weekly"]
        assert weekly["verdict"] == "skipped" and weekly["skipped_reason"] == "budget_short"
        assert weekly["share_usd"] == 0.0 and weekly["fits_samples"] == 0 and weekly["need_usd"] > 0


@pytest.mark.asyncio
async def test_a_skipped_writer_shows_on_the_weekly_read(no_db):
    store = FakeStore(baseline_claims=2, spent_before=1.0)
    await wr.run_week(None, now=MON_0300, store=store, deps=_deps(store))
    rows = [{"run_id": rid, "writer": r["create"]["writer"], "created_at": MON_0300, "finished_at": MON_0300,
             "cost_usd": r["finish"]["cost_usd"], "cap_usd": r["create"]["cost_cap_usd"],
             "stop_reason": r["finish"]["stop_reason"], "weekly": json.dumps(r["finish"]["details"]["weekly"])}
            for rid, r in store.pg.runs.items()]
    (week,) = wk.weeks_view([wk.run_view(r) for r in rows])
    assert [(r["stage"], r["verdict"], r["skipped_reason"]) for r in week["runs"]] == [
        ("s1", "skipped", "budget_short"), ("t2", "skipped", "budget_short"), ("t9_blog", "skipped", "budget_short")]


@pytest.mark.asyncio
async def test_the_cap_is_split_by_what_each_writer_needs(no_db):
    # a1 costs 0.18 a sample, the others 0.05: an even third (0.333) would start only one a1 sample (inconclusive);
    # split by need, all three writers fit three samples under 1 USD
    costs = {"a1": 0.18, "t2": 0.05, "t9_blog": 0.05}
    store = FakeStore(baseline_claims=2, cost_samples=costs)
    deps = _deps(store, judge_usd=0.0, writer_cost=costs)
    out = await wr.run_week(None, now=MON_0300, store=store, deps=deps)
    assert [(s["verdict"], s["paired"], s["fits_samples"]) for s in out["stages"]] == [("non_inferior", 3, 3)] * 3
    assert out["stages_need_usd"] <= 1.0 and out["spent_after_usd"] <= 1.0 + 1e-9
    assert out["stages"][0]["share_usd"] > 0.5


@pytest.mark.asyncio
async def test_a_writer_that_cannot_reach_a_verdict_is_skipped_and_leaves_its_money(no_db, monkeypatch):
    monkeypatch.setattr(ws, "cap_usd", lambda: 0.5)
    store = FakeStore(baseline_claims=2)
    out = await wr.run_week(None, now=MON_0300, store=store, deps=_deps(store))
    by = {s["stage"]: s for s in out["stages"]}
    assert by["s1"]["verdict"] == "skipped" and by["s1"]["cost_usd"] == 0 and by["s1"]["fits_samples"] < 3
    assert by["t9_blog"]["verdict"] == "non_inferior" and by["t9_blog"]["paired"] == 3
    assert out["spent_after_usd"] <= 0.5 + 1e-9


@pytest.mark.asyncio
async def test_a_judge_re_pin_sets_a_new_baseline_that_the_next_week_pairs_with(no_db):
    store = FakeStore(baseline_claims=2)
    week1 = await wr.run_week(None, now=MON_0300, store=store, deps=_deps(store))
    assert {s["verdict"] for s in week1["stages"]} == {"non_inferior"}
    next_week = datetime(2026, 12, 14, 3, 0, tzinfo=timezone.utc)
    store.ledger.clear()                                            # a new ISO week: the fake ledger starts empty
    week2 = await wr.run_week(None, now=next_week, store=store, deps=_deps(store, judge_version="v8:new"))
    assert {(s["verdict"], s["paired"]) for s in week2["stages"]} == {("baseline_set", 0)}
    store.ledger.clear()
    week3 = await wr.run_week(None, now=datetime(2026, 12, 21, 3, 0, tzinfo=timezone.utc), store=store,
                              deps=_deps(store, judge_version="v8:new", claims=3))
    assert {(s["verdict"], s["paired"]) for s in week3["stages"]} == {("non_inferior", 3)}
    t9 = next(r for r in store.pg.runs.values()
              if r["create"]["triggered_by"] == "golden_weekly:2026-W52:t9_blog:manual")
    weekly = t9["finish"]["details"]["weekly"]
    assert weekly["baseline"]["from_weekly"] == 3 and weekly["baseline"]["from_prereg"] == 0
    assert weekly["mean_baseline"] == 2 and weekly["mean_week"] == 3


@pytest.mark.asyncio
async def test_a_worse_writer_is_inferior_and_flags_the_regression(no_db):
    store = FakeStore(baseline_claims=1)
    out = await wr.run_week(None, now=MON_0300, store=store, deps=_deps(store, claims=12))
    assert {s["verdict"] for s in out["stages"]} == {"inferior"}
    assert all(r["finish"]["regression_detected"] for r in store.pg.runs.values())


@pytest.mark.asyncio
async def test_without_a_baseline_the_first_week_sets_it(no_db):
    store = FakeStore(baseline_claims=None)
    out = await wr.run_week(None, now=MON_0300, store=store, deps=_deps(store))
    assert {s["verdict"] for s in out["stages"]} == {"baseline_set"}


@pytest.mark.asyncio
async def test_a_writer_failure_is_an_error_row_never_a_verdict(no_db):
    store = FakeStore(baseline_claims=2)
    out = await wr.run_week(None, now=MON_0300, store=store, deps=_deps(store, fail_writer=("t2",)))
    t2 = next(s for s in out["stages"] if s["stage"] == "t2")
    assert t2["verdict"] == "no_result" and t2["stop_reason"] == "error"
    assert all(r["verdict"] == "error" and r["output"] is None for r in store.pg.rows if r["writer"] == "t2")


@pytest.mark.asyncio
async def test_a_judge_of_the_writer_family_refuses_the_week_at_zero_cost(no_db, monkeypatch):
    from services.writing_memory import r2

    async def refuse(writer, judge_model=None):
        raise r2.R2Refused("same family")
    monkeypatch.setattr(r2, "check_judge_family", refuse)
    store = FakeStore(baseline_claims=2)
    with pytest.raises(r2.R2Refused):
        await wr.run_week(None, now=MON_0300, store=store, deps=_deps(store))
    assert not store.ledger and not store.pg.runs


@pytest.mark.asyncio
async def test_a_sample_missing_from_the_golden_set_is_refused_at_zero_cost(no_db, monkeypatch):
    store = FakeStore(baseline_claims=2)

    async def items(set_id, writer, tenant_id):
        return []
    monkeypatch.setattr(store.pg, "items", items)
    with pytest.raises(wk.WeeklyRefused, match="not in the golden set"):
        await wr.run_week(None, now=MON_0300, store=store, deps=_deps(store))
    assert not store.ledger


def test_the_stored_claims_fit_the_details_check():
    run = wr.StageRun(wk.load_plan().stages[0], "run-1", 0.3, MON_0300, 0.1)
    item = {"item_id": "item-1", "scope": "platform", "tenant_id": None, "split": "holdout"}
    claims = [{"class": "claim.unsupported", "claim": "x" * 240, "why": "y" * 240} for _ in range(60)]
    v = SimpleNamespace(verdict="fail", score=1.0, failure_codes=[], model="m", judge_version="j", claims=claims,
                        counts={}, model_key="m", connection="c", provider_model=None, evidence_sha=None)
    row = wr.result_row(run, item, verdict="fail", output={"a": "b"}, v=v, judge_model="m")
    assert row["details"]["claims_flagged"] == 60 and row["details"]["claims_truncated"] is True
    assert len(json.dumps(row["details"]).encode("utf-8")) < 16384


# ── the job and its weekly schedule ────────────────────────────────────────────────────────────────────────────────

class FakePool:
    def __init__(self, exists=False):
        self.exists = exists

    async def fetchval(self, sql, *args):
        assert "idempotency_key" in sql
        return self.exists


@pytest.mark.asyncio
async def test_the_week_is_queued_once_from_monday_two_utc(monkeypatch):
    from services.jobs import golden_weekly_job as gj
    calls = []

    async def enqueue(pool, kind, payload, **kw):
        calls.append((kind, payload, kw))
        return "job-1", True
    monkeypatch.setattr(gj, "enqueue", enqueue)
    out: dict = {}
    await gj.tick_part(FakePool(), {gj.KIND: object()}, MON_0100, out)
    assert not calls and not out
    await gj.tick_part(FakePool(), {gj.KIND: object()}, MON_0300, out)
    assert calls[0][0] == gj.KIND and calls[0][1] == {"trigger": "schedule", "week": "2026-W50", "cap_usd": 1.0}
    assert calls[0][2]["idempotency_key"] == "golden_weekly_eval:2026-W50" and calls[0][2]["max_attempts"] == 1
    assert out[gj.KIND]["job_id"] == "job-1"
    calls.clear()
    await gj.tick_part(FakePool(exists=True), {gj.KIND: object()}, SUN_2300, {})
    assert not calls


@pytest.mark.asyncio
async def test_the_switch_off_or_an_unregistered_kind_queues_nothing(monkeypatch):
    from services.jobs import golden_weekly_job as gj

    async def enqueue(*a, **kw):
        raise AssertionError("must not queue")
    monkeypatch.setattr(gj, "enqueue", enqueue)
    await gj.tick_part(FakePool(), {}, MON_0300, {})
    monkeypatch.setattr(ws, "enabled", lambda: False)
    await gj.tick_part(FakePool(), {gj.KIND: object()}, MON_0300, {})


def test_the_kind_is_a_paid_background_run_that_blocks_a_deploy():
    from services.jobs import golden_weekly_job as gj
    from shared.jobs.registry import kinds
    from shared.llm_client import capacity
    k = kinds()[gj.KIND]
    assert k.background and k.deploy_blocking and k.max_attempts == 1 and k.concurrency == 1 and not k.monitor
    assert capacity.KIND_LINES[gj.KIND] == capacity.BULK


@pytest.mark.asyncio
async def test_the_job_refuses_a_bad_trigger_and_turns_a_refusal_into_no_retry(monkeypatch):
    from services.jobs import golden_weekly_job as gj
    from shared.jobs.registry import NonRetryable
    ctx = SimpleNamespace(payload={"trigger": "zz"}, pool=None, job_id="job-1")
    with pytest.raises(NonRetryable):
        await gj.run(ctx)

    async def refused(pool, **kw):
        raise wk.WeeklyRefused("no plan")
    monkeypatch.setattr(wr, "run_week", refused)
    with pytest.raises(NonRetryable, match="no plan"):
        await gj.run(SimpleNamespace(payload={"trigger": "schedule"}, pool=None, job_id="job-1"))


# ── the admin read ─────────────────────────────────────────────────────────────────────────────────────────────────

def _weekly_row(stage, week, verdict, cost):
    return {"run_id": f"run-{stage}-{week}", "writer": "a1", "created_at": MON_0300, "finished_at": MON_0300,
            "cost_usd": cost, "cap_usd": 0.33, "stop_reason": "completed",
            "weekly": json.dumps({"stage": stage, "week": week, "verdict": verdict, "paired": 3, "planned": 3})}


def test_runs_are_grouped_by_week_newest_first():
    runs = [wk.run_view(_weekly_row("s1", "2026-W49", "non_inferior", 0.25)),
            wk.run_view(_weekly_row("s1", "2026-W50", "inferior", 0.3)),
            wk.run_view(_weekly_row("t2", "2026-W50", "non_inferior", 0.2))]
    weeks = wk.weeks_view(runs)
    assert [w["week"] for w in weeks] == ["2026-W50", "2026-W49"] and weeks[0]["cost_usd"] == 0.5
    assert weeks[0]["runs"][0]["verdict"] == "inferior"


def test_the_weekly_endpoint_reads_settings_spend_and_runs():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from api.core.staff_authz import staff_policy
    from api.routers import admin_eval_runs as r
    from api.routers.admin import verify_admin_secret
    conn = MagicMock()

    @asynccontextmanager
    async def tx(**kw):
        yield

    async def fetch(sql, limit):
        assert sql is wk.RUNS_SQL and limit == 12
        return [_weekly_row("s1", "2026-W50", "non_inferior", 0.25)]

    async def fetchval(sql, stage, start):
        assert sql is wk.WEEK_SPEND_SQL and stage == "golden_weekly_eval"
        return 0.25
    conn.transaction = MagicMock(side_effect=lambda **kw: tx())
    conn.fetch, conn.fetchval = fetch, fetchval
    pool = MagicMock()

    @asynccontextmanager
    async def acq():
        yield conn
    pool.acquire = MagicMock(side_effect=lambda: acq())
    app = FastAPI()
    app.include_router(r.router)
    app.state.pool = pool
    app.dependency_overrides[staff_policy] = lambda: None
    app.dependency_overrides[verify_admin_secret] = lambda: None
    body = TestClient(app).get("/admin/writing-memory/eval-runs/weekly?limit=12").json()
    assert body["settings"] == {"enabled": True, "cap_usd": 1.0, "items_per_stage": 3, "margin_claims": 4.0}
    assert body["this_week"]["spent_usd"] == 0.25 and body["this_week"]["left_usd"] == 0.75
    assert body["weeks"][0]["runs"][0]["stage"] == "s1"
    assert TestClient(app).get("/admin/writing-memory/eval-runs/weekly?limit=500").status_code == 422


def test_the_weekly_read_is_a_lab_read_and_never_writes():
    from api.core.staff_authz import POLICY
    rule = POLICY[("GET", "/admin/writing-memory/eval-runs/weekly")]
    assert "lab.read" in repr(rule)
    for sql in (wk.RUNS_SQL, wk.WEEK_SPEND_SQL, wr.PREREG_RUN_SQL, wr.RESULT_ROWS_SQL, wr.WEEKLY_FIRST_SQL):
        up = sql.upper()
        assert "INSERT" not in up and "UPDATE " not in up and "DELETE" not in up
