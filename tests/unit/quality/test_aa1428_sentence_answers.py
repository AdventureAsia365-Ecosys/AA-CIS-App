"""AA-1428 — services/quality/sentence_answers.py, the parts that need no database: which sentence a stored violation is
about, one card per sentence with the strongest reason first, the answers shown, and a kept "It ..." that is asked again
when the sentence before it changed. The storing itself: tests/integration/test_aa1428_review_answers_pg.py.
Invented tour text only."""
from __future__ import annotations

import json

import pytest

from services.content_generation import grounding as gr
from services.quality import sentence_answers as sa

SOURCE = {
    "name": "Quillmoor Coast Walk", "country": "Invented Land", "duration": "3 days", "summary": "A coast walk.",
    "itineraries": "Day 1: Arrive. Breakfast at the inn.\nDay 2: Fern walk to the falls.\nDay 3: Bus to the station.",
}
BREAKFAST = "Breakfast is included at the hotel."
FIELDS = {
    "aa_subtitle": "Three gentle days by the sea", "aa_highlights": ["The falls of the Larkspur valley"],
    "aa_summary": "The old chapel stands on the hill. It was built by fishermen long ago.",
    "aa_itineraries": (f"Day 1 — Arrive\n{BREAKFAST} Meet the guide at the pier.\n\n"
                       f"Day 2 — Falls\nA shaded path leads to the falls. {BREAKFAST}\n\nDay 3 — Home\nA bus goes home."),
}
IT = "It was built by fishermen long ago."


def _units(fields=FIELDS):
    return gr.review_units(SOURCE, sa.grounded(fields))


def _key(sentence, day=None, fields=FIELDS):
    return next(u["subject_key"] for u in _units(fields) if u["sentence"] == sentence and u["day"] == day)


class _Conn:
    """The verdict rows of the given keys: {key: (zone, probability, outcome)}."""

    def __init__(self, rows):
        self.rows = rows

    async def fetch(self, sql, *args):
        if "admin_users" in sql:
            return [{"id": i, "username": "lan@x", "email": "", "display_name": "Lan Vo"} for i in args[0]]
        return [{"subject_key": k, "question_key": gr.QUESTION, "zone": z, "mode": "enforce", "probability": p,
                 "created_at": None, "outcome": json.dumps(o) if o else None}
                for k, (z, p, o) in self.rows.items() if k in args[1]]


async def _doubtful(rows, violations=(), fields=FIELDS):
    meta = json.dumps({"grounding": {"violations": list(violations)}})
    return await sa.doubtful(_Conn(rows), SOURCE, fields, meta)


def _kept(before, **over):
    return {"truth": None, "source": gr.REVIEW_KEPT_SOURCE, "basis": None, "before": before, "at": "2026-12-17T08:00:00",
            "by": "8b0e7d4c-1f2a-4b3c-9d8e-7f6a5b4c3d2e", **over}


@pytest.mark.asyncio
async def test_a_not_sure_sentence_without_a_number():
    key = _key("The old chapel stands on the hill.")
    got = await _doubtful({key: ("grey", 0.31, None)})
    assert [(d["code"], d["logged"], d["answer"], d["subject_key"]) for d in got] == \
        [("CLAIM_UNCERTAIN", True, None, key)]
    assert await _doubtful({key: ("grey", 0.7, None)}) == [] == await _doubtful({key: ("accept", 0.95, None)})


@pytest.mark.asyncio
async def test_a_stored_violation_gets_its_key_its_day_and_one_card():
    """The violation row has no key and no day: it goes to the day the checker did not accept, and joins the verdict."""
    one, two = _key(BREAKFAST, 1), _key(BREAKFAST, 2)
    got = await _doubtful({one: ("accept", 0.97, None), two: ("grey", 0.2, None)},
                          [{"field": "itineraries", "sentence": BREAKFAST, "code": "UNSUPPORTED_NUMBER"}])
    assert [(d["day"], d["subject_key"], d["codes"]) for d in got] == \
        [(2, two, ["UNSUPPORTED_NUMBER", "CLAIM_UNCERTAIN"])]
    assert got[0]["code"] == "UNSUPPORTED_NUMBER"


@pytest.mark.asyncio
async def test_a_stored_violation_without_a_log_row_cannot_be_answered():
    got = await _doubtful({}, [{"field": "summary", "sentence": IT, "code": "UNSUPPORTED_CLAIM"},
                               {"field": "summary", "sentence": "Gone from the text now."}])
    assert [(d["sentence"], d["logged"]) for d in got] == [("Gone from the text now.", False), (IT, False)]
    assert got[0]["subject_key"] is None and got[1]["subject_key"] == _key(IT)


@pytest.mark.asyncio
async def test_the_reviewers_mark_comes_first_and_an_approve_is_not_an_answer():
    key = _key(IT)
    marked = {"truth": False, "source": gr.REVIEW_UNSUPPORTED_SOURCE, "by": "8b0e7d4c-1f2a-4b3c-9d8e-7f6a5b4c3d2e"}
    got = await _doubtful({key: ("grey", 0.2, marked)})
    assert got[0]["codes"] == ["MARKED_UNSUPPORTED", "CLAIM_UNCERTAIN"] and got[0]["answer"]["by_name"] == "Lan Vo"
    got = await _doubtful({key: ("grey", 0.2, {"truth": True, "source": gr.REVIEW_APPROVE_SOURCE})})
    assert got[0]["answer"] is None


@pytest.mark.asyncio
async def test_a_kept_sentence_is_always_listed_also_when_nothing_doubts_it_any_more():
    key = _key(BREAKFAST, 2)
    got = await _doubtful({key: ("accept", 0.97, _kept(["x"]))})
    assert got[0]["answer"] == {"kind": "kept", "basis": None, "by": "8b0e7d4c-1f2a-4b3c-9d8e-7f6a5b4c3d2e",
                                "by_name": "Lan Vo", "at": "2026-12-17T08:00:00"}
    assert got[0]["asked_again"] is False


@pytest.mark.asyncio
async def test_it_is_asked_again_when_the_sentence_before_it_changed():
    key = _key(IT)
    before = [sa._hash("The old chapel stands on the hill.")]
    assert (await _doubtful({key: ("grey", 0.2, _kept(before))}))[0]["asked_again"] is False
    moved = {**FIELDS, "aa_summary": "The new harbour wall keeps the boats safe. " + IT}
    assert _key(IT, fields=moved) == key                      # the same key: the source and the sentence did not change
    assert (await _doubtful({key: ("grey", 0.2, _kept(before))}, fields=moved))[0]["asked_again"] is True
    # a sentence that stands on its own keeps its answer whatever comes before it
    chapel = _key("The old chapel stands on the hill.")
    assert (await _doubtful({chapel: ("grey", 0.2, _kept(["other"]))}))[0]["asked_again"] is False


def test_the_sentence_before_is_read_per_field_and_day():
    fields = sa.grounded(FIELDS)
    units = _units()
    before = dict(zip([(u["sentence"], u["day"]) for u in units], sa.previous_sentences(fields, units)))
    assert before[(IT, None)] == "The old chapel stands on the hill."
    assert before[(BREAKFAST, 1)] == "Day 1 — Arrive" and before[(BREAKFAST, 2)] == "A shaded path leads to the falls."
    assert before[("The falls of the Larkspur valley", None)] == ""


CAMP, RIDE = "We visit the old camp at Mt.", "Kala and take an elephant ride to the river."


@pytest.mark.parametrize("text,sentence,rides", [
    ("Meet the herd. Take an elephant ride at dusk.", "Take an elephant ride at dusk.", True),
    ("There is no elephant riding here.", "There is no elephant riding here.", False),
    ("Take an elephant ride at dusk. Dinner follows.", "Dinner follows.", False),
    (f"{CAMP} {RIDE} Dinner follows.", CAMP, True),                # the riding is in the other piece of the sentence
    (f"{CAMP} {RIDE} Dinner follows.", RIDE, True),
    (f"{CAMP} {RIDE} Dinner follows.", "Dinner follows.", False),
])
def test_a_riding_sentence_is_known_where_it_stands(text, sentence, rides):
    assert sa.names_riding({"summary": text}, {"field": "summary", "sentence": sentence}, "Invented Land") is rides


def test_a_highlight_is_not_read_as_the_longer_one_that_holds_its_words():
    walk, ride = "Follow the old fern path", "Follow the old fern path on an elephant ride"
    page = {"highlights": [ride, walk]}
    rides = [sa.names_riding(page, {"field": "highlights", "day": None, "sentence": s}, None) for s in (walk, ride)]
    assert rides == [False, True]
    assert sa._wholes(page, {"field": "highlights", "day": None, "sentence": walk}) == [sa._hash(walk)]


def test_riding_is_read_in_the_day_of_the_piece():
    text = f"Day 1 — Camp\n{CAMP} Kala on foot.\n\nDay 2 — River\n{CAMP} {RIDE}"
    on = [sa.names_riding({"itineraries": text}, {"field": "itineraries", "day": d, "sentence": CAMP}, None)
          for d in (1, 2)]
    assert on == [False, True]


@pytest.mark.asyncio
async def test_a_kept_piece_is_asked_again_when_the_rest_of_its_sentence_changed():
    piece = "The old chapel of St."
    fields = {**FIELDS, "aa_summary": f"{piece} Orla was painted blue by the sailors."}
    key = _key(piece, fields=fields)
    kept = _kept([sa._hash("")], whole=[sa._hash(fields["aa_summary"])])
    assert (await _doubtful({key: ("grey", 0.2, kept)}, fields=fields))[0]["asked_again"] is False
    moved = {**fields, "aa_summary": f"{piece} Orla was built of gold."}
    assert _key(piece, fields=moved) == key
    assert (await _doubtful({key: ("grey", 0.2, kept)}, fields=moved))[0]["asked_again"] is True
