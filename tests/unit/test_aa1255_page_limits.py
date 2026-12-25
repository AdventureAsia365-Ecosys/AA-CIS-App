"""AA-1255 (S322) — the limits of the CIS admin pages are settings: GET /admin/page-limits answers the values in force
and the API enforces the same ones, whatever a page sends. The defaults are the numbers that were in the code."""
import ast
import re
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from api.core import role_tabs, staff_authz
from api.routers import (admin_ai_gateway, admin_ai_gateway_budgets, admin_claim_labels, admin_content_quality, admin_content_workspace,
                         admin_llm_ops, admin_page_limits, admin_platform_compliance, admin_role_tabs, admin_view_as, admin_waves,
                         admin_writing_memory)
from api.routers.admin_pipeline import tour_detail
from api.services import alert_recipients, llm_connection_split, llm_connections, settings_registry, staff_sign_in_reset
from api.services.data_coverage import build, registry
from services.content_generation import tour_draft
from services.content_workspace import sku, store
from shared import admin_limits as L
from shared import cost_guard, settings
from shared.llm_client import app_profile, batch_lane, route_evidence

REPO = Path(__file__).resolve().parents[2]
WORKFLOW_RED = "cis.delivery.workflow_failure_red_pct"
DEFAULTS = {L.REASON_MIN_KEY: 3, L.REASON_HIGH_IMPACT_MIN_KEY: 20, L.VIEW_AS_MAX_MINUTES_KEY: 60,
            L.VIEW_AS_DEFAULT_MINUTES_KEY: 30, L.ALERT_RECIPIENTS_MAX_KEY: 10, L.ALERT_ADDS_PER_DAY_KEY: 10,
            L.USAGE_ERROR_RED_PCT_KEY: 5, L.CRM_PASS_MAX_MINUTES_KEY: 120, L.DEMAND_AGE_MAX_DAYS_KEY: 30,
            WORKFLOW_RED: 0, L.BATCH_CAP_MAX_USD_KEY: 100, L.CONNECTION_ALERT_PCT_KEY: 80,
            L.PROVIDER_ERROR_WARN_PCT_KEY: 5, L.PROVIDER_ERROR_RED_PCT_KEY: 50, L.QUOTA_WARN_PCT_KEY: 70,
            L.QUOTA_RED_PCT_KEY: 90}
TENANT = "00000000-0000-0000-0000-0000000000aa"


@pytest.fixture
def values(monkeypatch):
    """The settings in force, changed by a test through the returned dict; every other key keeps its default."""
    real, now = settings.get, {}
    monkeypatch.setattr(settings, "get", lambda key, *a, **kw: now[key] if key in now else real(key, *a, **kw))
    return now


def test_the_defaults_are_the_numbers_that_were_in_the_code():
    assert {k: settings.definition(k).default_value for k in DEFAULTS} == DEFAULTS
    assert set(L.KEYS) | {WORKFLOW_RED} == set(DEFAULTS)


def test_a_security_floor_cannot_be_set_lower():
    assert settings.definition(L.REASON_HIGH_IMPACT_MIN_KEY).min_value == 20
    assert settings.definition(L.REASON_MIN_KEY).min_value == 3
    assert settings.definition(L.VIEW_AS_MAX_MINUTES_KEY).max_value == 60


@pytest.mark.asyncio
async def test_the_page_reads_the_values_in_force(values, monkeypatch):
    monkeypatch.setattr(admin_page_limits, "verify_admin_secret", lambda *a, **k: None)
    assert await admin_page_limits.get_page_limits(x_admin_secret="x") == {
        "reason": {"min": 3, "high_impact_min": 20},
        "view_as": {"min_minutes": 5, "default_minutes": 30, "max_minutes": 60},
        "review": {"assign_max": 500, "claim_accept_max": 500}, "ai_batch": {"max_tours": 200, "max_cap_usd": 100}}
    values.update({L.REASON_MIN_KEY: 25, L.VIEW_AS_MAX_MINUTES_KEY: 20})
    got = await admin_page_limits.get_page_limits(x_admin_secret="x")
    # a high-impact reason never asks for less than an ordinary one; the usual length never exceeds the longest
    assert got["reason"] == {"min": 25, "high_impact_min": 25}
    assert got["view_as"] == {"min_minutes": 5, "default_minutes": 20, "max_minutes": 20}


ORDINARY = {
    "relabel": lambda r: admin_claim_labels.RelabelBody(label="ok", reason=r),
    "sku_bulk": lambda r: admin_content_workspace.SkuBulk(items=[{"tour_id": "t", "sku": "ZZ-1"}], reason=r),
    "link": lambda r: admin_content_workspace.LinkBody(tour_ids=["t"], supplier_id="s", reason=r),
    "apply": lambda r: admin_content_workspace.ApplyBody(reason=r),
    "wave_pause": lambda r: admin_waves.WavePause(reason=r),
    "wm_reject": lambda r: admin_writing_memory.RejectBody(reason=r),
    "wm_rollback": lambda r: admin_writing_memory.RollbackBody(reason=r),
    "wm_release": lambda r: admin_writing_memory.ReleaseReasonBody(reason=r),
    "wm_exemplar": lambda r: admin_writing_memory.ExemplarStatusBody(reason=r),
    "wm_keep": lambda r: admin_writing_memory.KeepBody(reason=r),
    "stage_off": lambda r: admin_llm_ops.LlmStageSwitch(enabled=False, reason=r),
    "view_as": lambda r: admin_view_as.StartBody(reason=r),
    "view_as_role": lambda r: admin_view_as.RoleStartBody(role="support", reason=r),
}


@pytest.mark.parametrize("name", sorted(ORDINARY))
def test_an_ordinary_reason_follows_the_setting(values, name):
    ORDINARY[name]("abc")
    with pytest.raises(ValidationError):
        ORDINARY[name]("ab")
    values[L.REASON_MIN_KEY] = 10
    ORDINARY[name]("abcdefghij")
    with pytest.raises(ValidationError, match="at least 10 characters"):
        ORDINARY[name]("  abcdefghi  ")   # spaces around it do not count


HIGH = {
    "budget": lambda r: admin_ai_gateway_budgets.ConnectionBudgetPut(reason=r),
    "exception": lambda r: admin_platform_compliance.ComplianceExceptionBody(
        subject_kind="control", subject_ref="zz", title="An exception", reason=r, risk_level="low",
        expires_on="2027-01-01"),
    "review": lambda r: admin_platform_compliance.ComplianceReviewBody(notes=r),
}


@pytest.mark.parametrize("name", sorted(HIGH))
def test_a_high_impact_reason_follows_the_setting(values, name):
    HIGH[name]("x" * 20)
    with pytest.raises(ValidationError):
        HIGH[name]("x" * 19)
    values[L.REASON_HIGH_IMPACT_MIN_KEY] = 30
    with pytest.raises(ValidationError, match="at least 30 characters"):
        HIGH[name]("x" * 29)


@pytest.mark.asyncio
async def test_the_services_refuse_with_the_same_values(values):
    values.update({L.REASON_MIN_KEY: 8, L.REASON_HIGH_IMPACT_MIN_KEY: 30})
    short, long_ = "seven c", "x" * 29
    assert tour_draft.clean_reason(short) is None and tour_draft.clean_reason("eight ch") == "eight ch"
    assert tour_draft.reason_range() == "8 to 500 characters"
    with pytest.raises(HTTPException, match="8 to 500 characters"):
        tour_detail._raw_edit_reason({"reason": short})
    with pytest.raises(store.WorkspaceError, match="8 to 500 characters"):
        store._normal_reason(short)
    tour = {"source_status": "active", "deleted_at": None, "sku_key": "ZZ-1"}
    with pytest.raises(sku.SkuError, match="at least 8 characters"):
        sku._refuse_one(tour, "ZZ-2", short)
    before = app_profile.AppProfile(app="cis", ai_enabled=True)
    with pytest.raises(ValueError, match="at least 8 characters"):
        app_profile.merged(before, {"ai_enabled": False, "disabled_reason": short})
    with pytest.raises(llm_connection_split.BudgetEditRefused, match="30 to 500 characters"):
        llm_connection_split.check_reason(long_)
    with pytest.raises(staff_sign_in_reset.ResetRefused, match="at least 30 characters"):
        staff_sign_in_reset.require_reason(long_)
    with pytest.raises(settings_registry.SettingsError, match="at least 30 characters"):
        await settings_registry.propose(MagicMock(), L.REASON_MIN_KEY, value=5, reason=long_, actor="admin:zz",
                                        base_version=0)
    with pytest.raises(route_evidence.EvidenceRefused, match="at least 30 characters"):
        await route_evidence.require("writer", eval_run_id=None, break_glass_reason=long_)


def test_an_old_short_reason_does_not_block_another_edit(values):
    off = app_profile.AppProfile(app="cis", ai_enabled=False, disabled_reason="drill")
    values["cis.platform.reason_min_chars"] = 10
    edited = app_profile.merged(off, {"ai_enabled": False, "bulk_paused": True})
    assert edited.bulk_paused and edited.disabled_reason == "drill"
    with pytest.raises(ValueError, match="at least 10"):
        app_profile.merged(off, {"disabled_reason": "again"})
    with pytest.raises(ValueError):
        app_profile.merged(off, {"disabled_reason": ""})


class _Reached(Exception):
    """propose() got past its checks and asked for a connection."""


@pytest.mark.asyncio
@pytest.mark.parametrize("key, most", [(L.REASON_HIGH_IMPACT_MIN_KEY, 200), (L.REASON_MIN_KEY, 100)])
async def test_a_page_without_a_reason_field_saves_at_the_longest_reason_setting(values, monkeypatch, key, most):
    """Platform > Roles & permissions writes its own reason: no value of the settings may stop it, and a person's
    reason of the same text is still refused."""
    assert settings.definition(key).max_value == most
    values[key] = most
    pool = MagicMock()
    pool.acquire.side_effect = _Reached
    monkeypatch.setattr(admin_role_tabs, "_actor", lambda request: "admin:zz")
    monkeypatch.setattr(admin_role_tabs, "_pool", lambda request: pool)
    body = admin_role_tabs.RoleTabsBody(tabs={"content": ["review"]}, base_version=0)
    with pytest.raises(_Reached):
        await admin_role_tabs.put_role_tabs(MagicMock(), body)
    with pytest.raises(settings_registry.SettingsError, match=f"at least {most} characters"):
        await settings_registry.propose(pool, role_tabs.KEY, value=body.tabs, reason=admin_role_tabs.REASON,
                                        actor="admin:zz", base_version=0)
    assert len(admin_role_tabs.REASON) >= L.SETTING_REASON_FLOOR


@pytest.mark.parametrize("start", [
    lambda **kw: admin_view_as.StartBody(reason="a check", **kw),
    lambda **kw: admin_view_as.RoleStartBody(role="support", reason="a check", **kw)])
def test_view_as_minutes_follow_the_settings(values, start):
    assert (start().minutes, start(minutes=None).minutes, start(minutes=60).minutes) == (30, 30, 60)
    for bad in (4, 61):
        with pytest.raises(ValidationError):
            start(minutes=bad)
    values.update({L.VIEW_AS_MAX_MINUTES_KEY: 25, L.VIEW_AS_DEFAULT_MINUTES_KEY: 15})
    assert (start().minutes, start(minutes=25).minutes) == (15, 25)
    with pytest.raises(ValidationError, match="at most 25 minutes"):
        start(minutes=30)


def test_place_card_edit_uses_the_shared_reason():
    assert admin_content_quality.PlaceCardFactsEdit.model_fields["reason"].metadata


@pytest.mark.asyncio
async def test_the_recipient_list_is_full_at_the_setting(values, monkeypatch):
    values[L.ALERT_RECIPIENTS_MAX_KEY] = 2
    conn = MagicMock(execute=AsyncMock(), fetchval=AsyncMock(side_effect=[None, 2]))
    conn.transaction.return_value.__aenter__ = AsyncMock()
    conn.transaction.return_value.__aexit__ = AsyncMock(return_value=False)
    pool = MagicMock()
    pool.acquire.return_value.__aenter__ = AsyncMock(return_value=conn)
    pool.acquire.return_value.__aexit__ = AsyncMock(return_value=False)
    cfg = MagicMock()
    monkeypatch.setattr(alert_recipients, "_checked_add", lambda *a: (cfg, "zz@example.com", None))
    monkeypatch.setattr(alert_recipients.ar, "list_email_subscriptions", AsyncMock(return_value=[]))
    with pytest.raises(alert_recipients.AlertRecipientError, match=r"full \(2 recipients\)"):
        await alert_recipients.add(pool, MagicMock(), actor="admin:zz", email="zz@example.com", note=None)


def test_data_coverage_limits_and_wording_come_from_the_settings(values):
    rows = {r.id: r for r in registry.ROWS}

    def shown(rid, **field):
        src = rows[rid].sources[0]
        return build.evaluate(rows[rid], {src: {"status": "ok", "values": field}}, {})

    age = shown("paa.demand_age_days", oldest_market_age_days=45)
    assert (age["limit"], age["missing"], age["expected_note"]) == (30, 15, "at most 30 days")
    crm = shown("crm.cache_age_min", cache_age_min=180)
    assert (crm["limit"], crm["missing"], crm["expected_note"]) == (120, 60, "at most 120 minutes")
    values.update({L.DEMAND_AGE_MAX_DAYS_KEY: 60, L.CRM_PASS_MAX_MINUTES_KEY: 240,
                   "cis.ops.recompute_lag_limit_s": 2700})
    assert shown("paa.demand_age_days", oldest_market_age_days=45)["missing"] == 0
    assert shown("crm.cache_age_min", cache_age_min=180)["status"] == "ok"
    lag = shown("recompute.lifecycle_lag_max", lag_max_min=50)
    assert (lag["limit"], lag["missing"], lag["expected_note"]) == (45, 5, "target at most 45 minutes")
    waiting = shown("recompute.lifecycle_waiting", waiting_over_limit=1, events=3)
    assert "over 45 minutes" in waiting["label"] and waiting["limit"] is None
    for r in registry.ROWS:   # every name in a label or a note is a term of its row
        for text in (r.label, r.expected_note):
            assert "{" not in (build._worded(text, r.terms() if r.terms else {}) or ""), r.id


def test_no_request_model_has_a_reason_length_of_its_own():
    """A reason field with a least length above 1 uses OrdinaryReason or HighImpactReason, so it follows the setting."""
    own = []
    for path in sorted((REPO / "api" / "routers").rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not (isinstance(node, ast.AnnAssign) and isinstance(node.value, ast.Call)
                    and re.fullmatch(r"\w*reason", getattr(node.target, "id", ""))):
                continue
            least = [k.value for k in node.value.keywords if k.arg == "min_length"]
            number = least[0].value if least and isinstance(least[0], ast.Constant) else 2 if least else 0
            if number > 1 and ast.unparse(node.annotation) not in ("OrdinaryReason", "HighImpactReason") \
                    and "td.REASON_MIN" not in ast.unparse(node.value):   # tour_draft.clean_reason checks these
                own.append(f"{path.relative_to(REPO).as_posix()}:{node.lineno}")
    assert not own, f"use shared.admin_limits.OrdinaryReason / HighImpactReason: {own}"


@pytest.mark.parametrize("role", sorted(staff_authz.ROLE_PERMS))
def test_every_staff_role_may_read_the_limits(role):
    """The forms of every role read them: customer_success and support start a view-as session without content.read."""
    who = staff_authz.StaffPrincipal(kind="staff", role=role, perms=staff_authz.ROLE_PERMS[role])
    assert staff_authz.denial_reason(who, "GET", "/admin/page-limits") is None


def test_the_cap_of_a_batch_follows_the_setting(values):
    def body(cap):
        return admin_ai_gateway.BatchSendBody(consumer="s1_attempt1", tour_ids=[TENANT], cap_usd=cap)

    assert body(100).cap_usd == 100
    for bad in (0, 100.01, float("nan"), float("inf")):
        with pytest.raises(ValidationError):
            body(bad)
    values[L.BATCH_CAP_MAX_USD_KEY] = 40
    assert admin_page_limits.page_limits()["ai_batch"]["max_cap_usd"] == 40
    with pytest.raises(ValidationError, match="at most 40 USD"):
        body(41)
    target = MagicMock(stage="s1_generate")
    item = MagicMock(custom_id="zz-1")
    with pytest.MonkeyPatch.context() as mp:   # the lane checks it again, whoever queued the batch
        mp.setattr(batch_lane, "closed_reason", lambda: None)
        mp.setattr(batch_lane, "stage_refusal", lambda stage: None)
        with pytest.raises(batch_lane.BatchCapExceeded, match="at most 40 USD"):
            batch_lane.guard(target, [item], 41)


def test_a_connection_without_a_policy_alerts_at_the_setting(values):
    def budget(spent):
        p = cost_guard.policy_of({}, "zz-conn")
        return cost_guard.ConnectionBudget("zz-conn", 100.0, spent, alert_pct=p.alert_pct)

    assert not budget(79).alerting and budget(80).alerting
    values[L.CONNECTION_ALERT_PCT_KEY] = 60
    assert budget(60).alerting and cost_guard.ConnectionBudget("zz-conn", 100.0, 60.0).alerting
    assert llm_connections._policy_defaults()["budget_alert_pct"] == 60
    own = {"zz-conn": cost_guard.ConnectionCostPolicy(connection_key="zz-conn", alert_pct=95, stored=True)}
    shown = llm_connections.policy_view(MagicMock(kind="bedrock"), cost_guard.policy_of(own, "zz-conn"))["cost_policy"]
    assert (shown["alert_pct"], shown["default_alert_pct"]) == (95, 60)   # its own percent stays


def test_the_colour_levels_follow_the_settings(values):
    assert L.provider_error_levels() == {"warn_pct": 5, "red_pct": 50}
    assert L.api_quota_levels() == {"warn_pct": 70, "red_pct": 90}
    values.update({L.PROVIDER_ERROR_RED_PCT_KEY: 3, L.QUOTA_RED_PCT_KEY: 60})   # amber never starts above red
    assert L.provider_error_levels() == {"warn_pct": 3, "red_pct": 3}
    assert L.api_quota_levels() == {"warn_pct": 60, "red_pct": 60}
