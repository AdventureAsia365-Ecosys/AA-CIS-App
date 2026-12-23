"""AA-1409 (S311) — the daily close of the Review Queue rows of an older version once a newer version of the tour is
live, without a database: the eligibility SQL carries every exclusion (policy review, held rewrite, inactive / held /
trashed tour, newer row, open human draft, tenant T2 row, a reopened row), the threshold is the setting bounded to
0-90 with 0 a dry run that changes nothing, a close writes one review.expired audit row with the rule version, the
threshold, the live Master and the age (no writing-memory or grounding write), the reopen refusals, the ``closed`` list
filter, and the tick queued when only the close is on. The flow on Postgres:
tests/integration/test_aa1409_review_expire.py."""
from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

from api.routers import admin_my_work
from api.routers.admin_pipeline import review
from api.services.content_publish_gate import HELD_ROW_MATCH, HELD_SUMMARIES
from services.jobs import review_assignment_tick_job as job
from services.quality import policy_review, review_expire as rx
from services.quality import review_assignment as ra
from services.quality.review_settings import EXPIRE_LIVE_DAYS
from shared import settings

NOW = datetime(2026, 12, 11, 3, 0, tzinfo=timezone.utc)   # 10:00 ICT


def test_the_eligibility_sql_carries_every_exclusion():
    sql = rx.eligible_sql()
    assert "rq.generated_content_id IS NOT NULL" in sql and "rq.tenant_id = $1::uuid" in sql   # never a T2 row
    assert "rq.review_status = 'pending'" in sql
    assert "rt.source_status = 'active' AND rt.deleted_at IS NULL" in sql                      # the source is live
    assert f"NOT {policy_review.row_is_policy_sql('rq')}" in sql                                # policy reviews stay
    held = HELD_ROW_MATCH.format(col="rq.failure_summary", arr="$2")
    assert f"NOT {held}" in sql                                       # held rewrites, pilot and sample holds stay
    assert "pt.master_status::text = 'active' AND pt.master_status_reason IS NULL" in sql      # no hold, no trash
    assert "gc.version_num < lgc.version_num" in sql                                           # newer rows stay
    assert "d.status::text = 'draft' AND d.origin = 'human'" in sql and "d.parent_version_num = gc.version_num" in sql
    assert f"a.action = '{rx.REOPENED_ACTION}'" in sql                                         # a person kept it
    assert "GREATEST(rq.created_at, pt.published_at, pt.updated_at)\n" in sql
    assert "<= $3::timestamptz - make_interval(days => $4::int)" in sql
    assert f"LIMIT {rx.MAX_PER_RUN}" in sql and "FOR UPDATE OF rq SKIP LOCKED" in sql


def test_the_note_names_the_ict_day_the_tour_went_live():
    # 20:00 UTC on 1 December is 2 December in Vietnam
    assert rx.note(datetime(2026, 12, 1, 20, 0, tzinfo=timezone.utc)) == (
        "Closed automatically: tour live since 2026-12-02; this older version was never published")


@pytest.mark.parametrize("stored,expected", [(14, 14), (0, 0), (-3, 0), (400, 90)])
def test_the_threshold_is_the_setting_bounded_to_its_range(monkeypatch, stored, expected):
    monkeypatch.setattr(settings, "get", lambda key: stored if key == EXPIRE_LIVE_DAYS else None)
    assert rx.expire_days() == expected


def test_an_unreadable_setting_is_off(monkeypatch):
    def broken(_key):
        raise RuntimeError("database down")
    monkeypatch.setattr(settings, "get", broken)
    assert rx.expire_days() == 0


class _Conn:
    def __init__(self, rows, update="UPDATE 1"):
        self.fetch = AsyncMock(return_value=rows)
        self.execute = AsyncMock(return_value=update)

    def transaction(self):
        @asynccontextmanager
        async def tx():
            yield
        return tx()


def _row(i, age_days=20):
    live = NOW - timedelta(days=age_days)
    return {"id": f"r{i}", "tour_id": f"t{i}", "row_version": 1, "master_version_id": f"m{i}", "master_version": 3,
            "live_since": live, "age_from": live}


@pytest.mark.asyncio
async def test_zero_is_a_dry_run_that_counts_and_changes_nothing(monkeypatch):
    from services.acp_shared import audit_log
    audit = AsyncMock()
    monkeypatch.setattr(audit_log, "write_audit_log", audit)
    conn = _Conn([_row(1, 3), _row(2, 30)])
    out = await rx.expire_pass(conn, NOW, days=0)
    assert out == {"expire_days": 0, "rule": "rule@v1", "dry_run": True, "would_close": 2, "ages_days": [3, 30]}
    assert conn.fetch.await_args.args[1:] == (rx.MASTER_TENANT, list(HELD_SUMMARIES), NOW, 0)
    conn.execute.assert_not_awaited()
    audit.assert_not_awaited()


@pytest.mark.asyncio
async def test_a_close_writes_one_audit_row_per_row_and_no_learning_signal(monkeypatch):
    from services.acp_shared import audit_log
    audit = AsyncMock()
    monkeypatch.setattr(audit_log, "write_audit_log", audit)
    reason = AsyncMock()
    monkeypatch.setattr("api.routers.admin_pipeline._shared._record_review_reason", reason)
    conn = _Conn([_row(1)])
    out = await rx.expire_pass(conn, NOW, days=14)
    assert out == {"expire_days": 14, "rule": "rule@v1", "dry_run": False, "closed": 1, "review_ids": ["r1"]}
    sql, rid, text, at, actor = conn.execute.await_args.args
    assert "review_status = 'dismissed'" in sql and rid == "r1" and at == NOW and actor == rx.ACTOR
    assert text.startswith("Closed automatically: tour live since ")
    kw = audit.await_args.kwargs
    assert (kw["actor"], kw["action"], kw["resource_id"]) == ("system:auto/review_expire_live", "review.expired", "r1")
    assert kw["details"]["rule"] == "rule@v1" and kw["details"]["threshold_days"] == 14
    assert kw["details"]["master_version_id"] == "m1" and kw["details"]["age_days"] == 20
    reason.assert_not_awaited()


@pytest.mark.asyncio
async def test_a_row_a_person_closed_meanwhile_is_skipped(monkeypatch):
    from services.acp_shared import audit_log
    audit = AsyncMock()
    monkeypatch.setattr(audit_log, "write_audit_log", audit)
    out = await rx.expire_pass(_Conn([_row(1)], update="UPDATE 0"), NOW, days=14)
    assert out["closed"] == 0 and out["review_ids"] == []
    audit.assert_not_awaited()


class _ReopenConn(_Conn):
    def __init__(self, row):
        super().__init__([])
        self.fetchrow = AsyncMock(return_value=row)


def _reopen_row(**kw):
    return {"id": "r1", "tour_id": "t1", "review_status": "dismissed", "reviewed_by": rx.ACTOR, "row_version": 1,
            "tour_active": True, "newer_pending": False, **kw}


@pytest.mark.asyncio
@pytest.mark.parametrize("row,code", [
    (None, "not_found"),
    (_reopen_row(reviewed_by="admin:someone"), rx.NOT_CLOSED_HERE),
    (_reopen_row(review_status="pending"), rx.NOT_CLOSED_HERE),
    (_reopen_row(tour_active=False), rx.TOUR_NOT_ACTIVE),
    (_reopen_row(newer_pending=True), rx.NEWER_PENDING),
])
async def test_reopen_refuses(row, code):
    conn = _ReopenConn(row)
    with pytest.raises(rx.ReopenRefused) as e:
        await rx.reopen(conn, "r1", actor="admin:x")
    assert e.value.code == code
    conn.execute.assert_not_awaited()


@pytest.mark.asyncio
async def test_reopen_puts_the_row_back_with_an_audit_row(monkeypatch):
    from services.acp_shared import audit_log
    audit = AsyncMock()
    monkeypatch.setattr(audit_log, "write_audit_log", audit)
    conn = _ReopenConn(_reopen_row())
    assert await rx.reopen(conn, "r1", actor="admin:x") == {"status": "pending", "review_id": "r1"}
    assert "review_status = 'pending'" in conn.execute.await_args.args[0]
    assert audit.await_args.kwargs["action"] == "review.reopened" and audit.await_args.kwargs["actor"] == "admin:x"


def _pool(conn):
    class Pool:
        @asynccontextmanager
        async def acquire(self, timeout=None):
            yield conn
    return Pool()


@pytest.mark.asyncio
@pytest.mark.parametrize("code,status", [("not_found", 404), (rx.TOUR_NOT_ACTIVE, 409), (rx.NEWER_PENDING, 409)])
async def test_the_reopen_route_maps_the_refusals(monkeypatch, code, status):
    monkeypatch.setattr(review, "verify_admin_secret", lambda _s: None)
    monkeypatch.setattr(rx, "reopen", AsyncMock(side_effect=rx.ReopenRefused(code)))
    req = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(pool=_pool(object()))), headers={})
    with pytest.raises(HTTPException) as e:
        await review.admin_reopen_review("11111111-2222-3333-4444-555555555555", req, x_admin_secret="x")
    assert e.value.status_code == status
    if status == 409:
        assert e.value.detail["code"] == code and e.value.headers["X-Error-Code"] == code


def test_the_closed_filter():
    params: list = ["t"]
    assert rx.closed_where("all", params) is None and rx.closed_where(None, params) is None and params == ["t"]
    assert rx.closed_where("auto", params) == "rq.reviewed_by = $2" and params[1] == rx.ACTOR
    params = ["t"]
    sql = rx.closed_where("yesterday", params, now=NOW)
    assert sql == "rq.reviewed_by = $2 AND rq.reviewed_at >= $3 AND rq.reviewed_at < $4"
    ict = timezone(timedelta(hours=7))
    assert params[2:] == [datetime(2026, 12, 10, tzinfo=ict), datetime(2026, 12, 11, tzinfo=ict)]
    with pytest.raises(HTTPException) as e:
        review._check_review_queue_filters("dismissed", "all", None, closed="soon")
    assert e.value.status_code == 422
    where, _p, _fw, _fp = review._review_queue_where(review._REVIEW_TENANT_ID, status="dismissed", closed="auto")
    assert where[-1].startswith("rq.reviewed_by = $")


@pytest.mark.asyncio
async def test_the_tick_is_queued_when_only_the_close_is_on(monkeypatch):
    called = AsyncMock(return_value=("job-1", True, "k"))
    monkeypatch.setattr(job, "enqueue_daily", called)
    monkeypatch.setattr(ra, "auto_assign", lambda: False)
    monkeypatch.setattr(ra, "reminders_enabled", lambda: False)
    monkeypatch.setattr(rx, "expire_days", lambda: 0)
    out: dict = {}
    await job.tick_part(object(), {job.KIND: object()}, NOW, out)
    assert out == {}
    monkeypatch.setattr(rx, "expire_days", lambda: 14)
    await job.tick_part(object(), {job.KIND: object()}, NOW, out)
    assert out == {job.KIND: {"job_id": "job-1", "key": "k"}}


@pytest.mark.asyncio
@pytest.mark.parametrize("role,owner,days,count,expected", [
    ("admin", False, 14, 2, {"count": 2, "href": "/admin/review?closed=yesterday&status=dismissed"}),
    ("admin", False, 14, 0, {"count": 0, "href": "/admin/review?closed=yesterday&status=dismissed"}),
    ("admin", False, 0, 0, None),                       # the close is off and nothing closed: no line
    ("admin", False, 0, 1, {"count": 1, "href": "/admin/review?closed=yesterday&status=dismissed"}),
    ("admin", True, 14, 2, None),                       # the business owner gets nothing from the close
    ("content_lead", False, 14, 2, None),               # the tech lead's line: administrators only
])
async def test_todays_closed_automatically_line(monkeypatch, role, owner, days, count, expected):
    summary = AsyncMock(return_value={"count": count})
    monkeypatch.setattr(review, "review_queue_summary", summary)
    monkeypatch.setattr(rx, "expire_days", lambda: days)
    viewer = admin_my_work.Viewer(role=role, perms=frozenset(), is_business_owner=owner)
    assert await admin_my_work.closed_automatically(object(), viewer) == expected
    if expected is not None:
        assert summary.await_args.kwargs == {"status": "dismissed", "closed": "yesterday"}
