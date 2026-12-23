"""AA-1393 (S308) — every person-triggered publish route refuses the "Content writer" custom role, switch off.

The role holds ``review.act`` (it labels, rejects and dismisses in the Review Queue), which the route policy accepts on
the publish routes; the publish gate (api/routers/admin_pipeline/_publish.py) is what refuses it. This file calls each
handler as that role with the two-person switch OFF (today's Dev state) and expects 403 ``approval_required`` before
any write, so a refactor that drops the gate from one route turns red:

- POST /admin/tours/{id}/versions/{n}/promote, /admin/tours/{id}/draft/publish, /admin/tours/{id}/fact-draft/publish,
  /admin/review-queue/{id}/publish, /admin/review-queue/{id}/approve and /v1/pipeline/review-queue/{id}/approve.

It also checks that the role never dismisses or supersedes a Review Queue row its held S1 run created (403
``held_for_approval``), while an approver still may. The principal is patched (a verified custom session); the gate,
its switch read and the handlers are the real code. No DB: a fake connection that refuses every write; invented ids.
"""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

from api.core.staff_authz import StaffPrincipal
from api.routers import admin
from api.routers.admin_pipeline import _publish, drafts, fact_drafts, review, review_days, versions
from api.services import content_publish_gate as gate

SECRET = "zz-aa1393-secret"
TOUR = "00000000-0000-4000-8000-000000001393"
REVIEW = "00000000-0000-4000-8000-0000000013a3"
WRITER = StaffPrincipal(kind="staff", role="custom_content_writer", auth="cognito",
                        perms=frozenset({"content.read", "content.write", "review.act"}))
LEAD = StaffPrincipal(kind="staff", role="content_lead", auth="cognito",
                      perms=frozenset({"content.read", "content.write", "review.act", "content.publish"}))
DRAFT = {"id": "00000000-0000-4000-8000-0000000013d1", "version_num": 4, "parent_version_num": 3,
         "edit_diff": None, "author_id": None, "reviewed_by": None}


class _Conn:
    """Answers the reads before the gate; any write fails the test (the refusal comes first)."""

    def __init__(self, *, row=None, val=None):
        self.row, self.val = row, val

    async def fetchrow(self, *a, **k):
        return self.row

    async def fetchval(self, *a, **k):
        return self.val

    async def fetch(self, *a, **k):
        return []

    async def execute(self, sql, *a, **k):
        raise AssertionError(f"a write before the refusal: {sql.strip()[:60]}")

    @asynccontextmanager
    async def transaction(self):
        yield


class _Pool:
    def __init__(self, conn):
        self.conn = conn

    @asynccontextmanager
    async def acquire(self, timeout=None):
        yield self.conn


def _request(conn):
    return SimpleNamespace(headers={"x-admin-role": "content"}, state=SimpleNamespace(),
                           app=SimpleNamespace(state=SimpleNamespace(pool=_Pool(conn))))


@pytest.fixture
def as_role(monkeypatch):
    """Switch off, the admin secret known, the principal patched; returns a setter of the principal."""
    monkeypatch.delenv("ADMIN_SECRET", raising=False)
    monkeypatch.setattr(admin, "ADMIN_SECRET", SECRET)
    monkeypatch.setattr(gate, "switch_on", AsyncMock(return_value=False))
    monkeypatch.setattr(_publish, "request_actor", lambda _r: "admin:zz-1393")

    def _set(principal):
        monkeypatch.setattr(_publish, "_principal", lambda _r: principal)
    _set(WRITER)
    return _set


def _promote(monkeypatch):
    from services.quality import human_attest
    monkeypatch.setattr(human_attest, "cleared_in", AsyncMock(return_value=True))
    monkeypatch.setattr(versions, "facts_editors", AsyncMock(return_value=[]))
    conn = _Conn(row={"id": DRAFT["id"], "status": "approved", "edit_diff": None, "reviewed_by": None})
    return versions.promote_tour_version(TOUR, 3, _request(conn), x_admin_secret=SECRET)


def _draft_publish(monkeypatch):
    monkeypatch.setattr(drafts, "_locked_draft", AsyncMock(return_value=(DRAFT, None)))
    monkeypatch.setattr(drafts, "facts_editors", AsyncMock(return_value=[]))
    return drafts.publish_tour_draft(TOUR, _request(_Conn()), body=None, x_admin_secret=SECRET)


def _fact_draft_publish(monkeypatch):
    monkeypatch.setattr(fact_drafts, "open_fact_draft",
                        AsyncMock(return_value={"after": "{}", "before": "{}", "author": "admin:zz-1", "fields": []}))
    monkeypatch.setattr(fact_drafts, "refuse_hand_made", AsyncMock(return_value=None))
    return fact_drafts.publish_fact_draft(TOUR, _request(_Conn()), x_admin_secret=SECRET, expected_version=None)


def _review_publish(monkeypatch):
    monkeypatch.setattr(drafts, "_locked_draft", AsyncMock(return_value=(DRAFT, None)))
    monkeypatch.setattr(drafts, "facts_editors", AsyncMock(return_value=[]))
    body = drafts.AttestBody(text_sha="0" * 64)
    return review_days.admin_review_publish(REVIEW, _request(_Conn(val=TOUR)), body=body, x_admin_secret=SECRET)


def _admin_approve(monkeypatch):
    return review.admin_approve_review(REVIEW, _request(_Conn()), body=None, x_admin_secret=SECRET)


def _v1_approve(monkeypatch):
    from api.routers import v1_pipeline
    return v1_pipeline.approve_review(REVIEW, _request(_Conn()), tenant=None, body=None)


ROUTES = {
    "promote": _promote, "draft_publish": _draft_publish, "fact_draft_publish": _fact_draft_publish,
    "review_queue_publish": _review_publish, "admin_review_approve": _admin_approve, "v1_review_approve": _v1_approve,
}


@pytest.mark.parametrize("route", sorted(ROUTES))
def test_the_content_writer_is_refused_on_every_publish_route(monkeypatch, as_role, route):
    with pytest.raises(HTTPException) as e:
        asyncio.run(ROUTES[route](monkeypatch))
    assert e.value.status_code == 403, e.value.detail
    assert e.value.headers["X-Error-Code"] == gate.APPROVAL_REQUIRED
    assert e.value.detail["code"] == gate.APPROVAL_REQUIRED


# ── A held Review Queue row: only an approver closes it ────────────────────────────────────────────────────────

class _ReviewConn(_Conn):
    def __init__(self, held: bool):
        super().__init__(val=held)
        self.closed = []

    async def execute(self, sql, *a, **k):
        self.closed.append(sql)
        return "UPDATE 1"


CLOSERS = {
    "dismiss": lambda req: review.admin_dismiss_review(REVIEW, req, body=None, x_admin_secret=SECRET,
                                                       x_admin_user_id=None),
    "supersede": lambda req: review.admin_supersede_review(REVIEW, req, x_admin_secret=SECRET),
}


@pytest.mark.parametrize("action", sorted(CLOSERS))
def test_the_content_writer_never_closes_a_held_row(monkeypatch, as_role, action):
    conn = _ReviewConn(held=True)
    with pytest.raises(HTTPException) as e:
        asyncio.run(CLOSERS[action](_request(conn)))
    assert e.value.status_code == 403 and e.value.headers["X-Error-Code"] == gate.HELD_FOR_APPROVAL
    assert conn.closed == []


@pytest.mark.parametrize("action", sorted(CLOSERS))
def test_the_content_writer_still_closes_a_row_that_is_not_held(monkeypatch, as_role, action):
    monkeypatch.setattr(review, "_record_review_reason", AsyncMock())
    conn = _ReviewConn(held=False)
    asyncio.run(CLOSERS[action](_request(conn)))
    assert len(conn.closed) == 1


@pytest.mark.parametrize("action", sorted(CLOSERS))
def test_an_approver_closes_a_held_row_without_the_held_read(monkeypatch, as_role, action):
    as_role(LEAD)
    monkeypatch.setattr(review, "_record_review_reason", AsyncMock())

    class _NoHeldRead(_ReviewConn):
        async def fetchval(self, *a, **k):
            raise AssertionError("no held read for a role that may publish")

    conn = _NoHeldRead(held=True)
    asyncio.run(CLOSERS[action](_request(conn)))
    assert len(conn.closed) == 1


class _SummaryConn(_ReviewConn):
    """The row holds ``summary``; the held read answers the way its SQL does (one of the text[] summaries in it)."""

    def __init__(self, summary: str):
        super().__init__(held=False)
        self.summary = summary

    async def fetchval(self, sql, review_id, summaries, *a, **k):
        assert "unnest($2::text[])" in sql and isinstance(summaries, list)
        return any(s in self.summary for s in summaries)


HOLD_SUMMARIES = ["held_pilot", "held_wave_sample", "held_run_sample"]


def _hold_summary(name: str) -> str:
    from services.quality import publish_sample as ps
    return {"held_pilot": ps.SUMMARY[ps.PILOT], "held_wave_sample": ps.SUMMARY[ps.WAVE],
            "held_run_sample": ps.SUMMARY[ps.RUN]}[name]


@pytest.mark.parametrize("action", sorted(CLOSERS))
@pytest.mark.parametrize("hold", HOLD_SUMMARIES)
def test_the_content_writer_never_closes_a_pilot_or_sample_hold(monkeypatch, as_role, action, hold):
    """AA-1468: a pilot or sample hold of the cheap publish gate waits for an approver like a staff-role hold, so the
    role being sampled cannot dismiss or supersede its own spot check (a policy review may prefix the summary)."""
    conn = _SummaryConn(f"POLICY_REVIEW zz: x; {_hold_summary(hold)}")
    with pytest.raises(HTTPException) as e:
        asyncio.run(CLOSERS[action](_request(conn)))
    assert e.value.status_code == 403 and e.value.headers["X-Error-Code"] == gate.HELD_FOR_APPROVAL
    assert conn.closed == []


@pytest.mark.parametrize("hold", HOLD_SUMMARIES)
def test_the_ui_flags_a_pilot_or_sample_hold(hold):
    assert review.is_held_summary(_hold_summary(hold)) is True


def test_the_held_read_matches_the_summary_the_engine_writes():
    from api.routers.admin_pipeline import _engine
    assert _engine.HELD_FOR_APPROVAL_SUMMARY == gate.HELD_SUMMARY
    assert "strpos(" in _publish._HELD_ROW_SQL and "failure_summary" in _publish._HELD_ROW_SQL
    assert gate.HELD_FOR_APPROVAL in gate.MESSAGES
