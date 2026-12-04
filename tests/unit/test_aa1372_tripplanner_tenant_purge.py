"""AA-1372 (S304 finding) — an agency's TripPlanner tour page follows an approval change: the tenant_text purge.

A TripPlanner agency tour page kept AI text 78+ minutes after the agency's approval was switched back on. CIS now
enqueues one `tripplanner_purge` job (payload ``tenant_text``) when the agency approves, rejects or edits a version
(PATCH /v1/tours/versions/{id}) or an administrator approves a change of ``cis.content.t2_requires_agency_approval``;
the job sends a ``catalog.tour.lifecycle.v1`` 1.1 notice ``{"tenant_text": [{tenant_id, reason}]}`` and TripPlanner
drops that agency's cache tag (AA-TripPlanner-Web frontend/lib/catalogPurge.ts parseNotice / purgePlan).

No DB: fake pools. Covers the body, the payload check, the handler (no outbox read), the enqueue (key, payload, never
raises) and the two wiring points (the decision route and the settings registry).
"""
from __future__ import annotations

import json
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException

import tests.unit.test_aa817_fail_closed_routes as fc
from api.routers import _agency_approval, v1_tours
from api.services import settings_registry as reg
from services.jobs import tripplanner_purge_job as tp
from services.tenant_account.agency_approval_settings import T2_REQUIRES_AGENCY_APPROVAL
from shared.jobs.registry import NonRetryable

SECRET = "aa1372-test-secret"
TENANT = "0b6c1f7e-1a2b-4c3d-8e9f-0123456789ab"
VERSION_ID = "5d4e3f2a-9b8c-4d7e-a6f5-fedcba987654"


@pytest.fixture(autouse=True)
def _configured(monkeypatch):
    monkeypatch.delenv("TRIPPLANNER_REVALIDATE_URL", raising=False)
    monkeypatch.setenv("TRIPPLANNER_REVALIDATE_SECRET", SECRET)
    tp._secret.reset()


def _ctx(payload):
    pool = SimpleNamespace(fetchrow=AsyncMock(side_effect=AssertionError("no outbox read for tenant_text")))
    return SimpleNamespace(payload=payload, pool=pool, job_id="job-7", job=SimpleNamespace(attempt=1))


# ── the notice ─────────────────────────────────────────────────────────────────────────────────────────────────────

def test_the_tenant_text_body_is_the_1_1_notice():
    body = tp.encode_tenant_text_body([{"tenant_id": TENANT, "reason": "approval_setting"}])
    assert body == (b'{"contract":"catalog.tour.lifecycle.v1","tenant_text":[{"reason":"approval_setting",'
                    b'"tenant_id":"0b6c1f7e-1a2b-4c3d-8e9f-0123456789ab"}]}')
    assert set(tp.TENANT_TEXT_REASONS) == {"version_approved", "version_rejected", "version_edited",
                                           "approval_setting"}   # = TripPlanner TENANT_TEXT_REASONS


@pytest.mark.parametrize("payload,expected", [
    ({"tenant_text": {"tenant_id": TENANT, "reason": "version_rejected"}},
     {"tenant_id": TENANT, "reason": "version_rejected"}),
    # normalised: TripPlanner accepts a lower-case uuid only
    ({"tenant_text": {"tenant_id": TENANT.upper(), "reason": "version_edited"}},
     {"tenant_id": TENANT, "reason": "version_edited"}),
    ({"tenant_text": {"tenant_id": None, "reason": "approval_setting"}},
     {"tenant_id": None, "reason": "approval_setting"}),
])
def test_the_payload_is_checked_and_normalised(payload, expected):
    assert tp.tenant_text_change(payload) == expected


@pytest.mark.parametrize("payload", [
    {"tenant_text": None}, {"tenant_text": {"tenant_id": "atlas", "reason": "approval_setting"}},
    {"tenant_text": {"tenant_id": TENANT, "reason": "published"}}, {"tenant_text": {"tenant_id": TENANT}},
])
def test_a_bad_payload_is_final(payload):
    with pytest.raises(NonRetryable):
        tp.tenant_text_change(payload)


# ── the handler ────────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_run_sends_the_tenant_notice_signed_without_reading_the_outbox():
    ctx = _ctx({"tenant_text": {"tenant_id": TENANT, "reason": "version_approved"}, "trigger": "version_decision"})
    answer = json.dumps({"ok": True, "purged": {"tags": [f"tp-tenant:{TENANT}"]}})
    with patch.object(tp, "_post", AsyncMock(return_value=(200, answer))) as post:
        out = await tp.run(ctx)
    url, body, headers = post.await_args.args
    assert url == tp.DEFAULT_URL
    assert json.loads(body) == {"contract": tp.CONTRACT, "tenant_text": [{"tenant_id": TENANT,
                                                                          "reason": "version_approved"}]}
    t = int(headers[tp.SIGNATURE_HEADER].split(",")[0][2:])
    assert headers[tp.SIGNATURE_HEADER] == tp.sign(SECRET, body, t)
    assert headers["x-aa-event-key"] == "tripplanner_purge:tenant_text:job-7"
    assert out["delivered"] is True and out["purged"] == {"tags": [f"tp-tenant:{TENANT}"]}
    assert out["tenant_text"] == "version_approved" and out["trigger"] == "version_decision"
    ctx.pool.fetchrow.assert_not_awaited()


@pytest.mark.asyncio
async def test_run_tenant_text_answers_like_the_lifecycle_notice():
    payload = {"tenant_text": {"tenant_id": None, "reason": "approval_setting"}}
    with patch.object(tp, "_post", AsyncMock(return_value=(400, "invalid_events"))):
        with pytest.raises(NonRetryable):      # a 1.0 TripPlanner refuses it: final, not retried
            await tp.run(_ctx(payload))
    with patch.object(tp, "_post", AsyncMock(return_value=(503, ""))):
        with pytest.raises(RuntimeError) as e:
            await tp.run(_ctx(payload))
        assert not isinstance(e.value, NonRetryable)
    with pytest.raises(NonRetryable):
        await tp.run(_ctx({"tenant_text": {"tenant_id": TENANT, "reason": "nope"}}))


@pytest.mark.asyncio
async def test_run_tenant_text_without_configuration_succeeds_as_skipped(monkeypatch):
    monkeypatch.setenv("TRIPPLANNER_REVALIDATE_URL", "")
    with patch.object(tp, "_post", AsyncMock()) as post:
        out = await tp.run(_ctx({"tenant_text": {"tenant_id": TENANT, "reason": "version_rejected"}}))
    assert out["delivered"] is False and out["skipped"] == "not_configured"
    post.assert_not_awaited()


# ── enqueue ────────────────────────────────────────────────────────────────────────────────────────────────────────

class FakeJobs:
    def __init__(self, fail=False):
        self.rows, self.fail = {}, fail

    async def fetchrow(self, sql, kind, payload, key, max_attempts, parent, created_by, run_after):
        if self.fail:
            raise RuntimeError("pool closed")
        if key in self.rows:
            return None
        self.rows[key] = {"kind": kind, "payload": json.loads(payload), "max_attempts": max_attempts,
                          "created_by": created_by}
        return {"id": f"j{len(self.rows)}"}

    async def fetchval(self, sql, key):
        return "j-existing"


@pytest.mark.asyncio
async def test_enqueue_tenant_text_one_job_keyed_on_the_change():
    db = FakeJobs()
    assert await tp.enqueue_tenant_text(db, TENANT, reason="approval_setting", ref="v-1", trigger="setting_change",
                                        created_by="system:setting") is True
    (key, row), = db.rows.items()
    assert key == "tripplanner_purge:tenant_text:approval_setting:v-1"
    assert row == {"kind": tp.KIND, "max_attempts": tp.MAX_ATTEMPTS, "created_by": "system:setting",
                   "payload": {"tenant_text": {"tenant_id": TENANT, "reason": "approval_setting"},
                               "trigger": "setting_change"}}
    # The same change again (a replayed call) creates nothing.
    assert await tp.enqueue_tenant_text(db, TENANT, reason="approval_setting", ref="v-1", trigger="setting_change",
                                        created_by="system:setting") is False
    # The platform value: tenant None.
    await tp.enqueue_tenant_text(db, None, reason="approval_setting", ref="v-2", trigger="setting_change",
                                 created_by="system:setting")
    assert db.rows["tripplanner_purge:tenant_text:approval_setting:v-2"]["payload"]["tenant_text"]["tenant_id"] is None


@pytest.mark.asyncio
async def test_enqueue_tenant_text_never_raises():
    assert await tp.enqueue_tenant_text(FakeJobs(fail=True), TENANT, reason="version_rejected", ref="r",
                                        trigger="t", created_by="c") is False
    db = FakeJobs()
    assert await tp.enqueue_tenant_text(db, TENANT, reason="unknown", ref="r", trigger="t", created_by="c") is False
    assert db.rows == {}


# ── wiring: the decision route ─────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("status,reason", [
    ("approved", "version_approved"), ("rejected", "version_rejected"), ("edited", "version_edited"),
])
@pytest.mark.asyncio
async def test_purge_site_maps_each_decision(status, reason):
    with patch("services.jobs.tripplanner_purge_job.enqueue_tenant_text", AsyncMock(return_value=True)) as enq:
        assert await _agency_approval.purge_site("pool", {"status": status}, TENANT, VERSION_ID) is True
    (pool, tenant), kw = enq.await_args.args, enq.await_args.kwargs
    assert (pool, tenant, kw["reason"], kw["trigger"]) == ("pool", TENANT, reason, "version_decision")
    assert kw["ref"].startswith(f"{VERSION_ID}:")


@pytest.mark.asyncio
async def test_purge_site_keys_are_unique_per_decision_and_skip_other_results():
    with patch("services.jobs.tripplanner_purge_job.enqueue_tenant_text", AsyncMock(return_value=True)) as enq:
        await _agency_approval.purge_site("pool", {"status": "approved"}, TENANT, VERSION_ID)
        await _agency_approval.purge_site("pool", {"status": "approved"}, TENANT, VERSION_ID)
        refs = [c.kwargs["ref"] for c in enq.await_args_list]
        assert refs[0] != refs[1]                   # approve, reject, approve again: each one purges
        enq.reset_mock()
        assert await _agency_approval.purge_site("pool", {"status": "noop"}, TENANT, VERSION_ID) is False
        enq.assert_not_awaited()


def _version(status="ai_generated"):
    return {"id": VERSION_ID, "published_tour_id": uuid.UUID(int=7), "version_number": 2, "rewritten_content": "{}",
            "status": status, "edit_source": "ai_generated", "qa_status": "passed", "policy_hold": False}


@pytest.mark.parametrize("action,reason", [("approve", "version_approved"), ("reject", "version_rejected")])
@pytest.mark.asyncio
async def test_the_decision_route_enqueues_one_purge_for_the_tenant(action, reason):
    conn = fc._conn(fetchrow=_version(), execute="UPDATE 1")
    request = fc._request(flag=True, tenant_conn=conn)
    request.app.state.pool.execute = AsyncMock(return_value="INSERT 0 1")
    with patch("services.jobs.tripplanner_purge_job.enqueue_tenant_text", AsyncMock(return_value=True)) as enq:
        out = await v1_tours.update_version(VERSION_ID, v1_tours.VersionActionRequest(action=action), request,
                                            tenant={"sub": str(fc.TENANT_ID), "mid": "m-1"})
    assert out["status"] in ("approved", "rejected")
    enq.assert_awaited_once()
    assert enq.await_args.args == (request.app.state.pool, str(fc.TENANT_ID))
    assert enq.await_args.kwargs["reason"] == reason


@pytest.mark.asyncio
async def test_a_refused_decision_enqueues_nothing():
    conn = fc._conn(fetchrow=_version("failed"), execute="UPDATE 1")
    request = fc._request(flag=True, tenant_conn=conn)
    with patch("services.jobs.tripplanner_purge_job.enqueue_tenant_text", AsyncMock()) as enq:
        with pytest.raises(HTTPException) as exc:
            await v1_tours.update_version(VERSION_ID, v1_tours.VersionActionRequest(action="approve"), request,
                                          tenant={"sub": str(fc.TENANT_ID), "mid": "m-1"})
    assert exc.value.status_code == 409
    enq.assert_not_awaited()


# ── wiring: the settings registry ──────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("tenant_id", [TENANT, None])
@pytest.mark.asyncio
async def test_an_approved_approval_switch_change_enqueues_a_purge(tenant_id):
    out = {"id": "11111111-2222-4333-8444-555555555555", "key": T2_REQUIRES_AGENCY_APPROVAL, "tenant_id": tenant_id,
           "status": "approved"}
    with patch("services.jobs.tripplanner_purge_job.enqueue_tenant_text", AsyncMock(return_value=True)) as enq:
        await reg._after_approved("pool", out)
    assert enq.await_args.args == ("pool", tenant_id)
    assert enq.await_args.kwargs == {"reason": "approval_setting", "ref": out["id"], "trigger": "setting_change",
                                     "created_by": "system:setting"}


@pytest.mark.asyncio
async def test_other_keys_enqueue_nothing_and_a_failure_is_swallowed():
    with patch("services.jobs.tripplanner_purge_job.enqueue_tenant_text", AsyncMock()) as enq:
        await reg._after_approved("pool", {"id": "x", "key": "cis.settings.two_person_approval", "tenant_id": None})
    enq.assert_not_awaited()
    with patch("services.jobs.tripplanner_purge_job.enqueue_tenant_text", AsyncMock(side_effect=RuntimeError("x"))):
        await reg._after_approved("pool", {"id": "x", "key": T2_REQUIRES_AGENCY_APPROVAL, "tenant_id": None})


def test_propose_and_decide_call_the_hook_after_an_approval():
    import inspect
    for fn in (reg.propose, reg.decide):
        src = inspect.getsource(fn)
        assert src.index("settings.READER.invalidate()") < src.index("await _after_approved(pool, out)")
