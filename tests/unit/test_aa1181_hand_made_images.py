"""AA-1181 (S299) slice (f) — images on hand-made tours, without a database: the picks in the facts form (cover and
photos per day, stored only when set), the cover item of the required list (a hint, required by a setting, flagged when
the photo left the library), the photo library search / describe / save checks of services/content_workspace/images.py
on a fake pool, the three settings and the route (cap, unreadable library, role). Invented names and ids only."""
import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from api.core.staff_authz import POLICY, ROLE_PERMS, denial_reason, principal_from_role
from api.routers import admin_content_workspace as R
from services.content_workspace import facts as F
from services.content_workspace import images as IMG
from services.content_workspace import policy
from services.content_workspace import store

LIMITS = policy.Limits(max_days=21, min_inclusions=1, min_exclusions=0, bulk_max=100)
SUPPLIER = {"id": "11111111-1111-4111-8111-111111111111", "status": "active"}
WORDING = {"aa_name": "Zz", "aa_summary": "Zz.", "aa_itineraries": "Day 1 — A\nText.\n\nDay 2 — B\nText."}
P1, P2, P3 = ("aaaaaaaa-0000-4000-8000-000000000001", "aaaaaaaa-0000-4000-8000-000000000002",
              "aaaaaaaa-0000-4000-8000-000000000003")
RULES = policy.ImagePolicy(cover_required=False, max_day_photos=2, search_limit=24)


class _Pool:
    """acquire() yields a connection whose fetch records the call and answers ``rows`` (or raises ``boom``); the pool
    itself also has fetch (check_picks takes a connection or the pool)."""

    def __init__(self, rows=(), boom=None):
        self.rows, self.boom, self.calls = list(rows), boom, []

    async def fetch(self, sql, *args):
        self.calls.append((sql, args))
        if self.boom:
            raise self.boom
        return self.rows

    def acquire(self):
        pool = self

        class _Conn:
            def transaction(self):
                @asynccontextmanager
                async def _tx():
                    yield
                return _tx()

            async def fetch(self, sql, *args):
                return await pool.fetch(sql, *args)

        @asynccontextmanager
        async def _cm():
            yield _Conn()
        return _cm()


def _rules(**over):
    async def images():
        return policy.ImagePolicy(**{**RULES.as_dict(), **over})
    return patch.object(policy, "images", images)


def _form(cover=None, *day_photos):
    return F.FactsIn(name="Zz Delta", nights=1, inclusions=["Zz boat"], cover_photo=cover, days=[
        {"title": f"Day {i + 1}", "places": ["Quillmoor"], "description": "Zz.", "photos": list(p)}
        for i, p in enumerate(day_photos or ([], []))])


def _lib_row(pid, available=True):
    return {"id": pid, "available": available, "place_label": "Quillmoor pier", "place": "Quillmoor",
            "country": "Vietnam", "credit": "Zz Studio", "width": 1600, "height": 1067}


# ── the facts form ────────────────────────────────────────────────────────────────────────────────────────────────

def test_picks_are_stored_lower_case_once_each_and_only_when_set():
    stored = F.normalize(_form(P1.upper(), [P2, P2.upper(), P3], []))
    assert stored["cover_photo"] == P1
    assert stored["days"][0]["photos"] == [P2, P3]
    assert "photos" not in stored["days"][1]
    bare = F.normalize(_form(None, [], []))
    assert "cover_photo" not in bare and all("photos" not in d for d in bare["days"])   # an older tour compares equal
    assert F.render(stored) == F.render(bare)           # images render into no text column


@pytest.mark.parametrize("cover,photos", [("not-a-uuid", []), (None, ["zz"]), (None, [P1] * (F.DAY_PHOTOS + 1))])
def test_a_malformed_or_oversized_pick_is_refused_by_the_form(cover, photos):
    with pytest.raises(ValidationError):
        _form(cover, photos)


def test_picked_lists_the_cover_then_each_day_once():
    stored = F.normalize(_form(P2, [P1, P2], [P3, P1]))
    assert IMG.picked(stored) == [P2, P1, P3]
    assert IMG.picked({}) == []


# ── the required list ─────────────────────────────────────────────────────────────────────────────────────────────

def _cover_item(facts, **kw):
    items = F.checklist(facts, limits=LIMITS, country_ok=True, supplier=SUPPLIER, wording=WORDING, **kw)
    return next(i for i in items if i["key"] == "cover_image"), items


def test_a_missing_cover_is_a_hint_by_default_and_required_by_the_setting():
    bare = F.normalize(_form(None, [], []))
    hint, items = _cover_item(bare)
    assert hint["ok"] is False and hint["required"] is False and "cover_image" not in {i["key"] for i in
                                                                                      F.missing(items)}
    req, items = _cover_item(bare, cover_required=True)
    assert req["required"] is True and [i["key"] for i in F.missing(items)] == ["cover_image"]
    done, _ = _cover_item(F.normalize(_form(P1, [], [])), cover_required=True, cover_available=True)
    assert done["ok"] is True


def test_a_cover_the_library_no_longer_serves_is_flagged():
    item, _ = _cover_item(F.normalize(_form(P1, [], [])), cover_required=True, cover_available=False)
    assert item["ok"] is False and item["params"] == {"unavailable": True} and "no longer" in item["message"]
    unknown, _ = _cover_item(F.normalize(_form(P1, [], [])), cover_required=True)   # not known: not flagged
    assert unknown["ok"] is True


# ── the photo library ─────────────────────────────────────────────────────────────────────────────────────────────

def test_a_search_passes_the_country_name_the_query_the_day_places_and_the_limit():
    pool = _Pool(rows=[_lib_row(P1)])
    out = asyncio.run(IMG.search(pool, " Quíllmoor ", country="vn", places=["Hội An", "", "Quillmoor"], limit=7))
    sql, args = pool.calls[0]
    assert args == ("Vietnam", "quillmoor", "%quillmoor%", "%quíllmoor%", ["hoi an", "quillmoor"], 7, "Vietnam")
    assert "shared.place_photo" in sql and "status = 'matched'" in sql and "s3_key_large IS NOT NULL" in sql
    assert "DISTINCT ON (COALESCE(p.sha256" in sql                 # one row per file: the canonical copy
    inner, outer = sql.split("SELECT lib.id", 1)
    lib_cte = inner.split("), lib AS (", 1)[1]
    assert "bool_or(" in lib_cte and "p.country" not in lib_cte.split("WHERE", 1)[1]   # canonical across countries
    assert "lib.in_country" in outer                                # then the country filter
    assert out[0]["id"] == P1 and out[0]["credit"] == "Zz Studio" and out[0]["available"] is True
    assert out[0]["path"] == f"/content/photos/{P1}"
    assert out[0]["url_small"].endswith(f"/content/photos/{P1}?size=small")


def test_a_search_without_country_reads_every_country_and_an_unknown_one_reads_nothing():
    pool = _Pool()
    asyncio.run(IMG.search(pool, "", country=None, limit=5))
    assert pool.calls[0][1][:2] == (None, "") and pool.calls[0][1][-1] is None
    unknown = _Pool()
    assert asyncio.run(IMG.search(unknown, "zz", country="QQ", limit=5)) == [] and unknown.calls == []
    assert asyncio.run(IMG.search(_Pool(boom=RuntimeError("no grant")), "zz", country=None, limit=5)) is None
    assert asyncio.run(IMG.search(None, "zz", country=None, limit=5)) is None


def test_the_nearest_photos_follow_the_day_places_in_the_tour_country():
    """S300 (O8): with "only this country" off, the places are still looked up in the tour's country (near_country)
    and the photos nearest to them come after the photos of the places themselves; the item carries distance_km."""
    pool = _Pool(rows=[{**_lib_row(P1), "distance_km": 42}])
    out = asyncio.run(IMG.search(pool, "", country=None, places=["Quillmoor"], limit=5, near_country="th"))
    sql, args = pool.calls[0]
    assert args[0] is None and args[-1] == "Thailand"
    flat = " ".join(sql.split())
    assert "WITH near AS MATERIALIZED" in flat and "d.duplicate_of IS NULL" in flat
    assert "lower(d.country) = lower($7)" in flat and "asin(least(1," in flat
    assert "FROM near n WHERE lib.lat IS NOT NULL" in flat               # least() would turn a NULL into 1
    order = flat.split("ORDER BY", 2)[-1]
    assert order.index("= ANY($5::text[])") < order.index("distance_km NULLS LAST") < order.index("lib.place NULLS")
    assert out[0]["distance_km"] == 42
    asyncio.run(IMG.search(pool, "", country="vn", places=[], limit=5, near_country="QQ"))
    assert pool.calls[1][1][-1] == "Vietnam"                       # an unknown near country falls back to the filter
    assert "distance_km" not in IMG._item(_lib_row(P1))            # describe() rows carry no distance


def test_describe_marks_rejected_and_missing_photos_unavailable():
    pool = _Pool(rows=[_lib_row(P1), _lib_row(P2, available=False)])
    out = asyncio.run(IMG.describe(pool, F.normalize(_form(P1, [P2, P3], []))))
    assert list(out) == [P1, P2, P3]
    assert out[P1]["available"] is True and out[P2]["available"] is False
    assert out[P3]["available"] is False and out[P3]["path"] == f"/content/photos/{P3}"   # gone from the library
    quiet = _Pool()
    assert asyncio.run(IMG.describe(quiet, F.normalize(_form(None, [], [])))) == {} and quiet.calls == []
    assert asyncio.run(IMG.describe(_Pool(boom=RuntimeError("x")), F.normalize(_form(P1, [], [])))) is None


def test_the_cover_availability_and_the_checklist_arguments():
    facts = F.normalize(_form(P1, [], []))
    with _rules(cover_required=True):
        assert asyncio.run(IMG.checklist_args(_Pool(rows=[{"id": P1}]), facts)) == {
            "cover_required": True, "cover_available": True}
        assert asyncio.run(IMG.checklist_args(_Pool(rows=[]), facts))["cover_available"] is False
        assert asyncio.run(IMG.checklist_args(_Pool(boom=RuntimeError("x")), facts))["cover_available"] is None
        assert asyncio.run(IMG.checklist_args(_Pool(), F.normalize(_form(None, [], []))))["cover_available"] is None


# ── the save checks ───────────────────────────────────────────────────────────────────────────────────────────────

def test_a_day_with_more_photos_than_the_setting_is_refused():
    with _rules(max_day_photos=2), pytest.raises(IMG.ImageError) as e:
        asyncio.run(IMG.check_picks(_Pool(), F.normalize(_form(None, [P1], [P1, P2, P3])), {}))
    assert e.value.status == 422 and e.value.code == "too_many_photos"
    assert e.value.extra == {"max_day_photos": 2, "days": [2]}


def test_a_day_over_a_lowered_cap_blocks_only_a_save_that_adds_to_it():
    p4 = "aaaaaaaa-0000-4000-8000-000000000004"
    old = F.normalize(_form(None, [P1, P2, P3], []))     # saved while the cap was higher
    with _rules(max_day_photos=2):
        quiet = _Pool()
        asyncio.run(IMG.check_picks(quiet, F.normalize(_form(P1, [P1, P2, P3], [])), old))   # nothing new
        elsewhere = _Pool(rows=[{"id": p4}])
        asyncio.run(IMG.check_picks(elsewhere, F.normalize(_form(None, [P1, P2, P3], [p4])), old))
        with pytest.raises(IMG.ImageError) as e:
            asyncio.run(IMG.check_picks(_Pool(), F.normalize(_form(None, [P1, P2, P3, p4], [])), old))
    assert quiet.calls == [] and elsewhere.calls[0][1] == ([p4],)    # the crowded day 1 gained nothing: allowed
    assert e.value.code == "too_many_photos" and e.value.extra == {"max_day_photos": 2, "days": [1]}


def test_a_new_photo_must_be_served_by_the_library():
    stored = F.normalize(_form(P1, [P2], []))
    with _rules(), pytest.raises(IMG.ImageError) as e:
        asyncio.run(IMG.check_picks(_Pool(rows=[{"id": P1}]), stored, {}))
    assert e.value.code == "photo_unknown" and e.value.extra == {"photos": [P2]}
    pool = _Pool(rows=[{"id": P1}, {"id": P2}])
    with _rules():
        asyncio.run(IMG.check_picks(pool, stored, {}))
    assert pool.calls[0][1] == ([P1, P2],)


def test_photos_the_tour_already_held_are_not_checked_again():
    old = F.normalize(_form(P1, [P2], []))                # P2 rejected on the Photos page since
    new = F.normalize(_form(P1, [P2], [P3]))
    pool = _Pool(rows=[{"id": P3}])
    with _rules():
        asyncio.run(IMG.check_picks(pool, new, old))
        quiet = _Pool()
        asyncio.run(IMG.check_picks(quiet, old, old))     # nothing new: no read
    assert pool.calls[0][1] == ([P3],) and quiet.calls == []


def test_the_store_turns_an_image_refusal_into_a_workspace_error():
    with _rules(max_day_photos=1), pytest.raises(store.WorkspaceError) as e:
        asyncio.run(store._check_images(_Pool(), F.normalize(_form(None, [P1, P2], [])), {}))
    assert e.value.status == 422 and e.value.code == "too_many_photos" and e.value.detail()["days"] == [1]


def test_the_checklist_arguments_join_places_and_images():
    facts = F.normalize(_form(P1, [], []))

    async def picker():
        return policy.PlacePicker(search_limit=20, typed_allowed=True)
    with _rules(cover_required=True), patch.object(policy, "place_picker", picker):
        args = asyncio.run(store.checklist_args(_Pool(boom=RuntimeError("x")), facts))
    assert args == {"typed_places": ([], []), "typed_allowed": True, "cover_required": True,
                    "cover_available": None}


# ── settings and route ────────────────────────────────────────────────────────────────────────────────────────────

def test_the_image_policy_reads_its_three_keys():
    seen = []
    values = {policy.COVER_REQUIRED_KEY: True, policy.MAX_DAY_PHOTOS_KEY: 4, policy.PHOTO_SEARCH_LIMIT_KEY: 30}

    async def aget(key, tenant_id=None):
        seen.append(key)
        return values[key]
    with patch("shared.settings.aget", aget):
        rules = asyncio.run(policy.images())
    assert rules.as_dict() == {"cover_required": True, "max_day_photos": 4, "search_limit": 30}
    assert sorted(seen) == sorted(values) and set(values) <= set(policy.KEYS)


def test_the_compiled_defaults_carry_the_three_keys():
    from shared import settings

    assert settings.definition(policy.COVER_REQUIRED_KEY).default_value is False
    assert settings.definition(policy.MAX_DAY_PHOTOS_KEY).default_value == 6
    assert settings.definition(policy.PHOTO_SEARCH_LIMIT_KEY).default_value == 24
    assert F.DAY_PHOTOS == settings.definition(policy.MAX_DAY_PHOTOS_KEY).max_value   # the request bound = the top


def _req():
    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(pool=object())))


@pytest.mark.parametrize("asked,cap,expected", [(None, 24, 24), (6, 24, 6), (200, 24, 24)])
def test_the_route_caps_the_search_at_the_setting(asked, cap, expected):
    seen = {}

    async def search(pool, q, *, country, places, limit, near_country=None):
        seen.update(q=q, country=country, places=places, limit=limit)
        return [{"id": P1}]
    with patch.object(IMG, "search", search), _rules(search_limit=cap):
        out = asyncio.run(R.search_photos(_req(), q="quill", country="VN", place=["Quillmoor"], limit=asked))
    assert seen == {"q": "quill", "country": "VN", "places": ["Quillmoor"], "limit": expected}
    assert out == {"available": True, "items": [{"id": P1}], "limit": cap}


def test_the_route_says_when_the_library_cannot_be_read_and_refuses_a_long_place():
    async def search(*_a, **_k):
        return None
    with patch.object(IMG, "search", search), _rules():
        assert asyncio.run(R.search_photos(_req(), q="", country=None, place=[], limit=None)) == {
            "available": False, "items": [], "limit": 24}
        with pytest.raises(HTTPException) as e:
            asyncio.run(R.search_photos(_req(), q="", country=None, place=["z" * 201], limit=None))
    assert e.value.status_code == 422


def test_the_route_is_a_content_read():
    route = "/admin/content-workspace/photos"
    assert ("GET", route) not in POLICY        # an unlisted GET: content.read (staff_authz OPEN_READ)
    for role in ("admin", "content_lead", "content", "viewer"):
        assert denial_reason(principal_from_role(role), "GET", route) is None, role
    for role in ("finance", "support"):
        assert "content.read" not in ROLE_PERMS[role]
        assert denial_reason(principal_from_role(role), "GET", route) is not None, role


def test_the_facts_save_stays_a_content_write():
    # picks are saved with the facts: the same PUT, the same capability
    assert POLICY[("PUT", "/admin/content-workspace/tours/{tour_id}/facts")] is not None
    assert denial_reason(principal_from_role("viewer"), "PUT", "/admin/content-workspace/tours/{tour_id}/facts")
