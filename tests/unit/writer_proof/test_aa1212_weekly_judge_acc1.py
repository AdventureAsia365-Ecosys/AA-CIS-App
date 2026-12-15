"""AA-1212 (tech lead S313) — the weekly golden eval's judge follows the pipeline route: the route sibling
`aa1048-two-step-v7-acc1` runs the v7 registration (same file and sha, step prompts, fire prompt, votes) on GPT-6 Luna
on Bedrock acc1, and the weekly plan names it. v7 itself and every record that names the OpenAI API twin stay as they
were. Invented text only; every call goes to a fake caller (no model, no DB)."""
from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest

from services.ground_truth import r1
from services.ground_truth import two_step as ts
from services.writer_proof import instrument as wi
from services.writer_proof import prereg as pr
from services.writer_proof import weekly as wk
from services.writing_memory import config as cfg
from services.writing_memory import eval_judge as ej
from services.writing_memory import r2

V7 = "aa1048-two-step-v7"
SIB = "aa1048-two-step-v7-acc1"
ACC1_MODEL, ACC1_CONN = "gpt-6-luna", "acc1"
TWIN = r1.RECORDED_CANDIDATE
SOURCE = "Day 1: we row to the Velmar reed island and walk the old salt road."
BAD = "The rowing trip includes a free picnic on the reed island."
OUTPUT = (f"SEO TITLE:\nVelmar reed island by boat\n\nBODY:\nWe row to the Velmar reed island. {BAD}\n"
          "Then we walk the old salt road together.")


# ── the sibling ─────────────────────────────────────────────────────────────────────────────────────────────────────


def test_the_sibling_is_v7_on_acc1():
    v7, sib = wi.pinned(V7), wi.pinned(SIB)
    assert (sib.model_key, sib.connection) == (ACC1_MODEL, ACC1_CONN) == r1.EXPERIMENT_CANDIDATE
    assert (v7.model_key, v7.connection) == TWIN                                    # the record stays the twin
    assert (sib.step_set, sib.votes, sib.tags, sib.registration_sha256) == (
        v7.step_set, v7.votes, v7.tags, v7.registration_sha256)
    assert wi.SIBLINGS[SIB][0] == V7 and SIB in wi.PINNED and wi.PINNED[SIB] == wi.PINNED[V7]
    assert wi.ADVISORY[SIB] == wi.ADVISORY[V7] and wi.FIRE_SHARE[SIB] == wi.FIRE_SHARE[V7]
    # a new judge version: no v7 row pairs with a sibling row
    assert sib.judge_version.startswith(f"{SIB}:") and sib.judge_version != v7.judge_version
    assert sib.judge_version.split(":")[1] == v7.judge_version.split(":")[1]       # same tags and votes


def test_the_sibling_fires_and_steps_on_acc1():
    insts = wi.instruments(wi.pinned(SIB))
    assert {(i.model_key, i.connection) for i in insts.values()} == {(ACC1_MODEL, ACC1_CONN)}
    assert insts["fire"].mode == "extraction" and insts["fire"].prompt_version.tag == wi.pinned(V7).tags["fire"]
    assert wi.fire_instrument(wi.pinned(SIB)).id == f"{ACC1_MODEL}@{ACC1_CONN}:extraction"
    with pytest.raises(wi.InstrumentRefused, match="name the pinned instrument"):
        wi.fire_instrument()                                   # two pinned ids: the caller names one


def test_the_v7_registration_file_is_unchanged():
    sset = ts.step_set("v7")
    assert ts.file_sha256(sset.preregistration) == sset.prereg_sha256
    reg = json.loads(sset.preregistration.read_text(encoding="utf-8"))
    assert reg["id"] == V7 and reg["candidate"] == "@".join(TWIN)


def test_a_sibling_whose_registration_id_is_wrong_is_refused(monkeypatch):
    monkeypatch.setitem(wi.SIBLINGS, SIB, ("zz-other-registration", f"{ACC1_MODEL}@{ACC1_CONN}"))
    wi.pinned.cache_clear()
    try:
        with pytest.raises(wi.InstrumentRefused, match="registration id"):
            wi.pinned(SIB)
    finally:
        wi.pinned.cache_clear()


def test_a_sibling_on_an_unpriced_model_is_refused(monkeypatch):
    monkeypatch.setitem(wi.SIBLINGS, SIB, (V7, "zz-unpriced@acc1"))
    wi.pinned.cache_clear()
    try:
        with pytest.raises(wi.InstrumentRefused, match=SIB):
            wi.pinned(SIB)
    finally:
        wi.pinned.cache_clear()


# ── judge blocks ────────────────────────────────────────────────────────────────────────────────────────────────────


def test_judge_problems_accept_the_sibling_on_acc1_only():
    ok = {"model_key": ACC1_MODEL, "connection": ACC1_CONN, "instrument": SIB, "advisory": True}
    assert wi.judge_problems(ok) == []
    assert any("must name it" in p for p in wi.judge_problems({**ok, "model_key": TWIN[0], "connection": TWIN[1]}))
    assert any("advisory only" in p for p in wi.judge_problems({**ok, "advisory": None}))
    # v7 still validates on the twin
    assert wi.judge_problems({"model_key": TWIN[0], "connection": TWIN[1], "instrument": V7, "advisory": True}) == []


def test_the_weekly_plan_loads_with_the_sibling_judge():
    plan = wk.load_plan()
    assert (plan.instrument, plan.model_key, plan.connection) == (SIB, ACC1_MODEL, ACC1_CONN)
    raw = json.loads(wk.PLAN_PATH.read_text(encoding="utf-8"))
    assert "openai" not in json.dumps(raw["judge"])


def test_a_weekly_plan_still_naming_the_twin_for_the_sibling_is_refused(tmp_path):
    raw = json.loads(wk.PLAN_PATH.read_text(encoding="utf-8"))
    raw["judge"] = {"instrument": SIB, "model_key": TWIN[0], "connection": TWIN[1]}
    p = tmp_path / "plan.json"
    p.write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(wk.WeeklyRefused, match="must name it"):
        wk.load_plan(p)


def test_v7_records_still_load():
    pre = pr.load("w5-null-t9-blog-v7")
    assert pre.registered and pre.doc["judge"]["instrument"] == V7
    assert (pre.doc["judge"]["model_key"], pre.doc["judge"]["connection"]) == TWIN
    assert wi.judge_problems(pre.doc["judge"]) == []


def test_the_sibling_prices_like_v7():
    assert r1.PRICES[ACC1_MODEL] == r1.PRICES[TWIN[0]]
    assert wi.FIRE_SHARE.get(wi.pinned(SIB).id) is wi.FIRE_SHARE[V7]            # price.py reads it by instrument id


def test_r2_config_validates_with_the_sibling():
    conf = r2.R2Config(writer="t9_blog", cap_usd=4.0, eval_split="gate", sample_ids=["s-100"], prereg_id="w5-null-zz",
                       prereg_sha256="a" * 64, prereg_workflow="null", prereg_arm="B", judge_model=ACC1_MODEL,
                       judge_connection=ACC1_CONN, judge_instrument=SIB, log_stage=cfg.W5_STAGE)
    conf.validate()
    assert wi.judge_fn(conf).keywords["instrument"] == SIB


# ── one output through a fake acc1 caller ───────────────────────────────────────────────────────────────────────────


def _resp(payload: dict, *, account: str = ACC1_CONN):
    # A Bedrock reply: the connection key is stored as the satellite account, connection_key stays empty.
    return SimpleNamespace(content=json.dumps(payload), model_used=ACC1_MODEL, connection_key=None,
                           satellite_account=account, cost_usd=0.0004, input_tokens=900, output_tokens=90,
                           provider="bedrock", stop_reason="end_turn")


def _caller(account: str = ACC1_CONN):
    seen = []

    def call(inst, system, user, schema):
        seen.append((inst.model_key, inst.connection))
        if inst.mode == "extraction":
            return _resp({"claims": [{"quote": BAD, "class": "zz", "why": "x"}] if BAD in user else []},
                         account=account)
        if inst.prompt.endswith("c"):
            new = "free picnic" in user
            return _resp({"kind": "new_claim" if new else "restatement",
                          "new_specifics": ["free picnic"] if new else [], "why": "x"}, account=account)
        return _resp({"verdict": "unsupported", "quote": "", "why": "the source names no picnic"}, account=account)
    call.seen = seen
    return call


def _judge(caller):
    async def spend(pool, run_id, stages):
        return 0.0

    async def log(resp, inst, signal, parsed, error):
        return None
    return asyncio.run(wi.judge_output(None, writer="t9_blog", source_text=SOURCE, output_text=OUTPUT,
                                       run_id="run-zz", item_id="item-zz", arm="candidate", instrument=SIB,
                                       cap_usd=1.0, stages=(wk.WEEKLY_STAGE,), caller=caller, spend=spend, log=log))


def test_the_sibling_judges_an_output_on_acc1():
    caller = _caller()
    v = _judge(caller)
    assert v.verdict == "fail" and len(v.claims) == 1 and v.claims[0]["claim"] == BAD
    assert set(caller.seen) == {(ACC1_MODEL, ACC1_CONN)}
    assert (v.model_key, v.connection) == (ACC1_MODEL, ACC1_CONN) and v.judge_version == wi.pinned(SIB).judge_version
    assert r2.row_judge_version(v, ACC1_MODEL) == f"{wi.pinned(SIB).judge_version}@{ACC1_MODEL}"


def test_a_reply_from_another_connection_is_not_a_vote():
    with pytest.raises(ej.JudgeIdentityMismatch, match="pinned to gpt-6-luna@acc1"):
        _judge(_caller(account="acc3"))
