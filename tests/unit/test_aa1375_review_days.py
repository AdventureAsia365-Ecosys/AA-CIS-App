"""AA-1375 / AA-1376 / AA-1377 (S305) — services/quality/review_days.py: the Review Queue's per-day view of a tour's
current text. Checks:

1. split_days + join_days give the exact text back (byte for byte) for every shape: preamble, a ranged "Day 4-5"
   heading, an empty day, trailing blank lines, CRLF; an edit changes only its own day; an emptied day keeps the
   others; a day whose stored body was empty gets its new body on the next line;
2. day_diff lists only the days whose body changed;
3. findings carry the right day and the exact span: forbidden words (confirm), elephant riding (confirm), an unbacked
   meal line and clock time (confirm), the structure (empty day, missing source day, order, unreadable heading:
   block), broken markup, the SEO lengths and the other hard codes (block), a stored source-check sentence (warning)
   located in its day and dropped once rewritten;
4. publish_check: blockers stop it, confirm codes need the tick, nothing else does;
5. no model call: LLMClient and the Jev decide() raise if touched;
6. policy: a confirmable code the setting leaves out blocks, elephant riding stays a tick whatever the setting;
7. the preamble (the whole itinerary when no canonical heading can be read) is edited and checked like a day;
8. fact lines copied verbatim from the source day are marked (not findings).

Invented tour text only.
"""
from __future__ import annotations

from unittest.mock import patch

import pytest

from services.quality import review_days as rd
from services.quality.human_attest_settings import CONFIRMABLE

ALL = CONFIRMABLE    # the seeded default of cis.content.human_attest_confirm_codes

ITIN = (
    "Day 1 — Arrive in Quillmoor\n"
    "Meet your guide at the Brindle Inn and walk the old wharf lanes before a quiet evening.\n\n"
    "Day 2 — Ferns of the Larkspur Valley\n"
    "A stunning walk through fern gullies to the Larkspur falls, then a picnic by the pool.\n\n"
    "Day 3 — Otterbrook ridge\n"
    "Climb the Otterbrook ridge for wide views over the Tamsel plain and return by the river path.\n\n"
    "Day 4-5 — Two days on Merrow island\n"
    "Boat across to Merrow island and spend two slow days on its cliff trails and beaches.\n\n"
    "Day 6 — Depart\n"
    "Transfer to the Quillmoor station for your onward train."
)
SOURCE = {
    "name": "Quillmoor Coast Walk", "country": "Invented Land", "duration": "6 days",
    "itineraries": (
        "Day 1: Arrive Quillmoor. Guide meets you at the Brindle Inn, wharf walk.\n"
        "Day 2: Larkspur valley fern walk to the falls. Meals: lunch\n"
        "Day 3: Otterbrook ridge hike, views of the Tamsel plain.\n"
        "Day 4: Boat to Merrow island, cliff trail.\n"
        "Day 5: Merrow island beaches.\n"
        "Day 6: Transfer to Quillmoor station."
    ),
}
CONTENT = {
    "aa_name": "Quillmoor Coast Walk", "aa_subtitle": "Six days of ferns, ridges and island trails",
    "aa_summary": "A gentle coastal walk through fern valleys and over a quiet island.",
    "aa_description": "Walk the coast of Quillmoor at an easy pace.",
    "aa_highlights": ["Fern gullies of the Larkspur valley", "Views from Otterbrook ridge",
                      "Cliff trails of Merrow island"],
    "aa_itineraries": ITIN, "mobile_card_text": "Ferns, ridges and an island.",
    "seo_title": "Quillmoor Coast Walk: 6 days of ferns and island trails",
    "seo_meta": ("Walk the Quillmoor coast over six easy days, from the fern gullies of Larkspur valley to the "
                 "cliff trails and quiet beaches of Merrow island."),
}


def _view(content=None, source=None, **kw):
    return rd.findings(content or CONTENT, source=source or SOURCE, forbidden_words=kw.pop("words", ["stunning"]),
                       confirmable=kw.pop("confirmable", ALL), **kw)


def _codes(view, severity=None):
    return [f["code"] for f in view["findings"] if severity is None or f["severity"] == severity]


# ── 1. round trip ─────────────────────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("text", [
    ITIN,
    "Intro line about the walk.\n\n" + ITIN + "\n\n\n",
    ITIN.replace("\n", "\r\n"),
    "Day 1 — Arrive\n\nDay 2 — Walk\nA walk by the Tamsel river.\n",
    "",
    "No headings at all, just prose about the Tamsel plain.",
    "Day 1 — Arrive\nText\n\n\nDay 1 — Arrive again\nMore text  \n\n",
])
def test_an_unedited_itinerary_reassembles_byte_for_byte(text):
    preamble, days = rd.split_days(text)
    assert rd.join_days(preamble, days) == text
    assert rd.join_days(preamble, days, {}) == text


def test_the_ranged_heading_is_one_day_block():
    _p, days = rd.split_days(ITIN)
    assert [(d.first, d.last) for d in days] == [(1, 1), (2, 2), (3, 3), (4, 5), (6, 6)]
    assert days[3].title == "Two days on Merrow island"
    assert days[3].heading == "Day 4-5 — Two days on Merrow island"


def test_an_edit_changes_only_its_own_day():
    preamble, days = rd.split_days(ITIN)
    out = rd.join_days(preamble, days, {1: "  A calm walk through fern gullies to the Larkspur falls.  "})
    assert out == ITIN.replace(days[1].body, "A calm walk through fern gullies to the Larkspur falls.")
    _p2, again = rd.split_days(out)
    assert [d.body for i, d in enumerate(again) if i != 1] == [d.body for i, d in enumerate(days) if i != 1]


def test_an_emptied_day_keeps_its_heading_and_the_other_days():
    preamble, days = rd.split_days(ITIN)
    out = rd.join_days(preamble, days, {2: ""})
    _p, again = rd.split_days(out)
    assert len(again) == 5 and again[2].body == "" and again[3].body == days[3].body


def test_a_day_with_an_empty_stored_body_gets_its_text_under_the_heading():
    text = "Day 1 — Arrive\n\nDay 2 — Walk\nA walk by the Tamsel river."
    preamble, days = rd.split_days(text)
    out = rd.join_days(preamble, days, {0: "Meet at the Brindle Inn."})
    assert out == "Day 1 — Arrive\nMeet at the Brindle Inn.\n\nDay 2 — Walk\nA walk by the Tamsel river."


# ── 2. day diff ────────────────────────────────────────────────────────────────────────────────────────────────


def test_day_diff_lists_the_changed_days_only():
    after = ITIN.replace("A stunning walk", "A calm walk")
    assert rd.day_diff(ITIN, after) == [{
        "day": 2, "before": rd.split_days(ITIN)[1][1].body, "after": rd.split_days(after)[1][1].body}]
    assert rd.day_diff(ITIN, ITIN) == []


# ── 3. findings ────────────────────────────────────────────────────────────────────────────────────────────────


def test_a_forbidden_word_is_tied_to_its_day_with_its_span():
    view = _view()
    fw = [f for f in view["findings"] if f["code"] == rd.FORBIDDEN_WORD]
    assert len(fw) == 1
    f = fw[0]
    body = view["days"][1]["body"]
    assert (f["day"], f["day_index"], f["field"], f["severity"]) == (2, 1, "aa_itineraries", rd.CONFIRM)
    assert body[f["start"]:f["end"]] == "stunning"
    assert view["days"][1]["findings"] >= 1


def test_a_forbidden_word_in_another_field_carries_the_field_span():
    content = {**CONTENT, "aa_highlights": ["Fern gullies", "A stunning ridge view", "Cliff trails"]}
    f = next(f for f in _view(content)["findings"] if f["field"] == "aa_highlights")
    assert (f["item"], f["day"], content["aa_highlights"][1][f["start"]:f["end"]]) == (1, None, "stunning")


def test_elephant_riding_is_highlighted_for_confirmation():
    content = {**CONTENT, "aa_itineraries": ITIN.replace("Climb the Otterbrook ridge",
                                                          "Ride an elephant up the Otterbrook ridge")}
    view = _view(content)
    f = next(f for f in view["findings"] if f["code"] == rd.ELEPHANT_RIDING)
    assert f["day"] == 3 and f["severity"] == rd.CONFIRM
    assert "elephant" in view["days"][2]["body"][f["start"]:f["end"]].lower()


def test_an_unbacked_meal_line_and_clock_time_need_a_confirmation():
    content = {**CONTENT, "aa_itineraries": ITIN.replace(
        "Climb the Otterbrook ridge for wide views over the Tamsel plain and return by the river path.",
        "Start at 6:30 am and climb the Otterbrook ridge. Dinner is included at the lodge.")}
    view = _view(content)
    by = {f["code"]: f for f in view["findings"] if f["day"] == 3}
    body = view["days"][2]["body"]
    assert body[by[rd.CLOCK_TIME_UNBACKED]["start"]:by[rd.CLOCK_TIME_UNBACKED]["end"]] == "6:30 am"
    assert body[by[rd.MEAL_CLAIM_UNBACKED]["start"]:by[rd.MEAL_CLAIM_UNBACKED]["end"]] == \
        "Dinner is included at the lodge."


def test_the_day_structure_blocks():
    itin = ITIN.replace("Day 3 — Otterbrook ridge\nClimb the Otterbrook ridge for wide views over the Tamsel plain "
                        "and return by the river path.\n\n", "")          # day 3 dropped
    itin = itin.replace("Boat across to Merrow island", "Boat across.\nDay 5: Merrow beaches\nThen to Merrow island")
    itin = itin.replace("Transfer to the Quillmoor station for your onward train.", "")   # day 6 emptied
    view = _view({**CONTENT, "aa_itineraries": itin})
    blocks = {(f["code"], f["day"]) for f in view["findings"] if f["severity"] == rd.BLOCK}
    assert (rd.DAY_MISSING, 3) in blocks
    assert (rd.EMPTY_DAY, 6) in blocks
    bad = next(f for f in view["findings"] if f["code"] == rd.DAY_HEADING_UNREADABLE)
    day = next(d for d in view["days"] if d["index"] == bad["day_index"])
    assert day["body"][bad["start"]:bad["end"]] == "Day 5: Merrow beaches"


def test_days_out_of_order_and_no_heading_at_all_block():
    swapped = "Day 2 — B\nWalk the Tamsel plain today.\n\nDay 1 — A\nArrive at the Brindle Inn today."
    assert rd.DAY_ORDER in _codes(_view({**CONTENT, "aa_itineraries": swapped}, source={"itineraries": ""}))
    plain = _view({**CONTENT, "aa_itineraries": "We walk for six days along the coast."}, source={"itineraries": ""})
    assert (rd.DAY_HEADING_UNREADABLE, None) in {(f["code"], f["day"]) for f in plain["findings"]}


def test_broken_markup_blocks_with_its_position():
    content = {**CONTENT, "aa_description": "Walk <b>the coast of Quillmoor at an easy pace."}
    f = next(f for f in _view(content)["findings"] if f["code"] == rd.BROKEN_MARKUP)
    assert f["field"] == "aa_description" and content["aa_description"][f["start"]:f["end"]] == "<b>"
    ok = {**CONTENT, "aa_description": "Walk <b>the coast</b> at an easy pace.<br>"}
    assert rd.BROKEN_MARKUP not in _codes(_view(ok))


def test_the_seo_lengths_and_empty_fields_block():
    from services.content_generation.seo_meta_utils import SEO_META_MAX, SEO_TITLE_MAX
    content = {**CONTENT, "seo_title": "T" * (SEO_TITLE_MAX + 4), "seo_meta": "A walk. " * (SEO_META_MAX // 8 + 2),
               "aa_subtitle": ""}
    by = {f["code"]: f for f in _view(content)["findings"] if f["severity"] == rd.BLOCK}
    assert (by["SEO_TITLE_TOO_LONG"]["start"], by["SEO_TITLE_TOO_LONG"]["end"]) == (SEO_TITLE_MAX, SEO_TITLE_MAX + 4)
    assert "SEO_META_TOO_LONG" in by
    assert by["MISSING_FIELD"]["field"] == "aa_subtitle"


def test_the_clean_tour_has_no_block():
    assert _codes(_view(words=[]), rd.BLOCK) == []
    assert _view(words=[])["counts"][rd.BLOCK] == 0


def test_a_stored_source_check_sentence_is_located_in_its_day_until_rewritten():
    unsupported = [{"field": "itineraries", "day": 4, "code": "UNSUPPORTED_CLAIM",
                    "sentence": "Boat across to Merrow island and spend two slow days on its cliff trails and beaches."}]
    view = _view(unsupported=unsupported)
    f = next(f for f in view["findings"] if f["code"] == "UNSUPPORTED_CLAIM")
    assert (f["day"], f["severity"]) == (4, rd.WARNING)
    assert view["days"][3]["body"][f["start"]:f["end"]] == unsupported[0]["sentence"]
    rewritten = {**CONTENT, "aa_itineraries": ITIN.replace("spend two slow days", "spend two days")}
    assert "UNSUPPORTED_CLAIM" not in _codes(_view(rewritten, unsupported=unsupported))


# ── 4. publish check ───────────────────────────────────────────────────────────────────────────────────────────


def test_publish_check_needs_the_tick_for_confirm_codes_only():
    out = rd.publish_check(CONTENT, source=SOURCE, confirmable=ALL, forbidden_words=["stunning"])
    assert out["blockers"] == [] and [f["code"] for f in out["unconfirmed"]] == [rd.FORBIDDEN_WORD]
    assert out["confirm_codes"] == [rd.FORBIDDEN_WORD]
    ok = rd.publish_check(CONTENT, source=SOURCE, confirmable=ALL, forbidden_words=["stunning"],
                          confirmed=[rd.FORBIDDEN_WORD])
    assert ok["blockers"] == [] and ok["unconfirmed"] == []


def test_publish_check_blockers_cannot_be_confirmed_away():
    content = {**CONTENT, "aa_itineraries": ITIN.replace("Transfer to the Quillmoor station for your onward train.", "")}
    out = rd.publish_check(content, source=SOURCE, confirmable=ALL,
                           confirmed=list(rd.CONFIRM_CODES) + [rd.EMPTY_DAY])
    assert [f["code"] for f in out["blockers"]] == [rd.EMPTY_DAY]


# ── 5. no model call ───────────────────────────────────────────────────────────────────────────────────────────


def test_no_model_or_jev_call_is_made():
    def boom(*_a, **_k):
        raise AssertionError("a model call was made")
    with patch("shared.llm_client.LLMClient.generate", boom), \
            patch("services.content_generation.brand_audit_node._jev_clears_meal_claims", boom):
        content = {**CONTENT, "aa_itineraries": ITIN + "\nDinner is included."}
        rd.findings(content, source=SOURCE, confirmable=ALL, forbidden_words=["stunning"])
        rd.publish_check(content, source=SOURCE, confirmable=ALL, forbidden_words=["stunning"])


# ── 6. policy: which findings a tick may clear (cis.content.human_attest_confirm_codes) ──────────────────────────


MEAL_CLOCK = ITIN.replace(
    "Climb the Otterbrook ridge for wide views over the Tamsel plain and return by the river path.",
    "Start at 6:30 am and climb the Otterbrook ridge. Dinner is included at the lodge.")


def test_a_confirmable_code_left_out_of_the_setting_blocks():
    content = {**CONTENT, "aa_itineraries": MEAL_CLOCK}
    sev = {f["code"]: f["severity"] for f in _view(content, confirmable=["meal_claim_unbacked"])["findings"]}
    assert sev[rd.FORBIDDEN_WORD] == rd.BLOCK
    assert sev[rd.CLOCK_TIME_UNBACKED] == rd.BLOCK
    assert sev[rd.MEAL_CLAIM_UNBACKED] == rd.CONFIRM
    out = rd.publish_check(content, source=SOURCE, confirmable=(), forbidden_words=["stunning"],
                           confirmed=list(rd.CONFIRM_CODES))
    assert {f["code"] for f in out["blockers"]} == {rd.FORBIDDEN_WORD, rd.CLOCK_TIME_UNBACKED, rd.MEAL_CLAIM_UNBACKED}


def test_elephant_riding_is_a_tick_whatever_the_setting():
    content = {**CONTENT, "aa_itineraries": ITIN.replace("Climb the Otterbrook ridge",
                                                          "Ride an elephant up the Otterbrook ridge")}
    for confirmable in ((), ALL):
        f = next(f for f in _view(content, confirmable=confirmable)["findings"] if f["code"] == rd.ELEPHANT_RIDING)
        assert f["severity"] == rd.CONFIRM


# ── 7. the preamble / an itinerary with no canonical heading ──────────────────────────────────────────────────


def test_an_itinerary_with_no_canonical_heading_is_one_editable_preamble():
    legacy = "Day 1: Arrive at the Brindle Inn.\nDay 2: A stunning fern walk."
    view = _view({**CONTENT, "aa_itineraries": legacy}, source={"itineraries": ""})
    assert view["days"] == [] and view["preamble"] == legacy
    bad = [f for f in view["findings"] if f["code"] == rd.DAY_HEADING_UNREADABLE]
    assert [legacy[f["start"]:f["end"]] for f in bad] == ["Day 1: Arrive at the Brindle Inn.",
                                                         "Day 2: A stunning fern walk."]
    assert all(f["day_index"] is None and f["severity"] == rd.BLOCK for f in bad)
    fw = next(f for f in view["findings"] if f["code"] == rd.FORBIDDEN_WORD)
    assert fw["day_index"] is None and legacy[fw["start"]:fw["end"]] == "stunning"
    fixed = rd.join_days(view["preamble"], [], {rd.PREAMBLE: "  Day 1 — Arrive\nAt the Brindle Inn.  "})
    assert fixed == "Day 1 — Arrive\nAt the Brindle Inn."
    assert rd.split_days(fixed)[1][0].body == "At the Brindle Inn."


def test_an_edited_preamble_keeps_the_days_and_a_blank_line_before_them():
    text = "Day 0: Before you go.\n\n" + ITIN
    preamble, days = rd.split_days(text)
    bad = next(f for f in _view({**CONTENT, "aa_itineraries": text})["findings"]
               if f["code"] == rd.DAY_HEADING_UNREADABLE)
    assert preamble[bad["start"]:bad["end"]] == "Day 0: Before you go."
    assert rd.join_days(preamble, days, {rd.PREAMBLE: "Pack light."}) == "Pack light.\n\n" + ITIN
    assert rd.join_days(preamble, days, {rd.PREAMBLE: "  "}) == ITIN


def test_an_empty_itinerary_is_a_missing_field_with_an_empty_preamble():
    view = _view({**CONTENT, "aa_itineraries": ""}, source={"itineraries": ""})
    assert view["days"] == [] and view["preamble"] == ""
    assert ("MISSING_FIELD", "aa_itineraries") in {(f["code"], f["field"]) for f in view["findings"]}


# ── 8. fact lines copied from the source ─────────────────────────────────────────────────────────────────────


def test_fact_lines_copied_from_the_source_day_are_marked():
    source = {**SOURCE, "itineraries": SOURCE["itineraries"].replace(
        "Day 3: Otterbrook ridge hike, views of the Tamsel plain.",
        "Day 3: Otterbrook ridge hike, views of the Tamsel plain.\nOvernight: Otterbrook hut\nDistance: 12 km")}
    itin = ITIN.replace("return by the river path.\n\n",
                        "return by the river path.\nOvernight: Otterbrook hut\nDistance: 14 km\n\n")
    view = _view({**CONTENT, "aa_itineraries": itin}, source=source)
    day3 = view["days"][2]
    marked = [day3["body"][x["start"]:x["end"]] for x in day3["source_facts"]]
    assert marked == ["Overnight: Otterbrook hut"]            # "Distance: 14 km" is not the source's line
    assert all(d["source_facts"] == [] for d in view["days"] if d["index"] != 2)
    assert not any(f["code"] == "SOURCE_FACT" for f in view["findings"])
