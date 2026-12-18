"""AA-1428 — removing one sentence of a Review Queue tour, on real Postgres: the plan route reads the text in the editor
and writes nothing; the draft save refuses only a field another person changed in the meantime.

Each test runs in one transaction that is rolled back. Invented names and places only."""
import os
import sys

import pytest
from fastapi import HTTPException

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.insert(0, os.path.dirname(__file__))
from test_aa1146_tour_versions_pg import EDITOR, LEAD, _request, conn  # noqa: E402,F401
from test_aa1428_review_answers_pg import BREAKFAST, IT, ITIN, PATH, SUMMARY, _doubt, _findings, _review  # noqa: E402

from api.routers import admin_pipeline as ap  # noqa: E402
from services.quality import review_days as rd  # noqa: E402


async def _plan(conn, review, place, sentence, fields, take=None):
    return await ap.admin_plan_sentence_cut(review, ap.SentencePlanBody(place=place, sentence=sentence, fields=fields,
                                                                        take=take), _request(conn), x_admin_secret="s")


def _text(view, **edits):
    return {**{f: view["fields"][f] for f in rd.TEXT_FIELDS}, **edits}


async def _state(conn, tour_id):
    return await conn.fetchrow(
        "SELECT (SELECT count(*) FROM silver_aa_internal.generated_content WHERE tour_id = $1::uuid) AS versions, "
        "(SELECT count(*) FROM acp_shared.audit_log) AS audits, (SELECT count(*) FROM shared.llm_call_log) AS calls, "
        "(SELECT count(*) FROM shared.decision_log WHERE outcome IS NOT NULL) AS answers", tour_id)


@pytest.mark.asyncio
async def test_the_plan_reads_the_editor_and_writes_nothing(conn):
    tour_id, version, review = await _review(conn)
    await _doubt(conn, version, PATH, 2)
    await _doubt(conn, version, BREAKFAST, 1)
    view, cards, _kept = await _findings(conn, review)
    assert {c["check"]["sentence"]: c["check"]["cut_problem"] for c in cards} == {PATH: None, BREAKFAST: None}
    before = await _state(conn, tour_id)
    out = await _plan(conn, review, {"field": "aa_itineraries", "day_index": 0}, BREAKFAST, _text(view))
    assert [(c["day"], c["match"], c["ticked"]) for c in out["changes"]] == [(1, "target", True), (2, "same", True)]
    assert [r["after"] for r in out["results"]][0] == "Meet your guide at the pier."
    # a sentence that is only in the editor yet
    typed = _text(view, aa_summary=f"{SUMMARY} The lodge has nine rooms.")
    out = await _plan(conn, review, {"field": "aa_summary"}, "The lodge has nine rooms.", typed)
    assert out["results"] == [{"field": "aa_summary", "day_index": None, "day": None, "item": None, "part": None,
                               "before": typed["aa_summary"], "after": SUMMARY, "leaning": [], "half": []}]
    assert out["known"] == []
    out = await _plan(conn, review, {"field": "aa_summary"}, SUMMARY.split(". ")[0] + ".", _text(view))
    assert [x["text"] for x in out["results"][0]["leaning"]] == [IT]
    assert await _state(conn, tour_id) == before
    for place, sentence, fields, status in (
            ({"field": "aa_summary"}, "Not in this text.", _text(view), 404),
            ({"field": "aa_summary"}, IT, {"og_tags": {}}, 422)):
        with pytest.raises(HTTPException) as e:
            await _plan(conn, review, place, sentence, fields)
        assert e.value.status_code == status


@pytest.mark.asyncio
async def test_a_save_is_refused_only_for_the_field_someone_else_changed(conn):
    tour_id, _version, review = await _review(conn)
    view, _cards, _kept = await _findings(conn, review)
    shas = view["field_shas"]

    async def save(user, fields, **kw):
        return await ap.put_tour_draft(tour_id, _request(conn, user=user), ap.drafts.DraftSave(
            fields=fields, reason="zz review edit", base_version_num=1, expected=shas, **kw))

    await save(LEAD, {"aa_summary": "The new wall keeps the boats safe."})
    out = await save(EDITOR, {"aa_itineraries": ITIN.replace(PATH + " ", "")})            # another field: saved
    assert PATH not in out["draft"]["fields"]["aa_itineraries"]
    assert out["draft"]["fields"]["aa_summary"] == "The new wall keeps the boats safe."   # and the other edit is kept
    with pytest.raises(HTTPException) as e:
        async with conn.transaction():
            await save(LEAD, {"aa_itineraries": ITIN.replace(BREAKFAST, ""), "seo_title": "Quillmoor: three days"})
    detail = e.value.detail
    assert (e.value.status_code, detail["code"], detail["by_name"]) == (409, "stale_fields", "Lan Vo")
    assert [f["field"] for f in detail["fields"]] == ["aa_itineraries"] and PATH not in detail["fields"][0]["current"]
    draft = await conn.fetchrow("SELECT seo_title FROM silver_aa_internal.generated_content WHERE tour_id = $1::uuid "
                                "AND status = 'draft'", tour_id)
    assert draft["seo_title"] == "Quillmoor Ferns: three easy days"                       # nothing of it was saved
    fresh, _cards, _kept = await _findings(conn, review)                                   # on the new text it goes in
    shas = fresh["field_shas"]
    assert (await save(LEAD, {"seo_title": "Quillmoor: three days"}))["created"] is False
