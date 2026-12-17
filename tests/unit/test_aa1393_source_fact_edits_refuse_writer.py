"""AA-1393 (S308) — editing a published tour's source facts refuses the "Content writer".

PATCH /admin/tours/{id}/raw and PATCH /admin/tours/{id}/country are ``content.write`` (every content role, the Content
writer included) and write silver_aa_internal.raw_tours, whose country, duration, group size, inclusions and exclusions
the live view (catalog._live_tour, CIS 516) serves for a published tour: an edit there changes live facts without a
publish. The in-route check (tour_detail._refuse_live_facts → _publish.refuse_live_change) refuses a role that sends
tour content for approval (gate.needs_approval) with 403 ``approval_required`` before any write when the tour's key
was ever published. A key never published stays hers; an administrator, a content lead, a custom role holding
content.publish and the machine keep their behaviour (AA-1429: the built-in Content role is refused like the writer)
and never pay the published-key read.

The principal is patched (a verified custom session); the check, key_was_published and the handlers are the real
code; the history row, the audit row and the fan-out are mocks. No DB: a fake connection answers the reads; invented
ids.
"""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

import services.acp_shared.audit_log as audit_log
from api.core.staff_authz import MACHINE, ROLE_PERMS, StaffPrincipal
from api.routers import admin
from api.routers.admin_pipeline import _publish, tour_detail
from api.routers.admin_pipeline._shared import CountryUpdateRequest
from api.services import content_publish_gate as gate

SECRET = "zz-aa1393-facts-secret"
TOUR = "00000000-0000-4000-8000-0000000013c1"
KEY = "00000000-0000-4000-8000-0000000013c4"
NOW = datetime(2026, 12, 8, tzinfo=timezone.utc)
WRITER = StaffPrincipal(kind="staff", role="custom_content_writer", auth="cognito",
                        perms=frozenset({"content.read", "content.write", "review.act"}))
WRITER_WHO_PUBLISHES = StaffPrincipal(kind="staff", role="custom_content_plus", auth="cognito",
                                      perms=frozenset({"content.read", "content.write", "content.publish"}))
LEAD = StaffPrincipal(kind="staff", role="content_lead", auth="cognito", perms=frozenset(ROLE_PERMS["content_lead"]))
ADMIN = StaffPrincipal(kind="staff", role="admin", auth="cognito", perms=frozenset(ROLE_PERMS["admin"]))
CONTENT = StaffPrincipal(kind="staff", role="content", auth="cognito", perms=frozenset(ROLE_PERMS["content"]))


class _Conn:
    """key_of answers KEY and the published-key EXISTS answers ``published`` (``key_reads`` counts both;
    ``key_reads_allowed=False``: either fails the test). The locked row read answers the old values; the UPDATE of
    raw_tours is recorded in ``writes``."""

    def __init__(self, *, published: bool, key_reads_allowed: bool = True):
        self.published, self.key_reads_allowed, self.key_reads, self.writes = published, key_reads_allowed, 0, []

    def _key_read(self, sql):
        assert self.key_reads_allowed, "no published-key read for a caller that may publish"
        self.key_reads += 1
        return self.published if "EXISTS" in sql else KEY

    async def fetchval(self, sql, *a, **k):
        if "UPDATE silver_aa_internal.raw_tours" in sql:
            self.writes.append(sql)
            return NOW
        return self._key_read(sql)

    async def fetchrow(self, sql, *a, **k):
        if "UPDATE silver_aa_internal.raw_tours" in sql:
            self.writes.append(sql)
            return {"tour_id": TOUR, "changed_at": NOW}
        assert "FOR UPDATE" in sql, sql
        return {"country": "Thailand", "duration": "3 days", "inclusions": "Old invented list",
                "entry_origin_probe": None}

    @asynccontextmanager
    async def transaction(self):
        yield


class _Pool:
    def __init__(self, conn):
        self.conn = conn

    @asynccontextmanager
    async def acquire(self, timeout=None):
        yield self.conn


def _request(conn, body=None):
    req = SimpleNamespace(headers={"x-admin-role": "content"}, state=SimpleNamespace(),
                          app=SimpleNamespace(state=SimpleNamespace(pool=_Pool(conn))))
    req.json = AsyncMock(return_value=dict(body or {}))
    return req


@pytest.fixture
def setup(monkeypatch):
    """The admin secret known, the principal a setter (Content writer by default), history / audit / fan-out mocks."""
    monkeypatch.delenv("ADMIN_SECRET", raising=False)
    monkeypatch.setattr(admin, "ADMIN_SECRET", SECRET)
    monkeypatch.setattr(tour_detail, "record_raw_revision", AsyncMock(return_value=7))
    monkeypatch.setattr(tour_detail, "_source_fanout_raw", AsyncMock())
    monkeypatch.setattr(audit_log, "write_audit_log", AsyncMock())

    def as_role(principal):
        monkeypatch.setattr(_publish, "_principal", lambda _r: principal)
    as_role(WRITER)
    return SimpleNamespace(as_role=as_role)


def _raw(conn):
    return tour_detail.update_raw_tour_fields(
        TOUR, _request(conn, {"duration": "4 days", "inclusions": "New invented list"}), x_admin_secret=SECRET)


def _country(conn):
    return tour_detail.update_tour_country(TOUR, CountryUpdateRequest(country="Vietnam"), _request(conn),
                                           x_admin_secret=SECRET)


ROUTES = {"raw": _raw, "country": _country}


@pytest.mark.parametrize("route", sorted(ROUTES))
def test_the_content_writer_is_refused_on_a_published_tour(setup, route):
    conn = _Conn(published=True)
    with pytest.raises(HTTPException) as e:
        asyncio.run(ROUTES[route](conn))
    assert e.value.status_code == 403, e.value.detail
    assert e.value.headers["X-Error-Code"] == gate.APPROVAL_REQUIRED
    assert e.value.detail["code"] == gate.APPROVAL_REQUIRED
    assert e.value.detail["message"] == _publish.LIVE_FACTS_APPROVAL_MESSAGE
    assert conn.writes == []
    assert tour_detail.record_raw_revision.await_count == 0
    assert tour_detail._source_fanout_raw.await_count == 0


@pytest.mark.parametrize("route", sorted(ROUTES))
def test_the_content_writer_keeps_a_tour_never_published(setup, route):
    conn = _Conn(published=False)
    out = asyncio.run(ROUTES[route](conn))
    assert out["tour_id"] == TOUR
    assert len(conn.writes) == 1
    assert conn.key_reads == 2             # key_of + the published-key EXISTS
    assert tour_detail._source_fanout_raw.await_count == 1


@pytest.mark.parametrize("route", sorted(ROUTES))
def test_the_builtin_content_role_is_refused_like_the_writer(setup, route):
    """AA-1429: the built-in Content Team role (no content.publish) gets the same 403 before any write."""
    setup.as_role(CONTENT)
    conn = _Conn(published=True)
    with pytest.raises(HTTPException) as e:
        asyncio.run(ROUTES[route](conn))
    assert e.value.status_code == 403 and e.value.headers["X-Error-Code"] == gate.APPROVAL_REQUIRED
    assert conn.writes == []


@pytest.mark.parametrize("principal", [ADMIN, LEAD, WRITER_WHO_PUBLISHES, MACHINE],
                         ids=["admin", "content_lead", "custom_with_publish", "machine"])
@pytest.mark.parametrize("route", sorted(ROUTES))
def test_a_caller_who_may_publish_keeps_the_edit_without_the_read(setup, route, principal):
    setup.as_role(principal)
    conn = _Conn(published=True, key_reads_allowed=False)
    out = asyncio.run(ROUTES[route](conn))
    assert out["tour_id"] == TOUR
    assert len(conn.writes) == 1
