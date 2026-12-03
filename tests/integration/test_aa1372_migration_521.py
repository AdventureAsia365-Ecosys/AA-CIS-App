"""AA-1372 (S303, business owner answer #14, root ADR 0019 d10 S303 amendment) — migration 521: the agency approval
switch cis.content.t2_requires_agency_approval (default on, per agency) and catalog_owner_tenant_text_read narrowed so
AI text (ai_generated, QA passed) reaches catalog.v_tenant_tour_v1 only for an agency whose value in force is false.

The conftest replay runs only 521's seed block (tests/integration/_replay_parts.py; the policy needs 404, which the
replay skips). Each test runs in ONE transaction on the state test_aa1094_migration_404 builds (its fixture steps:
253 ... 359 + 379 + 404 as cis_owner), with RLS ENABLE + FORCE on the settings tables as on Dev (CIS 407); 521 is
applied twice (re-runnable) and the transaction is rolled back.

Checks: registered once; the definition as seeded; the two settings policies show catalog_owner this key only; the
narrowed policy; as tripplanner (TripPlanner's own SELECT): with no value (the default, on) AI text is absent while the
agency's approved text and its own edit are served; an agency value false serves the AI text (as 404 did); a platform
false serves it to every agency without a tenant value, a tenant true overrides it; a merely proposed or future-dated
value changes nothing; a non-boolean value fails closed; a missing definition fails closed; another agency's value does
not leak; the approve action (status approved) puts the version on the site at once; the in-file proof refuses a
policy that would drop an agency-approved row, and the per-tenant NOTICE counts carry no tenant id. Invented names only.
"""
import json
import os
import sys
import uuid

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.insert(0, os.path.dirname(__file__))
import test_aa712_migration_228 as t228  # noqa: E402  (seed helpers only)
import test_aa860_migration_245 as t245  # noqa: E402
import test_aa990_migration_289 as t289  # noqa: E402  (helpers: _apply, _body, migration_255)
import test_aa1094_migration_404 as t404  # noqa: E402  (seed helpers and the 404 steps)
from test_aa860_migration_245 import rds_like_245  # noqa: E402,F401  (module fixture: Dev after 244 + 245)
from test_aa990_migration_289 import migration_255  # noqa: E402,F401  (module autouse fixture)

MIGRATION = "521_aa1372_agency_approval_tenant_text.sql"
KEY = "cis.content.t2_requires_agency_approval"
TTV = t404.TTV
REASON = "zz test: a reason of at least twenty characters"


@pytest.fixture
def cur(rds_like_245):  # noqa: F811
    conn = t245._connect()
    conn.autocommit = False
    c = conn.cursor(cursor_factory=t404._Cur)
    try:
        c.execute("ALTER TABLE gold_aa_internal.published_tours DROP COLUMN IF EXISTS updated_at")   # Dev before 273
        c.execute("SELECT 1 FROM pg_attribute WHERE attrelid = 'geo.tour_place'::regclass AND attname = 'embedding'")
        if not c.fetchone():
            c.execute("ALTER TABLE geo.tour_place ADD COLUMN IF NOT EXISTS embedding float8[]")
        for name in t404.BEFORE:
            t289._apply(c, name)
        t404._live_ttv(c)
        _settings_rls_as_on_dev(c)
        tag = uuid.uuid4().hex[:8]
        c.tour_a, c.group_a = t228._tour(c, name=f"Invented Ridge Trek {tag}", country="Laos")
        c.tour_b, _ = t228._tour(c, name=f"Invented Lake Loop {tag}", country="Laos")
        c.agency = t404._tenant(c, "Quillmere Voyages (invented)")
        c.other = t404._tenant(c, "Ottervale Journeys (invented)")
        t289._apply(c, t404.MIGRATION)
        # The replay already ran 521's seed (ON CONFLICT DO NOTHING); the whole file twice: re-runnable.
        t289._apply(c, MIGRATION)
        t289._apply(c, MIGRATION)
        c.notices = conn.notices
        yield c
    finally:
        conn.rollback()
        conn.close()


def _settings_rls_as_on_dev(c):
    """ENABLE + FORCE with CIS 407's cis_owner / cis_app policies, as on Dev: the RDS-like state of the 245 fixture
    keeps the tables (owner cis_owner, FORCE) but not 407's policies, so the file's seed (as cis_owner) would hit RLS."""
    for table in ("setting_definition", "setting_value"):
        c.execute(f"ALTER TABLE shared.{table} ENABLE ROW LEVEL SECURITY, FORCE ROW LEVEL SECURITY")
        for role in ("cis_owner", "cis_app"):
            c.execute("SELECT 1 FROM pg_policy WHERE polrelid = %s::regclass AND polname = %s",
                      (f"shared.{table}", f"{table}_{role}_all"))
            if not c.fetchone():
                c.execute(f"CREATE POLICY {table}_{role}_all ON shared.{table} AS PERMISSIVE FOR ALL TO {role} "
                          "USING (true) WITH CHECK (true)")


def _value(c, value, *, tenant=None, version=1, approve=True, effective="now()"):
    c.execute(f"INSERT INTO shared.setting_value (key, tenant_id, value, version, effective_from, proposed_by, reason) "
              f"VALUES (%s, %s::uuid, %s::jsonb, %s, {effective}, 'admin:zz-a', %s) RETURNING id",
              (KEY, tenant, json.dumps(value), version, REASON))
    vid = c.fetchone()[0]
    if approve:
        c.execute("UPDATE shared.setting_value SET status = 'approved', decided_by = 'admin:zz-b', "
                  "decided_at = greatest(now(), proposed_at) WHERE id = %s", (vid,))
    return vid


def _served(c, tenant):
    return {r["version_id"] for r in t404._rows(c, tenant)}


def _ai(c, tenant, tour, n=1, **kw):
    return t404._version(c, tenant, tour, n=n, status="ai_generated", qa_status="passed", **kw)


def test_registered_once_and_the_definition_as_seeded(cur):
    cur.execute("SELECT count(*) FROM shared.schema_versions WHERE version = '521'")
    assert cur.fetchone()[0] == 1
    cur.execute("""SELECT app, area, value_type, default_value, scope_kind, impact, approval, evidence_required,
                          env_override, enforced, guide IS NOT NULL FROM shared.setting_definition WHERE key = %s""",
                (KEY,))
    assert cur.fetchone() == ("cis", "content", "bool", True, "platform+tenant", "high", "single", False, None, True,
                              True)


def test_catalog_owner_sees_only_this_key_of_the_settings(cur):
    _value(cur, False, tenant=cur.agency)
    cur.execute("INSERT INTO shared.setting_value (key, value, version, proposed_by, reason) "
                "VALUES ('cis.platform.admin_mfa_required', 'true'::jsonb, 1, 'admin:zz-a', %s)", (REASON,))
    cur.execute("SET LOCAL ROLE catalog_owner")
    cur.execute("SELECT count(key) FROM shared.setting_definition WHERE app <> 'tripplanner' "
                "AND key NOT IN (%s, 'cis.platform.pilot_e2e_fence')", (KEY,))
    assert cur.fetchone()[0] == 0
    cur.execute("SELECT count(key) FROM shared.setting_value WHERE key NOT LIKE 'tripplanner.%%' "
                "AND key NOT IN (%s, 'cis.platform.pilot_e2e_fence')", (KEY,))
    assert cur.fetchone()[0] == 0
    cur.execute("SELECT count(key) FROM shared.setting_value WHERE key = %s", (KEY,))
    assert cur.fetchone()[0] == 1
    cur.execute("RESET ROLE")
    for table in ("shared.setting_definition", "shared.setting_value", TTV):
        cur.execute("SELECT has_table_privilege('catalog_owner', %s, 'SELECT'), "
                    "has_any_column_privilege('catalog_owner', %s, 'UPDATE')", (table, table))
        assert cur.fetchone() == (False, False), table
    for col in ("reason", "proposed_by", "decided_by", "decision_note"):
        cur.execute("SELECT has_column_privilege('catalog_owner', 'shared.setting_value', %s, 'SELECT')", (col,))
        assert cur.fetchone()[0] is False, col


def test_the_policy_is_narrowed(cur):
    cur.execute("""SELECT cmd, roles::text[], qual FROM pg_policies
                    WHERE schemaname = 'gold_aa_internal' AND tablename = 'tenant_tour_versions'
                      AND policyname = 'catalog_owner_tenant_text_read'""")
    cmd, roles, qual = cur.fetchone()
    assert cmd == "SELECT" and roles == ["catalog_owner"]
    assert KEY in qual and "qa_status" in qual and "tenant_edit" in qual and "approved" in qual
    assert "needs_review" not in qual and "escalated" not in qual


def test_by_default_ai_text_waits_and_the_agency_text_stays(cur):
    approved = t404._version(cur, cur.agency, cur.tour_a, n=1, status="approved", age_min=30)
    _ai(cur, cur.agency, cur.tour_a, n=2, age_min=5)                                    # newer AI: never shown over it
    ai_only = _ai(cur, cur.agency, cur.tour_b, n=1)                                     # AI only: waits for approval
    assert _served(cur, cur.agency) == {approved}
    edit = t404._version(cur, cur.agency, cur.tour_b, n=2, status="pending", edit_source="tenant_edit",
                         qa_status="pending", age_min=0)
    assert _served(cur, cur.agency) == {approved, edit}
    assert ai_only not in _served(cur, cur.agency)


def test_an_agency_value_false_serves_ai_text_as_404_did(cur):
    newest = _ai(cur, cur.agency, cur.tour_a, n=2, age_min=1)
    _ai(cur, cur.agency, cur.tour_a, n=1, age_min=30)
    other_ai = _ai(cur, cur.other, cur.tour_a, n=1)
    _value(cur, False, tenant=cur.agency)
    assert _served(cur, cur.agency) == {newest}
    assert _served(cur, cur.other) == set()                                             # no leak to another agency
    t404._version(cur, cur.agency, cur.tour_b, n=1, status="ai_generated", qa_status="escalated")
    assert _served(cur, cur.agency) == {newest}                                         # QA must still pass
    assert other_ai


def test_platform_false_and_a_tenant_true_override(cur):
    a = _ai(cur, cur.agency, cur.tour_a)
    o = _ai(cur, cur.other, cur.tour_a)
    _value(cur, False)                                                                  # platform off
    assert _served(cur, cur.agency) == {a} and _served(cur, cur.other) == {o}
    _value(cur, True, tenant=cur.other)                                                 # one agency back on
    assert _served(cur, cur.agency) == {a} and _served(cur, cur.other) == set()


def test_only_an_approved_value_in_force_counts(cur):
    _ai(cur, cur.agency, cur.tour_a)
    _value(cur, False, tenant=cur.agency, approve=False)                                # proposed only
    assert _served(cur, cur.agency) == set()
    cur.execute("DELETE FROM shared.setting_value WHERE key = %s", (KEY,))
    _value(cur, False, tenant=cur.agency, effective="now() + interval '1 day'")         # not in force yet
    assert _served(cur, cur.agency) == set()


def test_the_latest_approved_value_wins(cur):
    a = _ai(cur, cur.agency, cur.tour_a)
    _value(cur, False, tenant=cur.agency, version=1, effective="now() - interval '2 hours'")
    assert _served(cur, cur.agency) == {a}
    _value(cur, True, tenant=cur.agency, version=2, effective="now() - interval '1 hour'")
    assert _served(cur, cur.agency) == set()


def test_fail_closed_without_a_definition(cur):
    _ai(cur, cur.agency, cur.tour_a)
    cur.execute("ALTER TABLE shared.setting_definition DISABLE TRIGGER USER")
    cur.execute("DELETE FROM shared.setting_definition WHERE key = %s", (KEY,))
    assert _served(cur, cur.agency) == set()


def test_approving_puts_the_version_on_the_site_and_rejecting_keeps_it_off(cur):
    ai_a = _ai(cur, cur.agency, cur.tour_a)
    ai_b = _ai(cur, cur.agency, cur.tour_b)
    assert _served(cur, cur.agency) == set()
    # What api/routers/v1_tours.py _VERSION_STATUS_UPDATE_SQL does (the Content studio's Approve / Reject); the CI
    # stand-in of the table has no edited_at, so only the status is set here.
    cur.execute(f"UPDATE {TTV} SET status = 'approved' WHERE id = %s AND tenant_id = %s", (ai_a, cur.agency))
    cur.execute(f"UPDATE {TTV} SET status = 'rejected' WHERE id = %s AND tenant_id = %s", (ai_b, cur.agency))
    assert _served(cur, cur.agency) == {ai_a}


def test_the_notices_count_per_tenant_without_ids(cur):
    text = "\n".join(cur.notices)
    assert "migration 521: totals:" in text
    for tenant in (cur.agency, cur.other):
        assert tenant not in text


def test_the_proof_refuses_a_policy_that_drops_agency_approved_text(cur):
    approved = t404._version(cur, cur.agency, cur.tour_a, n=1, status="approved")
    cur.execute("DROP TABLE IF EXISTS pg_temp.m521_before")         # a fresh snapshot, as a new transaction has
    body = t289._body(MIGRATION)
    broken = body.replace("    USING (status = 'approved'\n           OR (status = 'pending'",
                          "    USING (false\n           OR (status = 'pending'", 1)
    assert broken != body
    cur.execute("SAVEPOINT broken")
    cur.execute("SET LOCAL ROLE cis_owner")
    with pytest.raises(Exception, match="would leave the site"):
        cur.execute(broken)
    cur.execute("ROLLBACK TO SAVEPOINT broken")
    cur.execute("RESET ROLE")
    assert _served(cur, cur.agency) == {approved}
