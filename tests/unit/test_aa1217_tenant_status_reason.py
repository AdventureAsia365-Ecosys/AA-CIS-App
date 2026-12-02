"""AA-1217 (S300 UI audit P0-07) — PATCH /admin/tenants/{id} takes an optional `reason` with a suspend / resume: it goes
into the STATUS_CHANGED audit row only and never widens what a role may change. Mocked asyncpg, the helpers of
test_aa766_tenant360.py."""
import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from api.routers import admin
from services.acp_shared.audit_log import AdminTenantAuditAction
from tests.unit.test_aa766_tenant360 import (  # noqa: F401 (autouse fixtures are imported for this module too)
    TENANT_ID, _SECRET, _admin_secret, _audit_rows, _before, _conn, _request, _research_window,
)

pytestmark = pytest.mark.usefixtures("seeded_plans")


async def _patch(conn, body, role="admin"):
    return await admin.update_tenant(
        TENANT_ID, admin.UpdateTenantRequest(**body), _request(conn),
        x_admin_secret=_SECRET, x_admin_user_id="u-1", x_admin_role=role,
    )


@pytest.mark.asyncio
async def test_suspend_reason_lands_in_the_status_audit_row():
    conn = _conn()
    conn.fetchrow.return_value = _before()
    out = await _patch(conn, {"is_active": False, "reason": "  Unpaid invoice since October  "})
    assert out["changed"] == ["status"] and out["tenant_status"] == "suspended"
    assert _audit_rows(conn) == [(AdminTenantAuditAction.STATUS_CHANGED, "admin:u-1",
                                  {"before": "active", "after": "suspended", "reason": "Unpaid invoice since October"})]


@pytest.mark.asyncio
async def test_resume_without_reason_keeps_the_old_audit_shape():
    conn = _conn()
    conn.fetchrow.return_value = _before(is_active=False)
    await _patch(conn, {"is_active": True, "reason": "   "})
    assert _audit_rows(conn) == [(AdminTenantAuditAction.STATUS_CHANGED, "admin:u-1",
                                  {"before": "suspended", "after": "active"})]


@pytest.mark.asyncio
async def test_finance_may_still_suspend_with_a_reason():
    # billing.write may send only the billing fields (plan_tier, is_active): the reason is not a field of the tenant.
    conn = _conn()
    conn.fetchrow.return_value = _before()
    out = await _patch(conn, {"is_active": False, "reason": "Card declined"}, role="finance")
    assert out["changed"] == ["status"]


@pytest.mark.asyncio
async def test_reason_alone_is_nothing_to_update():
    with pytest.raises(HTTPException) as e:
        await _patch(_conn(), {"reason": "just a note"})
    assert e.value.status_code == 422


def test_reason_is_capped_at_2000_chars():
    with pytest.raises(ValidationError):
        admin.UpdateTenantRequest(is_active=False, reason="x" * 2001)
