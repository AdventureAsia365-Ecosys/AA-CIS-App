"""AA-1254 (root ADR 0025 decision 2) — Today's open_items.v1 on real Postgres: with ?items each queue's named items and
its late / due-today parts come from the same FROM / WHERE as its count (the My work parity rule extended to items[]).

Reuses the fixtures of test_aa1156_my_work_counts (rows in every queue). Checks, as admin (every tile): every item query
runs on the replayed schema (no ambiguous or missing column), each queue lists min(count, 5) items, the oldest first,
late + due_today never exceed the count, a watch queue is never late, an item of a queue older than its allowed time
is late, the review item links to its tour, and the answer carries the deploy chip state and the unread alerts. A
content role gets neither the deploy chip nor the platform tile. Each test runs in one transaction that is rolled back.
Invented names only.
"""
import os
import sys
from datetime import timedelta

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.insert(0, os.path.dirname(__file__))

from api.core.staff_authz import principal_from_role  # noqa: E402
from api.routers import admin_my_work  # noqa: E402
from api.services import open_items  # noqa: E402
import test_aa1156_my_work_counts as t1156  # noqa: E402
from test_aa1156_my_work_counts import conn  # noqa: E402,F401  (fixture: one rolled-back transaction)


async def _today(conn, role: str):  # noqa: F811
    return await admin_my_work.my_work_summary(t1156._req(conn), principal_from_role(role), items=open_items.MAX_ITEMS)


async def _seed(conn):  # noqa: F811
    for _ in range(2):
        await t1156._review_row(conn, "pending", created_at=t1156.LONG_AGO)
    await t1156._review_row(conn, "approved")
    for status in ("in_review", "stale"):
        await t1156._supply(conn, status, draft=True)
    await t1156._supply(conn, "draft", updated_at=t1156.LONG_AGO)
    await t1156._aa_item(conn, publish=False)
    await t1156._card(conn, "auto_checked")
    await t1156._flag(conn, "open")
    await t1156._review_row(conn, "pending", policy=True)
    await t1156._proposal(conn)
    await t1156._exception(conn, "proposed")
    await t1156._erasure(conn, "awaiting_approval")
    await t1156._ops_event(conn, "alarm")


@pytest.mark.asyncio
async def test_items_come_from_the_count_query(conn):  # noqa: F811
    await _seed(conn)
    out = await _today(conn, "admin")
    assert out.contract == "open_items.v1"
    for tile in out.tiles:
        assert tile.available, tile.key
        items = tile.items or []
        if tile.key in open_items.SOURCES or tile.key == "settings_to_approve":
            assert len(items) == min(tile.count, open_items.MAX_ITEMS), tile.key
            entered = [i.entered_at for i in items if i.entered_at is not None]
            assert entered == sorted(entered), tile.key
            assert all(i.label and i.href.startswith("/admin/") for i in items), tile.key
        else:
            assert items == [], tile.key     # a watch backlog lists no items
        if tile.late is not None:
            assert tile.late + (tile.due_today or 0) <= tile.count, tile.key
        if tile.group == "watch":
            assert tile.band == "watch" and all(i.band == "watch" for i in items), tile.key


@pytest.mark.asyncio
async def test_an_old_item_is_late_and_links_to_its_tour(conn):  # noqa: F811
    await t1156._review_row(conn, "pending", created_at=t1156.LONG_AGO)
    tiles = {t.key: t for t in (await _today(conn, "admin")).tiles}
    review = tiles["review_waiting"]
    assert review.sla_hours and review.late >= 1 and review.band == "late"
    oldest = review.items[0]
    assert oldest.band == "late" and oldest.entered_at == t1156.LONG_AGO
    assert oldest.due_at == t1156.LONG_AGO + timedelta(hours=review.sla_hours)
    assert oldest.href.startswith("/admin/review?") and f"tour_id={oldest.id}" in oldest.href


@pytest.mark.asyncio
async def test_chip_and_alerts_by_role(conn):  # noqa: F811
    admin = await _today(conn, "admin")
    assert admin.deploy_hold is not None and admin.deploy_hold.state in ("hold", "clear", "unknown")
    assert admin.alerts is not None and admin.alerts.count >= 0
    content = await _today(conn, "content")
    assert content.deploy_hold is None
    assert "ops_open_problems" not in {t.key for t in content.tiles}


@pytest.mark.asyncio
async def test_counts_only_without_items(conn):  # noqa: F811
    out = await admin_my_work.my_work_summary(t1156._req(conn), principal_from_role("admin"))
    assert all(t.items is None and t.late is None for t in out.tiles)
    assert out.deploy_hold is None and out.alerts is None
