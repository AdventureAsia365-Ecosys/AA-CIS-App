"""AA-1428 — a written day that says the source has no details while the source describes that day is refused: the
wording table, the source-vs-page check, and every exit that reads it (validate, the final day guard, the S1 final
contract, the reviewer's day checks), plus the read-only dry-run report. Invented tours, no model, no database."""
import json
import subprocess
import sys

import pytest

from services.content_generation import graph as g
from services.content_generation.day_gap import day_gap_issue, itinerary_day_gap
from services.quality import final_contract as fc
from services.quality import review_days as rd
from services.quality.day_source_claim import denied_days, denies_source

CODE = "ITINERARY_DAY_COUNT_MISMATCH"
SOURCE = ("Day 1: Ostley to Fenmoor hut\nWalk up the forest road to the hut, 9 km.\n"
          "Day 2 Itinerary\nDay 2 Itinerary\nSunrise on Harrow Peak, then down to the road.\n"
          "Day 3: Ostley\nDrive home after breakfast.")
DENIAL = "The supplier provides no hourly plan for this day."
TOUR = {"name": "Harrow Peak Walk", "duration": "3 days", "itineraries": SOURCE}


def _page(day2: str) -> str:
    return ("Day 1 — Ostley to Fenmoor hut\nThe group walks up the forest road to the hut.\n\n"
            f"Day 2 — Harrow Peak\n{day2}\n\nDay 3 — Ostley\nAfter breakfast the group drives home.")


GOOD = _page("The group is on Harrow Peak for sunrise and then walks down to the road.")
BAD = _page(DENIAL)


@pytest.mark.parametrize("text", [
    DENIAL,
    "The source lists no trail details.",
    "The source offers no schedule for the walk.",
    "The supplier's text for day 3 has no description of the route.",
    "The source does not describe this day.",
    "The itinerary doesn't give any details for the final day.",
    "The source is blank for this day.",
    "No details are given for this day.",
    "No day-by-day information is available for this day.",
    "There is no text in the source for this day.",
    "Arrival in Ostley. Details of this day are not provided.",
    "The day is not described in the source.",
])
def test_wording_that_says_the_source_has_no_details(text):
    assert denies_source(text)


@pytest.mark.parametrize("text", [
    "",
    "The group walks to Harrow Peak, described in the source as the highest of the range.",
    "The source names 12 kinds of fern.",
    "The source has one paragraph for both days: rest at the lake.",
    "The group sleeps at Fenmoor hut. The source has no further details on this day.",
    "The source gives no distance for the walk.",
    "The source gives no meal details.",
    "The source does not state the overnight hotel.",
    "Lunch is not included.",
    "The day is free. No activities are planned.",
    "The schedule is not fixed: the guide adapts it to the weather.",
    "There is no road to the hut, so bags go up by mule.",
])
def test_other_wording_is_left_alone(text):
    assert denies_source(text) is None


def test_only_a_day_the_source_describes_is_denied():
    assert denied_days(SOURCE, BAD) == [{"day": 2, "quote": "supplier provides no hourly plan"}]
    assert denied_days(SOURCE, GOOD) == []
    empty = "Day 1: Ostley\nWalk.\nDay 2 Itinerary\nDay 2 Hiking Notes:\nDay 3: Home\nDrive."
    assert denied_days(empty, BAD) == []                                      # labels only: the page is right
    assert denied_days("Walk for three days between huts.", BAD) == []        # no block per day to compare with
    assert denied_days("Day 1: Ostley\nWalk.\nDay 2: Peak", "Day 1-2 — Walk\nNo details are given for these days.") == [
        {"day": 1, "quote": "No details are given"}, {"day": 2, "quote": "No details are given"}]


def _state(itinerary: str, **over) -> dict:
    generated = {"name": "Harrow Peak Walk", "subtitle": "Three days of walking", "summary": "A hut walk.",
                 "highlights": ["Fenmoor hut", "Harrow Peak", "Ostley"], "itineraries": itinerary,
                 "seo_title": "Harrow Peak walk", "seo_meta": "A walk."}
    return {"tour": TOUR, "generated": generated, "retry_count": 0, "writer_version": "v2", **over}


def test_validate_refuses_the_page_and_tells_the_writer_why():
    from api.routers.admin_pipeline import _is_publishable

    out = g.validate_node(_state(BAD))
    assert CODE in out["failure_codes"]
    assert 'Day 2 says the source has no details ("supplier provides no hourly plan")' in out["feedback"]
    assert CODE in g.hard_block_codes(out)
    assert not _is_publishable({**out, "brand_audit_status": "fixed", "quality_score": 10.0})
    assert CODE not in g.validate_node(_state(GOOD))["failure_codes"]


def test_a_tenant_rewrite_is_not_checked():
    """Its source is the Master text: a Master day that rightly says the supplier gives nothing is no description."""
    master = {**TOUR, "itineraries": BAD}
    assert CODE not in g.validate_node(_state(BAD, tour=master, is_tenant_rewrite=True))["failure_codes"]
    assert itinerary_day_gap(TOUR, BAD, any_form=True)["denied"] == []


def test_the_final_day_guard_reads_the_persisted_text():
    state = _state(BAD, failure_codes=[], feedback="", revalidate_ran=True, revalidate_passed=True)
    out = g.final_day_guard(state)
    assert out["failure_codes"] == [CODE] and out["revalidate_passed"] is False and out["day_guard_missing"] == []
    clean = _state(GOOD, failure_codes=[], feedback="", revalidate_ran=True, revalidate_passed=True)
    assert g.final_day_guard(clean) == clean


def test_a_missing_and_a_denied_day_are_both_named():
    gap = itinerary_day_gap(TOUR, BAD.split("\n\nDay 3")[0])
    assert gap["missing"] == [3] and [d["day"] for d in gap["denied"]] == [2]
    assert day_gap_issue(gap).startswith("Itinerary missing 1 day(s)") and "Day 2 says" in day_gap_issue(gap)
    assert day_gap_issue(None) == "" == day_gap_issue(itinerary_day_gap(TOUR, GOOD))


def test_the_s1_contract_blocks_the_stored_page():
    def codes(page):
        inp = fc.S1Input(content=_state(page)["generated"], source=TOUR, writer_version="v2", grounding_ran=True,
                         quality_score=9.0)
        return fc.check_s1(inp, exit="done", actual="approved")

    bad = codes(BAD)
    assert CODE in bad.codes(fc.BLOCK) and bad.verdict == fc.REVIEW
    assert any("day 2 says the source has no details" in f["detail"] for f in bad.findings)
    assert CODE not in codes(GOOD).codes()


def test_the_reviewer_sees_the_day():
    preamble, days = rd.split_days(BAD)
    found = [f for f in rd._structure_findings(preamble, days, BAD, TOUR) if f["severity"] == rd.BLOCK]
    assert [(f["code"], f["day"]) for f in found] == [(rd.DAY_MISSING, 2)]
    assert "the source describes that day" in found[0]["message"]


def test_the_meal_check_reads_every_block_of_a_repeated_day():
    from services.content_generation.brand_audit_node import source_day_meal_blocks

    src = "Day 1: Ostley\nDay 2 Itinerary\nDay 2 Itinerary\nUp to the hut.\nMeals: B, D"
    assert "Meals: B, D" in source_day_meal_blocks({"itineraries": src}, GOOD)[2]


# ── the dry-run report ───────────────────────────────────────────────────────────────────────────

def _rows() -> list[dict]:
    base = {"country": "Nowhere", "aa_name": "Walk"}
    return [{**base, "tour_id": "t-bad", "source": SOURCE, "written": BAD},
            {**base, "tour_id": "t-good", "source": SOURCE.replace("Day 2 Itinerary\nDay 2 Itinerary", "Day 2: Peak"),
             "written": GOOD},
            {**base, "tour_id": "t-unmarked", "source": "Walk for three days.", "written": BAD},
            {**base, "tour_id": "t-null", "source": None, "written": None}]


def test_the_report_counts_refused_tours_and_lost_blocks():
    from scripts.aa1428 import day_source_claim_report as rep

    lines, counts = rep.evaluate(_rows(), rep.load_modules())
    assert counts == {"active_tours": 4, "refused": 1, "said_only": 1, "lost_blocks": 1}
    assert [(x["list"], x["tour_id"]) for x in lines] == [("refused", "t-bad"), ("lost_blocks", "t-bad"),
                                                          ("said_only", "t-unmarked")]
    assert lines[1]["days"][0]["day"] == 2 and lines[1]["days"][0]["kept"] == len("Itinerary")


def test_the_bundle_runs_without_the_modules_of_the_checkout(tmp_path):
    """The bundle's own copies are used, not the installed ones (an image before the deploy has neither)."""
    from scripts.aa1428 import day_source_claim_report as rep

    out = tmp_path / "bundle.py"
    assert rep.main(["--bundle", str(out)]) == 0
    probe = ("import json, runpy, sys; m = runpy.run_path(sys.argv[1], run_name='bundle'); mods = m['load_modules']();"
             "assert all(getattr(x, '__file__', None) is None for x in mods);"
             "print(json.dumps(m['evaluate'](json.loads(sys.argv[2]), mods)[1]))")
    done = subprocess.run([sys.executable, "-c", probe, str(out), json.dumps(_rows())], capture_output=True, text=True,
                          check=True)
    assert json.loads(done.stdout.strip().splitlines()[-1])["refused"] == 1
