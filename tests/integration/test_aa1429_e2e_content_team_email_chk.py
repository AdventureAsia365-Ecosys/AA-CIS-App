"""AA-1429 A10i — the CIS migration that adds the Dev-only E2E Content Team address to admin_users_email_chk, real
Postgres.

The SQL runs for real, errors NOT swallowed. The module fixture starts from the state CIS 473 left (it re-applies 473,
whose CHECK another module may also have put back), applies the A10i file and re-applies it (re-runnable). Then: the
A10i address is accepted only as content without a custom role, never an owner or the business owner, without a
password; the 473 branches are kept byte for byte; no other address of the mailbox domain is accepted; and the file is
a contract file without a directive. The file is found by its slug (its number is given at ship). Invented rows only;
every test rolls back.
"""
import glob
import os
import sys
import uuid

import psycopg2
import psycopg2.errors
import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.insert(0, os.path.dirname(__file__))
from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402

_MIG = os.path.join(os.path.dirname(__file__), "..", "..", "api", "migrations")
MIG_473 = os.path.join(_MIG, "473_aa1176_admin_users_e2e_owner_email.sql")
_FOUND = glob.glob(os.path.join(_MIG, "*_aa1429_admin_users_e2e_content_team_email.sql"))
assert len(_FOUND) == 1, _FOUND
MIG = _FOUND[0]
VERSION = os.path.basename(MIG).split("_aa1429_", 1)[0]
TEAM = "e2e-cis-content@e2e-mail.lumiguides.it.com"
OWNER = "e2e-owner@e2e-mail.lumiguides.it.com"
CS = "e2e-cis-cs@e2e-mail.lumiguides.it.com"


def _connect():
    return psycopg2.connect(host=DB_HOST, port=DB_PORT, dbname=DB_NAME, user=DB_USER, password=DB_PASS)


def _apply(path):
    c = _connect()
    c.autocommit = True   # the file brings its own BEGIN … COMMIT
    try:
        with open(path, encoding="utf-8") as f:
            c.cursor().execute(f.read())
    finally:
        c.close()


def _staff(cur, role="content", email=None, *, is_owner=False, business_owner=False, custom_role=None,
           password_hash=None):
    staff_id = str(uuid.uuid4())
    cur.execute(
        "INSERT INTO shared.admin_users (id, username, role, is_active, email, is_owner, is_business_owner, "
        "custom_role, password_hash) VALUES (%s, %s, %s, true, %s, %s, %s, %s, %s)",
        (staff_id, f"aa1429-{staff_id[:8]}", role, email, is_owner, business_owner, custom_role, password_hash))
    return staff_id


def _refused(conn, fn):
    cur = conn.cursor()
    cur.execute("SAVEPOINT s")
    with pytest.raises(psycopg2.errors.CheckViolation):
        fn(cur)
    cur.execute("ROLLBACK TO SAVEPOINT s")


def _constraint_def(cur):
    cur.execute("SELECT pg_get_constraintdef(oid) AS def FROM pg_constraint "
                "WHERE conrelid = 'shared.admin_users'::regclass AND conname = 'admin_users_email_chk'")
    return cur.fetchone()[0]


@pytest.fixture(scope="module", autouse=True)
def applied():
    c = _connect()
    c.autocommit = True
    cur = c.cursor()
    cur.execute("DELETE FROM shared.admin_users WHERE username LIKE 'aa1429-%%' OR email = %s", (TEAM,))
    _apply(MIG_473)                      # the 473 state (no A10i branch)
    assert TEAM not in _constraint_def(cur)
    cur.execute("DELETE FROM shared.schema_versions WHERE version = %s", (VERSION,))
    _apply(MIG)
    _apply(MIG)                          # re-runnable
    yield
    cur.execute("DELETE FROM shared.admin_users WHERE username LIKE 'aa1429-%%' OR email = %s", (TEAM,))
    c.close()


@pytest.fixture
def conn():
    c = _connect()
    yield c
    c.rollback()
    c.close()


def test_registers_once(conn):
    cur = conn.cursor()
    cur.execute("SELECT count(*) AS n FROM shared.schema_versions WHERE version = %s", (VERSION,))
    assert cur.fetchone()[0] == 1


def test_is_a_contract_file_without_a_directive():
    text = open(MIG, encoding="utf-8").read()
    assert text.splitlines()[0].startswith(f"-- Migration {VERSION}:")
    assert "-- migrate:" not in text
    assert text.count("BEGIN;") == 1 and text.count("COMMIT;") == 1


def test_the_473_branches_are_kept_byte_for_byte():
    """The new CHECK is the 473 CHECK plus one branch: every 473 line of the ADD CONSTRAINT body is kept unchanged."""
    def body(path):
        text = open(path, encoding="utf-8").read()
        start = text.index("ADD CONSTRAINT admin_users_email_chk CHECK (")
        return text[start:text.index(";", start)]
    old, new = body(MIG_473), body(MIG)
    assert new.startswith(old[:-1])     # 473 ends "IS NULL))": only the CHECK's own closing parenthesis moves
    assert new.count("OR (email = ") == old.count("OR (email = ") + 1


def test_the_team_address_is_accepted_as_content(conn):
    cur = conn.cursor()
    staff = _staff(cur, role="content", email=TEAM)
    cur.execute("SELECT role::text FROM shared.admin_users WHERE id = %s", (staff,))
    assert cur.fetchone()[0] == "content"


def test_the_team_address_never_becomes_an_owner_or_changes_scope(conn):
    cur = conn.cursor()
    staff = _staff(cur, role="content", email=TEAM)
    for sql in ("UPDATE shared.admin_users SET is_owner = true WHERE id = %s",
                "UPDATE shared.admin_users SET is_business_owner = true WHERE id = %s",
                "UPDATE shared.admin_users SET password_hash = 'x' WHERE id = %s",
                "UPDATE shared.admin_users SET role = 'admin' WHERE id = %s",
                "UPDATE shared.admin_users SET role = 'content_lead' WHERE id = %s",
                "UPDATE shared.admin_users SET custom_role = 'custom_content' WHERE id = %s"):
        _refused(conn, lambda c, s=sql: c.execute(s, (staff,)))


@pytest.mark.parametrize("kwargs", [
    {"role": "content", "is_owner": True},
    {"role": "content", "business_owner": True},
    {"role": "content", "password_hash": "x"},
    {"role": "content", "custom_role": "custom_content"},
    {"role": "content_lead"},
    {"role": "admin"},
    {"role": "customer_success"},
])
def test_the_team_address_is_refused_outside_its_scope(conn, kwargs):
    _refused(conn, lambda c: _staff(c, email=TEAM, **kwargs))


@pytest.mark.parametrize("email", [
    "e2e-cis-content2@e2e-mail.lumiguides.it.com",
    "E2E-CIS-CONTENT@e2e-mail.lumiguides.it.com",
    "e2e-cis-content@e2e-mail.lumiguides.it.com.",
    "e2e-cis-content@x.e2e-mail.lumiguides.it.com",
    "content@e2e-mail.lumiguides.it.com",
])
def test_no_other_mailbox_address_is_accepted(conn, email):
    _refused(conn, lambda c: _staff(c, role="content", email=email))


def test_the_earlier_rules_are_unchanged(conn):
    cur = conn.cursor()
    _staff(cur, role="content", email=f"aa1429-{uuid.uuid4().hex[:6]}@adventure.asia")
    _staff(cur, role="admin", email=None)
    cur.execute("DELETE FROM shared.admin_users WHERE email IN (%s, %s)", (OWNER, CS))
    _staff(cur, role="admin", email=OWNER, is_owner=True)
    _staff(cur, role="customer_success", email=CS)
    _refused(conn, lambda c: _staff(c, role="content", email="someone@gmail.com"))
    _refused(conn, lambda c: _staff(c, role="customer_success", email=CS, is_owner=True))


def test_the_constraint_names_the_team_branch_and_the_comment_says_temporary(conn):
    cur = conn.cursor()
    d = _constraint_def(cur)
    assert f"'{TEAM}'" in d and "reviewer" not in d and "adventure[.]asia" in d
    branch = d.split(f"'{TEAM}'", 1)[1].split(" OR ", 1)[0]
    for part in ("NOT is_owner", "NOT is_business_owner", "password_hash IS NULL", "custom_role IS NULL"):
        assert part in branch
    cur.execute("SELECT obj_description(oid, 'pg_constraint') FROM pg_constraint "
                "WHERE conrelid = 'shared.admin_users'::regclass AND conname = 'admin_users_email_chk'")
    assert f"TEMPORARY ({VERSION}, A10i, Dev only by code)" in cur.fetchone()[0]
