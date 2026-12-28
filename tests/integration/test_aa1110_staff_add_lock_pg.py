"""AA-1110 (S326, root ADR 0006a A16) — the business owner's add / lock right against real Postgres.

Proves the SQL of the limits (the actor re-read with the marker, the allow-list read of cis.staff.delegate_roles with
its default, a stored value and a scheduled one) and that a refusal leaves nothing behind. Invented names only; the one
business-owner row and every value row are removed at the end.
"""
import json
import os
import sys
import uuid

import asyncpg
import pytest
import pytest_asyncio
from _audit_cleanup import delete_audit_rows

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402
from test_aa816_staff_directory_writes import RecordingCognito  # noqa: E402

from api.services import settings_registry as reg  # noqa: E402
from api.services import staff_delegate as delegate  # noqa: E402
from api.services import staff_directory as sd  # noqa: E402
from shared import settings  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"


@pytest_asyncio.fixture
async def env():
    pool = await asyncpg.create_pool(DSN, min_size=1, max_size=3)
    tag = uuid.uuid4().hex[:8]
    ids = {}

    async def add(name, role="content", *, owner=False, marker=False, active=True):
        ids[name] = str(await pool.fetchval(
            "INSERT INTO shared.admin_users (username, password_hash, role, is_active, email, is_owner, "
            "is_business_owner) VALUES ($1, NULL, $2::shared.admin_role, $3, $4, $5, $6) RETURNING id",
            f"zz1110-{name}-{tag}", role, active, f"zz1110-{name}-{tag}@adventure.asia", owner, marker))
        return ids[name]

    async def value(conn, roles, version, *, later=False):
        vid = await conn.fetchval(
            "INSERT INTO shared.setting_value (key, value, version, proposed_by, reason, effective_from) "
            "VALUES ($1, $2::jsonb, $3, 'admin:zz-a', 'zz test: a reason of at least twenty characters', "
            "now() + make_interval(days => $4)) RETURNING id",
            delegate.DELEGATE_ROLES_KEY, json.dumps(roles), version, 1 if later else 0)
        await conn.execute("UPDATE shared.setting_value SET status = 'approved', decided_by = 'admin:zz-b', "
                           "decided_at = now() WHERE id = $1", vid)

    await pool.execute("UPDATE shared.admin_users SET is_business_owner = false WHERE is_business_owner")
    await add("owner", "admin", owner=True)
    await add("bo", "admin", marker=True)
    yield pool, ids, add, value, tag
    rows = await pool.fetch("SELECT id::text AS id FROM shared.admin_users WHERE username LIKE $1 OR email LIKE $1",
                            f"zz1110%{tag}%")
    await delete_audit_rows(pool, "resource_type = 'admin_user' AND resource_id = ANY($1::text[])",
                            [r["id"] for r in rows])
    await pool.execute("DELETE FROM shared.admin_users WHERE id::text = ANY($1::text[])", [r["id"] for r in rows])
    await pool.close()


async def _refused(coro):
    with pytest.raises(sd.StaffDirectoryError) as exc:
        await coro
    assert exc.value.status == 403
    return exc.value.code


@pytest.mark.asyncio
async def test_add_lock_unlock_and_the_refusals(env):
    pool, ids, add, _, tag = env
    cognito, bo = RecordingCognito(), ids["bo"]
    email = f"zz1110-new-{tag}@adventure.asia"
    res = await sd.create_staff(pool, cognito, actor_id=bo, email=email, display_name="Zz New", role="content",
                                booking_role="sales", crm_roles=["support"])
    assert res.created
    await sd.disable_staff(pool, cognito, actor_id=bo, staff_id=res.staff_id)
    assert await pool.fetchval("SELECT is_active AS a FROM shared.admin_users WHERE id = $1::uuid",
                               res.staff_id) is False
    cognito.calls.clear()
    await sd.enable_staff(pool, cognito, actor_id=bo, staff_id=res.staff_id)
    assert cognito.calls[-1] == ("enable", email) and ("remove", email, "cis-admin") in cognito.calls
    await sd.sync_staff(pool, cognito, actor_id=bo, staff_id=res.staff_id)
    audit = await pool.fetch("SELECT actor, action FROM acp_shared.audit_log WHERE resource_type = 'admin_user' "
                             "AND resource_id = $1", res.staff_id)
    assert sorted(a["action"] for a in audit) == ["staff.cognito_synced", "staff.created", "staff.disabled",
                                                  "staff.enabled"]
    assert {a["actor"] for a in audit} == {f"admin:{bo}"}

    # an administrator role: nothing is written
    bad = f"zz1110-bad-{tag}@adventure.asia"
    for roles in ({"role": "admin"}, {"role": "content", "booking_role": "admin"},
                  {"role": "content", "crm_roles": ["platform_admin"]}):
        assert await _refused(sd.create_staff(pool, cognito, actor_id=bo, email=bad, display_name="Zz Bad",
                                              **roles)) == delegate.SCOPE_CODE
    assert await pool.fetchval("SELECT count(*) AS n FROM shared.admin_users WHERE email = $1", bad) == 0

    other_admin = await add("admin", "admin")
    await sd.disable_staff(pool, cognito, actor_id=bo, staff_id=other_admin)   # locked, and not hers to bring back
    assert await pool.fetchval("SELECT is_active AS a FROM shared.admin_users WHERE id = $1::uuid",
                               other_admin) is False
    never = (ids["owner"], bo)
    for fn, targets in ((sd.enable_staff, (other_admin, *never)), (sd.sync_staff, (other_admin, *never)),
                        (sd.disable_staff, never)):
        for target in targets:
            assert await _refused(fn(pool, cognito, actor_id=bo, staff_id=target)) == delegate.SCOPE_CODE
    assert await _refused(sd.change_roles(pool, cognito, actor_id=bo, staff_id=res.staff_id, role="support")) == \
        "not_owner"
    await pool.execute("UPDATE shared.admin_users SET is_business_owner = false WHERE id = $1::uuid", bo)
    assert await _refused(sd.disable_staff(pool, cognito, actor_id=bo, staff_id=res.staff_id)) == "not_owner"


@pytest.mark.asyncio
async def test_the_list_in_force(env):
    pool, _, _, value, _ = env
    d = settings.definition(delegate.DELEGATE_ROLES_KEY)
    async with pool.acquire() as conn:
        tr = conn.transaction()   # setting values are append-only: rolled back, never deleted
        await tr.start()
        try:
            def widens(value):
                return delegate.widens_right(conn, d, value, reg._value_in_force, reg._UNKNOWN)

            assert await delegate.delegate_roles(conn) == set(d.default_value)
            await value(conn, ["cis:content", "cis:support"], 1)
            await value(conn, ["cis:content"], 2, later=True)
            assert await delegate.delegate_roles(conn) == {"cis:content", "cis:support"}   # not the scheduled one
            assert await widens(["cis:content", "cis:support"]) is True   # it would undo it
            assert await widens(["cis:content"]) is False
        finally:
            await tr.rollback()
