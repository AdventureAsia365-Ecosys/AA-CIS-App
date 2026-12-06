"""AA-782 — the T9 blog writer A/B script (scripts/aa782/blog_writer_ab.py), offline: the panel label rule, the
pre-registered verdict, the writer request's parity with generate.write_content, the paid calls' ledger rows (stage
adhoc_aa782, role writer / judge, eval label bound, pinned models) and the run loop (spend stop, resume, no text in
the output). Every model call is a fake; nothing reaches AWS or a database. Fixture texts are invented."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts.aa782 import blog_writer_ab as ab

SIDS = ab.PREREG["sample_ids"]


def _rec(labels, *, held=False, usd=0.02, error=None, conflict=False):
    if error:
        return {"error": error, "writer_usd": usd}
    votes = {lens: {"label": lab, "overall": 7.0, "classes": []} for lens, lab in zip(ab.PREREG["lenses"], labels)}
    return {"output": {"content_text": "invented"}, "held": held, "writer_usd": usd, "votes": votes,
            "family_conflict": conflict}


def _pairs(a_labels, b_labels, *, a_held=False, b_held=False, a_usd=0.08, b_usd=0.03):
    return {sid: {"outputs": {"A": _rec(a_labels, held=a_held, usd=a_usd),
                              "B": _rec(b_labels, held=b_held, usd=b_usd)}, "done": True} for sid in SIDS}


# ── the panel label rule ───────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("votes,label", [
    (["light", "light", "light", "heavy"], "light"),
    (["as_is", "light", "heavy", "heavy"], "heavy"),          # 2-2 tie: the stricter side
    (["as_is", "as_is", "as_is", "light"], "as_is"),
    (["as_is", "as_is", "light", "reject"], "light"),         # as_is needs 3 of 4
    (["light", "heavy", "reject", "reject"], "reject"),       # 2-2 between heavy-or-better and reject
    (["light", "light", "heavy", "reject"], "heavy"),
    (["light", "light", "heavy"], "light"),                   # 3 votes: a majority is 2
    (["light", "light"], None),                               # fewer than min_lenses
    (["light", "bogus", "light", "heavy"], "light"),           # an unknown label is not a vote
])
def test_panel_label(votes, label):
    assert ab.panel_label(votes) == label


def test_the_panel_module_takes_the_lens_floor_and_the_token_rate():
    from services.writer_proof import blog_panel as bp
    assert bp.panel_label(["light", "light"], 2) == "light" and bp.panel_label(["light", "light"], 3) is None
    assert ab.panel_label(["light", "light"]) is None                       # PREREG min_lenses = 3
    quote = lambda t_in, t_out: t_in + t_out                                # noqa: E731
    assert bp.reserve_usd(quote, 400, 10, chars_per_token=4.0, retry=False) == 110.0
    assert ab.reserve_usd(quote, 300, 10, retry=False) == 300 / ab.CHARS_PER_TOKEN + 10
    assert ab.LENS_SCHEMA is bp.LENS_SCHEMA and ab.parse_vote is bp.parse_vote


def test_judge_order_is_seeded_and_mixes_the_arms():
    order = ab.judge_order("run1", SIDS[0], ab.ARMS, ab.PREREG["lenses"])
    assert sorted(order) == sorted((a, lens) for a in ab.ARMS for lens in ab.PREREG["lenses"])
    assert order == ab.judge_order("run1", SIDS[0], ab.ARMS, ab.PREREG["lenses"])
    assert [a for a, _ in order] != ["A"] * 4 + ["B"] * 4


def test_parse_vote():
    from services.writing_memory import eval_judge as ej
    known = ej.JUDGE_CLASSES[0]
    v = ab.parse_vote(json.dumps({"label": "light", "overall": 12, "failure_classes": [known, "not.a.class"]}))
    assert v == {"label": "light", "overall": 10.0, "classes": [known]}
    for bad in ('{"label": "fine", "overall": 5, "failure_classes": []}', '[1]',
                '{"label": "light", "overall": "x", "failure_classes": []}'):
        with pytest.raises(ValueError):
            ab.parse_vote(bad)


def test_lens_prompt_names_the_lens_and_the_policy_rubric():
    from services.writing_memory import eval_judge as ej
    p = ab.lens_system_prompt("client")
    assert ab.LENS_BRIEFS["client"] in p and ej.LABEL_RUBRIC["pass"] in p
    assert all(lab in p for lab in ab.LABELS)


# ── the pre-registered verdict ─────────────────────────────────────────────────────────────────────────────────────

def test_decide_proposes_a_route_change_when_every_criterion_holds():
    out = ab.decide(_pairs(["light"] * 4, ["light"] * 4, b_held=False))
    assert out["verdict"] == "propose_route_change" and not out["invalid_reasons"]
    assert out["arms"]["B"]["light"] == 8 and out["criteria"]["blog_cost"]["ok"]


def test_decide_held_margin_is_one():
    pairs = _pairs(["light"] * 4, ["light"] * 4)
    pairs[SIDS[0]]["outputs"]["B"]["held"] = True
    assert ab.decide(pairs)["verdict"] == "propose_route_change"
    pairs[SIDS[1]]["outputs"]["B"]["held"] = True
    out = ab.decide(pairs)
    assert out["verdict"] == "no_go" and not out["criteria"]["held"]["ok"]


def test_decide_no_go_on_fewer_light_or_dear_blogs():
    fewer = _pairs(["light"] * 4, ["heavy"] * 4)
    assert ab.decide(fewer)["verdict"] == "no_go"
    dear = _pairs(["light"] * 4, ["light"] * 4, b_usd=0.07)
    out = ab.decide(dear)
    assert out["verdict"] == "no_go" and not out["criteria"]["blog_cost"]["ok"]


def test_a_write_error_is_held_and_not_light():
    pairs = _pairs(["light"] * 4, ["light"] * 4)
    pairs[SIDS[0]]["outputs"]["B"] = _rec([], error="unparsable envelope", usd=0.03)
    out = ab.decide(pairs)
    assert out["arms"]["B"]["light"] == 7 and out["arms"]["B"]["held"] == 1 and out["arms"]["B"]["write_errors"] == 1
    assert out["verdict"] == "no_go"                              # light(B) 7 < light(A) 8


def test_all_gateway_write_errors_never_propose_a_route_change():
    """A switched-off stage or a tripped cap fails every write at 0 USD: the run is invalid, never a cheap win."""
    pairs = {sid: {"outputs": {arm: _rec([], error="gateway: LLMStageDisabled", usd=0.0) for arm in ab.ARMS}}
             for sid in SIDS}
    out = ab.decide(pairs)
    assert out["verdict"] == "invalid" and len(out["invalid_reasons"]) == 16
    assert out["arms"]["B"]["writer_usd_mean"] is None and out["arms"]["B"]["produced"] == 0
    assert out["arms"]["B"]["gateway_errors"] == 8 and not out["criteria"]["blog_cost"]["ok"]


def test_a_partial_gateway_outage_does_not_pull_the_blog_cost_down():
    pairs = _pairs(["light"] * 4, ["light"] * 4, b_usd=0.05)
    pairs[SIDS[0]]["outputs"]["B"] = _rec([], error="gateway: LLMRunCapExceeded", usd=0.0)
    out = ab.decide(pairs)
    assert out["arms"]["B"]["writer_usd_mean"] == pytest.approx(0.05) and out["arms"]["B"]["produced"] == 7
    assert out["verdict"] == "invalid" and "write failed at the gateway" in out["invalid_reasons"][0]


def test_a_draft_the_panel_cannot_read_is_reject_and_held():
    pairs = _pairs(["light"] * 4, ["light"] * 4)
    rec = pairs[SIDS[0]]["outputs"]["B"]
    rec.pop("votes")
    rec["panel_error"] = ab.PANEL_OVER_CAP
    out = ab.decide(pairs)
    assert ab.PREREG["panel_unreadable"] == "reject_held"
    assert out["arms"]["B"]["panel_unreadable"] == 1 and out["arms"]["B"]["held"] == 1
    assert out["arms"]["B"]["labels"]["reject"] == 1 and out["arms"]["B"]["writer_usd_mean"] is not None
    assert not out["invalid_reasons"] and out["verdict"] == "no_go"   # light(B) 7 < light(A) 8


def test_decide_invalid_on_a_missing_pair_few_votes_or_a_family_conflict():
    pairs = _pairs(["light"] * 4, ["light"] * 4)
    del pairs[SIDS[2]]
    assert ab.decide(pairs)["verdict"] == "invalid"
    pairs = _pairs(["light"] * 4, ["light"] * 2)
    assert "fewer than" in ab.decide(pairs)["invalid_reasons"][0]
    pairs = _pairs(["light"] * 4, ["light"] * 4)
    pairs[SIDS[0]]["outputs"]["B"]["family_conflict"] = True
    assert ab.decide(pairs)["verdict"] == "invalid"


def test_reserve_and_projection():
    quote = lambda t_in, t_out: t_in * 1e-6 + t_out * 1e-5          # noqa: E731
    r = ab.reserve_usd(quote, 3000, 1000)
    assert r == pytest.approx((1000 * 1e-6 + 1000 * 1e-5) + (1000 * 1e-6 + 2000 * 1e-5))
    assert ab.reserve_usd(quote, 3000, 1000, retry=False) == pytest.approx(1000 * 1e-6 + 1000 * 1e-5)
    assert ab.pair_reserve({"A": 0.1, "B": 0.05}, 0.01) == pytest.approx(0.15 + 8 * 0.01)
    assert ab.project_cost(0.03, {"writer_calls_mean": 2.0}) == 0.06
    assert ab.project_cost(None, {"writer_calls_mean": 2.0}) is None


def test_public_pair_carries_no_text():
    pair = _pairs(["light"] * 4, ["heavy"] * 4)[SIDS[0]]
    pair["outputs"]["A"]["output"]["content_text"] = "INVENTED-BLOG-BODY"
    out = json.dumps(ab.public_pair(SIDS[0], pair))
    assert "INVENTED-BLOG-BODY" not in out and '"label": "light"' in out


def test_prereg_values():
    p = ab.PREREG
    assert len(p["sample_ids"]) == 8 and len(set(p["sample_ids"])) == 8
    assert p["arms"]["A"]["model_key"] == "sonnet-5-5" and p["arms"]["B"]["model_key"] == "haiku-5-5"
    assert p["cap_usd"] == 1.50 and p["criteria"] == {"light_margin": 0, "held_margin": 1, "blog_cost_usd_max": 0.06}
    assert ab.writer_priorities("haiku-5-5") == {"haiku-5-5": {"anthropic-direct": ab.PRIORITY_FIRST}}


def test_writer_deployment_puts_the_first_connection_ahead_of_the_registry_order():
    rows = [{"connection_key": "bedrock-serving", "priority": 10, "enabled": True},
            {"connection_key": "anthropic-direct", "priority": 100, "enabled": True},
            {"connection_key": "bedrock-fallback", "priority": 20, "enabled": True}]
    assert ab.writer_deployment(rows)["connection_key"] == "anthropic-direct"
    rows[1]["enabled"] = False
    assert ab.writer_deployment(rows)["connection_key"] == "bedrock-serving"
    assert ab.writer_deployment([]) is None


# ── the writer request: byte parity with production's attempt 1 ────────────────────────────────────────────────────

CTX = {
    "channel": "blog", "goal": "promotion", "atom_text": "Day 2: a boat crossing of Lake Ombrel to the island chapel.",
    "brand_audience": {"brand_name": "Lantern Trails", "customer_segment": "couples"},
    "chosen": {"name": "Island calm", "formula_fit": "PAS", "why_it_works": "A quiet day.",
               "best_final_style": "Warm and plain."},
    "cta": "Write to Lantern Trails to plan your days on the lake.", "destination": "Ombrel",
    "writer_trip_name": "Ombrel Lakes in 8 days", "scope": "days 2-3", "keyword": "lake ombrel boat crossing",
    "route_segments": [["atom-1", "Day 2: a boat crossing of Lake Ombrel to the island chapel."]],
    "facts_text": "", "search_questions": ["Is the boat crossing included?"],
}


def _kw():
    from services.writing_memory import eval_writers as ew
    return ew.t9_kwargs(CTX, tenant_id=None, view=None)


def test_writer_request_matches_write_content(monkeypatch):
    from services.acp_content_writing import generate as g
    seen = {}

    def fake_full(request, channel, **_):
        seen["req"] = request
        body = json.dumps({"seo_title": "t", "meta_description": "m", "slug": "s", "body": "b"})
        return SimpleNamespace(content=body), 0.0

    monkeypatch.setattr(g, "_generate_full", fake_full)
    g.write_content(**_kw())
    mine = ab.writer_request(_kw(), "haiku-5-5")
    prod = seen["req"]
    assert (mine.system_prompt, mine.user_prompt, mine.stage, mine.max_tokens, mine.temperature) == (
        prod.system_prompt, prod.user_prompt, prod.stage, prod.max_tokens, prod.temperature)
    assert prod.model_tier is None and mine.model_tier == "haiku-5-5" and mine.stage == "t9_write"


# ── the paid calls (fakes) ─────────────────────────────────────────────────────────────────────────────────────────

def _resp(content, model, connection, cost=0.01):
    return SimpleNamespace(content=content, model_used=model, connection_key=connection, cost_usd=cost,
                           input_tokens=100, output_tokens=50, stop_reason="end_turn", satellite_account=None,
                           fallback_used=False, provider="anthropic")


@pytest.fixture
def ledger(monkeypatch):
    from shared.llm_client import call_log, client
    rows, calls = [], []

    async def fake_record(pool, **kw):
        rows.append({**kw, "_label": call_log.eval_label()})

    async def fake_unusable(resp, **kw):
        rows.append({**kw, "_unusable": True, "_label": call_log.eval_label()})

    class FakeClient:
        reply = None

        def generate(self, request):
            from shared.llm_client import deployments
            calls.append({"request": request, "label": call_log.eval_label(),
                          "priority": deployments._priority_override.get()})
            return FakeClient.reply

    monkeypatch.setattr(call_log, "record_call_with_pool", fake_record)
    monkeypatch.setattr(call_log, "record_unusable", fake_unusable)
    monkeypatch.setattr(client, "LLMClient", FakeClient)
    return SimpleNamespace(rows=rows, calls=calls, client=FakeClient)


def test_write_logs_one_writer_row_under_the_adhoc_stage(ledger):
    envelope = json.dumps({"seo_title": "Lake days", "meta_description": "m", "slug": "lake-days", "body": "Body."})
    ledger.client.reply = _resp(envelope, "haiku-5-5", "anthropic-direct", cost=0.02)
    rec = asyncio.run(ab._write(None, _kw(), model_key="haiku-5-5", run="r1:t9b-006:B:write",
                                signal={"arm": "B"}))
    assert rec["output"]["content_text"] == "Body." and rec["writer_usd"] == 0.02
    call = ledger.calls[0]
    assert call["request"].model_tier == "haiku-5-5" and call["request"].stage == "t9_write"
    assert call["label"] == ("adhoc_aa782", "r1:t9b-006:B:write")
    assert call["priority"] == ab.writer_priorities("haiku-5-5")
    row = ledger.rows[0]
    assert row["stage"] == "adhoc_aa782" and row["role"] == "writer" and row["connection_key"] == "anthropic-direct"
    assert row["quality_signal"]["real_stage"] == "t9_write" and row["_label"] == ("adhoc_aa782", "r1:t9b-006:B:write")


def test_write_unparsable_envelope_is_a_billed_write_error(ledger):
    ledger.client.reply = _resp("not json at all", "haiku-5-5", "anthropic-direct")
    rec = asyncio.run(ab._write(None, _kw(), model_key="haiku-5-5", run="r1:x:B:write", signal={}))
    assert rec["error"] == "unparsable envelope" and "output" not in rec
    assert ledger.rows[0]["_unusable"] and ledger.rows[0]["role"] == "writer"


def _view():
    from services.writing_memory import eval_judge as ej
    return ej.EvidenceView(source="SEED: invented", output="BODY: invented", sha="a" * 64)


def test_lens_call_logs_a_judge_row_and_refuses_another_judge(ledger):
    vote = json.dumps({"label": "heavy", "overall": 5, "failure_classes": []})
    ledger.client.reply = _resp(vote, "gpt-6-luna", "acc1", cost=0.001)
    got = asyncio.run(ab._lens_call(None, _view(), "editor", run="r1:x:A:panel", signal={}))
    assert got["label"] == "heavy" and got["cost_usd"] == 0.001
    req = ledger.calls[0]["request"]
    assert req.stage == "adhoc_aa782" and req.role == "judge" and req.model_tier == "gpt-6-luna"
    assert ledger.calls[0]["priority"] == {"gpt-6-luna": {"acc1": ab.PRIORITY_FIRST}}
    assert ledger.rows[0]["role"] == "judge" and ledger.rows[0]["stage"] == "adhoc_aa782"
    # the gateway's fallback (another account, or the OpenAI API twin) answered: billed, never a vote
    for model, connection in (("gpt-6-luna", "acc3"), ("gpt-6-luna-openai", "openai-direct")):
        ledger.client.reply = _resp(vote, model, connection)
        assert asyncio.run(ab._lens_call(None, _view(), "editor", run="r1:x:A:panel", signal={}))["error"] == \
            "judge identity mismatch"


def test_the_panel_judge_is_the_experiment_candidate():
    """Tech lead S305 (AA-1212): experiment and judge runs on GPT-6 Luna on the Bedrock serving account first, the
    OpenAI API twin only as the gateway's fallback."""
    from services.ground_truth import r1
    j = ab.PREREG["judge"]
    assert (j["model_key"], j["connection"]) == r1.EXPERIMENT_CANDIDATE


def test_gateway_errors_and_raises_return_a_gateway_error(ledger, monkeypatch):
    from shared.llm_client import client

    class Refusing:
        def generate(self, request):
            raise RuntimeError("stage switched off")

    monkeypatch.setattr(client, "LLMClient", Refusing)
    rec = asyncio.run(ab._write(None, _kw(), model_key="haiku-5-5", run="r1:x:B:write", signal={}))
    assert ab.gateway_error(rec) and rec["writer_usd"] == 0.0 and "output" not in rec
    vote = asyncio.run(ab._lens_call(None, _view(), "editor", run="r1:x:A:panel", signal={}))
    assert ab.gateway_error(vote) and ledger.rows == []


# ── the run loop (fakes) ───────────────────────────────────────────────────────────────────────────────────────────

PLAN = {"reserve": {"pair_usd": 0.3, "writer_usd": {"A": 0.15, "B": 0.05}, "judge_call_usd": 0.01}}


@pytest.fixture
def loop(monkeypatch):
    from services.writing_memory import eval_judge as ej
    spend = {"usd": 0.0}
    calls = {"write": [], "lens": []}

    async def fake_spend(pool):
        return spend["usd"]

    async def fake_kwargs(pool, item, views):
        return {}

    async def fake_write(pool, kw, *, model_key, run, signal):
        calls["write"].append(run)
        spend["usd"] += 0.05
        return {"model": model_key, "connection": "anthropic-direct", "writer_usd": 0.05,
                "output": {"content_text": "INVENTED-BLOG-BODY"}}

    async def fake_lens(pool, view, lens, *, run, signal):
        calls["lens"].append((run, lens))
        spend["usd"] += 0.001
        return {"label": "light", "overall": 7.0, "classes": [], "cost_usd": 0.001}

    monkeypatch.setattr(ab, "ledger_spend", fake_spend)
    monkeypatch.setattr(ab, "admin_cap_usd", lambda: None)
    monkeypatch.setattr(ab, "writer_kwargs", fake_kwargs)
    monkeypatch.setattr(ab, "_write", fake_write)
    monkeypatch.setattr(ab, "_lens_call", fake_lens)
    monkeypatch.setattr(ab, "_gate", lambda item, rec: rec.update(held=False))
    monkeypatch.setattr(ab, "_family", lambda rec: rec.update(family_conflict=False))
    monkeypatch.setattr(ej, "evidence_view", lambda *a, **k: _view())
    ctx = {"items": {s: {"input": {}} for s in SIDS}, "gs": {"shared_inputs": {}}, "views": {}}
    return SimpleNamespace(spend=spend, calls=calls, ctx=ctx)


def test_run_writes_and_judges_every_pair(loop, tmp_path, capsys):
    state = ab.new_state()
    stop = asyncio.run(ab.run_pairs(None, loop.ctx, PLAN, state, cap=1.5, path=str(tmp_path / "s.json"),
                                    max_pairs=None))
    assert stop is None and len(loop.calls["write"]) == 16 and len(loop.calls["lens"]) == 64
    assert ab.decide(state["pairs"])["verdict"] == "propose_route_change"
    out = capsys.readouterr().out
    assert out.count('"pair"') == 8 and "INVENTED-BLOG-BODY" not in out
    assert json.loads((tmp_path / "s.json").read_text())["pairs"][SIDS[0]]["done"]


def test_run_stops_before_a_pair_the_cap_cannot_hold(loop, tmp_path):
    loop.spend["usd"] = 1.3
    stop = asyncio.run(ab.run_pairs(None, loop.ctx, PLAN, ab.new_state(), cap=1.5, path=str(tmp_path / "s.json"),
                                    max_pairs=None))
    assert stop.startswith("budget_cap") and loop.calls["write"] == []


def test_run_resumes_without_paying_twice(loop, tmp_path):
    state = ab.new_state()
    state["pairs"][SIDS[0]] = {"outputs": {"A": {"model": "sonnet-5-5", "writer_usd": 0.05, "held": False,
                                                 "output": {"content_text": "x"},
                                                 "votes": {"editor": {"label": "light", "overall": 7.0}}}}}
    stop = asyncio.run(ab.run_pairs(None, loop.ctx, PLAN, state, cap=1.5, path=str(tmp_path / "s.json"),
                                    max_pairs=1))
    assert stop is None or stop == "max_pairs"
    assert [r.split(":")[1:3] for r in loop.calls["write"]] == [[SIDS[0], "B"]]
    assert len(loop.calls["lens"]) == 7                           # the editor vote of A was already in


def test_parse_args_reads_the_ecsx_environment(monkeypatch):
    monkeypatch.setenv("AB782_APPLY", "1")
    monkeypatch.setenv("AB782_CAP_USD", "1.50")
    monkeypatch.setenv("AB782_MAX_PAIRS", "2")
    a = ab.parse_args([])
    assert a.apply and a.cap_usd == 1.5 and a.max_pairs == 2 and not a.report


# ── the fix pass: gateway errors stop the run, an oversized draft, the admin cap, the switches ───────────────────

def test_a_gateway_write_error_stops_the_run_and_the_resume_writes_it_again(loop, monkeypatch, tmp_path):
    real = ab._write
    failing = {"left": 1}

    async def flaky(pool, kw, *, model_key, run, signal):
        if failing["left"]:
            failing["left"] -= 1
            loop.calls["write"].append(run)
            return {"error": "gateway: LLMStageDisabled", "writer_usd": 0.0}
        return await real(pool, kw, model_key=model_key, run=run, signal=signal)

    monkeypatch.setattr(ab, "_write", flaky)
    state, path = ab.new_state(), str(tmp_path / "s.json")
    stop = asyncio.run(ab.run_pairs(None, loop.ctx, PLAN, state, cap=1.5, path=path, max_pairs=None))
    assert stop.startswith("gateway_error") and loop.calls["lens"] == [] and len(loop.calls["write"]) == 1
    assert ab.gateway_error(state["pairs"][SIDS[0]]["outputs"]["A"])
    stop = asyncio.run(ab.run_pairs(None, loop.ctx, PLAN, state, cap=1.5, path=path, max_pairs=None))
    assert stop is None and len(loop.calls["write"]) == 17                # the failed draft written again, once
    assert ab.decide(state["pairs"])["verdict"] == "propose_route_change"


def test_a_gateway_lens_error_stops_the_run_and_is_not_a_vote(loop, monkeypatch, tmp_path):
    async def refused(pool, view, lens, *, run, signal):
        loop.calls["lens"].append((run, lens))
        return {"error": "gateway: LLMRunCapExceeded", "cost_usd": 0.0}

    monkeypatch.setattr(ab, "_lens_call", refused)
    state = ab.new_state()
    stop = asyncio.run(ab.run_pairs(None, loop.ctx, PLAN, state, cap=1.5, path=str(tmp_path / "s.json"),
                                    max_pairs=None))
    assert stop.startswith("gateway_error") and len(loop.calls["lens"]) == 1
    assert all(not rec.get("votes") for rec in state["pairs"][SIDS[0]]["outputs"].values())


def test_an_oversized_draft_is_panel_unreadable_and_the_run_goes_on(loop, monkeypatch, tmp_path):
    from services.writing_memory import eval_judge as ej

    def view(writer, source, output, shared_inputs=None):
        if "OVERSIZED" in output.get("content_text", ""):
            raise ej.InputOverCap("output over the cap")
        return _view()

    async def write(pool, kw, *, model_key, run, signal):
        loop.calls["write"].append(run)
        body = "OVERSIZED" if run.split(":")[1:3] == [SIDS[0], "B"] else "INVENTED-BLOG-BODY"
        return {"model": model_key, "connection": "anthropic-direct", "writer_usd": 0.05,
                "output": {"content_text": body}}

    monkeypatch.setattr(ej, "evidence_view", view)
    monkeypatch.setattr(ab, "_write", write)
    state, path = ab.new_state(), str(tmp_path / "s.json")
    stop = asyncio.run(ab.run_pairs(None, loop.ctx, PLAN, state, cap=1.5, path=path, max_pairs=None))
    assert stop is None and len(loop.calls["lens"]) == 60                 # the oversized draft gets no lens call
    rec = state["pairs"][SIDS[0]]["outputs"]["B"]
    assert rec["panel_error"] == ab.PANEL_OVER_CAP and not rec.get("votes")
    assert json.loads(Path(path).read_text())["pairs"][SIDS[0]]["outputs"]["B"]["panel_error"] == ab.PANEL_OVER_CAP
    out = ab.decide(state["pairs"])
    assert out["verdict"] == "no_go" and out["arms"]["B"]["panel_unreadable"] == 1 and not out["invalid_reasons"]


def test_the_admin_adhoc_cap_lowers_the_run_cap(loop, monkeypatch, tmp_path):
    monkeypatch.setattr(ab, "admin_cap_usd", lambda: 0.5)
    loop.spend["usd"] = 0.3                                    # 0.3 + 0.3 pair reserve passes 0.5, not 1.5
    stop = asyncio.run(ab.run_pairs(None, loop.ctx, PLAN, ab.new_state(), cap=1.5, path=str(tmp_path / "s.json"),
                                    max_pairs=None))
    assert stop.startswith("budget_cap") and "admin ad-hoc run cap" in stop and loop.calls["write"] == []


def test_effective_cap_and_cap_block(monkeypatch):
    monkeypatch.setattr(ab, "admin_cap_usd", lambda: 0.5)
    assert ab.effective_cap(1.5) == 0.5
    monkeypatch.setattr(ab, "admin_cap_usd", lambda: None)          # unreadable: --cap-usd stays
    assert ab.effective_cap(1.5) == 1.5
    lines = ab.cap_block(1.5, {"adhoc": 0.5})
    assert len(lines) == 1 and "cis.spend.run_cap_adhoc_usd" in lines[0]
    assert ab.cap_block(None, {"adhoc": 0.5})                          # no --cap-usd: the pre-registered cap
    assert ab.cap_block(1.5, {"adhoc": 5.0}) == [] and ab.cap_block(1.0, {"adhoc": None}) == []
    assert "pre-registered" in ab.cap_block(2.0, {"adhoc": 5.0})[0]


def test_switch_block_blocks_a_switched_off_writer_stage_or_app(monkeypatch):
    from shared.llm_client import app_profile
    off = {"value": None}

    async def fake_off(pool, app=None):
        return off["value"]

    monkeypatch.setattr(app_profile, "ai_off_async", fake_off)
    out = {"routes": [{"stage": "t9_write", "role": "writer", "is_active": True},
                      {"stage": "t10_judge", "role": "judge", "is_active": False}]}
    assert asyncio.run(ab._switch_block(None, out)) == [] and out["writer_stage_active"]
    out["routes"][0]["is_active"] = False
    lines = asyncio.run(ab._switch_block(None, out))
    assert len(lines) == 1 and "t9_write is switched off" in lines[0] and not out["writer_stage_active"]
    off["value"] = SimpleNamespace(app="cis")
    out["routes"][0]["is_active"] = True
    lines = asyncio.run(ab._switch_block(None, out))
    assert len(lines) == 1 and "'cis'" in lines[0] and out["app_ai_off"] == "cis"
