"""Writes of `acp_contract.atom_segment_member` that keep one rule: an atom belongs to ONE Segment.

Called by the segment stage (services/acp_contract/segment_matching.run_segment_matching):

    drop_dead_members   AA-988: member rows of THIS tour's dead atoms (soft-deleted by a re-atomize, or an empty-day
                        marker). Not the active-atom view: an atom of a paused / trashed tour is not dead and keeps its
                        membership for a restore.
    place_members       AA-1428 (S314): the members of the Segments this run writes. The insert is ON CONFLICT DO
                        NOTHING, so an atom that moved to another Segment (its group split, or its tour was matched
                        again) used to keep its old row too: 224 live atoms on Dev sat in 2 or 3 Segments and counted
                        in the score of each. The row of the Segment an atom left now goes first, and a dead atom is
                        never inserted.
    hold_inputs         AA-1428: the stage plans on what it read, then asks Jev (seconds or more), then writes. Two runs
                        can work on one tour (an `a3_atomize` and the tour `recompute` of a staff delete), so the write
                        transactions of all runs go one after another, and each first reads the tour's atoms and
                        memberships again: when they are not the ones it planned on, nothing is written and the run
                        plans again (`plans_again`). Whoever changes an atom AFTER that read queues or runs a segment
                        stage of its own afterwards (the atomize job's next step; the recompute of a staff delete).
    brand_fit_follows   AA-1428: the stored brand-fit scores of the Segments a run changed go in the same transaction
                        (the a3 job clears them itself, for the Segments of its earlier attempts too).

The rows from before this rule are cleaned by scripts/aa1428/double_segment_atoms.py (counts first, DRY RUN).
"""
from __future__ import annotations

import functools
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Iterable

import structlog

logger = structlog.get_logger()

MEMBER_WRITE_LOCK_KEY = "acp:segment_member_write"   # inside the SHARED acp:segment_write lock of the run
MAX_PLANS = 4   # technical-constant: one re-plan per writer that can overlap (a3, recompute, catch-up), then a retry

TOUR_ATOMS_SQL = """
    SELECT ta.atom_id, ta.tour_id, ta.itinerary_day, ta.place, ta.action,
           ta.activity_type,
           coalesce(rt.country, '') AS country
    FROM acp_contract.v_active_tour_atoms ta
    LEFT JOIN silver_aa_internal.raw_tours rt ON rt.tour_id = ta.tour_id
    WHERE ta.tour_id = $1::uuid
      AND ta.place IS NOT NULL AND ta.action IS NOT NULL
"""
ASSIGNED_SQL = """
    SELECT atom_id, segment_id FROM acp_contract.atom_segment_member
    WHERE atom_id = ANY($1::text[])
"""
DEAD_MEMBERS_OF_TOUR_SQL = """
    DELETE FROM acp_contract.atom_segment_member m
     USING acp_contract.tour_atoms ta
     WHERE ta.atom_id = m.atom_id AND ta.tour_id = $1::uuid AND (ta.deleted OR ta.is_empty_marker)
"""
LEFT_MEMBERS_SQL = """
    DELETE FROM acp_contract.atom_segment_member m
     USING unnest($1::text[], $2::text[]) AS x(segment_id, atom_id)
     WHERE m.atom_id = x.atom_id AND m.segment_id <> x.segment_id
"""
INSERT_MEMBER_SQL = """
    INSERT INTO acp_contract.atom_segment_member (segment_id, atom_id)
    SELECT $1::text, ta.atom_id FROM acp_contract.tour_atoms ta
     WHERE ta.atom_id = $2 AND NOT ta.deleted AND NOT ta.is_empty_marker
    ON CONFLICT DO NOTHING
"""


class SegmentInputsChanged(RuntimeError):
    """The tour's atoms or memberships changed between the plan and the write. Nothing was written; retryable."""


@dataclass(frozen=True)
class TourInputs:
    """What one segment run plans on: the tour's matchable atoms and the Segments they are in."""
    atoms: list
    assigned: list

    def same_as(self, other: "TourInputs") -> bool:
        return self._key() == other._key()

    def _key(self) -> tuple:
        atoms = sorted((r["atom_id"], r["itinerary_day"] or 0, r["place"], r["action"], r["activity_type"] or "",
                        r["country"]) for r in self.atoms)
        return atoms, sorted((r["atom_id"], r["segment_id"]) for r in self.assigned)


async def tour_inputs(conn, tour_id: str) -> TourInputs:
    atoms = await conn.fetch(TOUR_ATOMS_SQL, tour_id)
    return TourInputs(atoms, await conn.fetch(ASSIGNED_SQL, [r["atom_id"] for r in atoms]) if atoms else [])


async def hold_inputs(conn, tour_id: str, planned: TourInputs) -> None:
    """First step of the write transaction: one writer at a time until it ends, on the inputs it planned on."""
    await conn.execute("SELECT pg_advisory_xact_lock(hashtext($1))", MEMBER_WRITE_LOCK_KEY)
    if not planned.same_as(await tour_inputs(conn, tour_id)):
        raise SegmentInputsChanged(f"tour {tour_id}: its atoms or Segments changed while this run was planning")


def plans_again(fn):
    """Decorator of a segment run ``fn(tour_id, pool, ...)``: a run whose inputs changed under it starts over (the
    answers it already asked for are cached), at most MAX_PLANS times."""
    @functools.wraps(fn)
    async def wrapper(tour_id, pool, *args, **kwargs):
        for plan in range(1, MAX_PLANS + 1):
            try:
                return await fn(tour_id, pool, *args, **kwargs)
            except SegmentInputsChanged:
                if plan == MAX_PLANS:
                    raise
                logger.info("segment_run_plans_again", tour_id=str(tour_id), plan=plan)
    return wrapper


@asynccontextmanager
async def brand_fit_follows(conn, tour_id: str, on: bool):
    """Inside the write transaction: yields a set to add the written Segment ids to; at the end the stored brand-fit
    scores of every Segment of it, or of the tour, whose label or members changed are deleted. ``on`` False: nothing."""
    from services.export.handler import changed_segments, clear_brand_fit_cache, segment_states, tour_segment_ids

    touched: set[str] = set(await tour_segment_ids(conn, tour_id)) if on else set()
    before = await segment_states(conn, sorted(touched))
    yield touched
    if on:
        after = await segment_states(conn, sorted(touched))
        await clear_brand_fit_cache(conn, changed_segments(before, after, touched))


def rows_affected(status) -> int:
    try:
        return int(str(status).split()[-1])
    except (ValueError, IndexError):
        return 0


async def drop_dead_members(conn, tour_id: str) -> int:
    return rows_affected(await conn.execute(DEAD_MEMBERS_OF_TOUR_SQL, tour_id))


async def place_members(conn, segments: Iterable) -> int:
    """Every live atom of these Segments is a member of its Segment and of no other. Returns the old rows removed."""
    pairs = [(s.id, atom_id) for s in segments for atom_id in s.atom_ids]
    if not pairs:
        return 0
    left = rows_affected(await conn.execute(
        LEFT_MEMBERS_SQL, [sid for sid, _ in pairs], [atom_id for _, atom_id in pairs]))
    await conn.executemany(INSERT_MEMBER_SQL, pairs)
    return left


__all__ = ["ASSIGNED_SQL", "DEAD_MEMBERS_OF_TOUR_SQL", "INSERT_MEMBER_SQL", "LEFT_MEMBERS_SQL", "MAX_PLANS",
           "MEMBER_WRITE_LOCK_KEY", "SegmentInputsChanged", "TOUR_ATOMS_SQL", "TourInputs", "brand_fit_follows",
           "drop_dead_members", "hold_inputs", "place_members", "plans_again", "rows_affected", "tour_inputs"]
