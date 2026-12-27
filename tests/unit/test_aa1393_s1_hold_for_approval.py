"""AA-1393 (S308, fix round 1) — an S1 run started by a role that sends tour content for approval never auto-publishes.

The publish gate (api/services/content_publish_gate.py ``needs_approval``) covers the person-triggered publish routes.
The S1 automatic exit is the other way a version goes live: a run whose AI gate passes calls process_export
(``auto_publish``). These tests pin the closing of that path:

1. The server derives ``hold_for_approval`` from the verified principal (``_publish.hold_for_approval_of``), never
   from the request body, on every entry point the content roles reach: POST /admin/run-tour, /admin/run-tour-async
   (carried in the ``s1_rewrite`` job payload) and /admin/s1-batch/submit (carried in the ``s1_batch_ingest`` payload).
2. The engine (``_engine._route_approved``) sends an approved, held version to the Review Queue 'pending' (even for a
   live tour) with the version moved approved -> hitl, and never calls process_export: for a hand-made tour and a
   sheet tour alike, whatever the two-person switch.
3. The supply content unpublish (taking a hotel's or activity's text off Booking) is refused for such a role.

No DB, no model call: fake connections and requests; invented ids only."""
from __future__ import annotations

import asyncio
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from api.core.staff_authz import StaffPrincipal, principal_from_role
from api.routers import admin_pipeline
from api.routers.admin_pipeline import _engine, _publish, runs
from api.services import content_publish_gate as gate

TOUR = "71393000-0000-4000-8000-000000000001"
VERSION = "71393000-0000-4000-8000-0000000000aa"
WRITER = StaffPrincipal(kind="staff", role="custom_content_writer", auth="cognito",
                        perms=frozenset({"content.read", "content.write", "review.act", "photos.write"}))
CUSTOM_LEAD = StaffPrincipal(kind="staff", role="custom_content", auth="cognito",
                             perms=frozenset({"content.read", "content.write", "review.act", "content.publish"}))


def _request(principal=None):
    return SimpleNamespace(headers={}, app=SimpleNamespace(state=SimpleNamespace(pool=object())), principal=principal)


@pytest.fixture
def as_caller(monkeypatch):
    """The caller of a fake request is the principal it carries (the machine when None)."""
    monkeypatch.setattr(_publish, "_principal", lambda r: getattr(r, "principal", None) or principal_from_role(None))
    monkeypatch.setattr(runs, "verify_admin_secret", lambda _s: None)

    async def no_lock(_request, _ids):
        return []

    monkeypatch.setattr(runs, "_refuse_locked", no_lock)

    # AA-1410: every caller is under its daily AI limit here (tests/unit/test_aa1410_s1_daily_cap.py tests the limit).
    async def under_limit(_pool, request, _n):
        from services.content_generation import s1_daily_cap
        return s1_daily_cap.CapDecision(applies=s1_daily_cap.is_capped(request), allowed=True)

    monkeypatch.setattr(runs.s1_daily_cap, "enforce", under_limit)

    # The queueing routes decide inside reserve (the per-person lock); here they queue on the pool as before.
    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def reserve_under_limit(pool, request, n):
        yield await under_limit(pool, request, n), pool

    monkeypatch.setattr(runs.s1_daily_cap, "reserve", reserve_under_limit)


# ── 1. The server decides, never the body ──────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("principal,held", [
    (WRITER, True),                                   # the Content writer role: held
    (CUSTOM_LEAD, False),                             # a custom role that holds content.publish
    (principal_from_role("content"), True),           # AA-1429: the built-in content role is held too
    (principal_from_role("admin"), False),
    (None, False),                                    # the machine (scheduled waves, the batch consumers)
])
def test_hold_for_approval_of_reads_the_principal(as_caller, principal, held):
    assert _publish.hold_for_approval_of(_request(principal)) is held


def test_the_hold_flag_is_not_in_the_openapi_schema():
    assert "hold_for_approval" not in admin_pipeline.TourRunRequest.model_json_schema().get("properties", {})


@pytest.mark.parametrize("principal,body,held", [(WRITER, False, True), (principal_from_role("admin"), True, False)])
def test_run_tour_async_puts_the_server_decision_in_the_job(as_caller, principal, body, held):
    enqueue = AsyncMock(return_value=("job-1393", True))
    req = admin_pipeline.TourRunRequest(tour_id=TOUR, batch_id="b-1393", tenant_id="aa_internal",
                                        hold_for_approval=body)
    with patch("shared.jobs.registry.enqueue", enqueue), \
            patch("services.content_generation.s1_rewrite_run.one_tour", lambda db, *_a, **_k: nullcontext(db)):
        asyncio.run(runs.run_tour_async(req, _request(principal), x_admin_secret="s", x_admin_user_id=None))
    payload = enqueue.call_args.args[2]
    assert payload["hold_for_approval"] is held


# AA-1410: a custom role (the writer) never reaches the sync run any more (409 async_only, its spend could not be tied
# to the person: tests/unit/test_aa1410_s1_daily_cap.py); the server still decides for every other caller.
@pytest.mark.parametrize("principal,held", [(principal_from_role("content_lead"), False),
                                            (principal_from_role("admin"), False)])
def test_run_tour_sync_runs_with_the_server_decision(as_caller, monkeypatch, principal, held):
    seen = {}

    async def execute(req):
        seen["held"] = req.hold_for_approval
        return {}

    monkeypatch.setattr(runs, "_execute_run_tour", execute)
    req = admin_pipeline.TourRunRequest(tour_id=TOUR, batch_id="b-1393", tenant_id="aa_internal",
                                        hold_for_approval=not held)
    asyncio.run(runs.run_tour(req, _request(principal), x_admin_secret="s"))
    assert seen["held"] is held


def test_s1_batch_submit_carries_the_hold_into_the_ingest_job(as_caller):
    enqueue = AsyncMock(return_value=("job-1393", True))
    submit = AsyncMock(return_value={"job_arn": "arn:zz", "output_uri": "s3://zz/out", "account": "acc3",
                                     "tour_ids": [TOUR], "record_count": 1})
    body = runs.S1BatchSubmitRequest(tour_ids=[TOUR], batch_id="b-1393")
    with patch("services.content_generation.s1_batch.writer_v2_refusal", return_value=None), \
            patch("shared.llm_client.bedrock_batch.batch_submit_closed_reason", return_value=None), \
            patch("services.content_generation.s1_batch.submit_s1_batch", submit), \
            patch("shared.jobs.registry.enqueue", enqueue):
        asyncio.run(runs.submit_s1_batch_endpoint(body, _request(WRITER), x_admin_secret="s"))
    assert enqueue.call_args.args[2]["hold_for_approval"] is True


def test_the_s1_rewrite_job_reads_the_hold_from_its_payload():
    """services/jobs/s1_rewrite_job.py builds the request from the payload's model fields: the flag is one of them."""
    payload = {"tour_id": TOUR, "batch_id": "b-1393", "tenant_id": "x", "hold_for_approval": True, "batch_replies": []}
    req = admin_pipeline.TourRunRequest(**{k: v for k, v in payload.items()
                                           if k in admin_pipeline.TourRunRequest.model_fields})
    assert req.hold_for_approval is True


def test_the_batch_ingest_builds_held_requests(monkeypatch):
    from services.content_generation import s1_batch

    seen = []

    async def execute(req, **_kw):
        seen.append(req.hold_for_approval)
        return {"version_id": VERSION}

    monkeypatch.setattr(admin_pipeline, "_execute_run_tour", execute)
    monkeypatch.setattr(s1_batch.bedrock_batch, "read_batch_output",
                        lambda *_a, **_k: {TOUR: SimpleNamespace(ok=True, text="zz")})
    monkeypatch.setattr(s1_batch, "batch_ledger_rows", lambda *_a, **_k: [])
    monkeypatch.setattr(s1_batch.call_log, "record_calls", AsyncMock())
    asyncio.run(s1_batch.ingest_s1_batch(job_arn="arn:zz", output_uri="s3://zz", account="acc3", tour_ids=[TOUR],
                                         batch_id="b-1393", poll=False, hold_for_approval=True))
    assert seen == [True]


# ── 2. The engine: held -> Review Queue, never process_export ────────────────────────────────────────────────────

class _Conn:
    def __init__(self):
        self.executed = []
        self.transactions = 0

    async def execute(self, sql, *args):
        self.executed.append((sql, args))
        return "UPDATE 1"

    def transaction(self):
        conn = self

        class _Tx:
            async def __aenter__(self):
                conn.transactions += 1

            async def __aexit__(self, *exc):
                return False

        return _Tx()


def _req(held: bool):
    return admin_pipeline.TourRunRequest(tour_id=TOUR, batch_id="b-1393", tenant_id="x", hold_for_approval=held)


@pytest.mark.parametrize("tour_kind,gaps", [("hand_made", []), ("sheet", None)])
@pytest.mark.parametrize("switch", [False, True])
def test_a_held_run_goes_to_the_review_queue_and_never_publishes(monkeypatch, tour_kind, gaps, switch):
    """A complete hand-made tour (required list empty) and a sheet tour (not hand-made): both wait for a person,
    with the two-person switch off (today's Dev state) and on."""
    from services.content_workspace import store

    monkeypatch.setattr(store, "required_gaps", AsyncMock(return_value=gaps))
    monkeypatch.setattr(gate, "switch_on", AsyncMock(return_value=switch))
    # AA-1410: the auto-publish switch off here (shadow and 'on': tests/unit/test_aa1410_auto_publish_switch.py)
    monkeypatch.setattr(_engine._auto, "read_mode", AsyncMock(return_value="off"))
    export = AsyncMock(side_effect=AssertionError("a held run never reaches process_export"))
    enqueue = AsyncMock()
    conn = _Conn()
    with patch("services.export.handler.process_export", export), patch.object(_engine, "_enqueue_review", enqueue):
        outcome = asyncio.run(_engine._route_approved(conn, _req(True), VERSION, {"quality_score": 9.1}))
    export.assert_not_called()
    assert outcome == "held_for_approval"
    assert len(conn.executed) == 1
    sql, args = conn.executed[0]
    assert "SET status = 'hitl'" in sql and "status = 'approved'" in sql and args == (VERSION,)
    kw = enqueue.call_args.kwargs
    assert kw["held"] is True and kw["failure_summary"] == _engine.HELD_FOR_APPROVAL_SUMMARY == gate.HELD_SUMMARY
    assert enqueue.call_args.args[1] == TOUR
    assert conn.transactions == 1   # the hitl move and the Review Queue row commit together


def test_a_held_run_whose_review_row_fails_fails_the_run():
    """Unlike the pending path, an enqueue error is not swallowed: _run_tour_safe retries the run (idempotent)."""
    enqueue = AsyncMock(side_effect=RuntimeError("review_queue unavailable"))
    with patch.object(_engine, "_enqueue_review", enqueue), pytest.raises(RuntimeError):
        asyncio.run(_engine._route_approved(_Conn(), _req(True), VERSION, {"quality_score": 9.1}))


def test_an_unheld_run_keeps_the_auto_publish():
    export = AsyncMock(return_value={"status": "exported"})
    # AA-1468: not a pilot tour, not drawn for a sample (the gate's pilot read fails closed: _Conn does not model it).
    with patch("services.export.handler.process_export", export), \
            patch.object(_engine._sample, "decide", AsyncMock(return_value=_engine._sample.PASS)):
        asyncio.run(_engine._route_approved(_Conn(), _req(False), VERSION, {}))
    assert export.call_args.kwargs["contract_exit"] == "auto_publish"


def test_execute_run_tour_routes_an_approved_version_through_the_hold():
    import inspect

    src = inspect.getsource(_engine._execute_run_tour)
    assert "_route_approved(conn, req, version_id, result)" in src and "_auto_publish(" not in src


def test_a_held_review_row_enters_pending_even_for_a_live_tour():
    from api.routers.admin_pipeline import _shared

    conn = AsyncMock()
    with patch.object(_shared, "_policy_review_detail", AsyncMock(return_value=None)):
        asyncio.run(_shared._enqueue_review(conn, TOUR, VERSION, {"quality_score": 9.0}, failure_summary="zz",
                                            held=True))
    insert = next(c for c in conn.execute.call_args_list if "INSERT INTO" in c.args[0])
    assert "$6::jsonb IS NOT NULL OR $7::bool THEN 'pending'" in insert.args[0]
    assert insert.args[-1] is True
    with patch.object(_shared, "_policy_review_detail", AsyncMock(return_value=None)):
        conn2 = AsyncMock()
        asyncio.run(_shared._enqueue_review(conn2, TOUR, VERSION, {"quality_score": 4.0}))
    assert next(c for c in conn2.execute.call_args_list if "INSERT INTO" in c.args[0]).args[-1] is False


# ── 3. Supply content: taking content off Booking ─────────────────────────────────────────────────────────────────

def _unpublish(monkeypatch, *, perms):
    from tests.unit.test_aa1151_supply_content_publish_gate import AUTHOR, ENTITY, SECRET, _client
    from services.supply_content import review

    c, _conn = _client(monkeypatch, switch=False)
    monkeypatch.setattr(_publish, "request_perms", lambda _r: frozenset(perms))

    async def unpublish(_conn, entity_id, *, actor):
        return {"entity_id": entity_id, "content_status": "unpublished"}

    monkeypatch.setattr(review, "unpublish", unpublish)
    return c.post(f"/admin/supply-content/{ENTITY}/unpublish",
                  headers={"x-admin-secret": SECRET, "x-admin-role": "content", "x-admin-user-id": AUTHOR})


def test_the_content_writer_never_takes_supply_content_off_booking(monkeypatch):
    r = _unpublish(monkeypatch, perms={"content.read", "content.write", "review.act"})
    assert r.status_code == 403, r.text
    assert r.headers.get("x-error-code") == gate.APPROVAL_REQUIRED


def test_a_role_with_content_publish_still_unpublishes(monkeypatch):
    # AA-1429: the built-in content role (review.act without content.publish) is refused like the writer above
    r = _unpublish(monkeypatch, perms={"content.read", "content.write", "review.act", "content.publish"})
    assert r.status_code == 200, r.text
