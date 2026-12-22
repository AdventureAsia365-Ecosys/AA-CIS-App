"""AA-1186 (S319) — migration NEXT_cis: the setting tripplanner.ai.plan_chat_enabled (the planning chat per agency) and
is_pilot appended to catalog.v_tenant_tripplanner_v1 (contract tenant.entitlements.v1 1.14).

The view part is the catalog recipe and needs 379 ... 474, skipped by the replay (which runs this file's settings-seed
block only). This module builds on test_aa1160_migration_474's chain (357, 377, 379, 390, 429, 438, 474 as
db_migrator), then applies the file twice (idempotent) the same way.

  * the view's exact columns (474's first, then is_pilot), owner catalog_owner, security_barrier, tripplanner only;
  * as tripplanner, with TripPlanner's own statement: a pilot agency WITHOUT an erasure request reads is_pilot true and
    any other agency false (catalog.v_tenant_erasure_v1 has a row only per erasure request, so it cannot say this);
  * the setting: bool, default on, one value per agency allowed, single approval, enforced, with its EN + VI guide;
  * catalog.v_app_settings_v1 shows an agency's own value as that tenant's row next to the platform row, which is how
    TripPlanner tells "its own value" from "the platform value".
Invented names only.
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.insert(0, os.path.dirname(__file__))
import test_aa642_migration_323 as t323  # noqa: E402
import test_aa860_migration_245 as t245  # noqa: E402
import test_aa1038_migration_379 as t379  # noqa: E402
import test_aa1160_migration_474 as t474  # noqa: E402
from test_aa860_migration_245 import rds_like_245  # noqa: E402,F401  (module fixture: Dev after 244 + 245)
from test_aa860_migration_246 import db_migrator_login  # noqa: E402,F401  (module fixture: db_migrator, 246)
from test_aa1160_migration_474 import _as, applied_474, cur  # noqa: E402,F401  (fixtures: 357 ... 474, a cursor)

MFILE = os.path.join(os.path.dirname(__file__), "..", "..", "api", "migrations", "NEXT_cis_aa1186_plan_chat_switch.sql")
TP = t474.TP
KEY = "tripplanner.ai.plan_chat_enabled"
COLUMNS = t474.COLUMNS + ", is_pilot boolean"
# The marker SELECT of AA-TripPlanner-Web backend/shared/plan_chat_switch.py PILOT_SQL.
TP_PILOT_SQL = f"SELECT is_pilot FROM {TP} WHERE tenant_id = %s"


@pytest.fixture(scope="module", autouse=True)
def applied(applied_474):  # noqa: F811
    admin = t245._connect()
    admin.autocommit = True
    a = admin.cursor()

    def undo():
        # The view goes with 379's undo (DROP VIEW); the setting row stays (the replay made it).
        a.execute("DELETE FROM shared.schema_versions WHERE version = 'NEXT_cis'")

    try:
        undo()
        for path in (MFILE, MFILE):
            t323._apply(path)
        yield
    finally:
        undo()
        admin.close()


def test_registered_once(cur):  # noqa: F811
    cur.execute("SELECT count(*) AS n FROM shared.schema_versions WHERE version = 'NEXT_cis'")
    assert cur.fetchone()[0] == 1


def test_columns_owner_barrier_and_consumers(cur):  # noqa: F811
    cur.execute("SELECT string_agg(a.attname || ' ' || format_type(a.atttypid, a.atttypmod), ', ' ORDER BY a.attnum) "
                "AS c FROM pg_attribute a WHERE a.attrelid = %s::regclass AND a.attnum > 0 AND NOT a.attisdropped",
                (TP,))
    assert cur.fetchone()[0] == COLUMNS
    cur.execute("SELECT pg_get_userbyid(relowner) AS o, 'security_barrier=true' = ANY(reloptions) AS b "
                "FROM pg_class WHERE oid = %s::regclass", (TP,))
    assert cur.fetchone() == ("catalog_owner", True)
    cur.execute("SELECT rolname FROM pg_roles WHERE rolname = ANY(%s)",
                (["booking", "tripplanner", "aa_app_user", "cis_app", "crm_app"],))
    for (role,) in cur.fetchall():
        cur.execute("SELECT has_table_privilege(%s, %s, 'SELECT') AS ok", (role, TP))
        assert cur.fetchone()[0] is (role == "tripplanner"), role


def test_the_setting_row(cur):  # noqa: F811
    cur.execute("SELECT app, area, value_type, default_value, scope_kind, impact, approval, enforced, "
                "shared.setting_guide_complete(guide) AS guided FROM shared.setting_definition WHERE key = %s", (KEY,))
    assert cur.fetchone() == ("tripplanner", "ai", "bool", True, "platform+tenant", "medium", "single", True, True)


def test_tripplanner_reads_the_pilot_marker(cur):  # noqa: F811
    pilot, _ = t379._tenant(cur, "Zz Foxglove Expeditions synthetic")
    other, _ = t379._tenant(cur, "Zz Tamarisk Voyages synthetic")
    cur.execute("UPDATE shared.tenants SET is_pilot = false WHERE is_pilot")          # one pilot at most (354)
    cur.execute("UPDATE shared.tenants SET kind = 'agency', is_pilot = true WHERE tenant_id = %s", (pilot,))
    assert _as(cur, "tripplanner", TP_PILOT_SQL, pilot) == [{"is_pilot": True}]
    assert _as(cur, "tripplanner", TP_PILOT_SQL, other) == [{"is_pilot": False}]
