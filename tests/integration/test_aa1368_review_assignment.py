"""AA-1368 — CIS 533 and the Review Queue assignment on real Postgres (conftest replays every migration).

The migration itself (columns, CHECK, index, settings, re-run) is tests/integration/test_aa1368_migration_533.py. The
flow: the reviewer picker lists only active staff who may review (no viewer, no Dev E2E mailbox), the business owner
first; assign (one and bulk "all unassigned") writes
the row and one audit row, skips closed rows; the list route's assignee / due filters and the assignment view; the
daily pass assigns the unassigned pending rows to the default reviewer and writes one bell row per reviewer and day
(a second pass the same day writes none) and shows only to its reviewer; "all unassigned" covers only the page view;
assign skips another tenant's row; the reject route appends the fix note in its own claim and writes one
review.decided audit row (the JWT route too); the My work tile counts the caller's rows, and its late / due today
equal the page's due filters (the cross-app count, registry due 'dated'). Each test runs in one
transaction that is rolled back. Invented names only.
"""
import json
import os
import sys
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402

from api.routers import admin_my_work, admin_pipeline  # noqa: E402
from api.routers.admin_pipeline import review_assign  # noqa: E402
from api.services import open_items  # noqa: E402
from services.quality import review_assignment as ra  # noqa: E402
from shared import settings  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
MASTER = "00000000-0000-0000-0000-000000000001"
BATCH_ID = "00000000-0000-0000-0000-000000000002"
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


async def _staff(conn, name: str, role: str = "content", *, owner=False, business_owner=False, email=None) -> str:
    return str(await conn.fetchval(
        "INSERT INTO shared.admin_users (username, role, is_active, display_name, email, is_owner, is_business_owner) "
        "VALUES ($1, $2::shared.admin_role, true, $3, $4, $5, $6) RETURNING id",
        f"zz1368-{uuid.uuid4().hex[:8]}", role, name, email, owner, business_owner))


async def _review_row(conn, status: str = "pending", country: str = "Thailand") -> str:
    tour = uuid.uuid4()
    await conn.execute(
        "INSERT INTO silver_aa_internal.raw_tours (tour_id, tenant_id, batch_id, src_name, country, duration, "
        "src_itineraries) VALUES ($1, $2, $3, 'Quillmere Ridge 3D', $4, '3 days', 'Day 1: Arrive in "
        "Quillmere. Day 2: Walk the Brannoch forest trail.')", tour, MASTER, BATCH_ID, country)
    gc = await conn.fetchval(
        "INSERT INTO silver_aa_internal.generated_content (tour_id, tenant_id, version_num, aa_name, aa_summary, "
        "aa_highlights, status) VALUES ($1, $2, 1, 'Quillmere Ridge', 'Three days in the hills', '[]'::jsonb, "
        "'hitl'::content_status_enum) RETURNING id", tour, MASTER)
    return str(await conn.fetchval(
        "INSERT INTO silver_aa_internal.review_queue (tour_id, generated_content_id, tenant_id, failure_summary, "
        "score_overall, review_status) VALUES ($1, $2, $3, 'LOW_SCORE', 4.0, $4) RETURNING id",
        tour, gc, MASTER, status))


@pytest.fixture
def no_secret(monkeypatch):
    monkeypatch.setattr(admin_pipeline, "verify_admin_secret", lambda _s: None)
    return monkeypatch


# ── the flow ───────────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_the_picker_lists_reviewers_the_business_owner_first(conn):
    owner = await _staff(conn, "Ilse Varrow", "admin", business_owner=True)
    writer = await _staff(conn, "Bram Quell", "content")
    viewer = await _staff(conn, "Odo Fenn", "viewer")
    e2e = await _staff(conn, "E2E", "content", email="e2e@e2e-mail.lumiguides.it.com")
    people = await ra.reviewers(conn)
    ids = [p["id"] for p in people]
    assert ids == [owner, writer] and viewer not in ids and e2e not in ids
    assert people[0]["is_default"] and people[0]["name"] == "Ilse Varrow"


@pytest.mark.asyncio
async def test_assign_one_and_all_unassigned_with_an_audit_row(conn, no_secret):
    await _staff(conn, "Ilse Varrow", "admin", business_owner=True)
    writer = await _staff(conn, "Bram Quell", "content")
    a, b, closed = await _review_row(conn), await _review_row(conn), await _review_row(conn, "approved")
    no_secret.setattr(admin_pipeline, "staff_id_of", lambda _r: writer)
    req = _req(conn)
    out = await review_assign.admin_review_assign(
        review_assign.AssignBody(review_ids=[a, closed], assignee_id=writer), req, x_admin_secret="x")
    assert out["assigned"] == 1 and out["skipped"] == 1 and out["assignee"]["id"] == writer
    row = await conn.fetchrow("SELECT assigned_to::text AS t, assigned_by, due_at FROM silver_aa_internal.review_queue "
                              "WHERE id = $1::uuid", a)
    assert row["t"] == writer and row["assigned_by"] == f"admin:{writer}"
    assert row["due_at"] == ra.default_due_at(ra.utc_now())
    # picked by key: the assign row that names this test's review id (a uuid id has no order)
    audit = await conn.fetchrow("SELECT actor, details FROM acp_shared.audit_log WHERE action = 'review.assigned' "
                                "AND details->'review_ids' ? $1", a)
    assert audit["actor"] == f"admin:{writer}" and json.loads(audit["details"])["review_ids"] == [a]
    # all unassigned, default reviewer: b only (a is assigned, closed is not pending)
    out = await review_assign.admin_review_assign(review_assign.AssignBody(all_unassigned=True), req,
                                                  x_admin_secret="x")
    assert out["review_ids"] == [b] and out["assignee"]["name"] == "Ilse Varrow" and out["remaining"] == 0


@pytest.mark.asyncio
async def test_assign_unassigned_covers_only_the_page_view(conn, no_secret):
    await _staff(conn, "Ilse Varrow", "admin", business_owner=True)
    writer = await _staff(conn, "Bram Quell", "content")
    vn = [await _review_row(conn, country="Vietnam") for _ in range(2)]
    th = await _review_row(conn, country="Thailand")
    no_secret.setattr(admin_pipeline, "staff_id_of", lambda _r: writer)
    out = await review_assign.admin_review_assign(
        review_assign.AssignBody(all_unassigned=True, country="Vietnam", assignee_id=writer), _req(conn),
        x_admin_secret="x")
    # the Vietnam view: its two rows, never the Thailand one outside the view
    assert sorted(out["review_ids"]) == sorted(vn) and out["remaining"] == 0
    assert await conn.fetchval("SELECT assigned_to FROM silver_aa_internal.review_queue WHERE id = $1::uuid",
                               th) is None
    # the count the dialog shows before the write = the list's total with the unassigned filter
    page = await admin_pipeline.admin_review_queue(_req(conn), x_admin_secret="x", assignee="none", country="Thailand",
                                                   page_size=1)
    assert page["pagination"]["total"] == 1


@pytest.mark.asyncio
async def test_assign_never_touches_another_tenants_row(conn, no_secret):
    writer = await _staff(conn, "Bram Quell", "content")
    rid = await _review_row(conn)
    other = await conn.fetchval("SELECT tenant_id FROM shared.tenants WHERE tenant_id <> $1::uuid LIMIT 1", MASTER)
    if other is None:
        pytest.skip("no second tenant in the replayed database")
    await conn.execute("UPDATE silver_aa_internal.review_queue SET tenant_id = $2 WHERE id = $1::uuid", rid, other)
    assert await ra.assign(conn, [rid], assignee_id=writer, due_at=ra.default_due_at(NOW), actor="admin:test") == []


@pytest.mark.asyncio
async def test_assign_refuses_a_person_who_may_not_review(conn, no_secret):
    viewer = await _staff(conn, "Odo Fenn", "viewer")
    rid = await _review_row(conn)
    with pytest.raises(Exception) as e:
        await review_assign.admin_review_assign(review_assign.AssignBody(review_ids=[rid], assignee_id=viewer),
                                                _req(conn), x_admin_secret="x")
    assert getattr(e.value, "status_code", None) == 422


@pytest.mark.asyncio
async def test_the_list_filters_and_the_assignment_view(conn, no_secret):
    me = await _staff(conn, "Bram Quell", "content")
    late, mine, free = await _review_row(conn), await _review_row(conn), await _review_row(conn)
    await ra.assign(conn, [mine], assignee_id=me, due_at=ra.default_due_at(NOW), actor="admin:test")
    await ra.assign(conn, [late], assignee_id=me, due_at=NOW - timedelta(hours=1), actor="admin:test")
    no_secret.setattr(admin_pipeline, "staff_id_of", lambda _r: me)
    req = _req(conn)
    page = await admin_pipeline.admin_review_queue(req, x_admin_secret="x", assignee="me", page_size=50)
    assert {r["id"] for r in page["data"]} == {late, mine}
    by_id = {r["id"]: r["assignment"] for r in page["data"]}
    assert by_id[late]["due_state"] == "late" and by_id[late]["assignee_name"] == "Bram Quell"
    page = await admin_pipeline.admin_review_queue(req, x_admin_secret="x", assignee="none", page_size=50)
    assert [r["id"] for r in page["data"]] == [free] and page["data"][0]["assignment"] is None
    page = await admin_pipeline.admin_review_queue(req, x_admin_secret="x", due="late", page_size=50)
    assert [r["id"] for r in page["data"]] == [late]
    tile = await admin_my_work._review_assigned(conn, admin_my_work.Viewer(role="content", perms=frozenset(),
                                                                           staff_id=me))
    assert tile["count"] == 2


@pytest.mark.asyncio
async def test_the_assigned_tile_counts_late_and_due_today_like_the_page(conn, no_secret):
    """workqueue.counts.v1 (registry due 'dated'): the assigned tile's late / due today equal the rows the page lists
    with ?assignee=me&due=late|today for the same person, and the serve queue passes them on."""
    from api.services import workqueue_counts as wc

    me, other = await _staff(conn, "Bram Quell", "content"), await _staff(conn, "Odile Venn", "content")
    late, today, later, theirs = [await _review_row(conn) for _ in range(4)]
    await ra.assign(conn, [late], assignee_id=me, due_at=NOW - timedelta(hours=1), actor="admin:test")
    await ra.assign(conn, [today], assignee_id=me, due_at=ra.end_of_day(ra.ict_day(NOW)), actor="admin:test")
    await ra.assign(conn, [later], assignee_id=me, due_at=ra.end_of_day(ra.ict_day(NOW) + timedelta(days=3)),
                    actor="admin:test")
    await ra.assign(conn, [theirs], assignee_id=other, due_at=NOW - timedelta(hours=2), actor="admin:test")
    no_secret.setattr(admin_pipeline, "staff_id_of", lambda _r: me)
    req = _req(conn)
    pages = {due: await admin_pipeline.admin_review_queue(req, x_admin_secret="x", assignee="me", due=due,
                                                          page_size=50) for due in ("late", "today")}
    assert [r["id"] for r in pages["late"]["data"]] == [late] and [r["id"] for r in pages["today"]["data"]] == [today]
    got = await admin_my_work._review_assigned(conn, admin_my_work.Viewer(role="content", perms=frozenset(),
                                                                          staff_id=me))
    assert (got["count"], got["late"], got["due_today"]) == (3, 1, 1)
    tile = next(t for t in admin_my_work.TILES if t.key == "review_assigned_to_me")
    queue = wc._queue(tile, got, True)
    assert (queue["counted"], queue["late"], queue["due_today"], queue["band"]) == (3, 1, 1, "decide")
    # a team queue never passes late / due today on (registry due 'none')
    waiting = await admin_my_work._review_waiting(conn, admin_my_work.Viewer(role="content", perms=frozenset()))
    team = wc._queue(next(t for t in admin_my_work.TILES if t.key == "review_waiting"), waiting, True)
    assert team["late"] is None and team["due_today"] is None and "late" not in waiting


@pytest.mark.asyncio
async def test_today_dates_assigned_rows_by_their_due_date_like_the_review_queue(conn, no_secret):
    """AA-1254 (S309 UAT F2, tech lead decision): Today's "Review Queue: ready to review" row counts an assigned row
    late by its reviewer's due date, as the Review Queue page and ?due=late / ?due=today do; only an unassigned row is
    late by its waiting time. Rows that waited 59 days but are due in three days are not late on either page."""
    from api.core.staff_authz import principal_from_role

    me = await _staff(conn, "Bram Quell", "content")
    ahead, past, today = [await _review_row(conn) for _ in range(3)]
    await conn.execute("UPDATE silver_aa_internal.review_queue SET created_at = now() - interval '59 days' "
                       "WHERE review_status = 'pending'")
    await ra.assign(conn, [ahead], assignee_id=me, due_at=ra.end_of_day(ra.ict_day(NOW) + timedelta(days=3)),
                    actor="admin:test")
    await ra.assign(conn, [past], assignee_id=me, due_at=NOW - timedelta(hours=1), actor="admin:test")
    await ra.assign(conn, [today], assignee_id=me, due_at=ra.end_of_day(ra.ict_day(NOW)), actor="admin:test")
    req = _req(conn)

    async def page_total(**f) -> int:
        page = await admin_pipeline.admin_review_queue(req, x_admin_secret="x", policy="none", page_size=1, **f)
        return page["pagination"]["total"]

    async def today_row():
        out = await admin_my_work.my_work_summary(req, principal_from_role("admin"), items=open_items.MAX_ITEMS)
        return next(t for t in out.tiles if t.key == "review_waiting")

    row = await today_row()
    assert (row.count, row.late, row.due_today) == (3, await page_total(due="late"), await page_total(due="today"))
    assert (row.late, row.due_today) == (1, 1) and row.band == "late"
    items = {i.id: i for i in row.items}
    tours = dict(await conn.fetch("SELECT id::text, tour_id::text FROM silver_aa_internal.review_queue "
                                  "WHERE id = ANY($1::uuid[])", [ahead, past, today]))
    assert items[tours[ahead]].band == "decide" and items[tours[past]].band == "late"
    assert items[tours[today]].band == "due_today"
    # with only the row due in three days left, Today shows nothing late (it waited 59 days: the old rule said late)
    await conn.execute("UPDATE silver_aa_internal.review_queue SET review_status = 'dismissed' "
                       "WHERE id = ANY($1::uuid[])", [past, today])
    row = await today_row()
    assert (row.count, row.late, row.due_today, row.band) == (1, 0, 0, "decide")
    assert row.due_at == ra.end_of_day(ra.ict_day(NOW) + timedelta(days=3))
    # an unassigned row keeps the waiting-time rule: 59 days is late on Today (the Review Queue shows no due date)
    await _review_row(conn)
    await conn.execute("UPDATE silver_aa_internal.review_queue SET created_at = now() - interval '59 days' "
                       "WHERE review_status = 'pending' AND assigned_to IS NULL")
    row = await today_row()
    assert (row.count, row.late, row.band) == (2, 1, "late") and await page_total(due="late") == 0


@pytest.mark.asyncio
async def test_the_daily_pass_assigns_and_reminds_once_a_day(conn):
    owner = await _staff(conn, "Ilse Varrow", "admin", business_owner=True)
    rows = [await _review_row(conn) for _ in range(3)]
    out = await ra.daily_pass(_OneConnPool(conn), now=NOW)
    assert out["assigned"] == 3 and out["reviewer"] == owner and out["reminders_sent"] == 1
    assigned = await conn.fetchval("SELECT count(*) FROM silver_aa_internal.review_queue WHERE id = ANY($1::uuid[]) "
                                   "AND assigned_to = $2::uuid AND assigned_by = 'system:auto_assign'", rows, owner)
    assert assigned == 3
    bell = await conn.fetchrow("SELECT payload, target_roles FROM shared.notifications "
                               "WHERE event_type = 'review.assignment.reminder' AND entity_id = $1", owner)
    payload = json.loads(bell["payload"])
    assert payload["open"] == 3 and "Ilse Varrow" in payload["message"] and list(bell["target_roles"]) == ["content"]
    # the bell shows it to its reviewer only
    seen = "SELECT count(*) FROM shared.notifications WHERE event_type = 'review.assignment.reminder' AND {}"
    assert await conn.fetchval(seen.format(ra.bell_audience_sql(owner))) == 1
    assert await conn.fetchval(seen.format(ra.bell_audience_sql(str(uuid.uuid4())))) == 0
    # Today's unread alerts count it for its reviewer only (the bell's own predicate, fix round 3)
    stranger = str(uuid.uuid4())
    for role in ("admin", "content"):
        mine, theirs = await open_items.unread_alerts(conn, role, owner), await open_items.unread_alerts(conn, role,
                                                                                                         stranger)
        assert mine["count"] - theirs["count"] == 1
    again = await ra.daily_pass(_OneConnPool(conn), now=NOW)
    assert again["assigned"] == 0 and again["reminders_sent"] == 0


@pytest.mark.asyncio
async def test_the_reject_route_adds_the_note_in_its_claim_and_writes_one_audit_row(conn, no_secret):
    me = await _staff(conn, "Bram Quell", "content")
    rid = await _review_row(conn)
    await conn.execute("UPDATE silver_aa_internal.review_queue SET reviewer_notes = 'Earlier note.' "
                       "WHERE id = $1::uuid", rid)
    await ra.assign(conn, [rid], assignee_id=me, due_at=NOW - timedelta(days=1), actor="admin:test")
    no_secret.setattr(admin_pipeline, "staff_id_of", lambda _r: me)
    out = await admin_pipeline.admin_reject_review(
        rid, _req(conn), body=admin_pipeline.ReviewReasonBody(note=" Say the ride is optional. "), x_admin_secret="x",
        x_admin_user_id=me)
    assert out["status"] == "rejected"
    row = await conn.fetchrow("SELECT review_status::text AS s, reviewer_notes FROM silver_aa_internal.review_queue "
                              "WHERE id = $1::uuid", rid)
    # appended to the earlier note, as every other writer of reviewer_notes does
    assert row["s"] == "rejected" and row["reviewer_notes"] == "Earlier note.\nSay the ride is optional."
    rows = await conn.fetch("SELECT actor, details FROM acp_shared.audit_log WHERE action = 'review.decided' "
                            "AND resource_id = $1", rid)
    assert len(rows) == 1 and rows[0]["actor"] == f"admin:{me}"
    details = json.loads(rows[0]["details"])
    assert details["decision"] == "fix" and details["late"] is True and details["by_assignee"] is True
    assert details["has_note"] is True and details["status"] == "rejected"


@pytest.mark.asyncio
async def test_a_reject_without_a_note_keeps_the_notes_and_a_jwt_reject_is_audited(conn):
    from api.routers import v1_pipeline
    rid = await _review_row(conn)
    out = await v1_pipeline.reject_review(review_id=rid, request=_req(conn), tenant={"sub": "svc-1"}, body=None)
    assert out["status"] == "rejected"
    assert await conn.fetchval("SELECT reviewer_notes FROM silver_aa_internal.review_queue WHERE id = $1::uuid",
                               rid) is None
    actor = await conn.fetchval("SELECT actor FROM acp_shared.audit_log WHERE action = 'review.decided' "
                                "AND resource_id = $1", rid)
    assert actor == "jwt:svc-1"
