"""AA-1404 (S311) — the elephant-riding policy reviews stay out of the Review Queue's auto-assign, reminder digest and
"Assign unassigned" in the ``all`` view, without a database: the daily pass's pending WHERE excludes the policy marker,
the release SQL takes only the pass's own assignment off a pending policy review (never a person's), the release writes
one ``review.unassigned`` audit row with the system actor, and the bulk assign of the ``all`` view asks for the
``none`` view. The flow on Postgres: tests/integration/test_aa1404_policy_rows_out_of_auto_assign.py."""
from __future__ import annotations

from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from api.routers.admin_pipeline import review, review_assign
from services.quality import policy_review
from services.quality import review_assignment as ra


def test_the_daily_pass_pending_where_leaves_the_policy_reviews_out():
    where, params = ra._pending_where()
    assert f"NOT {policy_review.row_is_policy_sql('rq')}" in where
    assert params[0] == ra.MASTER_TENANT
    # the same rows as the page's policy=none view (My work's "ready to review" tile)
    page, page_params, _fw, _fp = review._review_queue_where(ra.MASTER_TENANT, status="pending",
                                                             policy=review.NO_POLICY_FILTER)
    assert where == " AND ".join(page) and params == page_params


def test_the_release_sql_touches_only_the_pass_own_pending_policy_assignments():
    sql = ra._release_policy_sql()
    assert policy_review.row_is_policy_sql("q") in sql
    assert "q.review_status = 'pending'" in sql and "q.assigned_by = $2" in sql and "q.tenant_id = $1::uuid" in sql
    # set back to unassigned: reviewer and due date together (the CIS 533 CHECK ties them)
    assert "SET assigned_to = NULL, assigned_by = NULL, assigned_at = NULL, due_at = NULL" in sql
    assert f"LIMIT {ra.MAX_BULK}" in sql
    assert ra.AUTO_ACTOR == "system:auto_assign"


class _Conn:
    def __init__(self, ids):
        self.fetch = AsyncMock(return_value=[{"id": i} for i in ids])
        self.execute = AsyncMock()

    def transaction(self):
        @asynccontextmanager
        async def tx():
            yield
        return tx()


@pytest.mark.asyncio
async def test_the_release_writes_one_audit_row_with_the_system_actor(monkeypatch):
    from services.acp_shared import audit_log

    audit = AsyncMock()
    monkeypatch.setattr(audit_log, "write_audit_log", audit)
    conn = _Conn(["r1", "r2"])
    assert await ra.release_policy_rows(conn) == ["r1", "r2"]
    assert conn.fetch.await_args.args[1:] == (ra.MASTER_TENANT, ra.AUTO_ACTOR)
    audit.assert_awaited_once()
    kw = audit.await_args.kwargs
    assert kw["actor"] == "system:auto_assign" and kw["action"] == "review.unassigned"
    assert kw["details"] == {"reason": "policy_hold", "review_ids": ["r1", "r2"], "count": 2}
    assert kw["resource_id"] == "bulk"


@pytest.mark.asyncio
async def test_nothing_to_release_writes_no_audit_row(monkeypatch):
    from services.acp_shared import audit_log

    audit = AsyncMock()
    monkeypatch.setattr(audit_log, "write_audit_log", audit)
    assert await ra.release_policy_rows(_Conn([])) == []
    audit.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("policy,expected", [(None, "none"), ("all", "none"), ("none", "none"),
                                             ("elephant_riding", "elephant_riding")])
async def test_assign_unassigned_in_the_all_view_skips_the_policy_reviews(policy, expected):
    conn = SimpleNamespace(fetch=AsyncMock(return_value=[]))
    await review_assign._unassigned_ids(conn, review_assign.AssignBody(all_unassigned=True, policy=policy))
    sql, *params = conn.fetch.await_args.args
    where, expected_params, _fw, _fp = review._review_queue_where(review._REVIEW_TENANT_ID, status="pending",
                                                                  policy=expected, assignee="none")
    assert " AND ".join(where) in sql and params == expected_params
    marker = policy_review.row_is_policy_sql("rq")
    if expected == "none":
        assert f"NOT {marker}" in sql
    else:
        assert marker in sql and f"NOT {marker}" not in sql
