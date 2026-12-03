"""AA-1372 (S303; CIS 521) — the agency approval switch on Platform › Settings (area "content").

``cis.content.t2_requires_agency_approval`` (bool, platform + tenant, default on): when on for an agency, a T2 tour
rewrite that AI wrote (status ai_generated, QA passed) is NOT served on the agency's TripPlanner site until the agency
approves it in the Content studio (PATCH /v1/tours/versions/{id} action approve). Its approved versions and its own
edits are always served. The database policy ``catalog_owner_tenant_text_read`` behind ``catalog.v_tenant_tour_v1``
(CIS 521) reads the value in force itself; the Content studio's site state (services/tenant_account/site_state.py,
the code PR) reads it with the same fail-closed rule. The key equals the CIS 521 seed
(tests/integration/test_aa1372_migration_521.py and the settings-lint reader check,
tests/unit/test_s279_settings_lint.py).
"""
from __future__ import annotations

T2_REQUIRES_AGENCY_APPROVAL = "cis.content.t2_requires_agency_approval"

ALL = (T2_REQUIRES_AGENCY_APPROVAL,)
