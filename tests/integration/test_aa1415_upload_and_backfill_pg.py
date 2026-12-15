"""AA-1415 phase 2 (S313) on real Postgres: a tour parsed from a multi-tab workbook lands with its source cells, tab and
rows (both INSERTs: the Upload commit and a staged decision), and the sheet backfill fills only empty fields of a live
tour, with one history row and one audit row, leaving a filled field alone.

Needs CIS 545: the module is skipped on a database without raw_tours.raw_data, so the code PR's own CI (before the
migration PR is merged) skips it and the merge queue (main + this PR) runs it. Each test runs in one transaction that
is rolled back. Invented names and places only."""
import json
import os
import sys
import uuid
from unittest.mock import AsyncMock, patch

import asyncpg
import pytest
import pytest_asyncio
from openpyxl import Workbook

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.insert(0, os.path.dirname(__file__))
from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402

from api.routers.admin_pipeline import sheet_backfill as route  # noqa: E402
from services.ingestion.excel_parser import ExcelParser  # noqa: E402
from services.tour_lifecycle import service as lifecycle  # noqa: E402
from shared.repository.raw_tour_repository import RawTourRepository  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
MASTER = "00000000-0000-0000-0000-000000000001"
BATCH_ID = "00000000-0000-0000-0000-000000000002"


@pytest_asyncio.fixture
async def conn():
    c = await asyncpg.connect(DSN)
    ready = await c.fetchval("SELECT count(*) AS n FROM information_schema.columns WHERE table_schema = "
                             "'silver_aa_internal' AND table_name = 'raw_tours' AND column_name = 'raw_data'")
    if not ready:
        await c.close()
        pytest.skip("CIS 545 is not applied on this database (the migration PR ships first)")
    tr = c.transaction()
    await tr.start()
    try:
        yield c
    finally:
        await tr.rollback()
        await c.close()


def _book(path) -> str:
    wb = Workbook()
    sup = wb.active
    sup.title = "Suppliers"
    sup.append(["NAME", "EMAIL", "PHONE"])
    sup.append(["Kavora Trails Co", "desk@kavora.invalid", "+00 000"])
    blk = wb.create_sheet("Classic (2)")
    blk.append(["NAME", "COUNTRY", "DURATION", "ITINERARY", "INCLUSIONS & EXCLUSIONS", "TYPE"])
    blk.append(["Zz Lumen Lake Loop", "Laos", "2 days", "Day 1: Kavora to Lumen.", "INCLUSIONS", "Classic"])
    blk.append([None, None, None, "Day 2: Back to Kavora.", "Guide", None])
    blk.append([None, None, None, None, "EXCLUSIONS", None])
    blk.append([None, None, None, None, "Flights", None])
    wb.save(path)
    return str(path)


@pytest.mark.asyncio
async def test_upload_insert_keeps_source_cells_tab_and_rows(conn, tmp_path):
    with patch("shared.llm_client.column_mapper.detect_column_mapping", side_effect=AssertionError("no LLM")):
        records = ExcelParser(_book(tmp_path / "zz.xlsx"), source_file="zz.xlsx").parse()
    assert len(records) == 1
    rec = {**records[0], "batch_id": BATCH_ID, "source_group_id": str(uuid.uuid4())}
    tour_id = await RawTourRepository(conn, MASTER).insert(rec)
    row = await conn.fetchrow(
        "SELECT raw_data::text AS raw, source_tab, source_row_from AS lo, source_row_to AS hi, inclusions, exclusions "
        "FROM silver_aa_internal.raw_tours WHERE tour_id = $1::uuid", tour_id)
    raw = json.loads(row["raw"])
    assert (row["source_tab"], row["lo"], row["hi"]) == ("Classic (2)", 2, 5)
    assert (row["inclusions"], row["exclusions"]) == ("Guide", "Flights")
    assert raw["extra"] == {"trip_type": "Classic"} and len(raw["cells"]) == 4
    assert "desk@kavora.invalid" not in row["raw"]


@pytest.mark.asyncio
async def test_staged_version_insert_keeps_the_source_columns(conn):
    payload = {"src_name": "Zz Orrin Coast Ride", "country": "Laos", "src_itineraries": "Day 1: Coast.",
               "raw_data": json.dumps({"tab": "Tour Data", "cells": [{"row": 4, "NAME": "Zz Orrin Coast Ride"}]}),
               "source_tab": "Tour Data", "source_row_from": 4, "source_row_to": 4}
    tour_id = await lifecycle._insert_version(conn, tenant_id=MASTER, batch_id=BATCH_ID, payload=payload,
                                              group_id=str(uuid.uuid4()), version=1, status="active")
    row = await conn.fetchrow("SELECT raw_data->>'tab' AS tab, source_tab, source_row_from AS lo "
                              "FROM silver_aa_internal.raw_tours WHERE tour_id = $1::uuid", tour_id)
    assert (row["tab"], row["source_tab"], row["lo"]) == ("Tour Data", "Tour Data", 4)


@pytest.mark.asyncio
async def test_backfill_fills_only_empty_fields_with_history_and_audit(conn):
    tour_id = str(uuid.uuid4())
    await conn.execute(
        "INSERT INTO silver_aa_internal.raw_tours (tour_id, tenant_id, batch_id, src_name, country, src_summary, "
        "src_itineraries) VALUES ($1, $2, $3, 'Zz Zephyr Ridge Trek', 'Laos', 'A ridge walk.', 'Day 1: Ridge.')",
        uuid.UUID(tour_id), MASTER, BATCH_ID)
    item = route.SheetBackfillItem(tour_id=tour_id, score=1.0, sheet_key="KV-01",
                                   source={"file": "KAVORA", "tab": "Tour Data", "row": 2},
                                   fields={"src_summary": "Other text.", "inclusions": "Guide",
                                           "src_highlights": "Lumen lake\nKavora market", "sku": "KV-01"})
    row, plan, refusal = await route._sb_plan(conn, item, True, lock=True)
    assert refusal is None and set(plan.fills) == {"inclusions", "src_highlights", "sku"}
    assert [d["field"] for d in plan.differs] == ["src_summary"]
    with patch.object(route, "write_audit_log", AsyncMock()) as audit:
        revision = await route._sb_write(conn, row, plan, item, "admin:zz-backfill", min_score=0.95)
    got = await conn.fetchrow(
        "SELECT src_summary, inclusions, src_highlights::text AS hl, sku FROM silver_aa_internal.raw_tours "
        "WHERE tour_id = $1::uuid", tour_id)
    assert got["src_summary"] == "A ridge walk." and got["inclusions"] == "Guide" and got["sku"] == "KV-01"
    assert json.loads(got["hl"]) == ["Lumen lake", "Kavora market"]
    rev = await conn.fetchrow(
        "SELECT source, fields, resolutions::text AS res, reason FROM silver_aa_internal.raw_tour_revision "
        "WHERE tour_id = $1::uuid AND revision_num = $2", uuid.UUID(tour_id), revision)
    assert rev["source"] == "excel_merge" and sorted(rev["fields"]) == ["inclusions", "sku", "src_highlights"]
    assert json.loads(rev["res"]) == {"inclusions": "incoming", "sku": "incoming", "src_highlights": "incoming"}
    assert rev["reason"].startswith("Sheet backfill:")
    assert audit.await_args.kwargs["action"] == "raw_tour.sheet_backfill"
    assert audit.await_args.kwargs["details"]["min_score"] == 0.95
    # a second run finds nothing left to fill
    _, again, _ = await route._sb_plan(conn, item, True, lock=False)
    assert again.fills == {} and set(again.same) == {"inclusions", "src_highlights", "sku"}


@pytest.mark.asyncio
async def test_backfill_skips_a_trashed_tour(conn):
    tour_id = str(uuid.uuid4())
    await conn.execute(
        "INSERT INTO silver_aa_internal.raw_tours (tour_id, tenant_id, batch_id, src_name, country, src_itineraries, "
        "source_status, deleted_at) VALUES ($1, $2, $3, 'Zz Gone Walk', 'Laos', 'Day 1: Walk.', 'trashed', now())",
        uuid.UUID(tour_id), MASTER, BATCH_ID)
    item = route.SheetBackfillItem(tour_id=tour_id, score=1.0, fields={"inclusions": "Guide"})
    _, plan, refusal = await route._sb_plan(conn, item, True, lock=False)
    assert plan is None and refusal == "not_live"
