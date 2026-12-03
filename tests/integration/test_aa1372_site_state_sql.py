"""AA-1372 — the Content studio's site state (services/tenant_account/site_state.py) says "live" for exactly the
versions TripPlanner serves (catalog.v_tenant_tour_v1 under CIS 521's policy), on real Postgres.

Runs on test_aa1372_migration_521's state (404 + 521 applied in one rolled-back transaction); each test skips while that
module is absent (this PR ships after the 521 migration PR, which brings it). The SQL runs as cis_app (the main pool
role). Scenarios per agency: the default (approval on), the agency's value false, an AI version whose QA did not pass,
text AA's gate holds (needs_review, a policy hold, a held version the agency rejected: never "waiting", so the studio
offers no approve), a paused AA tour, a tenant without TripPlanner, a rejected version and a replaced one. Invented
names only.
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.insert(0, os.path.dirname(__file__))
try:
    import test_aa1372_migration_521 as t521  # noqa: E402  (arrives with the CIS 521 migration PR)
except ImportError:  # pragma: no cover - this PR is rebased on main once 521 merged; until then every test skips
    t521 = None
import test_aa712_migration_228 as t228  # noqa: E402  (seed helpers only)
import test_aa1094_migration_404 as t404  # noqa: E402
from test_aa860_migration_245 import rds_like_245  # noqa: E402,F401  (module fixture)
from test_aa990_migration_289 import migration_255  # noqa: E402,F401  (module autouse fixture)

from services.tenant_account import site_state  # noqa: E402
from services.tenant_account.agency_approval_settings import T2_REQUIRES_AGENCY_APPROVAL  # noqa: E402

if t521 is not None:
    cur = t521.cur   # the fixture (pytest collects it from this module's namespace)
else:
    @pytest.fixture
    def cur():
        pytest.skip("needs tests/integration/test_aa1372_migration_521.py (the CIS 521 migration PR)")

@pytest.fixture(autouse=True)
def _gate_columns(cur):
    """The CI stand-in of tenant_tour_versions has no judge_breakdown; Dev's table has it (jsonb, nullable: the
    policy_hold mark the gate reads). Added inside the test transaction, rolled back after."""
    cur.execute(f"ALTER TABLE {t404.TTV} ADD COLUMN IF NOT EXISTS judge_breakdown jsonb")


_PSYCOPG_SQL = (site_state.SITE_STATE_SQL.replace("$1", "%(t)s").replace("$2", "%(ids)s").replace("$3", "%(k)s"))


def _states(c, tenant, ids):
    c.execute("SET LOCAL ROLE cis_app")
    c.execute(_PSYCOPG_SQL, {"t": tenant, "ids": list(ids), "k": T2_REQUIRES_AGENCY_APPROVAL})
    cols = [d[0] for d in c.description]
    rows = [dict(zip(cols, r)) for r in c.fetchall()]
    c.execute("RESET ROLE")
    return {r["id"]: site_state.classify(r) for r in rows}


def _live(states):
    return {vid for vid, st in states.items() if st["site_state"] == site_state.LIVE}


def _assert_parity(c, tenant, ids):
    states = _states(c, tenant, ids)
    assert _live(states) == t521._served(c, tenant), "live in the studio == served by TripPlanner"
    return states


def test_default_ai_waits_agency_text_is_live(cur):
    ai = t521._ai(cur, cur.agency, cur.tour_a, n=1)
    approved = t404._version(cur, cur.agency, cur.tour_b, n=1, status="approved", qa_status="escalated", age_min=20)
    newer_ai = t521._ai(cur, cur.agency, cur.tour_b, n=2, age_min=1)
    states = _assert_parity(cur, cur.agency, [ai, approved, newer_ai])
    assert states[ai] == {"site_state": "waiting_approval", "site_reason": None}
    assert states[approved]["site_state"] == "live"
    assert states[newer_ai]["site_state"] == "waiting_approval"


def test_agency_value_false_serves_ai_text(cur):
    t521._value(cur, False, tenant=cur.agency)
    old = t521._ai(cur, cur.agency, cur.tour_a, n=1, age_min=30)
    new = t521._ai(cur, cur.agency, cur.tour_a, n=2, age_min=5)
    held = t404._version(cur, cur.agency, cur.tour_b, n=1, status="ai_generated", qa_status="escalated")
    states = _assert_parity(cur, cur.agency, [old, new, held])
    assert states[new]["site_state"] == "live"
    assert states[old]["site_state"] == "waiting_approval"     # an approve would serve it (agency text goes first)
    assert states[held] == {"site_state": "not_shown", "site_reason": "not_ready"}   # held: no approve, no verdict
    other_ai = t521._ai(cur, cur.other, cur.tour_a, n=1)
    assert _assert_parity(cur, cur.other, [other_ai])[other_ai]["site_state"] == "waiting_approval", "no leak"


def test_own_edit_rejected_and_replaced(cur):
    first = t404._version(cur, cur.agency, cur.tour_a, n=1, status="approved", age_min=30)
    edit = t404._version(cur, cur.agency, cur.tour_a, n=2, status="pending", edit_source="tenant_edit",
                         qa_status="pending", age_min=10)
    rejected = t404._version(cur, cur.agency, cur.tour_b, n=1, status="rejected")
    states = _assert_parity(cur, cur.agency, [first, edit, rejected])
    assert states[edit]["site_state"] == "live"
    assert states[first] == {"site_state": "not_shown", "site_reason": "replaced"}
    assert states[rejected] == {"site_state": "not_shown", "site_reason": "rejected"}


def test_paused_tour_and_no_site(cur):
    paused, _ = t228._tour(cur, name="Invented Paused Walk zz1372", country="Laos", master_status="inactive")
    on_paused = t404._version(cur, cur.agency, paused, n=1, status="approved")
    no_tp = t404._tenant(cur, "Brindle Paths (invented)", tripplanner=False)
    on_no_site = t404._version(cur, no_tp, cur.tour_a, n=1, status="approved")
    assert _assert_parity(cur, cur.agency, [on_paused])[on_paused]["site_reason"] == "tour_not_live"
    assert _assert_parity(cur, no_tp, [on_no_site])[on_no_site]["site_reason"] == "no_site"


def test_other_tenants_ids_are_absent(cur):
    theirs = t521._ai(cur, cur.other, cur.tour_a, n=1)
    assert _states(cur, cur.agency, [theirs]) == {}


def test_text_held_by_aas_gate_never_waits_for_approval(cur):
    low = t404._version(cur, cur.agency, cur.tour_a, n=1, status="needs_review", qa_status="passed")
    hold = t404._version(cur, cur.agency, cur.tour_b, n=1, status="needs_review", qa_status="escalated")
    cur.execute("UPDATE gold_aa_internal.tenant_tour_versions SET judge_breakdown = %s::jsonb WHERE id = %s",
                ('{"policy_hold": {"reason": "invented"}}', hold))
    rejected_held = t404._version(cur, cur.agency, cur.tour_b, n=2, status="rejected", qa_status="escalated")
    marked = t521._ai(cur, cur.agency, cur.tour_a, n=2)
    cur.execute("UPDATE gold_aa_internal.tenant_tour_versions SET judge_breakdown = %s::jsonb WHERE id = %s",
                ('{"policy_hold": {"reason": "invented"}}', marked))
    for value in (None, False):   # approval on (default), then off for the agency: held text is never served
        if value is not None:
            t521._value(cur, value, tenant=cur.agency)
        states = _assert_parity(cur, cur.agency, [low, hold, rejected_held, marked])
        assert {vid for vid in (low, hold, rejected_held) if states[vid]["site_state"] != "not_shown"} == set()
        assert {states[v]["site_reason"] for v in (low, hold, rejected_held)} == {"not_ready"}
        assert states[marked]["site_state"] != "waiting_approval"
