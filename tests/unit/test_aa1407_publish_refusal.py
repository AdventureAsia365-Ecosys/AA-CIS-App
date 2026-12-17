"""AA-1407 — the GET payloads say who approves instead of offering a button the publish gate refuses.

``_publish.publish_refusal_of`` is the one decision: ``enforce_publish_gate`` raises its code, and the payload flags
(``publish_refusal`` / ``publish_refusal_message``) carry it, computed with the SAME editors each publish route counts.
So the flag can never disagree with the 403 (the table test below), and a flag never opens a route (the writer's
publish still answers 403 ``approval_required``, byte for byte). The session hint adds ``content_publish`` for the list
pages: ``approval_required`` with no DB read for a custom role without content.publish; the switch read only for a
review.act role without content.publish. No DB: patched principal, patched switch, fake reads; invented ids.
"""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

from api.core.staff_authz import ROLE_PERMS, StaffPrincipal, principal_from_role
from api.routers import admin_session, admin_supply_content
from api.routers.admin_pipeline import _publish, drafts, review, tour_detail
from api.services import content_publish_gate as gate

ME = "00000000-0000-4000-8000-000000001407"
OTHER = "00000000-0000-4000-8000-0000000014a7"
TOUR = "00000000-0000-4000-8000-0000000014b7"
WRITER = StaffPrincipal(kind="staff", role="custom_content_writer", auth="cognito",
                        perms=frozenset({"content.read", "content.write", "review.act"}))
CUSTOM_PUBLISHER = StaffPrincipal(kind="staff", role="custom_content_plus", auth="cognito",
                                  perms=frozenset({"content.read", "content.write", "content.publish"}))
CONTENT = StaffPrincipal(kind="staff", role="content", auth="cognito", perms=frozenset(ROLE_PERMS["content"]))
ADMIN = StaffPrincipal(kind="staff", role="admin", auth="cognito", perms=frozenset(ROLE_PERMS["admin"]))
LEAD = StaffPrincipal(kind="staff", role="content_lead", auth="cognito", perms=frozenset(ROLE_PERMS["content_lead"]))


class _Pool:
    def __init__(self, conn=None):
        self.conn = conn if conn is not None else object()

    @asynccontextmanager
    async def acquire(self, timeout=None):
        yield self.conn


def _request(conn=None):
    return SimpleNamespace(headers={"x-admin-role": "content", "x-admin-user-id": ME}, state=SimpleNamespace(),
                           app=SimpleNamespace(state=SimpleNamespace(pool=_Pool(conn))))


@pytest.fixture
def setup(monkeypatch):
    """A setter of (principal, switch); the switch read counts its calls."""
    state = SimpleNamespace(switch=False, reads=0)

    async def switch_on(_conn):
        state.reads += 1
        return state.switch

    monkeypatch.setattr(gate, "switch_on", switch_on)

    def set_(principal, switch=False):
        state.switch = switch
        monkeypatch.setattr(_publish, "_principal", lambda _r: principal)
    state.set = set_
    return state


CASES = [
    # (principal, switch, editors, expected)
    (WRITER, False, [], gate.APPROVAL_REQUIRED),
    (WRITER, True, [f"admin:{OTHER}"], gate.APPROVAL_REQUIRED),
    (CONTENT, False, [], gate.APPROVAL_REQUIRED),       # AA-1429: the built-in content role sends for approval
    (CONTENT, True, [], gate.APPROVAL_REQUIRED),
    (ADMIN, True, [f"admin:{ME}"], gate.SAME_PERSON),
    (ADMIN, True, [f"admin:{OTHER}"], None),
    (ADMIN, False, [f"admin:{ME}"], None),
    (LEAD, True, [None, f"admin:{ME}"], gate.SAME_PERSON),
    (CUSTOM_PUBLISHER, False, [], None),
    (CUSTOM_PUBLISHER, True, [f"admin:{ME}"], gate.SAME_PERSON),
]
CASE_IDS = ["writer_off", "writer_on", "content_off", "content_on", "admin_author_on", "admin_other_on",
            "admin_author_off", "lead_author_on", "custom_publisher_off", "custom_publisher_author_on"]


@pytest.mark.parametrize("principal, switch, editors, expected", CASES, ids=CASE_IDS)
def test_the_flag_is_the_code_the_gate_raises(setup, principal, switch, editors, expected):
    setup.set(principal, switch)
    req = _request()
    assert asyncio.run(_publish.publish_refusal_of(object(), req, editors=editors)) == expected
    if expected is None:
        assert asyncio.run(_publish.enforce_publish_gate(object(), req, editors=editors)) is None
        return
    with pytest.raises(HTTPException) as e:
        asyncio.run(_publish.enforce_publish_gate(object(), req, editors=editors))
    assert e.value.status_code == 403
    assert e.value.detail == {"code": expected, "message": gate.MESSAGES[expected]}       # body unchanged
    assert e.value.headers == {"X-Error-Code": expected}


def test_refusal_fields_carry_the_gate_message():
    assert _publish.refusal_fields(None) == {"publish_refusal": None, "publish_refusal_message": None}
    assert _publish.refusal_fields(gate.APPROVAL_REQUIRED) == {
        "publish_refusal": gate.APPROVAL_REQUIRED, "publish_refusal_message": gate.MESSAGES[gate.APPROVAL_REQUIRED]}


# ── payloads ────────────────────────────────────────────────────────────────────────────────────────────────────

def _draft(author=None, editors=()):
    return {"id": "d1", "version_num": 4, "parent_version_num": 3, "edit_reason": "r", "author_id": author,
            "edit_diff": {"editors": list(editors)} if editors else None, "reviewed_by": None,
            "revalidate_passed": None, "created_at": None, "edited_at": None}


@pytest.fixture
def draft_state(monkeypatch):
    holder = SimpleNamespace(draft=None)
    monkeypatch.setattr(drafts, "_read", AsyncMock(side_effect=lambda _c, _t: (holder.draft, None)))
    monkeypatch.setattr(drafts.human_lock, "lock_of", AsyncMock(return_value=None))
    monkeypatch.setattr(drafts.td, "fields_of", lambda _d: {})
    monkeypatch.setattr(drafts, "facts_editors", AsyncMock(return_value=[]))
    return holder


def test_the_draft_view_flags_the_writer(setup, draft_state):
    setup.set(WRITER)
    draft_state.draft = _draft()
    out = asyncio.run(drafts._state(object(), TOUR, _request()))
    assert out["publish_refusal"] == gate.APPROVAL_REQUIRED
    assert out["publish_refusal_message"] == gate.MESSAGES[gate.APPROVAL_REQUIRED]


def test_the_draft_view_flags_its_author_when_the_switch_is_on(setup, draft_state):
    setup.set(ADMIN, switch=True)
    draft_state.draft = _draft(author=f"admin:{ME}")
    assert asyncio.run(drafts._state(object(), TOUR, _request()))["publish_refusal"] == gate.SAME_PERSON
    draft_state.draft = _draft(author=f"admin:{OTHER}")
    assert asyncio.run(drafts._state(object(), TOUR, _request()))["publish_refusal"] is None


def test_the_draft_view_has_no_flag_without_a_draft_or_a_request(setup, draft_state):
    setup.set(WRITER)
    assert asyncio.run(drafts._state(object(), TOUR, _request()))["publish_refusal"] is None
    draft_state.draft = _draft()
    assert asyncio.run(drafts._state(object(), TOUR))["publish_refusal"] is None


class _VersionsConn:
    def __init__(self, rows):
        self.rows = rows

    async def fetch(self, sql, *a, **k):
        assert "gc.status" in sql and "gc.edit_diff" in sql and "gc.reviewed_by" in sql
        return self.rows


def _version(num, status, reviewed_by=None):
    return {"id": f"v{num}", "version_num": num, "model_id": None, "status": status, "edit_diff": None,
            "reviewed_by": reviewed_by, "quality_score": None, "score_brand": None, "score_seo": None,
            "score_structure": None, "score_quality": None, "metadata": None, "created_at": None,
            "is_current": False, "fix_pass_applied": None, "fix_pass_fields": None, "brand_audit_status": None,
            "brand_audit_codes": None, "brand_audit_issues": None}


def test_the_versions_list_flags_approved_versions_only(setup, monkeypatch):
    monkeypatch.setattr(tour_detail, "verify_admin_secret", lambda _s: None)
    monkeypatch.setattr(_publish, "facts_editors", AsyncMock(return_value=[]))
    conn = _VersionsConn([_version(3, "approved", reviewed_by=ME), _version(2, "hitl"), _version(1, "approved")])
    setup.set(WRITER)
    out = asyncio.run(tour_detail.list_tour_versions(TOUR, _request(conn), x_admin_secret="x"))["versions"]
    assert [v["publish_refusal"] for v in out] == [gate.APPROVAL_REQUIRED, None, gate.APPROVAL_REQUIRED]
    assert [v["status"] for v in out] == ["approved", "hitl", "approved"]
    setup.set(ADMIN, switch=True)          # the promote's editors: the hand editor (reviewed_by) of v3 is the caller
    out = asyncio.run(tour_detail.list_tour_versions(TOUR, _request(conn), x_admin_secret="x"))["versions"]
    assert [v["publish_refusal"] for v in out] == [gate.SAME_PERSON, None, None]


def test_the_supply_detail_flags_publish_republish_and_unpublish(setup, monkeypatch):
    detail = {"entity": {}, "versions": [], "current_draft": {"id": "dv"}, "published": {"id": "pv"}}
    monkeypatch.setattr(admin_supply_content.review, "get_detail", AsyncMock(return_value=detail))
    monkeypatch.setattr(admin_supply_content.review, "version_editors", AsyncMock(return_value=[f"admin:{ME}"]))
    # PR 3: the open draft's send mark and send problem (read on their own; not the subject here)
    monkeypatch.setattr(admin_supply_content.send_marks, "view", AsyncMock(return_value=None))
    monkeypatch.setattr(admin_supply_content.review, "send_problem", AsyncMock(return_value=None))
    setup.set(WRITER)
    out = asyncio.run(admin_supply_content.get_supply_content(TOUR, _request()))
    assert out["current_draft"]["sent_for_approval"] is None and out["current_draft"]["send_problem"] is None
    assert out["publish_refusal"] == gate.APPROVAL_REQUIRED and out["republish_refusal"] == gate.APPROVAL_REQUIRED
    assert out["unpublish_refusal"] == gate.APPROVAL_REQUIRED
    assert out["unpublish_refusal_message"] == admin_supply_content.UNPUBLISH_APPROVAL_MESSAGE
    setup.set(ADMIN, switch=True)          # the caller wrote both versions
    out = asyncio.run(admin_supply_content.get_supply_content(TOUR, _request()))
    assert (out["publish_refusal"], out["republish_refusal"], out["unpublish_refusal"]) == (
        gate.SAME_PERSON, gate.SAME_PERSON, None)
    setup.set(LEAD)
    out = asyncio.run(admin_supply_content.get_supply_content(TOUR, _request()))
    assert (out["publish_refusal"], out["republish_refusal"], out["unpublish_refusal"]) == (None, None, None)


def test_review_rows_mark_held_for_approval():
    assert review.is_held_summary(gate.HELD_SUMMARY) is True
    assert review.is_held_summary(f"POLICY_REVIEW elephant_riding: x; {gate.HELD_SUMMARY}") is True
    assert review.is_held_summary("score 6.1 below threshold") is False
    assert review.is_held_summary(None) is False


# ── session hint ────────────────────────────────────────────────────────────────────────────────────────────────

class _SwitchPool:
    def __init__(self):
        self.acquired = 0

    @asynccontextmanager
    async def acquire(self, timeout=None):
        self.acquired += 1
        yield object()


def _session(principal, switch):
    pool = _SwitchPool()
    req = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(pool=pool)))
    return asyncio.run(admin_session.get_session(req, principal=principal)), pool.acquired


@pytest.mark.parametrize("principal, switch, mode, reads", [
    (WRITER, True, "approval_required", 0),
    (WRITER, False, "approval_required", 0),
    (CONTENT, False, "approval_required", 0),          # AA-1429: whatever the switch, no switch read
    (CONTENT, True, "approval_required", 0),
    (ADMIN, True, "publishes", 0),
    (LEAD, True, "publishes", 0),
    (CUSTOM_PUBLISHER, True, "publishes", 0),
], ids=["writer_on", "writer_off", "content_off", "content_on", "admin_on", "lead_on", "custom_publisher_on"])
def test_session_hint_content_publish_modes(setup, principal, switch, mode, reads):
    setup.switch = switch
    hint, acquired = _session(principal, switch)
    assert hint.content_publish == mode
    assert acquired == reads and setup.reads == reads        # AA-1429: the session never reads the switch


def test_session_hint_has_no_publish_mode_without_a_publish_capability(setup):
    hint, acquired = _session(principal_from_role("finance"), True)
    assert hint.content_publish is None and acquired == 0


def test_a_view_as_writer_session_is_approval_required(setup, monkeypatch):
    viewed = StaffPrincipal(kind="staff", role="custom_content_writer", auth="cognito", perms=WRITER.perms,
                            view_as_session=SimpleNamespace(target_role="custom_content_writer"))
    hint, acquired = _session(viewed, True)
    assert hint.read_only is True and hint.reason == "view_as" and hint.content_publish == "approval_required"
    assert acquired == 0


def test_the_content_workspace_facts_draft_carries_the_flag(setup, monkeypatch):
    from api.routers import admin_content_workspace as cw_router
    from api.routers.admin_pipeline import fact_drafts
    from services.content_workspace import facts_draft as fd
    view = {"tour_id": TOUR, "facts_draft": {"id": 7, "kind": "workspace"}}
    monkeypatch.setattr(cw_router.store, "read_tour", AsyncMock(side_effect=lambda _p, _t: dict(view)))
    monkeypatch.setattr(fd, "open_draft", AsyncMock(return_value={"id": 7, "author": f"admin:{ME}"}))
    monkeypatch.setattr(fd, "is_workspace", lambda d: d is not None)
    monkeypatch.setattr(fd, "editors", AsyncMock(return_value=[f"admin:{ME}"]))
    from services.content_generation import send_marks
    monkeypatch.setattr(send_marks, "view", AsyncMock(return_value=None))   # PR 3: the send mark, read on its own
    assert fact_drafts.cw_draft is fd
    setup.set(WRITER)
    out = asyncio.run(cw_router.get_tour(TOUR, _request()))
    assert out["facts_draft"]["publish_refusal"] == gate.APPROVAL_REQUIRED
    setup.set(ADMIN, switch=True)
    assert asyncio.run(cw_router.get_tour(TOUR, _request()))["facts_draft"]["publish_refusal"] == gate.SAME_PERSON
    monkeypatch.setattr(cw_router.store, "read_tour", AsyncMock(return_value={"tour_id": TOUR, "facts_draft": None}))
    assert asyncio.run(cw_router.get_tour(TOUR, _request()))["facts_draft"] is None
