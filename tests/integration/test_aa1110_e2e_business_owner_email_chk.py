"""AA-1110 A10j — the CIS migration that adds the Dev-only E2E business owner address to admin_users_email_chk, real
Postgres.

The SQL runs for real, errors NOT swallowed. The module fixture starts from the state CIS 554 left, applies the A10j file
and re-applies it (re-runnable). Then: the A10j address is accepted only as admin without a custom role, never an owner,
never the holder of the business-owner marker, without a password; the 554 branches are kept byte for byte; no other
address of the mailbox domain is accepted; the one-business-owner index is untouched. The file is found by its slug (its
number is given at ship). Invented rows only; every test rolls back.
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
MIG_554 = os.path.join(_MIG, "554_aa1429_admin_users_e2e_content_team_email.sql")
_FOUND = glob.glob(os.path.join(_MIG, "*_aa1110_admin_users_e2e_business_owner_email.sql"))
assert len(_FOUND) == 1, _FOUND
MIG = _FOUND[0]
VERSION = os.path.basename(MIG).split("_aa1110_", 1)[0]
BO = "e2e-business-owner@e2e-mail.lumiguides.it.com"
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


def _staff(cur, role="admin", email=None, *, is_owner=False, business_owner=False, custom_role=None,
           password_hash=None):
    staff_id = str(uuid.uuid4())
    cur.execute(
        "INSERT INTO shared.admin_users (id, username, role, is_active, email, is_owner, is_business_owner, "
        "custom_role, password_hash) VALUES (%s, %s, %s, true, %s, %s, %s, %s, %s)",
        (staff_id, f"aa1110-{staff_id[:8]}", role, email, is_owner, business_owner, custom_role, password_hash))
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
    cur.execute("DELETE FROM shared.admin_users WHERE username LIKE 'aa1110-%%' OR email = %s", (BO,))
    _apply(MIG_554)                      # the 554 state (no A10j branch)
    assert BO not in _constraint_def(cur)
    cur.execute("DELETE FROM shared.schema_versions WHERE version = %s", (VERSION,))
    _apply(MIG)
    _apply(MIG)                          # re-runnable
    yield
    cur.execute("DELETE FROM shared.admin_users WHERE username LIKE 'aa1110-%%' OR email = %s", (BO,))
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


def test_the_554_branches_are_kept_byte_for_byte():
    """The new CHECK is the 554 CHECK plus one branch: every 554 line of the ADD CONSTRAINT body is kept unchanged."""
    def body(path):
        text = open(path, encoding="utf-8").read()
        start = text.index("ADD CONSTRAINT admin_users_email_chk CHECK (")
        return text[start:text.index(";", start)]
    old, new = body(MIG_554), body(MIG)
    assert new.startswith(old[:-1])     # only the CHECK's own closing parenthesis moves
    assert new.count("OR (email = ") == old.count("OR (email = ") + 1


def test_the_address_never_becomes_an_owner_or_the_business_owner(conn):
    cur = conn.cursor()
    staff = _staff(cur, email=BO)
    cur.execute("UPDATE shared.admin_users SET is_business_owner = false WHERE is_business_owner")   # the index is free
    for sql in ("UPDATE shared.admin_users SET is_business_owner = true WHERE id = %s",
                "UPDATE shared.admin_users SET is_owner = true WHERE id = %s",
                "UPDATE shared.admin_users SET password_hash = 'x' WHERE id = %s",
                "UPDATE shared.admin_users SET role = 'content' WHERE id = %s",
                "UPDATE shared.admin_users SET custom_role = 'custom_content' WHERE id = %s"):
        _refused(conn, lambda c, s=sql: c.execute(s, (staff,)))


@pytest.mark.parametrize("kwargs", [
    {"is_owner": True}, {"business_owner": True}, {"password_hash": "x"}, {"custom_role": "custom_content"},
    {"role": "content"}, {"role": "customer_success"},
])
def test_the_address_is_refused_outside_its_scope(conn, kwargs):
    conn.cursor().execute("UPDATE shared.admin_users SET is_business_owner = false WHERE is_business_owner")
    _refused(conn, lambda c: _staff(c, email=BO, **kwargs))


@pytest.mark.parametrize("email", [
    "e2e-business-owner2@e2e-mail.lumiguides.it.com",
    "E2E-BUSINESS-OWNER@e2e-mail.lumiguides.it.com",
    "e2e-business-owner@e2e-mail.lumiguides.it.com.",
    "e2e-business-owner@x.e2e-mail.lumiguides.it.com",
    "business-owner@e2e-mail.lumiguides.it.com",
])
def test_no_other_mailbox_address_is_accepted(conn, email):
    _refused(conn, lambda c: _staff(c, email=email))


def test_the_earlier_rules_are_unchanged(conn):
    cur = conn.cursor()
    _staff(cur, role="content", email=f"aa1110-{uuid.uuid4().hex[:6]}@adventure.asia")
    cur.execute("DELETE FROM shared.admin_users WHERE email IN (%s, %s, %s)", (OWNER, CS, TEAM))
    _staff(cur, email=OWNER, is_owner=True)
    _staff(cur, role="customer_success", email=CS)
    _staff(cur, role="content", email=TEAM)
    _refused(conn, lambda c: _staff(c, role="content", email="someone@gmail.com"))
    _refused(conn, lambda c: _staff(c, role="content", email=TEAM, is_owner=True))


def test_one_real_business_owner_stays_the_only_one(conn):
    """The unique index is not touched: a company address holds the marker, a second holder is refused, and the A10j row
    lives next to it without the marker."""
    cur = conn.cursor()
    cur.execute("UPDATE shared.admin_users SET is_business_owner = false WHERE is_business_owner")
    _staff(cur, email=f"aa1110-{uuid.uuid4().hex[:6]}@adventure.asia", business_owner=True)
    _staff(cur, email=BO)
    cur.execute("SAVEPOINT s")
    with pytest.raises(psycopg2.errors.UniqueViolation):
        _staff(cur, email=f"aa1110-{uuid.uuid4().hex[:6]}@adventure.asia", business_owner=True)
    cur.execute("ROLLBACK TO SAVEPOINT s")


def test_the_constraint_names_the_branch_and_the_comment_says_temporary(conn):
    cur = conn.cursor()
    d = _constraint_def(cur)
    assert f"'{BO}'" in d and "reviewer" not in d and "adventure[.]asia" in d
    branch = d.split(f"'{BO}'", 1)[1].split(" OR ", 1)[0]
    for part in ("NOT is_owner", "NOT is_business_owner", "password_hash IS NULL", "custom_role IS NULL"):
        assert part in branch
    cur.execute("SELECT obj_description(oid, 'pg_constraint') FROM pg_constraint "
                "WHERE conrelid = 'shared.admin_users'::regclass AND conname = 'admin_users_email_chk'")
    assert f"TEMPORARY ({VERSION}, A10j, Dev only by code)" in cur.fetchone()[0]
