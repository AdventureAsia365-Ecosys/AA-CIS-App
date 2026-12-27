"""AA-1316 — "Tours missing data": the statements grouped by tour, the counts and filters of the answer, what a failed
source turns into, and who may read it. No database (the SQL and the equality with the tour workspace run in
tests/integration/test_aa1316_tours_missing_db.py). Names and places are invented."""
from __future__ import annotations

import re
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from api.schemas.tours_missing import ToursMissingResponse
from api.services import tour_workspace as TW
from api.services import tours_missing as TM
from api.services.data_coverage import by_tour as BT
from api.services.data_coverage import queries as q
from api.services.data_coverage import tour as T
from services.reference_price import store as RP

_SECRET = "aa1316-test-secret"
AS_OF = "2026-12-27T00:00:00+00:00"


# ── the statements ───────────────────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("name", sorted(set(T.TOUR_SOURCES) - {"photo"}))
def test_a_per_tour_statement_is_the_page_statement_grouped_by_tour(name):
    sql = T.TOUR_SOURCES[name][0]
    column = BT.TOUR_COLUMN[name]
    grouped = BT.by_tour(sql, column)
    assert grouped.endswith(f"\n GROUP BY {column}")
    assert grouped.removesuffix(f"\n GROUP BY {column}").replace(f"{column}::text AS tour_key, ", "", 1) == sql


def test_every_source_has_a_per_tour_reading_and_photo_shares_the_rule():
    assert set(BT.STATEMENTS) == set(T.TOUR_SOURCES)
    assert q.PHOTO_DIRECT in q.PHOTO and q.PHOTO_DIRECT in q.PHOTO_BY_TOUR


@pytest.mark.parametrize("sql", ["SELECT 1", "WITH a AS (x)\nSELECT 1 FROM a\nUNION\nSELECT 2"])
def test_a_statement_of_another_shape_is_refused(sql):
    with pytest.raises(ValueError):
        BT.by_tour(sql, "tour_id")


# ── the answer ───────────────────────────────────────────────────────────────────────────────────────────────────────
def _source(values: dict | None = None, status: str = "ok", reason: str | None = None) -> dict:
    return {"status": status, "reason": reason, "timing_ms": 1, "tier": "fast", "values": values or {}}


def _values(*, seo: int, photo: int, quality: int, kept: int = 0) -> dict[str, dict]:
    return {
        "master": {"live": 1, "writer_v2": 1 - kept, "kept_live": kept, "with_quality_score": quality,
                   "newer_waiting_review": 0, "newer_rejected": 0},
        "seo": {"live": 1, "with_row": seo, "fresh_ideas_v3": seo, "with_paa": 1},
        "atoms": {"live": 1, "with_atoms": 1, "empty_marker_only": 0, "atoms_older_than_master": 0},
        "rank": {"with_segment": 1, "with_ranking": 1},
        "route": {"live": 1, "with_route": 1},
        "geo": {"built": 1, "with_served_component": 1, "built_not_served": 0, "in_current_graph": 1},
        "photo": {"live": 1, "with_photo": photo},
    }


TOURS = {
    "k-a": ("Velmora Lakes", "Orskland", None, _values(seo=1, photo=0, quality=1)),
    "k-b": ("Orsk Ridge", "Orskland", "s-1", _values(seo=0, photo=0, quality=0)),
    "k-c": ("Tamsk Valley", "Corran", "s-1", _values(seo=1, photo=1, quality=1, kept=1)),
    "k-d": ("Ulden Pass", None, "s-1", _values(seo=1, photo=1, quality=1)),
}


def _report(**broken: dict) -> dict:
    """The report over TOURS; ``broken`` replaces a source by name."""
    tours = [{"tour_id": f"t-{k}", "source_key": k, "published_id": "p", "name": n, "country": c, "supplier_id": s,
              "source_status": "active", "lifecycle_stage": "active", "master_status": "active"}
             for k, (n, c, s, _) in TOURS.items()]
    names = [n for n in T.TOUR_SOURCES if n != "card"]
    coverage = {n: _source({f"t-{k}": v[3][n] for k, v in TOURS.items()}) for n in names}
    coverage["card"] = _source({f"t-{k}": {"tours_with_a_card": 1} for k in ("k-a", "k-b", "k-c")})
    extras = {"reference": _source({"k-a": {"available": True, "status": "needs_review"},
                                    "k-b": {"available": True, "status": "missing"},
                                    "k-c": {"available": True, "status": "confirmed"},
                                    "k-d": {"available": True, "status": "parsed"}}),
              "plans": _source({"k-a": 1, "k-c": 2, "k-d": 1}), "from_price": _source({"k-c": True, "k-d": True})}
    for name, source in broken.items():
        (extras if name in extras else coverage)[name] = source
    return {"status": "ok", "as_of": AS_OF, "tours": TM.assemble(tours, coverage, extras, AS_OF)}


def _view(report: dict | None = None, **kw) -> dict:
    out = TM.view(report or _report(), **{"reference_price_read": True, **kw})
    ToursMissingResponse.model_validate(out)
    return out


def _item(out: dict, item_id: str) -> dict:
    return next(i for i in out["items"] if i["id"] == item_id)


def test_countries_and_tours_come_most_gaps_first():
    out = _view()
    assert out["live"] == 4 and out["with_gap"] == 2 and out["as_of"] == AS_OF
    assert [c["country"] for c in out["countries"]] == ["Orskland", "Corran", TM.NO_COUNTRY]
    orsk = out["countries"][0]
    assert (orsk["live"], orsk["with_gap"]) == (2, 2) and orsk["missing"]["photo.tours"] == 2
    rows = out["tours"]["rows"]
    assert [r["catalog_key"] for r in rows] == ["k-b", "k-a", "k-d"]     # k-c misses nothing: not listed
    assert rows[0]["items"] == ["master.quality_score", "seo.with_row", "seo.fresh", "photo.tours",
                                "reference_price.missing", "booking.no_trip_plan"]
    assert rows[1]["items"] == ["photo.tours", "reference_price.needs_review", "booking.no_from_price",
                                "supplier.not_linked"]
    assert orsk["gaps"] == rows[0]["gaps"] + rows[1]["gaps"] == 10


def test_an_info_item_is_listed_but_is_not_a_gap():
    out = _view()
    last = out["tours"]["rows"][-1]
    assert last["items"] == ["card.tours"] and last["gaps"] == 0        # no place card: optional enrichment
    assert _item(out, "card.tours")["kind"] == "info" and _item(out, "card.tours")["missing"] == 1


def test_an_accepted_gap_is_counted_apart_and_not_listed():
    i = _item(_view(), "master.writer_v2")
    assert (i["missing"], i["expected"], i["unknown"]) == (0, 1, 0)


def test_the_filter_of_an_item_with_accepted_gaps_only_still_tells_how_many():
    out = _view(item="master.writer_v2")
    assert out["tours"]["total"] == 0 and out["countries"] == []
    assert _item(out, "master.writer_v2")["expected"] == 1              # the page says it next to the empty list


def test_country_filter_scopes_the_counts_and_the_tours():
    out = _view(country="Orskland")
    assert out["live"] == 2 and out["tours"]["total"] == 2
    assert _item(out, "card.tours")["missing"] == 0
    assert [c["country"] for c in out["countries"]] == ["Orskland", "Corran", TM.NO_COUNTRY]   # to switch country
    assert out["country_names"] == ["Corran", TM.NO_COUNTRY, "Orskland"]
    assert _view(country="Nowhere")["tours"]["total"] == 0


def test_item_filter_lists_the_tours_that_miss_it_and_the_countries_with_one():
    out = _view(item="photo.tours")
    assert {r["catalog_key"] for r in out["tours"]["rows"]} == {"k-a", "k-b"}
    assert [c["country"] for c in out["countries"]] == ["Orskland"]
    with pytest.raises(TM.UnknownItem):
        _view(item="nope")


def test_pages_cut_the_tours_only():
    out = _view(page=2, page_size=2)
    assert out["tours"]["total"] == 3 and [r["catalog_key"] for r in out["tours"]["rows"]] == ["k-d"]
    assert out["live"] == 4


def test_a_page_past_the_end_is_the_last_page():
    out = _view(page=9, page_size=2)["tours"]
    assert (out["page"], out["total"]) == (2, 3) and [r["catalog_key"] for r in out["rows"]] == ["k-d"]
    assert _view(page=2, page_size=3)["tours"]["page"] == 1             # exactly one full page
    empty = _view(page=4, country="Nowhere")["tours"]
    assert (empty["page"], empty["total"], empty["rows"]) == (1, 0, [])


def test_the_reference_price_is_left_out_without_the_capability():
    out = _view(reference_price_read=False)
    assert not [i for i in out["items"] if i["id"].startswith("reference_price.")]
    assert not [i for r in out["tours"]["rows"] for i in r["items"] if i.startswith("reference_price.")]
    assert out["countries"][0]["gaps"] == 8                             # the counts do not tell either
    with pytest.raises(TM.UnknownItem):
        _view(reference_price_read=False, item="reference_price.missing")


# ── fail soft: not known, never 0 ────────────────────────────────────────────────────────────────────────────────────
def test_a_source_that_failed_is_not_known_never_zero():
    out = _view(_report(geo=_source(status="timeout", reason="timeout")))
    for i in ("geo.built", "geo.served", "geo.graph", "geo.built_not_served"):
        item = _item(out, i)
        assert item["missing"] is None and item["unknown"] == 4 and "timeout" in item["reason"], i
        assert out["countries"][0]["missing"][i] is None
    assert _item(out, "photo.tours")["missing"] == 2                    # the others keep their numbers
    assert "geo.built" in out["tours"]["rows"][0]["unknown"]


def test_the_filter_of_an_item_that_could_not_be_read_is_told_by_its_count():
    """No tour can be listed, so the page needs ``missing: null`` of the chosen item to say "not known", not 0 tours."""
    for country in (None, "Orskland"):
        out = _view(_report(geo=_source(status="timeout", reason="timeout")), item="geo.built", country=country)
        assert out["tours"]["rows"] == [] and _item(out, "geo.built")["missing"] is None
        assert out["countries"] and all(c["missing"]["geo.built"] is None for c in out["countries"])


@pytest.mark.parametrize("name,ids", [
    ("reference", {"reference_price.missing", "reference_price.suggested", "reference_price.needs_review"}),
    ("plans", {"booking.no_trip_plan", "booking.no_from_price"}),
])
def test_an_extra_source_that_failed_is_not_known(name, ids):
    out = _view(_report(**{name: _source(status="unavailable", reason="contract_view_missing")}))
    for i in ids:
        assert _item(out, i)["missing"] is None and _item(out, i)["reason"] == "contract_view_missing", i


def test_an_unreadable_price_view_is_not_known_for_the_tours_with_a_plan():
    out = _view(_report(from_price=_source(status="error", reason="X")))
    price, plan = _item(out, "booking.no_from_price"), _item(out, "booking.no_trip_plan")
    assert price["missing"] is None and price["unknown"] == 3 and plan["missing"] == 1


def test_the_workspace_does_not_claim_a_missing_price_when_the_view_is_unreadable():
    prices = {"reference": {"available": False}, "from_price": None,
              "booking": {"available": True, "plans": 1, "from_price": None}}
    assert TW.extra_gaps(prices, {"available": False}, {"state": "live"}) == []
    prices["booking"]["from_price"] = False
    assert [i["id"] for i in TW.extra_gaps(prices, {"available": False}, {"state": "live"})] == [
        "booking.no_from_price"]


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["geo", "plans"])
@pytest.mark.parametrize("status,report_status", [("unavailable", "ok"), ("error", "partial"), ("timeout", "partial")])
async def test_an_unavailable_source_is_a_final_answer_an_error_is_not(monkeypatch, name, status, report_status):
    """``ok`` gets the normal TTL and the last good copy; the items of the source read "not known" either way."""
    broken = _source(status=status, reason="contract_view_missing")
    tour = {"tour_id": "t-k-a", "source_key": "k-a", "published_id": "p", "name": "Velmora Lakes", "country": "Orskland",
            "supplier_id": None, "source_status": "active", "lifecycle_stage": "active", "master_status": "active"}
    coverage = {n: _source({"t-k-a": v} if v else {}) for n in T.TOUR_SOURCES for v in [TOURS["k-a"][3].get(n)]}
    extras = {"reference": _source(), "plans": _source({"k-a": 1}), "from_price": _source()}
    (extras if name in extras else coverage)[name] = broken
    monkeypatch.setattr(TM, "_read", AsyncMock(return_value=([tour], coverage, extras)))
    report = await TM._compute(MagicMock())
    assert report["status"] == report_status
    item = _item(_view(report), {"geo": "geo.built", "plans": "booking.no_trip_plan"}[name])
    assert item["missing"] is None and item["unknown"] == 1 and "contract_view_missing" in item["reason"]


@pytest.mark.asyncio
async def test_no_tour_list_no_report(monkeypatch):
    monkeypatch.setattr(TM, "_read", AsyncMock(side_effect=RuntimeError("boom")))
    with pytest.raises(TM.ReportUnavailable):
        await TM.report(MagicMock(), None)


# ── Reference prices opens on what needs work ────────────────────────────────────────────────────────────────────────
def test_needs_work_is_what_the_workspace_lists_as_a_gap():
    assert {f"reference_price.{s}" for s in RP.NEEDS_WORK} == {
        i for i in TW.EXTRA_ITEMS if i.startswith("reference_price.")}
    items = [{"source_key": s, "name": s, "country": "Orskland", "live": True, "status": s, "price_raw": None}
             for s in RP.STATUSES]
    out = RP.page_of(items, status="needs_work")
    assert {i["status"] for i in out["items"]} == set(RP.NEEDS_WORK)
    assert out["counts"]["needs_work"] == out["total"] == 3 and out["counts"]["all"] == 5


# ── who may read it ──────────────────────────────────────────────────────────────────────────────────────────────────
@pytest.fixture
def client(monkeypatch):
    from fastapi.testclient import TestClient

    from api.main import app
    from api.routers import admin

    monkeypatch.setattr(admin, "ADMIN_SECRET", _SECRET)
    monkeypatch.setattr(app.state, "pool", MagicMock(), raising=False)
    monkeypatch.setattr(TM, "report", AsyncMock(return_value=_report()))
    return TestClient(app)


# every role of ROLE_PERMS, as for the tour workspace: (status, does the answer carry the reference price)
ROLE_STATUS = [("admin", 200, True), ("content_lead", 200, True), ("content", 200, True), ("viewer", 200, False),
               ("tenant_qa", 200, False), ("ai_ops", 200, False), ("customer_success", 403, None),
               ("support", 403, None), ("finance", 403, None)]


@pytest.mark.parametrize("role,status,ref", ROLE_STATUS, ids=[r[0] for r in ROLE_STATUS])
def test_role_gating(client, role, status, ref):
    resp = client.get("/admin/tours-missing-data?country=Orskland",
                      headers={"X-Admin-Secret": _SECRET, "x-admin-user-id": "aa1316", "x-admin-role": role})
    assert resp.status_code == status, resp.text
    if status == 200:
        assert any(i["id"].startswith("reference_price.") for i in resp.json()["items"]) is ref
        assert ("reference_price.missing" in resp.text) is ref


def test_every_staff_role_is_in_the_gating_table():
    from api.core.staff_authz import ROLE_PERMS

    assert {r[0] for r in ROLE_STATUS} == set(ROLE_PERMS)


def test_the_route_needs_the_secret(client):
    assert client.get("/admin/tours-missing-data", headers={"x-admin-role": "admin"}).status_code in (401, 403)


@pytest.mark.parametrize("query,status", [("item=nope", 422), ("page=0", 422), ("page_size=201", 422)])
def test_bad_filters_are_refused(client, query, status):
    resp = client.get(f"/admin/tours-missing-data?{query}", headers={
        "X-Admin-Secret": _SECRET, "x-admin-user-id": "aa1316", "x-admin-role": "admin"})
    assert resp.status_code == status


def test_the_page_size_bound_is_the_one_the_csv_asks_for():
    from api.main import app

    params = app.openapi()["paths"]["/admin/tours-missing-data"]["get"]["parameters"]
    bound = next(p["schema"]["maximum"] for p in params if p["name"] == "page_size")
    source = (Path(__file__).parents[2] / "frontend/lib/toursMissing.ts").read_text(encoding="utf-8")
    assert re.search(r"MAX_PAGE_SIZE = (\d+);", source).group(1) == str(bound)


def test_a_report_being_built_answers_503(client, monkeypatch):
    monkeypatch.setattr(TM, "report", AsyncMock(side_effect=TM.ReportUnavailable("Reload in a few seconds.")))
    resp = client.get("/admin/tours-missing-data", headers={
        "X-Admin-Secret": _SECRET, "x-admin-user-id": "aa1316", "x-admin-role": "admin"})
    assert resp.status_code == 503 and "Reload" in resp.json()["detail"]
