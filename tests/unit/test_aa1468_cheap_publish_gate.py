"""AA-1468 — the cheap publish gate in the S1 routing and the repeated meal promise hold.

1. ``_engine._route_approved``: an approved version the gate draws (a pilot agency tour, or a sampled wave tour) takes
   the approval hold (approved -> 'hitl', Review Queue 'pending' held, one transaction) with its own summary and
   outcome, and never reaches process_export; an undrawn one keeps the auto publish; a run held for approval is as
   before.
2. ``graph.meal_promise_hold``: a meal promise (the AA-1428 copy guard, redraft mode) still on the final page after
   the one redraft is held (manual_check, INCLUSION_CONTRADICTED on failure_codes), so ``_is_publishable`` refuses it.

No DB, no model call: fake connections; invented ids, places and text only."""
from __future__ import annotations

import asyncio
import inspect
from unittest.mock import AsyncMock, patch

import pytest

from api.routers import admin_pipeline
from api.routers.admin_pipeline import _engine
from api.routers.admin_pipeline._shared import _is_publishable
from services.content_generation import copy_guards, graph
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

DAY_TOUR = {"name": "Orvel Abbey Day Tour", "duration": "1 day",
            "itineraries": "Pick up in Ostley\nVisit Orvel Abbey\nLunch at a recommended restaurant\nDrive back",
            "exclusions": "Entry fees\nMeals or refreshments", "inclusions": "English speaking chauffeur guide"}
SURVIVED = {"seo_meta": "One-day road trip from Ostley visiting Orvel Abbey, plus lunch and Fenmoor Lake.",
            "itineraries": "Day 1: Visit Orvel Abbey and stop for lunch."}
FIXED = {"seo_meta": "One-day road trip from Ostley visiting Orvel Abbey, a lunch stop (not included) and Fenmoor Lake.",
         "itineraries": "Day 1: Visit Orvel Abbey and stop for lunch."}


def _state(generated: dict, **over):
    s = {"generated": generated, "tour": DAY_TOUR, "failure_codes": [], "brand_audit_status": "fixed",
         "fix_pass_applied": False, "quality_score": 9.0, "revalidate_ran": True, "revalidate_passed": True}
    s.update(over)
    return s


@pytest.fixture
def mode(monkeypatch):
    from services.quality import copy_guard_modes as modes

    def set_mode(value):
        monkeypatch.setattr(modes, "meal_promise_mode", lambda: value)
    set_mode(modes.REDRAFT)
    return set_mode


def test_a_meal_promise_that_survived_the_redraft_is_held(mode):
    before = _state(SURVIVED)
    assert _is_publishable(before)                       # main: after the one redraft it went live as it was
    out = graph.meal_promise_hold(before)
    assert out["brand_audit_status"] == "manual_check" and out["revalidate_passed"] is False
    assert copy_guards.INCLUSION_CONTRADICTED in out["failure_codes"]
    assert out["generated"] == before["generated"]       # held, never rewritten here
    assert not _is_publishable(out)


@pytest.mark.parametrize("state", [
    _state(FIXED),                                       # the redraft wrote it as a stop
    _state(SURVIVED, is_tenant_rewrite=True),            # T2 is never charged
    _state(SURVIVED, tour={**DAY_TOUR, "exclusions": "Entry fees"}),   # the price does not leave the meal out
])
def test_other_versions_pass_unchanged(mode, state):
    assert graph.meal_promise_hold(state) is state


@pytest.mark.parametrize("value", ["shadow", "off"])
def test_shadow_and_off_never_hold(mode, value):
    mode(value)
    st = _state(SURVIVED)
    assert graph.meal_promise_hold(st) is st


def test_the_hold_runs_on_the_final_text_of_every_a1_exit():
    src = inspect.getsource(graph._apply_grounding_recheck)
    assert "meal_promise_hold(_grounding_recheck(state))" in src
