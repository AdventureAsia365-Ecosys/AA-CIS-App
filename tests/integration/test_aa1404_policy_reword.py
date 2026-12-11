"""AA-1404 (S311, tech lead scope change) — the elephant-riding policy rows are rewording work for the content writer,
on real Postgres (conftest replays every migration).

The daily Review Queue pass gives the pending policy rows to the holder of the Content + B2B desk preset's CIS role
(``cis.content.review.policy_assignee``, default content_writer): the rows it gave the business owner before move once,
one audit row each (actor ``system:auto_assign``, reason ``policy_reword``, the previous reviewer), an assignment a
person made stays, and the reminder digest never counts a policy row; with nobody holding the role the pass takes its
own rows back and only counts them. A draft save without riding turns the marker into the reworded item (audited) and
hands the row to the default reviewer; a save that still offers riding keeps it. A plain Approve of a reworded row is
refused (it would put the unreworded version back on sale); Publish to Master puts the edited copy on sale with the
policy's approval recorded. Discarding the copy, or a save that offers riding again, makes the row a policy row again
and gives it back to the writer. Today: the writer's "Tours to reword" line counts their
rows, the business owner's "assigned to you" tile has no policy row. "Assign unassigned" in the ``all`` view skips the
policy rows; a staff role without ``content.publish`` still gets 403 ``approval_required``. Each test runs in one
transaction that is rolled back. Invented names and places only.
"""
import json
import os
import sys
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import asyncpg
import pytest
import pytest_asyncio
from fastapi import HTTPException

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402

from api.routers import admin_my_work, admin_pipeline  # noqa: E402
from api.routers.admin_pipeline import drafts, review_assign  # noqa: E402
from api.routers.admin_pipeline import review_days as review_days_router  # noqa: E402
from services import tour_lifecycle as tl  # noqa: E402
from services.tour_lifecycle import policy as tl_policy  # noqa: E402
from services.quality import policy_review, policy_reword  # noqa: E402
from services.quality import review_assignment as ra  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
MASTER = "00000000-0000-0000-0000-000000000001"
BATCH_ID = "00000000-0000-0000-0000-000000000002"
RIDE_SOURCE = "Day 1: Arrive in Quillmere. Day 2: Ride an elephant through the Brannoch forest, then lunch."
RIDE_PAGE = '["Morning elephant ride along the Brannoch river"]'
CALM_PAGE = ["Watch the elephants bathe in the Brannoch river"]
ITIN = ("Day 1 — Arrive in Quillmere\nMeet your guide at the Larkfold inn and walk the old lanes.\n\n"
        "Day 2 — The Brannoch forest\nA quiet walk through the Brannoch forest to the river.\n\n"
        "Day 3 — Depart\nTransfer to the Quillmere station for your onward train.")
META = ("Walk the Quillmere ridge over three easy days, from the old Larkfold lanes to the quiet Brannoch forest and "
        "the river where the elephants bathe.")
NOW = datetime.now(timezone.utc)


class _OneConnPool:
    def __init__(self, conn):
        self.conn = conn

    @asynccontextmanager
    async def acquire(self, timeout=None):
        yield self.conn

    def __getattr__(self, name):
        return getattr(self.conn, name)


@pytest_asyncio.fixture
async def conn():
    c = await asyncpg.connect(DSN)
    tr = c.transaction()
    await tr.start()
    try:
        # every replayed pending row and staff row out of the way, so the counts below are the fixture's own
        await c.execute("UPDATE silver_aa_internal.review_queue SET review_status = 'dismissed' "
                        "WHERE review_status = 'pending'")
        await c.execute("UPDATE shared.admin_users SET is_active = false, is_business_owner = false")
        yield c
    finally:
        await tr.rollback()
        await c.close()


def _req(conn):
    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(pool=_OneConnPool(conn))), headers={})


async def _staff(conn, name: str, role: str = "content", *, business_owner=False,
                 custom_role: str | None = None) -> str:
    return str(await conn.fetchval(
        "INSERT INTO shared.admin_users (username, role, is_active, display_name, is_owner, is_business_owner, "
        "custom_role) VALUES ($1, $2::shared.admin_role, true, $3, false, $4, $5) RETURNING id",
        f"zz1404-{uuid.uuid4().hex[:8]}", role, name, business_owner, custom_role))


async def _writer(conn) -> str:
    return await _staff(conn, "Maren Tolles", "content", custom_role="custom_content_writer")


async def _policy_row(conn) -> tuple[str, str]:
    """A held elephant-riding tour (the lifecycle's own hold): (tour id, its pending policy review id)."""
    tour = str(uuid.uuid4())
    await conn.execute(
        "INSERT INTO silver_aa_internal.raw_tours (tour_id, tenant_id, batch_id, src_name, country, duration, "
        "src_itineraries) VALUES ($1, $2, $3, 'Quillmere Ridge 3D', 'Thailand', '3 days', $4)",
        uuid.UUID(tour), MASTER, BATCH_ID, RIDE_SOURCE)
    v1 = await conn.fetchval(
        "INSERT INTO silver_aa_internal.generated_content (tour_id, tenant_id, version_num, aa_name, aa_summary, "
        "aa_highlights, status) VALUES ($1, $2, 1, 'Quillmere Ridge', 'Three days in the hills', $3::jsonb, "
        "'approved'::content_status_enum) RETURNING id", uuid.UUID(tour), MASTER, RIDE_PAGE)
    await conn.execute(
        "INSERT INTO gold_aa_internal.published_tours (tour_id, generated_content_id, tenant_id, aa_name, "
        "aa_summary, aa_highlights, master_status) VALUES ($1, $2, $3, 'Quillmere Ridge', 'Three days', "
        "$4::jsonb, 'active')", uuid.UUID(tour), v1, MASTER, RIDE_PAGE)
    await tl.policy_hold(conn, tour, actor="test")
    rid = await conn.fetchval("SELECT id::text FROM silver_aa_internal.review_queue WHERE tour_id = $1::uuid "
                              "AND review_status = 'pending'", tour)
    return tour, rid


async def _plain_row(conn) -> str:
    tour = uuid.uuid4()
    await conn.execute(
        "INSERT INTO silver_aa_internal.raw_tours (tour_id, tenant_id, batch_id, src_name, country, duration, "
        "src_itineraries) VALUES ($1, $2, $3, 'Brannoch Valley 2D', 'Thailand', '2 days', 'Day 1: Arrive in "
        "Brannoch. Day 2: Walk the Quillmere ridge trail.')", tour, MASTER, BATCH_ID)
    gc = await conn.fetchval(
        "INSERT INTO silver_aa_internal.generated_content (tour_id, tenant_id, version_num, aa_name, aa_summary, "
        "aa_highlights, status) VALUES ($1, $2, 1, 'Brannoch Valley', 'Two days in the valley', '[]'::jsonb, "
        "'hitl'::content_status_enum) RETURNING id", tour, MASTER)
    return str(await conn.fetchval(
        "INSERT INTO silver_aa_internal.review_queue (tour_id, generated_content_id, tenant_id, failure_summary, "
        "score_overall, review_status) VALUES ($1, $2, $3, 'LOW_SCORE', 4.0, 'pending') RETURNING id",
        tour, gc, MASTER))


async def _assign(conn, rid: str, who: str, by: str) -> None:
    await conn.execute("UPDATE silver_aa_internal.review_queue SET assigned_to = $2::uuid, assigned_by = $3, "
                       "assigned_at = now(), due_at = now() - interval '1 day' WHERE id = $1::uuid", rid, who, by)


async def _assignment(conn, rid: str):
    return await conn.fetchrow("SELECT assigned_to::text AS t, assigned_by AS b, due_at FROM "
                               "silver_aa_internal.review_queue WHERE id = $1::uuid", rid)


async def _audits(conn, action: str, rid: str) -> list[dict]:
    rows = await conn.fetch("SELECT actor, details FROM acp_shared.audit_log WHERE action = $1 AND resource_id = $2 "
                            "ORDER BY created_at", action, rid)  # order-ok: callers assert one row or filter by reason
    return [{"actor": r["actor"], **json.loads(r["details"])} for r in rows]


async def _marked(conn, rid: str) -> bool:
    return await conn.fetchval(f"SELECT {policy_review.row_is_policy_sql('rq')} FROM silver_aa_internal.review_queue "
                               "rq WHERE rq.id = $1::uuid", rid)


@pytest.fixture
def no_secret(monkeypatch):
    monkeypatch.setattr(admin_pipeline, "verify_admin_secret", lambda _s: None)
    return monkeypatch


@pytest.fixture(autouse=True)
def writer_setting(monkeypatch):
    monkeypatch.setattr(policy_reword, "assignee_choice", lambda: "content_writer")
    monkeypatch.setattr(ra, "auto_assign", lambda: True)
    monkeypatch.setattr(ra, "reminders_enabled", lambda: True)
    monkeypatch.setattr(ra, "due_days", lambda: 3)
    return monkeypatch


@pytest.mark.asyncio
async def test_the_pass_moves_the_owner_rows_to_the_writer_once_and_keeps_a_persons(conn):
    owner = await _staff(conn, "Ilse Varrow", "admin", business_owner=True)
    writer = await _writer(conn)
    _t1, by_pass = await _policy_row(conn)
    _t2, by_hand = await _policy_row(conn)
    _t3, fresh = await _policy_row(conn)
    plain = await _plain_row(conn)
    await _assign(conn, by_pass, owner, ra.AUTO_ACTOR)          # the old pass put it on her list, late
    await _assign(conn, by_hand, owner, f"admin:{owner}")       # she took this one herself

    out = await ra.daily_pass(_OneConnPool(conn), now=NOW)
    assert (out["policy_assignee"], out["policy_moved"], out["policy_assigned"]) == (writer, 1, 1)
    moved = await _assignment(conn, by_pass)
    assert (moved["t"], moved["b"]) == (writer, ra.AUTO_ACTOR) and moved["due_at"] > NOW   # a fresh due date
    assert (await _assignment(conn, fresh))["t"] == writer
    kept = await _assignment(conn, by_hand)
    assert (kept["t"], kept["b"]) == (owner, f"admin:{owner}")
    assert out["assigned"] == 1 and (await _assignment(conn, plain))["t"] == owner      # the default reviewer
    audit = await _audits(conn, "review.assigned", by_pass)
    assert len(audit) == 1 and audit[0]["actor"] == "system:auto_assign"
    assert (audit[0]["reason"], audit[0]["assignee_id"], audit[0]["from"]["assignee_id"]) == (
        "policy_reword", writer, owner)
    # the digest counts the plain row only: no policy row is ever reminded, the owner's or the writer's
    bell = await conn.fetchrow("SELECT payload FROM shared.notifications "
                               "WHERE event_type = 'review.assignment.reminder' AND entity_id = $1", owner)
    assert (json.loads(bell["payload"])["open"], json.loads(bell["payload"])["late"]) == (1, 0)
    assert await conn.fetchval("SELECT count(*) FROM shared.notifications WHERE event_type = "
                               "'review.assignment.reminder' AND entity_id = $1", writer) == 0
    # once: a second pass moves nothing and writes no second audit row
    again = await ra.daily_pass(_OneConnPool(conn), now=NOW)
    assert (again["policy_moved"], again["policy_assigned"], again["assigned"]) == (0, 0, 0)
    assert len(await _audits(conn, "review.assigned", by_pass)) == 1


@pytest.mark.asyncio
async def test_today_shows_the_writer_the_reword_line_and_the_owner_no_policy_row(conn):
    owner = await _staff(conn, "Ilse Varrow", "admin", business_owner=True)
    writer = await _writer(conn)
    _t1, by_pass = await _policy_row(conn)
    _t2, by_hand = await _policy_row(conn)
    await _assign(conn, by_pass, owner, ra.AUTO_ACTOR)
    await _assign(conn, by_hand, owner, f"admin:{owner}")       # late, on her list by her own choice
    await ra.daily_pass(_OneConnPool(conn), now=NOW)
    w = admin_my_work.Viewer(role="content", perms=frozenset({"review.act"}), staff_id=writer)
    o = admin_my_work.Viewer(role="admin", perms=frozenset({"review.act"}), staff_id=owner, is_business_owner=True)
    line = await admin_my_work.policy_reword(conn, w)
    assert (line["count"], line["late"], line["href"]) == (1, 0, admin_my_work.POLICY_REWORD_HREF)
    tile = await admin_my_work._review_assigned(conn, o)
    assert (tile["count"], tile["late"]) == (0, 0)        # no late count for a policy row, even her own
    assert (await admin_my_work._review_assigned(conn, w))["count"] == 0     # counted once, on the reword line


@pytest.mark.asyncio
async def test_with_nobody_holding_the_preset_the_pass_takes_its_rows_back_and_counts_them(conn):
    owner = await _staff(conn, "Ilse Varrow", "admin", business_owner=True)
    _t1, by_pass = await _policy_row(conn)
    _t2, fresh = await _policy_row(conn)
    await _assign(conn, by_pass, owner, ra.AUTO_ACTOR)
    out = await ra.daily_pass(_OneConnPool(conn), now=NOW)
    assert (out["policy_assignee"], out["policy_released"], out["policy_unassigned"]) == (None, 1, 2)
    assert (await _assignment(conn, by_pass))["t"] is None and (await _assignment(conn, fresh))["t"] is None
    audit = await _audits(conn, "review.unassigned", by_pass)
    assert len(audit) == 1 and (audit[0]["actor"], audit[0]["reason"]) == ("system:auto_assign", "policy_reword")


@pytest.mark.asyncio
async def test_the_routing_of_new_rows_waits_for_auto_assign_but_the_move_does_not(conn, writer_setting):
    owner = await _staff(conn, "Ilse Varrow", "admin", business_owner=True)
    writer = await _writer(conn)
    _t1, by_pass = await _policy_row(conn)
    _t2, fresh = await _policy_row(conn)
    await _assign(conn, by_pass, owner, ra.AUTO_ACTOR)
    writer_setting.setattr(ra, "auto_assign", lambda: False)
    writer_setting.setattr(ra, "reminders_enabled", lambda: False)
    out = await ra.daily_pass(_OneConnPool(conn), now=NOW)
    assert (out["policy_moved"], out["policy_assigned"]) == (1, 0)
    assert (await _assignment(conn, by_pass))["t"] == writer and (await _assignment(conn, fresh))["t"] is None


async def _reword(conn, tour: str, highlights=CALM_PAGE) -> None:
    await drafts.put_tour_draft(tour, _draft_req(conn), drafts.DraftSave(
        fields={"aa_summary": "Three days in the hills", "aa_highlights": highlights},
        reason="reword the elephant ride", base_version_num=1), x_admin_secret="x")


async def _detail(conn, rid: str) -> str:
    return await conn.fetchval("SELECT escalate_detail::text FROM silver_aa_internal.review_queue WHERE id = $1::uuid",
                               rid)


def _draft_req(conn):
    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(pool=_OneConnPool(conn))), headers={},
                           state=SimpleNamespace())


@pytest.fixture
def draft_route(monkeypatch):
    monkeypatch.setattr(drafts, "verify_admin_secret", lambda _s: None)
    monkeypatch.setattr(drafts, "_record_field_edit_signals", AsyncMock())
    monkeypatch.setattr(drafts._fc_store, "record_s1_exit", AsyncMock())
    return monkeypatch


@pytest.mark.asyncio
async def test_a_reworded_draft_clears_the_marker_and_goes_to_the_default_reviewer(conn, draft_route):
    owner = await _staff(conn, "Ilse Varrow", "admin", business_owner=True)
    writer = await _writer(conn)
    tour, rid = await _policy_row(conn)
    await ra.daily_pass(_OneConnPool(conn), now=NOW)
    assert (await _assignment(conn, rid))["t"] == writer
    draft_route.setattr(drafts, "request_actor", lambda _r: f"admin:{writer}")

    # a save that still offers riding keeps the marker
    await drafts.put_tour_draft(tour, _draft_req(conn), drafts.DraftSave(
        fields={"aa_summary": "Three days in the hills, with an elephant ride"}, reason="first pass",
        base_version_num=1), x_admin_secret="x")
    assert await _marked(conn, rid) and await _audits(conn, policy_reword.REWORDED_ACTION, rid) == []

    # the reworded text: no riding left on the page (the raw source still says it; that does not keep the marker)
    await _reword(conn, tour)
    assert not await _marked(conn, rid)
    item = policy_reword.reworded_item(await _detail(conn, rid))
    assert item["draft_version_num"] == 2 and policy_review.is_policy_detail(item["was"]["policy_items"])
    row = await conn.fetchrow("SELECT review_status::text AS s, failure_summary FROM silver_aa_internal.review_queue "
                              "WHERE id = $1::uuid", rid)
    assert row["s"] == "pending" and not (row["failure_summary"] or "").startswith(policy_review.SUMMARY_PREFIX)
    audit = await _audits(conn, policy_reword.REWORDED_ACTION, rid)
    assert len(audit) == 1 and audit[0]["actor"] == f"admin:{writer}" and audit[0]["reason"] == "policy_reword"
    assert policy_review.is_policy_detail(audit[0]["before"]["escalate_detail"])      # the undo: what it was
    # handed on like any row: the default reviewer, a fresh due date, one audit row
    moved = await _assignment(conn, rid)
    assert (moved["t"], moved["b"]) == (owner, ra.AUTO_ACTOR)
    hand = [a for a in await _audits(conn, "review.assigned", rid) if a["reason"] == policy_reword.REWORDED_REASON]
    assert len(hand) == 1 and hand[0]["from"]["assignee_id"] == writer and hand[0]["assignee_id"] == owner
    # no auto-publish: the held Master is untouched
    m = await conn.fetchrow("SELECT master_status::text AS s, master_status_reason AS r "
                            "FROM gold_aa_internal.published_tours WHERE tour_id = $1::uuid", tour)
    assert (m["s"], m["r"]) == ("inactive", "policy_hold")


@pytest.mark.asyncio
async def test_assign_unassigned_in_the_all_view_skips_policy_reviews_and_the_policy_view_undoes(conn, no_secret):
    owner = await _staff(conn, "Ilse Varrow", "admin", business_owner=True)
    _t, policy_rid = await _policy_row(conn)
    plain = await _plain_row(conn)
    no_secret.setattr(admin_pipeline, "staff_id_of", lambda _r: owner)
    out = await review_assign.admin_review_assign(review_assign.AssignBody(all_unassigned=True, policy="all"),
                                                  _req(conn), x_admin_secret="x")
    assert out["review_ids"] == [plain] and out["remaining"] == 0
    assert (await _assignment(conn, policy_rid))["t"] is None
    # the undo: from the policy view (or by its id) a person assigns it, with one review.assigned audit row
    out = await review_assign.admin_review_assign(
        review_assign.AssignBody(all_unassigned=True, policy="elephant_riding"), _req(conn), x_admin_secret="x")
    assert out["review_ids"] == [policy_rid]
    row = await _assignment(conn, policy_rid)
    assert (row["t"], row["b"]) == (owner, f"admin:{owner}")
    assert await conn.fetchval("SELECT count(*) FROM acp_shared.audit_log WHERE action = 'review.assigned' "
                               "AND details->'review_ids' ? $1", policy_rid) == 1


@pytest.mark.asyncio
async def test_a_staff_role_without_content_publish_still_cannot_approve_a_policy_review(conn, monkeypatch):
    from api.core.staff_authz import StaffPrincipal
    from api.routers.admin_pipeline import _publish, review
    from api.services import content_publish_gate as gate

    tour, rid = await _policy_row(conn)
    writer = StaffPrincipal(kind="staff", role="custom_content_writer", auth="cognito",
                            perms=frozenset({"content.read", "content.write", "review.act"}))
    monkeypatch.setattr(review, "verify_admin_secret", lambda _s: None)
    monkeypatch.setattr(gate, "switch_on", AsyncMock(return_value=False))
    monkeypatch.setattr(_publish, "request_actor", lambda _r: "admin:zz-1404")
    monkeypatch.setattr(_publish, "_principal", lambda _r: writer)
    req = SimpleNamespace(headers={"x-admin-role": "content"}, state=SimpleNamespace(),
                          app=SimpleNamespace(state=SimpleNamespace(pool=_OneConnPool(conn))))
    with pytest.raises(HTTPException) as e:
        await review.admin_approve_review(rid, req, body=None, x_admin_secret="x")
    assert e.value.status_code == 403 and e.value.detail["code"] == gate.APPROVAL_REQUIRED
    m = await conn.fetchrow("SELECT master_status::text AS s, master_status_reason AS r "
                            "FROM gold_aa_internal.published_tours WHERE tour_id = $1::uuid", tour)
    assert (m["s"], m["r"]) == ("inactive", "policy_hold")
    assert await conn.fetchval("SELECT review_status::text FROM silver_aa_internal.review_queue WHERE id = $1::uuid",
                               rid) == "pending"


def _approve_as_owner(monkeypatch, conn, owner: str):
    """The business owner's plain Approve (content.publish; the two-person switch off)."""
    from api.core.staff_authz import StaffPrincipal
    from api.routers.admin_pipeline import _publish, review
    from api.services import content_publish_gate as gate

    principal = StaffPrincipal(kind="staff", role="admin", auth="cognito",
                               perms=frozenset({"content.read", "content.write", "review.act", "content.publish"}))
    monkeypatch.setattr(review, "verify_admin_secret", lambda _s: None)
    monkeypatch.setattr(gate, "switch_on", AsyncMock(return_value=False))
    monkeypatch.setattr(_publish, "request_actor", lambda _r: f"admin:{owner}")
    monkeypatch.setattr(_publish, "_principal", lambda _r: principal)
    req = SimpleNamespace(headers={"x-admin-role": "admin"}, state=SimpleNamespace(),
                          app=SimpleNamespace(state=SimpleNamespace(pool=_OneConnPool(conn))))
    return lambda rid: review.admin_approve_review(rid, req, body=None, x_admin_secret="x")


@pytest.mark.asyncio
async def test_a_plain_approve_of_a_reworded_row_is_refused_and_publish_puts_the_edited_copy_on_sale(
        conn, draft_route):
    from api.routers.admin_pipeline import review as review_router
    from services.quality import human_attest
    from services.quality.human_attest_settings import CONFIRMABLE, HUMAN_ATTEST_PUBLISH

    owner = await _staff(conn, "Ilse Varrow", "admin", business_owner=True)
    writer = await _writer(conn)
    tour, rid = await _policy_row(conn)
    await conn.execute(   # a complete page, so Publish to Master meets only its structural checks
        "UPDATE silver_aa_internal.generated_content SET aa_itineraries = $2, aa_subtitle = 'Three days of hills', "
        "seo_title = 'Quillmere Ridge: three days', seo_meta = $3 WHERE tour_id = $1::uuid", tour, ITIN, META)
    draft_route.setattr(drafts, "request_actor", lambda _r: f"admin:{writer}")
    await _reword(conn, tour)

    approve = _approve_as_owner(draft_route, conn, owner)
    with pytest.raises(HTTPException) as e:
        await approve(rid)
    assert e.value.status_code == 409 and e.value.detail["code"] == policy_reword.REWORDED_COPY_WAITING
    assert e.value.headers["X-Error-Code"] == policy_reword.REWORDED_COPY_WAITING
    assert e.value.detail["draft_version_num"] == 2
    assert await conn.fetchval("SELECT review_status::text FROM silver_aa_internal.review_queue WHERE id = $1::uuid",
                               rid) == "pending"
    m = await conn.fetchrow("SELECT master_status::text AS s, generated_content_id::text AS v "
                            "FROM gold_aa_internal.published_tours WHERE tour_id = $1::uuid", tour)
    assert m["s"] == "inactive"                         # nothing went back on sale
    # the list says so and its Approve is off
    draft_route.setattr(review_router, "verify_admin_secret", lambda _s: None)
    draft_route.setattr(review_router, "staff_id_of", lambda _r: owner)
    page = await review_router.admin_review_queue(_draft_req(conn), x_admin_secret="x", page=1, page_size=50,
                                                  status="pending", country=None, score="all", tour_id=tour,
                                                  policy=None, assignee=None, due=None, closed=None)
    row = next(d for d in page["data"] if d["id"] == rid)
    assert row["reworded_copy"]["draft_version_num"] == 2 and row["policy_review"] is None

    # Publish to Master publishes the edited copy, and records the person's approval of the policy for it
    draft_route.setattr(review_days_router, "verify_admin_secret", lambda _s: None)
    draft_route.setattr(drafts, "request_actor", lambda _r: f"admin:{owner}")
    draft_route.setattr(human_attest, "_default",
                        lambda key: True if key == HUMAN_ATTEST_PUBLISH else list(CONFIRMABLE))
    req = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(pool=_OneConnPool(conn))), scope={},
                          headers={"x-admin-role": "admin", "x-admin-user-id": owner}, state=SimpleNamespace(),
                          json=AsyncMock(return_value={}))
    view = await review_days_router.admin_review_findings(rid, req, x_admin_secret="x")
    assert view["text_from"] == "draft"
    confirm = sorted({f["code"] for f in view["findings"] if f["severity"] == "confirm"})
    exported = []

    async def _export(version_id, **kw):
        exported.append(version_id)
        return {"catalog_id": "pt-zz", "atomize_job_id": "job-zz"}
    with patch("services.export.handler.process_export", _export):
        out = await review_days_router.admin_review_publish(
            rid, req, drafts.AttestBody(text_sha=view["text_sha"], confirm=confirm), x_admin_secret="x")
    assert out["published"] and exported == [out["version_id"]] and out["version_num"] == 2
    assert await conn.fetchval("SELECT review_status::text FROM silver_aa_internal.review_queue WHERE id = $1::uuid",
                               rid) == "superseded"
    # the source still offers riding: the approved row of the published copy is the policy's human review, which is
    # what lets process_export lift the hold
    assert await tl_policy.policy_approved(conn, out["version_id"])


@pytest.mark.asyncio
async def test_discarding_the_reworded_copy_makes_it_a_policy_row_again_back_with_the_writer(conn, draft_route):
    owner = await _staff(conn, "Ilse Varrow", "admin", business_owner=True)
    writer = await _writer(conn)
    tour, rid = await _policy_row(conn)
    await ra.daily_pass(_OneConnPool(conn), now=NOW)
    draft_route.setattr(drafts, "request_actor", lambda _r: f"admin:{writer}")
    before = await _detail(conn, rid)
    summary = await conn.fetchval("SELECT failure_summary FROM silver_aa_internal.review_queue WHERE id = $1::uuid",
                                  rid)
    await _reword(conn, tour)
    assert (await _assignment(conn, rid))["t"] == owner and await policy_reword.approve_refusal(conn, rid)

    await drafts.discard_tour_draft(tour, _draft_req(conn), x_admin_secret="x")
    assert await _marked(conn, rid) and json.loads(await _detail(conn, rid)) == json.loads(before)
    assert await conn.fetchval("SELECT failure_summary FROM silver_aa_internal.review_queue WHERE id = $1::uuid",
                               rid) == summary
    undone = await _audits(conn, policy_reword.UNDONE_ACTION, rid)
    assert len(undone) == 1 and (undone[0]["cause"], undone[0]["actor"]) == ("draft_discarded", f"admin:{writer}")
    back = await _assignment(conn, rid)
    assert (back["t"], back["b"]) == (writer, ra.AUTO_ACTOR)
    # no refusal any more: the approve of the held Master's version is the policy's human review again
    assert await policy_reword.approve_refusal(conn, rid) is None
    assert await tl_policy.held_master_version(conn, rid)


@pytest.mark.asyncio
async def test_a_later_save_that_offers_riding_again_makes_it_a_policy_row_again(conn, draft_route):
    writer = await _writer(conn)
    tour, rid = await _policy_row(conn)
    draft_route.setattr(drafts, "request_actor", lambda _r: f"admin:{writer}")
    await _reword(conn, tour)
    assert not await _marked(conn, rid)
    await _reword(conn, tour, highlights=["Watch the elephants bathe"])          # still reworded: nothing changes
    assert not await _marked(conn, rid) and await _audits(conn, policy_reword.UNDONE_ACTION, rid) == []
    await _reword(conn, tour, highlights=["Ride an elephant along the river"])
    assert await _marked(conn, rid) and await policy_reword.approve_refusal(conn, rid) is None
    undone = await _audits(conn, policy_reword.UNDONE_ACTION, rid)
    assert len(undone) == 1 and undone[0]["cause"] == "draft_saved_with_riding"
