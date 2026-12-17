"""AA-1428 — the routes around "Remove this sentence": the plan request is bounded (422) and runs off the event loop, a
kept finding still knows why its sentence cannot be removed (Undo moves it back from the page's cache), and the stale
answer of a draft save names another person only. Invented tour text only."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from api.routers.admin_pipeline import drafts
from api.routers.admin_pipeline.review_days import mark_cut_problems
from api.routers.admin_pipeline.review_sentences import MAX_LIST_ITEMS, MAX_TEXT_CHARS, SentencePlanBody
from services.quality import sentence_cut

ONLY = "The chapel was built in 1893 by sailors."
FIELDS = {"aa_summary": "A gentle walk. Tea is at five.", "aa_description": ONLY}
PLACE = {"field": "aa_description"}


def _body(**fields):
    return {"place": PLACE, "sentence": ONLY, "fields": fields}


def test_a_page_of_normal_size_is_accepted():
    assert SentencePlanBody(**_body(**FIELDS)).fields == FIELDS


@pytest.mark.parametrize("fields", [
    {"aa_summary": "a" * (MAX_TEXT_CHARS + 1)},
    {"aa_summary": "a" * (MAX_TEXT_CHARS // 2), "aa_description": "b" * (MAX_TEXT_CHARS // 2 + 1)},
    {"aa_highlights": ["x"] * (MAX_LIST_ITEMS + 1)},
    {f"f{i}": "x" for i in range(41)},
])
def test_a_request_too_big_is_refused(fields):
    with pytest.raises(ValidationError):
        SentencePlanBody(**_body(**fields))


def test_kept_findings_also_say_why_their_sentence_cannot_go():
    tea = {"field": "aa_summary", "day_index": None, "item": None, "check": {"sentence": "Tea is at five."}}
    view = {"findings": [tea],
            "kept": [{"field": "aa_description", "day_index": None, "item": None, "check": {"sentence": ONLY}},
                     {"field": "aa_summary", "day_index": None, "item": None}]}
    mark_cut_problems(view, sentence_cut.Page(FIELDS, "Thailand"))
    assert view["findings"][0]["check"]["cut_problem"] is None
    assert view["kept"][0]["check"]["cut_problem"] == "only_sentence"
    assert "check" not in view["kept"][1]


NOW = datetime(2026, 12, 18, 9, 0, tzinfo=timezone.utc)


@pytest.mark.parametrize("actor,at,edited,named", [
    ("staff:minh", NOW, NOW, "minh"),                                    # another person's save: named
    ("staff:me", NOW, NOW, ""),                                          # my own other tab: "someone"
    ("staff:minh", NOW - timedelta(minutes=5), NOW, ""),                 # the text changed after that save
    ("staff:minh", NOW, None, "minh"),
])
def test_the_stale_answer_names_another_person_only(actor, at, edited, named):
    assert drafts._named_saver({"actor": actor, "created_at": at}, "staff:me", edited) == named


def test_no_save_row_names_nobody():
    assert drafts._named_saver(None, "staff:me", NOW) == ""


def test_a_save_carries_the_removed_sentences_and_bounds_them():
    body = drafts.DraftSave(reason="Removed a sentence", cuts=[{"field": "aa_summary", "sentence": "Tea is at five."}])
    assert body.cuts[0].model_dump() == {"field": "aa_summary", "day_index": None, "item": None,
                                         "sentence": "Tea is at five."}
    assert drafts.DraftSave(reason="Plain edit").cuts == []
    with pytest.raises(ValidationError):
        drafts.DraftSave(reason="Removed", cuts=[{"field": "aa_summary", "sentence": "x"}] * 101)
