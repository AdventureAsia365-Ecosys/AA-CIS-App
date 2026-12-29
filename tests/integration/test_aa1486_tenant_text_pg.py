"""AA-1486 — an agency's own text of one tour for the hosted tour page (services/catalog_http/tenant_text.py,
catalog.http.v1 1.8 getTenantTourText), on real Postgres as cis_app (the main pool's role).

Runs on test_aa1372_migration_521's state (404 + 521 applied in one rolled-back transaction). For an agency with the
planner every answer is compared with the row catalog_owner reads from catalog.v_tenant_tour_v1; the agency without a
TripPlanner subscription, which the view leaves out, gets its text too. Invented names only.
"""
import asyncio
import os
import sys

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.insert(0, os.path.dirname(__file__))
import test_aa712_migration_228 as t228  # noqa: E402  (seed helpers only)
import test_aa1094_migration_404 as t404  # noqa: E402
import test_aa1372_migration_521 as t521  # noqa: E402
from test_aa860_migration_245 import rds_like_245  # noqa: E402,F401  (module fixture)
from test_aa990_migration_289 import migration_255  # noqa: E402,F401  (module autouse fixture)

from services.catalog_http import tenant_text  # noqa: E402

cur = t521.cur   # the fixture (pytest collects it from this module's namespace)

# contract field -> view column, where the names differ
_RENAMED = {"duration": "duration_raw"}
_FIELDS = ("source_id", "tour_id", "title", "subtitle", "summary", "highlights", "itinerary_text", "seo_title",
           "seo_meta", "country", "duration")


@pytest.fixture(autouse=True)
def _gate_columns(cur):  # noqa: F811
    """judge_breakdown as on Dev (see test_aa1372_site_state_sql); rolled back with the test."""
    cur.execute(f"ALTER TABLE {t404.TTV} ADD COLUMN IF NOT EXISTS judge_breakdown jsonb")


class _Pool:
    """asyncpg's fetchrow over the test transaction, as cis_app."""

    def __init__(self, c):
        self.c = c

    async def fetchrow(self, sql, tenant, source_id, key):
        self.c.execute("SET LOCAL ROLE cis_app")
        self.c.execute(f"PREPARE aa1486_text AS {sql}")      # the statement as asyncpg prepares it: $1, $2, $3
        self.c.execute("EXECUTE aa1486_text (%s, %s, %s)", (tenant, source_id, key))
        cols = [d[0] for d in self.c.description]
        (row,) = self.c.fetchall()
        self.c.execute("DEALLOCATE aa1486_text")
        self.c.execute("RESET ROLE")
        return dict(zip(cols, row))


def _read(c, tenant, tour):
    return asyncio.run(tenant_text.read(_Pool(c), tenant, t404._source_id(c, tour)))


def _reason(c, tenant, tour):
    with pytest.raises(tenant_text.NoTenantText) as exc:
        _read(c, tenant, tour)
    return exc.value.reason


def _view(c, tenant, tour):
    rows = t404._as(c, "catalog_owner", f"SELECT *, tour_id::text AS tour_id FROM {t404.VIEW} "
                                        "WHERE tenant_id = %s::uuid AND source_id = %s", tenant,
                    t404._source_id(c, tour))
    return rows[0] if rows else None


def _assert_as_view(c, tenant, tour):
    got, want = _read(c, tenant, tour), _view(c, tenant, tour)
    assert want is not None
    assert {f: got[f] for f in _FIELDS} == {f: want[_RENAMED.get(f, f)] for f in _FIELDS}
    assert got["text_updated_at"] == tenant_text.iso_utc(want["text_updated_at"])
    assert got["ai"]["human_edited"] is want["human_edited"]
    return got


def test_approved_own_edit_and_ai_with_approval_on_and_off(cur):  # noqa: F811
    t404._version(cur, cur.agency, cur.tour_a, n=1, status="approved", age_min=30, qa_status="escalated")
    t521._ai(cur, cur.agency, cur.tour_a, n=2, age_min=5)
    assert _assert_as_view(cur, cur.agency, cur.tour_a)["title"] == "1: invented tenant title"
    t404._version(cur, cur.agency, cur.tour_a, n=3, status="pending", edit_source="tenant_edit", qa_status="pending",
                  age_min=10)
    assert _assert_as_view(cur, cur.agency, cur.tour_a)["title"] == "3: invented tenant title"

    t521._ai(cur, cur.agency, cur.tour_b, n=1)
    assert _view(cur, cur.agency, cur.tour_b) is None
    assert _reason(cur, cur.agency, cur.tour_b) == "no_agency_text"        # approval on: the default
    t521._value(cur, False, tenant=cur.other)
    assert _reason(cur, cur.agency, cur.tour_b) == "no_agency_text"        # another agency's value does not leak
    t521._value(cur, False, tenant=cur.agency)
    assert _assert_as_view(cur, cur.agency, cur.tour_b)["ai"]["human_edited"] is False


@pytest.mark.parametrize("status,qa_status", [
    ("needs_review", "passed"), ("rejected", "passed"), ("failed", "failed"), ("pending", "pending"),
    ("ai_generated", "escalated"),
])
def test_text_that_is_not_publishable_is_no_agency_text(cur, status, qa_status):  # noqa: F811
    t521._value(cur, False, tenant=cur.agency)      # even for an agency that asks for no approval
    t404._version(cur, cur.agency, cur.tour_a, n=1, status=status, qa_status=qa_status)
    assert _view(cur, cur.agency, cur.tour_a) is None
    assert _reason(cur, cur.agency, cur.tour_a) == "no_agency_text"


def test_two_agencies_never_read_each_other(cur):  # noqa: F811
    t404._version(cur, cur.agency, cur.tour_a, n=1, status="approved", text={"name": "Invented Quillmere title"})
    assert _reason(cur, cur.other, cur.tour_a) == "no_agency_text"
    t404._version(cur, cur.other, cur.tour_a, n=1, status="approved", text={"name": "Invented Ottervale title"})
    assert _assert_as_view(cur, cur.agency, cur.tour_a)["title"] == "Invented Quillmere title"
    assert _assert_as_view(cur, cur.other, cur.tour_a)["title"] == "Invented Ottervale title"


def test_no_planner_subscription_is_needed_but_the_account_is(cur):  # noqa: F811
    no_tp = t404._tenant(cur, "Brindle Paths (invented)", tripplanner=False)
    t404._version(cur, no_tp, cur.tour_a, n=1, status="approved")
    assert _view(cur, no_tp, cur.tour_a) is None
    got = _read(cur, no_tp, cur.tour_a)
    assert got["title"] == "1: invented tenant title" and got["tenant_id"] == no_tp and got["country"] == "Laos"
    for tenant in (t404._tenant(cur, "Saltmarsh Routes (invented)", status="suspended"),
                   t404._tenant(cur, "Inner Desk (invented)", kind="internal")):
        t404._version(cur, tenant, cur.tour_a, n=1, status="approved")
        assert _reason(cur, tenant, cur.tour_a) == "tenant_not_in_service"
    assert _reason(cur, "7c1d5a52-0f7e-4a5e-9a39-0d6f1b2c3e41", cur.tour_a) == "tenant_not_in_service"


def test_paused_retired_synthetic_and_unknown_tours_are_not_served(cur):  # noqa: F811
    paused, _ = t228._tour(cur, name="Invented Paused Walk zz1486", country="Laos", master_status="inactive")
    synthetic, _ = t228._tour(cur, name="SYNTHETIC invented walk zz1486", country="Laos")
    for tour in (paused, synthetic, cur.tour_a):
        t404._version(cur, cur.agency, tour, n=1, status="approved")
    cur.execute("UPDATE silver_aa_internal.raw_tours SET source_status = 'trashed' WHERE tour_id = %s::uuid",
                (cur.tour_a,))
    for tour in (paused, synthetic, cur.tour_a):
        assert _reason(cur, cur.agency, tour) == "tour_not_served"
    with pytest.raises(tenant_text.NoTenantText) as exc:
        asyncio.run(tenant_text.read(_Pool(cur), cur.agency, "invented-never-served"))
    assert exc.value.reason == "tour_not_served"


@pytest.mark.parametrize("text", [
    {"name": "  ", "subtitle": "", "summary": " Invented summary ", "highlights": "not a list"},
    {"name": "Invented", "itineraries": [
        {"day": 1, "title": "Arrive", "body": "Invented first day."},
        {"day": 2, "title": None, "body": "", "description": "Invented second day."},
        {"title": "Invented day without a number", "body": "Invented."}, "a stray string"]},
    {"name": "Invented", "itineraries": ["Invented line one", 4, "Invented line two"]},
    {"name": "Invented", "itineraries": {"day": 1, "body": "an object, not a list"}, "highlights": []},
    {"name": "Invented", "itineraries": "  Day 1 — Arrive\nInvented day.\n ", "seo_title": " ", "seo_meta": "Meta"},
], ids=["blank title is AA's", "day list", "lines", "object itinerary", "string itinerary"])
def test_the_fields_read_as_in_the_view(cur, text):  # noqa: F811
    t404._version(cur, cur.agency, cur.tour_a, n=1, status="approved", text=text)
    got = _assert_as_view(cur, cur.agency, cur.tour_a)
    assert got["title"]


def test_a_tour_nobody_names_has_no_text(cur):  # noqa: F811
    t404._version(cur, cur.agency, cur.tour_a, n=1, status="approved", text={"name": " ", "summary": "Invented."})
    cur.execute("UPDATE gold_aa_internal.published_tours SET aa_name = ' ' WHERE tour_id = %s::uuid", (cur.tour_a,))
    assert _reason(cur, cur.agency, cur.tour_a) == "no_agency_text"


def test_the_text_follows_the_key_across_a_source_reupload(cur):  # noqa: F811
    t404._version(cur, cur.agency, cur.tour_a, n=1, status="approved")
    cur.execute("UPDATE silver_aa_internal.raw_tours SET source_status = 'superseded' WHERE tour_id = %s::uuid",
                (cur.tour_a,))
    new_tour, _ = t228._tour(cur, name="Invented Ridge Trek v2", country="Laos", group=cur.group_a)
    assert _assert_as_view(cur, cur.agency, cur.tour_a)["tour_id"] == new_tour
