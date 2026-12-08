"""AA-1393 — scripts/ops/staff_preset_check.py, the read-only live check of which preset each active staff account
holds: the pure match and the counts-only summary (never a name, an e-mail or an id). Invented rows only."""
from __future__ import annotations

import importlib.util
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "ops" / "staff_preset_check.py"
_spec = importlib.util.spec_from_file_location("staff_preset_check", SCRIPT)
check = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(check)

NOW = datetime(2026, 12, 8, tzinfo=timezone.utc)

PRESETS = [
    {"code": "platform_owner", "cis_role": "admin", "booking_mode": "set", "booking_role": "admin", "crm_mode": "add",
     "crm_roles": ["platform_admin"]},
    {"code": "business_owner", "cis_role": "admin", "booking_mode": "set", "booking_role": "admin", "crm_mode": "keep",
     "crm_roles": []},
    {"code": "content_ops", "cis_role": "content_lead", "booking_mode": "clear", "booking_role": None,
     "crm_mode": "replace", "crm_roles": []},
    {"code": "content_b2b_desk", "cis_role": "custom_content_writer", "booking_mode": "set",
     "booking_role": "custom_b2b_desk", "crm_mode": "replace", "crm_roles": []},
    {"code": "pricing_team", "cis_role": "customer_success", "booking_mode": "set", "booking_role": "contracting",
     "crm_mode": "keep", "crm_roles": [], "additive_only": True,
     "cis_keep_roles": ["admin", "content_lead", "customer_success"], "booking_keep_roles": ["admin", "contracting"]},
]


def _acct(role, custom=None, booking=None, crm=(), *, e2e=False, owner=False, bo=False, last=None):
    return {"role": role, "custom_role": custom, "booking_role": booking, "crm_roles": list(crm), "e2e": e2e,
            "is_owner": owner, "is_business_owner": bo, "last_login_at": last,
            "email": "zz-not-printed@example.invalid", "id": "zz-not-printed"}


def test_the_content_desk_preset_matches_its_exact_roles():
    desk = PRESETS[3]
    assert check.holds(desk, _acct("content", "custom_content_writer", "custom_b2b_desk"))
    assert not check.holds(desk, _acct("content_lead", "custom_content", "custom_b2b_desk"))     # publishes
    assert not check.holds(desk, _acct("content", "custom_content_writer", "sales"))        # sees bills
    assert not check.holds(desk, _acct("content", "custom_content_writer", "custom_b2b_desk", ["ops"]))
    assert not check.holds(desk, _acct("content", "custom_content_writer", None))


def test_content_only_needs_no_booking_grant_and_additive_presets_accept_their_keep_lists():
    assert check.holds(PRESETS[2], _acct("content_lead"))
    assert not check.holds(PRESETS[2], _acct("content_lead", booking="sales"))
    assert check.holds(PRESETS[4], _acct("content_lead", booking="contracting"))
    assert not check.holds(PRESETS[4], _acct("finance", booking="contracting"))


def test_summary_is_counts_only_and_leaves_e2e_out():
    accounts = [
        _acct("admin", booking="admin", crm=["platform_admin"], owner=True, last=NOW - timedelta(days=1)),
        _acct("admin", booking="admin", bo=True, last=NOW - timedelta(days=2)),
        _acct("admin", booking="admin", last=NOW - timedelta(days=50)),
        _acct("content", "custom_content_writer", "custom_b2b_desk"),
        _acct("content", e2e=True),
        _acct("support"),
    ]
    out = check.summarize(PRESETS, accounts, now=NOW)
    assert out["active_people"] == 5 and out["e2e_identities"] == 1
    assert out["presets"] == {"platform_owner": 1, "business_owner": 3, "content_ops": 0, "content_b2b_desk": 1,
                              "pricing_team": 3}   # additive: an admin already holds what it gives
    assert out["no_preset"] == 1
    assert (out["owners"], out["business_owner_marked"], out["admins"]) == (1, 1, 3)
    assert (out["admins_signed_in_30d"], out["admins_idle_30d"], out["admins_never_signed_in"]) == (2, 1, 0)
    assert out["never_signed_in"] == 2
    text = json.dumps(out)
    assert "zz-not-printed" not in text and "@" not in text


def test_the_queries_read_only_the_staff_tables_and_never_select_a_name_or_email():
    assert "staff_role_preset" in check.PRESETS_SQL and "NOT archived" in check.PRESETS_SQL
    sql = check.ACCOUNTS_SQL.lower()
    assert "u.is_active" in sql
    for column in ("display_name", "username", "u.email,", "cognito_sub", "password_hash"):
        assert column not in sql, column
    for verb in ("insert", "update", "delete"):
        assert verb not in sql and verb not in check.PRESETS_SQL.lower()


def test_a_retired_booking_role_counts_as_no_grant():
    """A Booking grant holding a retired role (content_creator) is no grant, as api/services/staff_presets.py treats it:
    the Content only preset (Booking cleared) still matches, the desk preset does not."""
    only, desk = PRESETS[2], PRESETS[3]
    acct = _acct("content_lead", booking="content_creator")
    assert check.holds(only, acct)
    assert not check.holds(desk, _acct("content", "custom_content_writer", "content_creator"))
    assert check.summarize(PRESETS, [acct], now=NOW)["no_preset"] == 0


def test_the_retired_roles_match_the_preset_service():
    from api.services.staff_presets import RETIRED_BOOKING_ROLES

    assert check.RETIRED_BOOKING_ROLES == RETIRED_BOOKING_ROLES
