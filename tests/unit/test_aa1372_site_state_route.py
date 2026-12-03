"""AA-1372 — agency approval before AI tour text goes live: the studio's per-version site state and the decision route.

* services/tenant_account/site_state.py: classify() + the SQL text (every read filtered on the tenant; the setting key
  is a parameter, never inlined; the rule restates CIS 521's policy);
* GET /v1/tours/my-versions and /v1/tours/versions/{id}: each version gains site_state / site_reason from one MAIN read
  after the tenant block; a failed read leaves both None and the list still answers;
* PATCH /v1/tours/versions/{id} approve / reject: a version still being written (or failed), or one AA's gate holds
  (needs_review, QA not passed, a policy hold), is a 409 before any change;
  every decision writes one audit row; a viewer is refused by the studio-role middleware (403), owner and editor pass.
"""
from __future__ import annotations

import re
import uuid
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException
from structlog.testing import capture_logs

import tests.unit.test_aa817_fail_closed_routes as fc
from api.middleware import tenant_role
from api.routers import _agency_approval, v1_tours
from services.acp_shared.audit_log import TenantAuditAction
from services.tenant_account import site_state
from services.tenant_account.agency_approval_settings import T2_REQUIRES_AGENCY_APPROVAL

NOW = datetime(2026, 12, 3, tzinfo=timezone.utc)
VERSION_ID = str(uuid.uuid4())


def _row(**over):
    row = {"id": VERSION_ID, "status": "ai_generated", "edit_source": "ai_generated", "has_text": True,
           "qa_status": "passed", "policy_hold": False,
           "served": False, "tour_live": True, "has_site": True, "ai_without_approval": False}
    row.update(over)
    return row


# ── classify ──────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("over,state,reason", [
    pytest.param({"served": True}, "live", None, id="served -> live"),
    pytest.param({"served": True, "status": "approved"}, "live", None, id="approved and served -> live"),
    pytest.param({}, "waiting_approval", None, id="finished AI not served -> waiting"),
    pytest.param({"status": "needs_review"}, "not_shown", "not_ready", id="needs_review is held: not ready"),
    pytest.param({"status": "needs_review", "qa_status": "escalated", "policy_hold": True}, "not_shown", "not_ready",
                 id="policy hold: not ready"),
    pytest.param({"qa_status": "escalated"}, "not_shown", "not_ready", id="AI whose QA escalated: not ready"),
    pytest.param({"qa_status": "failed"}, "not_shown", "not_ready", id="AI whose QA failed: not ready"),
    pytest.param({"policy_hold": True}, "not_shown", "not_ready", id="policy_hold mark alone: not ready"),
    pytest.param({"status": "rejected", "qa_status": "escalated"}, "not_shown", "not_ready",
                 id="rejected held version stays held (no Show again)"),
    pytest.param({"status": "rejected", "edit_source": "tenant_edit", "qa_status": "pending"}, "not_shown",
                 "rejected", id="rejected own edit"),
    pytest.param({"status": "approved", "qa_status": "escalated"}, "not_shown", "replaced",
                 id="approved held (pre-AA-1372) and replaced"),
    pytest.param({"served": True, "status": "approved", "qa_status": "escalated"}, "live", None,
                 id="approved held and served -> live"),
    pytest.param({"has_text": False}, "not_shown", "not_ready", id="AI without text -> not ready"),
    pytest.param({"status": "pending"}, "not_shown", "not_ready", id="AI still writing -> not ready"),
    pytest.param({"status": "failed"}, "not_shown", "not_ready", id="failed -> not ready"),
    pytest.param({"status": "rejected"}, "not_shown", "rejected", id="rejected"),
    pytest.param({"status": "approved"}, "not_shown", "replaced", id="approved, newer one served -> replaced"),
    pytest.param({"status": "pending", "edit_source": "tenant_edit"}, "not_shown", "replaced",
                 id="own edit, newer one served -> replaced"),
    pytest.param({"has_site": False, "served": True}, "not_shown", "no_site", id="no TripPlanner site"),
    pytest.param({"tour_live": False, "served": True}, "not_shown", "tour_not_live", id="AA paused the tour"),
])
def test_classify(over, state, reason):
    assert site_state.classify(_row(**over)) == {"site_state": state, "site_reason": reason}


def test_states_and_reasons_are_closed_sets():
    assert site_state.SITE_STATES == ("live", "waiting_approval", "not_shown")
    assert set(site_state.REASONS) == {"no_site", "tour_not_live", "rejected", "replaced", "not_ready"}


# ── the SQL ───────────────────────────────────────────────────────────────────

def _norm(sql):
    return re.sub(r"\s+", " ", sql)


def test_sql_filters_every_tenant_table_on_the_tenant_and_takes_the_key_as_a_parameter():
    sql = _norm(site_state.SITE_STATE_SQL)
    assert T2_REQUIRES_AGENCY_APPROVAL not in sql, "the key is $3, never inlined"
    assert sql.count(" v.tenant_id = $1::uuid") == 2           # page + candidates
    assert "t.tenant_id = $1::uuid" in sql                      # the site
    assert "sv.tenant_id = $1::uuid" in sql and "sv.tenant_id IS NULL" in sql
    assert sql.count("sv.key = $3") == 2 and "d.key = $3" in sql
    assert "rewritten_content" in sql and "rewritten_content," not in sql.split("SELECT c.id::text")[1], \
        "the text itself never leaves the database, only whether it is an object"


def test_sql_restates_the_policy_rule():
    sql = _norm(site_state.SITE_STATE_SQL)
    assert "c.status = 'approved'" in sql
    assert "c.status = 'pending' AND c.edit_source = 'tenant_edit'" in sql
    assert "c.status = 'ai_generated' AND c.qa_status = 'passed' AND a.ai_without_approval" in sql
    assert "eff.value = 'false'::jsonb" in sql, "only the JSON boolean false lets AI text up (fail closed)"
    assert "sv.status = 'approved' AND sv.effective_from <= now()" in sql
    assert "ORDER BY eff.rank, eff.at DESC NULLS LAST, eff.version DESC NULLS LAST" in sql
    assert "l.state = 'served'" in sql and "s.product = 'tripplanner'" in sql
    assert "COALESCE(v.judge_breakdown ? 'policy_hold', false) AS policy_hold" in sql
    assert "c.qa_status, c.policy_hold," in sql, "classify reads the gate inputs (never returned to the tenant)"


@pytest.mark.parametrize("over,cleared", [
    pytest.param({}, True, id="AI, QA passed"),
    pytest.param({"status": "rejected"}, True, id="rejected, QA passed"),
    pytest.param({"status": "needs_review"}, False, id="needs_review even with QA passed"),
    pytest.param({"qa_status": "escalated"}, False, id="QA escalated"),
    pytest.param({"qa_status": "failed"}, False, id="QA failed"),
    pytest.param({"qa_status": None}, False, id="QA unknown fails closed"),
    pytest.param({"policy_hold": True}, False, id="policy hold mark"),
    pytest.param({"edit_source": "tenant_edit", "status": "pending", "qa_status": "pending"}, True, id="own edit"),
])
def test_gate_cleared(over, cleared):
    assert site_state.gate_cleared(_row(**over)) is cleared


@pytest.mark.asyncio
async def test_site_states_runs_one_query_and_skips_empty_pages():
    conn = MagicMock()
    conn.fetch = AsyncMock(return_value=[_row(served=True)])
    assert await site_state.site_states(conn, "t", []) == {}
    assert await site_state.site_states(conn, "t", [None]) == {}
    conn.fetch.assert_not_awaited()
    out = await site_state.site_states(conn, "t", [VERSION_ID, VERSION_ID])
    assert out == {VERSION_ID: {"site_state": "live", "site_reason": None}}
    sql, tenant, ids, key = conn.fetch.call_args.args
    assert sql is site_state.SITE_STATE_SQL and tenant == "t" and ids == [VERSION_ID]
    assert key == T2_REQUIRES_AGENCY_APPROVAL
    conn.transaction.assert_called_once_with()   # its own transaction / savepoint: a failed read never aborts the caller's


@pytest.mark.asyncio
async def test_site_states_failure_propagates_out_of_its_savepoint():
    conn = MagicMock()
    conn.fetch = AsyncMock(side_effect=RuntimeError("db down"))
    with pytest.raises(RuntimeError, match="db down"):
        await site_state.site_states(conn, "t", [VERSION_ID])
    conn.transaction.return_value.__aexit__.assert_awaited_once()   # the savepoint was rolled back, not left open


# ── the read routes ───────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_with_site_state_annotates_each_version():
    other = str(uuid.uuid4())
    conn = MagicMock()
    conn.fetch = AsyncMock(return_value=[_row()])
    pool = fc._pool(conn)
    items = [{"id": uuid.UUID(VERSION_ID)}, {"id": other}]
    out = await _agency_approval.with_site_state(pool, "t", items)
    assert out[0]["site_state"] == "waiting_approval" and out[0]["site_reason"] is None
    assert out[1]["site_state"] is None and out[1]["site_reason"] is None, "absent from the read -> unknown"


@pytest.mark.asyncio
async def test_with_site_state_failure_leaves_the_list_and_logs():
    conn = MagicMock()
    conn.fetch = AsyncMock(side_effect=RuntimeError("db down"))
    with capture_logs() as logs:
        out = await _agency_approval.with_site_state(fc._pool(conn), "t", [{"id": VERSION_ID}])
    assert out == [{"id": VERSION_ID, "site_state": None, "site_reason": None}]
    assert [e["event"] for e in logs if e["event"].startswith("aa1372")] == ["aa1372_site_state_read_failed"]


@pytest.mark.asyncio
async def test_with_site_state_no_ids_no_acquire():
    pool = MagicMock()
    out = await _agency_approval.with_site_state(pool, "t", [])
    assert out == []
    pool.acquire.assert_not_called()


# ── the decision route ────────────────────────────────────────────────────────

def _decision_request(row):
    conn = fc._conn(fetchrow=row, execute="UPDATE 1")
    request = fc._request(flag=True, tenant_conn=conn)
    request.app.state.pool.execute = AsyncMock(return_value="INSERT 0 1")
    return request, conn


async def _decide(request, action):
    body = v1_tours.VersionActionRequest(action=action)
    return await v1_tours.update_version(VERSION_ID, body, request,
                                         tenant={"sub": str(fc.TENANT_ID), "mid": "m-1"})


def _audit_actions(request):
    return [c.args[3] for c in request.app.state.pool.execute.call_args_list if "acp_shared.audit_log" in c.args[0]]


def _version(status, edit_source="ai_generated", qa_status="passed", policy_hold=False):
    return {"id": VERSION_ID, "published_tour_id": uuid.uuid4(), "version_number": 2, "rewritten_content": "{}",
            "status": status, "edit_source": edit_source, "qa_status": qa_status, "policy_hold": policy_hold}


@pytest.mark.parametrize("action,expected,audit", [
    ("approve", "approved", TenantAuditAction.TOUR_VERSION_APPROVED),
    ("reject", "rejected", TenantAuditAction.TOUR_VERSION_REJECTED),
])
@pytest.mark.asyncio
async def test_decision_writes_one_audit_row(action, expected, audit):
    request, conn = _decision_request(_version("ai_generated"))
    out = await _decide(request, action)
    assert out == {"status": expected, "version_id": VERSION_ID}
    assert any(c.args[0] is v1_tours._VERSION_STATUS_UPDATE_SQL for c in conn.execute.call_args_list)
    assert _audit_actions(request) == [audit]
    (call,) = [c for c in request.app.state.pool.execute.call_args_list if "acp_shared.audit_log" in c.args[0]]
    assert call.args[2] == f"tenant:{fc.TENANT_ID}:m-1" and call.args[5] == VERSION_ID


@pytest.mark.asyncio
async def test_decision_audit_failure_keeps_the_decision():
    request, _ = _decision_request(_version("ai_generated"))
    request.app.state.pool.execute = AsyncMock(side_effect=RuntimeError("audit down"))
    with capture_logs() as logs:
        out = await _decide(request, "approve")
    assert out["status"] == "approved"
    assert any(e["event"] == "aa1372_version_decision_audit_failed" for e in logs)


@pytest.mark.parametrize("status,edit_source", [("pending", "ai_generated"), ("failed", "ai_generated")])
@pytest.mark.parametrize("action", ["approve", "reject"])
@pytest.mark.asyncio
async def test_unfinished_version_is_409_before_any_change(status, edit_source, action):
    request, conn = _decision_request(_version(status, edit_source))
    with pytest.raises(HTTPException) as exc:
        await _decide(request, action)
    assert exc.value.status_code == 409 and exc.value.detail.startswith("version_not_ready")
    assert not any(c.args[0] is v1_tours._VERSION_STATUS_UPDATE_SQL for c in conn.execute.call_args_list)
    assert _audit_actions(request) == []


@pytest.mark.parametrize("over", [
    pytest.param({"status": "needs_review"}, id="needs_review, QA passed"),
    pytest.param({"status": "needs_review", "qa_status": "escalated", "policy_hold": True}, id="policy hold"),
    pytest.param({"status": "ai_generated", "qa_status": "escalated"}, id="ai_generated, QA escalated"),
    pytest.param({"status": "ai_generated", "qa_status": "failed"}, id="ai_generated, QA failed"),
    pytest.param({"status": "ai_generated", "policy_hold": True}, id="policy_hold mark"),
    pytest.param({"status": "rejected", "qa_status": "escalated"}, id="rejected held version (reject then approve)"),
])
@pytest.mark.parametrize("action", ["approve", "reject"])
@pytest.mark.asyncio
async def test_held_version_is_409_before_any_change(over, action):
    request, conn = _decision_request(_version(**{"status": "ai_generated", **over}))
    with pytest.raises(HTTPException) as exc:
        await _decide(request, action)
    assert exc.value.status_code == 409 and exc.value.detail == _agency_approval.VERSION_NOT_READY_DETAIL
    assert "qa" not in exc.value.detail.lower() and "review" not in exc.value.detail.lower(), "no QA verdict leaks"
    assert not any(c.args[0] is v1_tours._VERSION_STATUS_UPDATE_SQL for c in conn.execute.call_args_list)
    assert _audit_actions(request) == []


@pytest.mark.parametrize("status,edit_source,qa_status", [
    ("pending", "tenant_edit", "pending"), ("rejected", "ai_generated", "passed"), ("approved", "ai_generated", "passed"),
    ("approved", "ai_generated", "escalated"),   # held text approved before AA-1372: still decidable (take it down)
])
@pytest.mark.parametrize("action,expected", [("approve", "approved"), ("reject", "rejected")])
@pytest.mark.asyncio
async def test_finished_versions_can_be_decided(status, edit_source, qa_status, action, expected):
    request, _ = _decision_request(_version(status, edit_source, qa_status))
    assert (await _decide(request, action))["status"] == expected


def test_own_row_read_carries_the_gate_inputs_on_the_tenant_filter():
    sql = _norm(v1_tours._VERSION_OWN_ROW_SQL)
    assert v1_tours._VERSION_OWN_ROW_SQL is _agency_approval.VERSION_OWN_ROW_SQL
    assert "qa_status" in sql and "COALESCE(judge_breakdown ? 'policy_hold', false) AS policy_hold" in sql
    assert "WHERE id = $1::uuid AND tenant_id = $2::uuid" in sql


@pytest.mark.parametrize("role,refused", [("viewer", True), ("editor", False), ("owner", False),
                                          ("something-else", True)])
def test_studio_role_on_the_decision_route(role, refused):
    path = f"/v1/tours/versions/{VERSION_ID}"
    assert tenant_role.refusal("PATCH", path, role) is refused
    assert tenant_role.refusal("GET", path, role) is False
