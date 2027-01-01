"""AA-882 (S241 GĐ3) — one or two sample routes per router, per principal, through the real app.

test_aa882_staff_authz.py checks the decision for every POLICY route (pure) and the refusals through
the app. This file checks the other half on a sample of each router: a principal that HAS the
capability gets past staff_policy into the endpoint (the DB pool raises, a body error is a 422, or the
endpoint answers on its own), and one that does not is refused with the policy's 403 — for admin,
reviewer, content and the machine (secret without x-admin-role).
"""
from __future__ import annotations

import re
from unittest.mock import AsyncMock, MagicMock

import pytest

from api.core.staff_authz import MACHINE_ROUTES, POLICY, ROLE_PERMS, policy_capabilities
from api.main import app
from api.routers import admin, admin_settings

_SECRET = "aa882-gd3-test-admin-secret"
_UUID = "00000000-0000-0000-0000-00000000aa82"

# (router module, method, route template, json body). Bodies are minimal: an allowed principal may get a
# 422 from the endpoint's own validation, which is past the policy too.
SAMPLES = [
    ("admin", "PATCH", "/admin/master/{tour_id}/trash", None),
    ("admin", "PUT", "/admin/notifications/read-all", None),
    ("admin", "GET", "/admin/tenants", None),
    ("admin_tenant360", "GET", "/admin/tenants/{tenant_id}/cost", None),
    ("admin_view_as", "POST", "/admin/tenants/{tenant_id}/view-as", {"reason": "Checking a held piece"}),  # AA-1035 s2
    ("admin_session", "GET", "/admin/session", None),                                            # AA-1127 C3
    ("admin_tenant_assignments", "GET", "/admin/tenant-assignments", None),                       # AA-1035 s2
    ("admin_tenant_provision", "POST", "/admin/tenants/{tenant_id}/provision", {}),
    ("admin_tenant_subscription", "PUT", "/admin/tenants/{tenant_id}/entitlement-overrides/{feature_key}", {}),
    ("admin_tenant_addon_requests", "POST", "/admin/tenants/{tenant_id}/addon-requests/{request_id}/decline", {}),
    ("admin_tenant_erasure", "GET", "/admin/job-runner/erasure/requests", None),                # AA-1093 L2
    ("admin_tenant_erasure", "POST", "/admin/job-runner/erasure/requests/{request_id}/approve", {}),  # AA-1093 L2
    ("admin_plans", "POST", "/admin/plans", {}),
    ("admin_pipeline", "POST", "/admin/review-queue/{review_id}/approve", {}),
    ("admin_pipeline", "POST", "/admin/run-tour-async", {}),
    ("admin_pipeline", "POST", "/admin/brands", {}),
    ("admin_pipeline", "GET", "/admin/infra/status", None),
    ("admin_atoms", "PATCH", "/admin/atoms/{atom_id}", {"text": "x"}),
    ("admin_a4", "POST", "/admin/a4/publish-log/{publish_id}/unpublish", {}),
    ("admin_content_quality", "PATCH", "/admin/content-quality/place-cards/{card_id}", {}),
    ("admin_tenant_compliance", "POST", "/admin/tenant-qa/compliance/{flag_id}/release", {"reason": "ok"}),  # AA-1039
    ("admin_photos", "POST", "/admin/photos/{photo_id}/assign", {}),
    ("admin_photo_folders", "GET", "/admin/photos/review", None),                          # AA-1414 (a read)
    ("admin_photo_folders", "POST", "/admin/photos/folders/{drive_folder_id}/decision", None),   # AA-1414 photos.write
    ("admin_photo_folders", "POST", "/admin/photos/review/places/decision", None),         # AA-1414 photos.write
    ("admin_photo_folders", "POST", "/admin/photos/match", {}),                            # AA-1414 photos.bulk
    ("admin_photo_sources", "GET", "/admin/photos/sources", None),                         # AA-1413 (a read)
    ("admin_photo_sources", "POST", "/admin/photos/sources/{source_id}/sync", None),       # AA-1413 photos.bulk
    ("admin_place_cover", "GET", "/admin/photos/places/covers", None),                  # AA-1452 (a read)
    ("admin_place_cover", "POST", "/admin/photos/places/{destination_id}/cover", {}),   # AA-1452 photos.write
    ("admin_tour_options", "GET", "/admin/tour-options", None),                        # AA-1243 (a read)
    ("admin_places", "POST", "/admin/places/backfill", {"limit": 999}),
    ("admin_supply_content", "POST", "/admin/supply-content/{entity_id}/versions/{version_id}/publish", None),
    ("admin_segment_research", "POST", "/admin/segment-research/run", {}),
    ("admin_waves", "POST", "/admin/waves/{wave_id}/close", None),
    ("admin_waves", "POST", "/admin/waves/check", None),
    ("admin_ops_status_p2", "POST", "/admin/overview/incidents", {}),                    # AA-1142
    ("admin_overview", "GET", "/admin/overview", None),
    ("admin_ops_assist", "GET", "/admin/ops-assist/catalog", None),                     # AA-1154
    ("admin_my_work", "GET", "/admin/my-work/summary", None),                           # AA-1156
    ("admin_today", "GET", "/admin/today/peers", None),                                 # AA-1390
    ("admin_content_workspace", "POST", "/admin/content-workspace/supplier-links/apply-suggestions",
     {"dry_run": True, "reason": "zz test"}),                                           # AA-1148
    ("admin_content_workspace", "GET", "/admin/content-workspace/tours/{tour_id}/impact", None),   # AA-1181 e
    ("admin_content_workspace", "GET", "/admin/content-workspace/photos", None),                  # AA-1181 f
    ("admin_content_workspace", "POST", "/admin/content-workspace/tours/{tour_id}/tripplanner-preview",
     None),                                                                             # AA-1181 b
    ("admin_budgets", "GET", "/admin/budgets", None),
    ("admin_llm_ops", "GET", "/admin/spend/daily", None),
    ("admin_usage_explorer", "GET", "/admin/usage-explorer/query", None),               # AA-1045
    ("admin_usage_explorer", "POST", "/admin/usage-explorer/rollup/run",
     {"from": "2026-11-01T00:00:00+00:00", "to": "2026-11-01T01:00:00+00:00"}),         # AA-1045 (ops.write)
    ("admin_ai_gateway", "GET", "/admin/ai-gateway/providers", None),
    ("admin_ai_gateway", "GET", "/admin/ai-gateway/trace", None),
    ("admin_ai_gateway", "GET", "/admin/ai-gateway/budgets", None),
    ("admin_ai_gateway", "GET", "/admin/ai-gateway/calls", None),
    ("admin_ai_gateway", "GET", "/admin/ai-gateway/experiments", None),                  # AA-900 UI (C4)
    ("admin_ai_gateway", "GET", "/admin/ai-gateway/access", None),                       # AA-1025 C1 follow-up
    ("admin_ai_gateway", "GET", "/admin/ai-gateway/tenant-budgets/{tenant_id}", None),     # AA-1016 UI (C4)
    ("admin_ai_gateway", "PUT", "/admin/ai-gateway/tenant-budgets/{tenant_id}", {"monthly_usd": 5}),
    ("admin_ai_gateway", "DELETE", "/admin/ai-gateway/tenant-budgets/{tenant_id}", None),
    ("admin_llm_route_control", "GET", "/admin/ai-gateway/route-control", None),           # AA-1042
    ("admin_ai_gateway_spend", "GET", "/admin/ai-gateway/spend-controls", None),             # AA-1126
    ("admin_ai_gateway_spend", "GET", "/admin/ai-gateway/budget-health", None),              # AA-1310
    ("admin_ai_gateway_spend", "POST", "/admin/ai-gateway/anomaly-breaker/{app}/reset", None),  # AA-1126
    ("admin_ai_gateway_budgets", "GET", "/admin/ai-gateway/connection-budgets", None),             # AA-1143
    ("admin_ai_gateway_budgets", "PUT", "/admin/ai-gateway/connection-budgets/{connection_key}", None),  # AA-1143
    ("admin_llm_route_control", "POST", "/admin/ai-gateway/route-control/save",
     {"order_mode": "aws_first", "expected_version": 1}),
    ("admin_llm_route", "GET", "/admin/ai-gateway/route-policy", None),                  # AA-1042 Trace tab
    ("admin_llm_route", "PUT", "/admin/ai-gateway/route-policy/{stage}", {"fallback_alert_pct": 20}),
    ("admin_dashboard", "GET", "/admin/dashboard/summary", None),
    ("admin_page_limits", "GET", "/admin/page-limits", None),
    ("admin_search", "GET", "/admin/search", None),
    ("admin_seo", "GET", "/admin/seo-intelligence", None),
    ("admin_platform", "GET", "/admin/platform/staff", None),
    ("admin_platform", "GET", "/admin/platform/staff/{staff_id}", None),
    ("admin_platform_roles", "GET", "/admin/platform/presets", None),                    # AA-1155 T14
    ("admin_role_tabs", "GET", "/admin/platform/role-tabs", None),                       # AA-1431
    ("admin_role_tabs", "PUT", "/admin/platform/role-tabs", {"tabs": {"content": ["review"]}, "base_version": 0}),
    ("admin_platform_compliance", "GET", "/admin/platform/compliance", None),              # AA-1170
    ("admin_platform_ops", "GET", "/admin/platform/apps", None),      # AA-884
    ("admin_platform_ops", "GET", "/admin/platform/audit", None),
    ("admin_platform_ops", "GET", "/admin/platform/cost", None),
    ("admin_aws_bills", "GET", "/admin/aws-bills", None),                                 # AA-1197
    ("admin_aws_bills", "POST", "/admin/aws-bills/refresh", {}),
    ("admin_aws_bills", "GET", "/admin/aws-bills/{account_key}/{month}/pdf", None),          # AA-1197 slice 3
    ("admin_aws_bill_invoices", "GET", "/admin/aws-bills/{account_key}/{month}/invoices", None),   # AA-1277
    ("admin_aws_bill_invoices", "POST", "/admin/aws-bills/{account_key}/{month}/invoices/{invoice_id}/approve", {}),
    ("admin_cost_statement", "GET", "/admin/cost-statement/{month}", None),
    ("admin_cost_statement", "GET", "/admin/cost-statement/{month}/pdf", None),
    ("admin_alert_recipients", "GET", "/admin/platform/alert-recipients", None),      # AA-913
    ("admin_alert_recipients", "POST", "/admin/platform/alert-recipients/refresh", None),
    ("admin_alerts_catalogue", "GET", "/admin/platform/alerts/catalogue", None),        # AA-1171
    ("admin_alerts_catalogue", "GET", "/admin/platform/alerts/summary", None),
    ("admin_crm_console", "GET", "/admin/platform/crm/agencies", None),      # AA-941
    ("admin_crm_console", "POST", "/admin/platform/crm/agencies/{tenant_id}/lock", {"ticket_ref": "AA-941"}),
    ("admin_data_model", "GET", "/admin/data-model", None),      # AA-894
    ("admin_sheet_reconcile", "GET", "/admin/sheet-reconcile", None),      # AA-1415
    ("admin_docs", "GET", "/admin/docs/manifest", None),         # AA-898
    ("admin_product_catalogue", "GET", "/admin/platform/catalogue", None),   # AA-1106
    ("admin_platform_delivery", "GET", "/admin/platform/delivery", None),   # AA-1108
    ("web_vitals", "GET", "/admin/platform/web-vitals", None),   # AA-1201
    ("admin_data_coverage", "GET", "/admin/data-coverage", None),      # AA-992
    ("admin_tour_workspace", "GET", "/admin/tour-workspace/{key}", None),      # AA-1436
    ("admin_tours_missing", "GET", "/admin/tours-missing-data", None),      # AA-1316
    ("admin_tour_sync", "GET", "/admin/tour-sync", None),        # AA-1428
    ("admin_tour_sync", "POST", "/admin/tour-sync/run", None),
    ("admin_aa_content", "PUT", "/admin/aa-content/{content_id}/draft",      # AA-977
     {"title": "t", "expected_updated_at": "2026-10-24T08:00:00Z"}),
    ("admin_aa_content", "POST", "/admin/aa-content/{content_id}/publish",
     {"expected_updated_at": "2026-10-24T08:00:00Z"}),
    ("admin_writing_memory", "GET", "/admin/writing-memory/signals", None),      # AA-917
    ("admin_writing_memory", "POST", "/admin/writing-memory/candidates/{rule_id}/reject", {"reason": "not useful"}),
    ("admin_writing_memory", "POST", "/admin/writing-memory/candidates/{rule_id}/activate", None),      # AA-918
    ("admin_writing_memory", "POST", "/admin/writing-memory/releases/{release_id}/activate", None),      # AA-919
    ("admin_writing_memory", "GET", "/admin/writing-memory/releases/active", None),
    ("admin_claim_labels", "POST", "/admin/writing-memory/claim-labels/import", {}),                 # AA-1048 W2
    ("admin_claim_labels", "GET", "/admin/writing-memory/claim-labels/{set_id}/{set_version}/report", None),
    ("admin_eval_runs", "GET", "/admin/writing-memory/eval-runs/{run_id}", None),               # AA-1169
    ("admin_claim_shadow", "GET", "/admin/writing-memory/claim-shadow/summary", None),                # AA-1050 W4
    ("admin_reports", "GET", "/admin/reports", None),      # AA-1003
    ("admin_reports", "POST", "/admin/reports/{report_id}/run", {}),
    ("admin_quality_funnel", "GET", "/admin/quality/funnel", None),   # AA-900 W0 (ops.read or lab.read)
    ("admin_quality_lineage", "GET", "/admin/quality/lineage/coverage", None),   # AA-1052 W6 (ops.read or lab.read)
    ("admin_facts", "GET", "/admin/facts", None),      # AA-814
    ("admin_facts", "PATCH", "/admin/facts/{fact_id}", {"body": "b", "expected_updated_at": "2026-10-29T08:00:00Z"}),
    ("admin_reference_prices", "GET", "/admin/reference-prices", None),   # AA-1091 (content reads, admin writes)
    ("admin_reference_prices", "POST", "/admin/reference-prices/accept", {"source_keys": ["k"]}),
    ("admin_settings_registry", "POST", "/admin/settings/registry/{key}/proposals", {}),   # S279 thresholds L1
    ("admin_quality_thresholds", "GET", "/admin/quality/thresholds", None),                # S279 thresholds L2
    ("v1_trip_page", "POST", "/admin/trip-pages/{tour_id}/publish", None),
    ("v1_pipeline", "POST", "/v1/pipeline/review-queue/{review_id}/approve", {}),
]

PRINCIPALS = ["admin", "content", None]  # None = machine (secret, no role header)

_POLICY_DENIALS = ("Role '", "This route needs a staff role", "Unknown staff role")


def _concrete(path: str) -> str:
    return re.sub(r"\{\w+\}", _UUID, path)


@pytest.fixture
def client(monkeypatch):
    from fastapi.testclient import TestClient

    monkeypatch.setenv("ADMIN_SECRET", _SECRET)        # /v1 staff guards read it per call
    monkeypatch.setattr(admin, "ADMIN_SECRET", _SECRET)
    monkeypatch.setattr(admin_settings, "ADMIN_SECRET", _SECRET)
    pool = MagicMock()
    pool.acquire = MagicMock(side_effect=AssertionError("the DB must not be reached"))
    for name in ("fetch", "fetchrow", "fetchval", "execute"):
        setattr(pool, name, AsyncMock(side_effect=AssertionError("the DB must not be reached")))
    monkeypatch.setattr(app.state, "pool", pool, raising=False)
    monkeypatch.setattr(app.state, "redis", None, raising=False)
    return TestClient(app, raise_server_exceptions=True)


def _outcome(client, method, path, body, role) -> str:
    """"denied" when staff_policy refused the call, "reached" when it got past the policy."""
    headers = {"X-Admin-Secret": _SECRET, "x-admin-user-id": "aa882-gd3"}
    if role is not None:
        headers["x-admin-role"] = role
    try:
        resp = client.request(method, _concrete(path), json=body, headers=headers)
    except Exception:  # noqa: BLE001 — the endpoint ran (DB pool / missing app state raised)
        return "reached"
    if resp.status_code == 403 and str(resp.json().get("detail", "")).startswith(_POLICY_DENIALS):
        return "denied"
    return "reached"


def _expected(method, path, role) -> str:
    capability = POLICY.get((method, path))
    if capability is None:
        return "reached"
    if role is None:
        return "reached" if (method, path) in MACHINE_ROUTES else "denied"
    # AA-1035: an any_of entry passes with any of its capabilities
    return "reached" if any(c in ROLE_PERMS[role] for c in policy_capabilities(capability)) else "denied"


def test_every_router_with_routes_has_a_sample():
    from tests.unit.test_aa882_route_policy import _staff_routes

    modules = {r.endpoint.__module__.rsplit(".", 1)[-1] for _, _, r, _ in _staff_routes()}
    sampled = {m for m, *_ in SAMPLES}
    # admin_api_docs (GET openapi.json, admin-only by its own inline check), admin_decisions,
    # admin_job_runner and admin_settings are covered route by route in test_aa882_staff_authz.py.
    assert modules - sampled <= {"admin_api_docs", "admin_decisions", "admin_job_runner", "admin_settings"}


def test_samples_are_real_routes():
    from tests.unit.test_aa882_route_policy import _staff_routes

    keys = {(m, p) for m, p, _, _ in _staff_routes()}
    assert not [s for s in SAMPLES if (s[1], s[2]) not in keys]


@pytest.mark.parametrize("role", PRINCIPALS, ids=lambda r: r or "machine")
@pytest.mark.parametrize("sample", SAMPLES, ids=lambda s: f"{s[1]} {s[2]}")
def test_sample_route_per_principal(client, sample, role):
    _, method, path, body = sample
    assert _outcome(client, method, path, body, role) == _expected(method, path, role), \
        (role, method, path, POLICY.get((method, path)))


def test_reviewer_keeps_the_review_queue_and_loses_the_master_lifecycle(client):
    """The two behaviours a reviewer notices: Review Queue actions work, Master Content trash does not."""
    assert _outcome(client, "POST", "/admin/review-queue/{review_id}/approve", {}, "content") == "reached"
    assert _outcome(client, "PATCH", "/admin/master/{tour_id}/trash", None, "content") == "denied"


def test_brand_identity_tenant_jwt_path_is_not_narrowed(client):
    """AA-424: a tenant edits its own brand with a Bearer JWT and no secret. staff_policy_if_staff
    must leave that request to the route's own guard (here 401 for a bad token), not deny it."""
    resp = client.post("/admin/brand-identity", json={}, headers={"Authorization": "Bearer not-a-jwt"})
    assert resp.status_code != 403 or not str(resp.json().get("detail", "")).startswith(_POLICY_DENIALS)
    staff = client.post("/admin/brand-identity", json={},
                        headers={"X-Admin-Secret": _SECRET, "x-admin-role": "content"})
    assert staff.status_code == 403
    assert staff.json()["detail"] == "Role 'content' lacks the 'content.settings.write' permission"


@pytest.mark.parametrize("path", ["/v1/pipeline/review-queue"])  # /v1/rules: retired by AA-923
def test_v1_staff_reads_keep_their_401_without_credentials(client, path):
    assert client.get(path).status_code == 401
