"""AA-1407 PR 3 (S313) — Send for approval on fact drafts, supply copy drafts and AA content drafts, and Withdraw.

Without a database: the mark is the newest send / withdraw audit row of the draft and is current only while its stamp
equals the draft's (one SQL expression per kind, used by the send and the counter); a send of a current mark writes
nothing; a withdraw of a draft never sent is refused; the routes need content.write only, never publish and never
notify; an AA content draft that is not publishable is not sent. Real Postgres:
tests/integration/test_aa1407_send_marks_pg.py and test_aa1406_content_to_publish_pg.py. Invented ids only.
"""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timezone

import pytest

from api.core.staff_authz import CONTENT_WRITE, POLICY
from services.aa_content import store as aa_store
from services.content_generation import send_marks, to_publish

AT = datetime(2026, 12, 15, 2, 0, tzinfo=timezone.utc)


class _Conn:
    """The newest mark row (or None) and the draft's stamp; records the audit rows written."""

    def __init__(self, latest=None, stamp="s1"):
        self.latest, self.stamp = latest, stamp
        self.audits: list = []
        self.locks: list = []

    async def execute(self, sql, *args):
        if "pg_advisory_xact_lock" in sql:
            self.locks.append(args[0])
            return None
        if "INSERT INTO acp_shared.audit_log" in sql:
            self.audits.append(args)
            return None
        raise AssertionError(sql[:80])

    async def fetchval(self, sql, *args):
        assert "AS stamp FROM" in sql
        return self.stamp

    async def fetchrow(self, sql, *args):
        assert "acp_shared.audit_log" in sql and args[0].count(":") == 1
        return self.latest

    @asynccontextmanager
    async def transaction(self):
        yield


@pytest.fixture
def audit(monkeypatch):
    rows = []

    async def write(conn, **kw):
        rows.append(kw)
    monkeypatch.setattr(send_marks, "write_audit_log", write)
    return rows


def test_one_stamp_expression_per_kind_for_the_send_and_the_counter():
    sql = " ".join(to_publish.TO_PUBLISH_FROM.split())
    for kind in send_marks.KINDS:
        assert send_marks.STAMP[kind] in send_marks.current_sql(kind)
        assert send_marks.current_sql(kind) in sql
        assert f"'{kind}:' || (" in send_marks.latest_sql(kind, "x.id")
    with pytest.raises(ValueError):
        send_marks.resource_id("wording", "1")


def test_a_send_writes_one_row_and_a_current_mark_writes_nothing(audit):
    conn = _Conn(latest=None, stamp="s1")
    out = asyncio.run(send_marks.send(conn, kind=send_marks.FACTS, item_id=7, actor="admin:w", details={"t": 1}))
    assert out == {"already_sent": False, "stamp": "s1"} and len(audit) == 1
    row = audit[0]
    assert row["action"] == send_marks.SENT and row["resource_type"] == send_marks.RESOURCE
    assert row["resource_id"] == "facts:7" and row["details"]["stamp"] == "s1" and row["actor"] == "admin:w"
    assert conn.locks == ["facts:7"]
    current = _Conn(latest={"action": send_marks.SENT, "actor": "admin:w", "created_at": AT, "stamp": "s1"})
    assert asyncio.run(send_marks.send(current, kind=send_marks.FACTS, item_id=7, actor="admin:w",
                                       details={}))["already_sent"] is True
    assert len(audit) == 1
    changed = _Conn(latest={"action": send_marks.SENT, "actor": "admin:w", "created_at": AT, "stamp": "old"})
    assert asyncio.run(send_marks.send(changed, kind=send_marks.FACTS, item_id=7, actor="admin:w",
                                       details={}))["already_sent"] is False
    assert len(audit) == 2


def test_no_open_draft_is_never_sent(audit):
    with pytest.raises(LookupError):
        asyncio.run(send_marks.send(_Conn(stamp=None), kind=send_marks.SUPPLY, item_id="v", actor="admin:w",
                                    details={}))
    assert audit == []


def test_withdraw_needs_a_send(audit):
    assert asyncio.run(send_marks.withdraw(_Conn(latest=None), kind=send_marks.AA_CONTENT, item_id="c",
                                           actor="admin:w", details={})) is False
    gone = {"action": send_marks.WITHDRAWN, "actor": "admin:w", "created_at": AT, "stamp": None}
    assert asyncio.run(send_marks.withdraw(_Conn(latest=gone), kind=send_marks.AA_CONTENT, item_id="c",
                                           actor="admin:w", details={})) is False
    sent = {"action": send_marks.SENT, "actor": "admin:w", "created_at": AT, "stamp": "s1"}
    assert asyncio.run(send_marks.withdraw(_Conn(latest=sent), kind=send_marks.AA_CONTENT, item_id="c",
                                           actor="admin:w", details={})) is True
    assert [a["action"] for a in audit] == [send_marks.WITHDRAWN]
    assert audit[0]["details"]["sent_by"] == "admin:w"


def test_the_view_says_current_or_changed_and_nothing_after_a_withdraw():
    sent = {"action": send_marks.SENT, "actor": "admin:w", "created_at": AT, "stamp": "s1"}
    assert asyncio.run(send_marks.view(_Conn(latest=sent, stamp="s1"), send_marks.FACTS, 1)) == {
        "by": "admin:w", "at": AT.isoformat(), "current": True}
    assert asyncio.run(send_marks.view(_Conn(latest=sent, stamp="s2"), send_marks.FACTS, 1))["current"] is False
    assert asyncio.run(send_marks.view(_Conn(latest=sent, stamp=None), send_marks.FACTS, 1))["current"] is False
    gone = {**sent, "action": send_marks.WITHDRAWN}
    assert asyncio.run(send_marks.view(_Conn(latest=gone), send_marks.FACTS, 1)) is None
    assert asyncio.run(send_marks.publish_note(_Conn(latest=sent, stamp="s1"), send_marks.FACTS, 1)) == {
        "sent_by": "admin:w", "sent_at": AT.isoformat(), "matches_sent": True}


def test_an_aa_content_draft_that_is_not_publishable_is_not_sent():
    assert aa_store.send_problem("starter_template", {"title": "Walk the Brannoch trail",
                                                      "body_markdown": "A short walk."}) is None
    empty = aa_store.send_problem("starter_template", {"title": "Walk the Brannoch trail", "body_markdown": ""})
    assert empty["code"] == send_marks.CHECKS_NOT_PASSED
    assert aa_store.send_problem("starter_template", None)["code"] == send_marks.CHECKS_NOT_PASSED


@pytest.mark.parametrize("method,path", [
    ("POST", "/admin/tours/{tour_id}/draft/withdraw"),
    ("POST", "/admin/tours/{tour_id}/fact-draft/send"),
    ("POST", "/admin/tours/{tour_id}/fact-draft/withdraw"),
    ("POST", "/admin/supply-content/{entity_id}/versions/{version_id}/send"),
    ("POST", "/admin/supply-content/{entity_id}/versions/{version_id}/withdraw"),
    ("POST", "/admin/aa-content/{content_id}/draft/send"),
    ("POST", "/admin/aa-content/{content_id}/draft/withdraw"),
])
def test_the_routes_need_content_write_only(method, path):
    assert POLICY[(method, path)] == CONTENT_WRITE


def test_send_and_withdraw_never_publish_or_notify():
    from api.routers import admin_supply_content
    from api.routers.admin_pipeline import fact_drafts
    for module, start, end in (
            (fact_drafts, "async def send_fact_draft", "async def _publish_workspace"),
            (admin_supply_content, "async def send_supply_content", "@router.post(\"/{entity_id}/versions/{version_id}"
                                                                     "/reject\""),
            (aa_store, "async def send(", "async def get_version")):
        src = open(module.__file__).read()
        body = src[src.index(start):src.index(end)] if end in src[src.index(start):] else src[src.index(start):]
        for word in ("enforce_publish_gate", "process_export", "status = 'published'", "status = 'approved'",
                     "NotificationService", "shared.notifications"):
            assert word not in body, (module.__name__, word)
    assert "NotificationService" not in open(send_marks.__file__).read()


def test_every_publish_path_records_whether_it_published_the_sent_text():
    from api.routers import admin_supply_content
    from api.routers.admin_pipeline import drafts, fact_drafts
    assert "**_sent_note(draft)" in open(drafts.__file__).read()
    src = open(fact_drafts.__file__).read()
    assert "audit_extra=await _fact_sent_note(conn, d)" in src
    # a sheet draft's note is read while the draft is open: after the decide its stamp is gone (matches_sent false)
    sheet = src[src.index("async def _publish_sheet"):src.index("async def _fact_sent_note")]
    assert sheet.index("sent = await _fact_sent_note(conn, d)") < sheet.index("_FD_DECIDE_SQL")
    assert sheet.index("sent = await _fact_sent_note(conn, d)") < sheet.index("UPDATE silver_aa_internal.raw_tours")
    assert "**sent}" in sheet
    assert "supply_content.sent_draft_published" in open(admin_supply_content.__file__).read()
    assert "await _sent_note(conn, content_id, actor)" in open(aa_store.__file__).read()
