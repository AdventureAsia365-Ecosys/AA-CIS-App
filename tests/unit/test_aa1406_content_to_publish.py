"""AA-1406 (S312) — Today's "Sent for your approval" (content_to_publish) and the Send for approval mark.

Covers, without a database:
- who may publish what (``admin_my_work.publish_kinds``, the rule of the publish routes and their gate);
- the band per viewer: the content writer (a custom role without content.publish) gets no approve-band tile, the
  publisher queues in watch (never counted, never late), her assigned rows as work and her own "Sent for approval"
  row; an approver gets content_to_publish, supply_drafts and aa_content_drafts in approve;
- the two-person switch moves a built-in content role's review tiles to watch (read only when it decides);
- the peer relay serves a tile only in its registry band;
- the mark: current only while the text hash and the last save match; a save flags it changed; the copy of a base
  version strips it; the counter's FROM / WHERE excludes a wording draft whose base version waits in the Review Queue
  (never a fact draft) and the viewer's own drafts;
- the Send route: 404 without a draft, 409 no_changes, one mark + one audit row, idempotent, never a publish.
The counts on Postgres: tests/integration/test_aa1406_content_to_publish_pg.py. Invented ids only.
"""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from api.core.staff_authz import ROLE_PERMS
from api.routers import admin, admin_my_work as mw
from api.routers.admin_pipeline import drafts
from api.services import workqueue_counts as wc
from services.content_generation import to_publish
from services.quality import human_attest

WRITER_ROLE = "custom_content_writer"
# CIS 532: the content writer's capabilities (no content.publish, no master.admin)
WRITER_PERMS = frozenset({
    "content.read", "content.write", "review.act", "photos.write", "catalog.read", "lab.read", "notifications.read",
    "reference_price.read", "learn.preview", "docs.read", "places.read", "place_cards.review"})
TOUR = "00000000-0000-4000-8000-000000001406"
DRAFT_ID = "00000000-0000-4000-8000-0000000014d6"
SAVED = datetime(2026, 12, 12, 9, 30, 15, 123456, tzinfo=timezone.utc)


def _perms(role: str) -> frozenset:
    return frozenset(ROLE_PERMS[role])


def _groups(tiles) -> dict:
    return {t.key: t.group for t in tiles}


# ── who may publish what ────────────────────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("switch", [False, True])
def test_publish_kinds_follow_the_publish_routes(switch):
    assert mw.publish_kinds(_perms("admin"), "admin", switch=switch) == frozenset({"tour", "supply", "aa_content"})
    lead = _perms("content_lead")   # holds content.publish: tour and supply whatever the switch
    got = mw.publish_kinds(lead, "content_lead", switch=switch)
    assert {"tour", "supply"} <= got
    assert ("aa_content" in got) is ("master.admin" in lead)


def test_the_built_in_content_role_publishes_by_the_switch():
    perms = _perms("content")
    assert "content.publish" not in perms and "review.act" in perms
    assert mw.publish_kinds(perms, "content", switch=False) == frozenset({"tour", "supply"})
    assert mw.publish_kinds(perms, "content", switch=True) == frozenset()
    assert mw.switch_matters(perms, "content") is True


def test_the_writer_publishes_nothing_whatever_the_switch():
    for switch in (False, True):
        assert mw.publish_kinds(WRITER_PERMS, WRITER_ROLE, switch=switch) == frozenset()
    assert mw.switch_matters(WRITER_PERMS, WRITER_ROLE) is False   # no switch read for her
    assert mw.switch_matters(_perms("admin"), "admin") is False


# ── the band per viewer ─────────────────────────────────────────────────────────────────────────────────────────────


def test_the_writer_gets_no_approve_tile():
    tiles = mw.tiles_for(WRITER_PERMS, WRITER_ROLE, publishes=mw.publish_kinds(WRITER_PERMS, WRITER_ROLE, switch=False))
    groups = _groups(tiles)
    assert mw.APPROVE not in groups.values()
    assert groups["review_assigned_to_me"] == mw.WORK
    for key in ("review_waiting", "supply_drafts", "aa_content_drafts", "sent_for_approval", "review_held_by_policy"):
        assert groups[key] == mw.WATCH, key
    assert "content_to_publish" not in groups   # content.publish only
    assert groups["supply_no_description"] == mw.WORK   # her own writing job
    for t in tiles:
        if t.group == mw.WATCH:
            assert t.counts_toward_total is False, t.key


def test_the_writer_watch_tiles_have_no_due_time_or_late_count(monkeypatch):
    from api.services import today_settings

    async def no_sla_read(_key):
        raise AssertionError("a watch tile reads no wait time")

    monkeypatch.setattr(today_settings, "sla_hours", no_sla_read)
    tile = next(t for t in mw.tiles_for(WRITER_PERMS, WRITER_ROLE) if t.key == "supply_drafts")

    async def count(_conn, _viewer):
        return {"count": 19, "oldest_at": datetime(2026, 11, 1, tzinfo=timezone.utc)}

    import dataclasses
    viewer = mw.Viewer(role=WRITER_ROLE, perms=WRITER_PERMS, publishes=frozenset())
    out = asyncio.run(mw._one(None, dataclasses.replace(tile, count=count), viewer,
                              now=datetime(2026, 12, 12, tzinfo=timezone.utc)))
    assert out.group == mw.WATCH and out.counts_toward_total is False and out.sla_hours is None
    assert out.due_at is None and out.count == 19


def test_the_business_owner_gets_content_to_publish_in_approve():
    groups = _groups(mw.tiles_for(_perms("admin"), "admin", is_business_owner=True))
    for key in ("content_to_publish", "supply_drafts", "aa_content_drafts", "review_waiting"):
        assert groups[key] == mw.APPROVE, key
    assert "sent_for_approval" not in groups   # an approver hands nothing over


def test_the_switch_moves_the_built_in_content_review_tiles_to_watch():
    perms = _perms("content")
    on = _groups(mw.tiles_for(perms, "content", publishes=mw.publish_kinds(perms, "content", switch=True)))
    assert on["review_waiting"] == mw.WATCH and on["supply_drafts"] == mw.WATCH
    assert on["review_assigned_to_me"] == mw.WORK and on["sent_for_approval"] == mw.WATCH
    off = _groups(mw.tiles_for(perms, "content"))
    assert off["review_waiting"] == mw.APPROVE and "sent_for_approval" not in off


def test_the_summary_reads_the_switch_only_when_it_decides(monkeypatch):
    reads = []

    async def switch_on(_conn):
        reads.append(1)
        return True

    monkeypatch.setattr(mw, "_switch_on", switch_on)
    assert asyncio.run(mw.publishes_of(object(), _perms("admin"), "admin")) == frozenset(
        {"tour", "supply", "aa_content"})
    assert asyncio.run(mw.publishes_of(object(), WRITER_PERMS, WRITER_ROLE)) == frozenset()
    assert reads == []
    assert asyncio.run(mw.publishes_of(object(), _perms("content"), "content")) == frozenset()
    assert reads == [1]


def test_peer_relay_skips_a_tile_outside_its_registry_band():
    viewer = mw.Viewer(role=WRITER_ROLE, perms=WRITER_PERMS, actor="admin:w", publishes=frozenset())

    class _Conn:
        def transaction(self, readonly=False):
            @asynccontextmanager
            async def tx():
                yield
            return tx()

        async def execute(self, *_a, **_k):
            return None

    class _Pool:
        @asynccontextmanager
        async def acquire(self, timeout=None):
            yield _Conn()

    seen = []
    real = wc.tiles_for

    def spy(perms, role=None, *, is_business_owner=False, publishes=None):
        tiles = real(perms, role, is_business_owner=is_business_owner, publishes=publishes)

        async def count(_conn, v):
            seen.append(v)
            return {"count": 1, "oldest_at": None}
        import dataclasses
        return [dataclasses.replace(t, count=count) for t in tiles]

    import api.services.workqueue_counts as module
    orig = module.tiles_for
    module.tiles_for = spy
    try:
        queues = asyncio.run(wc.count_queues(_Pool(), viewer))
    finally:
        module.tiles_for = orig
    keys = {q["key"] for q in queues}
    # her watch copies of decide queues are not served; her own queues in their registry band are
    assert not keys & {"review_waiting", "supply_drafts", "aa_content_drafts", "review_assigned_to_me"}
    assert {"sent_for_approval", "supply_no_description"} <= keys


# ── the mark ────────────────────────────────────────────────────────────────────────────────────────────────────────


def _draft(metadata=None, *, edited_at=SAVED, name="Invented Ridge Walk", checked=None):
    from services.content_generation import tour_draft as td
    row = {f: None for f in (*human_attest.HASHED_FIELDS, *td.DRAFT_FIELDS)}
    row.update({"id": DRAFT_ID, "version_num": 3, "parent_version_num": 2, "aa_name": name,
                "metadata": metadata or {}, "edited_at": edited_at, "created_at": SAVED, "edit_reason": "Invented",
                "author_id": None, "edit_diff": None, "reviewed_by": None, "revalidate_passed": checked})
    return row


def _mark(draft, **over):
    mark = {"by": "admin:w", "at": "2026-12-12T09:31:00+00:00", "text_sha": human_attest.text_sha(draft),
            "edited_at": draft["edited_at"].isoformat()}
    mark.update(over)
    return mark


def test_a_mark_is_current_only_while_the_text_and_the_last_save_match():
    d = _draft()
    assert to_publish.is_current(d) is False and to_publish.view(d) is None
    d["metadata"] = {to_publish.MARK_KEY: _mark(d)}
    assert to_publish.is_current(d) is True
    assert to_publish.view(d) == {"by": "admin:w", "at": "2026-12-12T09:31:00+00:00", "current": True}
    later = dict(d, edited_at=datetime(2026, 12, 12, 10, 0, tzinfo=timezone.utc))
    assert to_publish.is_current(later) is False
    other_text = dict(d, aa_name="Invented Ridge Walk, revised")
    assert to_publish.is_current(other_text) is False
    changed = dict(d, metadata={to_publish.MARK_KEY: _mark(d, changed=True)})
    assert to_publish.is_current(changed) is False and to_publish.view(changed)["current"] is False


def test_metadata_as_a_json_string_is_read_too():
    import json
    d = _draft()
    d["metadata"] = json.dumps({to_publish.MARK_KEY: _mark(d)})
    assert to_publish.is_current(d) is True
    assert to_publish.mark_of("not json") is None and to_publish.mark_of(None) is None


def test_the_save_flags_the_mark_and_a_new_draft_never_inherits_it():
    assert f"'{{{to_publish.MARK_KEY},changed}}'" in to_publish.WITHDRAW
    assert f"- '{to_publish.MARK_KEY}'" in drafts._INSERT_DRAFT_SQL
    assert "metadata = {to_publish.WITHDRAW}" in open(drafts.__file__).read()   # the draft save's UPDATE


def test_the_counter_excludes_drafts_of_a_pending_review_version_trashed_tours_and_own_drafts():
    sql = " ".join(to_publish.TO_PUBLISH_FROM.split())
    assert "rq.review_status = 'pending'" in sql and "NOT EXISTS" in sql
    # only the review's own version: a draft from another version and every fact draft (base_num NULL) still count
    assert "rv.id = rq.generated_content_id" in sql and "rv.version_num = tp.base_num" in sql
    assert "gc.parent_version_num AS base_num" in sql and "NULL::smallint AS base_num" in sql
    assert "rt.deleted_at IS NULL" in sql
    # AA-1406 F1 (S313): a tour with a pending elephant-riding policy row never counts for the approver (any kind)
    from services.quality import policy_review
    assert policy_review.row_is_policy_sql("ph") in sql and "$2::boolean OR NOT (tp.tour_id IS NOT NULL AND" in sql
    # AA-1407 PR 3: fact, supply copy and AA content drafts count only with a current send mark
    from services.content_generation import send_marks
    for kind in send_marks.KINDS:
        assert send_marks.current_sql(kind) in sql, kind
    assert "tp.sent_by IS DISTINCT FROM $1::text" in sql and "tp.sent_by = $1::text" in sql
    assert "IS NOT DISTINCT FROM gc.edited_at" in sql
    assert to_publish.params("admin:a", True) == ["admin:a", True]
    assert to_publish.SUMMARY_SQL.endswith(to_publish.TO_PUBLISH_FROM)


def test_there_is_no_notification_on_send():
    src = open(to_publish.__file__).read() + open(drafts.__file__).read()
    assert "NotificationService" not in src and "shared.notifications" not in src


# ── the Send route ──────────────────────────────────────────────────────────────────────────────────────────────────


class _Conn:
    def __init__(self, draft, live):
        self.draft, self.live = draft, live
        self.marks: list = []
        self.audits: list = []

    async def fetchval(self, sql, *args):
        if "raw_tours" in sql:
            return 1
        if sql == to_publish.MARK_SQL:
            self.marks.append(args)
            meta = dict(self.draft["metadata"] or {})
            meta[to_publish.MARK_KEY] = {"by": args[1], "at": "2026-12-12T09:40:00+00:00", "text_sha": args[2],
                                         "edited_at": self.draft["edited_at"].isoformat()}
            self.draft["metadata"] = meta
            return meta[to_publish.MARK_KEY]
        raise AssertionError(sql[:60])

    async def execute(self, sql, *args):
        if "pg_advisory_xact_lock" in sql:
            return None
        raise AssertionError(f"unexpected write {sql[:60]}")

    @asynccontextmanager
    async def transaction(self):
        yield


@pytest.fixture
def send(monkeypatch):
    """Runs the route handler with a fake connection; returns (call, conn)."""
    monkeypatch.setattr(admin, "ADMIN_SECRET", "zz-aa1406")
    state = {}

    async def read(conn, _tour_id):
        return conn.draft, conn.live

    async def fake_state(conn, tour_id, request=None):
        return {"tour_id": tour_id, "draft": drafts._draft_out(conn.draft)}

    async def audit(conn, **kw):
        conn.audits.append(kw)

    monkeypatch.setattr(drafts, "_read", read)
    monkeypatch.setattr(drafts, "_state", fake_state)
    monkeypatch.setattr(drafts, "write_audit_log", audit)
    monkeypatch.setattr(drafts, "request_actor", lambda _r: "admin:writer-1")

    def call(draft, live=None):
        conn = _Conn(draft, live)
        state["conn"] = conn

        class _Pool:
            @asynccontextmanager
            async def acquire(self, timeout=None):
                yield conn
        req = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(pool=_Pool())), headers={},
                              state=SimpleNamespace())
        return asyncio.run(drafts.send_tour_draft(TOUR, req, x_admin_secret="zz-aa1406")), conn
    return call


def test_send_writes_one_mark_and_one_audit_row(send):
    out, conn = send(_draft(checked=True))
    assert out["already_sent"] is False
    assert len(conn.marks) == 1 and conn.marks[0][1] == "admin:writer-1"
    assert conn.marks[0][2] == human_attest.text_sha(_draft(checked=True))
    assert [a["action"] for a in conn.audits] == ["tour_version.sent_for_approval"]
    assert conn.audits[0]["details"]["text_sha"] == conn.marks[0][2]
    assert out["draft"]["sent_for_approval"]["current"] is True


def test_send_twice_is_idempotent(send):
    d = _draft()
    d["metadata"] = {to_publish.MARK_KEY: _mark(d)}
    out, conn = send(d)
    assert out["already_sent"] is True and conn.marks == [] and conn.audits == []


def test_send_again_after_a_save_writes_a_new_mark(send):
    d = _draft(checked=True)
    d["metadata"] = {to_publish.MARK_KEY: _mark(d, changed=True)}
    out, conn = send(d)
    assert out["already_sent"] is False and len(conn.marks) == 1 and len(conn.audits) == 1


@pytest.mark.parametrize("checked", [None, False])
def test_send_refuses_a_draft_whose_checks_did_not_pass(send, checked):
    """AA-1407 PR 3: Send only after Run checks passed on the text saved now (a save resets them)."""
    with pytest.raises(HTTPException) as exc:
        send(_draft(checked=checked))
    assert exc.value.status_code == 409 and exc.value.detail["code"] == "checks_not_passed"
    assert exc.value.headers["X-Error-Code"] == "checks_not_passed"


def test_send_without_a_draft_is_404(send):
    with pytest.raises(HTTPException) as exc:
        send(None)
    assert exc.value.status_code == 404


def test_send_of_an_unchanged_draft_is_409_no_changes(send):
    d = _draft()
    live = dict(d, id="00000000-0000-4000-8000-0000000014e1")
    with pytest.raises(HTTPException) as exc:
        send(d, live)
    assert exc.value.status_code == 409 and exc.value.detail["code"] == "no_changes"


def test_send_never_publishes():
    src = open(drafts.__file__).read()
    body = src[src.index("async def send_tour_draft"):src.index("@router.delete(\"/tours/{tour_id}/draft\")")]
    assert "process_export" not in body and "status = 'approved'" not in body and "_publish_gate" not in body


def test_the_send_route_needs_content_write_only():
    from api.core.staff_authz import CONTENT_WRITE, POLICY
    assert POLICY[("POST", "/admin/tours/{tour_id}/draft/send")] == CONTENT_WRITE
