"""AA-1429 (S314, owner meeting 17/12) — anyone without ``content.publish`` sends tour content for approval and has the
daily AI limit, built-in roles included.

Before: ``content_publish_gate.needs_approval`` routed only CUSTOM roles to approval, so the built-in Content Team role
(``content``: review.act, no content.publish) published alone while ``cis.content.publish_two_person`` was off, and its
S1 runs had no daily AI limit. Now:

1. The rule (pure): a staff role without content.publish needs approval whatever the switch; a role with it publishes;
   the machine (the secret session without a role) is not a person and keeps its behaviour.
2. Every person-triggered publish route (the AA-1393 route table) refuses the built-in content role with 403
   ``approval_required``, switch off AND on, before any write; the approve-batch route too; administrators, the
   business owner (an administrator with the owner flag) and content leads go through.
3. Its S1 runs are held for approval (the server decides, never the body).
4. The daily AI limit (services/content_generation/s1_daily_cap.py) applies to it: the ledger is read and an
   over-limit start is refused before anything is queued; the sync run answers 409 async_only. A custom role, with or
   without content.publish, stays capped (AA-1410 unchanged); an administrator, a content lead and the machine never
   read the ledger.
5. The session hint and Today's bands follow the same rule.

No DB, no model call: fake connections and requests; invented ids only.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException

from api.core.staff_authz import ROLE_PERMS, StaffPrincipal, principal_from_role
from api.routers import admin_my_work as mw
from api.routers import admin_pipeline, admin_session
from api.routers.admin_pipeline import _publish, review_batch, runs
from api.services import content_publish_gate as gate
from services.content_generation import s1_daily_cap as cap
from tests.unit import test_aa1393_publish_routes_refuse_writer as routes_1393

NOW = datetime(2026, 12, 17, 9, 0, tzinfo=timezone.utc)
TOUR = "71429000-0000-4000-8000-000000000001"
PERSON_ID = "71429000-0000-4000-8000-0000000000a1"
REVIEW = "71429000-0000-4000-8000-0000000000b1"

CONTENT = StaffPrincipal(kind="staff", role="content", auth="cognito", perms=frozenset(ROLE_PERMS["content"]))
ADMIN = StaffPrincipal(kind="staff", role="admin", auth="cognito", perms=frozenset(ROLE_PERMS["admin"]))
OWNER = StaffPrincipal(kind="staff", role="admin", auth="cognito", perms=frozenset(ROLE_PERMS["admin"]),
                       is_owner=True)   # the business owner: an administrator with the owner flag
LEAD = StaffPrincipal(kind="staff", role="content_lead", auth="cognito", perms=frozenset(ROLE_PERMS["content_lead"]))
# CIS 532: the "Content writer" custom role of the Content + B2B desk preset (no content.publish)
WRITER = StaffPrincipal(kind="staff", role="custom_content_writer", auth="cognito",
                        perms=frozenset({"content.read", "content.write", "review.act", "photos.write"}))
CUSTOM_PUBLISHER = StaffPrincipal(kind="staff", role="custom_zz_lead", auth="cognito",
                                  perms=frozenset({"content.read", "content.write", "review.act", "content.publish"}))
MACHINE = principal_from_role(None)


# ── 1. The rule ─────────────────────────────────────────────────────────────────────────────────────────────────────

def test_the_built_in_content_role_holds_review_act_without_content_publish():
    assert "review.act" in CONTENT.perms and "content.publish" not in CONTENT.perms


@pytest.mark.parametrize("principal,needs", [
    (CONTENT, True), (WRITER, True), (CUSTOM_PUBLISHER, False), (ADMIN, False), (OWNER, False), (LEAD, False),
    (MACHINE, False),
], ids=["content", "custom_writer", "custom_publisher", "admin", "business_owner", "content_lead", "machine"])
def test_needs_approval_is_no_content_publish_for_every_staff_role(principal, needs):
    assert gate.needs_approval(principal.perms, machine=principal.kind == "machine") is needs


@pytest.mark.parametrize("switch", [False, True])
def test_the_built_in_content_role_is_refused_whatever_the_switch(switch):
    assert gate.refusal(switch=switch, perms=CONTENT.perms, actor="admin:zz-1", author=None) == gate.APPROVAL_REQUIRED


def test_the_old_positional_custom_argument_is_refused():
    """A caller still passing the AA-1393 ``custom`` flag positionally fails loudly instead of meaning ``machine``."""
    with pytest.raises(TypeError):
        gate.needs_approval(CONTENT.perms, False)   # type: ignore[misc]


# ── 2. The publish routes ───────────────────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def as_role(monkeypatch):
    """The AA-1393 route fixture (admin secret, request actor), with the switch value a parameter."""
    monkeypatch.delenv("ADMIN_SECRET", raising=False)
    monkeypatch.setattr(routes_1393.admin, "ADMIN_SECRET", routes_1393.SECRET)
    monkeypatch.setattr(_publish, "request_actor", lambda _r: "admin:zz-1429")

    def _set(principal, *, switch=False):
        monkeypatch.setattr(gate, "switch_on", AsyncMock(return_value=switch))
        monkeypatch.setattr(_publish, "_principal", lambda _r: principal)
    return _set


@pytest.mark.parametrize("switch", [False, True], ids=["switch_off", "switch_on"])
@pytest.mark.parametrize("route", sorted(routes_1393.ROUTES))
def test_the_built_in_content_role_is_refused_on_every_publish_route(monkeypatch, as_role, route, switch):
    as_role(CONTENT, switch=switch)
    with pytest.raises(HTTPException) as e:
        asyncio.run(routes_1393.ROUTES[route](monkeypatch))
    assert e.value.status_code == 403, e.value.detail
    assert e.value.headers["X-Error-Code"] == gate.APPROVAL_REQUIRED
    assert e.value.detail["code"] == gate.APPROVAL_REQUIRED


@pytest.mark.parametrize("principal", [CONTENT, WRITER], ids=["content", "custom_writer"])
def test_approve_batch_refuses_before_any_row(as_role, principal):
    as_role(principal)

    class _NoRowRead(routes_1393._Conn):
        async def fetch(self, *a, **k):
            raise AssertionError("no eligible-row read for a role whose approval goes to someone else")

    req = routes_1393._request(_NoRowRead())
    body = review_batch.ApproveBatchBody(review_ids=[REVIEW])
    with pytest.raises(HTTPException) as e:
        asyncio.run(review_batch.admin_approve_review_batch(req, body=body, x_admin_secret=routes_1393.SECRET))
    assert e.value.status_code == 403 and e.value.headers["X-Error-Code"] == gate.APPROVAL_REQUIRED


@pytest.mark.parametrize("principal", [ADMIN, OWNER, LEAD, CUSTOM_PUBLISHER],
                         ids=["admin", "business_owner", "content_lead", "custom_publisher"])
@pytest.mark.parametrize("switch", [False, True], ids=["switch_off", "switch_on"])
def test_a_publisher_passes_the_gate(as_role, principal, switch):
    as_role(principal, switch=switch)
    req = routes_1393._request(routes_1393._Conn())
    # nobody else wrote the version: the gate lets a content.publish holder through, switch on or off
    assert asyncio.run(_publish.enforce_publish_gate(object(), req, editors=["admin:zz-someone-else"])) is None


def test_the_writer_role_still_withdraws_by_closing_a_row_that_is_not_held(monkeypatch, as_role):
    """The withdraw / approve flow is unchanged: the built-in content role closes a row that is not held."""
    as_role(CONTENT)
    monkeypatch.setattr(routes_1393.review, "_record_review_reason", AsyncMock())
    conn = routes_1393._ReviewConn(held=False)
    asyncio.run(routes_1393.CLOSERS["dismiss"](routes_1393._request(conn)))
    assert len(conn.closed) == 1


def test_the_built_in_content_role_never_closes_a_held_row(as_role):
    as_role(CONTENT)
    conn = routes_1393._ReviewConn(held=True)
    with pytest.raises(HTTPException) as e:
        asyncio.run(routes_1393.CLOSERS["dismiss"](routes_1393._request(conn)))
    assert e.value.status_code == 403 and e.value.headers["X-Error-Code"] == gate.HELD_FOR_APPROVAL
    assert conn.closed == []


# ── 3. S1 runs are held ─────────────────────────────────────────────────────────────────────────────────────────────

class _Conn:
    def __init__(self, row=None):
        self.row, self.calls = row, []

    def transaction(self):
        class _Tx:
            async def __aenter__(self_inner):
                return None

            async def __aexit__(self_inner, *exc):
                return False
        return _Tx()

    async def execute(self, sql, *args):
        self.calls.append((sql, args))

    async def fetch(self, sql, *args):      # AA-1305: no other job is rewriting the tour
        return []

    async def fetchrow(self, sql, *args):
        self.calls.append((sql, args))
        return self.row


class _Pool:
    def __init__(self, conn):
        self.conn = conn

    def acquire(self):
        conn = self.conn

        class _Acq:
            async def __aenter__(self_inner):
                return conn

            async def __aexit__(self_inner, *exc):
                return False
        return _Acq()


def _request(principal, admin_id=PERSON_ID, pool=None):
    identity = SimpleNamespace(admin_id=admin_id, auth="cognito") if admin_id else None
    return SimpleNamespace(headers={}, scope={"state": {"staff_identity": identity}},
                           app=SimpleNamespace(state=SimpleNamespace(pool=pool)), principal=principal)


@pytest.fixture
def as_caller(monkeypatch):
    monkeypatch.setattr(_publish, "_principal", lambda r: getattr(r, "principal", None) or MACHINE)
    monkeypatch.setattr(runs, "verify_admin_secret", lambda _s: None)

    async def no_lock(_request, _ids):
        return []

    monkeypatch.setattr(runs, "_refuse_locked", no_lock)

    async def limits():
        return 10, 10.0   # the setting values are read by the real code; fixed here (no settings table)

    monkeypatch.setattr(cap, "_limits", limits)


@pytest.mark.parametrize("principal,held", [
    (CONTENT, True), (WRITER, True), (ADMIN, False), (OWNER, False), (LEAD, False), (CUSTOM_PUBLISHER, False),
    (None, False),
], ids=["content", "custom_writer", "admin", "business_owner", "content_lead", "custom_publisher", "machine"])
def test_an_s1_run_is_held_for_every_role_without_content_publish(as_caller, principal, held):
    assert _publish.hold_for_approval_of(_request(principal)) is held


def test_the_built_in_content_roles_async_run_carries_the_hold(as_caller, monkeypatch):
    async def usage(_conn, _actor, _since):
        return cap.Usage(0, 0.0)

    monkeypatch.setattr(cap, "read_usage", usage)
    enqueue = AsyncMock(return_value=("job-1429", True))
    req = admin_pipeline.TourRunRequest(tour_id=TOUR, batch_id="b-1429", tenant_id="aa_internal",
                                        hold_for_approval=False)   # the body never decides
    with patch("shared.jobs.registry.enqueue", enqueue):
        asyncio.run(runs.run_tour_async(req, _request(CONTENT, pool=_Pool(_Conn())), x_admin_secret="s",
                                        x_admin_user_id=None))
    assert enqueue.call_args.args[2]["hold_for_approval"] is True


# ── 4. The daily AI limit ───────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("principal,capped", [
    (CONTENT, True), (WRITER, True), (CUSTOM_PUBLISHER, True),   # a custom role stays capped (AA-1410)
    (ADMIN, False), (OWNER, False), (LEAD, False), (None, False),
], ids=["content", "custom_writer", "custom_publisher", "admin", "business_owner", "content_lead", "machine"])
def test_who_is_capped(as_caller, principal, capped):
    assert cap.is_capped(_request(principal)) is capped


def test_the_built_in_content_role_reads_its_own_usage_of_today(as_caller):
    conn = _Conn(row={"tours_used": 4, "usd_used": 1.5})
    d = asyncio.run(cap.check(_Pool(conn), _request(CONTENT), 1, now=NOW))
    assert d.applies and d.allowed and d.tours_left == 6
    sql, args = conn.calls[0]
    assert sql == cap.USAGE_SQL and args[0] == f"admin:{PERSON_ID}"


def test_the_built_in_content_role_over_the_limit_is_refused_before_queueing(as_caller, monkeypatch):
    async def usage(_conn, _actor, _since):
        return cap.Usage(10, 0.5)

    monkeypatch.setattr(cap, "read_usage", usage)
    enqueue = AsyncMock()
    req = admin_pipeline.TourRunRequest(tour_id=TOUR, batch_id="b-1429", tenant_id="aa_internal")
    with patch("shared.jobs.registry.enqueue", enqueue), pytest.raises(HTTPException) as e:
        asyncio.run(runs.run_tour_async(req, _request(CONTENT, pool=_Pool(_Conn())), x_admin_secret="s",
                                        x_admin_user_id=None))
    assert e.value.status_code == 409 and e.value.detail["code"] == cap.CODE
    enqueue.assert_not_called()


def test_the_built_in_content_role_has_no_sync_run(as_caller, monkeypatch):
    async def usage(_conn, _actor, _since):
        return cap.Usage(0, 0.0)

    monkeypatch.setattr(cap, "read_usage", usage)
    req = admin_pipeline.TourRunRequest(tour_id=TOUR, batch_id="b-1429", tenant_id="aa_internal")
    with pytest.raises(HTTPException) as e:
        asyncio.run(runs.run_tour(req, _request(CONTENT, pool=_Pool(_Conn())), x_admin_secret="s"))
    assert e.value.status_code == 409 and e.value.headers["X-Error-Code"] == cap.ASYNC_ONLY


@pytest.mark.parametrize("principal", [ADMIN, LEAD, None], ids=["admin", "content_lead", "machine"])
def test_a_publisher_never_reads_the_ledger(as_caller, principal):
    class _NoRead(_Conn):
        async def fetchrow(self, *a, **k):
            raise AssertionError("no ledger read for an uncapped caller")

    assert asyncio.run(cap.check(_Pool(_NoRead()), _request(principal), 99, now=NOW)) is cap.NOT_CAPPED


# ── 5. What the pages are told ──────────────────────────────────────────────────────────────────────────────────────

# A built-in role that may write tour content but neither publishes nor acts on reviews (none exists today): the hint
# still says "approval_required", the same answer the publish routes give it.
BUILT_IN_WRITE_ONLY = StaffPrincipal(kind="staff", role="ai_ops", auth="cognito",
                                     perms=frozenset({"content.read", "content.write"}))


@pytest.mark.parametrize("principal,mode", [
    (CONTENT, "approval_required"), (WRITER, "approval_required"), (ADMIN, "publishes"), (OWNER, "publishes"),
    (LEAD, "publishes"), (CUSTOM_PUBLISHER, "publishes"), (principal_from_role("finance"), None),
    (BUILT_IN_WRITE_ONLY, "approval_required"),
], ids=["content", "custom_writer", "admin", "business_owner", "content_lead", "custom_publisher", "finance",
        "built_in_content_write_without_review_act"])
def test_the_session_hint(principal, mode):
    assert admin_session.content_publish_mode(principal) == mode


def test_today_gives_the_built_in_content_role_the_writers_band():
    perms = CONTENT.perms
    assert mw.publish_kinds(perms) == frozenset()
    groups = {t.key: t.group for t in mw.tiles_for(perms, "content")}
    assert groups["review_waiting"] == mw.WATCH and groups["review_assigned_to_me"] == mw.WORK
    assert groups["sent_for_approval"] == mw.WATCH and mw.APPROVE not in groups.values()
    assert mw.publish_kinds(OWNER.perms) == frozenset({"tour", "supply", "aa_content"})
