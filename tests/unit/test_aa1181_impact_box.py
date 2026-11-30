"""AA-1181 (S299) slice (e) — the impact box of the hand-made tour editor, without a database: the agencies, TripPlanner
pages and Booking trip plans a publish reaches (services/content_workspace/impact.py) on fake rows, the names kept to
the caller's tenant scope, each part failing soft on its own, the SQL reading only contract views of Booking, and the
route (content.read, 404 for an unknown or malformed id, scope unreadable = counts only). Invented names only."""
import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from fastapi import HTTPException

from api.core.staff_authz import POLICY, ROLE_PERMS, denial_reason, principal_from_role
from api.routers import admin_content_workspace as R
from services.content_workspace import impact as IM

TOUR = "11111111-1111-4111-8111-111111111111"
KEY = TOUR
A, B, C, D = (f"aa118100-0000-4000-8000-00000000000{i}" for i in range(1, 5))
WHEN = datetime(2026, 11, 20, tzinfo=timezone.utc)


def _tour(**over):
    row = {"tour_id": TOUR, "catalog_key": KEY, "source_status": "active", "deleted_at": None,
           "master_status": "active", "master_deleted_at": None}
    row.update(over)
    return row


def _agency(tid, name, *, own=False, servable=True, in_service=True, versions=1):
    return {"tenant_id": tid, "name": name, "slug": name.lower().replace(" ", "-"), "kind": "agency",
            "account_status": "active" if in_service else "suspended", "versions": versions,
            "last_version_at": WHEN, "own_text": own, "servable": servable, "in_service": in_service}


AGENCIES = [_agency(A, "Zephyr Trails", own=True), _agency(B, "Quillmoor Travel"),
            _agency(C, "Ombre Journeys", servable=False), _agency(D, "Fennel Tours", in_service=False)]
SWITCHES = [{"tenant_id": A, "subscribed": True, "hosted": True}, {"tenant_id": B, "subscribed": True, "hosted": False},
            {"tenant_id": C, "subscribed": True, "hosted": True}, {"tenant_id": D, "subscribed": True, "hosted": True}]


class _Pool:
    """Answers each SQL constant of impact.py from ``answers`` (an Exception value raises: that part fails)."""

    def __init__(self, answers):
        self.answers, self.calls = answers, []

    def _answer(self, sql, args):
        self.calls.append((sql, args))
        for marker, value in self.answers.items():
            if marker in sql:
                if isinstance(value, Exception):
                    raise value
                return value
        raise AssertionError(f"unexpected SQL: {sql[:80]}")

    def acquire(self):
        pool = self

        class _Conn:
            def transaction(self):
                @asynccontextmanager
                async def _tx():
                    yield
                return _tx()

            async def fetchrow(self, sql, *args):
                return pool._answer(sql, args)

            async def fetch(self, sql, *args):
                return pool._answer(sql, args)

            async def fetchval(self, sql, *args):
                return pool._answer(sql, args)

        @asynccontextmanager
        async def _cm():
            yield _Conn()
        return _cm()


def _answers(**over):
    base = {"LEFT JOIN gold_aa_internal.published_tours pt ON pt.tour_id = rt.tour_id": _tour(),
            "AS served": True, "WITH v AS": AGENCIES, "tenant_subscription": SWITCHES,
            "v_ops_trip_plan_keys": {"plans": 3, "sellable": 2}, "v_from_prices": True}
    base.update(over)
    return base


def _run(answers, visible=None):
    pool = _Pool(answers)
    return asyncio.run(IM.impact(pool, TOUR, visible=visible)), pool


# ── the counts ────────────────────────────────────────────────────────────────────────────────────────────────────

def test_a_live_tour_lists_its_agencies_tripplanner_sites_and_booking_plans():
    out, pool = _run(_answers())
    assert out["state"] == "live" and out["catalog_key"] == KEY
    t = out["tenants"]
    assert t["available"] and t["count"] == 4 and t["own_text"] == 1 and t["hidden"] == 0
    assert [i["name"] for i in t["items"]] == ["Zephyr Trails", "Quillmoor Travel", "Ombre Journeys", "Fennel Tours"]
    assert t["items"][0]["last_version_at"] == WHEN.isoformat() and t["items"][0]["own_text"] is True
    tp = out["tripplanner"]
    # Ombre: no servable text; Fennel: not in service -> their sites do not show the tour (v_tenant_tour_v1 rule)
    assert tp["available"] and tp["aa_page"] == "updates" and tp["basis"] == "cis_catalog"
    assert tp["agency_pages"] == 2 and tp["agency_pages_live"] == 1
    assert [(i["name"], i["site_live"]) for i in tp["items"]] == [("Zephyr Trails", True), ("Quillmoor Travel", False)]
    assert out["booking"] == {"available": True, "plans": 3, "sellable": 2, "from_price": True}
    # every read is keyed by the catalog key; the switches are read for the agencies found only
    keyed = [args for sql, args in pool.calls if "tenant_subscription" not in sql and "$1::uuid" not in sql]
    assert keyed and all(args == (KEY,) for args in keyed)
    assert [args for sql, args in pool.calls if "tenant_subscription" in sql] == [([A, B, C, D],)]


def test_a_tour_never_published_appears_on_publish_and_reaches_no_agency_yet():
    out, pool = _run(_answers(**{"LEFT JOIN gold_aa_internal.published_tours pt ON pt.tour_id = rt.tour_id":
                                 _tour(master_status=None), "AS served": False, "WITH v AS": [],
                                 "v_ops_trip_plan_keys": {"plans": 0, "sellable": 0}, "v_from_prices": False}))
    assert out["state"] == "draft" and out["tripplanner"]["aa_page"] == "appears"
    assert out["tenants"]["count"] == 0 and out["tripplanner"]["agency_pages"] == 0
    assert out["booking"] == {"available": True, "plans": 0, "sellable": 0, "from_price": False}
    assert not [sql for sql, _ in pool.calls if "tenant_subscription" in sql]    # no agency: no switch read


def test_no_agency_site_shows_a_tour_that_is_not_served():
    out, _ = _run(_answers(**{"LEFT JOIN gold_aa_internal.published_tours pt ON pt.tour_id = rt.tour_id":
                              _tour(master_status="inactive"), "AS served": False}))
    assert out["state"] == "paused" and out["tripplanner"]["aa_page"] == "hidden"
    assert out["tripplanner"]["agency_pages"] == 0 and out["tenants"]["count"] == 4


@pytest.mark.parametrize("row,state", [(_tour(source_status="superseded"), "retired"),
                                       (_tour(deleted_at=WHEN), "retired"), (_tour(master_deleted_at=WHEN), "paused")])
def test_states(row, state):
    assert IM._state(row) == state


def test_an_agency_without_a_tripplanner_subscription_has_no_site():
    switches = [dict(s, subscribed=False) if s["tenant_id"] == A else s for s in SWITCHES]
    out, _ = _run(_answers(tenant_subscription=switches))
    assert [i["name"] for i in out["tripplanner"]["items"]] == ["Quillmoor Travel"]


# ── names within the caller's tenant scope ────────────────────────────────────────────────────────────────────────

def test_names_only_for_tenants_in_scope_the_rest_counted_as_hidden():
    out, _ = _run(_answers(), visible=frozenset({B}))
    assert out["tenants"]["count"] == 4 and out["tenants"]["hidden"] == 3
    assert [i["tenant_id"] for i in out["tenants"]["items"]] == [B]
    assert out["tripplanner"]["agency_pages"] == 2 and out["tripplanner"]["hidden"] == 1
    assert [i["tenant_id"] for i in out["tripplanner"]["items"]] == [B]


def test_the_content_role_scope_shows_counts_and_no_agency_name():
    out, _ = _run(_answers(), visible=frozenset({IM.MASTER_TENANT}))
    assert out["tenants"]["items"] == [] and out["tenants"]["hidden"] == 4
    assert out["tripplanner"]["items"] == [] and out["tripplanner"]["agency_pages_live"] == 1


# ── fail soft, part by part ───────────────────────────────────────────────────────────────────────────────────────

def test_booking_not_readable_is_not_available_and_the_rest_still_answers():
    out, _ = _run(_answers(v_ops_trip_plan_keys=RuntimeError('relation "booking.v_ops_trip_plan_keys" does not exist')))
    assert out["booking"] == {"available": False, "plans": 0, "sellable": 0, "from_price": None}
    assert out["tenants"]["available"] and out["tripplanner"]["available"]


def test_a_missing_price_view_leaves_the_plans():
    out, _ = _run(_answers(v_from_prices=RuntimeError("permission denied")))
    assert out["booking"] == {"available": True, "plans": 3, "sellable": 2, "from_price": None}


def test_switches_not_readable_keep_the_agencies():
    out, _ = _run(_answers(tenant_subscription=RuntimeError("v_tenant_entitlement_resolved")))
    assert out["tenants"]["count"] == 4
    assert out["tripplanner"]["available"] is False and out["tripplanner"]["aa_page"] == "updates"


def test_agencies_not_readable_mark_both_agency_parts_unavailable():
    out, _ = _run(_answers(**{"WITH v AS": RuntimeError("boom")}))
    assert out["tenants"] == {"available": False, "count": 0, "own_text": 0, "items": [], "hidden": 0}
    assert out["tripplanner"]["available"] is False and out["booking"]["available"]


def test_served_not_readable_leaves_the_aa_page_hidden_and_agency_sites_unknown():
    out, _ = _run(_answers(**{"AS served": RuntimeError("boom")}))
    assert out["tripplanner"]["aa_page"] == "hidden" and out["tripplanner"]["available"] is False


def test_an_unknown_tour_is_not_found():
    with pytest.raises(IM.TourNotFound):
        _run(_answers(**{"LEFT JOIN gold_aa_internal.published_tours pt ON pt.tour_id = rt.tour_id": None}))


# ── the SQL: contract views only, keyed by the catalog key ────────────────────────────────────────────────────────

def test_booking_is_read_through_its_contract_views_only():
    for sql in (IM.BOOKING_PLANS_SQL, IM.BOOKING_PRICE_SQL):
        assert "source_system = 'cis' AND source_id = $1" in sql
    sql = IM.BOOKING_PLANS_SQL + IM.BOOKING_PRICE_SQL
    assert sql.replace("booking.v_ops_trip_plan_keys", "").replace("booking.v_from_prices", "").count("booking.") == 0
    for other in (IM.TENANTS_SQL, IM.TRIPPLANNER_SQL, IM._SERVED_SQL, IM._TOUR_SQL):
        assert "booking." not in other and "tripplanner." not in other


def test_the_servable_rule_matches_the_tenant_tour_view():
    # catalog.v_tenant_tour_v1 (CIS 404): the view's WHERE + catalog_owner's row policy
    for part in ("v.status = 'approved'", "v.status = 'pending' AND v.edit_source = 'tenant_edit'",
                 "v.status = 'ai_generated' AND v.qa_status = 'passed'", "t.kind <> 'internal'",
                 "t.account_status IN ('trial', 'active', 'past_due')"):
        assert part in IM.TENANTS_SQL
    assert "s.product = 'tripplanner'" in IM.TRIPPLANNER_SQL and "r.feature_key = 'tp.hosted'" in IM.TRIPPLANNER_SQL
    assert "master_status = 'active'" in IM._SERVED_SQL and "source_status = 'active'" in IM._SERVED_SQL


# ── the route ─────────────────────────────────────────────────────────────────────────────────────────────────────

ROUTE = "/admin/content-workspace/tours/{tour_id}/impact"


def test_the_route_is_a_content_read():
    assert ("GET", ROUTE) not in POLICY        # an unlisted GET: content.read (staff_authz OPEN_READ)
    for role in ("admin", "content_lead", "content", "viewer"):
        assert denial_reason(principal_from_role(role), "GET", ROUTE) is None, role
    for role in ("finance", "support"):
        assert "content.read" not in ROLE_PERMS[role]
        assert denial_reason(principal_from_role(role), "GET", ROUTE) is not None, role


def _req():
    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(pool=_Pool({}))))


def test_the_route_passes_the_scope_and_answers():
    seen = {}

    async def scope(request, conn):
        return frozenset({B})

    async def impact(pool, tour_id, *, visible):
        seen.update(tour_id=tour_id, visible=visible)
        return {"tour_id": tour_id}
    with patch.object(R, "tenant_scope_filter", scope), patch.object(IM, "impact", impact):
        assert asyncio.run(R.tour_impact(TOUR, _req())) == {"tour_id": TOUR}
    assert seen == {"tour_id": TOUR, "visible": frozenset({B})}


def test_the_route_shows_no_name_when_the_scope_cannot_be_read():
    seen = {}

    async def scope(request, conn):
        raise HTTPException(status_code=503, detail="Tenant scope is unavailable")

    async def impact(pool, tour_id, *, visible):
        seen["visible"] = visible
        return {}
    with patch.object(R, "tenant_scope_filter", scope), patch.object(IM, "impact", impact):
        asyncio.run(R.tour_impact(TOUR, _req()))
    assert seen["visible"] == frozenset()


@pytest.mark.parametrize("tour_id", ["not-a-uuid", TOUR])
def test_the_route_answers_404_for_a_malformed_or_unknown_tour(tour_id):
    async def scope(request, conn):
        return None

    async def impact(pool, tid, *, visible):
        raise IM.TourNotFound(tid)
    with patch.object(R, "tenant_scope_filter", scope), patch.object(IM, "impact", impact), \
            pytest.raises(HTTPException) as e:
        asyncio.run(R.tour_impact(tour_id, _req()))
    assert e.value.status_code == 404
