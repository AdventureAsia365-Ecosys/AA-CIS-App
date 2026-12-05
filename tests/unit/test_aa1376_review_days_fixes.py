"""AA-1376 (S305) follow-up of the Review Queue per-day editor, from the live check of the merged editor. Checks:

1. source fact marking per clause: a fact clause is matched wherever it sits in a line (the writer puts "Overnight:
   hut. Meals: breakfast, lunch." on one line, or after the day's prose), case, spacing and the end stop aside;
   "Accommodation" / "Hotel" / "Overnight" are one fact; meals compare as a SET (words or codes); the span is the
   clause; a different value or meal set is not marked;
2. the source meal reader finds a "Meals:" label inside a line (after the day's prose), only with a separator and a
   meal value, cut at the sentence end; the brand audit's meal check and the Review Queue's MEAL_CLAIM_UNBACKED no
   longer flag a page meal line such a source day states, and prose is still not read as a meal list;
3. day headings: a forbidden word or a riding phrase in a heading is a finding with part "heading" and its span in
   the heading; it counts for the day and for publish; the title after the locked "Day N — " prefix is editable
   (join_days titles), an empty title keeps the stored heading, the day numbers never change; day_diff records a
   heading change.

Invented tour text only.
"""
from __future__ import annotations

import pytest

from services.content_generation import brand_audit_node as ba
from services.quality import review_days as rd
from services.quality.human_attest_settings import CONFIRMABLE

ITIN = (
    "Day 1 — Arrive in Quillmoor\n"
    "Meet your guide at the Brindle Inn and walk the old wharf lanes.\n\n"
    "Day 2 — Ferns of the Larkspur Valley\n"
    "A walk through fern gullies to the Larkspur falls.\n\n"
    "Day 3 — Otterbrook ridge\n"
    "Climb the Otterbrook ridge and return by the river path.\n\n"
    "Day 4-5 — Two days on Merrow island\n"
    "Boat across to Merrow island for two slow days on its cliff trails.\n\n"
    "Day 6 — Depart\n"
    "Transfer to the Quillmoor station."
)
SOURCE_DAYS = (
    "Day 1: Arrive Quillmoor. Guide meets you at the Brindle Inn.\n"
    "Day 2: Larkspur valley fern walk to the falls.\n"
    "Day 3: Otterbrook ridge hike.\n"
    "Day 4: Boat to Merrow island, cliff trail.\n"
    "Day 5: Merrow island beaches.\n"
    "Day 6: Transfer to Quillmoor station."
)
CONTENT = {
    "aa_name": "Quillmoor Coast Walk", "aa_subtitle": "Six days of ferns, ridges and island trails",
    "aa_summary": "A gentle coastal walk through fern valleys and over a quiet island.",
    "aa_description": "Walk the coast of Quillmoor at an easy pace.",
    "aa_highlights": ["Fern gullies of the Larkspur valley", "Cliff trails of Merrow island"],
    "aa_itineraries": ITIN, "mobile_card_text": "Ferns, ridges and an island.",
    "seo_title": "Quillmoor Coast Walk: 6 days of ferns and island trails",
    "seo_meta": ("Walk the Quillmoor coast over six easy days, from the fern gullies of Larkspur valley to the "
                 "cliff trails and quiet beaches of Merrow island."),
}


def _source(day3: str) -> dict:
    return {"name": "Quillmoor Coast Walk", "country": "Invented Land", "duration": "6 days",
            "itineraries": SOURCE_DAYS.replace("Day 3: Otterbrook ridge hike.",
                                               "Day 3: Otterbrook ridge hike.\n" + day3)}


def _view(itin: str = ITIN, day3_source: str = "", words=("stunning",), confirmable=CONFIRMABLE, **content):
    return rd.findings({**CONTENT, "aa_itineraries": itin, **content}, source=_source(day3_source),
                       forbidden_words=list(words), confirmable=confirmable)


def _day3(itin_tail: str) -> str:
    return ITIN.replace("return by the river path.\n\n", "return by the river path." + itin_tail + "\n\n")


def _marked(view, index=2) -> list[str]:
    day = view["days"][index]
    return [day["body"][x["start"]:x["end"]] for x in day["source_facts"]]


# ── 1. source facts per clause ───────────────────────────────────────────────────────────────────────────────────


def test_merged_fact_clauses_on_one_line_are_each_marked():
    view = _view(_day3("\nOvernight: hut. Meals: breakfast, lunch."),
                 "Accommodation: Hut\nMeals: Breakfast, Lunch")
    assert _marked(view) == ["Overnight: hut.", "Meals: breakfast, lunch."]
    assert all(d["source_facts"] == [] for d in view["days"] if d["index"] != 2)
    assert not any(f["code"] == rd.MEAL_CLAIM_UNBACKED for f in view["findings"])


def test_a_fact_sentence_after_the_prose_is_marked_by_its_own_span():
    view = _view(_day3(" Overnight: Otterbrook hut."), "Overnight: Otterbrook Hut")
    day = view["days"][2]
    assert _marked(view) == ["Overnight: Otterbrook hut."]
    assert day["body"][:day["source_facts"][0]["start"]].endswith("river path. ")


@pytest.mark.parametrize("page,source", [
    ("\nMeals: lunch and breakfast.", "Meals: B, L"),                 # words vs codes, any order
    ("\nMeals: breakfast, lunch", "Otterbrook ridge hike (B, L)"),   # a meal-code group on the prose line
    ("\nDistance: 12.5 km.", "Distance: 12.5 km"),                    # a decimal is not a sentence stop
    ("\nHotel: the Otterbrook hut", "Overnight: Otterbrook hut"),     # "Hotel" and "Overnight": one fact
    ("\nDriving time: approx. 6 hours.", "Driving time: approx. 6 hours"),   # an abbreviation stop is not the end
    ("\nOvernight: St. Velmora lodge.", "Overnight: St. Velmora lodge"),
], ids=["meal-words-vs-codes", "meal-code-group", "decimal", "stay-kind", "approx-same", "saint-same"])
def test_the_same_fact_in_other_words_is_marked(page, source):
    view = _view(_day3(page), source)
    assert _marked(view) == [page.strip()]


@pytest.mark.parametrize("page,source", [
    ("\nMeals: breakfast, dinner.", "Meals: Breakfast, Lunch"),       # another meal set
    ("\nMeals: breakfast.", "Meals: Breakfast, Lunch"),               # a part of the set is not a copy
    ("\nDistance: 14 km.", "Distance: 12 km"),                        # another value
    ("\nOvernight: Velmora lodge.", "Distance: 12 km"),              # a fact the source day does not state
    ("\nMeals: breakfast at the hut.", "Meals: Breakfast"),           # not a plain meal list
    ("\nDriving time: approx. 6 hours.", "Driving time: approx. 3 hours"),   # the value goes on after "approx."
    ("\nOvernight: St. Velmora lodge.", "Overnight: St. Otterbrook inn"),     # ... and after "St."
    ("\nDistance: ca. 40 km", "Distance: ca. 12 km"),
    ("\nOvernight: Mt. Kelvar hut. Meals: B.", "Overnight: Mt. Brenna hut"),
    ("\nDriving: 3 hrs. by jeep, then 2 hrs. on foot.", "Driving: 3 hrs. by boat"),
], ids=["meal-set", "meal-subset", "distance", "unstated", "meal-prose", "approx", "saint", "circa", "mount",
        "hours-unit"])
def test_another_value_is_not_marked(page, source):
    assert _marked(_view(_day3(page), source)) == []


def test_fact_clauses_split_a_line_at_each_label_and_stop():
    line = "Climb the ridge. Overnight: Velmora lodge Meals: B, L; Distance: 9.5 km."
    got = [(line[s:e], kind, value) for s, e, kind, value in rd.fact_clauses(line)]
    assert got == [("Overnight: Velmora lodge", "stay", "Velmora lodge"), ("Meals: B, L;", "meals", "B, L"),
                   ("Distance: 9.5 km.", "distance", "9.5 km")]


@pytest.mark.parametrize("line,clauses", [
    ("Driving time: approx. 6 hours. Overnight: St. Velmora lodge.",
     [("Driving time: approx. 6 hours.", "approx. 6 hours"), ("Overnight: St. Velmora lodge.", "St. Velmora lodge")]),
    ("Distance: 40 km. Afternoon free.", [("Distance: 40 km.", "40 km")]),       # a stop before a sentence ends it
    ("Overnight: Velmora lodge. Dinner by the fire.", [("Overnight: Velmora lodge.", "Velmora lodge")]),
    ("Overnight: Mt. Kelvar hut", [("Overnight: Mt. Kelvar hut", "Mt. Kelvar hut")]),
], ids=["approx-and-saint", "unit-then-sentence", "sentence-after", "mount-to-line-end"])
def test_an_abbreviation_stop_does_not_end_the_clause(line, clauses):
    assert [(line[s:e], value) for s, e, _kind, value in rd.fact_clauses(line)] == clauses


# ── 2. the source meal label inside a line ───────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("block,meals", [
    ("Ridge hike, then overnight at the Velmora Hotel Meals: Breakfast, Dinner", {"B", "D"}),
    ("Ridge hike. Meals: B, L. After lunch, walk down to the dinner spot.", {"B", "L"}),
    ("Ridge hike. Meal - lunch", {"L"}),
    ("Ridge hike. Meals: Lunch not included", set()),
    ("Hearty meals - the cook makes dinner by the fire.", set()),        # prose: the value is not a meal word
    ("Ridge hike with simple meals: nothing fancy, dinner by the fire.", set()),
    ("Meals: Dinner on the boat", {"D"}),                               # the line-start label is unchanged
], ids=["after-prose", "cut-at-sentence-end", "dash", "negated", "prose-dash", "prose-colon", "line-start"])
def test_the_source_meal_label_is_read_inside_a_line(block, meals):
    assert ba._source_day_meals(block) == meals


def test_a_page_meal_line_an_inline_source_label_states_is_backed():
    block = "Ridge hike, then overnight at the Velmora Hotel Meals: Breakfast, Dinner"
    assert ba.source_backed_meal_line("Meals: breakfast, dinner.", block)
    assert not ba.source_backed_meal_line("Meals: breakfast, lunch, dinner.", block)


def test_the_review_queue_no_longer_flags_a_meal_line_an_inline_source_label_states():
    source = "Ridge hike, then overnight at the Velmora Hotel Meals: Breakfast, Dinner"
    view = _view(_day3(" Meals: breakfast, dinner."), source)
    assert rd.MEAL_CLAIM_UNBACKED not in [f["code"] for f in view["findings"]]
    assert _marked(view) == ["Meals: breakfast, dinner."]
    flagged = _view(_day3(" Meals: breakfast, lunch."), source)
    assert rd.MEAL_CLAIM_UNBACKED in [f["code"] for f in flagged["findings"]]


# ── 3. day headings ──────────────────────────────────────────────────────────────────────────────────────────────

STUNNING = ITIN.replace("Day 2 — Ferns of the Larkspur Valley", "Day 2 — Stunning ferns of the Larkspur Valley")


def test_a_forbidden_word_in_a_heading_is_a_finding_with_its_heading_span():
    view = _view(STUNNING)
    f = next(f for f in view["findings"] if f["code"] == rd.FORBIDDEN_WORD)
    day = view["days"][1]
    assert (f["day"], f["day_index"], f["part"], f["severity"]) == (2, 1, rd.HEADING, rd.CONFIRM)
    assert day["heading"][f["start"]:f["end"]] == "Stunning"
    assert day["findings"] == 1 and day["heading_prefix"] == "Day 2 — "
    assert all(x["part"] is None for x in _view()["findings"])


def test_a_heading_finding_counts_at_publish():
    tick = rd.publish_check({**CONTENT, "aa_itineraries": STUNNING}, source=_source(""), confirmable=CONFIRMABLE,
                            forbidden_words=["stunning"])
    assert [f["code"] for f in tick["unconfirmed"]] == [rd.FORBIDDEN_WORD]
    block = rd.publish_check({**CONTENT, "aa_itineraries": STUNNING}, source=_source(""), confirmable=(),
                             forbidden_words=["stunning"])
    assert [(f["code"], f["part"]) for f in block["blockers"]] == [(rd.FORBIDDEN_WORD, rd.HEADING)]


def test_a_riding_phrase_in_a_heading_is_a_tick():
    itin = ITIN.replace("Day 3 — Otterbrook ridge", "Day 3 — Elephant ride up the Otterbrook ridge")
    view = _view(itin)
    f = next(f for f in view["findings"] if f["code"] == rd.ELEPHANT_RIDING)
    assert (f["day_index"], f["part"], f["severity"]) == (2, rd.HEADING, rd.CONFIRM)
    assert view["days"][2]["heading"][f["start"]:f["end"]].lower().startswith("elephant")


def test_the_heading_title_is_edited_after_its_locked_prefix():
    preamble, days = rd.split_days(STUNNING)
    out = rd.join_days(preamble, days, titles={1: "  Ferns of the   Larkspur Valley \n"})
    assert out == ITIN
    ranged = rd.join_days(preamble, days, titles={3: "Merrow island"})
    assert "Day 4-5 — Merrow island\nBoat across" in ranged
    _p, again = rd.split_days(ranged)
    assert [(d.first, d.last) for d in again] == [(d.first, d.last) for d in days]
    assert rd.join_days(preamble, days, titles={1: "   "}) == STUNNING       # an empty title keeps the heading
    crlf = STUNNING.replace("\n", "\r\n")
    p2, d2 = rd.split_days(crlf)
    assert rd.join_days(p2, d2, titles={1: "Ferns of the Larkspur Valley"}) == ITIN.replace("\n", "\r\n")


def test_title_and_body_edits_go_together():
    preamble, days = rd.split_days(STUNNING)
    out = rd.join_days(preamble, days, {1: "A calm fern walk."}, titles={1: "Larkspur ferns"})
    assert "Day 2 — Larkspur ferns\nA calm fern walk.\n\nDay 3" in out


def test_day_diff_records_a_heading_change():
    diff = rd.day_diff(STUNNING, ITIN)
    assert diff == [{"day": 2, "before": "A walk through fern gullies to the Larkspur falls.",
                     "after": "A walk through fern gullies to the Larkspur falls.",
                     "heading_before": "Day 2 — Stunning ferns of the Larkspur Valley",
                     "heading_after": "Day 2 — Ferns of the Larkspur Valley"}]
