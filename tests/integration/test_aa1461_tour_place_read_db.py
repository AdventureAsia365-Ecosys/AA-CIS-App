"""AA-1461 (S317) — the stored browse places (services/places/read_model.py, job tour_place_read_refresh) on real
Postgres.

The world of test_aa1428_tour_sync_checks_db (two invented tours through the pipeline's own functions, then the read
model refresh the new graph queues): the stored rows are catalog.v_tour_place's rows that resolved to a destination,
in the view's order; a moved place makes exactly its tours stale and one refresh rewrites only them; a tour that left
the catalogue loses its rows; a second run writes nothing. The table is the stand-in of _tour_sync_live_shape (the CIS
migration of AA-1461 is skipped by the replay; test_aa1461_migration_* proves the real one). One rolled-back
transaction per test; invented names only."""
import os
import sys

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.insert(0, os.path.dirname(__file__))
from services.places import read_model  # noqa: E402
from services.tour_sync import registry  # noqa: E402
from test_aa1428_tour_change_follow_db import OnePool  # noqa: E402
from test_aa1428_tour_change_follow_db import conn  # noqa: E402,F401  (the fixture)
from test_aa1428_tour_sync_checks_db import world  # noqa: E402,F401  (the fixture)

VIEW_ROWS = """SELECT tour_id, day_number, destination_id, destination_name, lat, lng,
                      COALESCE(activity_types, ARRAY[]::text[]) AS activity_types, located_by, precision
                 FROM catalog.v_tour_place WHERE destination_id IS NOT NULL
                ORDER BY tour_id, day_number NULLS LAST, position"""
STORED_ROWS = """SELECT tour_id, day_number, destination_id, destination_name, lat, lng, activity_types, located_by,
                        precision
                   FROM gold_aa_internal.tour_place_read ORDER BY tour_id, ord"""


async def _stale_n(conn):  # noqa: F811
    return (await conn.fetchrow(registry.BY_ID["place_read_model_stale"].sql))["n"]


@pytest.mark.asyncio
async def test_stored_rows_are_the_view_rows(conn, world):  # noqa: F811
    stored = [tuple(r) for r in await conn.fetch(STORED_ROWS)]
    assert stored and stored == [tuple(r) for r in await conn.fetch(VIEW_ROWS)]
    assert await read_model.stale_tours(conn) == [] and await _stale_n(conn) == 0
    ords = await conn.fetch("SELECT tour_id, array_agg(ord ORDER BY ord) AS o FROM gold_aa_internal.tour_place_read "
                            "GROUP BY tour_id")
    assert all(list(r["o"]) == list(range(1, len(r["o"]) + 1)) for r in ords)


@pytest.mark.asyncio
async def test_a_moved_place_makes_its_tours_stale_and_one_refresh_rewrites_only_them(conn, world):  # noqa: F811
    dest, tour = await conn.fetchrow("SELECT destination_id, tour_id FROM gold_aa_internal.tour_place_read LIMIT 1")
    others = await conn.fetchval("SELECT count(DISTINCT tour_id) FROM gold_aa_internal.tour_place_read "
                                 "WHERE tour_id NOT IN (SELECT tour_id FROM gold_aa_internal.tour_place_read "
                                 "WHERE destination_id = $1)", dest)
    untouched = await conn.fetch("SELECT tour_id, refreshed_at FROM gold_aa_internal.tour_place_read "
                                 "WHERE tour_id NOT IN (SELECT tour_id FROM gold_aa_internal.tour_place_read "
                                 "WHERE destination_id = $1)", dest)
    await conn.execute("UPDATE shared.destinations SET lat = lat + 0.25 WHERE id = $1", dest)
    stale = await read_model.stale_tours(conn)
    assert str(tour) in stale and await _stale_n(conn) == len(stale)
    out = await read_model.refresh_stale(OnePool(conn))
    assert out["refreshed"] == len(stale) and out["rows"] > 0
    assert await _stale_n(conn) == 0
    assert [tuple(r) for r in await conn.fetch(STORED_ROWS)] == [tuple(r) for r in await conn.fetch(VIEW_ROWS)]
    if others:   # a tour without that place was not rewritten
        now = {r["tour_id"]: r["refreshed_at"] for r in await conn.fetch(
            "SELECT tour_id, refreshed_at FROM gold_aa_internal.tour_place_read")}
        assert all(now[r["tour_id"]] == r["refreshed_at"] for r in untouched)
    assert (await read_model.refresh_stale(OnePool(conn)))["refreshed"] == 0      # nothing differs: nothing written


@pytest.mark.asyncio
async def test_a_tour_that_left_the_catalogue_loses_its_rows(conn, world):  # noqa: F811
    tour = await conn.fetchval("SELECT tour_id FROM gold_aa_internal.tour_place_read LIMIT 1")
    await conn.execute("UPDATE gold_aa_internal.published_tours SET master_status = 'trashed' WHERE tour_id = $1",
                       tour)
    assert str(tour) in await read_model.stale_tours(conn)
    await read_model.refresh_stale(OnePool(conn))
    assert await conn.fetchval("SELECT count(*) FROM gold_aa_internal.tour_place_read WHERE tour_id = $1", tour) == 0
    assert await _stale_n(conn) == 0
