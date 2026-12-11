"""AA-1404 (S311) — the elephant-riding policy reviews stay with the business owner, with no due date and no reminder,
on real Postgres (conftest replays every migration).

The daily Review Queue pass: takes its own earlier assignment off a pending policy review (one ``review.unassigned``
audit row, actor ``system:auto_assign``, reason ``policy_hold``), keeps an assignment a person made, never assigns a
policy review again and leaves it out of the reminder digest; "Assign unassigned" in the ``all`` view skips the policy
reviews while the ``elephant_riding`` view and an explicit id still assign them (the undo); the controls stay: a staff
role without ``content.publish`` that approves a policy review gets 403 ``approval_required`` and the Master stays
``inactive / policy_hold``. Each test runs in one transaction that is rolled back. Invented names and places only.
"""
import json
import os
import sys
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import asyncpg
import pytest
import pytest_asyncio
from fastapi import HTTPException

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402

from api.routers import admin_pipeline  # noqa: E402
from api.routers.admin_pipeline import review_assign  # noqa: E402
from services import tour_lifecycle as tl  # noqa: E402
from services.quality import review_assignment as ra  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
MASTER = "00000000-0000-0000-0000-000000000001"
BATCH_ID = "00000000-0000-0000-0000-000000000002"
RIDE_SOURCE = "Day 1: Arrive in Quillmere. Day 2: Ride an elephant through the Brannoch forest, then lunch."
RIDE_PAGE = '["Morning elephant ride along the Brannoch river"]'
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


async def _staff(conn, name: str, role: str = "content", *, business_owner=False) -> str:
    return str(await conn.fetchval(
        "INSERT INTO shared.admin_users (username, role, is_active, display_name, is_owner, is_business_owner) "
        "VALUES ($1, $2::shared.admin_role, true, $3, false, $4) RETURNING id",
        f"zz1404-{uuid.uuid4().hex[:8]}", role, name, business_owner))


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


@pytest.fixture
def no_secret(monkeypatch):
    monkeypatch.setattr(admin_pipeline, "verify_admin_secret", lambda _s: None)
    return monkeypatch


@pytest.mark.asyncio
async def test_the_daily_pass_releases_its_own_policy_assignments_and_keeps_a_persons(conn):
    owner = await _staff(conn, "Ilse Varrow", "admin", business_owner=True)
    _t1, by_pass = await _policy_row(conn)
    _t2, by_hand = await _policy_row(conn)
    plain = await _plain_row(conn)
    await _assign(conn, by_pass, owner, ra.AUTO_ACTOR)          # the old pass put it on her list, late
    await _assign(conn, by_hand, owner, f"admin:{owner}")       # she took this one herself

    out = await ra.daily_pass(_OneConnPool(conn), now=NOW)
    assert out["policy_released"] == 1
    released = await _assignment(conn, by_pass)
    assert (released["t"], released["b"], released["due_at"]) == (None, None, None)
    kept = await _assignment(conn, by_hand)
    assert (kept["t"], kept["b"]) == (owner, f"admin:{owner}")
    # the plain row is auto-assigned; no policy review is
    assert out["assigned"] == 1 and (await _assignment(conn, plain))["t"] == owner
    assert (await _assignment(conn, by_pass))["t"] is None
    audit = await conn.fetchrow("SELECT actor, details FROM acp_shared.audit_log WHERE action = 'review.unassigned' "
                                "AND details->'review_ids' ? $1", by_pass)
    details = json.loads(audit["details"])
    assert audit["actor"] == "system:auto_assign"
    assert details == {"reason": "policy_hold", "review_ids": [by_pass], "count": 1}
    # the digest counts the plain row only: the hand-assigned (late) policy review is never reminded
    bell = await conn.fetchrow("SELECT payload FROM shared.notifications "
                               "WHERE event_type = 'review.assignment.reminder' AND entity_id = $1", owner)
    payload = json.loads(bell["payload"])
    assert (payload["open"], payload["late"]) == (1, 0)
    # a second pass releases nothing and writes no second audit row
    again = await ra.daily_pass(_OneConnPool(conn), now=NOW)
    assert again["policy_released"] == 0 and again["assigned"] == 0
    assert await conn.fetchval("SELECT count(*) FROM acp_shared.audit_log WHERE action = 'review.unassigned' "
                               "AND details->'review_ids' ? $1", by_pass) == 1


@pytest.mark.asyncio
async def test_the_release_runs_with_auto_assign_and_reminders_off(conn, monkeypatch):
    owner = await _staff(conn, "Ilse Varrow", "admin", business_owner=True)
    _t, rid = await _policy_row(conn)
    await _assign(conn, rid, owner, ra.AUTO_ACTOR)
    monkeypatch.setattr(ra, "auto_assign", lambda: False)
    monkeypatch.setattr(ra, "reminders_enabled", lambda: False)
    out = await ra.daily_pass(_OneConnPool(conn), now=NOW)
    assert out["policy_released"] == 1 and (await _assignment(conn, rid))["t"] is None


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
