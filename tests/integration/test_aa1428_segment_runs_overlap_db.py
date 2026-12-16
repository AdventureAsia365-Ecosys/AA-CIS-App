"""AA-1428 (S314 tour sync) on real Postgres: segment runs of one tour that overlap.

The stage reads the tour's atoms and memberships, asks the model which places are the same (seconds or more), then
writes. Meanwhile an atomize, a staff delete or another segment run can change them. Two connections, committed rows:

* a run whose atoms changed while it was planning writes nothing of that plan: the newer membership stays and an atom
  that was retired meanwhile is in no Segment;
* two runs that planned on the same state write one after the other, and every atom ends in one Segment;
* a run whose inputs never hold still stops with a retryable error and nothing written;
* the stored brand-fit scores of the Segments a run changes go with the write, the others stay.

Invented tours and places only; the model is a fake ($0)."""
import asyncio
import os
import sys
import uuid
from unittest.mock import patch

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.insert(0, os.path.dirname(__file__))
from services.acp_contract import segment_matching, segment_members  # noqa: E402
from test_aa1428_tour_change_follow_db import DSN, MASTER, _tour  # noqa: E402

PLACES = (("Velmora Canal", "walk"), ("Velmora Mill", "visit"), ("Corran Ridge", "climb"))
MEMBERS_SQL = """SELECT a.place, a.deleted, m.segment_id FROM acp_contract.atom_segment_member m
                   JOIN acp_contract.tour_atoms a ON a.atom_id = m.atom_id WHERE a.tour_id = $1::uuid ORDER BY 1"""


@pytest_asyncio.fixture
async def pool():
    p = await asyncpg.create_pool(DSN, min_size=2, max_size=8, server_settings={"app.tenant_id": MASTER})
    yield p
    await p.close()


@pytest_asyncio.fixture
async def tour(pool):
    """One published tour with three atoms, committed; gone again after the test."""
    async with pool.acquire() as conn:
        tour, _version = await _tour(conn)
    for place, action in PLACES:
        await _atom(pool, tour, place, action)
    yield tour
    async with pool.acquire() as conn:
        segments = [r["segment_id"] for r in await conn.fetch(MEMBERS_SQL, tour)]
        for sql in ("DELETE FROM acp_contract.atom_segment_member WHERE atom_id IN (SELECT atom_id FROM "
                    "acp_contract.tour_atoms WHERE tour_id = $1::uuid)",
                    "DELETE FROM acp_contract.tour_atoms WHERE tour_id = $1::uuid",
                    "DELETE FROM gold_aa_internal.published_tours WHERE tour_id = $1::uuid",
                    "DELETE FROM silver_aa_internal.generated_content WHERE tour_id = $1::uuid",
                    "DELETE FROM silver_aa_internal.raw_tours WHERE tour_id = $1::uuid"):
            await conn.execute(sql, tour)
        await conn.execute("DELETE FROM acp_shared.debate_brand_fit_cache WHERE segment_id = ANY($1::text[])", segments)
        await conn.execute("DELETE FROM acp_contract.atom_segment s WHERE s.segment_id = ANY($1::text[]) AND NOT EXISTS "
                           "(SELECT 1 FROM acp_contract.atom_segment_member m WHERE m.segment_id = s.segment_id)",
                           segments)


async def _atom(pool, tour, place, action) -> None:
    await pool.execute("INSERT INTO acp_contract.tour_atoms (atom_id, tour_id, text, itinerary_day, place, action, "
                       "activity_type, owner_scope) VALUES ($1, $2::uuid, 'zz1428', 1, $3, $4, 'culture', 'platform')",
                       f"zz1428{uuid.uuid4().hex}", tour, place, action)


async def _retire(pool, tour, place) -> None:
    await pool.execute("UPDATE acp_contract.tour_atoms SET deleted = true WHERE tour_id = $1::uuid AND place = $2",
                       tour, place)


def _planning(*steps):
    """The model step of the next runs: each runs its ``step`` (or nothing) while the plan is being made."""
    left, calls = list(steps), []

    async def apart(_pool, _new, _db):
        calls.append(1)
        if left:
            await left.pop(0)()
        return frozenset(), 0
    return patch.object(segment_matching, "_apart_pairs", apart), calls


async def _members(pool, tour) -> dict:
    rows = await pool.fetch(MEMBERS_SQL, tour)
    assert len(rows) == len({r["place"] for r in rows}), "an atom sits in more than one Segment"
    assert not any(r["deleted"] for r in rows), "a dead atom is a member"
    return {r["place"]: r["segment_id"] for r in rows}


@pytest.mark.asyncio
async def test_a_run_never_writes_the_plan_of_atoms_that_changed_meanwhile(pool, tour):
    async def a_newer_run_lands():
        await _retire(pool, tour, "Velmora Mill")
        await _atom(pool, tour, "Velmora Bridge", "cross")
        await segment_matching.run_segment_matching(tour, pool)
        newer.update(await _members(pool, tour))

    newer: dict = {}
    fake, calls = _planning(a_newer_run_lands)
    with fake:
        await segment_matching.run_segment_matching(tour, pool)
    assert set(newer) == {"Velmora Canal", "Velmora Bridge", "Corran Ridge"}
    assert await _members(pool, tour) == newer
    assert len(calls) == 3                                       # the stale plan, the newer run, the new plan


@pytest.mark.asyncio
async def test_two_runs_that_planned_together_write_one_after_the_other(pool, tour):
    both = asyncio.Event()
    waiting = []

    async def wait_for_the_other():
        waiting.append(1)
        if len(waiting) == 2:
            both.set()
        await asyncio.wait_for(both.wait(), 10)

    fake, calls = _planning(wait_for_the_other, wait_for_the_other)
    with fake:
        await asyncio.gather(*(segment_matching.run_segment_matching(tour, pool) for _ in range(2)))
    assert set(await _members(pool, tour)) == {p for p, _a in PLACES} and len(calls) == 3


@pytest.mark.asyncio
async def test_inputs_that_never_hold_still_end_in_a_retryable_error(pool, tour):
    async def another_atom():
        await _atom(pool, tour, f"Velmora Step {uuid.uuid4().hex[:6]}", "cross")

    fake, calls = _planning(*[another_atom] * segment_members.MAX_PLANS)
    with fake, pytest.raises(segment_members.SegmentInputsChanged):
        await segment_matching.run_segment_matching(tour, pool)
    assert len(calls) == segment_members.MAX_PLANS and await _members(pool, tour) == {}


@pytest.mark.asyncio
async def test_a_dead_atom_is_never_inserted(pool, tour):
    await _retire(pool, tour, "Velmora Mill")
    atoms = [r["atom_id"] for r in await pool.fetch("SELECT atom_id FROM acp_contract.tour_atoms WHERE tour_id = "
                                                    "$1::uuid", tour)]
    segment = type("S", (), {"id": "zz1428_dead", "atom_ids": atoms})
    async with pool.acquire() as conn:
        tr = conn.transaction()
        await tr.start()
        await conn.execute("INSERT INTO acp_contract.atom_segment (segment_id, canonical_place, canonical_action) "
                           "VALUES ('zz1428_dead', 'x', 'y')")
        await segment_members.place_members(conn, [segment])
        rows = await conn.fetch(MEMBERS_SQL, tour)
        await tr.rollback()
    assert [r["place"] for r in rows] == ["Corran Ridge", "Velmora Canal"]


@pytest.mark.asyncio
@pytest.mark.parametrize("clear", [True, False])
async def test_the_brand_fit_scores_of_a_changed_segment_go_with_the_write(pool, tour, clear):
    fake, _calls = _planning()
    with fake:
        await segment_matching.run_segment_matching(tour, pool)
        own = await _members(pool, tour)
        for segment in own.values():
            await pool.execute("INSERT INTO acp_shared.debate_brand_fit_cache (tenant_id, segment_id, brand_version, "
                               "judge_score, brand_fit_score, cross_brand_distinct, mission_present) SELECT tenant_id, "
                               "$1, 1, 1, 1, 1, true FROM shared.tenants LIMIT 1", segment)
        await _retire(pool, tour, "Velmora Mill")
        await segment_matching.run_segment_matching(tour, pool, clear_brand_fit=clear)
    left = {r["segment_id"] for r in await pool.fetch("SELECT segment_id FROM acp_shared.debate_brand_fit_cache "
                                                      "WHERE segment_id = ANY($1::text[])", list(own.values()))}
    await pool.execute("DELETE FROM acp_shared.debate_brand_fit_cache WHERE segment_id = ANY($1::text[])",
                       list(own.values()))
    assert left == {s for p, s in own.items() if p != "Velmora Mill" or not clear}
