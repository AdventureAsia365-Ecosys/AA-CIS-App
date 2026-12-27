"""AA-1410 follow-up (S312) — "would have published" rows: one expression, the Today watch tile, the batch approve.

Covers, without a database:
- ``s1_custom_role_auto.would_publish_sql``: a pending row, the shadow decision ``would_publish`` for the row's own
  version, no edit of that version since; the Review Queue filter adds exactly it;
- Today's ``s1_decided_for_you``: watch, never counted, for a viewer who may publish tour content; hidden for the
  content writer (a custom role without content.publish);
- POST /admin/review-queue/approve-batch: a role whose approval goes to someone else is refused once, before any row;
  a row that is not a current "would have published" row answers ``not_would_publish`` and is never approved; each
  eligible row goes through the one approve route (its refusal answered, the others go on); one audit row.
Postgres: tests/integration/test_aa1410_would_publish_pg.py. Invented ids only.
"""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from api.core.staff_authz import ROLE_PERMS
from api.routers import admin, admin_my_work as mw
from api.routers.admin_pipeline import review, review_batch
from api.services import content_publish_gate as gate
from services.content_generation import s1_custom_role_auto as auto

WRITER_PERMS = frozenset({"content.read", "content.write", "review.act", "photos.write"})
ROW_A = "00000000-0000-4000-8000-00000000a141"
ROW_B = "00000000-0000-4000-8000-00000000a142"
ROW_C = "00000000-0000-4000-8000-00000000a143"


def test_one_expression_means_a_current_would_publish_decision():
    sql = " ".join(auto.would_publish_sql("rq").split())
    assert "rq.review_status = 'pending'" in sql
    assert f"wp.action = '{auto.ACTION}'" in sql and "wp.resource_type = 'review_queue'" in sql
    assert "wp.resource_id = rq.id::text" in sql
    assert f"wp.details ->> 'decision' = '{auto.WOULD_PUBLISH}'" in sql
    assert "wp.details ->> 'version_id' = rq.generated_content_id::text" in sql
    assert "wg.edited_at > wp.created_at" in sql and "NOT EXISTS" in sql


def test_the_review_filter_adds_exactly_that_expression():
    plain, _p, _fw, _fp = review._review_queue_where(review._REVIEW_TENANT_ID)
    with_filter, _p2, facet_where, _fp2 = review._review_queue_where(review._REVIEW_TENANT_ID, would_publish=True)
    assert with_filter == [*plain, auto.would_publish_sql("rq")]
    assert auto.would_publish_sql("rq") not in facet_where   # the facet counts every row of the status
    from_where, _ = review.review_queue_from(would_publish=True)
    assert auto.would_publish_sql("rq") in from_where


def test_the_today_tile_is_watch_for_an_approver_and_hidden_for_the_writer():
    admin_tiles = {t.key: t for t in mw.tiles_for(frozenset(ROLE_PERMS["admin"]), "admin")}
    tile = admin_tiles["s1_decided_for_you"]
    assert tile.group == mw.WATCH and tile.counts_toward_total is False
    assert tile.filter == {"would_publish": "1"} and tile.path == "/admin/review"
    writer = {t.key for t in mw.tiles_for(WRITER_PERMS, "custom_content_writer")}
    assert "s1_decided_for_you" not in writer


def test_the_tile_counts_the_review_page_with_the_filter(monkeypatch):
    seen = {}

    async def summary(conn, **kw):
        seen.update(kw)
        return {"count": 3, "oldest_at": None}

    monkeypatch.setattr(review, "review_queue_summary", summary)
    got = asyncio.run(mw._s1_decided_for_you(None, mw.Viewer(role="admin", perms=frozenset())))
    assert got["count"] == 3 and seen == {"status": "pending", "would_publish": True}


# ── the batch approve ───────────────────────────────────────────────────────────────────────────────────────────────


class _Conn:
    def __init__(self, eligible):
        self.eligible = eligible
        self.audits: list = []

    async def fetch(self, sql, ids, tenant):
        assert auto.would_publish_sql("rq") in sql
        return [{"id": i} for i in ids if i in self.eligible]


@pytest.fixture
def batch(monkeypatch):
    monkeypatch.setattr(admin, "ADMIN_SECRET", "zz-aa1410")
    approved: list = []
    refusal = {"code": None}
    not_live: set = set()

    async def publish_refusal_of(conn, request, *, editors=()):
        return refusal["code"]

    async def approve(review_id, request, body, secret):
        if review_id == ROW_B:
            raise HTTPException(status_code=409, headers={"X-Error-Code": "approve_blocked"},
                                detail={"code": "approve_blocked", "message": "A check failed"})
        approved.append(review_id)
        return {"status": "approved", "exported": review_id not in not_live}

    async def audit(conn, **kw):
        conn.audits.append(kw)

    monkeypatch.setattr(review_batch, "publish_refusal_of", publish_refusal_of)
    monkeypatch.setattr(review_batch, "admin_approve_review", approve)
    monkeypatch.setattr(review_batch, "write_audit_log", audit)
    monkeypatch.setattr(review_batch, "request_actor", lambda _r: "admin:approver-1")

    def call(ids, eligible):
        conn = _Conn(set(eligible))

        class _Pool:
            @asynccontextmanager
            async def acquire(self, timeout=None):
                yield conn
        req = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(pool=_Pool())), headers={},
                              state=SimpleNamespace())
        out = asyncio.run(review_batch.admin_approve_review_batch(
            req, review_batch.ApproveBatchBody(review_ids=ids), x_admin_secret="zz-aa1410"))
        return out, conn
    call.approved = approved
    call.refusal = refusal
    call.not_live = not_live
    return call


def test_only_current_would_publish_rows_are_approved_through_the_approve_route(batch):
    out, conn = batch([ROW_A, ROW_B, ROW_C, ROW_A], eligible=[ROW_A, ROW_B])
    assert batch.approved == [ROW_A]
    by_id = {r["review_id"]: r for r in out["results"]}
    assert list(by_id) == [ROW_A, ROW_B, ROW_C]   # duplicates dropped, order kept
    assert by_id[ROW_A]["approved"] is True
    assert by_id[ROW_B]["code"] == "approve_blocked" and by_id[ROW_B]["message"] == "A check failed"
    assert by_id[ROW_C]["code"] == review_batch.NOT_WOULD_PUBLISH
    assert out["approved"] == 1 and out["refused"] == 2 and out["not_live"] == 0
    assert len(conn.audits) == 1
    audit = conn.audits[0]
    assert audit["action"] == "review_queue.batch_approved" and audit["actor"] == "admin:approver-1"
    assert audit["details"]["approved"] == [ROW_A]
    assert audit["details"]["refused"] == {ROW_B: "approve_blocked", ROW_C: review_batch.NOT_WOULD_PUBLISH}


def test_an_approved_row_whose_publish_failed_is_counted_apart(batch):
    batch.not_live.add(ROW_A)
    out, conn = batch([ROW_A], eligible=[ROW_A])
    assert out["approved"] == 1 and out["not_live"] == 1 and out["refused"] == 0
    assert out["results"][0]["approved"] is True and out["results"][0]["exported"] is False
    assert conn.audits[0]["details"]["not_live"] == [ROW_A]


@pytest.mark.parametrize("code", [gate.APPROVAL_REQUIRED, gate.TWO_PERSON_REQUIRED])
def test_a_role_whose_approval_goes_elsewhere_is_refused_before_any_row(batch, code):
    batch.refusal["code"] = code
    with pytest.raises(HTTPException) as exc:
        batch([ROW_A], eligible=[ROW_A])
    assert exc.value.status_code == 403 and exc.value.detail["code"] == code
    assert batch.approved == []


def test_same_person_is_decided_per_row_by_the_approve(batch):
    batch.refusal["code"] = gate.SAME_PERSON   # depends on the row's editors: the approve route decides it
    out, _ = batch([ROW_A], eligible=[ROW_A])
    assert out["approved"] == 1


def test_no_valid_id_is_a_422(batch):
    with pytest.raises(HTTPException) as exc:
        batch(["not-a-row"], eligible=[])
    assert exc.value.status_code == 422


def test_the_batch_is_bounded_by_the_review_page_size():
    with pytest.raises(ValueError):
        review_batch.ApproveBatchBody(review_ids=[ROW_A] * (review._REVIEW_MAX_PAGE_SIZE + 1))
    with pytest.raises(ValueError):
        review_batch.ApproveBatchBody(review_ids=[])


def test_the_batch_route_has_the_approve_capability():
    from api.core.staff_authz import CONTENT_PUBLISH, POLICY, REVIEW_ACT, any_of
    assert POLICY[("POST", "/admin/review-queue/approve-batch")] == any_of(CONTENT_PUBLISH, REVIEW_ACT)
    assert POLICY[("POST", "/admin/review-queue/approve-batch")] == POLICY[
        ("POST", "/admin/review-queue/{review_id}/approve")]


def test_the_batch_never_publishes_on_its_own():
    src = open(review_batch.__file__).read()
    assert "process_export" not in src and "review_status = 'approved'" not in src
    assert "NotificationService" not in src
