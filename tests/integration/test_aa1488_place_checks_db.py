"""AA-1488 — the information checks that say what a new tour still lacks, on real Postgres: zero when the tour has it, the
tour's id when it has not. Rolled back; invented tours and places only."""
import os
import sys

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.insert(0, os.path.dirname(__file__))
from services.places.read_model import TABLE  # noqa: E402
from services.tour_sync import registry  # noqa: E402
from services.tour_sync.defs import INFO  # noqa: E402
from test_aa1428_tour_change_follow_db import conn  # noqa: E402,F401  (the fixture)
from test_aa1428_tour_sync_checks_db import _photo, _run, world  # noqa: E402,F401


async def _no_vectors(conn, tour: str) -> None:  # noqa: F811
    await conn.execute("UPDATE geo.tour_place SET embedding = NULL WHERE source_id = $1", tour)


async def _only(conn, tour: str) -> None:  # noqa: F811
    """The other tour of the world leaves the sale, so the counts are about one tour."""
    await conn.execute("UPDATE gold_aa_internal.published_tours SET master_status = 'inactive' "
                       "WHERE tour_id <> $1::uuid", tour)


async def _stated_days(conn, tour: str, days: int) -> None:  # noqa: F811
    await conn.execute("UPDATE silver_aa_internal.raw_tours SET duration = $2 WHERE tour_id = $1::uuid", tour,
                       f"{days} Days")


@pytest.mark.parametrize("check_id", ["tour_not_on_planner_map", "tour_without_own_photo", "tour_without_route"])
def test_the_new_checks_never_fail_a_run(check_id):
    assert registry.BY_ID[check_id].severity == INFO


@pytest.mark.asyncio
async def test_a_tour_opens_on_the_map_from_half_of_its_days(conn, world):  # noqa: F811
    tour = world["tours"][0][0]
    await _only(conn, tour)
    pinned = await conn.fetchval("SELECT count(DISTINCT day_index) FROM geo.tour_place WHERE source_id = $1 "
                                 "AND destination_id IS NOT NULL", tour)
    assert pinned >= 2
    assert (await _run(conn, "tour_not_on_planner_map"))["n"] == 0
    await _stated_days(conn, tour, 2 * pinned)                      # exactly half: opens
    assert (await _run(conn, "tour_not_on_planner_map"))["n"] == 0
    await _stated_days(conn, tour, 2 * pinned + 1)                  # one day more: does not
    assert (await _run(conn, "tour_not_on_planner_map"))["examples"] == [tour]
    await _stated_days(conn, tour, pinned)
    await _no_vectors(conn, tour)                                   # places, but the planner has nothing to pin
    assert (await _run(conn, "tour_not_on_planner_map"))["n"] == 1


@pytest.mark.asyncio
async def test_a_hidden_place_does_not_pin_a_day(conn, world):  # noqa: F811
    tour = world["tours"][0][0]
    await _only(conn, tour)
    await conn.execute("UPDATE shared.destinations SET geo_status = 'suspect'")
    assert (await _run(conn, "tour_not_on_planner_map"))["n"] == 1


@pytest.mark.asyncio
async def test_without_a_graph_another_tours_place_opens_the_map(conn, world):  # noqa: F811
    """The planner's second way: a day at a place where any live tour has a place with a vector."""
    tour = world["tours"][0][0]
    await _no_vectors(conn, tour)
    await conn.execute("DELETE FROM geo.tour_stop WHERE source_id = $1", tour)
    assert await conn.fetchval(f"SELECT count(*) FROM {TABLE} WHERE tour_id = $1::uuid", tour) > 0
    assert (await _run(conn, "tour_not_on_planner_map"))["n"] == 0
    await conn.execute(f"DELETE FROM {TABLE} WHERE tour_id = $1::uuid", tour)
    assert (await _run(conn, "tour_not_on_planner_map"))["examples"] == [tour]


@pytest.mark.asyncio
async def test_only_a_matched_photo_is_the_tours_own(conn, world):  # noqa: F811
    tour = world["tours"][0][0]
    await _only(conn, tour)
    assert (await _run(conn, "tour_without_own_photo"))["examples"] == [tour]
    photo = await _photo(conn, tour)
    assert (await _run(conn, "tour_without_own_photo"))["n"] == 0
    await conn.execute("UPDATE shared.place_photo SET status = 'rejected' WHERE id = $1", photo)
    assert (await _run(conn, "tour_without_own_photo"))["n"] == 1


@pytest.mark.asyncio
async def test_a_tour_of_two_days_and_places_needs_a_journey(conn, world):  # noqa: F811
    tour = world["tours"][0][0]
    await _only(conn, tour)
    assert (await _run(conn, "tour_without_route"))["n"] == 0
    await conn.execute("UPDATE acp_contract.route SET superseded_at = now() WHERE tour_id = $1::uuid", tour)
    assert (await _run(conn, "tour_without_route"))["examples"] == [tour]
    await conn.execute("UPDATE acp_contract.tour_atoms SET itinerary_day = 1 WHERE tour_id = $1::uuid", tour)
    assert (await _run(conn, "tour_without_route"))["n"] == 0       # one day is no journey


@pytest.mark.asyncio
async def test_a_journey_must_agree_with_its_hub(conn, world):  # noqa: F811
    tour = world["tours"][0][0]
    check = "routes_of_todays_moments"
    assert (await _run(conn, check))["n"] == 0
    hub = await conn.fetchval("INSERT INTO acp_contract.hub (hub_name) VALUES ('Velmora to Corran') RETURNING hub_id")
    await conn.execute("UPDATE acp_contract.route SET hub_id = $2, hub_name = 'Velmora to Corran' "
                       "WHERE tour_id = $1::uuid AND superseded_at IS NULL", tour, hub)
    assert (await _run(conn, check))["n"] == 0
    await conn.execute("UPDATE acp_contract.hub SET hub_name = 'Corran Loop' WHERE hub_id = $1", hub)
    assert (await _run(conn, check))["examples"] == [tour]
