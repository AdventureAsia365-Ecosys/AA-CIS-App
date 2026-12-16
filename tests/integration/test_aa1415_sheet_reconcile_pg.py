"""AA-1415 (S314) on real Postgres: the Sheet reconcile page's one CIS query. Every column it names exists, the flags
follow the stored text, the states come from the tour and its master, a tour of another tenant is not read, and the answer
built from it counts them. One transaction, rolled back. Invented names and places only."""
import os
import sys
import uuid

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402

from api.services import sheet_reconcile_view as view  # noqa: E402
from services.ingestion import sheet_reconcile as sr  # noqa: E402
from shared.repository.raw_tour_repository import RawTourRepository  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
BATCH_ID = "00000000-0000-0000-0000-000000000002"


@pytest_asyncio.fixture
async def conn():
    c = await asyncpg.connect(DSN)
    tr = c.transaction()
    await tr.start()
    try:
        yield c
    finally:
        await tr.rollback()
        await c.close()


async def _tour(conn, name, **over):
    return await RawTourRepository(conn, view.AA_TENANT).insert({
        "src_name": name, "country": "Bhutan", "duration": "2 days / 1 night", "provider": "Zz Kavora Trails",
        "src_itineraries": "Day 1: Zz lake.\nDay 2: Zz ridge.", "batch_id": BATCH_ID,
        "source_group_id": str(uuid.uuid4()), **over})


def _sheet(key, title):
    return {"key": key, "country": "Bhutan", "title": title, "days": 2, "itinerary_day_count": 2,
            "fields": {"inclusions": True}, "source": {"file": "ZZ", "tab": "Tour Data", "row": 2}}


@pytest.mark.asyncio
async def test_the_query_feeds_the_report(conn):
    live = await _tour(conn, "Zz Lumen Lake Loop", inclusions="Guide", price_raw=" ")
    binned = await _tour(conn, "Zz Orrin Pass Ride")
    await conn.execute("UPDATE silver_aa_internal.raw_tours SET deleted_at = now() WHERE tour_id = $1::uuid", binned)
    rows = await conn.fetch(view.CIS_TOURS_SQL, view.AA_TENANT)
    mine = {r["title"]: view.cis_record(r) for r in rows if r["title"].startswith("Zz ")}
    lake = mine["Zz Lumen Lake Loop"]
    assert (lake["tour_id"], lake["country_iso2"], lake["days"], lake["itinerary_day_count"]) == (str(live), "BT", 2, 2)
    assert lake["has_inclusions"] is True and lake["has_price"] is False and lake["has_highlights"] is False
    assert lake["published"] is False and lake["has_itinerary"] is True
    assert sr.cis_state(lake) == "active" and sr.cis_state(mine["Zz Orrin Pass Ride"]) == "trashed"

    sheets = sr.prepare_sheets({"schema": sr.SHEETS_SCHEMA, "tours": [
        _sheet("ZZ-1", "Zz Lumen Lake Loop"), _sheet("ZZ-2", "Zz Orrin Pass Ride"), _sheet("ZZ-3", "Zz Quillon Spire")]})
    out = view.build(sheets, [r for r in rows if r["title"].startswith("Zz ")], 0.75, 0.95)
    assert {r["sheet_key"]: r["reason"] for r in out["rows"]} == {
        "ZZ-1": "match", "ZZ-2": "cis_trashed", "ZZ-3": "no_similar_tour"}


@pytest.mark.asyncio
async def test_only_the_aa_tenants_tours_are_read(conn):
    assert await conn.fetch(view.CIS_TOURS_SQL, "00000000-0000-0000-0000-0000000000ff") == []
