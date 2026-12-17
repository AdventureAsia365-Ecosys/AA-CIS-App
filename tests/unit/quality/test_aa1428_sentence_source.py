"""AA-1428 — what the Review Queue shows beside a doubtful sentence (services/quality/sentence_source.py) and the
sentences it reads (sentence_text.py).

1. the pieces a sentence is compared with are the ones the checker read (grounding.unit_source), the fallback included;
2. the usual "not sure" sentence has no missing number: the passage is there, ``missing`` is empty;
3. the right field and day, a repeated source day, accented text, a weak match shown as the whole day, no match;
4. a fact that stands only in a day that was not compared is named as such;
5. the panel is the whole source, and a passage points into it;
6. one card per sentence, also when the checker read it in two pieces ("St."), a kept one apart, a riding sentence
   without an answer;
7. the card is the sentence that is doubted, not a longer one with the same words in it.
Invented tour text only."""
from __future__ import annotations

import pytest

from services.content_generation import grounding as gr
from services.quality import review_days as rd
from services.quality import sentence_answers as sa
from services.quality import sentence_source as ss
from services.quality import sentence_text as st

SOURCE = {
    "name": "Quillmoor Coast Walk", "country": "Invented Land", "duration": "5 days",
    "summary": "An easy walk along the Quillmoor coast with a local guide.",
    "highlights": ["Larkspur falls", "The wharf market of Quillmoor"],
    "inclusions": "Guide, breakfast each day", "exclusions": "Permit fee for the island",
    "itineraries": ("Please bring good shoes.\n"
                    "Day 1: Arrive in Quillmoor\nYour guide meets you at the Brindle Inn.\nWalk the wharf lanes.\n"
                    "Day 2: Larkspur valley\nFollow the old fern path to the Larkspur falls. Picnic by the pool.\n"
                    "Day 3: Otterbrook ridge\nClimb the ridge at 640 m for a view of the Tamsel plain.\n"
                    "Day 4: Merrow island\nBoat to the island. The Café Brûlé lighthouse keeper serves tea.\n"
                    "Day 5: Depart\nBus to the station after a talk by Orla Finch."),
}


def _unit(sentence, day=None, field="itineraries"):
    return {"field": field, "day": day, "sentence": sentence}


@pytest.mark.parametrize("unit", [
    _unit("A walk by the sea.", 1), _unit("A walk by the sea.", 3), _unit("A walk by the sea.", 5),
    _unit("A walk by the sea.", 9), _unit("A walk by the sea.", None), _unit("A walk by the sea.", None, "summary"),
])
def test_the_compared_pieces_are_the_ones_the_checker_read(unit):
    index = ss.SourceIndex(SOURCE)
    judged = " ".join(gr.unit_source(SOURCE, unit, index.days).split())
    for piece in index.compared(unit):
        if piece.field == "itineraries" and index.compared(unit) is index.pieces:
            continue                                        # the whole itinerary, cut at its days only for display
        assert " ".join(piece.text.split()) in judged
    days = sorted(p.day for p in index.compared(unit) if p.field == "itineraries")
    assert days == {1: [1, 2], 3: [2, 3, 4], 5: [4, 5]}.get(unit["day"], [1, 2, 3, 4, 5])


def test_days_that_cannot_be_split_compare_with_the_whole_source():
    source = {**SOURCE, "itineraries": "A quiet walk to the Larkspur falls and back."}
    index = ss.SourceIndex(source)
    unit = _unit("Walk to the quiet Larkspur falls.", 2)
    assert [p.day for p in index.compared(unit) if p.field == "itineraries"] == [None]
    assert index.explain(unit)["passage"]["day"] is None


def test_a_not_sure_sentence_without_a_number_has_its_passage_and_nothing_missing():
    got = ss.SourceIndex(SOURCE).explain(_unit("The fern path to the falls is gentle and shaded.", 2))
    assert got["missing"] == [] and got["elsewhere"] is None
    assert got["passage"]["text"] == "Follow the old fern path to the Larkspur falls."
    assert (got["passage"]["field"], got["passage"]["day"], got["passage"]["whole"]) == ("itineraries", 2, False)
    assert {"field": "itineraries", "day": 3} in got["compared"]
    assert {"field": "itineraries", "day": 4} not in got["compared"]


def test_a_number_and_a_name_the_source_lacks_are_named():
    got = ss.SourceIndex(SOURCE).explain(_unit("The lodge on the ridge was built in 1893 by Hester Vane.", 3))
    assert got["missing"] == ["1893", "Hester", "Vane"]


def test_the_passage_points_into_the_panel_also_with_accents():
    index = ss.SourceIndex(SOURCE)
    got = index.explain(_unit("The keeper of the Café Brûlé lighthouse serves tea at noon.", 4))["passage"]
    at = got["at"]
    row = index.panel[at["index"]]
    assert row["day"] == 4 and row["text"][at["start"]:at["end"]] == got["text"]
    assert got["text"] == "The Café Brûlé lighthouse keeper serves tea."


def test_a_weak_match_shows_the_whole_own_day_not_a_guessed_sentence():
    got = ss.SourceIndex(SOURCE).explain(_unit("The evening is free for a swim in the warm pool.", 2))["passage"]
    assert got["whole"] is True and got["day"] == 2
    assert got["text"] == "Day 2: Larkspur valley\nFollow the old fern path to the Larkspur falls. Picnic by the pool."


def test_no_shared_word_is_not_found():
    got = ss.SourceIndex(SOURCE).explain(_unit("Evenings end with music and dancing.", 2))
    assert got["passage"] is None and len(got["compared"]) >= 3


def test_the_tour_name_alone_is_not_a_passage():
    assert ss.SourceIndex(SOURCE).explain(_unit("Quillmoor sparkles.", None, "subtitle"))["passage"] is None


def test_a_fact_of_a_day_that_was_not_compared_is_said_to_be_elsewhere():
    index = ss.SourceIndex(SOURCE)
    got = index.explain(_unit("In the evening the writer Orla Finch gives a talk.", 2))
    assert got["missing"] == []                              # the source does have the name
    assert got["elsewhere"]["day"] == 5 and "Orla Finch" in got["elsewhere"]["text"]
    got = index.explain(_unit("The ridge stands at 640 m above the plain.", 1))
    assert got["elsewhere"]["day"] == 3


def test_a_repeated_source_day_reads_every_block():
    source = {**SOURCE, "itineraries": ("Day 1: Arrive\nMeet the guide.\nDay 2: Valley\nWalk to the fern gully.\n"
                                        "Day 2: Hiking notes\nThe stone bridge may be slippery.\nDay 3: Home\nBus.")}
    index = ss.SourceIndex(source)
    got = index.explain(_unit("Cross the stone bridge, which can be slippery.", 2))["passage"]
    assert got["day"] == 2 and "stone bridge" in got["text"] and got["at"] is not None


def test_the_panel_is_the_whole_source():
    panel = ss.source_panel(SOURCE)
    days = [(r["day"], r["last_day"]) for r in panel if r["field"] == "itineraries"]
    assert days == [(None, None), (1, 1), (2, 2), (3, 3), (4, 4), (5, 5)]
    shown = " ".join(" ".join(r["text"].split()) for r in panel if r["field"] == "itineraries")
    assert shown == " ".join(SOURCE["itineraries"].split())
    assert {r["field"] for r in panel} == set(SOURCE)
    assert ss.source_panel({}) == []


# ── the cards ─────────────────────────────────────────────────────────────────────────────────────────────────


def _finding(start=0, end=20, day_index=1, code="CLAIM_UNCERTAIN"):
    return {"day": 2, "day_index": day_index, "field": "aa_itineraries", "item": None, "start": start, "end": end,
            "code": code, "severity": "warning", "message": "m", "part": None, "check": {"sentence": "Walk on."}}


def _entry(**over):
    return {"field": "itineraries", "day": 2, "sentence": "Walk on to the falls.", "subject_key": "k", "logged": True,
            "codes": ["CLAIM_UNCERTAIN"], "answer": None, "asked_again": False, **over}


def test_the_cards_split_open_and_kept_and_block_what_cannot_be_answered():
    kept = {"kind": "kept", "basis": None, "by": None, "by_name": None, "at": None}
    open_, done = ss.cards([
        (_finding(0, 20), _entry()), (_finding(0, 20), _entry()),                       # the same words twice
        (_finding(30, 50), _entry(subject_key=None, logged=False)),
        (_finding(60, 80), _entry(answer=kept)), (_finding(90, 99), _entry(answer=kept, asked_again=True)),
        (_finding(100, 130), _entry()),
    ], SOURCE, [{**_finding(110, 120, code="ELEPHANT_RIDING"), "severity": "confirm"}])
    assert [(f["start"], f["check"]["blocked"]) for f in open_] == \
        [(0, None), (30, "not_logged"), (90, None), (100, "policy")]
    assert [f["start"] for f in done] == [60]
    assert ss.cards([], SOURCE, []) == ([], [])


HEAD, TAIL = "The church of St.", "Orla was built in 1893 by French sailors."
CHURCH = f"{HEAD} {TAIL}"
RIDE_HEAD, RIDE_TAIL = "We visit the old camp at Mt.", "Kala and take an elephant ride to the river."


def _page(text, **pieces):
    """The findings of a summary; ``pieces``: the state of a checked piece by its first word (each is doubtful)."""
    content = {"aa_summary": text}
    units = gr.review_units(SOURCE, sa.grounded(content))
    rows = [{**u, "code": "CLAIM_UNCERTAIN", "codes": ["CLAIM_UNCERTAIN"], "message": "not sure", "logged": True,
             "answer": None, "asked_again": False, **pieces.get(u["sentence"].split()[0], {})} for u in units]
    view = rd.findings(content, source=SOURCE, confirmable=frozenset({"elephant_riding"}), unsupported=rows)
    return [f for f in view["findings"] if f.get("check")], view["kept"], [u["subject_key"] for u in units]


def test_a_sentence_the_checker_read_in_two_pieces_is_one_card():
    text = f"A gentle walk starts here. {CHURCH} Tea follows at the pier."
    calm = {"codes": [], "answer": {"kind": "kept"}}                       # the neighbours are no part of it
    cards, kept, keys = _page(text, A=calm, Tea=calm, Orla={
        "code": "UNSUPPORTED_NUMBER", "message": "no source", "codes": ["UNSUPPORTED_NUMBER", "CLAIM_UNCERTAIN"]})
    assert [f["check"]["sentence"] for f in cards] == [CHURCH] and len(kept) == 2
    one = cards[0]
    assert text[one["start"]:one["end"]] == CHURCH and one["check"]["subject_keys"] == keys[1:3]
    assert (one["code"], one["message"], one["check"]["subject_key"]) == ("UNSUPPORTED_NUMBER", "no source", keys[1])
    assert one["check"]["codes"] == ["UNSUPPORTED_NUMBER", "CLAIM_UNCERTAIN"] and one["check"]["blocked"] is None
    assert "1893" in one["check"]["missing"]


def test_one_open_piece_keeps_the_sentence_open():
    kept = {"kind": "kept", "basis": None, "by": None, "by_name": "Lan Vo", "at": None}
    marked = {**kept, "kind": "unsupported"}
    cards, done, _keys = _page(CHURCH, The={"answer": kept})
    assert done == [] and [f["check"]["answer"] for f in cards] == [None]
    cards, done, _keys = _page(CHURCH, The={"answer": kept}, Orla={"answer": marked})
    assert done == [] and cards[0]["check"]["answer"] == marked
    cards, done, _keys = _page(CHURCH, The={"answer": kept}, Orla={"answer": kept})
    assert cards == [] and done[0]["check"]["answer"] == kept and len(done[0]["check"]["subject_keys"]) == 2
    cards, done, _keys = _page(CHURCH, The={"answer": kept, "asked_again": True}, Orla={"answer": kept})
    assert done == [] and cards[0]["check"]["asked_again"] and cards[0]["check"]["answer"] == kept
    cards, _done, _keys = _page(CHURCH, Orla={"logged": False})
    assert [f["check"]["blocked"] for f in cards] == ["not_logged"]           # half a sentence is not kept


def test_riding_in_one_piece_blocks_the_whole_sentence():
    cards, kept, keys = _page(f"{RIDE_HEAD} {RIDE_TAIL}")
    assert kept == [] and [(f["check"]["blocked"], f["check"]["subject_keys"]) for f in cards] == [("policy", keys)]
    answer = {"kind": "kept", "basis": None, "by": None, "by_name": None, "at": None}
    cards, kept, _keys = _page(f"{RIDE_HEAD} {RIDE_TAIL}", We={"answer": answer}, Kala={"answer": answer})
    assert kept == [] and [f["check"]["blocked"] for f in cards] == ["policy"]


def test_a_stored_violation_without_a_key_on_the_same_words_does_not_take_the_button_away():
    entry = _entry(sentence="Walk on.")
    same = {**entry, "subject_key": None, "logged": False, "codes": ["UNSUPPORTED_NUMBER"], "code": "UNSUPPORTED_NUMBER"}
    cards, _kept = ss.cards([(_finding(), same), (_finding(), entry)], SOURCE, [])
    assert [(f["check"]["blocked"], f["check"]["subject_key"], f["code"]) for f in cards] == [(None, "k", "UNSUPPORTED_NUMBER")]
    cards, _kept = ss.cards([(_finding(), {**same, "sentence": "Other words."}), (_finding(), entry)], SOURCE, [])
    assert [f["check"]["blocked"] for f in cards] == ["not_logged"]


DAWN, PLAIN = "Cycle through the rice fields of Mai Chau at dawn", "Cycle through the rice fields of Mai Chau"


def _units_page(content, doubted):
    """(the open cards, {sentence: key}) when only the sentences ``doubted`` are doubtful."""
    units = gr.review_units(SOURCE, sa.grounded(content))
    rows = [{**u, "code": "CLAIM_UNCERTAIN", "codes": ["CLAIM_UNCERTAIN"], "message": "not sure", "logged": True,
             "answer": None, "asked_again": False} for u in units if u["sentence"] in doubted]
    view = rd.findings(content, source=SOURCE, confirmable=frozenset(), unsupported=rows)
    return [f for f in view["findings"] if f.get("check")], {u["sentence"]: u["subject_key"] for u in units}


@pytest.mark.parametrize("items,doubted,at", [
    ([DAWN, PLAIN], [PLAIN], [(1, PLAIN)]), ([DAWN, PLAIN], [DAWN], [(0, DAWN)]),
    ([DAWN, PLAIN], [DAWN, PLAIN], [(0, DAWN), (1, PLAIN)]), ([PLAIN, DAWN], [DAWN, PLAIN], [(1, DAWN), (0, PLAIN)]),
    ([f"Sleep by the lake. {PLAIN}.", f"{PLAIN}."], [f"{PLAIN}."], [(1, f"{PLAIN}.")]),      # a sentence of another item
])
def test_a_highlight_that_is_part_of_another_one_keeps_its_own_card(items, doubted, at):
    cards, keys = _units_page({"aa_highlights": items}, doubted)
    assert sorted((f["item"], f["check"]["sentence"]) for f in cards) == sorted(at)
    assert all(f["check"]["subject_keys"] == [keys[f["check"]["sentence"]]] for f in cards)


def test_words_inside_another_sentence_of_the_field_or_the_day_are_not_the_card():
    text = f"At first light the guides say: {PLAIN} with us. Tea follows at the pier.\n{PLAIN}"
    cards, keys = _units_page({"aa_itineraries": f"Day 1 — Ride\n{text}"}, [PLAIN])
    assert [(f["start"], f["check"]["sentence"]) for f in cards] == [(text.rindex(PLAIN), PLAIN)]
    assert cards[0]["check"]["subject_keys"] == [keys[PLAIN]]
    inside = f"At first light the guides say: {PLAIN}. Tea follows at the pier. {PLAIN}."
    cards, _keys = _units_page({"aa_summary": inside}, [f"{PLAIN}."])
    assert [f["start"] for f in cards] == [inside.rindex(PLAIN)]


def test_a_stored_sentence_that_only_stands_inside_another_one_still_has_its_place():
    """No unit of the text has these words any more: the older finding is shown on the sentence that holds them."""
    content = {"aa_highlights": ["Fern gullies", DAWN]}
    row = {"field": "highlights", "day": None, "sentence": PLAIN, "subject_key": None, "logged": False}
    cards = [f for f in rd.findings(content, source=SOURCE, confirmable=frozenset(), unsupported=[row])["findings"]
             if f.get("check")]
    assert [(f["item"], f["check"]["sentence"], f["check"]["blocked"]) for f in cards] == [(1, DAWN, "not_logged")]


# ── sentences ─────────────────────────────────────────────────────────────────────────────────────────────────


def test_a_sentence_is_whole_across_an_abbreviation_and_a_bullet():
    text = "Day 3 — Old town\n- Visit the church of St. Orla by the pier. It was built by sailors.\n\nLunch stop"
    assert [text[s:e] for s, e in st.sentences(text)] == [
        "Old town", "Visit the church of St. Orla by the pier.", "It was built by sailors.", "Lunch stop"]
    at = text.index("Orla")
    assert text[slice(*st.whole(text, at, at + 4))] == "Visit the church of St. Orla by the pier."


@pytest.mark.parametrize("title", ["Gen.", "Prof.", "Capt.", "Col.", "Sgt.", "Pres.", "Ft.", "Ave.", "Sts.", "St."])
def test_a_title_does_not_end_a_sentence(title):
    text = f"We walk the hill. The house of {title} Giap was built in 1893. Lunch follows."
    sentence = f"The house of {title} Giap was built in 1893."
    for piece in (f"The house of {title}", "Giap was built in 1893."):
        at = text.index(piece)
        assert text[slice(*st.whole(text, at, at + len(piece)))] == sentence
    assert sentence in [text[s:e] for s, e in st.sentences(text)]


@pytest.mark.parametrize("sentence,leans", [
    ("It was built in 1893.", True), ("From there the road climbs.", True), ("These rooms are small.", True),
    ("“There is tea at five.”", True), ("Italy is far away.", False), ("The inn is old.", False), ("", False),
])
def test_a_sentence_that_points_at_the_one_before_it(sentence, leans):
    assert st.leans_back(sentence) is leans
