"""AA-1316 — "Tours missing data" on the migrated test DB.

1. Every per-tour statement (the data coverage page's statements grouped by tour, api/services/data_coverage/by_tour.py)
   and the three extra reads run as ``cis_app``.
2. Seeded synthetic live tours that differ in what they miss: the report's list for a tour is exactly the tour
   workspace's list, and per item the counts summed over the countries are the data coverage page's own "missing".
3. The number of statements does not grow with the number of tours.

Harness and stand-ins: tests/integration/test_aa992_data_coverage_sql.py; the seeds and the owner-role pool:
tests/integration/test_aa1436_tour_workspace_db.py. Names and places are invented.
"""
from __future__ import annotations

import os
import sys
import time
import uuid

import asyncpg
import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.insert(0, os.path.dirname(__file__))
import _tour_sync_scale  # noqa: E402
from test_aa992_data_coverage_sql import _missing_vector_relation, _run_as, conn  # noqa: E402,F401 — a fixture
from test_aa1436_tour_workspace_db import _Pool, _tour  # noqa: E402

import api.services.data_coverage.build as b  # noqa: E402
from api.services import tour_workspace as TW  # noqa: E402
from api.services import tours_missing as TM  # noqa: E402
from api.services.data_coverage import by_tour as BT  # noqa: E402
from api.services.data_coverage import sources as src  # noqa: E402
from api.services.data_coverage import tour as T  # noqa: E402
from api.services.data_coverage.defs import MASTER_TENANT  # noqa: E402
from services.content_workspace import impact as IM  # noqa: E402

STATEMENTS = {**{n: (sql, (MASTER_TENANT, *extra)) for n, (sql, extra) in BT.STATEMENTS.items()},
              "tours": (TM.TOURS_SQL, (MASTER_TENANT,)), "plans": (IM.BOOKING_PLANS_BY_KEY_SQL, ()),
              "from_price": (IM.BOOKING_PRICED_KEYS_SQL, ())}
FROM_PRICES = ("CREATE OR REPLACE VIEW booking.v_from_prices AS SELECT 'cis'::text AS source_system, k AS source_id, "
               "100::numeric AS amount, 'USD'::text AS currency, 'per_person'::text AS basis, 2 AS pax, "
               "NULL::text AS season, NULL::date AS valid_to FROM unnest(ARRAY[{keys}]::text[]) k")
PLANS = ("CREATE OR REPLACE VIEW booking.v_ops_trip_plan_keys AS SELECT 'cis'::text AS source_system, k AS source_id, "
         "true AS sellable FROM unnest(ARRAY[{keys}]::text[]) k")


async def _booking(c, *, plans: list[str], priced: list[str]) -> None:
    def quoted(keys: list[str]) -> str:
        return ", ".join(f"'{uuid.UUID(k)}'" for k in keys)
    await c.execute("DROP VIEW IF EXISTS booking.v_from_prices, booking.v_ops_trip_plan_keys CASCADE")
    await c.execute(PLANS.format(keys=quoted(plans)))
    await c.execute(FROM_PRICES.format(keys=quoted(priced)))
    await c.execute("GRANT SELECT ON booking.v_from_prices, booking.v_ops_trip_plan_keys TO cis_app")


async def _version(c, tour_id: str, num: int, status: str, writer: str, minutes_ago: int) -> str:
    return await c.fetchval(
        "INSERT INTO silver_aa_internal.generated_content (tour_id, tenant_id, version_num, aa_name, status, metadata, "
        "created_at) VALUES ($1, $2, $3, 'Velmora version', $4, jsonb_build_object('writer_version', $5::text), "
        "now() - make_interval(mins => $6)) RETURNING id", tour_id, MASTER_TENANT, num, status, writer, minutes_ago)


async def _seed(c) -> list[str]:
    """Five live tours in three countries (one without a country set) that miss different items; their keys."""
    tag = uuid.uuid4().hex[:6]
    ids = [await _tour(c, f"AA1316 {tag} {n}", seo=seo) for n, seo in (
        ("Velmora Lakes", True), ("Orsk Ridge", False), ("Tamsk Valley", True), ("Corran Bay", False),
        ("Ulden Pass", True))]
    for i, country in ((1, "Japan"), (2, "Japan"), (3, None), (4, "Vietnam")):
        await c.execute("UPDATE silver_aa_internal.raw_tours SET country = $2 WHERE tour_id = $1::uuid",
                        ids[i], country)
    # 0: current writer, atoms, a confirmed price; 1: old writer with a newer version waiting, a price to review;
    # 2: the newer version was rejected, its price text has a suggestion; 4: an old writer kept on purpose
    versions = {0: ("v2", None), 1: ("v1", "hitl"), 2: ("v2", "rejected"), 4: ("v1", None)}
    for i, (writer, newer) in versions.items():
        v = await _version(c, ids[i], 1, "approved", writer, 90)
        await c.execute("UPDATE gold_aa_internal.published_tours SET generated_content_id = $2 "
                        "WHERE tour_id = $1::uuid", ids[i], v)
        if newer:
            await _version(c, ids[i], 2, newer, "v2", 10)
    await c.execute("INSERT INTO shared.rerun_wave (name, expected_tour_ids) VALUES ('aa645-kept-on-v1', $1::uuid[])",
                    [ids[4]])
    await c.execute("INSERT INTO acp_contract.tour_atoms (atom_id, tour_id, owner_scope, text, place, evidence) "
                    "VALUES ($1, $2, 'platform', 'Walk the invented ridge', 'Lake Velmora', 'Day 1')",
                    f"aa1316-{tag}", ids[0])
    await c.execute("UPDATE silver_aa_internal.raw_tours SET price_raw = 'USD 300 per person' WHERE tour_id = $1::uuid",
                    ids[2])
    keys = [await c.fetchval("SELECT source_key FROM silver_aa_internal.raw_tours WHERE tour_id = $1::uuid", i)
            for i in ids]
    for key, review in ((keys[0], False), (keys[1], True)):
        await c.execute("INSERT INTO silver_aa_internal.tour_reference_price (source_key, amount, currency, basis, "
                        "origin, needs_review, updated_by) VALUES ($1, 100, 'USD', 'per_person', 'staff', $2, "
                        "'admin:pytest')", key, review)
    await _booking(c, plans=[keys[0], keys[1]], priced=[keys[0]])
    return keys


@pytest.mark.asyncio
@pytest.mark.parametrize("name", sorted(STATEMENTS))
async def test_the_statements_run_as_cis_app(conn, name):  # noqa: F811 — the imported fixture
    await _booking(conn, plans=[], priced=[])
    try:
        await _run_as(conn, "cis_app", *STATEMENTS[name])
    except asyncpg.exceptions.UndefinedTableError as e:
        missing = await _missing_vector_relation(conn, e)
        if missing:
            pytest.skip(f"pgvector-only relation absent from this test DB: {missing}")
        raise


@pytest.mark.asyncio
async def test_a_tour_lists_what_its_workspace_lists(conn, monkeypatch):  # noqa: F811 — the imported fixture
    monkeypatch.setattr(src, "CIS_CONCURRENCY", 1)   # one shared connection: one statement at a time
    keys = await _seed(conn)
    pool = _Pool(conn)
    entries = {t["catalog_key"]: t for t in (await TM.report(pool, None))["tours"]}
    lists = []
    for key in keys:
        ws = (await TW.build_workspace(pool, key, reference_price_read=True, visible=frozenset()))["missing"]["items"]
        assert entries[key]["items"] == [i["id"] for i in ws if i["status"] != "na"], key
        assert {i for i in entries[key]["unknown"] if i in T.TOUR_ROW_IDS} == {
            i["id"] for i in ws if i["status"] == "na"}, key
        lists.append(set(entries[key]["items"]))
    # the seeds really differ, so the comparison above is not one list five times
    assert "master.writer_v2" not in lists[0] and "master.writer_v2" in lists[1]
    assert "master.newer_waiting" in lists[1] and "master.newer_rejected" in lists[2]
    assert "atoms.tours" not in lists[0] and "atoms.tours" in lists[1]
    assert "seo.with_row" in lists[1] and "seo.with_row" not in lists[2]
    assert not [i for i in lists[0] if i.startswith(("reference_price.", "booking."))]
    assert {"reference_price.needs_review", "booking.no_from_price"} <= lists[1]
    assert {"reference_price.suggested", "booking.no_trip_plan"} <= lists[2] and "reference_price.missing" in lists[3]
    assert "master.writer_v2" not in lists[4] and "master.writer_v2" in entries[keys[4]]["expected"]
    assert entries[keys[3]]["country"] == TM.NO_COUNTRY


@pytest.mark.asyncio
async def test_the_country_counts_add_up_to_the_data_coverage_rows(conn, monkeypatch):  # noqa: F811
    monkeypatch.setattr(src, "CIS_CONCURRENCY", 1)
    await _seed(conn)
    pool = _Pool(conn)
    out = TM.view(await TM.report(pool, None), reference_price_read=True)
    ctx = src.Ctx(pool)
    page = {name: await src.run_source(name, ctx, "fast") for name in T.TOUR_SOURCES}
    assert out["live"] == page["atoms"]["values"]["live"] == sum(c["live"] for c in out["countries"])
    items = {i["id"]: i for i in out["items"]}
    compared = 0
    for row in T.ROWS:
        p, i = b.evaluate(row, page, {"fast": out["as_of"]}), items[row.id]
        if p["status"] == "na":
            assert i["missing"] is None and i["unknown"] == out["live"] and i["reason"], row.id
            continue
        assert i["missing"] + i["expected"] == p["missing"], row.id
        assert sum(c["missing"][row.id] for c in out["countries"]) == i["missing"], row.id
        compared += 1
    assert compared >= 8
    assert items["master.writer_v2"]["expected"] >= 1


@pytest.mark.asyncio
async def test_without_a_recorded_kept_set_an_old_writer_is_a_gap_not_unknown(conn, monkeypatch):  # noqa: F811
    monkeypatch.setattr(src, "CIS_CONCURRENCY", 1)
    keys = await _seed(conn)
    await conn.execute("DELETE FROM shared.rerun_wave WHERE name = 'aa645-kept-on-v1'")
    pool = _Pool(conn)
    report = await TM.report(pool, None)
    entries = {t["catalog_key"]: t for t in report["tours"]}
    assert "master.writer_v2" in entries[keys[1]]["items"] and "master.writer_v2" in entries[keys[4]]["items"]
    current = entries[keys[0]]
    assert "master.writer_v2" not in current["items"] and "master.writer_v2" not in current["unknown"]
    item = {i["id"]: i for i in TM.view(report, reference_price_read=True)["items"]}["master.writer_v2"]
    assert item["missing"] >= 2 and (item["expected"], item["unknown"], item["reason"]) == (0, 0, None)


@pytest.mark.asyncio
async def test_the_statements_do_not_grow_with_the_tours(conn, monkeypatch):  # noqa: F811 — the imported fixture
    monkeypatch.setattr(src, "CIS_CONCURRENCY", 1)
    seen: list[str] = []
    real = src._cis_fetch

    async def counted(ctx, sql, args):
        seen.append(sql)
        return await real(ctx, sql, args)

    monkeypatch.setattr(src, "_cis_fetch", counted)
    await _seed(conn)
    await TM.report(_Pool(conn), None)
    few = len(seen)
    await _seed_more(conn, 20)
    seen.clear()
    await TM.report(_Pool(conn), None)
    assert len(seen) == few == len(BT.STATEMENTS) + len(TM.EXTRA_SOURCES) + 1


async def _seed_more(c, n: int) -> None:
    for i in range(n):
        await _tour(c, f"AA1316 more {uuid.uuid4().hex[:6]} {i}", seo=bool(i % 2))


@pytest.mark.asyncio
async def test_a_dev_sized_catalogue_stays_inside_the_statement_timeout(conn, monkeypatch):  # noqa: F811
    """About 900 live tours with 63,000 atoms and 96,000 ranking rows: no source times out (4 s a statement)."""
    monkeypatch.setattr(src, "CIS_CONCURRENCY", 1)
    await _tour_sync_scale.build(conn, 950)
    await _booking(conn, plans=[], priced=[])
    started = time.monotonic()
    report = await TM.report(_Pool(conn), None)
    built = time.monotonic() - started
    out = TM.view(report, reference_price_read=True)
    print(f"tours missing data: {out['live']} live tours, built {built:.2f} s, "
          f"view {time.monotonic() - started - built:.3f} s")
    assert out["live"] >= 900
    assert not [i["id"] for i in out["items"] if i["reason"] in ("timeout", "time_budget")]
