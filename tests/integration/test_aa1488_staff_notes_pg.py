"""AA-1488 — the note of a waiting row (Review Queue, Duplicate Review), on real Postgres. Invented names only."""
import json
import os
import sys
import uuid

import pytest
from fastapi import HTTPException

sys.path.insert(0, os.path.dirname(__file__))
from test_aa1368_review_assignment import (  # noqa: E402,F401 — the same rolled-back connection and fixture rows
    BATCH_ID, MASTER, _req, _review_row, conn, no_secret,
)

from api.routers import admin_pipeline as ap  # noqa: E402

NOTE = "The price names two group sizes.\nAsk Kavora Trails which one is right."


async def _refused(call) -> int:
    with pytest.raises(HTTPException) as e:
        await call
    return e.value.status_code


async def _review_note(conn, rid, text):  # noqa: F811
    return await ap.set_review_note(rid, ap.NoteBody(note=text), _req(conn), x_admin_secret="x")


async def _staging_note(conn, sid, text):  # noqa: F811
    return await ap.set_staging_note(sid, ap.NoteBody(note=text), _req(conn), x_admin_secret="x")


async def _staged(conn) -> str:  # noqa: F811
    payload = {"src_name": "Quillmere Ridge 3D", "country": "Laos", "twice_in_file": True}
    return str(await conn.fetchval(
        "INSERT INTO silver_aa_internal.upload_staging (batch_id, tenant_id, parsed_payload, decision) "
        "VALUES ($1::uuid, $2::uuid, $3::jsonb, 'pending') RETURNING id", BATCH_ID, MASTER, json.dumps(payload)))


@pytest.mark.asyncio
async def test_a_review_note_is_written_changed_and_removed_with_an_audit_row_each(conn, no_secret):  # noqa: F811
    rid = await _review_row(conn)
    assert (await _review_note(conn, rid, f"  {NOTE} "))["note"] == NOTE
    page = await ap.admin_review_queue(_req(conn), x_admin_secret="x", page_size=5)
    assert [r["reviewer_notes"] for r in page["data"]] == [NOTE]
    await _review_note(conn, rid, NOTE)                      # the same text: nothing written
    assert (await _review_note(conn, rid, "  "))["note"] is None
    rows = await conn.fetch("SELECT details FROM acp_shared.audit_log WHERE action = 'review.note_set' "
                            "AND resource_id = $1", rid)
    details = [json.loads(r["details"]) for r in rows]
    assert len(details) == 2
    assert {"before": None, "after": NOTE} in details and {"before": NOTE, "after": None} in details


@pytest.mark.asyncio
async def test_a_closed_unknown_or_other_tenants_review_takes_no_note(conn, no_secret):  # noqa: F811
    closed, foreign = await _review_row(conn, "approved"), await _review_row(conn)
    assert await _refused(_review_note(conn, closed, NOTE)) == 409
    assert await _refused(_review_note(conn, str(uuid.uuid4()), NOTE)) == 404
    assert await _refused(_review_note(conn, "nope", NOTE)) == 422
    other = await conn.fetchval("SELECT tenant_id FROM shared.tenants WHERE tenant_id <> $1::uuid LIMIT 1", MASTER)
    if other is not None:
        await conn.execute("UPDATE silver_aa_internal.review_queue SET tenant_id = $2 WHERE id = $1::uuid", foreign,
                           other)
        assert await _refused(_review_note(conn, foreign, NOTE)) == 404


@pytest.mark.asyncio
async def test_a_staging_note_shows_in_the_list_and_never_reaches_the_tour(conn, no_secret):  # noqa: F811
    sid = await _staged(conn)
    await _staging_note(conn, sid, NOTE)
    item = next(i for i in (await ap.list_upload_staging(BATCH_ID, _req(conn), x_admin_secret="x"))["items"]
                if i["staging_id"] == sid)
    assert item["staff_note"] == NOTE and "staff_note" not in item["incoming"] and item["twice_in_file"] is True
    out = await ap.decide_staging(sid, ap.DecideRequest(decision="create_new"), _req(conn), x_admin_secret="x",
                                  x_admin_user_id=None)
    tour = await conn.fetchval("SELECT to_jsonb(r)::text FROM silver_aa_internal.raw_tours r WHERE tour_id = $1::uuid",
                               out["new_tour_id"])
    assert "Quillmere Ridge 3D" in tour and "Kavora Trails" not in tour
    assert await _refused(_staging_note(conn, sid, NOTE)) == 404      # decided: the row is gone


@pytest.mark.asyncio
async def test_an_empty_staging_note_removes_the_key_only(conn, no_secret):  # noqa: F811
    sid = await _staged(conn)
    await _staging_note(conn, sid, NOTE)
    assert (await _staging_note(conn, sid, ""))["note"] is None
    payload = json.loads(await conn.fetchval(
        "SELECT parsed_payload FROM silver_aa_internal.upload_staging WHERE id = $1::uuid", sid))
    assert payload == {"src_name": "Quillmere Ridge 3D", "country": "Laos", "twice_in_file": True}


@pytest.mark.asyncio
async def test_the_note_stays_when_the_tour_leaves_the_catalogue(conn, no_secret):  # noqa: F811
    from services.tour_lifecycle import service
    rid = await _review_row(conn)
    await _review_note(conn, rid, NOTE)
    tour = await conn.fetchval("SELECT tour_id::text FROM silver_aa_internal.review_queue WHERE id = $1::uuid", rid)
    out = service.Outcome("retire", tour, tour, "Quillmere Ridge 3D")
    await service._dismiss_reviews(conn, out, all_of_key=True)
    row = await conn.fetchrow("SELECT review_status::text AS st, reviewer_notes FROM silver_aa_internal.review_queue "
                              "WHERE id = $1::uuid", rid)
    assert out.reviews_dismissed == 1 and row["st"] == "dismissed"
    assert row["reviewer_notes"] == f"{NOTE}\ntour no longer served: tour lifecycle retire"
