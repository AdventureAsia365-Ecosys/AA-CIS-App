"""AA-1393 (S308) — the tour lifecycle routes that can put a published tour live again refuse the "Content writer".

The route policy gives these routes ``content.write`` (every content role, the Content writer included); on a tour whose
key was ever published they switch a Master back on (or the live version's off), which is publishing. The in-route
check (api/routers/admin_pipeline/_publish.refuse_live_change) refuses a role that sends tour content for approval
(gate.needs_approval) with 403 ``approval_required`` before any lifecycle write:

- PATCH /admin/tours/{id}/restore            (services/tour_lifecycle.restore_source: Master back to active)
- POST  /admin/raw-tours/{id}/set-active     (services/tour_lifecycle.set_active: a superseded Master back on)
- POST  /admin/upload-staging/{id}/decide    with decision ``restore`` (restore_source of the trashed version)
- POST  /admin/upload-staging/{id}/decide    with decision ``replace`` / ``update`` (AA-1401, tour_lifecycle.supersede:
  the live Master switched off and the key's pending reviews dismissed), with LIVE_REPLACE_APPROVAL_MESSAGE; on a key
  never published that holds a review row waiting for an approver, 403 ``held_for_approval``

A key never published (S0/A0 only, no Master) stays hers; an administrator, a content lead and the machine keep their
behaviour (AA-1429: the built-in Content role is refused like the writer) and never pay the published-key read. The
principal is patched (a verified custom session); the check, key_was_published and the handlers are the real code;
the lifecycle actions are mocks that record a call. No DB: a fake connection answers the key reads; invented ids.
"""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

import services.tour_lifecycle as tl
from api.core.staff_authz import MACHINE, ROLE_PERMS, StaffPrincipal
from api.routers import admin
from api.routers.admin_pipeline import _publish, uploads
from api.services import content_publish_gate as gate

SECRET = "zz-aa1393-lifecycle-secret"
TOUR = "00000000-0000-4000-8000-0000000013b1"
TRASHED = "00000000-0000-4000-8000-0000000013b2"
STAGING = "00000000-0000-4000-8000-0000000013b3"
KEY = "00000000-0000-4000-8000-0000000013b4"
WRITER = StaffPrincipal(kind="staff", role="custom_content_writer", auth="cognito",
                        perms=frozenset({"content.read", "content.write", "review.act"}))
WRITER_WHO_PUBLISHES = StaffPrincipal(kind="staff", role="custom_content_plus", auth="cognito",
                                      perms=frozenset({"content.read", "content.write", "content.publish"}))
LEAD = StaffPrincipal(kind="staff", role="content_lead", auth="cognito", perms=frozenset(ROLE_PERMS["content_lead"]))
ADMIN = StaffPrincipal(kind="staff", role="admin", auth="cognito", perms=frozenset(ROLE_PERMS["admin"]))
CONTENT = StaffPrincipal(kind="staff", role="content", auth="cognito", perms=frozenset(ROLE_PERMS["content"]))


class _Conn:
    """key_of answers KEY, the published-key EXISTS answers ``published``; ``reads`` counts both (``reads=False``: any
    read fails the test). The staging row is a pending Restore candidate; the only write allowed is the decide route's
    DELETE of that row after the restore (the lifecycle actions themselves are mocks)."""

    def __init__(self, *, published: bool, reads: bool = True, held: bool = False):
        self.published, self.allow_reads, self.reads, self.deleted = published, reads, 0, []
        self.held = held          # AA-1401: a version of the key holds a review row waiting for an approver

    async def fetchval(self, sql, *a, **k):
        assert self.allow_reads, "no published-key read for a caller that may publish"
        self.reads += 1
        if "review_queue" in sql:
            assert a[1] == list(gate.HELD_SUMMARIES)
            return self.held
        return self.published if "EXISTS" in sql else KEY

    async def fetchrow(self, sql, *a, **k):
        assert "upload_staging" in sql, sql
        return {"id": STAGING, "batch_id": KEY, "tenant_id": KEY, "parsed_payload": "{}",
                "matched_tour_id": TOUR, "matched_source_group_id": KEY}

    async def execute(self, sql, *a, **k):
        assert "DELETE FROM silver_aa_internal.upload_staging" in sql, f"an unexpected write: {sql.strip()[:60]}"
        self.deleted.append(a)
        return "DELETE 1"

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


def _outcome(tour_id):
    return SimpleNamespace(tour_id=tour_id, source_id=KEY, masters_on=[tour_id], summary=lambda: {"action": "x"})


@pytest.fixture
def actions(monkeypatch):
    """The admin secret known, the principal a setter (Content writer by default), every lifecycle action a mock."""
    monkeypatch.delenv("ADMIN_SECRET", raising=False)
    monkeypatch.setattr(admin, "ADMIN_SECRET", SECRET)
    mocks = SimpleNamespace(
        run_lifecycle=AsyncMock(side_effect=lambda _req, _action, tid, **_k: _outcome(tid)),
        set_active=AsyncMock(side_effect=lambda _c, tid, **_k: _outcome(tid)),
        restore_source=AsyncMock(side_effect=lambda _c, tid, **_k: _outcome(tid)),
        supersede=AsyncMock(side_effect=lambda _c, **k: _outcome("00000000-0000-4000-8000-0000000014a1")),
    )
    monkeypatch.setattr(admin, "_run_lifecycle", mocks.run_lifecycle)
    monkeypatch.setattr(tl, "set_active", mocks.set_active)
    monkeypatch.setattr(tl, "restore_source", mocks.restore_source)
    monkeypatch.setattr(tl, "supersede", mocks.supersede)
    monkeypatch.setattr(tl, "run_after_commit", AsyncMock())
    monkeypatch.setattr(tl, "key_of", AsyncMock(return_value=KEY))          # the decide route's own key lookup
    monkeypatch.setattr(tl, "deleted_key_info", AsyncMock(return_value={"deleted": True, "trashed_tour_id": TRASHED}))

    def as_role(principal):
        monkeypatch.setattr(_publish, "_principal", lambda _r: principal)
    as_role(WRITER)
    mocks.as_role = as_role
    return mocks


def _restore(conn):
    return admin.restore_source_tour(TOUR, _request(conn), x_admin_secret=SECRET, x_admin_user_id=None)


def _set_active(conn):
    return uploads.set_tour_active(TOUR, _request(conn), x_admin_secret=SECRET, x_admin_user_id=None)


def _decide_restore(conn):
    return uploads.decide_staging(STAGING, uploads.DecideRequest(decision="restore"), _request(conn),
                                  x_admin_secret=SECRET, x_admin_user_id=None)


ROUTES = {"restore": _restore, "set_active": _set_active, "decide_restore": _decide_restore}


def _called(mocks, route) -> bool:
    return {"restore": mocks.run_lifecycle, "set_active": mocks.set_active,
            "decide_restore": mocks.restore_source}[route].await_count > 0


@pytest.mark.parametrize("route", sorted(ROUTES))
def test_the_content_writer_is_refused_on_a_published_key(actions, route):
    conn = _Conn(published=True)
    with pytest.raises(HTTPException) as e:
        asyncio.run(ROUTES[route](conn))
    assert e.value.status_code == 403, e.value.detail
    assert e.value.headers["X-Error-Code"] == gate.APPROVAL_REQUIRED
    assert e.value.detail["code"] == gate.APPROVAL_REQUIRED
    assert e.value.detail["message"] == _publish.LIVE_CHANGE_APPROVAL_MESSAGE
    assert not _called(actions, route)
    if route == "decide_restore":
        assert conn.deleted == []          # the staging row stays pending for an approver


@pytest.mark.parametrize("route", sorted(ROUTES))
def test_the_content_writer_keeps_a_key_never_published(actions, route):
    conn = _Conn(published=False)
    asyncio.run(ROUTES[route](conn))
    assert _called(actions, route)
    assert conn.reads == 2                 # key_of + the published-key EXISTS


@pytest.mark.parametrize("principal", [ADMIN, LEAD, WRITER_WHO_PUBLISHES, MACHINE],
                         ids=["admin", "content_lead", "custom_with_publish", "machine"])
@pytest.mark.parametrize("route", sorted(ROUTES))
def test_a_caller_who_may_publish_keeps_the_route_without_the_read(actions, route, principal):
    actions.as_role(principal)
    conn = _Conn(published=True, reads=False)
    asyncio.run(ROUTES[route](conn))
    assert _called(actions, route)


@pytest.mark.parametrize("route", sorted(ROUTES))
def test_the_builtin_content_role_is_refused_like_the_writer(actions, route):
    """AA-1429: the built-in Content Team role (review.act without content.publish) sends for approval too."""
    actions.as_role(CONTENT)
    conn = _Conn(published=True)
    with pytest.raises(HTTPException) as e:
        asyncio.run(ROUTES[route](conn))
    assert e.value.status_code == 403 and e.value.headers["X-Error-Code"] == gate.APPROVAL_REQUIRED
    assert not _called(actions, route)


def test_the_check_is_the_publish_gate_rule(monkeypatch):
    """The refusal follows gate.needs_approval: AA-1429, any staff role without content.publish, never the machine."""
    req = _request(_Conn(published=True))
    for principal, refused in ((WRITER, True), (WRITER_WHO_PUBLISHES, False), (CONTENT, True), (LEAD, False),
                               (MACHINE, False)):
        monkeypatch.setattr(_publish, "_principal", lambda _r, p=principal: p)
        assert _publish.hold_for_approval_of(req) is refused, principal.role
        assert gate.needs_approval(principal.perms, machine=principal.kind == "machine") is refused


# ── AA-1401: the Replace / Update decision of an upload staging row on a published key ──────────────────────────────

def _decide(conn, decision):
    return uploads.decide_staging(STAGING, uploads.DecideRequest(decision=decision), _request(conn),
                                  x_admin_secret=SECRET, x_admin_user_id=None)


@pytest.mark.parametrize("decision", ["replace", "update"])
def test_the_content_writer_cannot_replace_a_published_key(actions, decision):
    conn = _Conn(published=True)
    with pytest.raises(HTTPException) as e:
        asyncio.run(_decide(conn, decision))
    assert e.value.status_code == 403, e.value.detail
    assert e.value.headers["X-Error-Code"] == gate.APPROVAL_REQUIRED
    assert e.value.detail == {"code": gate.APPROVAL_REQUIRED, "message": _publish.LIVE_REPLACE_APPROVAL_MESSAGE}
    assert actions.supersede.await_count == 0
    assert conn.deleted == []              # the staging row stays pending for an approver


@pytest.mark.parametrize("decision", ["keep_both", "create_new"])
def test_the_content_writer_keeps_keep_both_and_create_new_on_a_published_key(actions, decision):
    conn = _Conn(published=True, reads=False)          # nothing live changes: no published-key read
    out = asyncio.run(_decide(conn, decision))
    assert out["committed"] is True
    assert actions.supersede.await_args.kwargs["decision"] == decision
    assert len(conn.deleted) == 1


@pytest.mark.parametrize("decision", ["replace", "update"])
def test_the_content_writer_replaces_a_key_never_published(actions, decision):
    conn = _Conn(published=False)
    out = asyncio.run(_decide(conn, decision))
    assert out["committed"] is True and actions.supersede.await_count == 1
    assert conn.reads == 3                 # key_of + the published-key EXISTS + the held-row EXISTS


@pytest.mark.parametrize("decision", ["replace", "update"])
def test_the_content_writer_cannot_replace_a_key_holding_a_row_for_an_approver(actions, decision):
    conn = _Conn(published=False, held=True)
    with pytest.raises(HTTPException) as e:
        asyncio.run(_decide(conn, decision))
    assert e.value.status_code == 403
    assert e.value.detail == {"code": gate.HELD_FOR_APPROVAL, "message": _publish.HELD_REPLACE_APPROVAL_MESSAGE}
    assert actions.supersede.await_count == 0 and conn.deleted == []


@pytest.mark.parametrize("principal", [ADMIN, LEAD, WRITER_WHO_PUBLISHES, MACHINE],
                         ids=["admin", "content_lead", "custom_with_publish", "machine"])
@pytest.mark.parametrize("decision", ["replace", "update"])
def test_an_approver_replaces_without_the_read(actions, decision, principal):
    actions.as_role(principal)
    conn = _Conn(published=True, reads=False, held=True)
    out = asyncio.run(_decide(conn, decision))
    assert out["committed"] is True and actions.supersede.await_count == 1


def test_bypass_never_reads_the_key(actions):
    conn = _Conn(published=True, reads=False)
    assert asyncio.run(_decide(conn, "bypass"))["committed"] is False


def _staging_row(*, published, held, matched=TOUR):
    return {"staging_id": STAGING, "parsed_payload": "{}", "matched_tour_id": matched,
            "matched_source_group_id": KEY if matched else None, "decision": "pending", "created_at": None,
            "src_name": "Velmora Ridge Walk", "src_summary": None, "country": "Laos", "price_raw": None,
            "provider": None, "ingest_at": None, "source_status": "active", "deleted_at": None,
            "matched_deleted": False, "key_deleted_at": None, "matched_hand_made": False,
            "matched_published": published, "matched_held": held, "sku": None, "duration": None,
            "src_itineraries": None, "sale_state": None}


class _ListConn:
    def __init__(self, rows):
        self.rows, self.args = rows, None

    async def fetch(self, sql, *a, **k):
        assert "published_tours" in sql and "review_queue" in sql
        self.args = a
        return self.rows


@pytest.mark.parametrize("principal, expected", [
    (WRITER, [True, True, False, False]),
    (LEAD, [False, False, False, False]),
    (CONTENT, [True, True, False, False]),    # AA-1429
    (MACHINE, [False, False, False, False]),
], ids=["writer", "content_lead", "content", "machine"])
def test_the_staging_list_says_when_replace_needs_an_approver(actions, principal, expected):
    actions.as_role(principal)
    conn = _ListConn([_staging_row(published=True, held=False), _staging_row(published=False, held=True),
                      _staging_row(published=False, held=False), _staging_row(published=False, held=False,
                                                                              matched=None)])
    out = asyncio.run(uploads.list_upload_staging(KEY, _request(conn), x_admin_secret=SECRET))
    assert [i["replace_needs_approver"] for i in out["items"]] == expected
    assert [i["matched_published"] for i in out["items"]] == [True, False, False, False]
    assert conn.args == (KEY, list(gate.HELD_SUMMARIES))
