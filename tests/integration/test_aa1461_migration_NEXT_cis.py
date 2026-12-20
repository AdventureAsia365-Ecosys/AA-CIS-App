"""AA-1461 (S317) — migration NEXT_cis: gold_aa_internal.tour_place_read (the places of each live tour that resolved to
a destination, stored by CIS) and catalog.v_tour_place_browse_v1 over it, TripPlanner country browse's read
(contract catalog.tour_place_browse.v1).

conftest skips NEXT_cis (catalog recipe over 432's catalog.v_tour_place). Each test runs in ONE transaction on the
RDS-like state of test_aa860_migration_245 (module fixture), built the way test_aa1107_migration_432 builds it: 253 /
256 / 257 / 258 / 273 / 289 and 432 are applied as cis_owner (DB Migrate's live-owner switch), its tours are seeded
(spelling variants, a pipeline link, a card, a legacy name match, a line place, a place without coordinates, a tour
that is not live, a live tour without placed atoms), NEXT_cis is applied twice, the checks run, and the transaction is
rolled back.

Checks: the view answers exactly the rows TripPlanner's COUNTRY_PLACES_SQL reads from catalog.v_tour_place today
(every column, row for row); a tour that leaves the catalogue leaves the view at once; registered once, re-runnable
(the fill replaces); catalog_owner's with security_barrier and the exact columns; SELECT to tripplanner only, the
table readable only through the view, cis_app keeps the table from v_tour_place and catalog_owner writes nothing.
Invented names only.
"""
import os
import sys

import psycopg2.errors
import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.insert(0, os.path.dirname(__file__))
import test_aa1107_migration_432 as t432  # noqa: E402  (seed and apply helpers)
import test_aa860_migration_245 as t245  # noqa: E402
from test_aa1107_migration_432 import geo_255_431  # noqa: E402,F401  (module autouse fixture: 255 + 431)
from test_aa860_migration_245 import rds_like_245  # noqa: E402,F401  (module fixture: Dev after 244 + 245)

MIGRATION = "NEXT_cis_aa1461_tour_place_read_model.sql"
VIEW = "catalog.v_tour_place_browse_v1"
TABLE = "gold_aa_internal.tour_place_read"
COLS = ("destination_id::text AS destination_id, destination_name, lat, lng, tour_id::text AS tour_id, "
        "activity_types, located_by, precision, day_number")
# AA-TripPlanner-Web backend/browse/catalog.py COUNTRY_PLACES_SQL (psycopg2 placeholder), and the same read on the view
OLD_READ = (f"SELECT {COLS} FROM catalog.v_tour_place p "
            "WHERE p.tour_id = ANY(%s::uuid[]) AND p.destination_id IS NOT NULL")
NEW_READ = f"SELECT {COLS} FROM {VIEW} p WHERE p.tour_id = ANY(%s::uuid[])"


@pytest.fixture
def cur(rds_like_245):  # noqa: F811
    conn = t245._connect()
    conn.autocommit = False
    c = conn.cursor(cursor_factory=t432._Cur)
    try:
        c.execute("ALTER TABLE gold_aa_internal.published_tours DROP COLUMN IF EXISTS updated_at")   # Dev before 273
        c.execute("SELECT 1 FROM pg_attribute WHERE attrelid = 'geo.tour_place'::regclass AND attname = 'embedding'")
        if not c.fetchone():
            c.execute("ALTER TABLE geo.tour_place ADD COLUMN IF NOT EXISTS embedding float8[]")
        for name in t432.BEFORE + (t432.INDEX, t432.MIGRATION):
            t432._apply(c, name)
        c.seeded = t432._seed(c)
        t432._apply(c, MIGRATION)
        t432._apply(c, MIGRATION)                                     # idempotent re-run: the fill replaces
        yield c
    finally:
        conn.rollback()
        conn.close()


def _as(c, role, sql, *args):
    c.execute(f"SET LOCAL ROLE {role}")
    c.execute("SELECT set_config('app.tenant_id', '', true)")
    c.execute(sql, args)
    out = c.fetchall()
    c.execute("RESET ROLE")
    return out


def _denied(c, role, sql):
    c.execute("SAVEPOINT d")
    try:
        c.execute(f"SET LOCAL ROLE {role}")
        with pytest.raises(psycopg2.errors.InsufficientPrivilege):
            c.execute(sql)
    finally:
        c.execute("ROLLBACK TO SAVEPOINT d")
        c.execute("RESET ROLE")


def _sorted(rows):
    return sorted(rows, key=lambda r: tuple("" if v is None else str(v) for v in r))


def test_view_answers_the_rows_country_browse_reads_today(cur):
    s = cur.seeded
    old = _as(cur, "tripplanner", OLD_READ, s["tours"])
    new = _as(cur, "tripplanner", NEW_READ, s["tours"])
    assert new and _sorted(new) == _sorted(old)
    tours = {r[4] for r in new}
    assert s["a"] in tours and s["b"] in tours
    assert s["retired"] not in tours and s["bare"] not in tours        # not live / no placed atom
    by_dest = {r[0] for r in new}
    assert {str(s["sorel"]), str(s["velmora"]), str(s["merrowin"])} <= by_dest
    # every row of every live tour, not only the listed ones
    whole_old = _as(cur, "tripplanner", f"SELECT {COLS} FROM catalog.v_tour_place p WHERE p.destination_id IS NOT NULL")
    whole_new = _as(cur, "tripplanner", f"SELECT {COLS} FROM {VIEW} p")
    assert _sorted(whole_new) == _sorted(whole_old)


def test_rows_keep_the_view_order_per_tour(cur):
    s = cur.seeded
    cur.execute(f"SELECT ord, day_number FROM {TABLE} WHERE tour_id = %s ORDER BY ord", (s["a"],))
    rows = cur.fetchall()
    assert [r[0] for r in rows] == list(range(1, len(rows) + 1))
    days = [r[1] for r in rows]
    assert days == sorted(days, key=lambda d: (d is None, d or 0))


def test_a_tour_that_leaves_the_catalogue_leaves_the_view_at_once(cur):
    s = cur.seeded
    cur.execute("UPDATE gold_aa_internal.published_tours SET master_status = 'trashed' WHERE tour_id = %s", (s["b"],))
    assert not _as(cur, "tripplanner", NEW_READ, [s["b"]])
    cur.execute(f"SELECT count(*) FROM {TABLE} WHERE tour_id = %s", (s["b"],))
    assert cur.fetchone()[0] > 0                                       # stored until the next refresh removes them


def test_registered_once_and_shape(cur):
    cur.execute("SELECT count(*) FROM shared.schema_versions WHERE version = 'NEXT_cis'")
    assert cur.fetchone()[0] == 1
    assert t432._cols(cur, VIEW) == [
        ("tour_id", "uuid"), ("day_number", "smallint"), ("destination_id", "uuid"), ("destination_name", "text"),
        ("lat", "double precision"), ("lng", "double precision"), ("activity_types", "text[]"),
        ("located_by", "text"), ("precision", "text")]
    cur.execute("SELECT pg_get_userbyid(relowner), reloptions FROM pg_class WHERE oid = %s::regclass", (VIEW,))
    owner, opts = cur.fetchone()
    assert owner == "catalog_owner" and "security_barrier=true" in opts
    cur.execute("SELECT pg_get_userbyid(relowner) FROM pg_class WHERE oid = %s::regclass", (TABLE,))
    assert cur.fetchone()[0] == "cis_owner"
    cur.execute("SELECT has_schema_privilege('catalog_owner', 'catalog', 'CREATE') AS ok")
    assert cur.fetchone()[0] is False


def test_grants_tripplanner_only_and_the_runtime_keeps_the_table(cur):
    for role in ("booking", "aa_app_user", "cis_app"):
        _denied(cur, role, f"SELECT 1 FROM {VIEW} LIMIT 1")
    for role in ("tripplanner", "booking", "aa_app_user"):
        _denied(cur, role, f"SELECT 1 FROM {TABLE} LIMIT 1")
    _denied(cur, "catalog_owner", f"DELETE FROM {TABLE}")
    s = cur.seeded
    # cis_app: reads the source view, rewrites one tour (the refresh job's statements)
    before = _as(cur, "cis_app", f"SELECT count(*) AS ok FROM {TABLE} WHERE tour_id = %s", s["a"])[0][0]
    cur.execute("SET LOCAL ROLE cis_app")
    cur.execute(f"DELETE FROM {TABLE} WHERE tour_id = %s", (s["a"],))
    cur.execute(f"""INSERT INTO {TABLE} (tour_id, ord, day_number, destination_id, destination_name, lat, lng,
                                         activity_types, located_by, precision)
                    SELECT p.tour_id, row_number() OVER (ORDER BY p.day_number NULLS LAST, p.position)::int,
                           p.day_number, p.destination_id, p.destination_name, p.lat, p.lng,
                           COALESCE(p.activity_types, ARRAY[]::text[]), p.located_by, p.precision
                      FROM catalog.v_tour_place p WHERE p.tour_id = %s AND p.destination_id IS NOT NULL""", (s["a"],))
    cur.execute("RESET ROLE")
    after = _as(cur, "cis_app", f"SELECT count(*) AS ok FROM {TABLE} WHERE tour_id = %s", s["a"])[0][0]
    assert after == before > 0
