"""AA-1468 — the cheap publish gate in the S1 routing and the repeated meal promise hold.

1. ``_engine._route_approved``: an approved version the gate draws (a pilot agency tour, or a sampled wave tour) takes
   the approval hold (approved -> 'hitl', Review Queue 'pending' held, one transaction) with its own summary and
   outcome, and never reaches process_export; an undrawn one keeps the auto publish; a run held for approval is as
   before.
2. ``graph.meal_promise_hold``: a meal promise the brand audit charged that is still on the final itinerary after the
   one fix pass is held (manual_check, code back on failure_codes), so ``_is_publishable`` refuses it.

No DB, no model call: fake connections, the Jev support check patched; invented ids and text only."""
from __future__ import annotations

import asyncio
import inspect
from unittest.mock import AsyncMock, patch

import pytest

from api.routers import admin_pipeline
from api.routers.admin_pipeline import _engine
from api.routers.admin_pipeline._shared import _is_publishable
from services.content_generation import brand_audit_node, graph
from services.quality import publish_sample as ps

TOUR = "71468000-0000-4000-8000-000000000001"
VERSION = "71468000-0000-4000-8000-0000000000aa"


class _Conn:
    def __init__(self):
        self.executed, self.transactions = [], 0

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


def _req(held: bool = False):
    return admin_pipeline.TourRunRequest(tour_id=TOUR, batch_id="b-1468", tenant_id="x", hold_for_approval=held)


@pytest.mark.parametrize("sample", [ps.Sample(hold=True, reason=ps.PILOT),
                                    ps.Sample(hold=True, reason=ps.WAVE, wave_id="w-1", stratum="freedonia", pct=5),
                                    ps.Sample(hold=True, reason=ps.RUN, pct=5)])
def test_a_drawn_version_waits_in_the_review_queue(sample):
    export = AsyncMock(side_effect=AssertionError("a drawn version never reaches process_export"))
    enqueue = AsyncMock()
    conn = _Conn()
    with patch("services.export.handler.process_export", export), patch.object(_engine, "_enqueue_review", enqueue), \
            patch.object(_engine._sample, "decide", AsyncMock(return_value=sample)) as decide:
        outcome = asyncio.run(_engine._route_approved(conn, _req(), VERSION, {"quality_score": 9.1}))
    export.assert_not_called()
    assert decide.call_args.args[1:] == (TOUR, "b-1468")
    assert outcome == sample.outcome and outcome in _engine._auto.OUTCOMES
    sql, args = conn.executed[0]
    assert "SET status = 'hitl'" in sql and args == (VERSION,)
    kw = enqueue.call_args.kwargs
    assert kw["held"] is True and kw["failure_summary"] == sample.summary
    assert conn.transactions == 1


def test_an_undrawn_version_keeps_the_auto_publish():
    export = AsyncMock(return_value={"status": "exported"})
    with patch("services.export.handler.process_export", export), \
            patch.object(_engine._sample, "decide", AsyncMock(return_value=ps.PASS)):
        assert asyncio.run(_engine._route_approved(_Conn(), _req(), VERSION, {})) == "published"
    assert export.call_args.kwargs["contract_exit"] == "auto_publish"


def test_a_run_held_for_approval_does_not_ask_the_gate(monkeypatch):
    monkeypatch.setattr(_engine._auto, "read_mode", AsyncMock(return_value="off"))
    decide = AsyncMock(side_effect=AssertionError("not asked"))
    enqueue = AsyncMock()
    with patch.object(_engine._sample, "decide", decide), patch.object(_engine, "_enqueue_review", enqueue):
        outcome = asyncio.run(_engine._route_approved(_Conn(), _req(True), VERSION, {"quality_score": 9.1}))
    assert outcome == "held_for_approval"
    assert enqueue.call_args.kwargs["failure_summary"] == _engine.HELD_FOR_APPROVAL_SUMMARY


# ── 2. the repeated meal promise ────────────────────────────────────────────────────────────────────────────────────

TOUR_SRC = {"itineraries": "Day 1: Walk to the river village of Velmora. Day 2: Boat to the islands.",
            "duration": "2 days"}


def _state(itinerary: str, **over):
    s = {"generated": {"itineraries": itinerary}, "tour": TOUR_SRC, "fix_pass_applied": True,
         "brand_audit_codes": [brand_audit_node.MEAL_CODE], "brand_audit_status": "fixed", "failure_codes": [],
         "quality_score": 9.0, "revalidate_ran": True, "revalidate_passed": True}
    s.update(over)
    return s


SURVIVED = "Day 1: Walk to Velmora. Lunch is included at the riverside farm. Day 2: Boat to the islands."
FIXED = "Day 1: Walk to Velmora, with a lunch stop by the river. Day 2: Boat to the islands."


def test_a_meal_promise_that_survived_the_fix_is_held(monkeypatch):
    monkeypatch.setattr(brand_audit_node, "meal_time_claims_supported", lambda *a, **k: False)
    before = _state(SURVIVED)
    assert _is_publishable(before)                       # main: "fixed" after one rewrite went live as it was
    out = graph.meal_promise_hold(before)
    assert out["brand_audit_status"] == "manual_check" and out["revalidate_passed"] is False
    assert brand_audit_node.MEAL_CODE in out["failure_codes"]
    assert out["generated"] == before["generated"]       # held, never rewritten here
    assert not _is_publishable(out)


@pytest.mark.parametrize("state", [
    _state(FIXED),                                                      # the fix removed the promise
    _state(SURVIVED, is_tenant_rewrite=True),                           # T2 is never charged
    _state(SURVIVED, fix_pass_applied=False),                           # no rewrite ran (flagged blocks already)
    _state(SURVIVED, brand_audit_codes=["NAME_ALL_CAPS"]),              # the audit never charged a meal
])
def test_other_versions_pass_unchanged(monkeypatch, state):
    monkeypatch.setattr(brand_audit_node, "meal_time_claims_supported", lambda *a, **k: False)
    assert graph.meal_promise_hold(state) is state


def test_a_meal_the_source_backs_is_not_held(monkeypatch):
    monkeypatch.setattr(brand_audit_node, "meal_time_claims_supported", lambda *a, **k: True)
    st = _state(SURVIVED)
    assert graph.meal_promise_hold(st) is st


def test_the_hold_runs_on_the_final_text_of_every_a1_exit():
    src = inspect.getsource(graph._apply_grounding_recheck)
    assert "meal_promise_hold(_grounding_recheck(state))" in src
