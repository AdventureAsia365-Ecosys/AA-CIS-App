"""AA-1428 — "Remove this sentence" by code (services/quality/sentence_cut.py).

1. the cut: inside a paragraph, the first and last sentence, a whole paragraph with its blank line, a bullet, CRLF;
2. the whole sentence goes, also when the checker's piece stopped at "St.";
3. what is never cut: a fact line, riding, the only sentence, a day's only prose, the third highlight, an SEO text that
   would be too short, a title; and two cuts that are fine alone but not together;
4. the sentence after the cut that opens with "It" / "From there" is named;
5. other places: exact copies ticked; the same figure with the same noun, the same year or name listed unticked; "12 km"
   is not "12 rooms"; what the source has ties nothing together; a sensitive sentence is never ticked elsewhere;
6. the plan is the same for the same input, writes nothing, and a sentence that is gone is an error.
Invented tour text only."""
from __future__ import annotations

import copy

import pytest

from services.quality import sentence_cut as sc

SOURCE = {"name": "Quillmoor Coast Walk", "country": "Thailand", "duration": "3 days",
          "summary": "A coast walk with a visit to the chapel.",
          "itineraries": "Day 1: Arrive, walk 5 km.\nDay 2: Chapel of Quillmoor and the falls.\nDay 3: Home."}
CHAPEL = "The chapel was built in 1893 by sailors."
IT = "It still has its first bell."
META = ("Walk the Quillmoor coast over three easy days, from the old wharf lanes to the fern gullies and the high, "
        "quiet waterfalls of the Larkspur valley. The chapel was built in 1893 by sailors.")
FIELDS = {
    "aa_name": "Quillmoor Coast Walk", "aa_subtitle": "Three days by the sea",
    "aa_summary": f"A gentle walk along the coast. {CHAPEL} {IT}\n\nThe inn stands by the pier.\n\nTea is at five.",
    "aa_description": CHAPEL,
    "aa_highlights": ["The 1893 chapel above the bay", "Fern gullies near the falls", "Tea with the keeper", CHAPEL],
    "aa_itineraries": (f"Day 1 — Arrive\nMeet the guide. {CHAPEL} Walk 12 km along the bay.\nMeals: lunch, dinner.\n\n"
                       "Day 2 — Built in 1893\nVisit the chapel and its garden.\n\n"
                       "Day 3 — Home\nThe lodge has twelve rooms. A 12 km path leads home."),
    "mobile_card_text": "A coast walk.", "seo_title": "Quillmoor coast walk", "seo_meta": META,
}


def _plan(place, sentence, fields=FIELDS, take=None, source=SOURCE):
    return sc.plan(fields, source, {"day_index": None, "item": None, **place}, sentence, take)


def _cut(text, sentence):
    at = text.index(sentence)
    return sc.cut(text, at, at + len(sentence))[0]


@pytest.mark.parametrize("text,sentence,left", [
    ("One is here. Two is here. Three is here.", "Two is here.", "One is here. Three is here."),
    ("One is here. Two is here.", "One is here.", "Two is here."),
    ("One is here. Two is here.", "Two is here.", "One is here."),
    ("One is here.\n\nTwo is here.\n\nThree is here.", "Two is here.", "One is here.\n\nThree is here."),
    ("One is here.\n\nTwo is here.", "Two is here.", "One is here."),
    ("One is here.\n\nTwo is here.", "One is here.", "Two is here."),
    ("One is here.\nTwo is here.\nThree is here.", "Two is here.", "One is here.\nThree is here."),
    ("- One is here.\n- Two is here.\n- Three is here.", "Two is here.", "- One is here.\n- Three is here."),
    ("One is here.\r\n\r\nTwo is here.\r\n\r\nThree is here.", "Two is here.", "One is here.\r\n\r\nThree is here."),
    ("One is here. Two is here.\nThree is here.", "Two is here.", "One is here.\nThree is here."),
])
def test_a_cut_leaves_clean_text(text, sentence, left):
    assert _cut(text, sentence) == left


def test_two_cuts_in_one_text_and_where_they_were():
    text = "One is here. Two is here. Three is here. Four is here."
    after, places = sc._cut_all(text, [(0, 12), (26, 40)])
    assert after == "Two is here. Four is here." and [after[p:] for p in places] == [after, "Four is here."]


def test_the_whole_sentence_goes_not_the_piece_the_checker_read():
    fields = {**FIELDS, "aa_summary": "A gentle walk. Visit the old church of St. Orla by the pier. Tea follows."}
    out = _plan({"field": "aa_summary"}, "Visit the old church of St.", fields)
    assert out["changes"][0]["old"] == "Visit the old church of St. Orla by the pier."
    assert out["results"][0]["after"] == "A gentle walk. Tea follows."


@pytest.mark.parametrize("place,sentence,problem", [
    ({"field": "aa_itineraries", "day_index": 0}, "Meals: lunch, dinner.", "fact_line"),
    ({"field": "aa_itineraries", "day_index": 1}, "Visit the chapel and its garden.", "day_prose"),
    ({"field": "aa_description"}, CHAPEL, "only_sentence"),
    ({"field": "aa_subtitle"}, "Three days by the sea", "only_sentence"),
])
def test_what_cannot_be_cut_says_why(place, sentence, problem):
    out = _plan(place, sentence, take=[])
    assert out["changes"][0]["problem"] == problem and out["results"] == []
    target = out["changes"][0]["id"]
    assert _plan(place, sentence, take=[target])["results"] == []         # asking for it does not help


def test_a_riding_sentence_is_never_cut_here():
    fields = {**FIELDS, "aa_summary": "A gentle walk. Take an elephant ride to the river. Tea follows."}
    assert _plan({"field": "aa_summary"}, "Take an elephant ride to the river.", fields)["changes"][0]["problem"] == "policy"


def test_highlights_keep_three():
    out = _plan({"field": "aa_highlights", "item": 3}, CHAPEL)
    assert out["changes"][0]["ticked"]
    gone = next(r for r in out["results"] if r["field"] == "aa_highlights")
    assert (gone["item"], gone["before"], gone["after"]) == (3, CHAPEL, "")
    three = {**FIELDS, "aa_highlights": FIELDS["aa_highlights"][1:]}
    assert _plan({"field": "aa_highlights", "item": 2}, CHAPEL, three)["changes"][0]["problem"] == "highlights_min"


def test_the_seo_text_keeps_its_minimum():
    short = {**FIELDS, "seo_meta": "Walk the coast over three easy days. " + CHAPEL}
    assert _plan({"field": "seo_meta"}, CHAPEL, short)["changes"][0]["problem"] == "seo_meta"
    assert _plan({"field": "seo_meta"}, CHAPEL)["changes"][0]["ticked"]


def test_two_cuts_that_are_fine_alone_do_not_empty_a_day_together():
    body = "The bell rings at six. The bell rings at six."
    fields = {**FIELDS, "aa_itineraries": f"Day 1 — Bell\n{body}\n\nDay 2 — Home\nA bus."}
    out = _plan({"field": "aa_itineraries", "day_index": 0}, "The bell rings at six.", fields)
    assert [(c["ticked"], c["problem"]) for c in out["changes"]] == [(True, None), (False, "day_prose")]
    assert out["results"][0]["after"] == "The bell rings at six."


def test_the_sentence_after_the_cut_that_leans_on_it_is_named():
    out = _plan({"field": "aa_summary"}, CHAPEL)
    summary = next(r for r in out["results"] if r["field"] == "aa_summary")
    assert summary["after"].startswith(f"A gentle walk along the coast. {IT}")
    assert [x["text"] for x in summary["leaning"]] == [IT]
    at = summary["leaning"][0]
    assert summary["after"][at["start"]:at["end"]] == IT
    assert _plan({"field": "aa_summary"}, IT)["results"][0]["leaning"] == []


def test_the_other_places_are_copies_ticked_and_facts_not():
    out = _plan({"field": "aa_summary"}, CHAPEL)
    seen = {(c["field"], c["day"], c["item"], c["part"]): (c["match"], c["ticked"], c["problem"], c["shared"])
            for c in out["changes"]}
    assert seen == {
        ("aa_summary", None, None, None): ("target", True, None, []),
        ("aa_description", None, None, None): ("same", False, "only_sentence", []),
        ("aa_highlights", None, 0, None): ("fact", False, "highlights_min", ["1893"]),    # its copy goes already: three stay
        ("aa_highlights", None, 3, None): ("same", True, None, []),
        ("aa_itineraries", 1, None, None): ("same", True, None, []),
        ("aa_itineraries", 2, None, "heading"): ("fact", False, "title", ["1893"]),
        ("seo_meta", None, None, None): ("same", True, None, []),
    }
    assert {(r["field"], r["day"]) for r in out["results"]} == {("aa_summary", None), ("aa_highlights", None),
                                                                ("aa_itineraries", 1), ("seo_meta", None)}


def test_the_same_number_needs_the_same_noun_and_the_source_must_lack_it():
    out = _plan({"field": "aa_itineraries", "day_index": 0}, "Walk 12 km along the bay.")
    assert [(c["old"], c["shared"]) for c in out["changes"][1:]] == [("A 12 km path leads home.", ["12 km"])]
    stated = {**SOURCE, "itineraries": SOURCE["itineraries"].replace("5 km", "12 kilometres")}
    assert len(_plan({"field": "aa_itineraries", "day_index": 0}, "Walk 12 km along the bay.", source=stated)["changes"]) == 1


def test_a_name_the_source_lacks_ties_two_sentences_and_a_known_place_does_not():
    fields = {**FIELDS, "aa_summary": "The guide is Orla Finch from Quillmoor. A gentle walk. Dinner with Finch follows."
                                      " Quillmoor is quiet."}
    out = _plan({"field": "aa_summary"}, "The guide is Orla Finch from Quillmoor.", fields)
    assert [(c["old"], c["shared"]) for c in out["changes"][1:]] == [("Dinner with Finch follows.", ["Finch"])]


@pytest.mark.parametrize("sentence,codes", [
    ("A permit is needed for the island.", ["permit"]), ("Travel insurance is required.", ["insurance"]),
    ("The minimum age is 12.", ["health"]), ("Wear a helmet on the ridge.", ["safety"]),
    ("Lunch is not included.", ["not_included"]), ("The park fee is paid on arrival.", ["not_included", "fee"]),
    ("Cancel up to seven days before.", ["cancellation"]), ("The inn is 130 years old.", []), (CHAPEL, []),
    # age limits in other words
    ("Travellers must be at least 12 years old to join.", ["health"]), ("Children under 10 cannot join this trek.", ["health"]),
    ("You must be 18 or over.", ["health"]), ("Suitable for ages 12 and up.", ["health"]),
    ("Guests must be sixteen to ride the zip line.", ["health"]), ("The boat takes travellers between 8 and 70.", ["health"]),
    ("The ridge is for adults only.", ["health"]), ("Not for under-12s.", ["health"]), ("The age limit is ten.", ["health"]),
    ("Children must be accompanied by an adult.", ["health"]), ("The walk is for those aged twelve or older.", ["health"]),
    # health in other words
    ("The trek is not suitable for people with heart conditions.", ["health"]), ("This day isn't recommended for bad knees.", ["health"]),
    ("Tell the guide about asthma.", ["health"]), ("The lanes are hard for anyone with reduced mobility.", ["health"]),
    # not included in other words
    ("Lunch isn't included on this day.", ["not_included"]), ("Lunch isn’t included on this day.", ["not_included"]),
    ("Meals are not covered.", ["not_included"]), ("The price does not include the boat.", ["not_included"]),
    ("You pay locally for the boat.", ["not_included"]), ("You pay the boatman in cash.", ["not_included"]),
    ("Dinner is not in the price.", ["not_included"]), ("Drinks cost extra.", ["fee"]),
    ("The rocks can be slippery after rain.", ["safety"]), ("The deposit is nonrefundable.", ["fee", "cancellation"]),
    ("Lunch is at own expense.", ["not_included"]), ("No meals on this day.", ["not_included"]),
    ("Dinner is on your own.", ["not_included"]), ("Not for children under five.", ["health"]),
    ("Minimum age 12.", ["health"]), ("The weight limit is 90 kg.", ["health"]),
    # what only looks like one
    ("Explore the lanes on your own.", []),
    ("Guests walk at least 5 km along the bay.", []), ("The lane is under 10 minutes from the pier.", []),
    ("The inn hosts travellers from 12 countries.", []), ("The market is in the heart of the old town.", []),
    ("You climb over 60 steps to the tower.", []), ("Pay your respects at the shrine.", []),
    ("A Bronze Age site with 12 tombs stands above the bay.", []), ("Weather conditions change fast on the ridge.", []),
    ("The trail is not steep and lunch is included.", []), ("The falls drop from 40 m to the pool.", []),
])
def test_what_needs_a_second_look(sentence, codes):
    assert sc.sensitive(sentence) == codes


def test_a_sensitive_copy_is_never_ticked_beforehand():
    fee = "The park fee is not in the price."
    fields = {**FIELDS, "aa_summary": f"A gentle walk. {fee}", "mobile_card_text": f"A coast walk. {fee}"}
    changes = _plan({"field": "aa_summary"}, fee, fields)["changes"]
    assert [(c["match"], c["ticked"], c["sensitive"]) for c in changes] == \
        [("target", True, ["not_included", "fee"]), ("same", False, ["not_included", "fee"])]
    taken = _plan({"field": "aa_summary"}, fee, fields, take=[c["id"] for c in changes])
    assert all(c["ticked"] for c in taken["changes"])


def test_the_plan_is_stable_and_changes_nothing():
    before = copy.deepcopy(FIELDS)
    one = _plan({"field": "aa_summary"}, CHAPEL)
    again = _plan({"field": "aa_summary"}, CHAPEL, take=[c["id"] for c in one["changes"] if c["ticked"]])
    assert again == one and FIELDS == before
    with pytest.raises(sc.SentenceGone):
        _plan({"field": "aa_summary"}, "The wharf was painted blue.")
    with pytest.raises(sc.SentenceGone):
        _plan({"field": "aa_itineraries", "day_index": 9}, CHAPEL)


def test_the_button_knows_beforehand():
    page = sc.Page(FIELDS, "Thailand")
    place = {"field": "aa_description", "day_index": None, "item": None}
    assert sc.cut_problem(page, place, CHAPEL) == "only_sentence"
    assert sc.cut_problem(page, {**place, "field": "aa_summary"}, CHAPEL) is None
    assert sc.cut_problem(page, place, "Not there at all.") is None
