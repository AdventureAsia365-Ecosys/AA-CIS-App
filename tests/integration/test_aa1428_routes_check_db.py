"""AA-1428 (S315) — the tour sync check ``routes_of_todays_moments`` agrees with route detection and finishes in time.

On Dev the first version of this check never finished inside its 60 s timeout: atom_ranking is rewritten by every
recompute, its statistics go stale, the planner guessed 1 moment for thousands and joined two derived row sets in a
pairwise loop. These tests pin:

1. the result on a small catalogue: the routes ``run_route_detection`` writes (islands of consecutive days, spans of
   at most five days, a trailing one-day span joined to the one before, at least two days and two places) are exactly
   what the check expects, so it says 0; a missing route and a route nobody should have are found;
2. the time: on a Dev-sized catalogue of invented tours whose ranking statistics are stale, every check of the
   registry ends well inside the default check timeout (a quarter of the setting's seeded default).

Each test runs in one transaction that is rolled back. Invented tours and places only."""
import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.insert(0, os.path.dirname(__file__))
from services.acp_contract import route_detection  # noqa: E402
from services.tour_sync import policy, registry, runner  # noqa: E402
import _tour_sync_scale  # noqa: E402
from _tour_sync_live_shape import live_shape  # noqa: E402
from test_aa1428_tour_change_follow_db import OnePool, _tour  # noqa: E402
from test_aa1428_tour_change_follow_db import conn  # noqa: E402,F401  (the fixture)

CHECK = registry.BY_ID["routes_of_todays_moments"]

# per tour: (day, segment suffix, place, excluded) of each ranked moment
CATALOGUE = {
    "seven": [(d, f"d{d}", f"Velmora stop {d}", False) for d in range(1, 8)] + [(2, "d2B", "Velmora stop 2b", False)],
    "six": [(d, f"d{d}", f"Corran stop {d}", False) for d in range(1, 7)],
    "gap": [(1, "d1", "Ostrel quay", False), (2, "d2", "Ostrel mill", False),
            (4, "d4", "Ostrel ridge", False), (5, "d5", "Ostrel cove", False)],
    "one_place": [(1, "d1", "Brenna square", False), (2, "d2", "Brenna square", False)],
    "excluded_day": [(3, "d3", "Talis gate", False), (4, "d4", "Talis road", True)],
    "eleven": [(d, f"d{d}", f"Marrow stop {d}", False) for d in range(1, 12)],
}
# what derive_routes gives for them: (first_day, last_day) per tour
EXPECTED = {"seven": {(1, 5), (6, 7)}, "six": {(1, 6)}, "gap": {(1, 2), (4, 5)}, "one_place": set(),
            "excluded_day": set(), "eleven": {(1, 5), (6, 11)}}


async def _clean(conn) -> None:  # noqa: F811
    await conn.execute("DELETE FROM acp_contract.atom_ranking")
    await conn.execute("DELETE FROM acp_contract.atom_segment_member")
    await conn.execute("UPDATE acp_contract.route SET superseded_at = now() WHERE superseded_at IS NULL")


async def _catalogue(conn) -> dict[str, str]:  # noqa: F811
    await _clean(conn)
    tours = {}
    for name, moments in CATALOGUE.items():
        tour, _version = await _tour(conn)
        tours[name] = tour
        for day, suffix, place, excluded in moments:
            segment, atom = f"zz1428_{name}_{suffix}", f"zz1428_{name}_{suffix}_atom"
            await conn.execute("INSERT INTO acp_contract.atom_segment (segment_id, canonical_place, canonical_action) "
                               "VALUES ($1, $2, 'visit')", segment, place)
            await conn.execute("INSERT INTO acp_contract.tour_atoms (atom_id, tour_id, text, itinerary_day, "
                               "owner_scope, place, action) VALUES ($1, $2::uuid, 'Invented fact', $3, 'platform', "
                               "$4, 'visit')", atom, tour, day, place)
            await conn.execute("INSERT INTO acp_contract.atom_segment_member (segment_id, atom_id) VALUES ($1, $2)",
                               segment, atom)
            for market in ("US", "AU"):
                await conn.execute("INSERT INTO acp_contract.atom_ranking (market, tour_id, segment_id, "
                                   "excluded_reason) VALUES ($1, $2::uuid, $3, $4)", market, tour, segment,
                                   "transit" if excluded else None)
    await route_detection.run_route_detection(OnePool(conn))
    return tours


async def _check(conn) -> dict:  # noqa: F811
    return dict(await conn.fetchrow(CHECK.sql))


@pytest.mark.asyncio
async def test_the_check_expects_exactly_the_routes_route_detection_writes(conn):  # noqa: F811
    tours = await _catalogue(conn)
    for name, tour in tours.items():
        rows = await conn.fetch("SELECT first_day, last_day, ordered_segment_ids FROM acp_contract.route "
                                "WHERE tour_id = $1::uuid AND superseded_at IS NULL", tour)
        assert {(r["first_day"], r["last_day"]) for r in rows} == EXPECTED[name], name
    seven = await conn.fetchval("SELECT ordered_segment_ids FROM acp_contract.route WHERE tour_id = $1::uuid "
                                "AND superseded_at IS NULL AND first_day = 1", tours["seven"])
    # two moments on day 2: byte order of the Segment id, as derive_routes sorts them
    assert json.loads(seven)[1:3] == ["zz1428_seven_d2", "zz1428_seven_d2B"]
    assert await _check(conn) == {"n": 0, "examples": None}


@pytest.mark.asyncio
async def test_a_missing_route_and_a_route_nobody_should_have_are_found(conn):  # noqa: F811
    tours = await _catalogue(conn)
    await conn.execute("UPDATE acp_contract.route SET superseded_at = now() WHERE tour_id = $1::uuid "
                       "AND superseded_at IS NULL AND first_day = 6", tours["eleven"])
    await conn.execute("INSERT INTO acp_contract.route (route_id, tour_id, hub_name, first_day, last_day, "
                       "ordered_segment_ids) VALUES ($1 || ':1-2', $1::uuid, 'Brenna', 1, 2, "
                       "'[\"zz1428_one_place_d1\", \"zz1428_one_place_d2\"]')", tours["one_place"])
    row = await _check(conn)
    assert row["n"] == 2
    assert sorted(row["examples"]) == sorted([tours["eleven"], tours["one_place"]])


def _budget_s() -> float:
    """A quarter of the seeded default of the check timeout (cis.ops.tour_sync_check_timeout_s)."""
    seed = json.loads((Path(__file__).resolve().parents[2] / "shared/settings/compiled_defaults.json").read_text())
    entry = next(d for d in seed["definitions"] if d["key"] == policy.TIMEOUT_KEY)
    return int(entry["default_value"]) / 4


async def _stale_ranking_statistics(conn) -> None:  # noqa: F811
    """The planner's view right after a recompute swapped the ranking: it last saw no current row."""
    await conn.execute("CREATE TEMP TABLE zz_current ON COMMIT DROP AS SELECT market, tour_id, segment_id, version "
                       "FROM acp_contract.atom_ranking WHERE superseded_at IS NULL")
    await conn.execute("UPDATE acp_contract.atom_ranking SET superseded_at = now() WHERE superseded_at IS NULL")
    await conn.execute("ANALYZE acp_contract.atom_ranking")
    await conn.execute("UPDATE acp_contract.atom_ranking r SET superseded_at = NULL FROM zz_current z "
                       "WHERE (r.market, r.tour_id, r.segment_id, r.version) = "
                       "(z.market, z.tour_id, z.segment_id, z.version)")


@pytest.mark.asyncio
async def test_every_check_ends_well_inside_the_timeout_on_a_dev_sized_catalogue(conn):  # noqa: F811
    await live_shape(conn)
    await _tour_sync_scale.build(conn)
    await _stale_ranking_statistics(conn)
    budget = _budget_s()
    slow = {}
    for check in registry.CHECKS:
        out = await runner.run_check(conn, check, int(budget))
        if out["state"] == runner.ERROR or out["ms"] >= budget * 1000:
            slow[check.id] = (out["state"], out.get("error"), out["ms"])
    assert slow == {}
    # the catalogue is big enough to matter: thousands of moments, hundreds of tours with routes to expect
    assert (await runner.run_check(conn, CHECK, int(budget)))["n"] > 500
