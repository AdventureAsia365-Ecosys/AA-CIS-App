"""AA-923 WM-34 — migration 590: drop the two learning tables CIS 316 quarantined in schema `retired` (DM-3.9 step 2).

conftest replays 590 as committed right after 316, on a database with an empty pipeline_lessons and no
acp_output_rules. Checked:
  * the replay applied it: neither table (nor the lessons sequence) exists anywhere, 316 and 590 registered, `retired`
    stays; the file re-runs as a no-op;
  * from the quarantined state (316's tables rebuilt in `retired`) it drops both: with empty tables (a replay), with
    the 22 rows CIS 020 seeds while 316 is fresh (the AA-CIS-Infra replays, which build acp_output_rules from their
    baseline), and with the verified counts (10 and 47: Dev) once 316 is 14 days old;
  * the guard refuses: 316 not registered, the verified counts before the 14 days are over, a count that differs from
    the verified one, the seed count on a database whose 316 is old (Dev), an object that is not a table;
  * RESTRICT: a view or an inbound foreign key stops the drop; nothing outside the two goes;
  * the file is a destructive migration for DB Migrate (first line), so the runner takes the pre-apply snapshot.
Every test works in a transaction that is rolled back.
"""
import os
import re
import sys

import psycopg2
import pytest

sys.path.insert(0, os.path.dirname(__file__))
from conftest import _get_conn  # noqa: E402
from _rls_fixture_helpers import migration_body, migration_path  # noqa: E402

TABLES = ("pipeline_lessons", "acp_output_rules")
ROWS = {"pipeline_lessons": 10, "acp_output_rules": 47}      # Dev since the 316 apply
SEED = 22                                                    # acp_output_rules rows CIS 020 inserts


@pytest.fixture
def cur():
    conn = _get_conn()
    conn.autocommit = False
    c = conn.cursor()
    try:
        yield c
    finally:
        conn.rollback()
        conn.close()


def _existing(c):
    c.execute("SELECT n.nspname || '.' || k.relname FROM pg_class k JOIN pg_namespace n ON n.oid = k.relnamespace "
              "WHERE k.relname = ANY(%s) ORDER BY 1", (list(TABLES) + ["pipeline_lessons_id_seq"],))
    return [r[0] for r in c.fetchall()]


def _quarantined(c, lessons=0, rules=0, age="15 days"):
    """The state 316 left: both tables in `retired` (moved there by 316 itself) with that many rows, 316 applied `age`
    ago, 590 unregistered."""
    c.execute(migration_body("049"))
    c.execute("CREATE TABLE acp_shared.acp_output_rules (rule_id uuid PRIMARY KEY DEFAULT gen_random_uuid(), "
              "tenant_id varchar(50), pattern varchar(500) NOT NULL)")
    c.execute("INSERT INTO shared.pipeline_lessons (stage, pattern, what_to_do) "
              "SELECT 'audit', 'zz923', 'zz923' FROM generate_series(1, %s)", (lessons,))
    c.execute("INSERT INTO acp_shared.acp_output_rules (pattern) SELECT 'zz923' FROM generate_series(1, %s)", (rules,))
    c.execute("DELETE FROM shared.schema_versions WHERE version IN ('316', '590')")
    c.execute(migration_body(316))
    c.execute("UPDATE shared.schema_versions SET applied_at = now() - %s::interval WHERE version = '316'", (age,))


def _refused(c, needle):
    c.execute("SAVEPOINT aa923")
    with pytest.raises(psycopg2.Error) as ei:
        c.execute(migration_body(590))
    c.execute("ROLLBACK TO SAVEPOINT aa923")
    assert needle in str(ei.value), str(ei.value)


def test_replay_applied_590(cur):
    assert _existing(cur) == []
    cur.execute("SELECT version FROM shared.schema_versions WHERE version IN ('316', '590') ORDER BY 1")
    assert [r[0] for r in cur.fetchall()] == ["316", "590"]
    cur.execute("SELECT to_regnamespace('retired') IS NOT NULL")
    assert cur.fetchone()[0] is True
    cur.execute(migration_body(590))                                   # re-run: a no-op
    cur.execute("SELECT count(*) FROM shared.schema_versions WHERE version = '590'")
    assert cur.fetchone()[0] == 1


@pytest.mark.parametrize(("lessons", "rules", "age"), [
    (0, 0, "0 days"),                                                  # a replay with empty tables
    (0, SEED, "0 days"),                                               # the Infra replays: 020's seed rows
    (ROWS["pipeline_lessons"], ROWS["acp_output_rules"], "15 days"),   # Dev
    (0, 0, "15 days"),
])
def test_drops_both(cur, lessons, rules, age):
    _quarantined(cur, lessons, rules, age)
    assert _existing(cur) == ["retired.acp_output_rules", "retired.pipeline_lessons", "retired.pipeline_lessons_id_seq"]
    cur.execute(migration_body(590))
    assert _existing(cur) == []
    cur.execute("SELECT count(*) FROM shared.schema_versions WHERE version = '590'")
    assert cur.fetchone()[0] == 1


@pytest.mark.parametrize(("lessons", "rules", "age", "needle"), [
    (10, 0, "13 days", "retired.pipeline_lessons holds 10 rows and was quarantined less than 14 days ago"),
    (0, 47, "13 days", "retired.acp_output_rules holds 47 rows and was quarantined less than 14 days ago"),
    (9, 47, "15 days", "retired.pipeline_lessons has 9 rows, the verified count is 10"),
    (10, 48, "15 days", "retired.acp_output_rules has 48 rows, the verified count is 47"),
    (10, SEED, "15 days", "retired.acp_output_rules has 22 rows, the verified count is 47"),
])
def test_guard_refuses_a_fresh_quarantine_and_a_moved_count(cur, lessons, rules, age, needle):
    _quarantined(cur, lessons, rules, age)
    _refused(cur, needle)
    assert len(_existing(cur)) == 3


def test_guard_refuses_without_316(cur):
    _quarantined(cur)
    cur.execute("DELETE FROM shared.schema_versions WHERE version = '316'")
    _refused(cur, "the quarantine 316 is not registered")


def test_guard_refuses_a_view_under_the_name(cur):
    _quarantined(cur)
    cur.execute("DROP TABLE retired.acp_output_rules")
    cur.execute("CREATE VIEW retired.acp_output_rules AS SELECT 1 AS rule_id")
    _refused(cur, "retired.acp_output_rules is not a table")


def test_restrict_stops_on_a_view_and_an_inbound_foreign_key(cur):
    _quarantined(cur)
    cur.execute("CREATE VIEW shared.zz923_v AS SELECT id FROM retired.pipeline_lessons")
    _refused(cur, "because other objects depend on it")
    cur.execute("DROP VIEW shared.zz923_v")
    cur.execute("CREATE TABLE shared.zz923_child (rule_id uuid REFERENCES retired.acp_output_rules (rule_id))")
    _refused(cur, "because other objects depend on it")


def test_drops_nothing_else(cur):
    sql = ("SELECT n.nspname || '.' || c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
           "WHERE n.nspname NOT LIKE 'pg\\_toast%' AND n.nspname NOT LIKE 'pg\\_temp%'")
    cur.execute(sql)
    before = {r[0] for r in cur.fetchall()}
    _quarantined(cur, 10, 47)
    cur.execute("CREATE TABLE retired.zz923_next_wave (id int)")
    cur.execute(migration_body(590))
    cur.execute(sql)
    assert {r[0] for r in cur.fetchall()} == before | {"retired.zz923_next_wave"}


def test_file_contract():
    """Destructive header first (DB Migrate takes the pre-apply snapshot), no CASCADE, and the two DROP lines are the
    file's only destructive statements."""
    with open(migration_path(590), encoding="utf-8") as f:
        raw = f.read()
    assert raw.splitlines()[0] == "-- migrate: destructive"
    code = "\n".join(line.split("--", 1)[0] for line in raw.splitlines())
    assert not re.search(r"\bCASCADE\b", code, re.I)
    assert re.findall(r"^DROP TABLE IF EXISTS retired\.(\w+);$", code, re.M) == list(TABLES)
    assert len(re.findall(r"\b(?:DROP|TRUNCATE|DELETE|ALTER)\b[^;]*;", code)) == 2
    with open(migration_path("020"), encoding="utf-8") as f:
        assert f.read().count("INSERT INTO acp_shared.acp_output_rules") == SEED      # one row per INSERT
