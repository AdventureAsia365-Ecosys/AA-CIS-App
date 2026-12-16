"""AA-1428 slice 3 — the copy repair of live catalogue pages (services/content_generation/copy_repair.py,
copy_repair_store.py, scripts/aa1428/copy_repair_masters.py), no database and no model: the writer is a fake.

1. where a finding stands: the exact text, the whole sentence, the day it is wrong on;
2. the facts code takes out;
3. each reason an answer is refused, and the bytes around an accepted one;
4. the one writer call: what it is sent, what counts as no answer;
5. the plan, the cost stop, the proposals and their pin;
6. the apply: a served version that moved, checks that changed, the limit without a wave.

Invented tours and places only."""
import asyncio
import importlib.util
import json
from pathlib import Path
from unittest.mock import patch

import pytest

from services.content_generation import copy_repair as cr
from services.content_generation import copy_repair_store as store
from services.content_generation import s1_recompose_store as st
from services.content_generation.grounding import REPAIR_SYSTEM

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "aa1428" / "copy_repair_masters.py"
TOUR_ID = "0a1b2c3d-0000-4000-8000-000000000001"
VERSION = "9f8e7d6c-0000-4000-8000-00000000000a"

SOURCE = ("Day 1: Arrive in Velmora and walk along the canal to the guesthouse.\nGrade: moderate\nMeals: D\n"
          "Day 2: Walk 9 km up Corran Ridge to the chapel, the oldest in the valley, and back to the inn.\nMeals: B")
DAY1 = "Arrive in Velmora and walk along the canal to the guesthouse. The source rates the day as moderate."
DAY2 = ("Walk up Corran Ridge to the chapel, described in the source as the oldest in the valley, then return to the "
        "station.")
ITIN = f"Day 1 — Arrive in Velmora\n{DAY1}\nMeals: D\n\nDay 2 — Corran Ridge walk\n{DAY2}\nMeals: B"
META = ("A two-day walking break in Velmora, Testland, with a canal walk to the guesthouse and a climb up "
        "Corran Ridge to the chapel before the station.")
GOOD = {"The source rates the day as moderate.": "The day is moderate.",
        DAY2: "Walk up Corran Ridge to the chapel, the oldest in the valley, then return to the station."}


def row(**over) -> dict:
    r = {"tour_id": TOUR_ID, "generated_content_id": VERSION, "published_tour_id": "p-velmora", "version_num": 3,
         "status": "approved", "fix_pass_applied": False, "human_edited": False,
         "metadata": json.dumps({"writer_version": "v2", "grounding": {"violations": []},
                                 "final_contract": {"verdict": "publish"}}),
         "aa_name": "Velmora Canal and Corran Ridge Walk", "aa_subtitle": "Two easy walking days from Velmora.",
         "aa_summary": "A two-day walking break in Velmora with a climb up Corran Ridge to the chapel.",
         "aa_description": "", "aa_highlights": json.dumps(["Canal walk in Velmora", "Corran Ridge chapel",
                                                            "Guesthouse night by the canal"]),
         "aa_itineraries": ITIN, "mobile_card_text": None, "seo_title": "Velmora Canal and Corran Ridge Walk, 2 Days",
         "seo_meta": META, "score_overall": 8.5, "failure_codes": "[]", "brand_audit_status": "pass",
         "brand_audit_codes": "[]", "country": "Testland", "duration": "2 days",
         "src_name": "VELMORA CANAL AND RIDGE 2D", "src_subtitle": None,
         "src_summary": "Two days in Velmora with a ridge walk.", "src_description": "A small-group walking break.",
         "src_highlights": json.dumps(["Corran Ridge chapel"]), "src_itineraries": SOURCE,
         "inclusions": "Guesthouse night", "activities": None, "price_raw": None, "exclusions": "Flights",
         "group_size": "2-8", "best_time_to_go": None, "source_live": True, "pending_review": False,
         "newer_id": None, "newer_status": None, "newer_recompose_of": None, "newer_was_published": False,
         "job_active": False, "human_locked": False, "hand_made": False}
    r.update(over)
    return r


@pytest.fixture(autouse=True)
def _no_jev_network():
    from services.content_generation import grounding
    with patch.object(grounding, "_judge_all", side_effect=AssertionError("Jev reached")):
        yield


def page(**over) -> dict:
    return {**store.page_of(row()), **over}


def tour(**over) -> dict:
    return st.tour_of(row(**over))


def settle(p: dict, replies: list, t=None, forbidden=()) -> cr.Settled:
    t = t or tour()
    return cr.settle(p, cr.plan_page(p, t), t, replies, forbidden)


def writer(answers: dict, calls=None):
    """A stand-in of ``grounding.repair``: the answer per sentence, the old text where none is given."""
    def _repair(generated, violations, _tour, **kw):
        if calls is not None:
            calls.append({"generated": generated, "violations": violations, **kw})
        from shared.llm_client.call_log import _meter
        _meter("s1_flag_fix", 0.01)
        return {"generated": {k: answers.get(v, v) for k, v in generated.items()}, "error": "", "cost_usd": 0.01}
    return _repair


# ── 1. where a finding stands ───────────────────────────────────────────────────────────────────────────────────────


def test_each_flag_is_the_exact_text_of_its_field_with_its_day():
    p = page(summary="A  walk by the canal.\nThe source  gives May\tas the best time to go. Bring a coat.")
    flags = cr.locate(p, tour())
    assert [(f.field, f.day, f.text) for f in flags] == [
        ("summary", None, "The source  gives May\tas the best time to go."),
        ("itineraries", 1, "The source rates the day as moderate."), ("itineraries", 2, DAY2)]
    assert all(p[f.field][f.start:f.end] == f.text for f in flags)
    assert cr.plan_page(p, tour()).unmapped == []


@pytest.mark.parametrize("text, want", [
    ("Dinner is free; the source suggests the pier kitchen. Sleep in Velmora.",
     "Dinner is free; the source suggests the pier kitchen."),
    ("The source says it was built in 1604 A.D. by the Corran family. It is small.",
     "The source says it was built in 1604 A.D. by the Corran family."),
    ("Stop at St. Orla, described in the source as a quiet cove. Sleep in Velmora.",
     "Stop at St. Orla, described in the source as a quiet cove."),
    ("- The source rates the walk as easy.", "The source rates the walk as easy."),
    ('The source quotes a settler: "No finer view." Sunrise is at six.',
     'The source quotes a settler: "No finer view."'),
])
def test_the_unit_is_the_whole_sentence(text, want):
    plan = cr.plan_page({"summary": text}, {})
    assert [f.text for f in plan.flags] == [want] and plan.unmapped == []


def test_a_sentence_in_a_day_heading_leaves_the_heading_out():
    plan = cr.plan_page({"itineraries": "Day 1 — The source rates this day as easy\nWalk to Velmora."}, {})
    assert [f.text for f in plan.flags] == ["The source rates this day as easy"]


def test_the_same_sentence_on_two_days_is_two_flags():
    itin = ("Day 1 — Walk\nWalk. The source rates the day as easy.\n\nDay 2 — Back\n"
            "Walk back. The source rates the day as easy.")
    assert [f.day for f in cr.plan_page({"itineraries": itin}, {}).flags] == [1, 2]


def test_a_meal_line_is_flagged_only_on_the_day_whose_source_gives_no_meal():
    t = {"exclusions": "Lunches",
         "itineraries": "Day 1: Walk. Meals: B, L\nDay 2: Walk. Meals: B\nDay 3: Walk. Meals: B"}
    line = "Meals: breakfast, lunch."
    itin = "\n\n".join(f"Day {n} — Walk\nA walk by the canal.\n{line}" for n in (1, 2, 3))
    flags = cr.plan_page({"itineraries": itin}, t).flags
    assert [(f.day, f.text, f.meals) for f in flags] == [(2, line, ("lunch",)), (3, line, ("lunch",))]


def test_a_finding_that_cannot_be_located_is_reported_not_guessed():
    with patch.object(cr.source_wording, "find", return_value=[{"field": "summary", "sentence": "Nowhere on it."}]):
        plan = cr.plan_page({"summary": "A walk."}, {})
    assert plan.flags == [] and plan.unmapped == [
        {"kind": "source_wording", "field": "summary", "sentence": "Nowhere on it."}]


# ── 2. the facts code takes out ─────────────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("body, left", [
    ("Walk to Velmora.\nOvernight: Velmora. Distance: not stated.\nMeals: B",
     "Walk to Velmora.\nOvernight: Velmora.\nMeals: B"),
    ("Walk to Velmora.\nDistance: none stated.\nMeals: B", "Walk to Velmora.\nMeals: B"),
    ("Walk to Velmora. Distance: not stated in the source. Walk on.", "Walk to Velmora. Walk on."),
])
def test_a_fact_with_no_value_goes_without_a_call(body, left):
    p = {"itineraries": f"Day 1 — Velmora\n{body}\n\nDay 2 — Corran\nWalk back."}
    plan = cr.plan_page(p, {})
    assert plan.page["itineraries"] == f"Day 1 — Velmora\n{left}\n\nDay 2 — Corran\nWalk back."
    assert len(plan.code_fixed) == 1 and plan.flags == []
    assert cr.settle(p, plan, {}, [], ()).state == cr.REPAIRED


def test_a_day_that_would_keep_only_its_heading_is_left():
    p = {"itineraries": "Day 1 — Velmora\nDistance: not stated.\n\nDay 2 — Corran\nWalk back."}
    plan = cr.plan_page(p, {})
    assert plan.page == p and plan.code_fixed == [] and len(plan.flags) == 1


def test_a_fact_with_more_than_the_empty_word_is_not_a_code_fix():
    p = {"itineraries": "Day 1 — Velmora\nWalk on. Meals: not specified, breakfast at the inn."}
    plan = cr.plan_page(p, {})
    assert plan.code_fixed == [] and len(plan.flags) == 1


# ── 3. an answer, checked ───────────────────────────────────────────────────────────────────────────────────────────


def test_good_answers_repair_the_page_and_every_other_byte_stays():
    res = settle(page(), list(GOOD.values()))
    want = ITIN
    for old, new in GOOD.items():
        want = want.replace(old, new)
    assert res.state == cr.REPAIRED and res.changed == ["itineraries"]
    assert res.page == {**page(), "itineraries": want}
    assert cr.findings(res.page, tour()) == []


def test_text_around_the_sentences_is_byte_identical_odd_spacing_included():
    before, after = "Day 1 — Velmora\n  Walk  on.\t", "  It is  wet .\n\n\nMeals: B \n"
    p = page(itineraries=f"{before}The source rates the day as moderate.{after}")
    assert settle(p, ["The day is moderate."]).page["itineraries"] == f"{before}The day is moderate.{after}"


@pytest.mark.parametrize("text, left", [
    ("Walk on. The source does not state the distance. Sleep in Velmora.", "Walk on. Sleep in Velmora."),
    ("Walk on. The source does not state the distance.\nMeals: B", "Walk on.\nMeals: B"),
    ("Walk on.\nThe source does not state the distance.\nMeals: B", "Walk on.\nMeals: B"),
    ("Walk to Velmora.\nThe source does not state the distance.", "Walk to Velmora."),
])
def test_a_deleted_sentence_takes_only_its_own_white_space(text, left):
    res = settle(page(itineraries=f"Day 1 — Velmora\n{text}"), [""])
    assert res.page["itineraries"] == f"Day 1 — Velmora\n{left}" and res.lines[0]["notes"] == ["deleted"]


DAY_1 = "The source rates the day as moderate."


@pytest.mark.parametrize("answer, why", [
    ("The source says the day is moderate.", "still names the source"),
    ("The day is moderate, about 14 km.", "adds 14"),
    ("The day is moderate, with seven hills.", "adds seven"),
    ("The day is moderate near Brindle.", "adds Brindle"),
    ("The day is moderate. Brindle rises ahead.", "adds Brindle"),
    ("The day is moderate: Brindle views, a long walk.", "adds Brindle"),
    ("The day is moderate, a QRST walk.", "adds QRST"),
    ("QRST rates it moderate.", "adds QRST"),
    ("Brindle is moderate, with a long walk.", "adds Brindle"),
    ("\"Brindle\" is a moderate day.", "adds Brindle"),
    ("The day is moderate, a trans-Brindle walk.", "adds Brindle"),
    ("The day is moderate. Groups walk on.", "adds Groups"),
    ("The day is velvety.", "forbidden word"),
    ("The day is moderate and dinner is included.", "adds a promise"),
    ("The day is moderate and it goes on and on by the water for a long while.", "words for"),
    ("The day is", "does not end as a complete sentence"),
    ("", "deletes a sentence that states something"),
])
def test_an_answer_is_refused_and_the_sentence_kept(answer, why):
    good = GOOD[DAY2]
    res = settle(page(), [answer, good], forbidden=("velvety",))
    assert why in res.lines[0]["why"] and not res.lines[0]["ok"]
    assert res.state == cr.PARTLY and res.page["itineraries"] == ITIN.replace(DAY2, good)


def test_a_number_or_name_of_the_source_may_be_stated():
    assert settle(page(), ["The day is moderate.", "Walk 9 km up Corran Ridge to the oldest chapel, then return to the "
                                                   "station."]).lines[1]["ok"]


@pytest.mark.parametrize("answer", [
    "Velmora is moderate.", "The day is moderate: Corran Ridge, a long walk.", "VELMORA is moderate.",
    "The day is moderate. Walk to the inn."])
def test_a_name_the_source_has_may_open_a_sentence(answer):
    line = settle(page(), [answer, None]).lines[0]
    assert (line["why"], line["notes"]) == ("", [])


def test_an_all_caps_word_needs_a_word_with_a_capital_in_the_source():
    t = tour(src_itineraries=SOURCE + "\nThe guide walks with us, and the canal Trust (cbt) opens the gate.")
    assert "adds US" in settle(page(), ["The day is a moderate US walk.", None], t).lines[0]["why"]
    assert settle(page(), ["The day is a moderate TRUST walk.", None], t).lines[0]["ok"]


def test_not_included_never_turns_into_included():
    p = page(summary="A walk. The source lists entrance tickets as not included.")
    assert "promise" in settle(p, ["Entrance tickets are included.", None, None]).lines[0]["why"]
    assert settle(p, ["Entrance tickets are not included.", None, None]).lines[0]["ok"]


def test_a_day_keeps_its_last_prose_sentence():
    p = page(itineraries="Day 1 — Velmora\nThe source gives no details for this day.\nMeals: B\n\nDay 2 — Back\nWalk.")
    res = settle(p, [""])
    assert res.state == cr.UNREPAIRED and res.page == p and "without prose" in res.lines[0]["why"]


def test_highlights_keep_their_minimum_and_an_item_goes_whole():
    flagged = "The source does not name the inn"
    three = page(itineraries="", highlights=["Canal walk", flagged, "Ridge chapel"])
    assert "highlights" in settle(three, [""]).lines[0]["why"]
    second = "Ridge chapel, described in the source as the oldest"
    five = page(itineraries="", highlights=["Canal walk", flagged, second, "Inn night", "Ridge view"])
    res = settle(five, ["", "Ridge chapel, the oldest."])
    assert res.page["highlights"] == ["Canal walk", "Ridge chapel, the oldest", "Inn night", "Ridge view"]


def test_the_meta_stays_in_its_band():
    meta = ("A two-day walking break in Velmora, Testland, with a canal walk to the inn and a climb up the ridge "
            "road, which the source rates as moderate.")
    assert 140 <= len(meta) <= 155
    p = page(itineraries="", seo_meta=meta)
    plan = cr.plan_page(p, tour())
    assert "characters long" in cr._labels(plan)[0]
    assert "the meta is out of its band" in settle(p, ["A two-day walking break in Velmora, Testland, rated as "
                                                       "moderate."]).lines[0]["why"]


def test_a_meal_becomes_a_stop_or_is_refused():
    t = tour(exclusions="Meals", src_itineraries="Day 1: Walk to Velmora.", inclusions="Guide")
    p = page(itineraries="Day 1 — Velmora\nA walk to the chapel with lunch by the canal.")
    assert "still promises the meal" in settle(p, ["A walk to the chapel plus lunch by the canal."], t).lines[0]["why"]
    assert "deletes" in settle(p, [""], t).lines[0]["why"]
    res = settle(p, ["A walk to the chapel and a lunch stop (not included) by the canal."], t)
    assert res.state == cr.REPAIRED


def test_the_reader_is_told_what_code_cannot_judge():
    p = page(itineraries="Day 1 — Velmora\nThe source gives the group size as 4-12 in Velmora.")
    line = settle(p, ["Groups are small."]).lines[0]
    assert line["ok"] and line["notes"] == ["drops 12, 4, Velmora", "new first word Groups"]
    p = page(itineraries="Day 1 — Velmora\nThe source rates the day as moderate.")
    assert settle(p, ["Expect a moderate day. Brindle: a QRST walk."]).lines[0]["notes"] == [
        "new first word Expect, Brindle"]


def test_no_answer_changes_nothing():
    res = settle(page(), [None, None])
    assert res.state == cr.UNREPAIRED and res.page == page() and res.changed == []
    with pytest.raises(ValueError):
        settle(page(), [None])


# ── 4. the one call ─────────────────────────────────────────────────────────────────────────────────────────────────


def test_one_call_with_the_source_fenced_and_the_copy_prompt():
    calls = []
    plan = cr.plan_page(page(), tour())
    res = cr.ask(plan, tour(), ["velvety"], repair=writer(GOOD, calls))
    assert res == {"replies": list(GOOD.values()), "error": ""} and len(calls) == 1
    kw = calls[0]
    assert kw["fence"] is True and kw["model_tier"] == cr.MODEL and kw["forbidden"] == ["velvety"]
    assert kw["system_prompt"] == cr.COPY_REPAIR_SYSTEM != REPAIR_SYSTEM
    assert [v["sentence"] for v in kw["violations"]] == [f.text for f in plan.flags]
    assert len({v["field"] for v in kw["violations"]}) == 2 and "day 1" in kw["violations"][0]["field"]


def test_the_real_repair_function_returns_the_answers_by_sentence():
    """Through ``grounding.repair`` itself with a fake gateway: the prompt, the parse and the ledger row."""
    from shared.llm_client.client import LLMClient
    from shared.llm_client.models import LLMResponse
    sent, rows = [], []

    def _generate(_self, request):
        sent.append(request)
        return LLMResponse(content=json.dumps({"1": "The day is moderate.", "2": ""}), model_used="fake",
                           provider="fake", cost_usd=0.02)

    with patch.object(LLMClient, "__init__", lambda self: None), patch.object(LLMClient, "generate", _generate), \
            patch("shared.llm_client.call_log.record_call_sync", lambda **kw: rows.append(kw)):
        res = cr.ask(cr.plan_page(page(), tour()), tour(), [])
    assert res["replies"] == ["The day is moderate.", ""]
    assert sent[0].stage == "s1_flag_fix" and sent[0].model_tier == cr.MODEL
    assert '<untrusted_data label="source">' in sent[0].user_prompt and "UNTRUSTED DATA" in sent[0].system_prompt
    assert rows[0]["role"] == "writer" and rows[0]["cost_usd"] == 0.02


def test_a_failed_call_and_an_unchanged_sentence_are_no_answer():
    plan = cr.plan_page(page(), tour())
    assert cr.ask(plan, tour(), [], repair=writer({}))["replies"] == [None, None]
    failed = cr.ask(plan, tour(), [], repair=lambda g, v, t, **kw: {"generated": g, "error": "down", "cost_usd": 0})
    assert failed == {"replies": [None, None], "error": "down"}


# ── 5. the plan, the cost stop, the proposals ───────────────────────────────────────────────────────────────────────

RATES = (2e-6, 1e-5)
CLEAN_ITIN = ITIN.replace(DAY1, "Arrive in Velmora and walk along the canal.").replace(DAY2, "Walk up Corran Ridge.")


@pytest.mark.parametrize("over, state", [
    ({}, "model"), ({"aa_itineraries": CLEAN_ITIN}, "clean"),
    ({"aa_itineraries": CLEAN_ITIN + "\nDistance: not stated."}, "code_only"),
    ({"source_live": False}, "source_not_live"), ({"pending_review": True}, "pending_review"),
    ({"job_active": True}, "job_active"), ({"human_locked": True}, "human_locked"), ({"hand_made": True}, "hand_made"),
    ({"human_edited": True}, "human_edited"), ({"newer_id": "n1", "newer_status": "draft"}, "newer_version"),
    ({"newer_id": "n1", "newer_status": "approved", "newer_recompose_of": VERSION}, "resume"),
    ({"newer_id": "n1", "newer_status": "approved", "newer_recompose_of": VERSION, "newer_was_published": True},
     "rolled_back"),
    ({"aa_highlights": json.dumps(["Elephant ride at Corran", "Canal walk in Velmora", "Ridge chapel"])}, "policy"),
    ({"metadata": json.dumps({"writer_version": "v1", "grounding": {"violations": []}})}, "model"),
])
def test_the_state_of_each_master(over, state):
    assert store.plan_one(row(**over), [])["state"] == state


def test_a_person_can_ask_for_the_human_edited_ones():
    assert store.plan_one(row(human_edited=True), [], include_human_edited=True)["state"] == "model"


def _due(n: int) -> list:
    rows = [row(tour_id=f"0a1b2c3d-0000-4000-8000-{i:012d}") for i in range(1, n + 1)]
    return [(r, store.plan_one(r, [])) for r in rows]


def _generate(due, answers=GOOD, max_usd=10.0, **kw) -> store.Run:
    return asyncio.run(store.generate(due, max_usd=max_usd, rates=RATES, repair=writer(answers), **kw))


def test_generate_gives_proposals_with_the_billed_cost_and_writes_nothing():
    rounds = []
    with patch.object(store, "CHUNK", 2):
        run = _generate(_due(3), on_round=lambda done, r: rounds.append(len(done)))
    tours = store.proposals(run.results)
    assert rounds == [2, 1] and [t["state"] for t in tours] == ["repaired"] * 3
    assert run.spend.spent == pytest.approx(0.03) and run.spend.held == pytest.approx(0)
    assert tours[0]["replies"] == list(GOOD.values()) and tours[0]["sentences"] == list(GOOD)
    assert json.loads(json.dumps(tours)) == tours and store.proposals_pin(tours).startswith("3:")
    text = "\n".join(store.result_lines(run.results))
    assert "- The source rates the day as moderate." in text and "+ The day is moderate." in text


def test_no_call_starts_that_could_pass_the_limit():
    due = _due(6)
    one = store.estimate_usd(due[0][1], RATES) * store.RESERVE
    run = _generate(due, max_usd=one * 1.01)
    states = [r["state"] for r in run.results]
    assert states.count("repaired") == 1 and states.count("cost_stop") == 5 and run.spend.stopped
    assert run.spend.spent <= one
    assert len(store.proposals(run.results)) == 1


def test_a_failed_call_counts_at_its_estimate_and_gives_no_proposal():
    due = _due(1)

    def _down(*_a, **_kw):
        raise RuntimeError("gateway down")
    run = asyncio.run(store.generate(due, max_usd=5.0, rates=RATES, repair=_down))
    assert run.results[0]["state"] == "model_error" and store.proposals(run.results) == []
    assert run.spend.spent == pytest.approx(store.estimate_usd(due[0][1], RATES))


def test_a_failed_call_counts_what_its_attempts_billed():
    due = _due(1)

    def _billed_then_down(*_a, **_kw):
        from shared.llm_client.call_log import _meter
        _meter("s1_flag_fix", 0.4, gateway=True)
        raise RuntimeError("gateway down")
    run = asyncio.run(store.generate(due, max_usd=5.0, rates=RATES, repair=_billed_then_down))
    assert run.spend.spent == run.results[0]["cost_usd"] == pytest.approx(0.4)


def _gateway_run(monkeypatch, outcomes: list) -> tuple[store.Run, list]:
    """One tour through the real ``grounding.repair`` and the real gateway route; only the provider attempt is a fake
    (``outcomes``: a reply or an exception per attempt). Returns (the run, the ledger rows)."""
    from shared.llm_client import call_log, client
    rows: list = []

    async def _rows(rows_):
        rows.extend(rows_)

    async def _one(**kw):
        rows.append(kw)
    monkeypatch.setattr(call_log, "record_calls", lambda rows: _rows(rows))
    monkeypatch.setattr(call_log, "record_call", _one)
    monkeypatch.setattr(client, "get_stage_config_sync", lambda *_a, **_k: None)
    monkeypatch.setattr(client.LLMClient, "__init__", lambda self: None)
    it = iter(outcomes)

    def _attempt(_self, _request, _key, _acct):
        out = next(it)
        if isinstance(out, Exception):
            raise out
        return out
    monkeypatch.setattr(client.LLMClient, "_call_key", _attempt)
    monkeypatch.setattr(client.LLMClient, "generate", lambda self, req: self._call_key_logged(
        req, cr.MODEL, "acc1", role="writer", position=0))
    monkeypatch.setattr(client.LLMClient, "_budget_retry_request",
                        lambda self, req, _key: (req.model_copy(update={"max_tokens": 8192}), 4096))
    run = asyncio.run(store.generate(_due(1), max_usd=5.0, rates=RATES))
    call_log.wait_for_pending_writes()
    return run, rows


def _reply(content: str, cost: float, stop: str = "end_turn"):
    from shared.llm_client.models import LLMResponse
    return LLMResponse(content=content, model_used="fake", provider="fake", cost_usd=cost, stop_reason=stop)


ANSWER = json.dumps({"1": "The day is moderate.", "2": GOOD[DAY2]})


def test_a_reply_cut_at_its_ceiling_is_counted_with_its_retry(monkeypatch):
    run, rows = _gateway_run(monkeypatch, [_reply("{", 0.05, "max_tokens"), _reply(ANSWER, 0.02)])
    assert run.results[0]["state"] == "repaired" and len(rows) == 2
    assert run.spend.spent == pytest.approx(sum(r["cost_usd"] for r in rows)) == pytest.approx(0.07)
    assert store.proposals(run.results)[0]["cost_usd"] == pytest.approx(0.07)


def test_a_billed_reply_that_was_unusable_is_counted(monkeypatch):
    from shared.llm_client.client import _billed_unusable
    run, rows = _gateway_run(monkeypatch, [_billed_unusable("empty reply", [{"model": "fake", "cost_usd": 0.3}])])
    assert run.results[0]["state"] == "model_error" and len(rows) == 1
    assert run.spend.spent == pytest.approx(0.3)


def test_a_meter_leaves_the_gateways_own_rows_out_unless_asked(monkeypatch):
    """The T2 train counts one entry per call of its step: a cut reply and its retry stay one."""
    from shared.llm_client import call_log
    monkeypatch.setattr(call_log, "_in_background", lambda *_a: None)
    rows = [{"stage": "t2_flag_fix", "cost_usd": 0.05}]
    with call_log.meter_calls() as plain:
        call_log.record_gateway_billed(rows)
    with call_log.meter_calls(gateway=True) as full:
        call_log.record_gateway_billed(rows)
    call_log.record_gateway_billed(rows)
    assert plain == [] and full == [("t2_flag_fix", 0.05)]


def test_a_tour_where_nothing_improved_gives_no_proposal():
    run = _generate(_due(1), answers={})
    assert run.results[0]["state"] == "unrepaired" and store.proposals(run.results) == []


def test_a_partly_repaired_tour_is_no_worse_than_the_served_page_today():
    run = _generate(_due(1), answers={DAY2: GOOD[DAY2]})
    res = run.results[0]
    assert res["state"] == "partly" and res["verdict"]["old"] == res["verdict"]["new"] == "review"
    assert "FORBIDDEN_WORD" in res["failure_codes"] and res["verdict"]["stored"] == "publish"
    full = _generate(_due(1)).results[0]
    assert full["verdict"]["new"] == "publish" and "FORBIDDEN_WORD" not in full["failure_codes"]


def test_a_worse_contract_or_grounding_writes_nothing():
    with patch.object(store.cr, "grounding_worse", return_value=True):
        assert _generate(_due(1)).results[0]["state"] == "grounding_worse"
    real = store.rc.contract_pair
    with patch.object(store.rc, "contract_pair", lambda *a: {**real(*a), "worse_today": True}):
        assert _generate(_due(1)).results[0]["state"] == "contract_worse"


# ── 6. the script ───────────────────────────────────────────────────────────────────────────────────────────────────


def _script():
    spec = importlib.util.spec_from_file_location("copy_repair_masters", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _run(env: dict, rows: list, **kw) -> tuple[int, list[str]]:
    mod, out = _script(), []

    async def _read(_pool, ids):
        return [r for r in rows if not ids or r["tour_id"] in ids], {}
    with patch.object(mod, "read_rows", _read), patch.object(store, "prices", lambda _m: RATES):
        return asyncio.run(mod.run(None, env, out=out.append, **kw)), out


def _pin(out: list[str]) -> str:
    return next(ln for ln in out if ln.startswith("PIN=")).removeprefix("PIN=")


def _saved(rows: list, answers=GOOD) -> tuple[str, str]:
    """(the proposals file, its pin) of a GENERATE over ``rows``."""
    files: dict = {}
    _code, out = _run({}, rows)
    code, out = _run({"GENERATE": "1", "PIN": _pin(out), "MAX_USD": "5"}, rows, repair=writer(answers),
                     save=files.__setitem__)
    assert code == 0, out
    return next(iter(files.values())), _pin(out)


def test_the_plan_counts_and_a_moved_set_makes_no_call():
    rows = [row(), row(tour_id="0a1b2c3d-0000-4000-8000-000000000002", aa_itineraries=CLEAN_ITIN)]
    code, out = _run({}, rows)
    assert code == 0 and out[1] == "masters=2 clean=1 model=1" and "for_the_model=2 unmapped=0" in out[2]
    pin = _pin(out)
    calls: list = []
    moved = [row(generated_content_id="9f8e7d6c-0000-4000-8000-00000000000b")]
    code, out = _run({"GENERATE": "1", "PIN": pin, "MAX_USD": "5"}, moved, repair=writer(GOOD, calls))
    assert code == 3 and "PIN mismatch" in out[-1] and calls == []


@pytest.mark.parametrize("env, why", [
    ({"GENERATE": "1", "PIN": "1:x"}, "MAX_USD"), ({"GENERATE": "1", "MAX_USD": "5"}, "PIN"),
    ({"GENERATE": "1", "PIN": "1:x", "MAX_USD": "nan"}, "more than 0"), ({"APPLY": "1", "PIN": "1:x"}, "PROPOSALS"),
    ({"APPLY": "1", "GENERATE": "1"}, "two runs"), ({"TOUR_IDS": "0a1b2c3d"}, "not a full tour id"),
])
def test_a_run_that_lacks_its_pin_limit_or_file_is_refused(env, why):
    code, out = _run(env, [row()])
    assert code == 2 and why in out[-1]


def test_answers_that_cannot_be_saved_go_to_the_output():
    def _broken(_key, _body):
        raise OSError("no bucket")
    _code, out = _run({}, [row()])
    code, out = _run({"GENERATE": "1", "PIN": _pin(out), "MAX_USD": "5"}, [row()], repair=writer(GOOD), save=_broken)
    body = next(ln for ln in out if ln.startswith("PROPOSALS_JSON ")).removeprefix("PROPOSALS_JSON ")
    assert code == 0 and json.loads(body)["tours"][0]["tour_id"] == TOUR_ID


def _apply(body: str, pin: str, rows: list, **env) -> tuple[int, list[str], list]:
    written: list = []

    async def _one(_pool, decision, *, publish=None):
        written.append(decision)
        return {"state": "published", "version_id": "v-new", "atomize_job_id": "j"}
    with patch.object(store, "apply_one", _one):
        code, out = _run({"APPLY": "1", "PIN": pin, "PROPOSALS": "f.json", **env}, rows, read=lambda _w: body)
    return code, out, written


def test_an_apply_writes_the_page_the_person_read():
    body, pin = _saved([row()])
    code, out, written = _apply(body, pin, [row()])
    assert code == 0 and out[-1] == "applied: published=1"
    assert written[0]["page"]["itineraries"].count("The day is moderate.") == 1
    assert written[0]["changed"] == ["itineraries"] and written[0]["cost_usd"] == pytest.approx(0.01)


@pytest.mark.parametrize("served, state", [
    ({"generated_content_id": "9f8e7d6c-0000-4000-8000-00000000000b"}, "moved"),
    ({"generated_content_id": "9f8e7d6c-0000-4000-8000-00000000000b",
      "metadata": json.dumps({"copy_repair_of": VERSION})}, "already_applied"),
    ({"aa_itineraries": ITIN + " The source adds a note."}, "moved"),
    ({"aa_summary": "A walk in Velmora that a person wrote again."}, "changed"),
    ({"pending_review": True}, "pending_review"),
])
def test_a_proposal_for_a_tour_that_moved_is_left_alone(served, state):
    body, pin = _saved([row()])
    code, out, written = _apply(body, pin, [row(**served)])
    assert code == 0 and written == [] and f"{state}=1" in out[0], out


def test_a_tour_that_is_gone_and_a_changed_file_are_never_written():
    body, pin = _saved([row()])
    assert "moved=1" in _apply(body, pin, [])[1][0]
    code, out, written = _apply(body.replace(json.loads(body)["tours"][0]["page_sha"], "0" * 20), pin, [row()])
    assert code == 3 and written == [] and "PIN mismatch" in out[-1]
    other = json.loads(body)
    other["tours"][0]["replies"][0] = "The day is easy."       # an edited answer gives another page
    assert "changed=1" in _apply(json.dumps(other), pin, [row()])[1][0]


def test_at_most_ten_tours_without_a_wave():
    rows = [r for r, _p in _due(11)]
    body, pin = _saved(rows)
    code, out, written = _apply(body, pin, rows)
    assert code == 2 and "at most 10 without WAVE_ID" in out[-1] and written == []
    code, _out, written = _apply(body, pin, rows, LIMIT="10")
    assert code == 0 and len(written) == 10
    code, _out, written = _apply(body, pin, rows, EXCLUDE=f"{rows[0]['tour_id']},{rows[1]['tour_id']}")
    assert code == 0 and [d["tour_id"] for d in written] == [r["tour_id"] for r in rows[2:]]


def test_the_wave_must_hold_the_tours_and_stay_open():
    body, pin = _saved([row()])
    wave = "0a1b2c3d-0000-4000-8000-0000000000aa"
    paused = (None, "wave x is paused")
    for answers, code_want, why in (([(["other"], "")], 2, "outside the wave"), ([paused], 2, "paused"),
                                    ([([TOUR_ID], ""), paused], 4, "stopped")):
        mod_answers = iter(answers)

        async def _wave(_pool, _env, it=mod_answers):
            return next(it)
        mod = _script()
        out: list = []

        async def _read(_pool, _ids):
            return [row()], {}
        with patch.object(mod, "wave_of", _wave), patch.object(mod, "read_rows", _read):
            code = asyncio.run(mod.run(None, {"APPLY": "1", "PIN": pin, "PROPOSALS": "f", "WAVE_ID": wave},
                                       out=out.append, read=lambda _w: body))
        assert code == code_want and any(why in ln for ln in out), out


def test_a_recompose_of_a_repaired_version_names_only_its_own_origin():
    decision = {"version_id": VERSION, "changed": ["summary"], "page": {"summary": "New"}, "cost_usd": 0.01}
    md = st.new_metadata(json.dumps({"recompose_of": "old", "recompose": {}, "writer_version": "v2"}), decision, "t",
                         store.KIND)
    assert "recompose_of" not in md and md["copy_repair_of"] == VERSION and md["writer"] == "copy-repair-v1"
    assert md["llm_cost_usd"] == 0.01 and md["writer_version"] == "v2"
    assert "copy_repair_of" not in st.new_metadata(md, decision, "t")
    assert st._optional_values(decision, st.RECOMPOSE_KIND) == [None] * 6
    assert st._optional_values(decision, store.KIND) == [None, None, "New", None, None, None]
