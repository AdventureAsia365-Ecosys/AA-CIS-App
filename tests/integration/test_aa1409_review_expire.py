"""AA-1409 (S311) — the daily close of older Review Queue versions once a newer version of the tour is live, on real
Postgres (conftest replays every migration).

An older pending row on an active tour, older than the threshold, closes as ``dismissed`` with the system actor and
the note, and one ``review.expired`` audit row (rule version, threshold, live Master, age); no writing signal and no
decision-log row are written. Every excluded kind stays pending: a held rewrite, a policy review, a row on a
policy_hold / inactive tour, a row newer than the live Master, a row with an open human draft, a row younger than the
threshold. A tenant T2 row has no S1 version, which this replay's review_queue cannot store; the SQL guard
``generated_content_id IS NOT NULL`` is pinned by the unit test. The dry run (0) counts and changes nothing. In the
same tick the closed row is never assigned or reminded, and the business owner gets no bell. The list's ``closed``
filter and Today's admin line count it; an administrator reopens it (``review.reopened``) and the pass leaves it
alone after that; reopen refuses a tour that is no longer active and a tour with a newer pending row. Each test runs
in one transaction that is rolled back. Invented names and places only.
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
from api.services.content_publish_gate import HELD_SUMMARY  # noqa: E402
from services.quality import policy_review, review_expire as rx  # noqa: E402
from services.quality import review_assignment as ra  # noqa: E402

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
        await c.execute("UPDATE silver_aa_internal.review_queue SET review_status = 'dismissed' "
                        "WHERE review_status = 'pending'")
        await c.execute("UPDATE shared.admin_users SET is_active = false, is_business_owner = false")
        yield c
    finally:
        await tr.rollback()
        await c.close()


def _req(conn):
    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(pool=_OneConnPool(conn))), headers={})


async def _version(conn, tour, num, *, status="approved", origin=None, parent=None) -> str:
    return str(await conn.fetchval(
        "INSERT INTO silver_aa_internal.generated_content (tour_id, tenant_id, version_num, aa_name, aa_summary, "
        "aa_highlights, status, origin, parent_version_num) VALUES ($1, $2, $3, 'Quillmere Ridge', "
        "'Three days in the hills', '[]'::jsonb, $4::content_status_enum, $5, $6) RETURNING id",
        tour, MASTER, num, status, origin, parent))


async def _tour(conn, *, master_status="active", reason=None, row_version=1, master_version=3, live_days=30,
                row_days=40, summary="LOW_SCORE", policy=False, draft_on_row=False) -> dict:
    """A tour with a live Master at ``master_version`` (live ``live_days`` ago) and one pending row of
    ``row_version`` (queued ``row_days`` ago)."""
    tour = uuid.uuid4()
    await conn.execute(
        "INSERT INTO silver_aa_internal.raw_tours (tour_id, tenant_id, batch_id, src_name, country, duration, "
        "src_itineraries) VALUES ($1, $2, $3, 'Quillmere Ridge 3D', 'Thailand', '3 days', 'Day 1: Arrive in "
        "Quillmere. Day 2: Walk the Brannoch forest trail.')", tour, MASTER, BATCH_ID)
    row_gc = await _version(conn, tour, row_version, status="hitl")
    live_gc = await _version(conn, tour, master_version) if master_version != row_version else row_gc
    live_at = NOW - timedelta(days=live_days)
    await conn.execute(
        "INSERT INTO gold_aa_internal.published_tours (tour_id, generated_content_id, tenant_id, aa_name, aa_summary, "
        "aa_highlights, master_status, master_status_reason, published_at, updated_at) VALUES ($1, $2::uuid, $3, "
        "'Quillmere Ridge', 'Three days', '[]'::jsonb, $4, $5, $6, $6)",
        tour, live_gc, MASTER, master_status, reason, live_at)
    if draft_on_row:
        await _version(conn, tour, 9, status="draft", origin="human", parent=row_version)
    detail = policy_review.detail([]) if policy else None
    rid = str(await conn.fetchval(
        "INSERT INTO silver_aa_internal.review_queue (tour_id, generated_content_id, tenant_id, failure_summary, "
        "score_overall, review_status, escalate_detail, created_at) VALUES ($1, $2::uuid, $3, $4, 4.0, 'pending', "
        "$5::jsonb, $6) RETURNING id", tour, row_gc, MASTER, policy_review.summary() if policy else summary,
        json.dumps(detail) if detail else None, NOW - timedelta(days=row_days)))
    return {"tour": str(tour), "rid": rid, "live_gc": live_gc}


async def _status(conn, rid):
    return await conn.fetchrow("SELECT review_status::text AS st, reviewed_by, reviewer_notes, assigned_to "
                               "FROM silver_aa_internal.review_queue WHERE id = $1::uuid", rid)


async def _count(conn, table):
    return await conn.fetchval(f"SELECT count(*) FROM {table}")


@pytest.mark.asyncio
async def test_an_older_version_closes_and_every_excluded_kind_stays_pending(conn):
    old = await _tour(conn)
    keep = {
        "held rewrite": await _tour(conn, summary=HELD_SUMMARY),
        "policy review": await _tour(conn, policy=True),
        "policy_hold tour": await _tour(conn, master_status="inactive", reason="policy_hold"),
        "inactive tour": await _tour(conn, master_status="inactive", reason="staff_deactivated"),
        "newer than the Master": await _tour(conn, row_version=4),
        "open human draft": await _tour(conn, draft_on_row=True),
        "younger than the threshold": await _tour(conn, live_days=2, row_days=2),
    }
    signals, decisions = await _count(conn, "shared.writing_signal"), await _count(conn, "shared.decision_log")

    dry = await rx.expire_pass(conn, NOW, days=0)
    assert dry["dry_run"] and dry["would_close"] == 2       # the old row and the young one (any age at 0)
    assert (await _status(conn, old["rid"]))["st"] == "pending"

    out = await rx.expire_pass(conn, NOW, days=14)
    assert out["review_ids"] == [old["rid"]]
    row = await _status(conn, old["rid"])
    assert row["st"] == "dismissed" and row["reviewed_by"] == "system:auto/review_expire_live"
    assert row["reviewer_notes"].startswith("Closed automatically: tour live since ")
    for kind, t in keep.items():
        assert (await _status(conn, t["rid"]))["st"] == "pending", kind
    audit = await conn.fetchrow("SELECT actor, details FROM acp_shared.audit_log WHERE action = 'review.expired' "
                                "AND resource_id = $1", old["rid"])
    d = json.loads(audit["details"])
    assert audit["actor"] == "system:auto/review_expire_live"
    assert (d["rule"], d["threshold_days"], d["master_version_id"], d["master_version_num"], d["row_version_num"]) == (
        "rule@v1", 14, old["live_gc"], 3, 1)
    assert d["age_days"] == 30
    # not a human judgement: no writing signal and no decision-log row
    assert await _count(conn, "shared.writing_signal") == signals
    assert await _count(conn, "shared.decision_log") == decisions


@pytest.mark.asyncio
async def test_the_closed_row_is_never_assigned_or_reminded_in_the_same_tick(conn, monkeypatch):
    owner = str(await conn.fetchval(
        "INSERT INTO shared.admin_users (username, role, is_active, display_name, is_business_owner) "
        "VALUES ($1, 'admin', true, 'Ilse Varrow', true) RETURNING id", f"zz1409-{uuid.uuid4().hex[:8]}"))
    old = await _tour(conn)
    monkeypatch.setattr(rx, "expire_days", lambda: 14)
    bells = await conn.fetchval("SELECT count(*) FROM shared.notifications")
    out = await ra.daily_pass(_OneConnPool(conn), now=NOW)
    assert out["expire"]["closed"] == 1 and out["assigned"] == 0
    row = await _status(conn, old["rid"])
    assert row["st"] == "dismissed" and row["assigned_to"] is None
    # no reminder (nothing open) and no other bell for the business owner
    assert await conn.fetchval("SELECT count(*) FROM shared.notifications") == bells
    assert await conn.fetchval("SELECT count(*) FROM shared.notifications WHERE entity_id = $1", owner) == 0


@pytest.mark.asyncio
async def test_the_list_filter_today_line_and_reopen(conn, monkeypatch):
    monkeypatch.setattr(admin_pipeline, "verify_admin_secret", lambda _s: None)
    old = await _tour(conn)
    await rx.expire_pass(conn, NOW, days=14)
    page = await admin_pipeline.admin_review_queue(_req(conn), x_admin_secret="x", status="dismissed", closed="auto")
    assert [r["id"] for r in page["data"]] == [old["rid"]] and page["data"][0]["closed_automatically"] is True
    # Today's admin line counts the rows closed yesterday (ICT): this one closed today, so 0 (and no line while the
    # close is off); moved a day back, 1. Never for the business owner, never for another role.
    viewer = admin_my_work.Viewer(role="admin", perms=frozenset())
    monkeypatch.setattr(rx, "expire_days", lambda: 0)
    assert await admin_my_work.closed_automatically(conn, viewer) is None
    monkeypatch.setattr(rx, "expire_days", lambda: 14)
    assert (await admin_my_work.closed_automatically(conn, viewer))["count"] == 0
    await conn.execute("UPDATE silver_aa_internal.review_queue SET reviewed_at = reviewed_at - interval '1 day' "
                       "WHERE id = $1::uuid", old["rid"])
    assert await admin_my_work.closed_automatically(conn, viewer) == {
        "count": 1, "href": "/admin/review?closed=yesterday&status=dismissed"}
    monkeypatch.setattr(rx, "expire_days", lambda: 0)
    assert (await admin_my_work.closed_automatically(conn, viewer))["count"] == 1   # something closed: still shown
    owner = admin_my_work.Viewer(role="admin", perms=frozenset(), is_business_owner=True)
    assert await admin_my_work.closed_automatically(conn, owner) is None
    assert await admin_my_work.closed_automatically(conn, admin_my_work.Viewer(role="content_lead",
                                                                               perms=frozenset())) is None
    yesterday = await admin_pipeline.admin_review_queue(_req(conn), x_admin_secret="x", status="dismissed",
                                                        closed="yesterday")
    assert yesterday["pagination"]["total"] == 1

    assert await rx.reopen(conn, old["rid"], actor="admin:zz-1409") == {"status": "pending", "review_id": old["rid"]}
    row = await _status(conn, old["rid"])
    assert row["st"] == "pending" and row["reviewed_by"] is None and row["reviewer_notes"].endswith(rx.REOPEN_NOTE)
    assert await conn.fetchval("SELECT count(*) FROM acp_shared.audit_log WHERE action = 'review.reopened' "
                               "AND resource_id = $1", old["rid"]) == 1
    # a person kept it: the pass leaves it alone from now on
    assert (await rx.expire_pass(conn, NOW, days=14))["closed"] == 0
    assert (await _status(conn, old["rid"]))["st"] == "pending"


@pytest.mark.asyncio
async def test_reopen_refuses_an_inactive_tour_and_a_newer_pending_row(conn):
    a, b = await _tour(conn), await _tour(conn)
    await rx.expire_pass(conn, NOW, days=14)
    await conn.execute("UPDATE gold_aa_internal.published_tours SET master_status = 'inactive', "
                       "master_status_reason = 'staff_deactivated' WHERE tour_id = $1::uuid", a["tour"])
    with pytest.raises(rx.ReopenRefused) as e:
        await rx.reopen(conn, a["rid"], actor="admin:zz-1409")
    assert e.value.code == rx.TOUR_NOT_ACTIVE
    newer = await _version(conn, uuid.UUID(b["tour"]), 5, status="hitl")
    await conn.execute("INSERT INTO silver_aa_internal.review_queue (tour_id, generated_content_id, tenant_id, "
                       "failure_summary, review_status) VALUES ($1::uuid, $2::uuid, $3, 'LOW_SCORE', 'pending')",
                       b["tour"], newer, MASTER)
    with pytest.raises(rx.ReopenRefused) as e:
        await rx.reopen(conn, b["rid"], actor="admin:zz-1409")
    assert e.value.code == rx.NEWER_PENDING
    assert (await _status(conn, b["rid"]))["st"] == "dismissed"
