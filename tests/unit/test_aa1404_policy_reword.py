"""AA-1404 (S311, tech lead scope change) — the elephant-riding policy rows are rewording work for the content writer,
without a database: the default-reviewer auto-assign and the reminder digest read the ``policy=none`` view, who
rewords them (the setting, the preset holder, nobody), the routing SQL never touches a person's assignment, one audit
row per moved row with the system actor and reason ``policy_reword``, the reworded item that replaces the marker (and
gives it back), the refusal of a plain approve of a reworded row, the rewording hint setting, the passages the row
shows, and "Assign unassigned" in the ``all`` view. The flow on Postgres:
tests/integration/test_aa1404_policy_reword.py.
"""
from __future__ import annotations

import json
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from api.routers.admin_pipeline import review, review_assign
from services.quality import policy_review, policy_reword
from services.quality import review_assignment as ra
from services.quality import review_settings as rs

NOW = datetime(2026, 12, 11, 2, 0, tzinfo=timezone.utc)
WRITER = {"id": "w1", "role": "content", "custom_role": "custom_content_writer", "created_at": 2, "is_owner": False}
WRITER_2 = {"id": "w2", "role": "content", "custom_role": "custom_content_writer", "created_at": 1, "is_owner": False}
OWNER = {"id": "o1", "role": "admin", "custom_role": None, "created_at": 5, "is_owner": True}
LEAD = {"id": "l1", "role": "content_lead", "custom_role": None, "created_at": 3, "is_owner": False}


def test_the_daily_pass_pending_where_leaves_the_policy_reviews_out():
    where, params = ra._pending_where()
    assert f"NOT {policy_review.row_is_policy_sql('rq')}" in where
    assert params[0] == ra.MASTER_TENANT
    page, page_params, _fw, _fp = review._review_queue_where(ra.MASTER_TENANT, status="pending",
                                                             policy=review.NO_POLICY_FILTER)
    assert where == " AND ".join(page) and params == page_params


def test_the_old_release_step_is_gone():
    assert not hasattr(ra, "release_policy_rows") and not hasattr(ra, "POLICY_RELEASE_REASON")


@pytest.mark.parametrize("value,expected", [("content_writer", "content_writer"), ("platform_owner", "platform_owner"),
                                            ("none", "none"), ("business_owner", "content_writer"),
                                            (None, "content_writer")])
def test_the_setting_reader_falls_back_to_the_seed(monkeypatch, value, expected):
    monkeypatch.setattr(policy_reword.settings, "get", lambda _k: value)
    assert policy_reword.assignee_choice() == expected


def test_an_unreadable_setting_reads_as_the_content_writer(monkeypatch):
    def boom(_k):
        raise RuntimeError("down")
    monkeypatch.setattr(policy_reword.settings, "get", boom)
    assert policy_reword.assignee_choice() == rs.POLICY_SEED[rs.POLICY_ASSIGNEE][0] == "content_writer"


def test_the_content_writer_is_the_oldest_holder_of_the_preset_role():
    rows = [OWNER, WRITER, WRITER_2, LEAD]
    assert policy_reword.pick(rows, "content_writer", "custom_content_writer")["id"] == "w2"
    # a built-in preset role matches the role when no custom role is set
    assert policy_reword.pick(rows, "content_writer", "content_lead")["id"] == "l1"
    assert policy_reword.pick([OWNER, LEAD], "content_writer", "custom_content_writer") is None
    assert policy_reword.pick(rows, "content_writer", None) is None          # the preset is archived or missing


def test_platform_owner_and_none():
    assert policy_reword.pick([WRITER, OWNER], "platform_owner", "custom_content_writer")["id"] == "o1"
    assert policy_reword.pick([WRITER, OWNER], "none", "custom_content_writer") is None


def test_the_routing_sql_never_moves_a_persons_assignment():
    sql = policy_reword._candidates_sql(ra.MAX_BULK)
    assert policy_review.row_is_policy_sql("rq") in sql
    assert "rq.review_status = 'pending'" in sql and "rq.tenant_id = $1::uuid" in sql
    # unassigned rows only with auto-assign on and someone to give them to; otherwise only the pass's own rows
    assert "(rq.assigned_to IS NULL AND $2::boolean AND $3::uuid IS NOT NULL)" in sql
    assert "(rq.assigned_by = $4 AND rq.assigned_to IS DISTINCT FROM $3::uuid)" in sql
    assert f"LIMIT {ra.MAX_BULK}" in sql and "SKIP LOCKED" in sql


class _Conn:
    def __init__(self, rows, preset="custom_content_writer", unassigned=0):
        self.rows = rows
        self.fetch = AsyncMock(side_effect=self._fetch)
        self.fetchval = AsyncMock(side_effect=self._fetchval)
        self.preset = preset
        self.unassigned = unassigned

    async def _fetch(self, sql, *args):
        if "UPDATE silver_aa_internal.review_queue" in sql:
            return [{"id": i} for i in args[0]]
        return self.rows

    async def _fetchval(self, sql, *args):
        return self.preset if "staff_role_preset" in sql else self.unassigned

    def transaction(self):
        @asynccontextmanager
        async def tx():
            yield
        return tx()


@pytest.fixture
def audit(monkeypatch):
    from services.acp_shared import audit_log
    a = AsyncMock()
    monkeypatch.setattr(audit_log, "write_audit_log", a)
    monkeypatch.setattr(policy_reword, "assignee_choice", lambda: "content_writer")
    monkeypatch.setattr(ra, "due_days", lambda: 3)
    return a


@pytest.mark.asyncio
async def test_the_route_moves_the_old_owner_rows_with_one_audit_row_each(audit):
    due = datetime(2026, 12, 12, 16, 59, 59, tzinfo=timezone.utc)
    rows = [{"id": "r1", "assigned_to": "o1", "assigned_by": ra.AUTO_ACTOR, "due_at": due},
            {"id": "r2", "assigned_to": None, "assigned_by": None, "due_at": None}]
    out = await policy_reword.route_pass(_Conn(rows), [WRITER, OWNER], NOW, include_unassigned=True)
    assert out == {"policy_assignee": "w1", "policy_assigned": 1, "policy_moved": 1, "policy_released": 0,
                   "policy_unassigned": 0}
    assert audit.await_count == 2
    first = audit.await_args_list[0].kwargs
    assert (first["actor"], first["action"], first["resource_id"]) == ("system:auto_assign", "review.assigned", "r1")
    d = first["details"]
    assert d["reason"] == "policy_reword" and d["assignee_id"] == "w1" and d["due_at"]
    assert d["from"] == {"assignee_id": "o1", "assigned_by": ra.AUTO_ACTOR, "due_at": due.isoformat()}


@pytest.mark.asyncio
async def test_with_nobody_to_give_them_to_the_pass_takes_its_own_rows_back(audit):
    rows = [{"id": "r1", "assigned_to": "o1", "assigned_by": ra.AUTO_ACTOR, "due_at": NOW}]
    out = await policy_reword.route_pass(_Conn(rows, unassigned=4), [OWNER], NOW, include_unassigned=True)
    assert out == {"policy_assignee": None, "policy_assigned": 0, "policy_moved": 0, "policy_released": 1,
                   "policy_unassigned": 4}
    kw = audit.await_args.kwargs
    assert kw["action"] == "review.unassigned" and kw["details"]["assignee_id"] is None
    assert kw["details"]["reason"] == "policy_reword"


@pytest.mark.asyncio
async def test_nothing_to_route_writes_no_audit_row(audit):
    out = await policy_reword.route_pass(_Conn([]), [WRITER], NOW, include_unassigned=True)
    assert out["policy_moved"] == out["policy_assigned"] == 0
    audit.assert_not_awaited()


def test_the_marker_becomes_the_reworded_item_which_gives_it_back():
    detail = policy_review.detail([{"where": "version", "field": "highlights"}])
    other = {"check_id": "FACT_X", "description": "a fact to check"}
    summary = policy_review.summary("LOW_SCORE")
    out = json.loads(policy_reword.reworded_detail([*detail, other], summary, 4))
    assert [i["check_id"] for i in out] == ["FACT_X", policy_reword.REWORDED_CHECK_ID]
    assert not policy_review.is_policy_detail(out)                 # no longer a policy row (no badge, no routing)
    assert policy_reword.reworded_item(out)["draft_version_num"] == 4
    back_detail, back_summary = policy_reword.restored(json.dumps(out))
    assert json.loads(back_detail) == [other, *detail] and back_summary == summary
    assert policy_review.is_policy_detail(back_detail)
    assert policy_reword.restored(detail) is None and policy_reword.restored("not json") is None
    assert policy_reword.reworded_item("not json") is None
    # rewording twice keeps one reworded item
    again = json.loads(policy_reword.reworded_detail(out, None, 5))
    assert [i["check_id"] for i in again] == ["FACT_X", policy_reword.REWORDED_CHECK_ID]


def test_a_plain_approve_of_a_reworded_row_is_refused_with_the_copy_named():
    detail = policy_reword.reworded_detail(policy_review.detail([{"where": "version", "field": "summary"}]), None, 3)
    got = policy_reword.refusal(detail)
    assert (got["code"], got["draft_version_num"]) == (policy_reword.REWORDED_COPY_WAITING, 3)
    assert "v3" in got["message"] and "discard" in got["message"]
    assert policy_reword.refusal(policy_review.detail([{"where": "version", "field": "summary"}])) is None
    assert policy_reword.refusal(None) is None


def test_approve_review_refuses_a_reworded_row_before_the_claim():
    from tests.unit.test_aa1049_elephant_policy_hold import _approve, _blocked_gate_row
    detail = policy_reword.reworded_detail(policy_review.detail([{"where": "version", "field": "summary"}]), None, 2)
    conn = AsyncMock()
    conn.fetchrow = AsyncMock(side_effect=[{**_blocked_gate_row(), "escalate_detail": detail}])
    conn.fetchval = AsyncMock(return_value=False)
    conn.execute = AsyncMock(return_value="UPDATE 1")
    out, export = _approve(conn)
    assert out.status_code == 409 and out.detail["code"] == policy_reword.REWORDED_COPY_WAITING
    assert out.headers["X-Error-Code"] == policy_reword.REWORDED_COPY_WAITING
    conn.execute.assert_not_awaited()          # no claim, nothing approved
    export.assert_not_called()


@pytest.mark.asyncio
async def test_approve_refusal_reads_the_pending_row():
    detail = policy_reword.reworded_detail([], None, 2)
    conn = SimpleNamespace(fetchrow=AsyncMock(return_value={"escalate_detail": detail}))
    assert (await policy_reword.approve_refusal(conn, "r1"))["draft_version_num"] == 2
    conn = SimpleNamespace(fetchrow=AsyncMock(return_value=None))      # not pending (or unknown): nothing to refuse
    assert await policy_reword.approve_refusal(conn, "r1") is None


@pytest.mark.parametrize("value,problem", [
    ({"en": "Reword it.", "vi": "Viết lại."}, None),
    ({"en": "Reword it."}, None),
    ({"vi": "Viết lại."}, "English line"),
    ({}, "JSON object"),
    ("Reword it.", "JSON object"),
    ({"en": " "}, "must not be empty"),
    ({"en": "Reword\nit."}, "one line"),
    ({"en": "x" * 401}, "longer than 400"),
    ({"en": "Reword it.", "eng": "Reword it."}, "two lowercase letters"),
    ({"en": 3}, "must not be empty"),
])
def test_the_hint_setting_shape(value, problem):
    got = policy_reword.hint_problem(value)
    assert (got is None) if problem is None else (problem in got)


def test_the_hint_reads_the_setting_and_falls_back_to_the_seed(monkeypatch):
    monkeypatch.setattr(policy_reword.settings, "get", lambda _k: {"en": " Only watch them. ", "vi": "Chỉ ngắm voi."})
    assert policy_reword.reword_hint() == {"en": "Only watch them.", "vi": "Chỉ ngắm voi."}
    assert policy_reword.hint_for("vi") == "Chỉ ngắm voi." and policy_reword.hint_for("fr") == "Only watch them."
    monkeypatch.setattr(policy_reword.settings, "get", lambda _k: {"vi": "Chỉ ngắm voi."})   # breaks the shape
    assert policy_reword.reword_hint() == rs.POLICY_HINT_SEED

    def _boom(_k):
        raise RuntimeError("settings store down")
    monkeypatch.setattr(policy_reword.settings, "get", _boom)
    assert policy_reword.reword_hint() == rs.POLICY_HINT_SEED


def test_the_settings_api_checks_the_hint_shape():
    from api.services import settings_registry
    assert settings_registry.shape_problem(rs.POLICY_REWORD_HINT, {"en": "Reword it."}) is None
    assert "English line" in settings_registry.shape_problem(rs.POLICY_REWORD_HINT, {"vi": "Viết lại."})


def test_the_review_page_finding_message_is_the_hint(monkeypatch):
    from services.quality import review_days
    monkeypatch.setattr(policy_reword.settings, "get", lambda _k: {"en": "Only watch them."})
    out = review_days._riding_findings({"aa_summary": "Ride an elephant to the falls."}, [], "", None)
    assert out and out[0]["message"].endswith("Only watch them.")


def test_the_summary_loses_the_policy_prefix():
    assert policy_reword.cleared_summary(policy_review.summary("LOW_SCORE")) == "LOW_SCORE"
    assert policy_reword.cleared_summary(policy_review.summary()) is None
    assert policy_reword.cleared_summary("LOW_SCORE") == "LOW_SCORE"


def test_page_hits_read_the_page_text_only():
    page = {"aa_name": "Quillmere Ridge", "aa_highlights": '["Morning elephant ride along the Brannoch river"]'}
    assert policy_reword.page_hits(page)
    calm = '["Watch the elephants bathe in the Brannoch river"]'
    assert policy_reword.page_hits({**page, "aa_highlights": calm}) == []


def test_passages_mark_the_match_with_a_little_text_around_it():
    page = {"aa_summary": "Three days in the Quillmere hills.",
            "aa_itineraries": "Day 1: Arrive. Day 2: " + "Walk the ridge. " * 6 + "Ride an elephant to the falls."}
    got = policy_reword.passages(page)
    assert len(got) == 1
    p = got[0]
    assert (p["field"], p["label"], p["match"]) == ("itineraries", "itinerary", "Ride an elephant")
    assert p["before"].startswith("…") and len(p["before"]) <= policy_reword.PASSAGE_CONTEXT + 1
    assert p["after"] == " to the falls."
    assert policy_reword.passages({"aa_summary": "Bathe the elephants."}) == []
    many = {"aa_highlights": '["Elephant ride", "Elephant riding", "Elephant trek", "Elephant trekking"]'}
    assert len(policy_reword.passages(many)) == policy_reword.MAX_PASSAGES


def test_the_review_row_carries_the_passages_and_the_hint():
    r = {"id": "r1", "review_status": "pending", "policy_held": True, "is_master_version": True, "country": "Laos",
         "escalate_detail": None, "aa_highlights": '["Morning elephant ride"]'}
    view = review._policy_review_view(r, {}, rs.POLICY_HINT_SEED)
    assert view["hint"] == rs.POLICY_HINT_SEED and view["passages"][0]["match"] == "elephant ride"


@pytest.mark.asyncio
@pytest.mark.parametrize("policy,expected", [(None, "none"), ("all", "none"), ("none", "none"),
                                             ("elephant_riding", "elephant_riding")])
async def test_assign_unassigned_in_the_all_view_skips_the_policy_reviews(policy, expected):
    conn = SimpleNamespace(fetch=AsyncMock(return_value=[]))
    await review_assign._unassigned_ids(conn, review_assign.AssignBody(all_unassigned=True, policy=policy))
    sql, *params = conn.fetch.await_args.args
    where, expected_params, _fw, _fp = review._review_queue_where(review._REVIEW_TENANT_ID, status="pending",
                                                                  policy=expected, assignee="none")
    assert " AND ".join(where) in sql and params == expected_params
