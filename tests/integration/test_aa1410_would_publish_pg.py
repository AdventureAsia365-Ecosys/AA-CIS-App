"""AA-1410 follow-up (S312) — "would have published" rows on real Postgres.

A held S1 run (pending Review Queue row with the held summary) whose shadow decision is ``would_publish`` for the row's
own version is: listed by the Review Queue with ``?would_publish=1`` (flag on the row, facet count), counted by Today's
``s1_decided_for_you`` (= the page total), and taken by the batch approve's eligibility read. A decision for another
version, a ``would_hold`` decision, an edit of the version after the decision and a closed row are not. Runs in one
transaction that is rolled back; invented names and places only.
"""
import os
import sys
import uuid
from contextlib import asynccontextmanager
from types import SimpleNamespace

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.insert(0, os.path.dirname(__file__))
from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402

from api.routers import admin_my_work, admin_pipeline  # noqa: E402
from api.routers.admin_pipeline import review_batch  # noqa: E402
from api.services.content_publish_gate import HELD_SUMMARY  # noqa: E402
from services.content_generation import s1_custom_role_auto as auto  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
MASTER = "00000000-0000-0000-0000-000000000001"
BATCH_ID = "00000000-0000-0000-0000-000000000002"
WRITER = "admin:71410000-0000-4000-8000-0000000000b1"


class _OneConnPool:
    def __init__(self, conn):
        self.conn = conn

    @asynccontextmanager
    async def acquire(self, timeout=None):
        yield self.conn


@pytest_asyncio.fixture
async def conn(monkeypatch):
    monkeypatch.setattr(admin_pipeline, "verify_admin_secret", lambda _s: None)
    c = await asyncpg.connect(DSN)
    tr = c.transaction()
    await tr.start()
    try:
        yield c
    finally:
        await tr.rollback()
        await c.close()


def _req(conn):
    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(pool=_OneConnPool(conn))), headers={},
                           state=SimpleNamespace())


async def _held_run(conn, *, decision=auto.WOULD_PUBLISH, other_version=False) -> tuple[str, str]:
    """A held S1 run: a tour, its version, a pending Review Queue row with the held summary, the shadow decision."""
    tour = uuid.uuid4()
    await conn.execute(
        "INSERT INTO silver_aa_internal.raw_tours (tour_id, tenant_id, batch_id, src_name, country, duration, "
        "src_itineraries) VALUES ($1, $2, $3, 'Orrowin Coast 2D', 'Vietnam', '2 days', 'Day 1: Arrive in Orrowin. "
        "Day 2: Walk the Selk dunes.')", tour, MASTER, BATCH_ID)
    gc = await conn.fetchval(
        "INSERT INTO silver_aa_internal.generated_content (tour_id, tenant_id, version_num, aa_name, aa_summary, "
        "aa_highlights, status) VALUES ($1, $2, 1, 'Orrowin Coast', 'Two days by the sea', '[]'::jsonb, "
        "'hitl'::content_status_enum) RETURNING id", tour, MASTER)
    rq = await conn.fetchval(
        "INSERT INTO silver_aa_internal.review_queue (tour_id, generated_content_id, tenant_id, failure_summary, "
        "score_overall, review_status) VALUES ($1, $2, $3, $4, 9.0, 'pending') RETURNING id",
        tour, gc, MASTER, HELD_SUMMARY)
    if other_version:   # a decision that names another version than the row's
        from services.acp_shared.audit_log import write_audit_log
        details = auto.Decision(mode="shadow", decision=decision, started_by=WRITER, tour_id=str(tour),
                                version_id=str(uuid.uuid4())).details()
        await write_audit_log(conn, tenant_id=MASTER, actor=auto.ACTOR, action=auto.ACTION,
                              resource_type="review_queue", resource_id=str(rq), details=details,
                              actor_type="machine")
    else:
        await auto.record(conn, auto.Decision(mode="shadow", decision=decision, started_by=WRITER,
                                              tour_id=str(tour), version_id=str(gc), gate={}))
    return str(rq), str(gc)


async def _listed(conn) -> dict:
    page = await admin_pipeline.admin_review_queue(_req(conn), x_admin_secret="x", page_size=200, would_publish=True)
    return {str(r["id"]): r for r in page["data"]}, page


@pytest.mark.asyncio
async def test_a_current_would_publish_row_is_listed_counted_and_eligible(conn):
    before = (await admin_my_work._s1_decided_for_you(conn, admin_my_work.Viewer(role="admin", perms=frozenset())))
    rq, _gc = await _held_run(conn)
    rows, page = await _listed(conn)
    assert rows[rq]["would_publish"] is True and rq in rows
    tile = await admin_my_work._s1_decided_for_you(conn, admin_my_work.Viewer(role="admin", perms=frozenset()))
    assert tile["count"] == before["count"] + 1 == page["pagination"]["total"]
    assert page["facets"]["would_publish"] >= 1
    eligible = await conn.fetch(review_batch._eligible_sql(), [rq], MASTER)
    assert [r["id"] for r in eligible] == [rq]


@pytest.mark.asyncio
async def test_other_decisions_and_changed_rows_are_not_would_publish(conn):
    held, _ = await _held_run(conn, decision=auto.WOULD_HOLD)
    other, _ = await _held_run(conn, other_version=True)
    edited, edited_gc = await _held_run(conn)
    closed, _ = await _held_run(conn)
    await conn.execute("UPDATE silver_aa_internal.generated_content SET edited_at = now() + interval '1 minute' "
                       "WHERE id = $1::uuid", edited_gc)
    await conn.execute("UPDATE silver_aa_internal.review_queue SET review_status = 'rejected' WHERE id = $1::uuid",
                       closed)
    rows, _page = await _listed(conn)
    for rq in (held, other, edited, closed):
        assert rq not in rows
    eligible = await conn.fetch(review_batch._eligible_sql(), [held, other, edited, closed], MASTER)
    assert eligible == []
    # the unfiltered page still lists the pending ones, flag off
    page = await admin_pipeline.admin_review_queue(_req(conn), x_admin_secret="x", page_size=200)
    flags = {str(r["id"]): r["would_publish"] for r in page["data"]}
    assert flags.get(held) is False and flags.get(edited) is False
