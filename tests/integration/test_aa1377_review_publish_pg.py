"""AA-1375 / AA-1376 / AA-1377 (S305) — the Review Queue's per-day editing on real Postgres.

1. GET /admin/review-queue/{id}/findings reads the review's version: its days, a forbidden word tied to day 2 with its
   exact span, the source days beside them, the text hash; no draft yet;
2. a day saved through the draft save (base_version_num = the review's version) is a new human version: the AI version
   is untouched, the audit row holds the before / after text of that day only, and the findings now read the draft
   (the fixed word is gone);
3. a save against another version's open draft is refused (409 draft_other_base);
4. Publish to Master: switch off → 409 human_attest_off; a stale hash → 409 stale_text; an empty day → 422 with the day;
   an unconfirmed forbidden word → 422 confirmation_required; with forbidden words taken off
   cis.content.human_attest_confirm_codes the same word is a 422 structural_errors that no tick clears; then published: the draft approved with
   metadata.human_attest (revalidate_passed untouched), process_export with exit human_publish, the review row
   superseded and an approved row for the published version, an audit row with the attestation;
5. the promote of that published version passes the one human-edit rule (its attestation covers its text).

Needs CIS 457 (draft versions): skipped without it. Each test runs in one transaction that is rolled back;
process_export (its own connection) is replaced by a stand-in. Invented names and places only."""
import json
import os
import sys
import uuid
from unittest.mock import patch

import pytest
from fastapi import HTTPException

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.insert(0, os.path.dirname(__file__))
from test_aa1146_tour_versions_pg import MASTER, BATCH_ID, EDITOR, _request, conn  # noqa: E402,F401

from api.routers import admin_pipeline as ap  # noqa: E402
from services.content_generation import human_lock  # noqa: E402
from services.quality import human_attest  # noqa: E402
from services.quality.human_attest_settings import CONFIRMABLE, HUMAN_ATTEST_PUBLISH  # noqa: E402

SRC = ("Day 1: Arrive in Quillmoor, meet at the Brindle Inn.\n"
       "Day 2: Fern walk in the Larkspur valley to the falls.\n"
       "Day 3: Transfer to Quillmoor station.")
ITIN = ("Day 1 — Arrive in Quillmoor\nMeet your guide at the Brindle Inn and walk the old wharf lanes.\n\n"
        "Day 2 — Ferns of the Larkspur valley\nA stunning walk through fern gullies to the Larkspur falls.\n\n"
        "Day 3 — Depart\nTransfer to the Quillmoor station for your onward train.")
META = ("Walk the Quillmoor coast over three easy days, from the old wharf lanes to the fern gullies and the high, "
        "quiet waterfalls of the Larkspur valley.")


async def _review(conn):
    tour_id = uuid.uuid4()
    await conn.execute(
        "INSERT INTO silver_aa_internal.raw_tours (tour_id, tenant_id, batch_id, src_name, country, duration, "
        "src_itineraries) VALUES ($1, $2, $3, 'Quillmoor Ferns 3D', 'Thailand', '3 days', $4)",
        tour_id, MASTER, BATCH_ID, SRC)
    version = await conn.fetchval(
        "INSERT INTO silver_aa_internal.generated_content (tour_id, tenant_id, version_num, aa_name, aa_subtitle, "
        "aa_summary, aa_itineraries, aa_highlights, seo_title, seo_meta, status) VALUES ($1, $2, 1, "
        "'Quillmoor Ferns', 'Three days of ferns and falls', 'A gentle walk through fern valleys.', $3, "
        "'[\"Fern gullies\", \"Larkspur falls\", \"Wharf lanes\"]'::jsonb, 'Quillmoor Ferns: three easy days', $4, "
        "'hitl') RETURNING id::text", tour_id, MASTER, ITIN, META)
    review = await conn.fetchval(
        "INSERT INTO silver_aa_internal.review_queue (tour_id, generated_content_id, tenant_id, failure_summary, "
        "review_status) VALUES ($1, $2::uuid, $3, 'codes=FORBIDDEN_WORD', 'pending') RETURNING id::text",
        tour_id, version, MASTER)
    return str(tour_id), version, review


def _attest_on(on=True, codes=CONFIRMABLE):
    """The compiled defaults of the two CIS 523 settings, as the test wants them (no value row is stored)."""
    return patch.object(human_attest, "_default",
                        side_effect=lambda key: on if key == HUMAN_ATTEST_PUBLISH else list(codes))


async def _save_day(conn, tour_id, findings, index, body, **kw):
    from services.quality import review_days as rd
    preamble, days = rd.split_days(findings["fields"]["aa_itineraries"])
    text = rd.join_days(preamble, days, {index: body})
    return await ap.put_tour_draft(tour_id, _request(conn, **kw), ap.drafts.DraftSave(
        fields={"aa_itineraries": text}, reason="zz review queue day edit", base_version_num=1))


@pytest.mark.asyncio
async def test_findings_then_a_day_save_makes_a_human_version(conn):
    tour_id, version, review = await _review(conn)
    with _attest_on():
        view = await ap.admin_review_findings(review, _request(conn), x_admin_secret="s")
    assert view["text_from"] == "version" and view["draft"] is None and view["human_attest_publish"] is True
    assert [d["day"] for d in view["days"]] == [1, 2, 3]
    fw = [f for f in view["findings"] if f["code"] == "FORBIDDEN_WORD"]
    assert [(f["day"], view["days"][1]["body"][f["start"]:f["end"]]) for f in fw] == [(2, "stunning")]
    assert [d["day"] for d in view["source_days"]] == [1, 2, 3]
    assert view["notes"] == ["codes=FORBIDDEN_WORD"]
    assert view["text_sha"] == human_attest.text_sha(view["fields"])

    out = await _save_day(conn, tour_id, view, 1, "A calm walk through fern gullies to the Larkspur falls.")
    assert out["created"] and out["draft"]["base_version_num"] == 1
    assert await conn.fetchval("SELECT aa_itineraries FROM silver_aa_internal.generated_content WHERE id = "
                               "$1::uuid", version) == ITIN        # the AI version is untouched
    rows = await conn.fetch(
        "SELECT details::text AS details FROM acp_shared.audit_log WHERE action = 'tour_version.draft_saved' "
        "AND resource_id = $1", out["draft"]["id"])
    assert len(rows) == 1                                          # one save of this draft, one audit row
    audit = json.loads(rows[0]["details"])
    assert audit["days"] == [{"day": 2, "before": "A stunning walk through fern gullies to the Larkspur falls.",
                              "after": "A calm walk through fern gullies to the Larkspur falls."}]
    with _attest_on():
        again = await ap.admin_review_findings(review, _request(conn), x_admin_secret="s")
    assert again["text_from"] == "draft" and again["draft"]["id"] == out["draft"]["id"]
    assert not [f for f in again["findings"] if f["code"] == "FORBIDDEN_WORD"]
    # AA-1407: the open draft's editors read on real Postgres; the switch is off, so this role's publish passes
    assert again["publish_refusal"] is None and again["publish_refusal_message"] is None


@pytest.mark.asyncio
async def test_a_save_against_another_versions_draft_is_refused(conn):
    tour_id, _version, review = await _review(conn)
    await ap.put_tour_draft(tour_id, _request(conn), ap.drafts.DraftSave(
        fields={"aa_name": "Quillmoor Ferns Walk"}, reason="zz other edit", base_version_num=1))
    await conn.execute("UPDATE silver_aa_internal.generated_content SET parent_version_num = 7 WHERE tour_id = "
                       "$1::uuid AND status = 'draft'", tour_id)
    with pytest.raises(HTTPException) as e:
        await ap.put_tour_draft(tour_id, _request(conn), ap.drafts.DraftSave(
            fields={"aa_name": "Quillmoor Fern Walk"}, reason="zz review edit", base_version_num=1))
    assert e.value.status_code == 409 and e.value.detail["code"] == "draft_other_base"
    with _attest_on():
        view = await ap.admin_review_findings(review, _request(conn), x_admin_secret="s")
    assert view["draft"] is None and view["draft_conflict"]["base_version_num"] == 7


@pytest.mark.asyncio
async def test_publish_to_master_runs_the_structural_gate_only(conn):
    tour_id, version, review = await _review(conn)
    with _attest_on():
        view = await ap.admin_review_findings(review, _request(conn), x_admin_secret="s")
    await _save_day(conn, tour_id, view, 2, "")                       # day 3 emptied by mistake
    with _attest_on():
        view = await ap.admin_review_findings(review, _request(conn), x_admin_secret="s")
    body = ap.drafts.AttestBody(text_sha=view["text_sha"], confirm=[])

    with _attest_on(False), pytest.raises(HTTPException) as e:
        await ap.admin_review_publish(review, _request(conn), body, x_admin_secret="s")
    assert e.value.status_code == 409 and e.value.detail["code"] == "human_attest_off"
    with _attest_on(), pytest.raises(HTTPException) as e:
        await ap.admin_review_publish(review, _request(conn), ap.drafts.AttestBody(text_sha="0" * 64),
                                      x_admin_secret="s")
    assert e.value.status_code == 409 and e.value.detail["code"] == "stale_text"
    with _attest_on(), pytest.raises(HTTPException) as e:
        await ap.admin_review_publish(review, _request(conn), body, x_admin_secret="s")
    assert e.value.status_code == 422 and e.value.detail["code"] == "structural_errors"
    assert [(f["code"], f["day"]) for f in e.value.detail["findings"]] == [("EMPTY_DAY", 3)]

    await _save_day(conn, tour_id, view, 2, "Transfer to the Quillmoor station for your onward train.")
    with _attest_on():
        view = await ap.admin_review_findings(review, _request(conn), x_admin_secret="s")
    with _attest_on(), pytest.raises(HTTPException) as e:          # the forbidden word of day 2 is still there
        await ap.admin_review_publish(review, _request(conn), ap.drafts.AttestBody(text_sha=view["text_sha"]),
                                      x_admin_secret="s")
    assert e.value.status_code == 422 and e.value.detail["code"] == "confirmation_required"
    with _attest_on(codes=["meal_claim_unbacked"]):                # forbidden words taken off the tick list
        strict = await ap.admin_review_findings(review, _request(conn), x_admin_secret="s")
    assert {f["severity"] for f in strict["findings"] if f["code"] == "FORBIDDEN_WORD"} == {"block"}
    with _attest_on(codes=["meal_claim_unbacked"]), pytest.raises(HTTPException) as e:
        await ap.admin_review_publish(review, _request(conn), ap.drafts.AttestBody(
            text_sha=view["text_sha"], confirm=["FORBIDDEN_WORD"]), x_admin_secret="s")
    assert e.value.status_code == 422 and e.value.detail["code"] == "structural_errors"
    assert [f["code"] for f in e.value.detail["findings"]] == ["FORBIDDEN_WORD"]

    calls = []

    async def _export(version_id, **kw):
        calls.append(kw)
        assert await conn.fetchval("SELECT count(*) FROM silver_aa_internal.review_queue WHERE "
                                   "generated_content_id = $1::uuid AND review_status = 'approved'", version_id) == 1
        await human_lock.set_lock(conn, tour_id, by=kw["lock_by"], reason=kw["lock_reason"])
        return {"catalog_id": "pt-zz", "atomize_job_id": "job-zz"}
    with _attest_on(), patch("services.export.handler.process_export", _export):
        out = await ap.admin_review_publish(review, _request(conn), ap.drafts.AttestBody(
            text_sha=view["text_sha"], confirm=["FORBIDDEN_WORD"]), x_admin_secret="s")
    assert out["published"] and out["locked"] and out["review_id"] == review
    assert calls[0]["contract_exit"] == "human_publish" and calls[0]["atomize_created_by"] == "admin:review_publish"
    row = await conn.fetchrow("SELECT status::text AS s, revalidate_passed, metadata::text AS m FROM "
                              "silver_aa_internal.generated_content WHERE id = $1::uuid", out["version_id"])
    stamp = json.loads(row["m"])["human_attest"]
    assert row["s"] == "approved" and row["revalidate_passed"] is None
    assert stamp["by"] == f"admin:{EDITOR}" and stamp["confirmed"] == ["FORBIDDEN_WORD"]
    assert stamp["review_id"] == review and stamp["base_version_num"] == 1 and stamp["text_sha"] == view["text_sha"]
    assert await conn.fetchval("SELECT review_status::text FROM silver_aa_internal.review_queue WHERE id = $1::uuid",
                               review) == "superseded"
    assert await conn.fetchval("SELECT status::text FROM silver_aa_internal.generated_content WHERE id = $1::uuid",
                               version) == "hitl"                  # the AI version is kept as it was
    audit = json.loads(await conn.fetchval(
        "SELECT details::text FROM acp_shared.audit_log WHERE action = 'tour_version.published' AND resource_id = $1",
        out["version_id"]))
    assert audit["human_attest"]["text_sha"] == view["text_sha"] and audit["review_id"] == review

    # 5. the one human-edit rule: the published version's attestation covers its text
    gc = await conn.fetchrow("SELECT * FROM silver_aa_internal.generated_content WHERE id = $1::uuid",
                             out["version_id"])
    with _attest_on():
        assert await human_attest.cleared_in(conn, gc)
    with _attest_on(False):
        assert not await human_attest.cleared_in(conn, gc)


@pytest.mark.asyncio
async def test_publish_without_a_saved_edit_is_refused(conn):
    _tour_id, _version, review = await _review(conn)
    with _attest_on(), pytest.raises(HTTPException) as e:
        await ap.admin_review_publish(review, _request(conn), ap.drafts.AttestBody(text_sha="0" * 64),
                                      x_admin_secret="s")
    assert e.value.status_code == 409 and e.value.detail["code"] == "no_human_draft"
