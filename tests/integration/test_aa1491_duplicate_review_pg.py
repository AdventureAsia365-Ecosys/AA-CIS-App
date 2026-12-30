"""AA-1491 — an import finds the right old tour, and many rows are replaced one by one, on real Postgres: the preview and
the save hold the same rows against the same tours, a match list pairs what no rule can, the Duplicate Review list says how
alike the itineraries are, and one refused Replace leaves the others done. Invented tours only."""
import os
import sys

import pytest
from fastapi import HTTPException

sys.path.insert(0, os.path.dirname(__file__))
from test_aa1488_import_nothing_lost_pg import _hint, imports  # noqa: E402, F401

from services.ingestion import row_checks  # noqa: E402

HEADERS = ["NAME", "COUNTRY", "DURATION", "PROVIDER", "PRICE", "SKU", "SUBTITLE", "ITINERARIES"]
CO = "Kavora Trails Co"


def _days(theme, first=1, last=6):
    """An itinerary of its own words per theme and day, long enough to be compared."""
    return "\n".join(f"Day {d} {theme}gate{'abcdef'[d - 1]} {theme}mill{'abcdef'[d - 1]} walk {theme}lake{'abcdef'[d - 1]} "
                     f"supper {theme}inn{'abcdef'[d - 1]} night {theme}hill{'abcdef'[d - 1]}." for d in range(first, last + 1))


def _tour(name, itinerary, sku=None, duration="6 days", country="Laos", subtitle=None, provider=CO):
    return [name, country, duration, provider, "410", sku, subtitle, itinerary]


@pytest.fixture(autouse=True)
def _short_rows(monkeypatch):
    monkeypatch.setattr("services.ingestion.policy.itinerary_min_words", lambda: 10)
    assert row_checks.itinerary_words({"src_itineraries": _days("orrin", 1, 2)}) >= 10


async def _id(pool, name, duration=None):
    return str(await pool.fetchval(
        "SELECT tour_id FROM silver_aa_internal.raw_tours WHERE src_name = $1 AND ($2::text IS NULL OR duration = $2)",
        name, duration))


async def _review(imports, rows, matches=None):  # noqa: F811
    """{name: matched tour id} of the preview and of the save, which must agree; and the list Duplicate Review reads."""
    from api.routers.admin_pipeline._shared import MatchPair
    from services.ingestion import handler
    key = imports.workbook({"A": rows}, HEADERS)
    plan = await imports.preview(key, matches=[MatchPair(**m) for m in matches or []])
    done = await handler.process_file("b", key, matches=matches)
    items = await imports.staged(done["source_id"])
    held = {i["incoming"]["src_name"]: i["matched_tour_id"] for i in items}
    assert {r["src_name"]: r["matched_tour_id"] for r in plan["review_tours"]} == held
    return held, {i["incoming"]["src_name"]: i for i in items}, plan, done


@pytest.mark.asyncio
async def test_the_right_old_tour_is_found_by_text_days_route_and_list(imports):  # noqa: F811
    pool = imports.pool
    await imports.commit(imports.workbook({"A": [
        _tour("Orrin Classic", _days("orrin")), _tour("Border Heights", _days("border"), country="Thailand"),
        _tour("Lost Road", _days("lost"), subtitle="Orrin - Velmora - Zorvane"), _tour("Rewritten Way", _days("old"))]},
        HEADERS))
    await imports.commit(imports.workbook({"B": [_tour("Orrin Classic", _days("newer"), duration="9 days", provider="Zed")]},
                                          HEADERS))
    held = await pool.fetch("SELECT id::text FROM silver_aa_internal.upload_staging WHERE decision = 'pending'")
    for r in held:      # the second "Orrin Classic" becomes a tour of its own, the newest of that name
        from api.routers import admin_pipeline
        await admin_pipeline.decide_staging(r["id"], admin_pipeline.DecideRequest(decision="create_new"), imports.request,
                                            x_admin_secret="x")
    await pool.execute("UPDATE silver_aa_internal.raw_tours SET source_status = 'trashed', deleted_at = now(), "
                       "src_itineraries = NULL WHERE src_name = 'Lost Road'")
    rewritten = await _id(pool, "Rewritten Way")
    held, items, plan, _ = await _review(imports, [
        _tour("ORRIN classic", _days("orrin")),                                     # two tours of that name
        _tour("First Days Only", _days("orrin", 1, 2), duration="2 days"),          # a shorter copy
        _tour("Border Heights", _days("border", 1, 3)),                             # filed under another country
        _tour("Found Road", _days("found"), subtitle="Orrin → Velmora → Zorvane"),   # the route of a deleted tour
        _tour("Brand New Words", _days("fresh"), sku="LA-ORR-26001"),               # only the match list knows
        _tour("Orrin Classic ", _days("unlike"), duration="4 days", provider="Yon"),
        _tour("Nothing Alike", _days("nothing"))],
        [{"sku": "la-orr-26001", "tour_id": rewritten}, {"sku": "LA-ORR-26099", "tour_id": rewritten}])
    orrin = await _id(pool, "Orrin Classic", "6 days")
    assert held["ORRIN classic"] == held["First Days Only"] == orrin
    assert held["Border Heights"] == await _id(pool, "Border Heights")
    assert held["Found Road"] == await _id(pool, "Lost Road") and items["Found Road"]["matched_deleted"]
    assert held["Brand New Words"] == rewritten and "Nothing Alike" not in held
    assert plan["match_list_unused"] == ["LA-ORR-26099"]
    same, cut, name_only = items["ORRIN classic"], items["First Days Only"], items["Orrin Classic"]
    assert (same["likeness"], same["low_likeness"], same["much_shorter"]) == (1.0, False, False)
    assert cut["is_copy"] and cut["much_shorter"] and not cut["low_likeness"]
    assert name_only["low_likeness"] and name_only["likeness"] < 0.5
    assert same["existing"]["duration"] == "6 days" and same["existing"]["src_itineraries"] == _days("orrin")
    assert same["existing"]["on_sale"] is False                                      # imported, never published


@pytest.mark.asyncio
async def test_a_wrong_match_list_saves_nothing(imports):  # noqa: F811
    from api.routers.admin_pipeline._shared import MatchPair
    from services.ingestion import handler
    key = imports.workbook({"A": [_tour("Listed Wrong", _days("listed"), sku="LA-ORR-26002")]}, HEADERS)
    pairs = [{"sku": "LA-ORR-26002", "tour_id": "aa149100-0000-4000-8000-0000000000ff"}]
    with pytest.raises(HTTPException) as refused:
        await imports.preview(key, matches=[MatchPair(**p) for p in pairs])
    assert refused.value.status_code == 422 and "LA-ORR-26002" in refused.value.detail
    with pytest.raises(ValueError, match="no tour in CIS"):
        await handler.process_file("b", key, matches=pairs)
    assert await _id(imports.pool, "Listed Wrong") == "None"
    assert (await handler.process_file("b", key))["tours_written"] == 1              # the file can be imported again


@pytest.mark.asyncio
async def test_ten_rows_are_replaced_and_one_refusal_does_not_stop_the_others(imports):  # noqa: F811
    """The page sends one decide call per selected row, each its own transaction."""
    from api.routers import admin_pipeline
    names = [f"Bulk {'abcdefghij'[n]}" for n in range(10)]
    await imports.commit(imports.workbook({"A": [_tour(n, _days(n[-1] * 3)) for n in names]}, HEADERS))
    _, items, _, _ = await _review(imports, [_tour(n, _days(n[-1] * 3) + " One new line.") for n in names])
    assert len(items) == 10
    await imports.pool.execute("UPDATE silver_aa_internal.raw_tours SET source_status = 'trashed', deleted_at = now() "
                               "WHERE src_name = 'Bulk d'")
    failed = {}
    for name in names:
        try:
            await admin_pipeline.decide_staging(items[name]["staging_id"], admin_pipeline.DecideRequest(decision="replace"),
                                                imports.request, x_admin_secret="x")
        except HTTPException as e:
            failed[name] = e.status_code
    assert failed == {"Bulk d": 409}
    live = await imports.pool.fetch("SELECT src_name, src_itineraries FROM silver_aa_internal.raw_tours "
                                    "WHERE src_name LIKE 'Bulk %' AND source_status = 'active'")
    assert {r["src_name"] for r in live} == set(names) - {"Bulk d"} and len(live) == 9
    assert all(r["src_itineraries"].endswith("One new line.") for r in live)
    waiting = await imports.staged((await imports.pool.fetchval(
        "SELECT batch_id::text FROM silver_aa_internal.upload_staging WHERE id = $1::uuid", items["Bulk d"]["staging_id"])))
    assert [i["incoming"]["src_name"] for i in waiting] == ["Bulk d"]
