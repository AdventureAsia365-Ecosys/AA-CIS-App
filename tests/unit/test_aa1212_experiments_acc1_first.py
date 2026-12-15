"""AA-1212 (tech lead S305, 05/12/2026; reverses the S303 pin) — experiment and judge runs follow the pipeline design:
GPT-6 Luna on Bedrock acc1 first. New runs default to gpt-6-luna@acc1; a recorded run keeps the instrument it recorded
(the S279 R1 votes, the S281-S285 fire reports, the AA-1048 two-step registrations, the W5 pinned chain), and the OpenAI
API twin can still be named explicitly. Every vote, hash and registration here is invented; no model is called."""
import hashlib
import json

import pytest

from services.ground_truth import fresh_pool as fp
from services.ground_truth import instrument_eval as ev
from services.ground_truth import r1
from services.ground_truth import r1_fire as rf
from services.ground_truth import two_step as ts
from services.quality import claim_shadow as cs
from services.writer_proof import instrument as wi

ACC1 = "gpt-6-luna@acc1"
TWIN = "@".join(r1.RECORDED_CANDIDATE)             # the OpenAI API twin the stored records ran on


def _h(n: int) -> str:
    return hashlib.sha256(f"invented-aa1212-{n}".encode()).hexdigest()


# ── the defaults of new runs ──────────────────────────────────────────────────────────────────────────────────────


def test_every_experiment_default_is_gpt_6_luna_on_acc1():
    assert r1.EXPERIMENT_CANDIDATE == ("gpt-6-luna", "acc1") and r1.DEFAULT_CANDIDATES[0] == r1.EXPERIMENT_CANDIDATE
    assert ev.DEFAULT_CANDIDATE == ACC1 and ev.R1_INSTRUMENT == f"{ACC1}:extraction"
    assert fp.FIRE_CANDIDATE == r1.EXPERIMENT_CANDIDATE and fp.FIRE_INSTRUMENT == f"{ACC1}:extraction"
    assert rf.instrument().id == f"{ACC1}:extraction"
    assert cs.DEFAULT_INSTRUMENT.id == f"{ACC1}:extraction"
    assert "openai" not in ev.DEFAULT_CANDIDATE and "openai" not in fp.FIRE_INSTRUMENT


def test_the_twin_stays_priced_and_can_still_be_named():
    assert r1.PRICES[r1.RECORDED_CANDIDATE[0]] == r1.PRICES["gpt-6-luna"]
    inst = r1.instruments([r1.RECORDED_CANDIDATE], ["entailment"])[0]
    assert inst.id == f"{TWIN}:entailment"
    assert ev.RECORDED_R1_INSTRUMENTS == (f"{TWIN}:extraction",)


def test_the_instrument_eval_cli_defaults_to_acc1_and_takes_an_explicit_twin():
    a = ev.parser().parse_args(["run", "--pool", "p.jsonl"])
    assert a.candidate == ACC1 and ev._instrument(a).id == f"{ACC1}:entailment#{ev.DEFAULT_PROMPT}"
    a = ev.parser().parse_args(["run", "--pool", "p.jsonl", "--candidate", TWIN])
    assert ev._instrument(a).id == f"{TWIN}:entailment#{ev.DEFAULT_PROMPT}"


# ── recorded votes still read ─────────────────────────────────────────────────────────────────────────────────────


def test_a_recorded_r1_log_reads_without_a_flag_and_names_the_instrument_read():
    log = "VOTES " + json.dumps({"instrument": f"{TWIN}:extraction", "votes": {"0a0a": "110"}}) + "\n"
    assert ev.read_votes_of(log) == (f"{TWIN}:extraction", {"0a0a": [True, True, False]})
    # an explicit instrument reads that one only
    with pytest.raises(ev.EvalRefused, match="no votes of gpt-6-luna@acc1:extraction in"):
        ev.read_votes(log, f"{ACC1}:extraction")


def test_a_file_with_both_instruments_reads_the_new_default_first():
    text = ("VOTES " + json.dumps({"instrument": f"{TWIN}:extraction", "votes": {"0a0a": "000"}}) + "\nVOTES "
            + json.dumps({"instrument": f"{ACC1}:extraction", "votes": {"0a0a": "111"}}) + "\n")
    assert ev.read_votes_of(text)[0] == f"{ACC1}:extraction" and ev.read_votes(text) == {"0a0a": [True] * 3}
    assert ev.read_votes(text, f"{TWIN}:extraction") == {"0a0a": [False] * 3}


def test_a_recorded_fire_report_reads_without_a_flag():
    rep = json.dumps({"kind": "r1_fire", "votes": {f"{TWIN}:extraction": {_h(1): [True, None, True]}}})
    assert fp.read_fire_votes_of(rep) == (f"{TWIN}:extraction", {_h(1): [True, None, True]})
    new = json.dumps({"votes": {fp.FIRE_INSTRUMENT: {_h(2): [False] * 3}, f"{TWIN}:extraction": {_h(2): [True] * 3}}})
    assert fp.read_fire_votes_of(new) == (fp.FIRE_INSTRUMENT, {_h(2): [False] * 3})
    with pytest.raises(fp.PoolRefused):
        fp.read_fire_votes(rep, fp.FIRE_INSTRUMENT)


def test_the_sample_manifest_records_the_instrument_it_read(tmp_path, capsys):
    path = tmp_path / "eligible.jsonl"
    lines = [{"claim_hash": _h(k), "writer": "t2", "content_sha256": "c" * 64, "field": "itineraries",
              "claim_text": f"An invented sentence about the Orrin valley, number {k}.", "source_text": "Day 1."}
             for k in range(4)]
    path.write_text("".join(json.dumps(e) + "\n" for e in lines), encoding="utf-8")
    man = tmp_path / "eligible.json"
    man.write_text(json.dumps({"eligible_sha256": fp._sha(path.read_text(encoding="utf-8"))}), encoding="utf-8")
    votes = tmp_path / "votes.json"
    votes.write_text(json.dumps({"votes": {f"{TWIN}:extraction": {_h(k): [True] * 3 for k in range(4)}}}),
                     encoding="utf-8")
    out = tmp_path / "sample"
    assert fp.main(["sample", "--eligible", str(path), "--manifest", str(man), "--votes", str(votes), "--size", "2",
                    "--out-dir", str(out)]) == 0
    rep = json.loads(capsys.readouterr().out)
    assert rep["instrument"] == f"{TWIN}:extraction" and rep["claims"] == 2
    assert json.loads((out / "sample-manifest.json").read_text())["instrument"] == f"{TWIN}:extraction"


# ── registered runs keep their instrument ─────────────────────────────────────────────────────────────────────────


def test_a_two_step_run_takes_the_registered_candidate_else_acc1():
    assert ts.run_candidate(None, {"candidate": TWIN}) == TWIN                      # v5-v7 keep what they registered
    assert ts.run_candidate(None, {}) == ACC1                                      # a registration without one
    assert ts.run_candidate("llama4-maverick@acc2", {"candidate": TWIN}) == "llama4-maverick@acc2"
    v7 = ts.load_preregistration(ts.step_set("v7").preregistration)
    assert ts.run_candidate(None, v7) == v7["candidate"]
    assert ts.parser().parse_args(["run", "--pool", "p.jsonl"]).candidate is None


def test_the_w5_pinned_chain_fires_on_its_registered_candidate_not_the_new_default():
    p = wi.pinned("aa1048-two-step-v7")
    fire = wi.fire_instrument(p)
    assert (fire.model_key, fire.connection) == (p.model_key, p.connection) and fire.mode == "extraction"
    assert wi.fire_instrument(p).id == fire.id == wi.instruments(p)["fire"].id
    assert fire.id != fp.FIRE_INSTRUMENT                                           # new fires run on acc1
