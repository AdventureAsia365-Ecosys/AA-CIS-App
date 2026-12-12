"""AA-1410 — the auto-publish switch of S1 runs a custom staff role starts (shadow only), and the hardened
human-approval checks.

1. 'on' is locked: the settings page refuses it (propose 422, approve 409) while the evidence list is empty, and the
   runtime reader reads a stored 'on' as 'shadow'; an unknown or unreadable value reads 'off'.
2. Shadow: the held run is held exactly as before (hitl + the Review Queue row) and one audit row records what 'on'
   would do, in the same transaction, written last; an evaluation error still holds and is recorded.
3. 'On' forced in the test: an elephant-riding tour, a hand-made tour (two-person switch off), a source a person changed
   and a person over the daily count stay held; a clean run publishes only through process_export(auto_publish).
4. tour_lifecycle.policy: a ``system:`` reviewer never counts as a person; NULL (older rows) still does.

No DB, no model call: fake connections; invented ids only."""
from __future__ import annotations

import asyncio
import inspect
import json
from unittest.mock import AsyncMock, patch

import pytest

from api.routers import admin_pipeline
from api.routers.admin_pipeline import _engine
from api.services import settings_registry as reg
from services.content_generation import s1_custom_role_auto as auto
from services.content_generation import s1_custom_role_settings as keys
from shared import settings

TOUR = "71410000-0000-4000-8000-000000000011"
VERSION = "71410000-0000-4000-8000-0000000000dd"
REVIEW = "71410000-0000-4000-8000-0000000000ee"
WRITER = "admin:71410000-0000-4000-8000-0000000000a1"
CLEAN = {"quality_score": 9.0, "publishable": True, "hard_block_codes": [], "elephant_hits": 0, "hand_made": False,
         "human_locked": False, "source_live": True, "source_changed": False, "auto_published_today": 0}


class _Conn:
    """Records executes and transactions; fetchrow answers the switch read; fetchval the held row id."""

    def __init__(self, mode_text=None, mode_error=None):
        self.mode_text, self.mode_error = mode_text, mode_error
        self.executed, self.transactions = [], 0

    def transaction(self):
        conn = self

        class _Tx:
            async def __aenter__(self_inner):
                conn.transactions += 1

            async def __aexit__(self_inner, *exc):
                return False
        return _Tx()

    async def fetchrow(self, sql, *args):
        if self.mode_error:
            raise self.mode_error
        return None if self.mode_text is None else {"value_text": self.mode_text}

    async def fetchval(self, sql, *args):
        return REVIEW

    async def execute(self, sql, *args):
        self.executed.append((sql, args))
        return "UPDATE 1"


def _req():
    return admin_pipeline.TourRunRequest(tour_id=TOUR, batch_id="b-1410", tenant_id="x", hold_for_approval=True,
                                         started_by=WRITER)


@pytest.fixture
def unlocked(monkeypatch):
    monkeypatch.setattr(keys, "ON_PRECONDITIONS", ("decision-page", "audit-30", "dup-review-pr"))


# ── 1. 'on' is locked ─────────────────────────────────────────────────────────────────────────────────────────────

def test_the_switch_ships_as_shadow():
    d = settings.definition(keys.AUTO_PUBLISH)
    assert d.default_value == "shadow" and tuple(d.allowed_values) == keys.MODES and d.approval == "maker_checker"
    assert keys.ON_PRECONDITIONS == () and not keys.on_unlocked()


def test_on_is_refused_while_preconditions_empty():
    d = settings.definition(keys.AUTO_PUBLISH)
    with pytest.raises(reg.SettingsError) as e:
        reg._check_value(d, "on")
    assert e.value.status == 422 and auto.LOCKED_MESSAGE in e.value.detail
    with pytest.raises(reg.SettingsError) as e:   # an older proposal is caught at approval time too
        asyncio.run(reg._recheck_on_approval(None, d, {"id": "p", "value": "on"}))
    assert e.value.status == 409


@pytest.mark.parametrize("value", ["off", "shadow"])
def test_shadow_and_off_are_accepted(value):
    assert reg._check_value(settings.definition(keys.AUTO_PUBLISH), value) == value


def test_on_is_accepted_once_unlocked(unlocked):
    assert reg._check_value(settings.definition(keys.AUTO_PUBLISH), "on") == "on"


@pytest.mark.parametrize("conn,expected", [
    (_Conn(mode_text=json.dumps("off")), "off"),
    (_Conn(mode_text=json.dumps("shadow")), "shadow"),
    (_Conn(mode_text=json.dumps("on")), "shadow"),           # stored 'on' while locked
    (_Conn(mode_text=json.dumps("sometimes")), "off"),       # unknown
    (_Conn(mode_text="not json"), "off"),
    (_Conn(mode_error=RuntimeError("down")), "off"),          # unreadable: fail closed
    (_Conn(), "shadow"),                                       # never approved: the definition's default
])
def test_unknown_or_unreadable_mode_reads_off(conn, expected):
    assert asyncio.run(auto.read_mode(conn)) == expected


def test_on_reads_on_once_unlocked(unlocked):
    assert asyncio.run(auto.read_mode(_Conn(mode_text=json.dumps("on")))) == "on"


# ── 2. Shadow ──────────────────────────────────────────────────────────────────────────────────────────────────────

def _route(monkeypatch, *, mode, gate=None, gate_error=None, export=None, daily_max=5):
    monkeypatch.setattr(auto, "read_mode", AsyncMock(return_value=mode))

    async def fake_gate(_conn, **_kw):
        if gate_error:
            raise gate_error
        return gate

    monkeypatch.setattr(auto, "_gate", fake_gate)

    async def aget(key, tenant_id=None):
        assert key == keys.AUTO_PUBLISH_DAILY_MAX
        return daily_max

    monkeypatch.setattr(settings, "aget", aget)
    audit = AsyncMock()
    monkeypatch.setattr("services.acp_shared.audit_log.write_audit_log", audit)
    enqueue = AsyncMock()
    export = export or AsyncMock(side_effect=AssertionError("a held run never reaches process_export"))
    conn = _Conn()
    with patch("services.export.handler.process_export", export), patch.object(_engine, "_enqueue_review", enqueue):
        outcome = asyncio.run(_engine._route_approved(conn, _req(), VERSION, {"quality_score": 9.0}))
    return outcome, conn, enqueue, audit, export


def _assert_held(conn, enqueue):
    hold = [a for s, a in conn.executed if "SET status = 'hitl'" in s]
    assert hold == [(VERSION,)]
    assert enqueue.call_args.kwargs["held"] is True
    assert enqueue.call_args.kwargs["failure_summary"] == _engine.HELD_FOR_APPROVAL_SUMMARY


def test_shadow_run_is_still_held_and_writes_one_audit_row(monkeypatch):
    outcome, conn, enqueue, audit, export = _route(monkeypatch, mode="shadow", gate=dict(CLEAN))
    _assert_held(conn, enqueue)
    export.assert_not_called()
    assert outcome == "held_would_publish"
    assert audit.await_count == 1
    kw = audit.call_args.kwargs
    assert (kw["actor"], kw["action"], kw["actor_type"]) == (auto.ACTOR, auto.ACTION, "machine")
    assert (kw["resource_type"], kw["resource_id"]) == ("review_queue", REVIEW)
    d = kw["details"]
    assert d["mode"] == "shadow" and d["decision"] == auto.WOULD_PUBLISH and d["reasons"] == []
    assert d["started_by"] == WRITER and d["rule_version"] == auto.RULE_VERSION and d["version_id"] == VERSION
    assert d["gate"]["source_changed"] is False


def test_shadow_evaluation_error_still_holds(monkeypatch):
    outcome, conn, enqueue, audit, _ = _route(monkeypatch, mode="shadow", gate_error=RuntimeError("read failed"))
    _assert_held(conn, enqueue)
    assert outcome == "held_for_approval"
    d = audit.call_args.kwargs["details"]
    assert d["decision"] == auto.WOULD_HOLD and d["reasons"] == ["evaluation_error"]


def test_off_holds_with_no_audit_row(monkeypatch):
    outcome, conn, enqueue, audit, _ = _route(monkeypatch, mode="off", gate=dict(CLEAN))
    _assert_held(conn, enqueue)
    assert outcome == "held_for_approval"
    audit.assert_not_called()


@pytest.mark.parametrize("field,value,reason", [
    ("elephant_hits", 2, "elephant_policy"),
    ("hand_made", True, "hand_made"),
    ("human_locked", True, "human_locked"),
    ("source_live", False, "source_not_live"),
    ("source_changed", True, "source_changed_since_human_approval"),
    ("hard_block_codes", ["fact_not_in_source"], "hard_block"),
])
def test_shadow_marks_would_publish_only_when_rules_pass(monkeypatch, field, value, reason):
    outcome, _conn, _enq, audit, _ = _route(monkeypatch, mode="shadow", gate={**CLEAN, field: value})
    d = audit.call_args.kwargs["details"]
    assert d["decision"] == auto.WOULD_HOLD and reason in d["reasons"]
    assert outcome == "held_for_approval"


def test_shadow_reads_no_daily_count_rule():
    assert auto.decide_rules({**CLEAN, "auto_published_today": 99}, daily_max=None) == []


# ── 3. 'On' forced in the test ────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("field,value,reason", [
    ("elephant_hits", 1, "elephant_policy"),
    ("hand_made", True, "hand_made"),
    ("source_changed", True, "source_changed_since_human_approval"),
    ("auto_published_today", 5, "daily_auto_publish_max"),
])
def test_on_rules_hold_and_never_publish(monkeypatch, unlocked, field, value, reason):
    from api.services import content_publish_gate as gate

    monkeypatch.setattr(gate, "switch_on", AsyncMock(return_value=False))   # two-person publishing off (Dev)
    outcome, conn, enqueue, audit, export = _route(monkeypatch, mode="on", gate={**CLEAN, field: value}, daily_max=5)
    export.assert_not_called()
    _assert_held(conn, enqueue)
    assert outcome == "held_for_approval"
    d = audit.call_args.kwargs["details"]
    assert d["mode"] == "on" and d["decision"] == auto.HELD and reason in d["reasons"]


def test_on_publishes_only_through_process_export_auto_publish(monkeypatch, unlocked):
    export = AsyncMock(return_value={"status": "exported"})
    outcome, conn, enqueue, audit, export = _route(monkeypatch, mode="on", gate=dict(CLEAN), export=export)
    assert outcome == "published"
    assert export.call_args.kwargs["contract_exit"] == "auto_publish"
    enqueue.assert_not_called()
    assert not [s for s, _ in conn.executed if "hitl" in s or "approved" in s]   # no review_status write here
    d = audit.call_args.kwargs["details"]
    assert d["decision"] == auto.PUBLISHED and d["mode"] == "on"
    src = inspect.getsource(auto)
    assert "approve_gate" not in src.replace("``approve_gate.blockers``", "")
    assert "review_status = 'approved'" not in src.replace("AND a.review_status = 'approved'", "")


def test_on_export_refused_by_a_race_is_recorded_held(monkeypatch, unlocked):
    from services.tour_lifecycle.policy import PolicyReviewRequiredError

    export = AsyncMock(side_effect=PolicyReviewRequiredError(VERSION, REVIEW))
    outcome, _conn, _enq, audit, _ = _route(monkeypatch, mode="on", gate=dict(CLEAN), export=export)
    assert outcome == "held_check"
    d = audit.call_args.kwargs["details"]
    assert d["decision"] == auto.HELD and "export_held_check" in d["reasons"]


def test_the_on_rules_read_the_source_change_from_a_person_approved_master():
    sql = " ".join(auto._MASTER_SQL.split())
    assert "coalesce(source_group_id, tour_id)" in sql and "pt.master_status <> 'trashed'" in sql
    assert "a.review_status = 'approved' AND coalesce(a.reviewed_by, '') NOT LIKE 'system:%'" in sql


# ── 4. The human-approval checks ignore system reviewers ──────────────────────────────────────────────────────────

def test_human_approved_false_for_system_reviewer():
    from services.tour_lifecycle import policy

    sql = " ".join(policy._APPROVED_SQL.split())
    assert "review_status = 'approved' AND coalesce(reviewed_by, '') NOT LIKE 'system:%'" in sql


def test_policy_approved_false_for_system_reviewer():
    from services.tour_lifecycle import policy

    sql = policy.policy_approved_sql("pt.generated_content_id")
    assert "a.review_status = 'approved' AND coalesce(a.reviewed_by, '') NOT LIKE 'system:%'" in sql


def test_null_reviewer_still_counts_as_human():
    """coalesce(NULL, '') NOT LIKE 'system:%' is true: older approved rows without a reviewer keep counting."""
    from services.tour_lifecycle import policy

    assert policy.not_system_reviewer_sql("a") == "coalesce(a.reviewed_by, '') NOT LIKE 'system:%'"
    assert auto.ACTOR.startswith("system:")
