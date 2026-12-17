"""AA-1406 (S312) — Send for approval and Today's "Sent for your approval" on real Postgres.

The writer saves a wording draft (PUT /admin/tours/{id}/draft), presses Send (POST .../draft/send): one mark in the
draft's metadata and one audit row; the approver's count goes up by one. A later save takes the mark back (count
down); a new draft never inherits a mark; a workspace facts save marks it changed. Every open fact draft counts with
no send step. A wording draft from a version with a pending Review Queue row (an elephant-riding hold) is published
from the review and not counted; a draft from another version and every fact draft still count. The viewer's own
drafts are left out of their count and are their "Sent for approval" list. The list route reads the same FROM / WHERE
(count = list length).

Each test runs in one transaction that is rolled back. Invented names and places only.
"""
import json
import os
import sys
import uuid
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import asyncpg
import pytest
import pytest_asyncio
from fastapi import HTTPException

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.insert(0, os.path.dirname(__file__))
from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402

from api.routers.admin_pipeline import drafts, fact_drafts, tour_detail  # noqa: E402
from services.content_generation import to_publish  # noqa: E402
from services.quality import policy_review  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
MASTER = "00000000-0000-0000-0000-000000000001"
BATCH_ID = "00000000-0000-0000-0000-000000000002"
WRITER = "00000000-0000-4000-8000-0000000014a1"
APPROVER = "00000000-0000-4000-8000-0000000014a2"
W_ACTOR, A_ACTOR = f"admin:{WRITER}", f"admin:{APPROVER}"


class _OneConnPool:
    def __init__(self, conn):
        self.conn = conn

    @asynccontextmanager
    async def acquire(self, timeout=None):
        yield self.conn


def _request(conn, *, role="content", user=WRITER):
    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(pool=_OneConnPool(conn))), scope={},
                           state=SimpleNamespace(), headers={"x-admin-role": role, "x-admin-user-id": user},
                           json=AsyncMock(return_value={}))


@pytest_asyncio.fixture
async def conn():
    c = await asyncpg.connect(DSN)
    tr = c.transaction()
    await tr.start()
    try:
        with patch.object(drafts, "verify_admin_secret", MagicMock()), \
                patch.object(fact_drafts, "verify_admin_secret", MagicMock()):
            yield c
    finally:
        await tr.rollback()
        await c.close()


async def _tour(conn, *, manual: bool = False) -> str:
    tour_id = str(uuid.uuid4())
    await conn.execute(
        "INSERT INTO silver_aa_internal.raw_tours (tour_id, tenant_id, batch_id, src_name, country, duration, "
        "src_itineraries) VALUES ($1, $2, $3, 'Tarnwick Valley Walk 3D', 'Thailand', '3 days', 'Day 1: Arrive in "
        "Tarnwick. Day 2: Walk the Velloway ridge. Day 3: Home.')", uuid.UUID(tour_id), MASTER, BATCH_ID)
    if manual:
        await conn.execute("UPDATE silver_aa_internal.raw_tours SET entry_origin = 'manual' WHERE tour_id = $1::uuid",
                           tour_id)
    v1 = await conn.fetchval(
        "INSERT INTO silver_aa_internal.generated_content (tour_id, tenant_id, version_num, aa_name, aa_summary, "
        "aa_highlights, status) VALUES ($1, $2, 1, 'Tarnwick Valley Walk', 'Three quiet days', "
        "'[\"Velloway ridge\"]'::jsonb, 'approved') RETURNING id", uuid.UUID(tour_id), MASTER)
    await conn.execute(
        "INSERT INTO gold_aa_internal.published_tours (tour_id, generated_content_id, tenant_id, aa_name, aa_summary, "
        "master_status) VALUES ($1, $2, $3, 'Tarnwick Valley Walk', 'Three quiet days', 'active')",
        uuid.UUID(tour_id), v1, MASTER)
    return tour_id


async def _save(conn, tour_id: str, summary: str, *, user=WRITER) -> dict:
    return await drafts.put_tour_draft(tour_id, _request(conn, user=user), drafts.DraftSave(
        fields={"aa_summary": summary}, reason="zz a calmer summary"))


async def _send(conn, tour_id: str, *, user=WRITER, checked: bool = True) -> dict:
    """Send the open wording draft; ``checked``: its Run checks passed first (AA-1407 PR 3: Send needs them)."""
    if checked:
        await conn.execute("UPDATE silver_aa_internal.generated_content SET revalidate_passed = true "
                           "WHERE tour_id = $1::uuid AND status = 'draft' AND origin = 'human'", tour_id)
    return await drafts.send_tour_draft(tour_id, _request(conn, user=user), x_admin_secret="s")


async def _fact_draft(conn, tour_id: str) -> int:
    return await conn.fetchval(
        "INSERT INTO silver_aa_internal.raw_tour_fact_draft (tour_id, fields, before, after, resolutions, author, "
        "reason, status) VALUES ($1::uuid, ARRAY['duration'], '{}'::jsonb, '{\"duration\": \"4 days\"}'::jsonb, "
        "'{}'::jsonb, $2, 'zz the walk is now four days', 'draft') RETURNING id", tour_id, W_ACTOR)


async def _send_facts(conn, tour_id: str, *, user=WRITER) -> dict:
    return await fact_drafts.send_fact_draft(tour_id, _request(conn, user=user), x_admin_secret="s")


async def _count(conn, actor=A_ACTOR, mine=False) -> int:
    return (await to_publish.summary(conn, actor=actor, mine=mine))["count"]


async def _ids(conn, actor=A_ACTOR, mine=False) -> set:
    return {r["tour_id"] for r in await to_publish.list_items(conn, actor=actor, mine=mine, limit=200)}


@pytest.mark.asyncio
async def test_only_a_current_mark_counts(conn):
    tour_id = await _tour(conn)
    before = await _count(conn)
    saved = await _save(conn, tour_id, "Three calm days in Tarnwick")
    assert saved["draft"]["sent_for_approval"] is None
    assert await _count(conn) == before, "an unsent draft does not wait for an approver"

    sent = await _send(conn, tour_id)
    assert sent["already_sent"] is False and sent["draft"]["sent_for_approval"]["current"] is True
    assert await _count(conn) == before + 1 and tour_id in await _ids(conn)
    audits = await conn.fetch("SELECT actor, details FROM acp_shared.audit_log WHERE action = "
                              "'tour_version.sent_for_approval' AND resource_id = $1", sent["draft"]["id"])
    assert len(audits) == 1 and audits[0]["actor"] == W_ACTOR
    details = audits[0]["details"] if isinstance(audits[0]["details"], dict) else json.loads(audits[0]["details"])
    assert details["tour_id"] == tour_id and len(details["text_sha"]) == 64

    again = await _send(conn, tour_id)
    assert again["already_sent"] is True
    assert await conn.fetchval("SELECT count(*) AS n FROM acp_shared.audit_log WHERE action = "
                               "'tour_version.sent_for_approval' AND resource_id = $1", sent["draft"]["id"]) == 1

    resaved = await _save(conn, tour_id, "Three calm days in Tarnwick, by the river")
    assert resaved["draft"]["sent_for_approval"]["current"] is False
    assert await _count(conn) == before, "a save after send takes it back"
    cleared = await conn.fetchval(
        "SELECT count(*) AS n FROM acp_shared.audit_log WHERE action = 'tour_version.draft_saved' AND resource_id = $1 "
        "AND details->>'sent_mark_cleared' = 'true'", sent["draft"]["id"])
    assert cleared == 1

    await _send(conn, tour_id)
    assert await _count(conn) == before + 1


@pytest.mark.asyncio
async def test_send_without_a_change_or_a_draft_is_refused(conn):
    tour_id = await _tour(conn)
    with pytest.raises(HTTPException) as e:
        await _send(conn, tour_id)
    assert e.value.status_code == 404
    await _save(conn, tour_id, "Three quiet days")   # the live text again: nothing to approve
    with pytest.raises(HTTPException) as e:
        await _send(conn, tour_id)
    assert e.value.status_code == 409 and e.value.detail["code"] == "no_changes"


@pytest.mark.asyncio
async def test_a_new_draft_does_not_inherit_the_mark(conn):
    tour_id = await _tour(conn)
    live = await conn.fetchval("SELECT generated_content_id FROM gold_aa_internal.published_tours "
                               "WHERE tour_id = $1::uuid", tour_id)
    await conn.execute("UPDATE silver_aa_internal.generated_content SET metadata = metadata || $2::jsonb "
                       "WHERE id = $1", live, json.dumps({to_publish.MARK_KEY: {"by": W_ACTOR}}))
    saved = await _save(conn, tour_id, "Three calm days in Tarnwick")
    meta = await conn.fetchval("SELECT metadata FROM silver_aa_internal.generated_content WHERE id = $1::uuid",
                               saved["draft"]["id"])
    meta = meta if isinstance(meta, dict) else json.loads(meta)
    assert to_publish.MARK_KEY not in meta


@pytest.mark.asyncio
async def test_a_workspace_facts_save_marks_the_wording_changed(conn):
    tour_id = await _tour(conn, manual=True)
    before = await _count(conn)
    await _save(conn, tour_id, "Three calm days in Tarnwick")
    await _send(conn, tour_id)
    assert await _count(conn) == before + 1
    item = next(r for r in await to_publish.list_items(conn, actor=A_ACTOR, mine=False, limit=200)
                if r["tour_id"] == tour_id)
    assert item["href"] == f"/admin/content-workspace/{tour_id}" and item["type"] == "Tour wording"
    await conn.execute(to_publish.CLEAR_TOUR_SQL, tour_id)
    assert await _count(conn) == before


@pytest.mark.asyncio
async def test_a_fact_draft_counts_once_sent_and_a_withdraw_takes_it_back(conn):
    tour_id = await _tour(conn)
    before = await _count(conn)
    draft_id = await _fact_draft(conn, tour_id)
    assert await _count(conn) == before, "AA-1407 PR 3: an unsent fact draft waits for its writer's Send"
    sent = await _send_facts(conn, tour_id)
    assert sent["already_sent"] is False and sent["sent_for_approval"]["current"] is True
    assert sent["sent_for_approval"]["by"] == W_ACTOR
    assert await _count(conn) == before + 1
    item = next(r for r in await to_publish.list_items(conn, actor=A_ACTOR, mine=False, limit=200)
                if r["tour_id"] == tour_id)
    assert item["kind"] == "facts" and item["type"] == "Tour facts"
    assert item["href"] == f"/admin/master-content?tour={tour_id}" and item["label"] == "Tarnwick Valley Walk"
    # the writer's own: in her list, not in her count
    assert tour_id in await _ids(conn, actor=W_ACTOR, mine=True)
    assert tour_id not in await _ids(conn, actor=W_ACTOR, mine=False)
    assert (await _send_facts(conn, tour_id))["already_sent"] is True
    # a change of the draft after the send (a workspace save rewrites ``after``) takes it back
    await conn.execute("UPDATE silver_aa_internal.raw_tour_fact_draft SET after = '{\"duration\": \"5 days\"}' "
                       "WHERE id = $1", draft_id)
    assert await _count(conn) == before
    view = (await fact_drafts.get_fact_draft(tour_id, _request(conn, user=APPROVER), x_admin_secret="s"))["draft"]
    assert view["sent_for_approval"]["current"] is False and view["send_problem"] is None
    await _send_facts(conn, tour_id)
    assert await _count(conn) == before + 1
    out = await fact_drafts.withdraw_fact_draft(tour_id, _request(conn), x_admin_secret="s")
    assert out["withdrawn"] is True and await _count(conn) == before
    rows = await conn.fetch("SELECT action, actor FROM acp_shared.audit_log WHERE resource_type = 'content_draft' "
                            "AND resource_id = $1 ORDER BY created_at, chain_seq", f"facts:{draft_id}")
    assert [r["action"] for r in rows] == ["content_draft.sent_for_approval"] * 2 + ["content_draft.send_withdrawn"]
    with pytest.raises(HTTPException) as e:
        await fact_drafts.withdraw_fact_draft(tour_id, _request(conn), x_admin_secret="s")
    assert e.value.status_code == 409 and e.value.detail["code"] == "not_sent"


@pytest.mark.asyncio
async def test_the_publish_of_a_sent_sheet_draft_records_that_it_is_the_sent_text(conn):
    """AA-1407 PR 3 review: the note is read before the publish ends the draft (a sheet draft never changes)."""
    tour_id = await _tour(conn)
    draft_id = await _fact_draft(conn, tour_id)
    await _send_facts(conn, tour_id)
    with patch.object(tour_detail, "_source_fanout_raw", AsyncMock()):
        # AA-1429: the approver holds content.publish (the built-in content role sends for approval)
        pub = await fact_drafts.publish_fact_draft(tour_id, _request(conn, role="content_lead", user=APPROVER),
                                                   x_admin_secret="s")
    assert pub["updated"] == ["duration"]
    row = await conn.fetchrow("SELECT actor, details FROM acp_shared.audit_log WHERE action = "
                              "'raw_tour.sheet_draft_published' AND resource_id = $1", tour_id)
    details = row["details"] if isinstance(row["details"], dict) else json.loads(row["details"])
    assert row["actor"] == A_ACTOR and details["fact_draft_id"] == draft_id
    assert details["sent_for_approval"]["sent_by"] == W_ACTOR
    assert details["sent_for_approval"]["matches_sent"] is True, "the sent, unchanged sheet draft was published"


@pytest.mark.asyncio
async def test_a_stale_fact_draft_is_not_sent(conn):
    tour_id = await _tour(conn)
    await conn.execute(
        "INSERT INTO silver_aa_internal.raw_tour_fact_draft (tour_id, fields, before, after, resolutions, author, "
        "reason, status) VALUES ($1::uuid, ARRAY['duration'], '{\"duration\": \"2 days\"}'::jsonb, "
        "'{\"duration\": \"4 days\"}'::jsonb, '{}'::jsonb, $2, 'zz the walk is now four days', 'draft')",
        tour_id, W_ACTOR)
    with pytest.raises(HTTPException) as e:
        await _send_facts(conn, tour_id)
    assert e.value.status_code == 409 and e.value.detail["code"] == "checks_not_passed"
    assert e.value.detail["problems"] == ["duration"]


@pytest.mark.asyncio
async def test_a_wording_draft_whose_checks_did_not_pass_is_not_sent(conn):
    tour_id = await _tour(conn)
    await _save(conn, tour_id, "Three calm days in Tarnwick")
    with pytest.raises(HTTPException) as e:
        await _send(conn, tour_id, checked=False)
    assert e.value.status_code == 409 and e.value.detail["code"] == "checks_not_passed"


@pytest.mark.asyncio
async def test_withdraw_of_a_wording_draft_removes_the_mark_with_an_audit_row(conn):
    tour_id = await _tour(conn)
    before = await _count(conn)
    await _save(conn, tour_id, "Three calm days in Tarnwick")
    sent = await _send(conn, tour_id)
    assert await _count(conn) == before + 1
    out = await drafts.withdraw_tour_draft(tour_id, _request(conn), x_admin_secret="s")
    assert out["withdrawn"] is True and out["draft"]["sent_for_approval"] is None
    assert await _count(conn) == before
    row = await conn.fetchrow("SELECT actor, details FROM acp_shared.audit_log WHERE action = "
                              "'tour_version.send_withdrawn' AND resource_id = $1", sent["draft"]["id"])
    details = row["details"] if isinstance(row["details"], dict) else json.loads(row["details"])
    assert row["actor"] == W_ACTOR and details["sent_by"] == W_ACTOR and details["was_current"] is True
    with pytest.raises(HTTPException) as e:
        await drafts.withdraw_tour_draft(tour_id, _request(conn), x_admin_secret="s")
    assert e.value.status_code == 409 and e.value.detail["code"] == "not_sent"


@pytest.mark.asyncio
async def test_an_elephant_hold_is_not_counted(conn):
    tour_id = await _tour(conn)
    await _save(conn, tour_id, "Three calm days in Tarnwick")
    await _send(conn, tour_id)
    assert tour_id in await _ids(conn)
    gc = await conn.fetchval("SELECT generated_content_id FROM gold_aa_internal.published_tours "
                             "WHERE tour_id = $1::uuid", tour_id)
    await conn.execute(
        "INSERT INTO silver_aa_internal.review_queue (tour_id, generated_content_id, tenant_id, failure_summary, "
        "score_overall, review_status) VALUES ($1::uuid, $2, $3, 'POLICY_ELEPHANT_RIDING', 4.0, 'pending')",
        tour_id, gc, MASTER)
    assert tour_id not in await _ids(conn)
    assert tour_id not in await _ids(conn, actor=W_ACTOR, mine=True)
    # pull only: the send wrote no notification for the tour
    assert await conn.fetchval("SELECT count(*) AS n FROM shared.notifications WHERE entity_id = $1", tour_id) == 0


async def _pending_review(conn, tour_id: str, version_num: int, summary: str = "POLICY_ELEPHANT_RIDING") -> None:
    gc = await conn.fetchval("SELECT id FROM silver_aa_internal.generated_content WHERE tour_id = $1::uuid "
                             "AND version_num = $2", tour_id, version_num)
    await conn.execute(
        "INSERT INTO silver_aa_internal.review_queue (tour_id, generated_content_id, tenant_id, failure_summary, "
        "score_overall, review_status) VALUES ($1::uuid, $2, $3, $4, 4.0, 'pending')", tour_id, gc, MASTER, summary)


@pytest.mark.asyncio
async def test_a_draft_from_the_live_version_counts_while_a_newer_version_waits_in_review(conn):
    tour_id = await _tour(conn)
    # a held S1 run: v2 waits in the Review Queue, the live version is still v1
    await conn.execute(
        "INSERT INTO silver_aa_internal.generated_content (tour_id, tenant_id, version_num, aa_name, aa_summary, "
        "status) VALUES ($1::uuid, $2, 2, 'Tarnwick Valley Walk', 'Three slow days', 'hitl')",
        tour_id, MASTER)
    await _pending_review(conn, tour_id, 2, "zz held run")
    saved = await _save(conn, tour_id, "Three calm days in Tarnwick")
    assert saved["draft"]["base_version_num"] == 1
    await _send(conn, tour_id)
    assert tour_id in await _ids(conn), "not in the Review Queue (its review is of v2), so it waits on Today"
    assert tour_id in await _ids(conn, actor=W_ACTOR, mine=True)


async def _policy_hold(conn, tour_id: str) -> None:
    """A pending elephant-riding policy row of the live version (the marker policy_review.row_is_policy_sql reads)."""
    gc = await conn.fetchval("SELECT generated_content_id FROM gold_aa_internal.published_tours "
                             "WHERE tour_id = $1::uuid", tour_id)
    await conn.execute(
        "INSERT INTO silver_aa_internal.review_queue (tour_id, generated_content_id, tenant_id, failure_summary, "
        "score_overall, review_status, escalate_detail) VALUES ($1::uuid, $2, $3, $4, 4.0, 'pending', $5::jsonb)",
        tour_id, gc, MASTER, policy_review.SUMMARY_PREFIX, policy_review.MARKER_JSON)


@pytest.mark.asyncio
async def test_a_fact_draft_of_a_policy_held_tour_is_not_counted(conn):
    """AA-1406 F1 (S313): the first cut counted it (test_a_fact_draft_counts_on_a_tour_with_a_pending_review)."""
    tour_id = await _tour(conn)
    await _fact_draft(conn, tour_id)
    await _send_facts(conn, tour_id)
    assert tour_id in await _ids(conn)
    await _policy_hold(conn, tour_id)
    assert tour_id not in await _ids(conn), "an elephant-riding hold is the business owner's first"
    assert tour_id in await _ids(conn, actor=W_ACTOR, mine=True), "the writer still sees what she sent"


@pytest.mark.asyncio
async def test_a_wording_draft_from_another_version_of_a_policy_held_tour_is_not_counted(conn):
    tour_id = await _tour(conn)
    await conn.execute(
        "INSERT INTO silver_aa_internal.generated_content (tour_id, tenant_id, version_num, aa_name, aa_summary, "
        "status) VALUES ($1::uuid, $2, 2, 'Tarnwick Valley Walk', 'Three slow days', 'hitl')", tour_id, MASTER)
    gc2 = await conn.fetchval("SELECT id FROM silver_aa_internal.generated_content WHERE tour_id = $1::uuid "
                              "AND version_num = 2", tour_id)
    await conn.execute(
        "INSERT INTO silver_aa_internal.review_queue (tour_id, generated_content_id, tenant_id, failure_summary, "
        "score_overall, review_status, escalate_detail) VALUES ($1::uuid, $2, $3, $4, 4.0, 'pending', $5::jsonb)",
        tour_id, gc2, MASTER, policy_review.SUMMARY_PREFIX, policy_review.MARKER_JSON)
    await _save(conn, tour_id, "Three calm days in Tarnwick")   # a draft from the live v1
    await _send(conn, tour_id)
    assert tour_id not in await _ids(conn)
    assert tour_id in await _ids(conn, actor=W_ACTOR, mine=True)


@pytest.mark.asyncio
async def test_a_fact_draft_counts_while_a_held_run_not_a_policy_row_waits(conn):
    tour_id = await _tour(conn)
    await _pending_review(conn, tour_id, 1, "zz held run")
    before = await _count(conn)
    await _fact_draft(conn, tour_id)
    await _send_facts(conn, tour_id)
    assert await _count(conn) == before + 1 and tour_id in await _ids(conn)


@pytest.mark.asyncio
@pytest.mark.parametrize("two_person", [False, True])
async def test_the_viewers_own_drafts_are_excluded(conn, two_person):
    tour_id = await _tour(conn)
    await _save(conn, tour_id, "Three calm days in Tarnwick")
    await _send(conn, tour_id)
    # whatever the two-person switch says, an own draft is not an approval (the counter never reads the switch)
    assert tour_id not in await _ids(conn, actor=W_ACTOR, mine=False)
    assert tour_id in await _ids(conn, actor=W_ACTOR, mine=True)
    assert tour_id in await _ids(conn, actor=A_ACTOR, mine=False)
    assert tour_id not in await _ids(conn, actor=A_ACTOR, mine=True)
    # a viewer without a verified sign-in (no actor) owns nothing and excludes nothing
    assert tour_id in await _ids(conn, actor=None, mine=False)
    assert await _count(conn, actor=None, mine=True) == 0


@pytest.mark.asyncio
async def test_the_list_route_equals_the_tile_count(conn):
    from api.routers import admin_my_work
    tour_id = await _tour(conn)
    await _save(conn, tour_id, "Three calm days in Tarnwick")
    await _send(conn, tour_id)
    req = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(pool=_OneConnPool(conn))), headers={},
                          state=SimpleNamespace())
    for mine in (False, True):
        out = await admin_my_work.content_to_publish(req, principal=None, mine=mine, limit=200)
        assert out.count == len(out.items) == await _count(conn, actor=None, mine=mine)
    # a tour row keeps its tour (S313: tour_id is optional only for the supply copy and AA content rows, AA-1407 PR 3)
    out = await admin_my_work.content_to_publish(req, principal=None, mine=False, limit=200)
    row = next(i for i in out.items if i.kind == "wording" and i.tour_id == tour_id)
    assert row.href == f"/admin/master-content?tour={tour_id}" and row.label == "Tarnwick Valley Walk"
    viewer = admin_my_work.Viewer(role="admin", perms=frozenset(), actor=A_ACTOR)
    assert (await admin_my_work._content_to_publish(conn, viewer))["count"] == await _count(conn)
