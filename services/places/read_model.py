"""AA-1461 — the stored place read model of TripPlanner country browse: ``gold_aa_internal.tour_place_read``.

The rows of ``catalog.v_tour_place`` that resolved to a destination, per live tour, in the view's order (``ord``);
TripPlanner reads them through ``catalog.v_tour_place_browse_v1`` (contract catalog.tour_place_browse.v1). The view
stays the one rule: these statements copy its rows, never re-implement it. Used by the job
(services/jobs/tour_place_read_job.py) and the tour sync check ``place_read_model_stale``
(services/tour_sync/checks/places.py), which share :data:`STALE_CTE`.

Role: ``cis_app`` reads ``catalog.v_tour_place`` (granted by the AA-1461 migration, nothing else of schema catalog).
"""
from __future__ import annotations

from typing import Any

KIND = "tour_place_read_refresh"   # the job that keeps it (services/jobs/tour_place_read_job.py)
TABLE = "gold_aa_internal.tour_place_read"

NO_TENANT_SQL = "SELECT set_config('app.tenant_id', '', true)"

# One md5 per tour over its rows in the view's order, from the view and from the table; a tour whose two hashes differ
# (or that is only on one side) is stale. Shared by the job and the tour sync check.
_VIEW_ROW = ("ROW(p.day_number, p.destination_id, p.destination_name, p.lat, p.lng, "
             "COALESCE(p.activity_types, ARRAY[]::text[]), p.located_by, p.precision)::text")
_TABLE_ROW = ("ROW(r.day_number, r.destination_id, r.destination_name, r.lat, r.lng, r.activity_types, r.located_by, "
              "r.precision)::text")
STALE_CTE = f"""
    v AS (SELECT p.tour_id, md5(string_agg({_VIEW_ROW}, E'\\n' ORDER BY p.day_number NULLS LAST, p.position)) AS h
            FROM catalog.v_tour_place p WHERE p.destination_id IS NOT NULL GROUP BY p.tour_id),
    s AS (SELECT r.tour_id, md5(string_agg({_TABLE_ROW}, E'\\n' ORDER BY r.ord)) AS h
            FROM gold_aa_internal.tour_place_read r GROUP BY r.tour_id),
    stale AS (SELECT COALESCE(v.tour_id, s.tour_id) AS tour_id FROM v FULL JOIN s ON s.tour_id = v.tour_id
               WHERE v.h IS DISTINCT FROM s.h)"""
STALE_SQL = f"WITH {STALE_CTE} SELECT tour_id::text AS tour_id FROM stale ORDER BY tour_id"

DELETE_SQL = "DELETE FROM gold_aa_internal.tour_place_read WHERE tour_id = $1::uuid"
# The tour key is a plain uuid equality, pushed into the security_barrier view (432: atoms read per live tour).
INSERT_SQL = """
    INSERT INTO gold_aa_internal.tour_place_read (tour_id, ord, day_number, destination_id, destination_name, lat, lng,
                                                  activity_types, located_by, precision)
    SELECT p.tour_id, row_number() OVER (ORDER BY p.day_number NULLS LAST, p.position)::int, p.day_number,
           p.destination_id, p.destination_name, p.lat, p.lng, COALESCE(p.activity_types, ARRAY[]::text[]),
           p.located_by, p.precision
      FROM catalog.v_tour_place p
     WHERE p.tour_id = $1::uuid AND p.destination_id IS NOT NULL"""


async def stale_tours(conn: Any) -> list[str]:
    """The tours whose stored rows differ from catalog.v_tour_place (``conn`` inside a transaction)."""
    await conn.execute(NO_TENANT_SQL)
    return [r["tour_id"] for r in await conn.fetch(STALE_SQL)]


async def refresh_tour(conn: Any, tour_id: str) -> int:
    """Rewrite one tour's rows from the view (``conn`` inside a transaction). Returns the rows written."""
    await conn.execute(NO_TENANT_SQL)
    await conn.execute(DELETE_SQL, tour_id)
    status = await conn.execute(INSERT_SQL, tour_id)
    return int(str(status).rsplit(" ", 1)[-1] or 0)


async def refresh_stale(pool: Any) -> dict:
    """Find the stale tours, rewrite each in its own transaction. {"stale", "refreshed", "rows"}."""
    async with pool.acquire() as conn:
        async with conn.transaction():
            tours = await stale_tours(conn)
    rows = 0
    for tour_id in tours:
        async with pool.acquire() as conn:
            async with conn.transaction():
                rows += await refresh_tour(conn, tour_id)
    return {"stale": len(tours), "refreshed": len(tours), "rows": rows}


__all__ = ["DELETE_SQL", "INSERT_SQL", "KIND", "STALE_CTE", "STALE_SQL", "TABLE", "refresh_stale",
           "refresh_tour", "stale_tours"]
