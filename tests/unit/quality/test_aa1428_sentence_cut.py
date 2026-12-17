"""AA-1428 — "Remove this sentence" by code (services/quality/sentence_cut.py).

1. the cut: inside a paragraph, the first and last sentence, a whole paragraph with its blank line, a bullet or a list
   number, CRLF;
2. the whole sentence goes, also when the checker's piece stopped at "St.";
3. what is never cut: a fact line, riding, the only sentence, a day's only prose, the third highlight, an SEO text that
   would be too short, a title; and two cuts that are fine alone but not together;
4. the sentence after the cut that opens with "It" / "From there" is named;
5. other places: exact copies ticked; the same figure with the same noun, the same year or name listed unticked, a figure
   also when the source has it, a name of the source only named; a sensitive sentence or one with a "not" is never ticked
   elsewhere;
6. words that also stand inside a longer sentence or highlight are cut where they stand on their own; what may be half a
   sentence, or keeps half a pair of quotes or brackets, is shown;
7. the plan is the same for the same input, writes nothing, and a sentence that is gone is an error.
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
    ("1. One is here.\n2. Two is here.", "One is here.", "2. Two is here."),
    ("1) One is here.\n\n2) Two is here.", "Two is here.", "1) One is here."),
    ("(1) One is here.\n(2) Two is here.", "One is here.", "(2) Two is here."),
    ("1. One is here. Two is here.\n2. Three is here.", "One is here.", "1. Two is here.\n2. Three is here."),
    ("It opened in 1893. One is here.", "One is here.", "It opened in 1893."),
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


@pytest.mark.parametrize("title,name", [("Gen.", "Giap"), ("Prof.", "Nguyen"), ("Capt.", "Orla")])
def test_a_cut_takes_the_sentence_with_its_title(title, name):
    sentence = f"The house of {title} {name} was built in 1893."
    fields = {**FIELDS, "aa_summary": f"We walk the hill. {sentence} Lunch follows."}
    out = _plan({"field": "aa_summary"}, f"{name} was built in 1893.", fields)
    assert out["changes"][0]["old"] == sentence
    assert (out["results"][0]["after"], out["results"][0]["half"]) == ("We walk the hill. Lunch follows.", [])


def test_what_may_be_half_a_sentence_is_shown():
    text = "We walk the hill. The house of Cmdr. Giap was built in 1893. Lunch follows."
    fields = {**FIELDS, "aa_summary": text}
    out = _plan({"field": "aa_summary"}, "Giap was built in 1893.", fields)["results"][0]
    assert out["after"] == "We walk the hill. The house of Cmdr. Lunch follows." and out["half"] == ["The house of Cmdr."]
    out = _plan({"field": "aa_summary"}, "The house of Cmdr.", fields)["results"][0]
    assert out["half"] == ["Giap was built in 1893."]
    # a short name of a place ends a sentence: the page or the source has it without the stop too
    fields = {**FIELDS, "aa_summary": "The night is in Hue. The old gate is red. Lunch follows.", "seo_title": "Three days in Hue"}
    assert _plan({"field": "aa_summary"}, "The old gate is red.", fields)["results"][0]["half"] == []
    fields["seo_title"] = "Three days"
    assert _plan({"field": "aa_summary"}, "The old gate is red.", fields)["results"][0]["half"] == ["The night is in Hue."]
    source = {**SOURCE, "summary": "Two nights in Hue by the river."}
    assert _plan({"field": "aa_summary"}, "The old gate is red.", fields, source=source)["results"][0]["half"] == []


@pytest.mark.parametrize("text,sentence,half", [
    ("We say “The hall is old. It was built in 1893.” Lunch follows.", "It was built in 1893.”", ["We say “The hall is old."]),
    ("We say “The hall is old. It was built in 1893.” Lunch follows.", "We say “The hall is old.", ["It was built in 1893.”"]),
    ('We say "The hall is old. It was built in 1893." Lunch follows.', 'It was built in 1893."', ['We say "The hall is old.']),
    ("We say ‘The inn’s hall is old. It was built in 1893.’ Lunch follows.", "It was built in 1893.’", ["We say ‘The inn’s hall is old."]),
    ("The inn (built in 1893. Closed on Monday.) is old. Lunch follows.", "Closed on Monday.) is old.", ["The inn (built in 1893."]),
    # nothing is cut in two
    ("He says “Come in.” The hall is old. Lunch follows.", "The hall is old.", []),
    ("The hall (“the old one”) is here. The travellers’ rest is near. It’s open.", "The travellers’ rest is near.", []),
    ("We say “The hall is old.” It was built in 1893.", "We say “The hall is old.”", []),
    ("1) The hall is old. It was built in 1893. Lunch follows.", "The hall is old.", []),
])
def test_half_a_pair_of_quotes_or_brackets_is_shown(text, sentence, half):
    out = _plan({"field": "aa_summary"}, sentence, {**FIELDS, "aa_summary": text})["results"][0]
    assert out["half"] == half
    assert all(h in out["after"] for h in half)


def test_a_pair_that_goes_whole_in_two_cuts_is_not_half():
    body = "Meet the guide. “The bell rings. The bell rings.” Lunch follows."
    fields = {**FIELDS, "aa_summary": body}
    out = _plan({"field": "aa_summary"}, "“The bell rings.", fields)
    assert out["results"][0]["half"] == ["The bell rings.”"]
    page = sc.Page(fields, None)
    slot = page.slot({"field": "aa_summary", "day_index": None, "item": None})
    for words in ("“The bell rings.", "The bell rings.”"):
        at = body.index(words)
        page.accept(sc.Hit(slot, at, at + len(words), sc.TARGET))
    assert page.results()[0]["half"] == []


def test_the_highlight_that_is_the_sentence_goes_not_the_one_that_holds_its_words():
    long, short = "Hanoi Old Quarter food tour", "Hanoi Old Quarter"
    fields = {**FIELDS, "aa_highlights": [long, short, "Fern gullies", "Tea with the keeper"]}
    for item in (0, 1, 9):                                                      # also when the list moved meanwhile
        target = _plan({"field": "aa_highlights", "item": item}, short, fields)["changes"][0]
        assert (target["item"], target["old"]) == (1, short)
    assert _plan({"field": "aa_highlights", "item": 0}, long, fields)["changes"][0]["item"] == 0
    with pytest.raises(sc.SentenceGone):
        _plan({"field": "aa_highlights", "item": 1}, short, {**fields, "aa_highlights": [long, "Old lanes", "A", "B"]})


def test_the_sentence_goes_where_it_stands_on_its_own():
    text = "He says: Walk the old town. Tea at five.\nWalk the old town"
    fields = {**FIELDS, "aa_summary": f"At dusk, Walk the old town by lamp. {text}"}
    out = _plan({"field": "aa_summary"}, "Walk the old town", fields)
    assert out["changes"][0]["start"] == fields["aa_summary"].rindex("Walk the old town")
    assert out["changes"][0]["old"] == "Walk the old town"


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


def test_a_sentence_that_cannot_go_takes_nothing_else_with_it():
    out = _plan({"field": "aa_description"}, CHAPEL)          # the only sentence there; plain copies stand elsewhere
    assert out["changes"][0]["problem"] == "only_sentence"
    assert [c for c in out["changes"] if c["match"] == "same"]
    assert not any(c["ticked"] for c in out["changes"]) and out["results"] == []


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


def test_the_same_number_needs_the_same_noun_and_counts_also_when_the_source_has_it():
    out = _plan({"field": "aa_itineraries", "day_index": 0}, "Walk 12 km along the bay.")
    assert [(c["old"], c["shared"]) for c in out["changes"][1:]] == [("A 12 km path leads home.", ["12 km"])]
    stated = {**SOURCE, "itineraries": SOURCE["itineraries"].replace("5 km", "12 kilometres")}
    assert _plan({"field": "aa_itineraries", "day_index": 0}, "Walk 12 km along the bay.", source=stated) == out


@pytest.mark.parametrize("sentence,other,shared", [
    ("The chapel of 1893 is a wedding hall.", "The wedding hall dates from 1893.", ["1893"]),
    ("The inn has 12 rooms and a spa.", "Its 12 rooms share one spa.", ["12 rooms"]),
    ("The path crosses 14 stone bridges.", "The 14 bridges are old.", ["14 stone bridges"]),
    ("The path crosses 14 bridges.", "Its 14 narrow stone bridges are old.", ["14 bridges"]),
    ("The bus leaves at 7:30.", "Be at the pier at 7:30 sharp.", ["7:30"]),
    ("The bus leaves at 7:30.", "The boat is back by 6:30.", None),
    ("The path crosses 14 stone bridges.", "The inn has 14 rooms.", None),
    # numbers in words
    ("The inn has fifteen rooms.", "Its fifteen rooms face the sea.", ["15 rooms"]),
    ("The stair has 20 steps.", "Climb the twenty steps at dawn.", ["20 steps"]),
    ("The stair has twenty-five steps.", "Climb the 25 steps at dawn.", ["25 steps"]),
    ("The inn has one hundred rooms.", "Its one hundred rooms face the sea.", ["100 rooms"]),
    ("The stair has a hundred and twenty steps.", "Climb the 120 steps at dawn.", ["120 steps"]),
    ("The hall seats two thousand five hundred guests.", "Its 2,500 guests sit on mats.", ["2500 guests"]),
    ("The inn has fifteen rooms.", "Its fifty rooms face the sea.", None),
    ("Hundreds of rooms are free.", "The inn has 100 rooms.", None),
])
@pytest.mark.parametrize("in_source", [True, False])
def test_the_places_with_the_same_figure_are_listed_and_never_ticked(sentence, other, shared, in_source):
    fields = {"aa_summary": f"A gentle walk. {sentence}", "aa_itineraries": f"Day 1 — Arrive\nMeet the guide. {other}"}
    out = _plan({"field": "aa_summary"}, sentence, fields, source={**SOURCE, "summary": sentence if in_source else ""})
    assert [(c["old"], c["shared"], c["ticked"]) for c in out["changes"][1:]] == ([(other, shared, False)] if shared else [])


def test_a_name_the_source_has_is_named_and_its_places_are_not_listed():
    fields = {"aa_summary": "A gentle walk in Thailand. Orla Finch owns the spa in Thailand.",
              "aa_itineraries": "Day 1 — Arrive\nMeet the guide. The spa belongs to Orla Finch.\n\nDay 2 — Rest\nTea in Thailand."}
    place, sentence = {"field": "aa_summary"}, "Orla Finch owns the spa in Thailand."
    out = _plan(place, sentence, fields, source={**SOURCE, "summary": "A spa owned by Orla Finch."})
    assert (len(out["changes"]), out["known"]) == (1, ["Orla", "Finch"])           # the tour's own country says nothing
    out = _plan(place, sentence, fields)
    assert [c["shared"] for c in out["changes"][1:]] == [["Orla", "Finch"]] and out["known"] == []
    assert _plan({"field": "aa_itineraries", "day_index": 1}, "Tea in Thailand.", fields)["known"] == []


def test_a_name_that_only_opens_sentences_ties_them():
    def shared(sentence, other, summary="", more=""):
        fields = {"aa_summary": f"A gentle walk. {sentence}", "aa_itineraries": f"Day 1 — Arrive\nMeet the guide. {other}{more}"}
        out = _plan({"field": "aa_summary"}, sentence, fields, source={**SOURCE, "summary": summary})
        return [c["shared"] for c in out["changes"][1:]], out["known"]
    assert shared("Zorba runs the spa.", "Zorba cooks dinner.") == ([["Zorba"]], [])
    assert shared("The spa is warm.", "The bay is calm.") == ([], [])                      # a common word
    assert shared("Climb to the bell.", "Climb to the bay.", more=" Guests climb for an hour.") == ([], [])
    assert shared("Climb to the bell.", "Climb to the bay.", "A climb to the bell.") == ([], [])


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
    ("Drinks are not provided.", ["not_included"]), ("Lunch is not provided.", ["not_included"]),
    ("Lunch is not part of the tour.", ["not_included"]), ("Towels are never supplied.", ["not_included"]),
    ("International flights are not part of the tour.", ["not_included"]), ("Flights are extra.", ["not_included"]),
    ("You pay your own lunch.", ["not_included"]), ("Guests buy their own drinks.", ["not_included"]),
    ("Lunch is self-paid.", ["not_included"]), ("Meals are self-funded.", ["not_included"]),
    ("Pay the boatman on board.", ["not_included"]), ("Children 4 to 11 pay half price.", ["fee"]),
    ("Guests settle the bill for drinks themselves.", ["not_included"]),
    ("Guests settling the bill themselves.", ["not_included"]), ("Children paid half price.", ["fee"]),
    ("Seniors ride the ferry paying half price.", ["fee"]),
    # who may come
    ("Children are not allowed.", ["health", "rule"]), ("Children are not permitted.", ["health", "rule"]),
    ("This tour is not for young children.", ["health"]), ("Kids cannot join the dive.", ["health"]),
    ("Minimum age: 12.", ["health"]), ("The minimum age for this trek is 10.", ["health"]),
    ("Maximum weight is 90 kg.", ["health"]), ("Age 12 minimum.", ["health"]), ("Min. height 120 cm.", ["health"]),
    ("You must be able to swim.", ["safety"]), ("The dive is for swimmers.", ["safety"]),
    ("Drones are not allowed.", ["rule"]), ("Photos are prohibited inside.", ["rule"]),
    # what only looks like one
    ("The beds are extra large.", []), ("Visit the Forbidden City at dawn.", []), ("Children love the puppet show.", []),
    ("Swim in the pool before dinner.", []), ("The tour is part of the trip of a lifetime.", []),
    ("Explore the lanes on your own.", []),
    ("Settle into your cabin and treat yourself to the view.", []), ("Guests settle in and make themselves at home.", []),
    ("The villagers settled here themselves in 1850.", []),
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


@pytest.mark.parametrize("sentence,ticked", [
    ("Drinks are not provided.", False), ("The gate does not open on Mondays.", False), ("Only boats reach the bay.", False),
    ("Shoes must come off at the door.", False), ("There is no road to the bay.", False), ("The bay isn’t lit.", False),
    ("Lunch is self-paid.", False), ("Pay the boatman on board.", False), ("Children 4 to 11 pay half price.", False),
    ("Guests settle the bill for drinks themselves.", False),
    ("The bell rings at six.", True), ("The north gate is red.", True),
])
def test_a_copy_that_can_be_a_condition_is_not_ticked_beforehand(sentence, ticked):
    fields = {**FIELDS, "aa_summary": f"A gentle walk. {sentence}", "aa_itineraries":
              f"Day 1 — Arrive\nMeet the guide. {sentence}\n\nDay 2 — Home\nA bus goes home. {sentence}"}
    changes = _plan({"field": "aa_itineraries", "day_index": 0}, sentence, fields)["changes"]
    assert [(c["match"], c["ticked"]) for c in changes] == [("target", True), ("same", ticked), ("same", ticked)]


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
