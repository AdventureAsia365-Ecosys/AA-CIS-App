"""AA-1428 slice 2 — the two copy guards: a page never names the text it was written from, and never promises a meal the
price leaves out. The wording tables, every exit that reads them (validate, the redraft route, the meta call's checks,
the S1 final contract, the Review Queue and the reviewer's findings), the writer prompt and the dry-run report.

The sentences are the ones that were live on Dev on 16/12/2026. Where the real one names a place or a company, the name
here is invented. No model, no database."""
import json
import subprocess
import sys

import pytest

from services.content_generation import copy_guards
from services.content_generation import graph as g
from services.content_generation import s1_train
from services.content_generation import s1_writer_v2 as v2
from services.quality import copy_guard_modes as cgm
from services.quality import final_contract as fc
from services.quality import meal_promise as mp
from services.quality import review_days as rd
from services.quality import source_wording as sw
from tests.unit.settings_serve import serve

NAMED = "The source rates the day as moderate."


# ── source wording: refused ──────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("text", [
    NAMED,
    "The source gives April to June as the best time to go.",
    "The source gives spring and fall as the best time to go.",
    "The source gives the group size as 2-10.",
    "The source gives no start or end point.",
    "The source gives no further details.",
    "The source describes the tour as challenging.",
    "The source describes the lake as the highest in the region.",
    "The source calls the day testing.",
    "The source grades the day as easy.",
    "The source suggests bringing extra snacks.",
    "The source counts over 15 watch-towers in this section.",
    "The source states there is no elevation gain.",
    "The source does not separate the two days.",
    "The source doesn't say where the walk ends.",
    "The source also mentions food.",
    "The source is silent on meals.",
    "The source's note lists personal supplies: towel, socks and a torch.",
    "Guests choose 3-4 notable spots from the source's sight list.",
    "The group visits Orvel Abbey, described in the source as the oldest in the valley.",
    "The road climbs to Harrow Pass, which the source describes as the highest motorable road.",
    "The group visits the hall at sunrise, which the source gives as the best time to see it.",
    "In the afternoon the source suggests visiting handicraft shops.",
    "Options in the source are a stroll along the river and a rest at the lodge.",
    "There is free time, with a spa or hot stone bath mentioned in the source.",
    "The abbey is dated in the source to 1447.",
    "According to the source, the hall can be seen if visibility is good.",
    "This half-day tour is listed as 1 day in the source.",
    "The source text gives no schedule.",
    "Over 50 sites are linked to the poem, according to the supplier.",
    "The supplier says the walk is easy.",
    "The operator states that boots are needed.",
    "According to the operator, boots are needed.",
    "Listed in the supplier's itinerary as easy.",
    "The fact sheet lists two lunches.",
    "The overview also mentions a walk by the lake.",
    "The overview gives about 2 hours of total flight time.",
    "It follows the same route as the first course, which this sheet does not describe.",
    "Overnight: Ostley. Distance: none stated. Driving time: 3 hours.",
    "Distance: not stated.",
])
def test_wording_that_names_the_source_text(text):
    assert sw.sentences(text), text


# ── source wording: a source of something, the operator as a person or a place ───────────────────

@pytest.mark.parametrize("text", [
    "The boat follows the Orvel river up to the source of the river.",
    "The trek ends at the source of the Orvel, where the source has a small shrine.",
    "The trail climbs to the source, and the source gives the village its water.",
    "The source has been sacred for centuries.",
    "Guests bathe in the source, a warm spring above the village.",
    "Water is piped from the source to the baths.",
    "A hot spring source feeds the open-air bath.",
    "Each inn has its own spring sources and open-air baths.",
    "There are a few benches and no water source until the cabin.",
    "The well was once the town's water source.",
    "The source region of the Orvel lies to the west.",
    "According to local sources, the spring never dries up.",
    "Coconut was a food source during the war.",
    "The abbey is a source of pride for the valley.",
    "It starts and ends at the operator's office.",
    "The venue can change because of circumstances outside the operator's control.",
    "The operator provides helmets and life jackets.",
    "The operator calls guests the evening before.",
    "Departure times vary according to the operator.",
    "Orvel River Rafting, the local operator, lists its safety rules at the jetty.",
    "The group stops at a traditional local food supplier.",
    "The guide gives an overview of the equipment.",
    "The ridge has an overview of the whole valley.",
    "Meals are as indicated in the itinerary.",
    "The itinerary lists a local market and nearby villages.",
    "Birds listed include egrets, herons and storks.",
    "Harrow Pass, described as the highest motorable road, comes after lunch.",
    "According to legend, the temple was built over a lake.",
    "Meals: not included.",
    # a thing the traveller does not get is a fact for the reader
    "Meals: not provided.",
    "Lunch: not provided.",
    "Guide: not provided.",
    "Overnight: Ostley. Bike helmet: none provided.",
])
def test_wording_about_the_trip_passes(text):
    assert sw.spans(text) == [], text


@pytest.mark.parametrize("line,kept", [
    ("Meals: Not specified", ""), ("Distance: none stated.", ""), ("Walk: not given, about 3.5 km", ""),
    ("Overnight: Ostley. Distance: not stated. Driving time: 3 hours.", "Overnight: Ostley. Driving time: 3 hours."),
    ("Distance: not stated; Meals: not listed; Overnight: Ostley", "Overnight: Ostley"),
    ("Meals: not provided", "Meals: not provided"), ("Meals: breakfast", "Meals: breakfast"), ("", ""),
])
def test_a_fact_with_no_value_is_taken_out_of_a_source_line(line, kept):
    assert sw.without_empty_facts(line) == kept and sw.spans(kept) == []


@pytest.mark.parametrize("field", sw.FIELDS)
def test_every_field_a_reader_sees_is_checked(field):
    value = ["Orvel Abbey", NAMED] if field == "highlights" else f"A quiet valley. {NAMED} The group returns."
    assert sw.find({field: value}) == [{"field": field, "sentence": NAMED}]
    assert sw.find({f"aa_{field}": value}) == [{"field": field, "sentence": NAMED}]
    assert sw.find({"seo_keywords_used": [NAMED]}) == [] == sw.find(None)


# ── excluded meals ───────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("item,meals", [
    ("Meals or refreshments", {"breakfast", "lunch", "dinner"}),
    ("* Meals", {"breakfast", "lunch", "dinner"}),
    ("Drinks and meals", {"breakfast", "lunch", "dinner"}),
    ("Lunch & dinner", {"lunch", "dinner"}),
    ("· Lunch and dinner", {"lunch", "dinner"}),
    ("Lunch and Dinner for the entire trip", {"lunch", "dinner"}),
    ("Entrance fees, Lunch, and Other personal expenses", {"lunch"}),
    ("Lunches", {"lunch"}),
    # qualified: says nothing about a meal the itinerary gives
    ("Meals & Drinks (at restaurants unless otherwise stated)", set()),
    ("Meals not mentioned in the itinerary", set()),
    ("- Meals not mentioned in the itinerary specifically lunch and dinner", set()),
    ("Lunches and dinners that are not in your travel plan", set()),
    ("Extra meals (excluding 3 meals a day) and personal drinks", set()),
    ("HB (MAP) or FB (AP) meal supplement", set()),
    ("Meals on the train", set()),
    ("Lunch and dinner in Ostley and in Fenmoor", set()),
    ("Other meals", set()),
    ("Most lunches and dinners", set()),
    ("Drinks", set()),
    ("Some meals as detailed in the Meal Plan", set()),
])
def test_only_an_unqualified_exclusion_leaves_the_meal_out(item, meals):
    assert set(mp.excluded_meals({"exclusions": f"Flights\n{item}\nInsurance"})) == meals


def test_a_meal_the_inclusions_name_is_not_left_out():
    tour = {"exclusions": "Meals", "inclusions": "Guide\nDaily breakfast"}
    assert set(mp.excluded_meals(tour)) == {"lunch", "dinner"}
    assert mp.excluded_meals({"exclusions": "Meals", "inclusions": "Half board"}) == {}
    assert mp.excluded_meals({}) == {}


DAY_TOUR = {"itineraries": "Pick up in Ostley\nVisit Orvel Abbey\nLunch at a recommended restaurant\nDrive back",
            "exclusions": "Entry fees\nMeals or refreshments", "inclusions": "English speaking chauffeur guide"}


@pytest.mark.parametrize("text", [
    "This 1 day tour from Ostley visits Orvel Abbey and the old fort, with lunch and a return by road to Ostley.",
    "One-day road trip from Ostley visiting Orvel Abbey, plus lunch and Fenmoor Lake.",
    "The stops are the gardens and Orvel Abbey, with lunch at a recommended restaurant in between.",
    "Lunch is included.", "The day includes a local lunch.", "Meals: breakfast, lunch.", "Lunch provided.",
])
def test_a_promised_meal_the_source_leaves_out(text):
    got = mp.promised_meals(DAY_TOUR, {"seo_meta": text})
    assert [(x["field"], x["exclusion"]) for x in got] == [("seo_meta", "Meals or refreshments")], text
    assert mp.promised_meals({**DAY_TOUR, "exclusions": "Meals (unless otherwise stated)"}, {"seo_meta": text}) == []


@pytest.mark.parametrize("text", [
    "Lunch stop (not included).", "A day trip with a lunch stop.", "The tour has a guide and a lunch stop.",
    "A day trip with time for lunch.", "A walk with a stop for lunch at the lake.",
    "Lunch is taken at a recommended restaurant.", "After lunch the tour continues to the fort.",
    "A day trip with lunch at your own expense.", "Meals: none included.", "Lunch is not included.",
    "Guests bring their own breakfast, lunch and snacks.",
    "The walk ends with lunch by the river. Lunch and drinks are not included.",
])
def test_a_stop_or_a_meal_said_to_be_extra_passes(text):
    assert mp.promised_meals(DAY_TOUR, {"summary": text}) == [], text


@pytest.mark.parametrize("line", [
    "A buffet lunch will be served in the revolving restaurant.", "Enjoy a rice and curry lunch",
    "Picnic lunch by the river", "Ride to the fort (B, L)", "Meals: L, D",
    "The guide takes you to a local place to enjoy a lunch of traditional dim sum.",
])
def test_a_meal_the_source_gives_itself_passes(line):
    tour = {**DAY_TOUR, "itineraries": f"Visit Orvel Abbey\n{line}\nDrive back"}
    assert mp.promised_meals(tour, {"seo_meta": "A day at Orvel Abbey, with lunch.", "itineraries":
                                    "Day 1 — Orvel Abbey\nThe group visits the abbey, with lunch."}) == []


def test_each_day_is_read_against_its_own_source():
    """"Meals: breakfast, lunch" on a day whose source only says "after lunch", in a tour that leaves every lunch out."""
    tour = {"exclusions": "Lunch and Dinner for the entire trip", "inclusions": "Breakfast every morning",
            "itineraries": "Day 1: Ostley\nAfter lunch, explore the market.\nDay 2: Fenmoor\nPicnic lunch at the lake."}
    page = {"itineraries": "Day 1 — Ostley\nThe group explores the market.\nMeals: breakfast, lunch.\n\n"
                           "Day 2 — Fenmoor\nThe group goes to the lake.\nMeals: breakfast, lunch."}
    got = mp.promised_meals(tour, page)
    assert [(x["field"], x["sentence"], x["meal"]) for x in got] == [
        ("itineraries", "Meals: breakfast, lunch.", "lunch")]


# ── validate, the route, the meta call ───────────────────────────────────────────────────────────

TOUR = {**DAY_TOUR, "name": "Orvel Abbey Day Tour", "duration": "1 day"}


def _state(summary: str, **over) -> dict:
    generated = {"name": "Orvel Abbey Day Tour", "subtitle": "A day at the abbey", "summary": summary,
                 "highlights": ["Orvel Abbey", "Old fort", "Fenmoor Lake"], "seo_title": "Orvel Abbey day tour",
                 "itineraries": "Day 1 — Orvel Abbey\nThe group visits the abbey and drives back to Ostley by road.",
                 "seo_meta": "A walk."}
    return {"tour": TOUR, "generated": generated, "retry_count": 0, "writer_version": "v2", "quality_score": 10.0,
            **over}


CLEAN = "A day at the abbey. Best from April to June. Lunch stop (not included)."
MEAL = "A day at the abbey, with lunch."


def test_validate_refuses_the_wording_and_quotes_it_to_the_writer():
    from api.routers.admin_pipeline import _is_publishable

    out = g.validate_node(_state(f"A day at the abbey. {NAMED}"))
    assert "FORBIDDEN_WORD" in out["failure_codes"] and "FORBIDDEN_WORD" in g.hard_block_codes(out)
    assert f'summary: "{NAMED}"' in out["feedback"]
    assert not _is_publishable({**out, "brand_audit_status": "fixed", "quality_score": 10.0})
    clean = g.validate_node(_state(CLEAN))
    assert "FORBIDDEN_WORD" not in clean["failure_codes"]
    assert not [f for f in clean["quality_shadow"] if f["detector"] == "meal_promise"]


def test_a_promised_meal_is_recorded_and_quoted_but_never_a_failure_code():
    out, clean = g.validate_node(_state(MEAL)), g.validate_node(_state(CLEAN))
    assert out["failure_codes"] == clean["failure_codes"] and out["quality_score"] == clean["quality_score"]
    assert f'summary: "{MEAL}" (not included: Meals or refreshments)' in out["feedback"]
    assert [(f["code"], f["mode"]) for f in out["quality_shadow"] if f["detector"] == "meal_promise"] == [
        ("INCLUSION_CONTRADICTED", "shadow")]


def test_a_tenant_rewrite_is_not_checked():
    """Its source is the Master text, and the Masters written before this still hold both."""
    state = _state(f"{MEAL} {NAMED}", is_tenant_rewrite=True)
    assert copy_guards.check(state, state["generated"]) == ([], [], [])
    assert not copy_guards.wants_redraft(state) and not copy_guards.names_source(state)
    assert "FORBIDDEN_WORD" not in g.validate_node(state)["failure_codes"]


@pytest.mark.parametrize("summary,first,second", [
    (NAMED, "retry", "hitl"),       # hard: one redraft, then a person
    (MEAL, "retry", "done"),        # a warning: one redraft, then recorded only
    (CLEAN, "done", "done"),
])
def test_either_one_is_redrafted_once(summary, first, second):
    state = g.validate_node(_state(summary))
    state = {**state, "failure_codes": [c for c in state["failure_codes"] if c == "FORBIDDEN_WORD"],
             "quality_score": 10.0}
    assert s1_train.route_after_judge(state) == first
    assert s1_train.route_after_judge({**state, "retry_count": 1}) == second


SOURCE_DAYS = ("Day 1: Ostley\nVisit the old fort.\nMeals: Not specified\nOvernight: Ostley. Distance: not stated.\n"
               "Day 2: Fenmoor\nWalk round the lake.\nMeals: Not provided\nAccommodation: not given\n- Distance: None stated")


def test_the_lines_code_copies_from_the_source_never_fire_the_guard():
    """The S1 train drops the writer's fact lines and adds the source's own, so a redraft could never clear one."""
    tour = {"name": "Ostley and Fenmoor", "duration": "2 days", "itineraries": SOURCE_DAYS}
    facts = v2.build_fact_table(tour)
    plan = v2.day_plan(tour)
    assert plan["mode"] == "source_days"
    page, report = s1_train.compose_itineraries(
        [{"day": 1, "title": "Ostley", "body": "The group visits the old fort.\nMeals: not specified."},
         {"day": 2, "title": "Fenmoor", "body": "The group walks round the lake."}], tour, facts, plan)
    assert page.splitlines() == ["Day 1 — Ostley", "The group visits the old fort.", "Overnight: Ostley.", "",
                                 "Day 2 — Fenmoor", "The group walks round the lake.", "Meals: Not provided"]
    assert report["source_fact_lines"] == 2
    state = _state(CLEAN)
    state["generated"]["itineraries"] = page
    assert "FORBIDDEN_WORD" not in g.validate_node(state)["failure_codes"]
    assert not copy_guards.names_source(state)


# ── the settings of the two checks ───────────────────────────────────────────────────────────────

def _route(summary: str, retry_count: int = 0) -> str:
    state = g.validate_node(_state(summary))
    return s1_train.route_after_judge({
        **state, "failure_codes": [c for c in state["failure_codes"] if c == "FORBIDDEN_WORD"], "quality_score": 10.0,
        "retry_count": retry_count})


def _readers(summary: str) -> dict:
    """What each place that acts on the source wording says about a page."""
    from api.routers.admin_pipeline._shared import _derive_field_failures

    out = g.validate_node(_state(summary))
    content = {"aa_summary": summary}
    contract = fc.check_s1(fc.S1Input(content=_state(summary)["generated"], source=TOUR, writer_version="v2",
                                      grounding_ran=True, quality_score=9.0), exit="done", actual="approved")
    return {"validate": "FORBIDDEN_WORD" in out["failure_codes"], "feedback": "names the text" in str(out["feedback"]),
            "recorded": [f["code"] for f in out["quality_shadow"] if f["detector"] == "source_wording"],
            "block": "FORBIDDEN_WORD" in contract.codes(fc.BLOCK), "warn": "FORBIDDEN_WORD" in contract.codes(fc.WARN),
            "marks": len(rd._forbidden_findings(content, [], "", [], frozenset())),
            "queue": len(_derive_field_failures(content, ["FORBIDDEN_WORD"])),
            "meta": any("names the text" in p for p in copy_guards.meta_problems(TOUR, {"seo_meta": summary}))}


@pytest.mark.parametrize("mode,routes,want", [
    ("enforce", ("retry", "hitl"), {"validate": True, "feedback": True, "recorded": [], "block": True, "warn": False,
                                    "marks": 1, "queue": 1, "meta": True}),
    ("shadow", ("done", "done"), {"validate": False, "feedback": False, "recorded": ["FORBIDDEN_WORD"], "block": False,
                                  "warn": True, "marks": 0, "queue": 0, "meta": False}),
    ("off", ("done", "done"), {"validate": False, "feedback": False, "recorded": [], "block": False, "warn": False,
                               "marks": 0, "queue": 0, "meta": False}),
])
def test_every_reader_follows_the_source_wording_setting(mode, routes, want):
    with serve({cgm.SOURCE_WORDING_KEY: mode}):
        assert _readers(NAMED) == want
        assert (_route(NAMED), _route(NAMED, 1)) == routes


def test_a_word_of_the_forbidden_list_is_refused_in_every_mode():
    """The setting is about the source wording only, never the forbidden words that share its code."""
    word = g._VALIDATE_FORBIDDEN[0]
    for mode in ("enforce", "shadow", "off"):
        with serve({cgm.SOURCE_WORDING_KEY: mode}):
            got = _readers(f"A {word} day at the abbey.")
            assert got["validate"] and got["block"] and got["queue"] == 1, mode


@pytest.mark.parametrize("mode,first,feedback,recorded", [
    ("redraft", "retry", True, 1), ("shadow", "done", False, 1), ("off", "done", False, 0)])
def test_every_reader_follows_the_meal_setting(mode, first, feedback, recorded):
    with serve({cgm.MEAL_PROMISE_KEY: mode}):
        out = g.validate_node(_state(MEAL))
        assert ("a meal that is not included" in str(out["feedback"])) is feedback
        assert len([f for f in out["quality_shadow"] if f["detector"] == "meal_promise"]) == recorded
        assert bool(copy_guards.meta_problems(TOUR, {"seo_meta": MEAL})) is feedback
        assert (_route(MEAL), _route(MEAL, 1)) == (first, "done")


def test_the_meta_call_is_asked_again():
    facts = v2.build_fact_table(TOUR)
    meta = {"seo_title": "Orvel Abbey day tour", "seo_meta": "A day trip to Orvel Abbey and the old fort, plus lunch."}
    assert any("not included" in p for p in v2.meta_problems(meta, TOUR, facts, []))
    meta["seo_meta"] = "A day trip to Orvel Abbey, described in the source as the oldest abbey in the valley."
    assert any("names the text" in p for p in v2.meta_problems(meta, TOUR, facts, []))
    meta["seo_meta"] = "A day trip to Orvel Abbey and the old fort, with a lunch stop."
    assert not any("names the text" in p or "a meal" in p for p in v2.meta_problems(meta, TOUR, facts, []))


def test_the_writer_prompt_passes_its_own_rule_and_gives_both():
    system = v2.w_system_prompt([])
    assert "never mention the source" in system and "Best from April to June." in system
    assert "lunch stop (not included)" in system


# ── the exits that read a stored page ────────────────────────────────────────────────────────────

def test_the_s1_contract_blocks_the_stored_page():
    def found(summary):
        inp = fc.S1Input(content=_state(summary)["generated"], source=TOUR, writer_version="v2", grounding_ran=True,
                         quality_score=9.0)
        return fc.check_s1(inp, exit="done", actual="approved")

    bad = found(NAMED)
    assert "FORBIDDEN_WORD" in bad.codes(fc.BLOCK) and bad.verdict == fc.REVIEW
    assert any(f["detail"] == f"names its source: {NAMED}" for f in bad.findings)
    assert "FORBIDDEN_WORD" not in found(CLEAN).codes()


def test_the_reviewer_sees_the_words():
    content = {"aa_summary": f"A quiet valley. {NAMED}", "aa_highlights": ["Orvel Abbey"]}
    (hit,) = rd._forbidden_findings(content, [], "", [], frozenset())
    assert (hit["code"], hit["field"]) == (rd.FORBIDDEN_WORD, "aa_summary")
    assert content["aa_summary"][hit["start"]:hit["end"]] == "The source rates"


def test_the_review_queue_names_the_field():
    from api.routers.admin_pipeline._shared import _derive_field_failures

    gc = {"aa_summary": CLEAN, "aa_highlights": json.dumps(["Orvel Abbey", NAMED]), "aa_itineraries": "Day 1 — Ostley"}
    got = _derive_field_failures(gc, ["FORBIDDEN_WORD"])
    assert [(f["field"], f["reason"]) for f in got] == [("aa_highlights", f"names its source text: '{NAMED}'")]


# ── validation_feedback is gone; a body or a queued payload that still sends it is accepted ──────

def test_a_run_request_ignores_the_dropped_field():
    from api.routers.admin_pipeline import TourRunRequest

    req = TourRunRequest(tour_id="t", batch_id="b", tenant_id="x", validation_feedback=["old"])
    assert "validation_feedback" not in req.model_dump()


# ── the dry-run report ───────────────────────────────────────────────────────────────────────────

def _rows() -> list[dict]:
    base = {"country": "Nowhere", "aa_name": "Orvel", "src_itineraries": DAY_TOUR["itineraries"],
            "inclusions": DAY_TOUR["inclusions"], "exclusions": DAY_TOUR["exclusions"]}
    return [{**base, "tour_id": "t-named", "aa_highlights": json.dumps(["Orvel Abbey", NAMED])},
            {**base, "tour_id": "t-meal", "seo_meta": MEAL},
            {**base, "tour_id": "t-clean", "aa_summary": CLEAN},
            {"tour_id": "t-empty", "country": None, "aa_name": None}]


def test_the_report_lists_the_tours_to_repair():
    from scripts.aa1428 import copy_guards_report as rep

    lines, counts = rep.evaluate(_rows(), rep.load_modules())
    assert counts == {"active_tours": 4, "to_repair": 2, "source_wording": 1, "source_wording_sentences": 1,
                      "meal_promise": 1, "meals_left_out_of_the_tour": 3}
    assert [(x["tour_id"], len(x["source_wording"]), len(x["meal_promise"])) for x in lines] == [
        ("t-named", 1, 0), ("t-meal", 0, 1)]


def test_the_bundle_carries_both_modules(tmp_path):
    """The bundle's own copies are used, not the installed ones (an image before the deploy has neither)."""
    from scripts.aa1428 import copy_guards_report as rep

    out, rows = tmp_path / "bundle.py", tmp_path / "rows.jsonl"
    assert rep.main(["--bundle", str(out)]) == 0
    rows.write_text("\n".join(json.dumps(r) for r in _rows()), encoding="utf-8")
    probe = ("import runpy, sys; m = runpy.run_path(sys.argv[1], run_name='bundle');"
             "assert all(getattr(x, '__file__', None) is None for x in m['load_modules']());"
             "m['main'](['--jsonl', sys.argv[2]])")
    done = subprocess.run([sys.executable, "-c", probe, str(out), str(rows)], capture_output=True, text=True, check=True)
    assert json.loads(done.stdout.strip().splitlines()[-1])["to_repair"] == 2
