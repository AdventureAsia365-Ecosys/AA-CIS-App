"""AA-1436 slice 1 — the read-only tour workspace: the one-tour data coverage rules, the response shape for a
synthetic tour, and who may read it. No database (the SQL runs in tests/integration/test_aa1436_tour_workspace_db.py).
Names and places are invented."""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest

import api.services.data_coverage.build as b
from api.services import tour_workspace as TW
from api.services.data_coverage import registry as reg
from api.services.data_coverage import tour as T
from api.services.data_coverage.defs import LIVE

_SECRET = "aa1436-test-secret"
KEY = "6b0f4c1e-1436-4a00-9000-00000000aa01"


# ── the one-tour reading is the page's own statement ─────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("name", sorted(T.TOUR_SOURCES))
def test_one_tour_statement_is_the_page_statement_narrowed_to_one_key(name):
    sql, extra = T.TOUR_SOURCES[name]
    n = 2 + len(extra)
    narrowed = T.one_tour(sql, n)
    assert narrowed != sql
    assert narrowed.replace(T.live_one(n), LIVE) == sql          # nothing else changed
    assert f"AND rt.source_key = ${n})" in narrowed
    assert f"${n + 1}" not in narrowed


def test_one_tour_refuses_a_statement_without_the_live_rule():
    with pytest.raises(ValueError):
        T.one_tour("SELECT 1", 2)


def test_tour_rows_are_page_rows_that_count_live_tours_of_the_tour_sources():
    ids = {r.id for r in reg.ROWS}
    assert set(T.TOUR_ROW_IDS) <= ids
    assert {r.id for r in T.ROWS} == set(T.TOUR_ROW_IDS)
    for r in T.ROWS:
        assert r.unit == "tours", r.id
        assert set(r.sources) <= set(T.TOUR_SOURCES), r.id
        assert r.polarity in ("coverage", "defect"), r.id
        assert T.TOUR_LABELS[r.id].strip(), r.id
    assert set(T.TOUR_LABELS) == set(T.TOUR_ROW_IDS)


# ── three sample tours: the per-tour lists add up to the page ────────────────────────────────────────────────────────
def _ok(values: dict) -> dict:
    return {"status": "ok", "reason": None, "timing_ms": 1, "tier": "fast", "values": values}


def _tour_sources(*, atoms: int, seo: bool, photo: bool, built: bool, served: bool, quality: bool,
                  waiting: bool) -> dict:
    """The eight sources of one live tour, as the narrowed statements answer (0 / 1 counts)."""
    return {
        "master": _ok({"live": 1, "writer_v2": 1, "kept_live": 0, "with_quality_score": int(quality),
                       "newer_waiting_review": int(waiting), "newer_rejected": 0, "content_embedding": 0}),
        "seo": _ok({"live": 1, "with_row": int(seo), "fresh_ideas_v3": int(seo), "with_paa": 0}),
        "atoms": _ok({"live": 1, "with_atoms": int(atoms > 0), "empty_marker_only": 0, "atoms": atoms,
                      "place_atoms": atoms, "atoms_older_than_master": 0}),
        "rank": _ok({"with_segment": int(atoms > 0), "with_ranking": int(atoms > 0), "markets": 2,
                     "markets_researched": 2}),
        "route": _ok({"live": 1, "with_route": 0, "current_routes": 4, "current_routes_with_hub": 1}),
        "geo": _ok({"built": int(built), "with_served_component": int(served),
                    "built_not_served": int(built and not served), "in_current_graph": int(built),
                    "components": 3, "components_no_destination": 0, "components_on_inactive_atoms": 0}),
        "card": _ok({"place_atoms": atoms, "linked": 0, "no_row": 0, "awaiting_draft": 0, "tours_with_a_card": 0}),
        "photo": _ok({"live": 1, "with_photo": int(photo), "served_destinations": 0, "dest_with_photo": 0,
                      "photos": 10, "unmatched": 0}),
    }


SAMPLES = {
    "tour-a": _tour_sources(atoms=12, seo=True, photo=True, built=True, served=True, quality=True, waiting=False),
    "tour-b": _tour_sources(atoms=0, seo=False, photo=False, built=False, served=False, quality=False, waiting=True),
    "tour-c": _tour_sources(atoms=5, seo=True, photo=False, built=True, served=False, quality=True, waiting=False),
}
PER_TOUR_FIELDS = {
    "master": ("live", "writer_v2", "kept_live", "with_quality_score", "newer_waiting_review", "newer_rejected"),
    "seo": ("live", "with_row", "fresh_ideas_v3", "with_paa"),
    "atoms": ("live", "with_atoms", "empty_marker_only", "atoms_older_than_master"),
    "rank": ("with_segment", "with_ranking"),
    "route": ("live", "with_route"),
    "geo": ("built", "with_served_component", "built_not_served", "in_current_graph"),
    "card": ("tours_with_a_card",),
    "photo": ("live", "with_photo"),
}


def _page_sources() -> dict:
    """The page's sources over the same three tours: each per-tour count summed."""
    out = {}
    for src, fields in PER_TOUR_FIELDS.items():
        values = dict(SAMPLES["tour-a"][src]["values"])
        for f in fields:
            values[f] = sum(s[src]["values"][f] for s in SAMPLES.values())
        out[src] = _ok(values)
    return out


def test_missing_of_three_sample_tours_adds_up_to_the_page():
    page = {r.id: b.evaluate(r, _page_sources(), {"fast": "2026-12-20T00:00:00+00:00"}) for r in T.ROWS}
    per_tour = [T.gaps_of(s, "2026-12-20T00:00:00+00:00") for s in SAMPLES.values()]
    for rid in T.TOUR_ROW_IDS:
        total = sum(next(r for r in g["rows"] if r["id"] == rid)["missing"] for g in per_tour)
        assert total == page[rid]["missing"], rid


def test_missing_list_of_a_sample_tour():
    g = T.gaps_of(SAMPLES["tour-b"])
    ids = {i["id"] for i in g["items"]}
    assert g["live"] is True
    assert {"atoms.tours", "seo.with_row", "seo.fresh", "photo.tours", "geo.built", "geo.served",
            "master.quality_score", "master.newer_waiting"} <= ids
    assert "geo.built_not_served" not in ids                # not built: nothing to serve yet
    item = next(i for i in g["items"] if i["id"] == "atoms.tours")
    assert item["label"] == "No atoms" and item["status"] == "gap" and item["drill"]
    assert {i["id"] for i in T.gaps_of(SAMPLES["tour-a"])["items"]} <= {"route.tours", "card.tours", "seo.with_paa"}


def test_a_failed_source_turns_its_rows_na_with_the_reason():
    s = dict(SAMPLES["tour-a"])
    s["geo"] = {"status": "timeout", "reason": "timeout", "timing_ms": 5000, "tier": "fast", "values": {}}
    items = {i["id"]: i for i in T.gaps_of(s)["items"]}
    assert items["geo.built"]["status"] == "na" and "timeout" in items["geo.built"]["reason"]


def test_a_tour_that_is_not_live_has_no_coverage_gap():
    s = {k: _ok({f: 0 for f in v["values"]}) for k, v in SAMPLES["tour-b"].items()}
    g = T.gaps_of(s)
    assert g["live"] is False
    assert [i for i in g["items"] if i["status"] == "gap"] == []


@pytest.mark.asyncio
async def test_tour_sources_bind_the_key_after_the_statement_arguments(monkeypatch):
    seen = []

    async def fake_row(ctx, sql, *args):
        seen.append((sql, args))
        return {}

    monkeypatch.setattr(T, "_cis_row", fake_row)
    out = await T.tour_sources(MagicMock(), KEY)
    assert set(out) == set(T.TOUR_SOURCES) and all(v["status"] == "ok" for v in out.values())
    for sql, args in seen:
        assert args[-1] == KEY and f"rt.source_key = ${len(args)})" in sql


# ── the workspace parts ──────────────────────────────────────────────────────────────────────────────────────────────
def test_state_of():
    assert TW.state_of({"source_status": "active", "lifecycle_stage": "active", "published_id": "p",
                        "master_status": "active"}) == "live"
    assert TW.state_of({"source_status": "active", "published_id": "p", "master_status": "paused"}) == "paused"
    assert TW.state_of({"source_status": "active", "published_id": None}) == "not_published"
    assert TW.state_of({"source_status": "superseded", "published_id": "p", "master_status": "active"}) == "retired"


def test_days_read_the_master_text_first():
    row = {"aa_itineraries": "Day 1 — Arrive in Velmora\nWalk.\n\nDay 2-3 — Lake Orsk\nBoat.",
           "src_itineraries": "Day 1: other"}
    d = TW.days_of(row)
    assert d["source"] == "master" and d["has_text"]
    assert d["days"] == [{"day": 1, "last_day": 1, "title": "Arrive in Velmora"},
                         {"day": 2, "last_day": 3, "title": "Lake Orsk"}]
    assert TW.days_of({"aa_itineraries": None, "src_itineraries": ""}) == {"source": "source", "has_text": False,
                                                                           "days": []}


def test_places_are_bounded_and_counted():
    rows = [{"day_index": 1, "name": f"Place {i}", "activity": "visit", "destination_id": None if i % 2 else "d",
             "place_card_id": None} for i in range(TW.PLACES_CAP + 5)]
    p = TW.places_of(rows, {"status": "ok", "built_at": None})
    assert p["count"] == TW.PLACES_CAP and p["capped"] and p["build_status"] == "ok"
    assert p["without_card"] == TW.PLACES_CAP and p["unlinked"] == TW.PLACES_CAP // 2


def test_extra_gaps_reuse_the_reference_price_status_and_the_booking_reads():
    prices = {"reference": {"available": True, "status": "suggested"}, "from_price": None,
              "booking": {"available": True, "plans": 1, "sellable": 0}}
    ids = [i["id"] for i in TW.extra_gaps(prices, {"available": True, "supplier": None}, {"state": "live"})]
    assert ids == ["reference_price.suggested", "booking.no_from_price", "supplier.not_linked"]
    hidden = {"reference": {"available": False, "reason": "hidden"}, "from_price": {"amount": 1},
              "booking": {"available": True, "plans": 1}}
    assert TW.extra_gaps(hidden, {"available": True, "supplier": {"id": "s"}}, {"state": "live"}) == []


# ── API shape for a synthetic tour ───────────────────────────────────────────────────────────────────────────────────
SYNTH_ROW = {
    "tour_id": "6b0f4c1e-1436-4a00-9000-00000000aa02", "source_key": KEY, "src_name": "Velmora Lakes Trek",
    "src_subtitle": None, "country": "Testland", "country_iso2": "TL", "duration": "3 days", "group_size": "2-8",
    "best_time_to_go": None, "period": "All year", "provider": "Orsk Trails", "supplier_id": None, "sku": "VLT-3",
    "source_status": "active", "lifecycle_stage": "active", "entry_origin": "upload",
    "src_itineraries": "Day 1 — Velmora\nWalk.", "price_raw": "USD 300 per person", "ingest_at": None,
    "source_version": 1, "published_id": "p-1", "aa_name": "Velmora Lakes Trek", "aa_subtitle": "Three lakes",
    "master_status": "active", "published_at": None, "quality_score": None, "human_lock_at": None,
    "aa_itineraries": "Day 1 — Velmora\nWalk.\n\nDay 2 — Orsk\nBoat.\n\nDay 3 — Return\nDrive.",
    "master_updated_at": None,
}


class _Conn:
    def __init__(self, row):
        self.row = row

    async def fetchrow(self, sql, *args):
        if sql is TW.TOUR_SQL:
            return self.row
        return None

    async def fetch(self, sql, *args):
        if sql is TW.PLACES_SQL:
            return [{"day_index": 1, "name": "Velmora", "activity": "walk", "destination_id": "d1",
                     "place_card_id": None}]
        return []


class _Pool:
    def __init__(self, row):
        self.conn = _Conn(row)

    def acquire(self):
        pool = self

        class _Ctx:
            async def __aenter__(self):
                return pool.conn

            async def __aexit__(self, *a):
                return False
        return _Ctx()


@pytest.fixture
def stubs(monkeypatch):
    from services.content_workspace import impact as IM
    from services.content_workspace import store as CW
    from services.photos import tour_cover as TC
    from services.reference_price import store as RP

    monkeypatch.setattr(TC, "describe", AsyncMock(return_value={
        "tour_id": SYNTH_ROW["tour_id"], "name": "x", "country": "x", "hand_made": False, "chosen_photo_id": None,
        "cover": None, "photos": []}))
    monkeypatch.setattr(RP, "one_row", AsyncMock(return_value={"source_key": KEY, "price_raw": "USD 300 per person",
                                                                "amount": None}))
    monkeypatch.setattr(IM, "impact", AsyncMock(return_value={
        "tour_id": SYNTH_ROW["tour_id"], "catalog_key": KEY, "state": "live", "tenants": {"count": 0},
        "tripplanner": {}, "booking": {"available": True, "plans": 0, "sellable": 0, "from_price": None}}))
    monkeypatch.setattr(CW, "_from_price", AsyncMock(return_value=None))
    monkeypatch.setattr(T, "tour_gaps", AsyncMock(return_value=T.gaps_of(SAMPLES["tour-b"])))


@pytest.mark.asyncio
async def test_workspace_shape_for_a_synthetic_tour(stubs):
    out = await TW.build_workspace(_Pool(SYNTH_ROW), KEY, reference_price_read=True)
    assert set(out) == {"summary", "days", "places", "photos", "prices", "supplier", "channels", "history",
                        "missing"}
    s = out["summary"]
    assert s["catalog_key"] == KEY and s["state"] == "live" and s["name"] == "Velmora Lakes Trek"
    assert s["best_time_to_go"] == "All year"
    assert [d["day"] for d in out["days"]["days"]] == [1, 2, 3]
    assert out["places"]["available"] and out["places"]["count"] == 1 and out["places"]["without_card"] == 1
    assert out["photos"] == {"available": True, "count": 0, "chosen_photo_id": None, "cover": None, "items": []}
    assert out["prices"]["reference"]["available"] and out["prices"]["reference"]["status"] == "suggested"
    assert out["supplier"] == {"available": True, "supplier": None, "provider_text": "Orsk Trails"}
    assert out["history"] == {"available": True, "versions": [], "reviews": [], "lifecycle": [],
                              "waiting": {"available": True, "reviews": [], "draft": None}}
    ids = [i["id"] for i in out["missing"]["items"]]
    assert "atoms.tours" in ids and "reference_price.suggested" in ids and "booking.no_trip_plan" in ids
    assert "supplier.not_linked" in ids


@pytest.mark.asyncio
async def test_reference_price_is_hidden_without_the_capability(stubs):
    out = await TW.build_workspace(_Pool(SYNTH_ROW), KEY, reference_price_read=False)
    assert out["prices"]["reference"] == {"available": False, "reason": "hidden", "needs": "reference_price.read"}
    assert not [i for i in out["missing"]["items"] if i["id"].startswith("reference_price.")]


@pytest.mark.asyncio
async def test_one_unreadable_part_does_not_blank_the_page(stubs, monkeypatch):
    from services.photos import tour_cover as TC

    monkeypatch.setattr(TC, "describe", AsyncMock(side_effect=RuntimeError("boom")))
    out = await TW.build_workspace(_Pool(SYNTH_ROW), KEY, reference_price_read=True)
    assert out["photos"] == {"available": False, "reason": "RuntimeError"}
    assert out["summary"]["catalog_key"] == KEY


@pytest.mark.asyncio
@pytest.mark.parametrize("key", ["", " ", "x" * 65])
async def test_a_bad_key_is_not_found(key):
    with pytest.raises(TW.TourNotFound):
        await TW.build_workspace(_Pool(SYNTH_ROW), key, reference_price_read=True)


@pytest.mark.asyncio
async def test_an_unknown_key_is_not_found():
    with pytest.raises(TW.TourNotFound):
        await TW.build_workspace(_Pool(None), KEY, reference_price_read=True)


# ── who may read it ──────────────────────────────────────────────────────────────────────────────────────────────────
@pytest.fixture
def client(monkeypatch):
    from fastapi.testclient import TestClient

    from api.main import app
    from api.routers import admin, admin_tour_workspace

    monkeypatch.setattr(admin, "ADMIN_SECRET", _SECRET)
    monkeypatch.setattr(app.state, "pool", MagicMock(), raising=False)
    build = AsyncMock(return_value={"summary": {"catalog_key": KEY}})
    monkeypatch.setattr(admin_tour_workspace.TW, "build_workspace", build)
    c = TestClient(app)
    c.build = build
    return c


# every role in ROLE_PERMS: the tour editor's readers (content.read) get in, the others are refused
ROLE_STATUS = [("admin", 200, True), ("content_lead", 200, True), ("content", 200, True), ("viewer", 200, False),
               ("tenant_qa", 200, False), ("ai_ops", 200, False), ("customer_success", 403, None),
               ("support", 403, None), ("finance", 403, None)]


@pytest.mark.parametrize("role,status,ref", ROLE_STATUS, ids=[r[0] for r in ROLE_STATUS])
def test_role_gating(client, role, status, ref):
    headers = {"X-Admin-Secret": _SECRET, "x-admin-user-id": "aa1436", "x-admin-role": role}
    resp = client.get(f"/admin/tour-workspace/{KEY}", headers=headers)
    assert resp.status_code == status, resp.text
    if status == 200:
        assert client.build.await_args.kwargs["reference_price_read"] is ref
    else:
        client.build.assert_not_awaited()


def test_every_staff_role_is_in_the_gating_table():
    from api.core.staff_authz import ROLE_PERMS

    assert {r[0] for r in ROLE_STATUS} == set(ROLE_PERMS)


def test_the_route_needs_the_secret(client):
    assert client.get(f"/admin/tour-workspace/{KEY}", headers={"x-admin-role": "admin"}).status_code in (401, 403)


def test_an_unknown_tour_is_404(client):
    client.build.side_effect = TW.TourNotFound(KEY)
    resp = client.get(f"/admin/tour-workspace/{KEY}", headers={"X-Admin-Secret": _SECRET, "x-admin-role": "admin",
                                                               "x-admin-user-id": "aa1436"})
    assert resp.status_code == 404


def test_gated_like_the_tour_editor_reads():
    """No POLICY entry, like GET /admin/tours/{tour_id}/detail: an unlisted GET needs content.read (OPEN_READ)."""
    from api.core.staff_authz import CONTENT_READ, OPEN_READ, POLICY

    assert ("GET", "/admin/tour-workspace/{key}") not in POLICY
    assert ("GET", "/admin/tours/{tour_id}/detail") not in POLICY
    assert OPEN_READ == CONTENT_READ
