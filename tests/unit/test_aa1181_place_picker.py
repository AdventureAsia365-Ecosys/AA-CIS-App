"""AA-1181 (S299) slice (c) — the catalog place picker of the hand-made tour editor, without a database: the search
and the recognition of catalog places (services/content_workspace/places.py) on a fake pool, the typed places of a
form, the required-list item (a hint while typed places are allowed, required when the setting is off), the two
settings and the route. Invented names and places only."""
import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from api.routers import admin_content_workspace as R
from services.content_workspace import facts as F
from services.content_workspace import places as P
from services.content_workspace import policy
from services.content_workspace import store

LIMITS = policy.Limits(max_days=21, min_inclusions=1, min_exclusions=0, bulk_max=100)
SUPPLIER = {"id": "11111111-1111-4111-8111-111111111111", "status": "active"}
WORDING = {"aa_name": "Zz", "aa_summary": "Zz.", "aa_itineraries": "Day 1 — A\nText.\n\nDay 2 — B\nText."}


class _Pool:
    """acquire() yields a connection whose fetch records the call and answers ``rows`` (or raises ``boom``)."""

    def __init__(self, rows=(), boom=None):
        self.rows, self.boom, self.calls = list(rows), boom, []

    def acquire(self):
        pool = self

        class _Conn:
            def transaction(self):
                @asynccontextmanager
                async def _tx():
                    yield
                return _tx()

            async def fetch(self, sql, *args):
                pool.calls.append((sql, args))
                if pool.boom:
                    raise pool.boom
                return pool.rows

        @asynccontextmanager
        async def _cm():
            yield _Conn()
        return _cm()


def _facts(*days):
    return F.normalize(F.FactsIn(name="Zz Delta", nights=len(days) - 1, inclusions=["Zz boat"], days=[
        {"title": f"Day {i + 1}", "places": list(p), "description": "Zz."} for i, p in enumerate(days)]))


# ── places.py ─────────────────────────────────────────────────────────────────────────────────────────────────────

def test_the_catalog_key_is_accent_case_and_punctuation_blind():
    assert P.key("Hội An") == P.key("hoi-an") == P.key("  HOI AN ") == "hoi an"
    assert P.key("") == "" and P.key(None) == ""


def test_a_search_passes_the_normalised_query_country_and_limit():
    pool = _Pool(rows=[{"id": "d-1", "name": "Quillmoor Falls", "country": "Vietnam", "country_iso2": "VN",
                        "geo_precision": "point", "result_type": None},
                       {"id": "d-2", "name": "Quillmoor Pier", "country": "Laos", "country_iso2": None,
                        "geo_precision": None, "result_type": None}])
    out = asyncio.run(P.search(pool, " Quíllmoor ", country="vn", limit=7))
    assert out == [{"id": "d-1", "name": "Quillmoor Falls", "country": "Vietnam", "country_iso2": "VN",
                    "kind": "place"},
                   {"id": "d-2", "name": "Quillmoor Pier", "country": "Laos", "country_iso2": None, "kind": "place"}]
    sql, args = pool.calls[0]
    assert args == ("%quillmoor%", "quillmoor", "quillmoor%", "VN", 7)
    assert "duplicate_of IS NULL" in sql and "shared.destinations" in sql


@pytest.mark.parametrize("name, precision, result_type, kind", [
    ("Quillmoor Line", "line", None, "route"),
    ("Zorvan to Kelda", "point", None, "route"),
    ("Vessa River", None, None, "route"),
    ("Kelda National Park", "point", None, "area"),
    ("Kelda Uplands", "area", None, "area"),
    ("Zorvan", "point", "city", "place"),
    ("Zorvan", None, None, "place"),
])
def test_a_result_says_whether_it_is_a_place_an_area_or_a_route(name, precision, result_type, kind):
    assert P.kind_of(name, precision, result_type) == kind


def test_a_blank_search_reads_nothing_and_an_unreadable_catalog_is_none():
    pool = _Pool()
    assert asyncio.run(P.search(pool, "  ", country=None, limit=5)) == [] and pool.calls == []
    assert asyncio.run(P.search(_Pool(boom=RuntimeError("no grant")), "zz", country=None, limit=5)) is None
    assert asyncio.run(P.search(None, "zz", country=None, limit=5)) is None


def test_known_maps_the_catalog_keys_of_the_names():
    pool = _Pool(rows=[{"key": "quillmoor", "name": "Quillmoor"}])
    assert asyncio.run(P.known(pool, ["Quillmoor", "quillmoor", "Nowhere Bay", "", None])) == {
        "quillmoor": "Quillmoor"}
    assert pool.calls[0][1] == (["nowhere bay", "quillmoor"],)
    assert asyncio.run(P.known(_Pool(), [])) == {}
    assert asyncio.run(P.known(_Pool(boom=RuntimeError("x")), ["Quillmoor"])) is None


def test_typed_places_by_day_once_each():
    facts = _facts(["Quillmoor", "Nowhere Bay"], ["Ombre Market"], ["nowhere bay", "Quillmoor"])
    assert P.day_places(facts) == ["Quillmoor", "Nowhere Bay", "Ombre Market", "nowhere bay", "Quillmoor"]
    catalog = {"quillmoor": "Quillmoor", "ombre market": "Ombre Market"}
    assert P.typed(facts, catalog) == ([1, 3], ["Nowhere Bay"])
    assert P.typed(facts, None) == ([], [])          # the catalog cannot be read: nothing flagged


# ── the required list ─────────────────────────────────────────────────────────────────────────────────────────────

def _item(facts, **kw):
    items = F.checklist(facts, limits=LIMITS, country_ok=True, supplier=SUPPLIER, wording=WORDING, **kw)
    return next(i for i in items if i["key"] == "day_places_catalog"), items


def test_a_typed_place_is_a_hint_while_typed_places_are_allowed():
    facts = _facts(["Quillmoor"], ["Nowhere Bay"])
    item, items = _item(facts, typed_places=([2], ["Nowhere Bay"]), typed_allowed=True)
    assert item["ok"] is False and item["required"] is False
    assert item["params"] == {"missing": [2], "places": ["Nowhere Bay"]}
    assert F.missing(items) == []


def test_a_typed_place_blocks_the_publish_when_the_setting_is_off():
    facts = _facts(["Quillmoor"], ["Nowhere Bay"])
    item, items = _item(facts, typed_places=([2], ["Nowhere Bay"]), typed_allowed=False)
    assert item["required"] is True and [i["key"] for i in F.missing(items)] == ["day_places_catalog"]
    ok, _ = _item(facts, typed_places=([], []), typed_allowed=False)
    assert ok["ok"] is True
    unknown, _ = _item(facts)                        # not computed (older callers): never blocks
    assert unknown["ok"] is True


def test_place_args_read_the_catalog_and_the_setting():
    facts = _facts(["Quillmoor"], ["Nowhere Bay"])
    pool = _Pool(rows=[{"key": "quillmoor", "name": "Quillmoor"}])

    async def picker():
        return policy.PlacePicker(search_limit=20, typed_allowed=False)
    with patch.object(policy, "place_picker", picker):
        args = asyncio.run(store.place_args(pool, facts))
        down = asyncio.run(store.place_args(_Pool(boom=RuntimeError("x")), facts))
    assert args == {"typed_places": ([2], ["Nowhere Bay"]), "typed_allowed": False}
    assert down == {"typed_places": ([], []), "typed_allowed": False}


# ── settings and route ────────────────────────────────────────────────────────────────────────────────────────────

def test_the_place_picker_reads_its_two_keys():
    seen = []

    async def aget(key, tenant_id=None):
        seen.append(key)
        return {policy.PLACE_SEARCH_LIMIT_KEY: 12, policy.TYPED_PLACES_KEY: False}[key]
    with patch("shared.settings.aget", aget):
        picker = asyncio.run(policy.place_picker())
    assert picker.as_dict() == {"search_limit": 12, "typed_allowed": False}
    assert sorted(seen) == sorted([policy.PLACE_SEARCH_LIMIT_KEY, policy.TYPED_PLACES_KEY])
    assert {policy.PLACE_SEARCH_LIMIT_KEY, policy.TYPED_PLACES_KEY} <= set(policy.KEYS)


def test_the_compiled_defaults_carry_the_two_keys():
    from shared import settings

    assert settings.definition(policy.PLACE_SEARCH_LIMIT_KEY).default_value == 20
    assert settings.definition(policy.TYPED_PLACES_KEY).default_value is True


@pytest.mark.parametrize("asked,cap,expected", [(None, 20, 20), (5, 20, 5), (200, 20, 20)])
def test_the_route_caps_the_search_at_the_setting(asked, cap, expected):
    seen = {}

    async def search(pool, q, *, country, limit):
        seen.update(q=q, country=country, limit=limit)
        return [{"id": "d-1", "name": "Quillmoor", "country": "Vietnam", "country_iso2": "VN"}]

    async def picker():
        return policy.PlacePicker(search_limit=cap, typed_allowed=True)
    req = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(pool=object())))
    with patch.object(P, "search", search), patch.object(policy, "place_picker", picker):
        out = asyncio.run(R.search_places(req, q="quill", country="VN", limit=asked))
    assert seen == {"q": "quill", "country": "VN", "limit": expected}
    assert out["available"] is True and out["limit"] == cap and out["items"][0]["name"] == "Quillmoor"


def test_the_route_says_when_the_catalog_cannot_be_read():
    async def search(*_a, **_k):
        return None

    async def picker():
        return policy.PlacePicker(search_limit=20, typed_allowed=True)
    req = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(pool=object())))
    with patch.object(P, "search", search), patch.object(policy, "place_picker", picker):
        out = asyncio.run(R.search_places(req, q="zz", country=None, limit=None))
    assert out == {"available": False, "items": [], "limit": 20}
