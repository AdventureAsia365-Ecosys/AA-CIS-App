"""AA-1438 (S317) — migration NEXT_cis: catalog.v_tour_supplier_v1, AA-Booking's read of the AA supplier CIS links to
each live tour (contract catalog.tour_supplier.v1), for the operating-DMC suggestion.

conftest skips NEXT_cis (catalog recipe over 253's _live_tour). Each test runs in ONE transaction on the RDS-like state
of test_aa860_migration_245 (module fixture), the way test_aa1029_migration_365 builds it: 273's replayed column is
dropped first, 253 / 256 / 257 / 258 / 273 / 289 and NEXT_cis are applied as cis_owner (DB Migrate's live-owner
switch), the checks run, and the transaction is rolled back.

Checks: registered once, re-runnable; catalog_owner's with security_barrier, SELECT to booking only, catalog_owner
reads only three columns of raw_tour_revision and loses CREATE again; the exact columns; one row per live tour
(linked or not), never a tour that is not live, the live row's supplier (not an older source version's); updated_at
follows the last supplier revision. Invented tour names only.
"""
import os
import sys
import uuid

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.insert(0, os.path.dirname(__file__))
import test_aa712_migration_228 as t228  # noqa: E402  (seed helpers only)
import test_aa860_migration_245 as t245  # noqa: E402
import test_aa990_migration_289 as t289  # noqa: E402  (helpers: _apply, _cols, migration_255)
from test_aa860_migration_245 import rds_like_245  # noqa: E402,F401  (module fixture: Dev after 244 + 245)
from test_aa990_migration_289 import migration_255  # noqa: E402,F401  (module autouse fixture)

BEFORE = t289.BEFORE + (t289.MIGRATION,)
MIGRATION = "NEXT_cis_aa1438_catalog_tour_supplier_view.sql"
VIEW = "catalog.v_tour_supplier_v1"
# The read the contract describes for AA-Booking (key, supplier, change marker).
BK_SUPPLIER_SQL = (f"SELECT source_id, supplier_id::text AS supplier_id, updated_at FROM {VIEW} "
                   "WHERE source_system = 'cis'")
SUPPLIER_A = "5b1f0c3e-0000-4000-8000-00000000a001"
SUPPLIER_B = "5b1f0c3e-0000-4000-8000-00000000b002"


@pytest.fixture
def cur(rds_like_245):  # noqa: F811
    conn = t245._connect()
    conn.autocommit = False
    c = conn.cursor()
    try:
        c.execute("ALTER TABLE gold_aa_internal.published_tours DROP COLUMN IF EXISTS updated_at")   # Dev before 273
        c.execute("SELECT 1 FROM pg_attribute WHERE attrelid = 'geo.tour_place'::regclass AND attname = 'embedding'")
        if not c.fetchone():
            c.execute("ALTER TABLE geo.tour_place ADD COLUMN IF NOT EXISTS embedding float8[]")
        for name in BEFORE:
            t289._apply(c, name)
        t289._apply(c, MIGRATION)
        t289._apply(c, MIGRATION)                                     # idempotent re-run
        yield c
    finally:
        conn.rollback()
        conn.close()


def _as(c, role, sql, *args):
    c.execute(f"SET LOCAL ROLE {role}")
    c.execute(sql, args)
    out = c.fetchall()
    c.execute("RESET ROLE")
    return out


def _revision(c, tour_id, fields, created_at):
    c.execute("""INSERT INTO silver_aa_internal.raw_tour_revision (tour_id, revision_num, source, fields, before, after,
                                                                    actor, created_at)
                 SELECT %s::uuid, COALESCE(max(revision_num), 0) + 1, 'staff_edit', %s::text[], '{}'::jsonb,
                        '{}'::jsonb, 'invented-staff', %s::timestamptz
                   FROM silver_aa_internal.raw_tour_revision WHERE tour_id = %s::uuid""",
              (tour_id, fields, created_at, tour_id))


def test_registered_once(cur):
    cur.execute("SELECT count(*) AS n FROM shared.schema_versions WHERE version = 'NEXT_cis'")
    assert cur.fetchone()[0] == 1


def test_columns_owner_barrier_and_consumers(cur):
    assert t289._cols(cur, VIEW) == [("source_system", "text"), ("source_id", "text"), ("supplier_id", "uuid"),
                                     ("updated_at", "timestamp with time zone")]
    cur.execute("SELECT pg_get_userbyid(relowner), reloptions FROM pg_class WHERE oid = %s::regclass", (VIEW,))
    owner, opts = cur.fetchone()
    assert owner == "catalog_owner" and "security_barrier=true" in (opts or [])
    cur.execute("SELECT has_table_privilege('booking', %s, 'SELECT') AS ok", (VIEW,))
    assert cur.fetchone()[0] is True
    for role in ("tripplanner", "aa_app_user", "cis_app", "crm_app"):
        cur.execute("SELECT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = %s) AS ok", (role,))
        if not cur.fetchone()[0]:
            continue
        cur.execute("SELECT has_table_privilege(%s, %s, 'SELECT') AS ok", (role, VIEW))
        assert cur.fetchone()[0] is False, role
    cur.execute("SELECT has_schema_privilege('catalog_owner', 'catalog', 'CREATE') AS ok")
    assert cur.fetchone()[0] is False


def test_catalog_owner_reads_three_revision_columns_only(cur):
    cur.execute("""SELECT a.attname AS col FROM pg_attribute a
                    WHERE a.attrelid = 'silver_aa_internal.raw_tour_revision'::regclass AND a.attnum > 0
                      AND NOT a.attisdropped
                      AND has_column_privilege('catalog_owner', 'silver_aa_internal.raw_tour_revision', a.attname,
                                               'SELECT')
                    ORDER BY a.attname""")
    assert [r[0] for r in cur.fetchall()] == ["created_at", "fields", "tour_id"]
    cur.execute("""SELECT has_table_privilege('catalog_owner', 'silver_aa_internal.raw_tour_revision',
                                              'INSERT, UPDATE, DELETE') AS ok""")
    assert cur.fetchone()[0] is False


def test_one_row_per_live_tour_with_its_live_supplier(cur):
    tag = uuid.uuid4().hex[:8]
    linked, group = t228._tour(cur, name=f"Invented Ridge Trek {tag}", country="Laos")
    unlinked, _ = t228._tour(cur, name=f"Invented Lake Loop {tag}", country="Laos")
    inactive, _ = t228._tour(cur, name=f"Invented Cave Day {tag}", country="Laos", master_status="inactive")
    cur.execute("UPDATE silver_aa_internal.raw_tours SET supplier_id = %s WHERE tour_id = %s", (SUPPLIER_A, linked))
    cur.execute("UPDATE silver_aa_internal.raw_tours SET supplier_id = %s WHERE tour_id = %s", (SUPPLIER_B, inactive))
    # An older, superseded source version of the same key with another supplier: never served.
    cur.execute("""INSERT INTO silver_aa_internal.raw_tours (tour_id, tenant_id, batch_id, src_name, country,
                                                              source_group_id, source_status, source_version,
                                                              supplier_id)
                   VALUES (%s, %s, %s, %s, 'Laos', %s, 'superseded', 0, %s)""",
                (str(uuid.uuid4()), t228.MASTER_TENANT, t228.BATCH_ID, f"Invented Ridge Trek old {tag}", group,
                 SUPPLIER_B))
    keys = {r[1]: r[0] for r in _as(cur, "tripplanner", "SELECT source_id, tour_id::text FROM catalog.v_tour")}
    rows = {}
    for source_id, supplier_id, _ in _as(cur, "booking", BK_SUPPLIER_SQL):
        assert source_id not in rows, "one row per catalog key"
        rows[source_id] = supplier_id
    assert rows[keys[linked]] == SUPPLIER_A
    assert keys[unlinked] in rows and rows[keys[unlinked]] is None
    assert inactive not in keys and SUPPLIER_B not in rows.values()
    assert set(rows) == set(keys.values())                              # the same live set as catalog.v_tour


def test_updated_at_follows_the_last_supplier_revision(cur):
    tag = uuid.uuid4().hex[:8]
    tour, _ = t228._tour(cur, name=f"Invented Valley Walk {tag}", country="Laos")
    cur.execute("UPDATE silver_aa_internal.raw_tours SET supplier_id = %s, ingest_at = '2026-01-05T00:00:00Z' "
                "WHERE tour_id = %s", (SUPPLIER_A, tour))
    key = {r[1]: r[0] for r in _as(cur, "tripplanner", "SELECT source_id, tour_id::text FROM catalog.v_tour")}[tour]

    def updated():
        return {r[0]: r[2] for r in _as(cur, "booking", BK_SUPPLIER_SQL)}[key].isoformat()

    assert updated().startswith("2026-01-05")                              # no revision: the ingest time
    _revision(cur, tour, ["src_name"], "2026-03-01T00:00:00Z")            # another field: ignored
    assert updated().startswith("2026-01-05")
    _revision(cur, tour, ["supplier_id"], "2026-02-10T00:00:00Z")
    _revision(cur, tour, ["country", "supplier_id"], "2026-04-20T00:00:00Z")
    assert updated().startswith("2026-04-20")
