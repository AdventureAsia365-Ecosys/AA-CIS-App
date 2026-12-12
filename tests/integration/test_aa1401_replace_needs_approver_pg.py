"""AA-1401 — Duplicate Review: Replace / Update of a published tour waits for an approver, on real Postgres.

The content writer (a custom role without content.publish) is refused 403 ``approval_required`` on a key that was ever
published and nothing changes (Master, liveness, lifecycle events, pending reviews, the staging row); Keep both stays
hers. On a key never published, a pending review row an S1 run held for approval refuses the replace too
(``held_for_approval``). An approver replaces as before, the lifecycle event names them, and Set active undoes it. The
staging list's ``replace_needs_approver`` follows the same rule. Seeds and fixtures: test_aa986_l2_tour_lifecycle.py
(each test runs in one transaction that is rolled back). Invented names only.
"""
import os
import sys

import pytest
from fastapi import HTTPException
from unittest.mock import patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.insert(0, os.path.dirname(__file__))
from test_aa986_l2_tour_lifecycle import (  # noqa: E402,F401  (conn + the autouse secret fixture)
    BATCH_ID, SECRET, _events, _master, _req, _review, _secret_and_no_recompute, _staging, _state, _tour, conn)


def _as(monkeypatch, role, perms):
    from api.core.staff_authz import StaffPrincipal
    from api.routers.admin_pipeline import _publish
    monkeypatch.setattr(_publish, "_principal", lambda _r: StaffPrincipal(kind="staff", role=role, auth="cognito",
                                                                          perms=frozenset(perms)))


def _as_writer(monkeypatch):
    _as(monkeypatch, "custom_content_writer", {"content.read", "content.write", "review.act"})


async def _listed(conn, sid):
    from api.routers.admin_pipeline import list_upload_staging
    listed = await list_upload_staging(BATCH_ID, _req(conn), x_admin_secret=SECRET)
    return next(i for i in listed["items"] if i["staging_id"] == sid)


@pytest.mark.asyncio
async def test_aa1401_the_writer_cannot_replace_a_published_tour_and_nothing_changes(conn, monkeypatch):
    from api.routers.admin_pipeline import DecideRequest, _publish, decide_staging
    _as_writer(monkeypatch)
    t = await _tour(conn, "w1401")
    rq = await _review(conn, t.tour)
    sid = await _staging(conn, t)
    with patch("api.routers.admin_pipeline.verify_admin_secret", lambda s: None):
        item = await _listed(conn, sid)
        assert item["matched_published"] is True and item["replace_needs_approver"] is True
        for decision in ("replace", "update"):
            with pytest.raises(HTTPException) as e:
                await decide_staging(sid, DecideRequest(decision=decision), _req(conn), x_admin_secret=SECRET,
                                     x_admin_user_id=None)
            assert e.value.status_code == 403
            assert e.value.detail == {"code": "approval_required", "message": _publish.LIVE_REPLACE_APPROVAL_MESSAGE}
        assert await _master(conn, t.tour) == ("active", None)
        assert await _state(conn, t) == ("served", None)
        assert await _events(conn, t) == []
        assert await conn.fetchval("SELECT review_status::text FROM silver_aa_internal.review_queue WHERE id = $1",
                                   rq) == "pending"
        assert await conn.fetchval("SELECT decision FROM silver_aa_internal.upload_staging WHERE id = $1::uuid",
                                   sid) == "pending"
        out = await decide_staging(sid, DecideRequest(decision="keep_both"), _req(conn), x_admin_secret=SECRET,
                                   x_admin_user_id=None)     # her path: an extra version, nothing live changes
    assert out["committed"] is True
    assert await _master(conn, t.tour) == ("active", None) and await _state(conn, t) == ("served", None)


@pytest.mark.asyncio
async def test_aa1401_the_writer_cannot_replace_a_key_holding_a_row_for_an_approver(conn, monkeypatch):
    from api.routers.admin_pipeline import DecideRequest, _publish, decide_staging
    from api.services.content_publish_gate import HELD_SUMMARY
    _as_writer(monkeypatch)
    t = await _tour(conn, "h1401", master=None)
    rq = await _review(conn, t.tour)
    sid = await _staging(conn, t)
    with patch("api.routers.admin_pipeline.verify_admin_secret", lambda s: None):
        item = await _listed(conn, sid)
        assert item["matched_published"] is False and item["replace_needs_approver"] is False
        await conn.execute("UPDATE silver_aa_internal.review_queue SET failure_summary = $2 WHERE id = $1",
                           rq, f"POLICY_REVIEW x; {HELD_SUMMARY}")
        item = await _listed(conn, sid)
        assert item["matched_published"] is False and item["replace_needs_approver"] is True
        with pytest.raises(HTTPException) as e:
            await decide_staging(sid, DecideRequest(decision="replace"), _req(conn), x_admin_secret=SECRET,
                                 x_admin_user_id=None)
    assert e.value.status_code == 403
    assert e.value.detail == {"code": "held_for_approval", "message": _publish.HELD_REPLACE_APPROVAL_MESSAGE}
    assert await conn.fetchval("SELECT review_status::text FROM silver_aa_internal.review_queue WHERE id = $1",
                               rq) == "pending"


@pytest.mark.asyncio
async def test_aa1401_an_approver_replaces_and_set_active_undoes_it(conn, monkeypatch):
    from api.core.staff_authz import ROLE_PERMS
    from api.routers.admin_pipeline import DecideRequest, decide_staging, set_tour_active
    _as(monkeypatch, "content_lead", ROLE_PERMS["content_lead"])
    t = await _tour(conn, "a1401")
    sid = await _staging(conn, t)
    with patch("api.routers.admin_pipeline.verify_admin_secret", lambda s: None):
        assert (await _listed(conn, sid))["replace_needs_approver"] is False
        out = await decide_staging(sid, DecideRequest(decision="replace"), _req(conn), x_admin_secret=SECRET,
                                   x_admin_user_id="lead-1401")
        assert await _master(conn, t.tour) == ("inactive", "superseded")
        assert await conn.fetchval("SELECT actor FROM gold_aa_internal.tour_lifecycle_event WHERE source_id = $1 "
                                   "AND event = 'superseded'", t.group) == "lead-1401"
        await set_tour_active(t.tour, _req(conn), x_admin_secret=SECRET, x_admin_user_id="lead-1401")
    assert out["new_tour_id"] != t.tour
    assert await _master(conn, t.tour) == ("active", None)
    assert await _state(conn, t) == ("served", None)
