"""AA-1254 (root ADR 0025, CIS Today) — the open_items.v1 fields of GET /admin/my-work/summary, the Today queue
wait-time settings (CIS 531) and the readable bell labels.

Covers: bands and due times (late, due today before 23:59 ICT, decide / do / watch), the per-queue wait-time keys,
that every item source reads the same FROM / WHERE constant as its tile's counting helper, the SQL the sources build,
the route with and without ``?items`` (items, deploy hold for ops.read only, alerts, the business-owner mark), the
paths the backend and frontend give each tile, and that every event type a CIS writer puts on the bell has a readable
label. The item counts against real rows run on Postgres: tests/integration/test_aa1254_open_items.py. No network, no
AWS, no DB.
"""
from __future__ import annotations

import dataclasses
import inspect
import re
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.routers import admin, admin_my_work
from api.services import notification_labels, open_items, today_settings
from shared import settings

REPO = Path(__file__).resolve().parents[2]
SECRET = "aa1254-unit-secret"
# 08/12/2026 10:00 ICT = 03:00 UTC
NOW = datetime(2026, 12, 8, 3, 0, tzinfo=timezone.utc)


# ── bands and due times ─────────────────────────────────────────────────────────────────────────────────────────────


def test_end_of_today_is_2359_ict():
    end = open_items.end_of_today_ict(NOW)
    assert end == datetime(2026, 12, 8, 16, 59, 59, 999999, tzinfo=timezone.utc)
    # 23:30 ICT is still the same ICT day; 00:30 ICT the next day
    assert open_items.end_of_today_ict(datetime(2026, 12, 8, 16, 30, tzinfo=timezone.utc)) == end
    assert open_items.end_of_today_ict(datetime(2026, 12, 8, 17, 30, tzinfo=timezone.utc)).day == 9


@pytest.mark.parametrize("group,base", [("approve", "decide"), ("work", "do"), ("platform", "do"),
                                        ("watch", "watch"), ("unknown", "do")])
def test_base_band_by_group(group, base):
    assert open_items.band_of(group, None, NOW) == base
    assert open_items.band_of(group, NOW + timedelta(days=3), NOW) == base


def test_late_and_due_today_and_watch_never_late():
    assert open_items.band_of("approve", NOW - timedelta(minutes=1), NOW) == "late"
    assert open_items.band_of("work", NOW + timedelta(hours=5), NOW) == "due_today"      # 15:00 ICT
    assert open_items.band_of("work", NOW + timedelta(hours=14), NOW) == "do"            # 00:00 ICT tomorrow
    assert open_items.band_of("watch", NOW - timedelta(days=9), NOW) == "watch"


def test_queue_fields_from_the_oldest_item():
    f = open_items.queue_fields("approve", 3, NOW - timedelta(hours=50), 48, NOW)
    assert f == {"band": "late", "severity": "danger", "due_at": NOW - timedelta(hours=2)}
    f = open_items.queue_fields("work", 3, NOW - timedelta(hours=70), 72, NOW)
    assert f["band"] == "due_today" and f["severity"] == "warn"
    # no allowed time, or nothing waiting: no due time, the base band
    assert open_items.queue_fields("work", 3, NOW - timedelta(days=30), None, NOW)["due_at"] is None
    assert open_items.queue_fields("approve", 0, None, 48, NOW) == {"band": "decide", "severity": "info",
                                                                     "due_at": None}


def test_cutoffs_split_late_from_due_today():
    late_before, today_before = open_items.cutoffs(NOW, 48)
    assert late_before == NOW - timedelta(hours=48)
    assert today_before == open_items.end_of_today_ict(NOW) - timedelta(hours=48)


def test_item_out_has_age_due_and_its_own_band():
    item = open_items.item_out("approve", 48, NOW, ident="x", label="Tour A", href="/admin/review", type_="Tour",
                               entered=NOW - timedelta(hours=49))
    assert item["band"] == "late" and item["age_s"] == 49 * 3600 and item["due_at"] == NOW - timedelta(hours=1)
    assert open_items.item_out("approve", None, NOW, ident="x", label="y", href="/", type_="t",
                               entered=None)["age_s"] is None


# ── wait-time settings (CIS 531) ────────────────────────────────────────────────────────────────────────────────────


def test_every_counted_tile_has_a_wait_time_key_and_no_watch_tile_has_one():
    # AA-1368: a tile whose rows carry their own deadline (review_assigned_to_me) has no wait-time key either
    # AA-1406: content_to_publish has no wait time until cis.today.sla_hours_content_to_publish is seeded (a follow-up
    # CIS settings migration; today_settings.sla_hours answers None, so the tile has no due time and is never late)
    no_sla_yet = {"content_to_publish"}
    counted = {t.key for t in admin_my_work.TILES
               if t.group != admin_my_work.WATCH and not t.own_due and t.key not in no_sla_yet}
    no_key = {t.key for t in admin_my_work.TILES if t.group == admin_my_work.WATCH or t.own_due}
    assert set(today_settings.QUEUES) == counted
    assert not no_key & set(today_settings.KEYS)
    assert {t.key for t in admin_my_work.TILES if t.own_due} == {"review_assigned_to_me"}
    for key in today_settings.KEYS.values():
        d = settings.definition(key)
        assert (d.app, d.area, d.value_type, d.unit, d.approval) == ("cis", "today", "int", "hours", "single")
        assert d.min_value == 1 and d.max_value == 720 and d.enforced


@pytest.mark.asyncio
@pytest.mark.parametrize("due,band", [(NOW - timedelta(hours=1), "late"), (NOW + timedelta(hours=5), "due_today"),
                                      (NOW + timedelta(days=2), "decide"), (None, "decide")])
async def test_the_assigned_tile_takes_its_band_from_the_earliest_row_deadline(due, band):
    """AA-1368: review_assigned_to_me has no wait-time setting; its rows' own deadline (review_queue.due_at) sets it."""
    async def count(_conn, _viewer):
        return {"count": 2, "oldest_at": NOW - timedelta(days=30), "due_at": due}
    tile = next(t for t in admin_my_work.TILES if t.key == "review_assigned_to_me")
    out = await admin_my_work._one(None, dataclasses.replace(tile, count=count),
                                   admin_my_work.Viewer(role="admin", perms=frozenset()), now=NOW)
    assert (out.band, out.due_at, out.sla_hours) == (band, due, None)
    # AA-1404: the list it opens leaves the policy rows out, as the count does
    assert out.severity == open_items.SEVERITY[band] and out.href == "/admin/review?assignee=me&policy=none"


# S309 UAT F2 (tech lead): an assigned Review Queue row is late by its reviewer's due date; only the unassigned rows
# keep the waiting-time rule. The tile's due time is the earlier of the two.
@pytest.mark.asyncio
@pytest.mark.parametrize("own,undated,band", [
    (NOW + timedelta(days=3), None, "decide"),                    # every row assigned, due in 3 days: not late
    (NOW - timedelta(hours=1), None, "late"),                     # an assigned row past its due date
    (NOW + timedelta(days=3), NOW - timedelta(days=59), "late"),  # an unassigned row waiting far past 48 h
    (NOW + timedelta(days=3), NOW - timedelta(hours=40), "due_today"),   # unassigned, due 8 h from now
    (None, None, "decide"),
])
async def test_the_review_waiting_tile_dates_assigned_rows_by_their_due_date(own, undated, band):
    async def count(_conn, _viewer):
        return {"count": 3, "oldest_at": NOW - timedelta(days=59), "due_at": own, "oldest_undated": undated}
    tile = next(t for t in admin_my_work.TILES if t.key == "review_waiting")
    assert tile.row_due and not tile.own_due
    out = await admin_my_work._one(None, dataclasses.replace(tile, count=count),
                                   admin_my_work.Viewer(role="admin", perms=frozenset()), now=NOW)
    assert out.band == band and out.severity == open_items.SEVERITY[band]
    assert out.due_at == open_items.mixed_due(own, undated, out.sla_hours)


def test_mixed_due_is_the_earlier_of_the_own_and_the_waiting_deadline():
    own, entered = NOW + timedelta(days=2), NOW - timedelta(hours=10)
    assert open_items.mixed_due(own, entered, 48) == entered + timedelta(hours=48)
    assert open_items.mixed_due(own, None, 48) == own
    assert open_items.mixed_due(None, entered, 48) == entered + timedelta(hours=48)
    assert open_items.mixed_due(None, entered, None) is None


def test_an_item_with_its_own_deadline_is_due_then():
    entered = NOW - timedelta(days=59)
    waiting = open_items.item_out("approve", 48, NOW, ident="t", label="x", href="/admin/review", entered=entered,
                                  type_="Tour")
    assert waiting["band"] == "late" and waiting["due_at"] == entered + timedelta(hours=48)
    own = open_items.item_out("approve", 48, NOW, ident="t", label="x", href="/admin/review", entered=entered,
                              type_="Tour", own_due=NOW + timedelta(days=4))
    assert own["band"] == "decide" and own["due_at"] == NOW + timedelta(days=4) and own["entered_at"] == entered


@pytest.mark.asyncio
async def test_sla_hours_reads_the_setting_and_falls_back_to_the_default(monkeypatch):
    assert await today_settings.sla_hours("ops_open_problems") == 4
    assert await today_settings.sla_hours("tours_without_cover") is None

    async def broken(_key, _tenant=None):
        raise RuntimeError("db down")
    monkeypatch.setattr(today_settings.settings, "aget", broken)
    assert await today_settings.sla_hours("review_waiting") == 48


# ── item sources: the count's own FROM / WHERE ──────────────────────────────────────────────────────────────────────


def test_item_sources_read_the_counting_helpers_constants():
    from api.routers import admin_tenant_compliance as atc
    from api.routers.admin_pipeline import review
    from api.services import compliance_exceptions as ce
    from api.services.ops_status import store as ops
    from services.aa_content import store as aac
    from services.content_generation import to_publish
    from services.supply_content import review as supply
    from services.tenant_erasure import store as erasure

    pairs = {
        "compliance_exceptions_to_approve": (ce.PROPOSED_FROM, ce.PROPOSED_SUMMARY_SQL),
        "erasure_to_approve": (erasure.AWAITING_APPROVAL_FROM, erasure.AWAITING_APPROVAL_SQL),
        "supply_drafts": (supply.SUMMARY_FROM, None),
        "supply_no_description": (supply.SUMMARY_FROM, None),
        "aa_content_drafts": (aac.LIST_FROM, aac.SUMMARY_SQL),
        "compliance_holds": (atc.SUMMARY_FROM, atc.SUMMARY_SQL),
        "ops_open_problems": (ops.OPEN_PROBLEMS_FROM, ops.OPEN_PROBLEMS_SQL),
        "review_waiting": (review.review_queue_from(status="pending", policy=review.NO_POLICY_FILTER)[0], None),
        # AA-1406: both read the one FROM / WHERE of to_publish (mine false / true)
        "content_to_publish": (to_publish.TO_PUBLISH_FROM, to_publish.SUMMARY_SQL),
        "sent_for_approval": (to_publish.TO_PUBLISH_FROM, to_publish.SUMMARY_SQL),
    }
    assert set(pairs) == set(open_items.SOURCES)
    for key, (from_where, summary_sql) in pairs.items():
        assert open_items.SOURCES[key].from_where() == from_where, key
        if summary_sql is not None:
            assert from_where in summary_sql, key
    assert erasure.AWAITING_APPROVAL_ENTERED in erasure.AWAITING_APPROVAL_SQL
    tile_keys = {t.key for t in admin_my_work.TILES}
    assert set(open_items.SOURCES) | {"settings_to_approve"} <= tile_keys


def test_counts_and_items_sql_number_their_parameters_after_the_source():
    sql = open_items.counts_sql("FROM t WHERE a = $1 AND b = $2", "t.created_at", 2)
    assert "(t.created_at) < $3" in sql and "(t.created_at) >= $3 AND (t.created_at) < $4" in sql
    assert sql.endswith("FROM t WHERE a = $1 AND b = $2")
    sql = open_items.items_sql("FROM t WHERE a = $1", "t.created_at", "t.id", "t.name", 1)
    assert "ORDER BY 3 ASC NULLS LAST, 1 LIMIT $2" in sql and "(t.name)::text AS item_label" in sql


def test_counts_sql_with_an_own_deadline_dates_those_rows_by_it():
    sql = open_items.counts_sql("FROM t WHERE a = $1", "t.created_at", 1, "t.due_at")
    # dated rows: late past $4 (now), due today up to $5 (end of the ICT day); undated rows: the cutoffs $2 / $3
    assert "((t.due_at) IS NOT NULL AND (t.due_at) < $4) OR ((t.due_at) IS NULL AND (t.created_at) < $2)" in sql
    assert "((t.due_at) IS NOT NULL AND (t.due_at) >= $4 AND (t.due_at) <= $5)" in sql
    assert "((t.due_at) IS NULL AND (t.created_at) >= $2 AND (t.created_at) < $3)" in sql
    assert open_items.own_due_params(NOW) == (NOW, open_items.end_of_today_ict(NOW))
    items = open_items.items_sql("FROM t WHERE a = $1", "t.created_at", "t.id", "t.name", 1, "t.due_at")
    assert "(t.due_at) AS item_due" in items and "ORDER BY 3 ASC NULLS LAST, 1 LIMIT $2" in items
    assert "NULL::timestamptz AS item_due" in open_items.items_sql("FROM t", "t.created_at", "t.id", "t.name", 0)
    assert open_items.SOURCES["review_waiting"].own_due == "rq.due_at"
    assert all(src.own_due is None for k, src in open_items.SOURCES.items() if k != "review_waiting")


class _Conn:
    def __init__(self, rows):
        self.rows = rows
        self.calls: list[tuple[str, tuple]] = []

    async def fetchrow(self, sql, *args):
        self.calls.append((sql, args))
        return {"late": 2, "due_today": 1}

    async def fetch(self, sql, *args):
        self.calls.append((sql, args))
        return self.rows


@pytest.mark.asyncio
async def test_queue_detail_counts_and_lists_with_the_sources_params():
    entered = NOW - timedelta(hours=10)
    conn = _Conn([{"item_id": "42", "item_label": "  Alarm: API 5xx  ", "item_entered": entered}])
    viewer = admin_my_work.Viewer(role="admin", perms=frozenset())
    out = await open_items.queue_detail(conn, "ops_open_problems", "platform", "/admin/overview", viewer,
                                        sla_hours=4, limit=3, now=NOW)
    assert (out["late"], out["due_today"]) == (2, 1)
    (count_sql, count_args), (items_sql, items_args) = conn.calls
    assert "acp_shared.ops_event" in count_sql and count_args[0] == ["alarm", "service_down", "rollout_failed"]
    assert count_args[1:] == open_items.cutoffs(NOW, 4)
    assert items_args[-1] == 3
    [item] = out["items"]
    assert item["label"] == "Alarm: API 5xx" and item["href"] == "/admin/overview" and item["band"] == "late"


@pytest.mark.asyncio
async def test_item_sources_bind_the_counting_helpers_own_parameters():
    """The parameters come from the helper the tile's count calls (one function per helper), never a copied literal."""
    from api.routers import admin_tenant_compliance as atc
    from services.aa_content import store as aac
    from services.supply_content import review as supply

    viewer = admin_my_work.Viewer(role="admin", perms=frozenset())
    expect = {
        "supply_drafts": supply.summary_params(has_draft=True),
        "supply_no_description": supply.summary_params(status="draft"),
        "aa_content_drafts": aac.summary_params(status="draft"),
        "compliance_holds": atc.summary_params(state="open"),
    }
    for key, params in expect.items():
        assert await open_items.SOURCES[key].params(None, viewer) == list(params), key
    src = inspect.getsource(open_items)
    for literal in ('[None, None, "draft", None]', '["open", None, None]', "[status, None, has_draft]"):
        assert literal not in src


class _CountingConn(_Conn):
    async def fetchrow(self, sql, *args):
        self.calls.append((sql, args))
        return {"n": 0, "oldest": None}


@pytest.mark.asyncio
async def test_the_count_helpers_bind_the_same_parameters():
    from api.routers import admin_tenant_compliance as atc
    from services.aa_content import store as aac
    from services.supply_content import review as supply

    conn = _CountingConn([])
    await supply.status_summary(conn, has_draft=True)
    await aac.summary(conn, status="draft")
    await atc.summary(conn, state="open")
    assert [args for _sql, args in conn.calls] == [
        supply.summary_params(has_draft=True), aac.summary_params(status="draft"), atc.summary_params(state="open")]


@pytest.mark.parametrize("perms, shows_name", [
    (frozenset({"quality.write", "tenant_content.read"}), True),
    (frozenset({"quality.write"}), False),     # a custom role: the page with the names is closed to it
])
@pytest.mark.asyncio
async def test_compliance_hold_items_name_the_agency_only_with_tenant_content_read(perms, shows_name):
    conn = _Conn([{"item_id": "f-1", "item_label": None if not shows_name else "Lotus Travel", "item_entered": NOW}])
    viewer = admin_my_work.Viewer(role="custom", perms=perms)
    out = await open_items.queue_detail(conn, "compliance_holds", "work", "/admin/tenant-qa/compliance", viewer,
                                        sla_hours=None, limit=1, now=NOW)
    (sql, _args), = conn.calls
    assert ("shared.tenants" in sql) is shows_name
    assert out["items"][0]["label"] == ("Lotus Travel" if shows_name else "Agency content")


@pytest.mark.asyncio
async def test_review_waiting_counts_and_lists_with_the_reviewer_deadline():
    due = NOW + timedelta(days=4)
    conn = _Conn([{"item_id": "t-1", "item_label": "Quillmere Ridge", "item_entered": NOW - timedelta(days=59),
                   "item_due": due}])
    viewer = admin_my_work.Viewer(role="admin", perms=frozenset())
    out = await open_items.queue_detail(conn, "review_waiting", "approve", "/admin/review?policy=none", viewer,
                                        sla_hours=48, limit=1, now=NOW)
    (count_sql, count_args), (items_sql, _items_args) = conn.calls
    assert "rq.due_at" in count_sql and "item_due" in items_sql
    n = len(count_args)
    assert count_args[n - 4:] == (*open_items.cutoffs(NOW, 48), *open_items.own_due_params(NOW))
    [item] = out["items"]
    assert item["due_at"] == due and item["band"] == "decide"     # 59 days waiting, but its reviewer's date is ahead


@pytest.mark.asyncio
async def test_review_items_open_their_tour_and_a_queue_without_source_has_none():
    conn = _Conn([{"item_id": "t-1", "item_label": None, "item_entered": NOW}])
    viewer = admin_my_work.Viewer(role="admin", perms=frozenset())
    out = await open_items.queue_detail(conn, "review_waiting", "approve", "/admin/review?policy=none", viewer,
                                        sla_hours=None, limit=1, now=NOW)
    assert out["late"] is None and out["items"][0]["href"] == "/admin/review?policy=none&tour_id=t-1"
    assert out["items"][0]["label"] == "Tour"          # no name: the type, never an id
    none = await open_items.queue_detail(conn, "tours_without_cover", "watch", "/admin/photos", viewer,
                                         sla_hours=None, limit=5, now=NOW)
    assert none == {"late": None, "due_today": None, "items": []}


@pytest.mark.asyncio
async def test_deploy_hold_states(monkeypatch):
    from shared.jobs import worker

    async def gate(_pool):
        return {"safe_to_deploy": True, "blocked_by": [], "active": 0, "open_waves": 0}
    monkeypatch.setattr(worker, "deploy_gate_status", gate)
    assert (await open_items.deploy_hold(None))["state"] == "clear"

    async def busy(_pool):
        return {"safe_to_deploy": True, "blocked_by": [], "active": 2, "open_waves": 0}
    monkeypatch.setattr(worker, "deploy_gate_status", busy)
    hold = await open_items.deploy_hold(None)
    assert hold["state"] == "hold" and "2 job(s) queued or running" in hold["reasons"][0]

    async def broken(_pool):
        raise RuntimeError("s3")
    monkeypatch.setattr(worker, "deploy_gate_status", broken)
    assert (await open_items.deploy_hold(None))["state"] == "unknown"


# ── the route ───────────────────────────────────────────────────────────────────────────────────────────────────────


class _Pool:
    @asynccontextmanager
    async def acquire(self, timeout=None):
        yield object()


@pytest.fixture
def client(monkeypatch):
    monkeypatch.delenv("ADMIN_SECRET", raising=False)
    monkeypatch.setattr(admin, "ADMIN_SECRET", SECRET)
    oldest = datetime.now(timezone.utc) - timedelta(days=30)

    def counter(n):
        async def count(_conn, _viewer):
            return {"count": n, "oldest_at": oldest}
        return count

    tiles = tuple(dataclasses.replace(t, count=counter(i + 1)) for i, t in enumerate(admin_my_work.TILES))
    monkeypatch.setattr(admin_my_work, "TILES", tiles)
    owner = {"value": False}

    async def is_owner(_request, _conn):
        return owner["value"]

    async def detail(_conn, key, group, href, _viewer, *, sla_hours, limit, now):
        return {"late": 1 if sla_hours else None, "due_today": 0 if sla_hours else None,
                "items": [{"id": f"{key}-1", "label": "Named item", "type": "Thing", "href": href, "band": "late",
                           "entered_at": oldest, "age_s": 1, "due_at": None}][:limit]}

    async def hold(_pool):
        return {"state": "hold", "reasons": ["1 rerun wave(s) open"], "open_waves": 1, "active_jobs": 0}

    async def alerts(_conn, role, _sid):
        return {"count": 3, "oldest_at": oldest}

    monkeypatch.setattr(admin_my_work, "_is_business_owner", is_owner)
    monkeypatch.setattr(open_items, "queue_detail", detail)
    monkeypatch.setattr(open_items, "deploy_hold", hold)
    monkeypatch.setattr(open_items, "unread_alerts", alerts)
    # AA-1409: Today's closed-automatically line (its own rules: tests/unit/test_aa1409_review_expire.py)
    monkeypatch.setattr(admin_my_work, "closed_automatically", AsyncMock(return_value={"count": 2, "href": "/admin/r"}))
    app = FastAPI()
    app.include_router(admin_my_work.router)
    app.state.pool = _Pool()
    c = TestClient(app)
    c.owner = owner
    return c


def _get(client, role, query=""):
    return client.get(f"/admin/my-work/summary{query}", headers={"x-admin-secret": SECRET, "x-admin-role": role})


def test_without_items_the_answer_is_my_work_plus_bands(client):
    body = _get(client, "admin").json()
    assert body["contract"] == "open_items.v1" and body["deploy_hold"] is None and body["alerts"] is None
    tiles = {t["key"]: t for t in body["tiles"]}
    assert all(t["items"] is None and t["late"] is None for t in tiles.values())
    assert tiles["review_waiting"]["band"] == "late" and tiles["review_waiting"]["severity"] == "danger"
    assert tiles["place_cards_to_review"]["band"] == "watch" and tiles["place_cards_to_review"]["due_at"] is None
    assert tiles["settings_to_approve"]["href"] == "/admin/platform/settings?pending=1"
    assert tiles["review_held_by_policy"]["href"] == "/admin/review?policy=elephant_riding"
    assert tiles["ops_open_problems"]["sla_hours"] == 4


def test_with_items_each_queue_lists_its_items_and_the_chip_and_alerts_come(client):
    body = _get(client, "admin", "?items=2").json()
    tiles = {t["key"]: t for t in body["tiles"]}
    assert tiles["review_waiting"]["items"][0]["label"] == "Named item"
    assert tiles["review_waiting"]["late"] == 1 and tiles["place_cards_to_review"]["late"] is None
    assert body["deploy_hold"]["state"] == "hold" and body["alerts"]["count"] == 3
    assert body["alerts"]["href"] == "/admin/notifications?unread=1"     # S309 UAT D1: View all on unread
    assert body["viewer"] == {"is_business_owner": False}
    assert body["closed_automatically"] == {"count": 2, "href": "/admin/r"}   # AA-1409


def test_the_chip_is_for_ops_readers_only_and_the_owner_mark_is_sent(client):
    body = _get(client, "content", "?items=5").json()
    assert body["deploy_hold"] is None and body["alerts"]["count"] == 3
    client.owner["value"] = True
    body = _get(client, "admin", "?items=1").json()
    assert body["viewer"] == {"is_business_owner": True}
    assert "ops_open_problems" not in {t["key"] for t in body["tiles"]}


@pytest.mark.parametrize("query", ["?items=6", "?items=-1", "?items=x"])
def test_items_is_bounded_by_the_contract(client, query):
    assert _get(client, "admin", query).status_code == 422


def test_backend_and_frontend_give_each_tile_the_same_page():
    src = (REPO / "frontend" / "lib" / "myWork.ts").read_text()
    paths = dict(re.findall(r'\{ key: "([a-z_]+)", capability: "[a-z_.]+", path: "([^"]+)" \}', src))
    assert paths == {t.key: t.path for t in admin_my_work.TILES}


# ── bell labels ─────────────────────────────────────────────────────────────────────────────────────────────────────


def _writer_event_types() -> set[str]:
    """The event types the CIS writers put on the staff bell (module constants and services/notifications.py)."""
    from services.notifications import EventType
    found = {e.value for e in EventType}
    pattern = re.compile(r'^[A-Z_]*EVENT[A-Z_]* = "([a-z0-9_.]+)"', re.M)
    for path in ("shared/cost_guard.py", "shared/provider_credit.py", "shared/jev_credit.py",
                 "shared/provider_circuit.py", "shared/llm_client/breaker.py", "shared/tenant_ai_notices.py",
                 "shared/llm_client/route_evidence.py", "services/jobs/llm_model_lifecycle_job.py",
                 "services/jobs/retention_job.py", "services/waves/report.py", "shared/llm_client/capacity.py",
                 "services/recompute/jev_scope.py", "services/tripplanner_notices.py", "services/llm_cost/reconcile.py",
                 "services/tenant_erasure/store.py", "api/routers/admin_llm_ops.py", "shared/llm_client/decide.py",
                 "services/quality/review_assignment.py"):
        found |= set(pattern.findall((REPO / path).read_text()))
    found |= {"place_dedupe_held", "writing_memory_rollback"}       # written as SQL literals
    return found


def test_every_bell_event_type_has_a_readable_label():
    missing = sorted(t for t in _writer_event_types() if t not in notification_labels.LABELS)
    assert not missing, f"add a readable label and page to api/services/notification_labels.py: {missing}"
    for label, page in notification_labels.LABELS.values():
        assert "_" not in label and label[:1].isupper() and not label.endswith(".")
        assert page is None or page.startswith("/admin/")


def test_a_bell_message_names_a_setting_by_its_label_not_its_key():
    """S309 UAT F5: the ops check texts name thresholds by setting key; the bell shows the setting's label."""
    label = settings.definition("cis.ops.reply_cut_alert_pct").label
    text = ("stage t9_write: 5 of 22 replies were cut. More than the alert share (cis.ops.reply_cut_alert_pct, 5 % by "
            "default) of the stage's billed replies.")
    out = notification_labels.plain_message(text)
    assert "cis.ops.reply_cut_alert_pct" not in out and f'(the setting "{label}", 5 % by default)' in out
    assert notification_labels.plain_message("Window: cis.ops.jobs_starved_after_s.").endswith(
        f'the setting "{settings.definition("cis.ops.jobs_starved_after_s").label}".')
    # an unknown key, a host name and a pattern stay as written; no text stays empty
    for keep in ("cis.nope.not_a_key", "https://aa-cis.lumiguides.it.com/admin", "cis.ops.qf_* thresholds", ""):
        assert notification_labels.plain_message(keep) == keep
    assert notification_labels.plain_message(None) == ""


def test_label_and_page_rules():
    assert notification_labels.label_and_page("spend_budget_alert") == ("AI spending passed a budget line",
                                                                          "/admin/spend")
    assert notification_labels.label_and_page("platform.ops_check.rds_cpu", {"title": "RDS CPU high"}) == (
        "RDS CPU high", "/admin/overview")
    assert notification_labels.label_and_page("platform.ops_check.x", {})[0] == "An ops check needs attention"
    assert notification_labels.label_and_page("some.new_event_kind") == ("Some new event kind", None)
