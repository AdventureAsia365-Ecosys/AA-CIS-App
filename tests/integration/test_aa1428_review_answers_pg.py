"""AA-1428 — a reviewer's answer about one doubtful sentence, on real Postgres: GET .../findings shows the sentence with
what the supplier wrote, POST .../claims/label keeps it or takes the answer back.

1. a "not sure" sentence: its card has the closest passage and no missing number; Keep stores truth null, the two
   optional answers true / false, each with one audit row; the kept sentence moves to ``kept`` with who and when, a new
   read included; Undo brings it back; a version the AI writes later keeps the answer while source and sentence stay;
2. Approve overwrites neither answer;
3. a stored violation with no check row has no button (``not_logged``) and an answer for it is a 409, nothing stored;
4. the same sentence on two days: Keep answers the asked day only;
5. another person's answer is replaced only on request (409 ``other_answer`` with the name), in both directions;
6. a sentence of the open draft can be kept, one that left the text is a 404;
7. an elephant-riding sentence has no answer here, and a Keep never stands in for that confirmation;
8. a sentence the checker read in two pieces ("St.") is one card: one Keep or Undo stamps both, or neither when one is
   refused, and riding in one piece refuses the other.

Each test runs in one transaction that is rolled back. Invented names and places only."""
import json
import os
import sys
import uuid

import pytest
from fastapi import HTTPException

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.insert(0, os.path.dirname(__file__))
from test_aa1146_tour_versions_pg import MASTER, BATCH_ID, EDITOR, LEAD, _request, conn  # noqa: E402,F401

from api.routers import admin_pipeline as ap  # noqa: E402
from services.content_generation import grounding as gr  # noqa: E402

SRC = ("Day 1: Arrive in Quillmoor. Breakfast at the Brindle Inn.\n"
       "Day 2: Fern walk in the Larkspur valley to the falls.\n"
       "Day 3: Transfer to Quillmoor station.")
BREAKFAST = "Breakfast is included at the hotel."
PATH = "The fern path to the falls is gentle and shaded."
RIDE = "Enjoy an elephant ride to the river bank."
IT = "It was built by fishermen long ago."
SUMMARY = f"The old chapel stands on the hill. {IT}"
ITIN = (f"Day 1 — Arrive in Quillmoor\nMeet your guide at the pier. {BREAKFAST}\n\n"
        f"Day 2 — Ferns of the Larkspur valley\n{PATH} {BREAKFAST} {RIDE}\n\n"
        "Day 3 — Depart\nTransfer to the Quillmoor station for your onward train.")
META = ("Walk the Quillmoor coast over three easy days, from the old wharf lanes to the fern gullies and the high, "
        "quiet waterfalls of the Larkspur valley.")


async def _staff(conn):
    for uid, name in ((EDITOR, "Lan Vo"), (LEAD, "Minh Do")):
        await conn.execute(
            "INSERT INTO shared.admin_users (id, username, email, display_name, role) VALUES ($1::uuid, $2, $3, $4, "
            "'admin') ON CONFLICT (id) DO UPDATE SET display_name = EXCLUDED.display_name", uid,
            f"zz-{uid[-2:]}", f"zz-{uid[-2:]}@adventure.asia", name)


async def _review(conn, violations=(), summary=SUMMARY):
    await _staff(conn)
    tour_id = uuid.uuid4()
    await conn.execute(
        "INSERT INTO silver_aa_internal.raw_tours (tour_id, tenant_id, batch_id, src_name, country, duration, "
        "src_itineraries) VALUES ($1, $2, $3, 'Quillmoor Coast 3D', 'Thailand', '3 days', $4)",
        tour_id, MASTER, BATCH_ID, SRC)
    version = await conn.fetchval(
        "INSERT INTO silver_aa_internal.generated_content (tour_id, tenant_id, version_num, aa_name, aa_subtitle, "
        "aa_summary, aa_itineraries, aa_highlights, seo_title, seo_meta, status, metadata) VALUES ($1, $2, 1, "
        "'Quillmoor Ferns', 'Three days of ferns and falls', $6, $3, "
        "'[\"Fern gullies\", \"Larkspur falls\", \"Wharf lanes\"]'::jsonb, 'Quillmoor Ferns: three easy days', $4, "
        "'hitl', $5::jsonb) RETURNING id::text", tour_id, MASTER, ITIN, META,
        json.dumps({"grounding": {"violations": list(violations)}}), summary)
    review = await conn.fetchval(
        "INSERT INTO silver_aa_internal.review_queue (tour_id, generated_content_id, tenant_id, failure_summary, "
        "review_status) VALUES ($1, $2::uuid, $3, 'codes=UNSUPPORTED_CLAIM', 'pending') RETURNING id::text",
        tour_id, version, MASTER)
    return str(tour_id), version, review


async def _units(conn, version):
    row = await conn.fetchrow(
        "SELECT rt.src_name, rt.src_subtitle, rt.src_summary, rt.src_description, rt.src_highlights, "
        "rt.src_itineraries, rt.country, rt.duration, rt.price_raw, rt.inclusions, rt.exclusions, gc.aa_subtitle, "
        "gc.aa_summary, gc.aa_highlights, gc.aa_itineraries FROM silver_aa_internal.generated_content gc JOIN "
        "silver_aa_internal.raw_tours rt USING (tour_id) WHERE gc.id = $1::uuid", version)
    return gr.review_units(gr.tour_from_row(row), gr.generated_from_row(row)), row


async def _check(conn, key, zone="grey", p=0.3):
    await conn.execute(
        "INSERT INTO shared.decision_log (stage, question_key, subject_key, mode, zone, probability) "
        "VALUES ('s1_grounding', $1, $2, 'enforce', $3, $4)", gr.QUESTION, key, zone, p)


async def _doubt(conn, version, sentence, day=None, **kw):
    units, _row = await _units(conn, version)
    key = next(u["subject_key"] for u in units if u["sentence"] == sentence and u["day"] == day)
    await _check(conn, key, **kw)
    return key


async def _findings(conn, review):
    view = await ap.admin_review_findings(review, _request(conn), x_admin_secret="s")
    return view, [f for f in view["findings"] if f.get("check")], view["kept"]


async def _answer(conn, review, key, user=EDITOR, **body):
    return await ap.admin_label_review_claim(review, ap.ClaimLabelBody(subject_key=key, **body), _request(conn, user=user),
                                             x_admin_secret="s", x_admin_user_id=user)


async def _outcome(conn, key):
    raw = await conn.fetchval("SELECT outcome FROM shared.decision_log WHERE subject_key = $1 LIMIT 1", key)
    return json.loads(raw) if raw else None


async def _refused(conn, review, key, **body):
    with pytest.raises(HTTPException) as e:
        await _answer(conn, review, key, **body)
    return e.value


@pytest.mark.asyncio
async def test_keep_undo_and_the_optional_reason(conn):
    tour_id, version, review = await _review(conn)
    key = await _doubt(conn, version, PATH, 2)
    view, cards, kept = await _findings(conn, review)
    check = cards[0]["check"]
    assert len(cards) == 1 and kept == [] and cards[0]["code"] == "CLAIM_UNCERTAIN" and check["missing"] == []
    assert check["passage"]["text"] == "Fern walk in the Larkspur valley to the falls." and check["blocked"] is None
    at = check["passage"]["at"]
    assert view["source_fields"][at["index"]]["text"][at["start"]:at["end"]] == check["passage"]["text"]
    assert view["days"][1]["body"][cards[0]["start"]:cards[0]["end"]] == PATH == check["sentence"]

    for basis, truth in ((None, None), ("in_source", True), ("background", False)):
        out = await _answer(conn, review, key, kept=True, basis=basis)
        assert out["rows_updated"] == 1 and out["kept"] and out["answer"]["by_name"] == "Lan Vo"
        stored = await _outcome(conn, key)
        assert (stored["truth"], stored["source"], stored["basis"], stored["ref"]) == \
            (truth, "review_sentence_kept", basis, review)
    again = await _answer(conn, review, key, kept=True, basis="background")
    assert again["rows_updated"] == 0 and again["answer"]["basis"] == "background"      # nothing new to store
    _view, cards, kept = await _findings(conn, review)
    assert cards == [] and [(f["check"]["subject_key"], f["check"]["answer"]["kind"]) for f in kept] == [(key, "kept")]
    assert kept[0]["check"]["answer"]["by_name"] == "Lan Vo" and kept[0]["check"]["answer"]["at"]

    # a version the AI writes later with the same sentence: still listed as kept, never hidden
    later = await conn.fetchval(
        "INSERT INTO silver_aa_internal.generated_content (tour_id, tenant_id, version_num, aa_name, aa_subtitle, "
        "aa_summary, aa_itineraries, aa_highlights, seo_title, seo_meta, status) SELECT tour_id, tenant_id, 2, aa_name, "
        "'Another subtitle for the walk', aa_summary, aa_itineraries, aa_highlights, seo_title, seo_meta, 'hitl' FROM "
        "silver_aa_internal.generated_content WHERE id = $1::uuid RETURNING id::text", version)
    review2 = await conn.fetchval(
        "INSERT INTO silver_aa_internal.review_queue (tour_id, generated_content_id, tenant_id, failure_summary, "
        "review_status) VALUES ($1::uuid, $2::uuid, $3, 'x', 'pending') RETURNING id::text", tour_id, later, MASTER)
    _view, cards, kept = await _findings(conn, review2)
    assert cards == [] and len(kept) == 1

    out = await _answer(conn, review, key, kept=False)
    assert out["answer"] is None and await _outcome(conn, key) is None
    _view, cards, kept = await _findings(conn, review)
    assert len(cards) == 1 and kept == []
    actions = [r["action"] for r in await conn.fetch(
        "SELECT action FROM acp_shared.audit_log WHERE resource_type = 'review_queue' AND resource_id = $1 AND action "
        "LIKE 'review.sentence_%'", review)]
    assert sorted(actions) == ["review.sentence_keep_undone"] + ["review.sentence_kept"] * 3


@pytest.mark.asyncio
async def test_an_approve_overwrites_no_answer(conn):
    _tour, version, review = await _review(conn)
    plain, general, other = [await _doubt(conn, version, s, d) for s, d in ((PATH, 2), (IT, None), (BREAKFAST, 1))]
    await _answer(conn, review, plain, kept=True)
    await _answer(conn, review, general, kept=True, basis="background")
    _units_, row = await _units(conn, version)
    assert await gr.record_approved_outcome(conn, gr.tour_from_row(row), gr.generated_from_row(row)) == 1
    assert [(await _outcome(conn, k))["truth"] for k in (plain, general, other)] == [None, False, True]


@pytest.mark.asyncio
async def test_a_stored_violation_without_a_check_row_has_no_button(conn):
    _tour, version, review = await _review(conn, [{"field": "summary", "sentence": IT, "code": "UNSUPPORTED_NUMBER"}])
    _view, cards, _kept = await _findings(conn, review)
    assert [(f["code"], f["check"]["blocked"]) for f in cards] == [("UNSUPPORTED_NUMBER", "not_logged")]
    key = cards[0]["check"]["subject_key"]
    refused = await _refused(conn, review, key, kept=True)
    assert refused.status_code == 409 and refused.detail["code"] == "not_logged"
    assert await _outcome(conn, key) is None
    # with the row it is one card, not two: the violation and the verdict are about one sentence
    await _check(conn, key)
    _view, cards, _kept = await _findings(conn, review)
    assert [f["check"]["codes"] for f in cards] == [["UNSUPPORTED_NUMBER", "CLAIM_UNCERTAIN"]]


@pytest.mark.asyncio
async def test_the_same_sentence_on_two_days_is_answered_day_by_day(conn):
    _tour, version, review = await _review(conn)
    one, two = await _doubt(conn, version, BREAKFAST, 1), await _doubt(conn, version, BREAKFAST, 2)
    assert one != two
    await _answer(conn, review, one, kept=True)
    _view, cards, kept = await _findings(conn, review)
    assert [f["day"] for f in kept] == [1] and [f["day"] for f in cards] == [2]


@pytest.mark.asyncio
async def test_another_persons_answer_is_replaced_only_on_request(conn):
    _tour, version, review = await _review(conn)
    key = await _doubt(conn, version, PATH, 2)
    await _answer(conn, review, key, user=LEAD, unsupported=True)
    refused = await _refused(conn, review, key, kept=True)
    assert (refused.status_code, refused.detail["code"], refused.detail["answer"]["by_name"]) == \
        (409, "other_answer", "Minh Do")
    assert (await _outcome(conn, key))["source"] == "review_sentence_unsupported"
    assert (await _answer(conn, review, key, kept=True, replace=True))["answer"]["by_name"] == "Lan Vo"
    refused = await _refused(conn, review, key, user=LEAD, unsupported=True)          # and the other way round
    assert refused.detail["code"] == "other_answer" and refused.detail["answer"]["kind"] == "kept"
    await _answer(conn, review, key, unsupported=True)                                # her own answer: no question
    assert (await _outcome(conn, key))["truth"] is False
    details = [json.loads(r["d"])["replaced"] for r in await conn.fetch(
        "SELECT details::text AS d FROM acp_shared.audit_log WHERE resource_id = $1 AND action LIKE "
        "'review.sentence_%'", review)]
    assert sorted(d["by"] for d in details if d) == sorted([LEAD, EDITOR])


@pytest.mark.asyncio
async def test_the_text_of_the_open_draft_is_what_is_answered(conn):
    tour_id, version, review = await _review(conn)
    old = await _doubt(conn, version, PATH, 2)
    new = "The fern path to the falls takes one slow hour."
    await ap.put_tour_draft(tour_id, _request(conn), ap.drafts.DraftSave(
        fields={"aa_itineraries": ITIN.replace(PATH, new), "aa_summary": "The new wall keeps boats safe. " + IT},
        reason="zz reworded", base_version_num=1))
    refused = await _refused(conn, review, old, kept=True)
    assert refused.status_code == 404 and refused.detail["code"] == "sentence_gone"
    draft = await conn.fetchval("SELECT id::text AS id FROM silver_aa_internal.generated_content WHERE tour_id = "
                                "$1::uuid AND status = 'draft'", tour_id)
    key = await _doubt(conn, draft, new, 2)                      # a re-check of the draft asked about the new words
    await _answer(conn, review, key, kept=True)
    _view, cards, kept = await _findings(conn, review)
    assert cards == [] and [f["check"]["subject_key"] for f in kept] == [key]


@pytest.mark.asyncio
async def test_it_is_asked_again_after_the_sentence_before_it_changed(conn):
    tour_id, version, review = await _review(conn)
    key = await _doubt(conn, version, IT)
    await _answer(conn, review, key, kept=True)
    await ap.put_tour_draft(tour_id, _request(conn), ap.drafts.DraftSave(
        fields={"aa_summary": "The new harbour wall keeps the boats safe. " + IT}, reason="zz moved",
        base_version_num=1))
    _view, cards, kept = await _findings(conn, review)
    assert kept == [] and cards[0]["check"]["asked_again"] and cards[0]["check"]["answer"]["kind"] == "kept"
    assert (await _answer(conn, review, key, kept=True))["rows_updated"] == 1        # kept for the new text
    _view, cards, kept = await _findings(conn, review)
    assert cards == [] and len(kept) == 1


@pytest.mark.asyncio
async def test_a_riding_sentence_is_answered_by_its_own_finding_only(conn):
    _tour, version, review = await _review(conn)
    key = await _doubt(conn, version, RIDE, 2)
    view, cards, _kept = await _findings(conn, review)
    assert [f["check"]["blocked"] for f in cards] == ["policy"]
    refused = await _refused(conn, review, key, kept=True)
    assert refused.status_code == 409 and refused.detail["code"] == "policy_sentence"
    assert await _outcome(conn, key) is None
    assert [f["code"] for f in view["findings"] if f["severity"] == "confirm" and f["code"] == "ELEPHANT_RIDING"]


@pytest.mark.asyncio
async def test_a_sentence_in_two_pieces_is_answered_whole(conn):
    head, tail = "The church of St.", "Orla was built in 1893 by French sailors."
    _tour, version, review = await _review(conn, summary=f"A gentle walk starts here. {head} {tail}")
    keys = [await _doubt(conn, version, s) for s in (head, tail)]
    _view, cards, _kept = await _findings(conn, review)
    assert [(f["check"]["sentence"], f["check"]["subject_keys"]) for f in cards] == [(f"{head} {tail}", keys)]
    await _answer(conn, review, keys[0], kept=True)                        # half an answer: the sentence stays open
    _view, cards, kept = await _findings(conn, review)
    assert kept == [] and [f["check"]["subject_keys"] for f in cards] == [keys]
    await _answer(conn, review, keys[0], kept=False)

    await _answer(conn, review, keys[1], user=LEAD, unsupported=True)
    refused = await _refused(conn, review, keys[0], also=keys[1:], kept=True)
    assert refused.detail["code"] == "other_answer" and await _outcome(conn, keys[0]) is None       # all or none
    out = await _answer(conn, review, keys[0], also=keys[1:], kept=True, replace=True)
    assert out["rows_updated"] == 2 and out["answer"]["by_name"] == "Lan Vo"
    _view, cards, kept = await _findings(conn, review)
    assert cards == [] and [f["check"]["sentence"] for f in kept] == [f"{head} {tail}"]
    assert (await _answer(conn, review, keys[0], also=keys[1:], kept=True))["rows_updated"] == 0
    assert (await _answer(conn, review, keys[0], also=keys[1:], kept=False))["rows_updated"] == 2
    assert [await _outcome(conn, k) for k in keys] == [None, None]


@pytest.mark.asyncio
async def test_riding_in_the_other_piece_of_a_sentence_refuses_the_keep(conn):
    head, tail = "We visit the old camp at Mt.", "Kala and take an elephant ride to the river."
    _tour, version, review = await _review(conn, summary=f"{head} {tail}")
    keys = [await _doubt(conn, version, s) for s in (head, tail)]
    _view, cards, _kept = await _findings(conn, review)
    assert [f["check"]["blocked"] for f in cards] == ["policy"]
    for key in keys:
        refused = await _refused(conn, review, key, kept=True)
        assert (refused.status_code, refused.detail["code"]) == (409, "policy_sentence")
        assert await _outcome(conn, key) is None
