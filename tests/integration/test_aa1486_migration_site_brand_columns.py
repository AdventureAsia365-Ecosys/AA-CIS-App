"""AA-1486 — migration NEXT_cis: the agency's logo and introduction on shared.tenant_tripplanner_site, and
catalog.v_tenant_tripplanner_v1 appends intro_text, logo_path, logo_width, logo_height (contract
tenant.entitlements.v1 1.16).

The file is skipped by the replay (it alters 379's table and needs 565). This module builds on
test_aa1443_migration_tp_synthetic_marker's chain (357 ... 474, 560, 401, 565 as db_migrator), then applies the file
twice (idempotent) the same way.

  * the view's exact columns (565's first, then the four), owner catalog_owner, security_barrier, tripplanner only;
  * catalog_owner reads exactly the served columns of the table and writes none; tripplanner, booking, crm_app and
    aa_app_user hold nothing on it; cis_app writes the new columns;
  * as tripplanner: every value NULL for a tenant without a brand and for one without a site row; a logo gives the
    path with its version; no hash gives no logo even when the key and sizes are kept;
  * every CHECK refuses a bad value, and the bounds themselves are accepted;
  * the precondition refuses a database without 565.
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
import test_aa1443_migration_tp_synthetic_marker as t565  # noqa: E402
from test_aa860_migration_245 import rds_like_245  # noqa: E402,F401  (module fixture: Dev after 244 + 245)
from test_aa860_migration_246 import db_migrator_login  # noqa: E402,F401  (module fixture: db_migrator, 246)
from test_aa1160_migration_474 import _as, applied_474, cur  # noqa: E402,F401  (fixtures: 357 ... 474, a cursor)
from test_aa1443_migration_tp_synthetic_marker import applied as applied_565  # noqa: E402,F401  (560, 401, 565)

MFILE = os.path.join(os.path.dirname(__file__), "..", "..", "api", "migrations",
                     "NEXT_cis_aa1486_site_brand_columns.sql")
VERSION = "NEXT_cis"
TP = t565.TP
SITE = t379.SITE
COLUMNS = t565.COLUMNS + ", intro_text text, logo_path text, logo_width integer, logo_height integer"
BRAND_SQL = f"SELECT intro_text, logo_path, logo_width, logo_height FROM {TP} WHERE tenant_id = %s::uuid"
NO_BRAND = {"intro_text": None, "logo_path": None, "logo_width": None, "logo_height": None}
OBJECT = "5f0c1d2e-3a4b-4c5d-8e6f-708192a3b4c5"
KEY = f"photos/agency-logos/{OBJECT}-logo.webp"
SHA = "0123456789abcdef" * 4
LOGO = {"logo_key": KEY, "logo_sha256": SHA, "logo_width": 480, "logo_height": 160}


@pytest.fixture(scope="module", autouse=True)
def applied(applied_565):  # noqa: F811
    admin = t245._connect()
    admin.autocommit = True
    a = admin.cursor()

    def undo():
        # The view, the table and its column grants go with 379's undo (DROP VIEW, DROP TABLE).
        a.execute("DELETE FROM shared.schema_versions WHERE version = %s", (VERSION,))

    try:
        undo()
        for path in (MFILE, MFILE):
            t323._apply(path)
        yield
    finally:
        undo()
        admin.close()


def _site(cur, name, **values):  # noqa: F811
    tid, _ = t379._tenant(cur, name)
    cur.execute(f"INSERT INTO {SITE} (tenant_id, updated_by) VALUES (%s, 'test:brand')", (tid,))
    if values:
        _set(cur, tid, **values)
    return tid


def _set(cur, tid, **values):  # noqa: F811
    cur.execute(f"UPDATE {SITE} SET {', '.join(f'{c} = %s' for c in values)} WHERE tenant_id = %s",
                (*values.values(), tid))
    assert cur.rowcount == 1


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


def test_table_grants(cur):  # noqa: F811
    cur.execute("SELECT string_agg(a.attname, ',' ORDER BY a.attname) AS cols FROM pg_attribute a "
                "WHERE a.attrelid = %s::regclass AND a.attnum > 0 AND NOT a.attisdropped "
                "AND has_column_privilege('catalog_owner', a.attrelid, a.attnum, 'SELECT')", (SITE,))
    assert cur.fetchone()[0] == ("intro_text,lead_channel,lead_email,lead_webhook_url,locale,logo_height,logo_key,"
                                 "logo_sha256,logo_width,tenant_id,theme")
    cur.execute("SELECT has_any_column_privilege('catalog_owner', %s, 'INSERT, UPDATE') AS ok", (SITE,))
    assert cur.fetchone()[0] is False
    cur.execute("SELECT rolname FROM pg_roles WHERE rolname = ANY(%s)",
                (["booking", "tripplanner", "aa_app_user", "crm_app"],))
    for (role,) in cur.fetchall():
        cur.execute("SELECT has_any_column_privilege(%s, %s, 'SELECT, INSERT, UPDATE') AS ok", (role, SITE))
        assert cur.fetchone()[0] is False, role
    for column in ("intro_text", *LOGO):
        cur.execute("SELECT has_column_privilege('cis_app', %s, %s, 'SELECT') "
                    "AND has_column_privilege('cis_app', %s, %s, 'UPDATE') AS ok", (SITE, column, SITE, column))
        assert cur.fetchone()[0] is True, column


def test_tripplanner_reads_the_brand(cur):  # noqa: F811
    bare, _ = t379._tenant(cur, "Zz Pennywhistle Tours synthetic")            # no site row at all
    plain = _site(cur, "Zz Cloudberry Journeys synthetic")
    both = _site(cur, "Zz Hazelmoor Travel synthetic", intro_text="Small groups, slow roads.", **LOGO)
    assert _as(cur, "tripplanner", BRAND_SQL, bare) == [NO_BRAND]
    assert _as(cur, "tripplanner", BRAND_SQL, plain) == [NO_BRAND]
    assert _as(cur, "tripplanner", BRAND_SQL, both) == [{
        "intro_text": "Small groups, slow roads.", "logo_path": f"agency-logos/{OBJECT}-logo.webp?v=0123456789ab",
        "logo_width": 480, "logo_height": 160}]


def test_no_hash_means_no_logo(cur):  # noqa: F811
    # A removed logo keeps its key (and may keep its sizes): the view shows none of it, and the intro stays.
    tid = _site(cur, "Zz Marrowfield Voyages synthetic", intro_text="We plan by train.", **LOGO)
    _set(cur, tid, logo_sha256=None)
    assert _as(cur, "tripplanner", BRAND_SQL, tid) == [{**NO_BRAND, "intro_text": "We plan by train."}]


@pytest.mark.parametrize("column,bad", [
    ("intro_text", ""), ("intro_text", "a" * 601), ("intro_text", "two\nlines"), ("intro_text", "a\ttab"),
    ("logo_key", f"agency-logos/{OBJECT}-logo.webp"), ("logo_key", f"photos/agency-logos/{OBJECT}-logo.svg"),
    ("logo_key", f"photos/agency-logos/{OBJECT}-logoxwebp"), ("logo_key", "photos/agency-logos/../x-logo.webp"),
    ("logo_key", f"{KEY}\n"), ("logo_key", f"{KEY}?v=1"),
    ("logo_sha256", SHA[:-1]), ("logo_sha256", SHA.upper()), ("logo_sha256", f"{SHA}\n"),
    ("logo_width", 0), ("logo_width", 961), ("logo_height", 0), ("logo_height", 961),
], ids=lambda v: v if v in ("intro_text", *LOGO) else "bad")
def test_each_check_refuses_a_bad_value(cur, column, bad):  # noqa: F811
    tid = _site(cur, "Zz Oxbow Lantern synthetic", **LOGO)
    with pytest.raises(psycopg2.errors.CheckViolation) as err:
        _set(cur, tid, **{column: bad})
    assert err.value.diag.constraint_name == f"tenant_tripplanner_site_{column}_chk"


@pytest.mark.parametrize("missing", ["logo_key", "logo_width", "logo_height"])
def test_a_shown_logo_needs_its_key_and_sizes(cur, missing):  # noqa: F811
    tid = _site(cur, "Zz Tidewater Compass synthetic", **LOGO)
    with pytest.raises(psycopg2.errors.CheckViolation) as err:
        _set(cur, tid, **{missing: None})
    assert err.value.diag.constraint_name == "tenant_tripplanner_site_logo_complete_chk"


def test_the_bounds_are_accepted(cur):  # noqa: F811
    tid = _site(cur, "Zz Fernmarket Routes synthetic")
    _set(cur, tid, **{**LOGO, "intro_text": "é" * 600, "logo_width": 960, "logo_height": 1})
    _set(cur, tid, intro_text="x", logo_width=1, logo_height=960)
    _set(cur, tid, **dict.fromkeys(("intro_text", *LOGO)))


def test_refused_without_565():
    admin = t245._connect()
    admin.autocommit = True
    a = admin.cursor()
    try:
        a.execute("DELETE FROM shared.schema_versions WHERE version IN (%s, '565')", (VERSION,))
        with pytest.raises(psycopg2.Error, match="apply 565 first"):
            t323._apply(MFILE)
    finally:
        a.execute("INSERT INTO shared.schema_versions (version, applied_at, description) VALUES "
                  "('565', now(), 'test: restored'), (%s, now(), 'test: restored') ON CONFLICT (version) DO NOTHING",
                  (VERSION,))
        admin.close()
