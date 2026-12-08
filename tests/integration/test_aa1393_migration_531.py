"""AA-1393 (S308) — migration 531: the CIS custom role "Content writer", the preset "Content + B2B desk" and the
relabel of content_ops to "Content only", against real Postgres.

The SQL runs for real, errors NOT swallowed. The module fixture applies 462, 465 and 531 twice (re-runnable). Then:
the role holds exactly its 12 capabilities (never a publish, lifecycle, Tenant QA write, atom edit, takedown, agency
read, bulk photo job or paid rerun capability) and is based on content, custom_content gains photos.bulk, the
preset holds exactly its rules, content_ops keeps its rules under the new label, and an owner's later relabel is kept
on a re-run. Invented codes only; every test rolls back."""
import os
import sys

import psycopg2
import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.insert(0, os.path.dirname(__file__))
from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402

_MIG = os.path.join(os.path.dirname(__file__), "..", "..", "api", "migrations")
MIG_462 = os.path.join(_MIG, "462_aa1155_custom_staff_roles.sql")
MIG_465 = os.path.join(_MIG, "465_aa1155_staff_role_presets.sql")
MIG_531 = os.path.join(_MIG, "531_aa1393_content_desk_preset.sql")

WRITER_CAPS = {
    "content.read", "content.write", "review.act", "photos.write", "catalog.read", "lab.read", "notifications.read",
    "reference_price.read", "learn.preview", "docs.read", "places.read", "place_cards.review",
}
NEVER = {"content.publish", "master.admin", "quality.write", "wave.run", "atoms.write", "a4.unpublish",
         "tenant.read", "tenant_content.read", "photos.bulk", "content.settings.write", "staff.write",
         "staff.read", "settings.write", "settings.approve"}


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


@pytest.fixture(scope="module", autouse=True)
def applied():
    _apply(MIG_462)
    _apply(MIG_465)
    _apply(MIG_531)
    _apply(MIG_531)   # re-runnable
    yield


@pytest.fixture
def conn():
    c = _connect()
    yield c
    c.rollback()
    c.close()


def test_531_registered_once_and_is_a_contract_file(conn):
    cur = conn.cursor()
    cur.execute("SELECT count(*) AS n FROM shared.schema_versions WHERE version = '531'")
    assert cur.fetchone()[0] == 1
    text = open(MIG_531, encoding="utf-8").read()
    assert text.splitlines()[0].startswith("-- Migration 531")
    assert "-- migrate:" not in text


def test_the_content_writer_role_holds_exactly_its_capabilities(conn):
    cur = conn.cursor()
    cur.execute("SELECT label, based_on::text, archived FROM shared.staff_role WHERE code = 'custom_content_writer'")
    assert cur.fetchone() == ("Content writer", "content", False)
    cur.execute("SELECT capability FROM shared.staff_role_capability WHERE role_code = 'custom_content_writer'")
    caps = {r[0] for r in cur.fetchall()}
    assert caps == WRITER_CAPS
    assert not caps & NEVER


def test_the_writer_role_is_the_content_role_without_publishing_plus_places(conn):
    cur = conn.cursor()
    cur.execute("SELECT capability FROM shared.staff_role_capability WHERE role_code = 'custom_content'")
    content = {r[0] for r in cur.fetchall()}
    dropped = {"content.publish", "master.admin", "quality.write", "wave.run", "atoms.write", "a4.unpublish",
               "tenant.read", "tenant_content.read", "photos.bulk"}
    assert WRITER_CAPS == (content - dropped) | {"places.read", "place_cards.review"}


def test_custom_content_keeps_its_bulk_photo_jobs(conn):
    cur = conn.cursor()
    cur.execute("SELECT capability, created_by FROM shared.staff_role_capability "
                "WHERE role_code = 'custom_content' AND capability IN ('photos.write', 'photos.bulk') ORDER BY 1")
    assert cur.fetchall() == [("photos.bulk", "migration:531"), ("photos.write", "migration:462")]


def test_the_content_desk_preset_holds_exactly_its_rules(conn):
    cur = conn.cursor()
    cur.execute("SELECT label, cis_role, booking_mode, booking_role, crm_mode, crm_roles, additive_only, "
                "cis_keep_roles, booking_keep_roles, sort_order, archived FROM shared.staff_role_preset "
                "WHERE code = 'content_b2b_desk'")
    assert cur.fetchone() == ("Content + B2B desk", "custom_content_writer", "set", "custom_b2b_desk", "replace", [],
                              False, [], [], 25, False)
    cur.execute("SELECT description FROM shared.staff_role_preset WHERE code = 'content_b2b_desk'")
    description = cur.fetchone()[0]
    assert "bank details" in description and len(description) <= 300


def test_content_ops_is_content_only_with_its_rules(conn):
    cur = conn.cursor()
    cur.execute("SELECT label, cis_role, booking_mode, booking_role, crm_mode, crm_roles, additive_only "
                "FROM shared.staff_role_preset WHERE code = 'content_ops'")
    assert cur.fetchone() == ("Content only", "content_lead", "clear", None, "replace", [], False)


def test_a_rerun_keeps_an_owners_later_label(conn):
    cur = conn.cursor()
    cur.execute("UPDATE shared.staff_role_preset SET label = 'Zz owner label', updated_by = 'admin:zz' "
                "WHERE code = 'content_ops'")
    conn.commit()
    try:
        _apply(MIG_531)
        cur.execute("SELECT label FROM shared.staff_role_preset WHERE code = 'content_ops'")
        assert cur.fetchone()[0] == "Zz owner label"
    finally:
        cur.execute("UPDATE shared.staff_role_preset SET label = 'Content only', updated_by = 'migration:531' "
                    "WHERE code = 'content_ops'")
        conn.commit()
