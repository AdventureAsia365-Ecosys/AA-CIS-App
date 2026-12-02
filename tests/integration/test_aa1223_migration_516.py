"""AA-1223 (S300 audits N11 / P0-13) — migration 516: synthetic test tours leave catalog._live_tour (so every catalog tour
view), and the TripPlanner planner's trip-length range becomes two settings.

conftest replays only 516's settings-seed block (tests/integration/_replay_parts.py). Each test here runs in ONE
transaction on the RDS-like state of test_aa860_migration_245 (module fixture), the way test_aa1040_migration_359 builds
it: 273's replayed column is dropped first, 253 / 256 / 257 / 258 / 273 / 289 / 359 and 516 are applied as cis_owner
(DB Migrate's live-owner switch), the checks run, and the transaction is rolled back.

Checks: registered once, re-runnable; _live_tour stays catalog_owner's, granted to no consumer, catalog_owner loses
CREATE again; the same columns; a tour named SYNTHETIC / E2E (Master or source name) or with the word synthetic leaves
v_tour for every consumer role, a real tour stays (also one that only looks alike: "Photosynthetic", "Synthetics",
"e2e" inside a name); the closing check refuses a view that keeps a synthetic tour; the two settings rows equal the
compiled defaults. Invented values only.
"""
import json
import os
import sys
import uuid

import psycopg2.extensions
import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.insert(0, os.path.dirname(__file__))
import test_aa712_migration_228 as t228  # noqa: E402  (seed helpers only)
import test_aa860_migration_245 as t245  # noqa: E402
import test_aa990_migration_289 as t289  # noqa: E402  (helpers: _apply, _body, _cols, migration_255)
import test_aa1040_migration_359 as t359  # noqa: E402
from shared import settings  # noqa: E402
from test_aa860_migration_245 import rds_like_245  # noqa: E402,F401  (module fixture: Dev after 244 + 245)
from test_aa990_migration_289 import migration_255  # noqa: E402,F401  (module autouse fixture)

BEFORE = t359.BEFORE + (t359.MIGRATION,)
MIGRATION = "516_aa1223_catalog_synthetic_tours_and_planner_days.sql"
RULE = r"'\msynthetic\M|(^|\n)\s*e2e\M'"
TITLES_SQL = "SELECT t.title FROM catalog.v_tour t WHERE t.title LIKE %s ORDER BY t.title"
KEEP = ("Real Laos loop {tag}", "Photosynthetic gardens {tag}", "Synthetics museum {tag}", "Route e2e north {tag}")
DROP = ("SYNTHETIC S301 Taiwan old towns {tag}", "E2E fixture tour {tag}", "  e2e lower case {tag}",
        "Rehearsal (synthetic) {tag}")


class _Cur(psycopg2.extensions.cursor):
    """Carries the seed tag and the pre-516 state."""


def _as(c, role, sql, *args):
    c.execute(f"SET LOCAL ROLE {role}")
    c.execute(sql, args)
    out = c.fetchall()
    c.execute("RESET ROLE")
    return out


def _titles(c, role="tripplanner"):
    return [r[0] for r in _as(c, role, TITLES_SQL, f"%{c.tag}")]


@pytest.fixture
def cur(rds_like_245):  # noqa: F811
    conn = t245._connect()
    conn.autocommit = False
    c = conn.cursor(cursor_factory=_Cur)
    try:
        c.execute("ALTER TABLE gold_aa_internal.published_tours DROP COLUMN IF EXISTS updated_at")   # Dev before 273
        c.execute("SELECT 1 FROM pg_attribute WHERE attrelid = 'geo.tour_place'::regclass AND attname = 'embedding'")
        if not c.fetchone():
            c.execute("ALTER TABLE geo.tour_place ADD COLUMN IF NOT EXISTS embedding float8[]")
        for name in BEFORE:
            t289._apply(c, name)
        c.tag = uuid.uuid4().hex[:8]
        for title in KEEP + DROP:
            t228._tour(c, name=title.format(tag=c.tag), country="Laos")
        # a real Master name over a synthetic source row: the source name alone makes it synthetic
        c.mixed, _ = t228._tour(c, name=f"Mixed source {c.tag}", country="Laos")
        c.execute("UPDATE silver_aa_internal.raw_tours SET src_name = %s WHERE tour_id = %s",
                  (f"SYNTHETIC source {c.tag}", c.mixed))
        c.before_cols = t289._cols(c, "catalog._live_tour")
        c.before_titles = _titles(c)
        t289._apply(c, MIGRATION)
        yield c
    finally:
        conn.rollback()
        conn.close()


def test_registered_rerunnable_owned_and_not_granted(cur):
    t289._apply(cur, MIGRATION)                              # idempotent re-run
    cur.execute("SELECT count(*) AS n FROM shared.schema_versions WHERE version = '516'")
    assert cur.fetchone()[0] == 1
    cur.execute("SELECT pg_get_userbyid(relowner) FROM pg_class WHERE oid = 'catalog._live_tour'::regclass")
    assert cur.fetchone()[0] == "catalog_owner"
    cur.execute("SELECT has_schema_privilege('catalog_owner', 'catalog', 'CREATE')")
    assert cur.fetchone()[0] is False
    for role in ("tripplanner", "booking", "aa_app_user", "cis_app"):
        cur.execute("SELECT has_table_privilege(%s, 'catalog._live_tour', 'SELECT')", (role,))
        assert cur.fetchone()[0] is False, role


def test_same_columns(cur):
    assert t289._cols(cur, "catalog._live_tour") == cur.before_cols


def test_synthetic_tours_leave_every_consumer_read(cur):
    tag = cur.tag
    assert len(cur.before_titles) == len(KEEP) + len(DROP) + 1          # 273's rule served them all
    expected = sorted(t.format(tag=tag) for t in KEEP)
    for role in ("tripplanner", "booking", "aa_app_user"):
        assert _titles(cur, role) == expected, role


def test_a_synthetic_tour_leaves_the_tour_keyed_views(cur):
    """The day view reads _live_tour through _tour_day_text: the synthetic tour's days go, a real tour's stay."""
    day_sql = ("SELECT count(*) FROM catalog.v_tour_day d JOIN catalog.v_tour t ON t.tour_id = d.tour_id "
               "WHERE t.title = %s")
    assert _as(cur, "tripplanner", "SELECT count(*) FROM catalog.v_tour_day WHERE tour_id = %s::uuid",
               cur.mixed) == [(0,)]
    assert _as(cur, "tripplanner", day_sql, KEEP[0].format(tag=cur.tag))[0][0] == 3


def test_the_rule_is_written_the_same_in_every_copy(cur):
    sql = t289._body(MIGRATION)
    assert sql.count(RULE) == 3                              # the two before-counts and the view


def test_closing_check_refuses_a_view_that_keeps_a_synthetic_tour(cur):
    """Mutation check: without the new condition the after-guard counts one row per synthetic tour too many."""
    body = t289._body(MIGRATION).replace(
        "   AND NOT (COALESCE(pt.aa_name, '') || E'\\n' || COALESCE(rt.src_name, '')) ~* " + RULE + ";", ";")
    assert body != t289._body(MIGRATION)
    # back to 273's rows first (the mutated statement is 273's), so the before-count sees the synthetic tours again
    view = "CREATE OR REPLACE VIEW catalog._live_tour AS" + body.split(
        "CREATE OR REPLACE VIEW catalog._live_tour AS", 1)[1].split(";\n", 1)[0] + ";"
    cur.execute("SAVEPOINT aa1223_516")
    try:
        cur.execute("GRANT CREATE ON SCHEMA catalog TO catalog_owner")
        cur.execute("SET LOCAL ROLE catalog_owner")
        cur.execute(view)
        cur.execute("RESET ROLE")
        cur.execute("SET LOCAL ROLE cis_owner")
        with pytest.raises(psycopg2.Error, match="migration 516: catalog._live_tour has"):
            cur.execute(body)
    finally:
        cur.execute("ROLLBACK TO SAVEPOINT aa1223_516")


@pytest.mark.parametrize("key,default,lo,hi", [("tripplanner.planner.days_min", 2, 1, 7),
                                               ("tripplanner.planner.days_max", 30, 14, 60)])
def test_the_planner_range_settings_are_the_compiled_defaults(cur, key, default, lo, hi):
    cur.execute("SELECT app, default_value::text, value_type, unit, min_value::float8, max_value::float8, area, "
                "scope_kind, impact, approval, evidence_required, env_override, enforced, label, "
                "shared.setting_guide_complete(guide) FROM shared.setting_definition WHERE key = %s", (key,))
    row = cur.fetchone()
    assert row is not None
    d = settings.definition(key)
    assert json.loads(row[1]) == default == d.default_value and row[13] == d.label
    assert (row[0], row[2], row[3], row[4], row[5]) == ("tripplanner", "int", "days", lo, hi)
    assert (row[6], row[7], row[8], row[9]) == ("planner", "platform", "low", "single")
    assert row[10] is False and row[11] is None and row[12] is True and row[14] is True
