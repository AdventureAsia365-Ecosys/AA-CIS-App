"""AA-1370 (S303, launch pricing, contract tenant.entitlements.v1 1.13) — migration 520: the setting
cis.billing.plan_fees_mode (charge | reference_only, default reference_only) and catalog.v_tenant_billing_v1 with
bill_free for every non-internal tenant while the plan fees are reference only, plus bill_free_reason.

The conftest replay runs only 520's settings-seed block (tests/integration/_replay_parts.py). This module builds on
test_aa1116_migrations_443_444's chain (Dev after 244 + 245, db_migrator; 357, 377, 379, 390, 429, 438, 443 and 444
applied as db_migrator, errors NOT swallowed), applies 520 twice, and undoes 520 then the chain at teardown.

  * the setting: enum charge | reference_only, default reference_only, area billing, maker-checker, enforced;
  * the view: 444's 30 columns in their order then bill_free_reason, owner catalog_owner, security_barrier, booking
    only; the 444 column list still answers;
  * as booking: by default every non-internal tenant (agency, demo) is bill_free with reason launch, an internal
    tenant is not; a pilot reads reason pilot; an approved charge brings the 444 rule back (a non-pilot agency billed,
    a pilot still free), and charge with pilot_free off bills the pilot too; a proposal is not served;
  * the list prices and catalog.v_tenant_ai_budget_v1 (the AI caps TripPlanner reads) are unchanged by the mode.
Invented names only.
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.insert(0, os.path.dirname(__file__))
import test_aa642_migration_323 as t323  # noqa: E402
import test_aa860_migration_245 as t245  # noqa: E402
import test_aa1028_migration_357 as t357  # noqa: E402
import test_aa1037_migration_377 as t377  # noqa: E402
import test_aa1038_migration_379 as t379  # noqa: E402
import test_aa1038_migration_390 as t390  # noqa: E402
import test_aa1090_migrations_428_429 as t429  # noqa: E402
import test_aa1116_migration_438 as t438  # noqa: E402
import test_aa1116_migrations_443_444 as t444  # noqa: E402
from test_aa860_migration_245 import rds_like_245  # noqa: E402,F401  (module fixture: Dev after 244 + 245)
from test_aa860_migration_246 import db_migrator_login  # noqa: E402,F401  (module fixture: db_migrator, 246)

HERE = os.path.dirname(__file__)
M520 = os.path.join(HERE, "..", "..", "api", "migrations", "520_aa1370_plan_fees_mode.sql")
BILLING = t438.BILLING
KEY = "cis.billing.plan_fees_mode"
# Copy this into the AA-Booking view stub when its drafts read the reason (contract 1.13).
BILLING_COLUMNS = t444.BILLING_COLUMNS + ", bill_free_reason text"


def undo_520(a):
    a.execute("DELETE FROM shared.schema_versions WHERE version = '520'")
    # The appended column goes with the 377 undo (DROP VIEW); the setting row stays (the replay seeds it too).


@pytest.fixture(scope="module", autouse=True)
def applied_520(db_migrator_login):  # noqa: F811
    admin = t245._connect()
    admin.autocommit = True
    a = admin.cursor()
    chain = (t357.M357, t377.M377, t379.M379, t390.M390, t429.M429, t438.M438, t444.M443, t444.M444)

    def undo_all():
        undo_520(a)
        t444.undo_444(a)
        t438.undo_438(a)
        t429.undo_429(a)
        t390.undo_390(a)
        t379.undo_379(a)
        t377.undo_377(a)
        t357.undo_357(a)

    try:
        undo_all()
        for m in chain:
            t323._apply(m)
        t323._apply(M520)
        t323._apply(M520)                                     # idempotent re-run
        yield
    finally:
        undo_all()
        admin.close()


@pytest.fixture
def cur():
    c = t245._connect()
    c.autocommit = False
    try:
        yield c.cursor()
    finally:
        c.rollback()
        c.close()


def _tenant(cur, label, *, kind="agency", pilot=False):
    tid = t377._tenant(cur, label)
    cur.execute("UPDATE shared.tenants SET kind = %s, is_pilot = %s WHERE tenant_id = %s", (kind, pilot, tid))
    cur.execute("INSERT INTO shared.tenant_subscription (tenant_id, product, plan_key, status, seats, updated_by) "
                "VALUES (%s, 'crm', 'crm.core', 'active', 3, 'test')", (tid,))
    return tid


def _free(cur, tid):
    rows = t438._as(cur, "booking", f"SELECT product, bill_free, bill_free_reason, price_usd_monthly FROM {BILLING} "
                                    f"WHERE tenant_id = %s ORDER BY product", tid)
    return {r["product"]: (r["bill_free"], r["bill_free_reason"]) for r in rows}


def test_registered_once(cur):
    cur.execute("SELECT count(*) AS n FROM shared.schema_versions WHERE version = '520'")
    assert cur.fetchone()[0] == 1


def test_the_setting(cur):
    cur.execute("SELECT app, area, value_type, allowed_values, default_value, scope_kind, impact, approval, enforced, "
                "evidence_required, env_override FROM shared.setting_definition WHERE key = %s", (KEY,))
    assert cur.fetchone() == ("cis", "billing", "enum", ["charge", "reference_only"], "reference_only", "platform",
                              "high", "maker_checker", True, False, None)
    cur.execute("SELECT value #>> '{}' FROM shared.v_setting_billing_effective WHERE key = %s", (KEY,))
    assert cur.fetchone()[0] == "reference_only"


def test_columns_owner_and_barrier(cur):
    assert t438._cols(cur, BILLING) == BILLING_COLUMNS
    cur.execute("SELECT pg_get_userbyid(relowner) AS o, 'security_barrier=true' = ANY(reloptions) AS b "
                "FROM pg_class WHERE oid = %s::regclass", (BILLING,))
    assert cur.fetchone() == ("catalog_owner", True)


def test_booking_only(cur):
    cur.execute("SELECT rolname FROM pg_roles WHERE rolname = ANY(%s)",
                (["booking", "tripplanner", "aa_app_user", "cis_app", "crm_app"],))
    for (role,) in cur.fetchall():
        cur.execute("SELECT has_table_privilege(%s, %s, 'SELECT') AS ok", (role, BILLING))
        assert cur.fetchone()[0] is (role == "booking"), role


def test_the_444_column_list_still_answers(cur):
    tid = _tenant(cur, "Zz Larkspur Bay")
    names = ", ".join(c.split()[0] for c in t444.BILLING_COLUMNS.split(", "))
    rows = t438._as(cur, "booking", f"SELECT {names} FROM {BILLING} WHERE tenant_id = %s", tid)
    assert len(rows) == 2


@pytest.mark.parametrize("kind", ["agency", "demo"])
def test_reference_only_frees_every_non_internal_tenant(cur, kind):
    tid = _tenant(cur, "Zz Larkspur Bay", kind=kind)
    assert _free(cur, tid) == {"content": (True, "launch"), "crm": (True, "launch")}


def test_an_internal_tenant_keeps_the_444_rule(cur):
    tid = _tenant(cur, "Zz Larkspur Bay", kind="internal")
    assert _free(cur, tid) == {"content": (False, None), "crm": (False, None)}


def test_a_pilot_reads_reason_pilot(cur):
    tid = _tenant(cur, "Zz Larkspur Bay", pilot=True)
    assert _free(cur, tid) == {"content": (True, "pilot"), "crm": (True, "pilot")}


def test_charge_brings_the_444_rule_back(cur):
    agency = _tenant(cur, "Zz Larkspur Bay")
    pilot = _tenant(cur, "Zz Quillon Reach", pilot=True)
    t438._approve(cur, KEY, "charge")
    assert _free(cur, agency) == {"content": (False, None), "crm": (False, None)}
    assert _free(cur, pilot) == {"content": (True, "pilot"), "crm": (True, "pilot")}
    t438._approve(cur, "cis.billing.pilot_free", False)
    assert _free(cur, pilot) == {"content": (False, None), "crm": (False, None)}


def test_a_proposal_is_not_served(cur):
    tid = _tenant(cur, "Zz Larkspur Bay")
    cur.execute("INSERT INTO shared.setting_value (key, value, version, effective_from, proposed_by, reason) "
                "VALUES (%s, '\"charge\"'::jsonb, 1, now(), 'admin:zz-a', %s)", (KEY, t438.REASON))
    assert _free(cur, tid)["crm"] == (True, "launch")


def test_the_list_price_is_served_in_both_modes(cur):
    tid = _tenant(cur, "Zz Larkspur Bay")
    sql = f"SELECT price_usd_monthly, seats_min, plan_key FROM {BILLING} WHERE tenant_id = %s AND product = 'crm'"
    before = t438._as(cur, "booking", sql, tid)
    t438._approve(cur, KEY, "charge")
    assert t438._as(cur, "booking", sql, tid) == before
    cur.execute("SELECT price_usd_monthly FROM shared.plan WHERE plan_key = 'crm.core'")
    assert before[0]["price_usd_monthly"] == cur.fetchone()[0]


def test_the_ai_budget_view_does_not_depend_on_the_mode(cur):
    tid, _slug = t379._tenant(cur, "Zz Cedar Isles")
    sql = (f"SELECT budget_source, monthly_usd, alert_pct, approval_pct, hard_stop FROM {t438.BUDGET} "
           f"WHERE tenant_id = %s")
    free = t438._as(cur, "tripplanner", sql, tid)
    assert len(free) == 1
    t438._approve(cur, KEY, "charge")
    assert t438._as(cur, "tripplanner", sql, tid) == free
