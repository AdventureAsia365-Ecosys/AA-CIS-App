"""AA-1443 (S321, go-live gate GL-28) — migration NEXT_cis: catalog.v_tenant_tripplanner_v1 appends is_synthetic
(contract tenant.entitlements.v1 1.15), so TripPlanner's erasure jobs can tell a synthetic tenant on Dev.

The view part is the catalog recipe and needs 379 ... 560 and 401 (catalog_owner's SELECT on is_canary), all skipped
by the replay. This module builds on test_aa1186_migration_plan_chat_switch's chain (357 ... 474 and 560 as
db_migrator), applies 401, then this file twice (idempotent) the same way.

  * the view's exact columns (560's first, then is_synthetic), owner catalog_owner, security_barrier, tripplanner only;
  * as tripplanner, with TripPlanner's own marker statement (AA-TripPlanner-Web backend/jobs/tenant_target.py
    markers()): a canary tenant that is not the pilot reads is_synthetic true WITHOUT an erasure request; a tenant
    with is_canary NULL or false, and the pilot even when canary, read false (the rule of 401);
  * the precondition refuses a database without 401.
Invented names only.
"""
import os
import sys

import psycopg2
import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.insert(0, os.path.dirname(__file__))
import test_aa642_migration_323 as t323  # noqa: E402
import test_aa860_migration_245 as t245  # noqa: E402
import test_aa1038_migration_379 as t379  # noqa: E402
import test_aa1087_migration_401 as t401  # noqa: E402
import test_aa1186_migration_plan_chat_switch as t560  # noqa: E402
from test_aa860_migration_245 import rds_like_245  # noqa: E402,F401  (module fixture: Dev after 244 + 245)
from test_aa860_migration_246 import db_migrator_login  # noqa: E402,F401  (module fixture: db_migrator, 246)
from test_aa1160_migration_474 import _as, applied_474, cur  # noqa: E402,F401  (fixtures: 357 ... 474, a cursor)

MFILE = os.path.join(os.path.dirname(__file__), "..", "..", "api", "migrations",
                     "NEXT_cis_aa1443_tp_synthetic_marker.sql")
VERSION = "NEXT_cis"
TP = t560.TP
COLUMNS = t560.COLUMNS + ", is_synthetic boolean"
# The marker SELECT of AA-TripPlanner-Web backend/jobs/tenant_target.py markers() on this view.
TP_MARKER_SQL = (f"SELECT bool_or(is_pilot) AS is_pilot, bool_and(is_synthetic) AS is_synthetic "
                 f"FROM {TP} WHERE tenant_id = %s::uuid")


@pytest.fixture(scope="module", autouse=True)
def applied(applied_474):  # noqa: F811
    admin = t245._connect()
    admin.autocommit = True
    a = admin.cursor()

    def undo():
        # The view goes with 379's undo (DROP VIEW); 401's view is 357's, dropped by its undo in the chain.
        a.execute("DELETE FROM shared.schema_versions WHERE version IN (%s, '560')", (VERSION,))
        t401.undo_401(a)

    try:
        undo()
        for path in (t560.MFILE, t401.M401):
            t323._apply(path)
        for path in (MFILE, MFILE):
            t323._apply(path)
        yield
    finally:
        undo()
        admin.close()


def test_registered_once(cur):  # noqa: F811
    cur.execute("SELECT count(*) AS n FROM shared.schema_versions WHERE version = %s", (VERSION,))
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


def test_tripplanner_reads_the_synthetic_marker(cur):  # noqa: F811
    synth, _ = t379._tenant(cur, "Zz Bramblewick Tours synthetic")
    plain, _ = t379._tenant(cur, "Zz Larkspur Journeys synthetic")
    unset, _ = t379._tenant(cur, "Zz Moorfield Trails synthetic")
    pilot, _ = t379._tenant(cur, "Zz Thistledown Travel synthetic")
    cur.execute("UPDATE shared.tenants SET is_pilot = false WHERE is_pilot")          # one pilot at most (354)
    cur.execute("UPDATE shared.tenants SET is_canary = true WHERE tenant_id = ANY(%s::uuid[])", ([synth, pilot],))
    cur.execute("UPDATE shared.tenants SET is_canary = false WHERE tenant_id = %s", (plain,))
    cur.execute("UPDATE shared.tenants SET is_canary = NULL WHERE tenant_id = %s", (unset,))
    cur.execute("UPDATE shared.tenants SET is_pilot = true WHERE tenant_id = %s", (pilot,))
    assert _as(cur, "tripplanner", TP_MARKER_SQL, synth) == [{"is_pilot": False, "is_synthetic": True}]
    assert _as(cur, "tripplanner", TP_MARKER_SQL, plain) == [{"is_pilot": False, "is_synthetic": False}]
    assert _as(cur, "tripplanner", TP_MARKER_SQL, unset) == [{"is_pilot": False, "is_synthetic": False}]
    assert _as(cur, "tripplanner", TP_MARKER_SQL, pilot) == [{"is_pilot": True, "is_synthetic": False}]


def test_refused_without_401():
    admin = t245._connect()
    admin.autocommit = True
    a = admin.cursor()
    try:
        a.execute("DELETE FROM shared.schema_versions WHERE version = %s", (VERSION,))
        a.execute("DELETE FROM shared.schema_versions WHERE version = '401'")
        with pytest.raises(psycopg2.Error, match="apply 401 and 560 first"):
            t323._apply(MFILE)
    finally:
        a.execute("INSERT INTO shared.schema_versions (version, applied_at, description) VALUES "
                  "('401', now(), 'test: restored'), (%s, now(), 'test: restored') ON CONFLICT (version) DO NOTHING",
                  (VERSION,))
        admin.close()
