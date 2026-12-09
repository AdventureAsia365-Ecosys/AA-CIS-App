"""AA-1368 — the Review Queue's reviewer and due date, without a database: the due-date rules (end of the ICT day,
late / due today), the default reviewer and its fallback, who may review, the bell sentence, the list filters' SQL
and 422s, the assign route's checks, the daily schedule (ICT hour, one run per ICT day) and the decision audit being
best-effort. The settings keys: tests/unit/test_aa1368_review_settings.py."""
from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

from api.routers import v1_pipeline
from api.routers.admin_pipeline import review, review_assign, review_days
from services.jobs import review_assignment_tick_job as job
from services.quality import review_assignment as ra
from shared import settings

# 2026-12-08 10:00 ICT
NOW = datetime(2026, 12, 8, 3, 0, tzinfo=timezone.utc)


def test_the_due_date_is_the_end_of_an_ict_day():
    due = ra.default_due_at(NOW, 3)
    assert due == datetime(2026, 12, 11, 23, 59, 59, tzinfo=ra.ICT)
    # 17:30 UTC on 8 December is already 9 December in Vietnam: the ICT day counts, not the UTC one
    after_midnight_ict = datetime(2026, 12, 8, 17, 30, tzinfo=timezone.utc)
    assert ra.default_due_at(after_midnight_ict, 1).date() == date(2026, 12, 10)
    assert ra.default_due_at(NOW) == ra.default_due_at(NOW, ra.due_days())


def test_due_states():
    assert ra.due_state(None, NOW) is None
    assert ra.due_state(NOW - timedelta(seconds=1), NOW) == "late"
    assert ra.due_state(ra.end_of_day(date(2026, 12, 8)), NOW) == "today"
    assert ra.due_state(ra.end_of_day(date(2026, 12, 9)), NOW) == "upcoming"


def _row(i, role="content", **kw):
    return {"id": f"id-{i}", "username": f"user{i}@adventure.asia", "email": f"user{i}@adventure.asia",
            "display_name": kw.pop("name", None), "role": role, "custom_role": None, "is_owner": False,
            "is_business_owner": False, "created_at": datetime(2026, 1, i + 1, tzinfo=timezone.utc),
            "custom_archived": False, "custom_caps": [], **kw}


def test_who_may_review():
    assert ra.can_review(_row(1, "content")) and ra.can_review(_row(2, "admin"))
    assert not ra.can_review(_row(3, "viewer")) and not ra.can_review(_row(4, "finance"))
    assert ra.can_review(_row(5, "content_lead", custom_role="custom_writer", custom_caps=["review.act"]))
    assert not ra.can_review(_row(6, "content_lead", custom_role="custom_writer", custom_caps=["content.read"]))
    assert not ra.can_review(_row(7, "content_lead", custom_role="custom_writer", custom_caps=["review.act"],
                                  custom_archived=True))
    assert not ra.can_review(_row(8, "content", email="e2e@e2e-mail.lumiguides.it.com"))


def test_the_break_glass_account_is_never_a_reviewer():
    """S309 UAT F7: the break-glass sign-in (staff_directory.is_breakglass: its username or one of its addresses) is
    never offered in Assign, never the default reviewer and never auto-assigned, whatever its role or owner mark."""
    from api.services.staff_directory import BREAKGLASS_EMAILS, BREAKGLASS_USERNAMES

    by_name = _row(9, "admin", username=sorted(BREAKGLASS_USERNAMES)[0], is_owner=True)
    by_mail = _row(10, "admin", email=sorted(BREAKGLASS_EMAILS)[0], is_owner=True)
    assert not ra.can_review(by_name) and not ra.can_review(by_mail)
    person = _row(11, "admin", is_owner=True)
    assert ra.can_review(person)
    ok = [r for r in (by_name, by_mail, person) if ra.can_review(r)]
    assert ra.default_reviewer(ok, "platform_owner") is person


def test_the_default_reviewer_and_its_fallback():
    bo = _row(1, "admin", is_business_owner=True)
    older, newer = _row(2, "admin", is_owner=True), _row(5, "admin", is_owner=True)
    writer = _row(3)
    assert ra.default_reviewer([writer, newer, older, bo], "business_owner") is bo
    assert ra.default_reviewer([writer, newer, older, bo], "platform_owner") is older
    assert ra.default_reviewer([writer, newer], "business_owner") is newer      # no business owner: the other one
    assert ra.default_reviewer([writer, bo], "platform_owner") is bo
    assert ra.default_reviewer([writer], "business_owner") is None


def test_display_name_and_the_bell_sentence():
    assert ra.display_name({"display_name": " Ilse ", "username": "x"}) == "Ilse"
    assert ra.display_name({"display_name": None, "username": "bram@adventure.asia"}) == "bram"
    assert ra.reminder_message("Ilse", 1, 0, 0) == "1 held tour wait for Ilse's review."
    assert ra.reminder_message("Ilse", 4, 1, 2) == "4 held tours wait for Ilse's review (1 late, 2 due today)."


def test_the_list_filters_and_their_422s():
    where, params = [], []
    review._assignment_where(where, params, assignee="none", due=None, viewer_id=None)
    assert where == ["rq.assigned_to IS NULL"] and params == []
    where, params = [], []
    review._assignment_where(where, params, assignee="me", due=None, viewer_id=None)
    assert where == ["FALSE"]                                          # no known caller: no rows, never everyone's
    where, params = ["x"], ["t"]
    me = "11111111-2222-3333-4444-555555555555"
    review._assignment_where(where, params, assignee="me", due="today", viewer_id=me)
    assert where[1] == "rq.assigned_to = $2::uuid" and params[1] == me
    # a due state is a pending row's: the due filter lists pending rows only, whatever the status filter
    assert where[2:] == ["rq.review_status = 'pending'", "rq.due_at >= $3 AND rq.due_at <= $4"] and len(params) == 4
    for bad in ({"assignee": "someone"}, {"due": "soon"}):
        with pytest.raises(HTTPException) as e:
            review._check_review_queue_filters("pending", "all", None, bad.get("assignee"), bad.get("due"))
        assert e.value.status_code == 422
    review._check_review_queue_filters("pending", "all", None, me, "late")


class _Pool:
    @asynccontextmanager
    async def acquire(self, timeout=None):
        yield SimpleNamespace(fetch=AsyncMock(return_value=[]))


def _req():
    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(pool=_Pool())), headers={})


@pytest.mark.asyncio
@pytest.mark.parametrize("body,detail", [
    ({}, "give review_ids or all_unassigned"),
    ({"review_ids": ["not-a-uuid"]}, "every review id must be a UUID"),
    ({"review_ids": ["11111111-2222-3333-4444-555555555555"], "assignee_id": "bob"}, "assignee_id must be a UUID"),
    ({"review_ids": ["11111111-2222-3333-4444-555555555555"], "due_date": "2020-01-01"},
     "due_date must be today or later (Vietnam time)"),
    ({"review_ids": ["11111111-2222-3333-4444-555555555555"], "due_date": "2099-01-01"},
     f"due_date must be at most {ra.MAX_DUE_AHEAD_DAYS} days ahead"),
])
async def test_assign_checks_its_body(monkeypatch, body, detail):
    monkeypatch.setattr(review_assign, "verify_admin_secret", lambda _s: None)
    with pytest.raises(HTTPException) as e:
        await review_assign.admin_review_assign(review_assign.AssignBody(**body), _req(), x_admin_secret="x")
    assert e.value.status_code == 422 and e.value.detail == detail


@pytest.mark.asyncio
async def test_assign_without_a_default_reviewer_is_a_409(monkeypatch):
    monkeypatch.setattr(review_assign, "verify_admin_secret", lambda _s: None)
    with pytest.raises(HTTPException) as e:
        await review_assign.admin_review_assign(
            review_assign.AssignBody(review_ids=["11111111-2222-3333-4444-555555555555"]), _req(), x_admin_secret="x")
    assert e.value.status_code == 409


@pytest.mark.asyncio
async def test_the_daily_run_is_queued_from_the_ict_hour_once_a_day(monkeypatch):
    monkeypatch.setattr(ra, "reminder_hour_ict", lambda: 11)
    pool = SimpleNamespace(fetchval=AsyncMock(return_value=False))
    enq = AsyncMock(return_value=("job-1", True))
    monkeypatch.setattr(job, "enqueue", enq)
    assert await job.enqueue_daily(pool, now=NOW) == (None, False, None)            # 10:00 ICT < 11
    monkeypatch.setattr(ra, "reminder_hour_ict", lambda: 8)
    assert await job.enqueue_daily(pool, now=NOW) == ("job-1", True, "review_assignment_tick:2026-12-08")
    assert enq.await_args.kwargs["idempotency_key"] == "review_assignment_tick:2026-12-08"
    pool.fetchval = AsyncMock(return_value=True)
    assert await job.enqueue_daily(pool, now=NOW) == (None, False, "review_assignment_tick:2026-12-08")


@pytest.mark.asyncio
async def test_the_tick_part_needs_the_kind_and_a_switch(monkeypatch):
    called = AsyncMock(return_value=("job-1", True, "k"))
    monkeypatch.setattr(job, "enqueue_daily", called)
    monkeypatch.setattr(ra, "auto_assign", lambda: False)
    monkeypatch.setattr(ra, "reminders_enabled", lambda: False)
    out: dict = {}
    await job.tick_part(object(), {job.KIND: object()}, NOW, out)
    assert out == {} and not called.await_count
    monkeypatch.setattr(ra, "reminders_enabled", lambda: True)
    await job.tick_part(object(), {}, NOW, out)
    assert out == {}
    await job.tick_part(object(), {job.KIND: object()}, NOW, out)
    assert out == {job.KIND: {"job_id": "job-1", "key": "k"}}


@pytest.mark.asyncio
async def test_the_decision_audit_never_raises():
    class Broken:
        @asynccontextmanager
        async def acquire(self, timeout=None):
            raise RuntimeError("database down")
            yield  # pragma: no cover

    await ra.record_decision(Broken(), "11111111-2222-3333-4444-555555555555", "sell", actor="admin:x")


def test_a_reminder_shows_only_to_its_reviewer():
    me = "11111111-2222-3333-4444-555555555555"
    assert ra.bell_audience_sql(me) == f"(event_type <> '{ra.REMINDER_EVENT}' OR entity_id = '{me}')"
    # no caller id, or one that is not a UUID: nobody's reminder, every other row untouched (never SQL from input)
    for bad in (None, "", "x' OR '1'='1"):
        assert ra.bell_audience_sql(bad) == f"(event_type <> '{ra.REMINDER_EVENT}')"


def test_the_bell_routes_put_the_reviewer_clause_before_the_role_scope(monkeypatch):
    from api.routers import admin
    me = "11111111-2222-3333-4444-555555555555"
    monkeypatch.setattr(admin, "staff_id_of", lambda _r: me)
    sql = admin._bell_scope(SimpleNamespace(headers={}), "content")
    assert sql == f"{ra.bell_audience_sql(me)} AND {admin.notification_scope('content')}"


@pytest.mark.asyncio
@pytest.mark.parametrize("role", ["admin", "content", "support"])
async def test_today_unread_alerts_use_the_bell_routes_predicate(monkeypatch, role):
    """Fix round 3 (review): Today's "Unread alerts" counts with the bell's own predicate, reviewer clause included,
    so another reviewer's reminder is never counted on Today while the bell hides it."""
    from api.routers import admin
    from api.services import bell_scope, open_items
    me, other = "11111111-2222-3333-4444-555555555555", "99999999-8888-7777-6666-555555555555"

    class Conn:
        sql: list = []

        async def fetchrow(self, sql, *args):
            self.sql.append(sql)
            return {"n": 0, "oldest": None}

    conn = Conn()
    assert await open_items.unread_alerts(conn, role, me) == {"count": 0, "oldest_at": None}
    monkeypatch.setattr(admin, "staff_id_of", lambda _r: me)
    bell = admin._bell_scope(SimpleNamespace(headers={}), role)
    (today,) = conn.sql
    assert bell == bell_scope.bell_visibility_sql(role, me)
    assert today.endswith(f"WHERE is_read = FALSE AND {bell}")
    assert ra.bell_audience_sql(me) in today and other not in today
    # the reminder filter is the same text on both sides: only the caller's own reminder passes
    assert f"(event_type <> '{ra.REMINDER_EVENT}' OR entity_id = '{me}')" in today


def test_the_assign_sql_is_scoped_to_the_master_tenant():
    assert "tenant_id = $5::uuid" in ra.ASSIGN_SQL and "tenant_id = $2::uuid" in ra.DECISION_ROW_SQL


@pytest.mark.asyncio
async def test_assign_passes_the_master_tenant():
    class Conn:
        def transaction(self):
            @asynccontextmanager
            async def tx():
                yield
            return tx()

        fetch = AsyncMock(return_value=[])

    conn = Conn()
    assert await ra.assign(conn, ["a"], assignee_id="b", due_at=NOW, actor="admin:x") == []
    assert conn.fetch.await_args.args[-1] == ra.MASTER_TENANT


@pytest.mark.asyncio
async def test_unassigned_ids_follow_the_page_view():
    conn = SimpleNamespace(fetch=AsyncMock(return_value=[{"id": "r1", "total": 7}]))
    body = review_assign.AssignBody(all_unassigned=True, policy="none", country="Vietnam", score="low",
                                    tour_id="11111111-2222-3333-4444-555555555555")
    ids, total = await review_assign._unassigned_ids(conn, body)
    assert (ids, total) == (["r1"], 7)
    sql, *params = conn.fetch.await_args.args
    where, expected, _fw, _fp = review._review_queue_where(
        review._REVIEW_TENANT_ID, status="pending", country="Vietnam", score="low",
        tour_id="11111111-2222-3333-4444-555555555555", policy="none", assignee="none")
    assert params == expected and " AND ".join(where) in sql and "rq.assigned_to IS NULL" in sql
    assert "rt.country = $3" in sql
    with pytest.raises(HTTPException) as e:
        await review_assign._unassigned_ids(conn, review_assign.AssignBody(all_unassigned=True, score="bad"))
    assert e.value.status_code == 422


# ── every decision route writes one review.decided row ──────────────────────────────────────────────────────────

ME = "11111111-2222-3333-4444-555555555555"
RID = "22222222-3333-4444-5555-666666666666"


@pytest.fixture
def spy(monkeypatch):
    rec = AsyncMock()
    monkeypatch.setattr(ra, "record_decision", rec)
    monkeypatch.setattr(review, "verify_admin_secret", lambda _s: None)
    monkeypatch.setattr(review, "staff_id_of", lambda _r: ME)
    return rec


@pytest.mark.asyncio
async def test_the_admin_approve_records_sell(monkeypatch, spy):
    monkeypatch.setattr(v1_pipeline, "approve_review", AsyncMock(return_value={"status": "approved"}))
    monkeypatch.setattr(review, "_record_grounding_approved_outcome", AsyncMock())
    await review.admin_approve_review(RID, _req(), body=None, x_admin_secret="x")
    spy.assert_awaited_once()
    assert spy.await_args.args[1:] == (RID, "sell") and spy.await_args.kwargs["actor"] == f"admin:{ME}"


@pytest.mark.asyncio
async def test_the_admin_reject_hands_the_note_to_the_claim_and_records_fix(monkeypatch, spy):
    v1 = AsyncMock(return_value={"status": "rejected"})
    monkeypatch.setattr(v1_pipeline, "reject_review", v1)
    monkeypatch.setattr(review, "_record_review_reason", AsyncMock())
    body = review.ReviewReasonBody(note="  Say the ride is optional.  ")
    await review.admin_reject_review(RID, _req(), body=body, x_admin_secret="x", x_admin_user_id=ME)
    assert v1.await_args.kwargs["body"].note == "Say the ride is optional."
    spy.assert_awaited_once()
    assert spy.await_args.args[1:] == (RID, "fix") and spy.await_args.kwargs["has_note"] is True
    spy.reset_mock()
    await review.admin_reject_review(RID, _req(), body=None, x_admin_secret="x", x_admin_user_id=ME)
    assert v1.await_args.kwargs["body"].note is None and spy.await_args.kwargs["has_note"] is False


@pytest.mark.asyncio
async def test_the_publish_records_sell(monkeypatch, spy):
    import api.core.tenant_scope as ts
    monkeypatch.setattr(review_days, "verify_admin_secret", lambda _s: None)
    monkeypatch.setattr(review_days, "publish_open_draft", AsyncMock(return_value={"status": "published"}))
    monkeypatch.setattr(ts, "staff_id_of", lambda _r: ME)

    class Pool:
        @asynccontextmanager
        async def acquire(self, timeout=None):
            yield SimpleNamespace(fetchval=AsyncMock(return_value="tour-1"))

    req = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(pool=Pool())), headers={})
    out = await review_days.admin_review_publish(RID, req, body=None, x_admin_secret="x")
    assert out["review_id"] == RID
    spy.assert_awaited_once()
    assert spy.await_args.args[1:] == (RID, "sell") and spy.await_args.kwargs["actor"] == f"admin:{ME}"


@pytest.mark.asyncio
async def test_the_jwt_routes_record_and_their_admin_aliases_do_not_twice(monkeypatch):
    rec = AsyncMock()
    monkeypatch.setattr(ra, "record_decision", rec)
    await ra.record_jwt_decision(object(), RID, "sell", None)          # the admin alias: it records itself
    rec.assert_not_awaited()
    await ra.record_jwt_decision(object(), RID, "fix", {"sub": "svc-1"}, has_note=True)
    assert rec.await_args.args[1:] == (RID, "fix")
    assert rec.await_args.kwargs == {"actor": "jwt:svc-1", "has_note": True}
    assert ra.fix_note("  ") is None and ra.fix_note(" a ") == "a"
