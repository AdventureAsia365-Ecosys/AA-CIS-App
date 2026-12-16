"""Writes of `acp_contract.atom_segment_member` that keep one rule: an atom belongs to ONE Segment.

Called by the segment stage inside its write transaction (services/acp_contract/segment_matching.run_segment_matching):

    drop_dead_members   AA-988: member rows of THIS tour's dead atoms (soft-deleted by a re-atomize, or an empty-day
                        marker). Not the active-atom view: an atom of a paused / trashed tour is not dead and keeps its
                        membership for a restore.
    place_members       AA-1428 (S314): the members of the Segments this run writes. The insert is ON CONFLICT DO
                        NOTHING, so an atom that moved to another Segment (its group split, or its tour was matched
                        again) used to keep its old row too: 224 live atoms on Dev sat in 2 or 3 Segments and counted
                        in the score of each. The row of the Segment an atom left now goes first.

The rows from before this rule are cleaned by scripts/aa1428/double_segment_atoms.py (counts first, DRY RUN).
"""
from __future__ import annotations

from typing import Iterable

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
    VALUES ($1, $2)
    ON CONFLICT DO NOTHING
"""


def rows_affected(status) -> int:
    try:
        return int(str(status).split()[-1])
    except (ValueError, IndexError):
        return 0


async def drop_dead_members(conn, tour_id: str) -> int:
    return rows_affected(await conn.execute(DEAD_MEMBERS_OF_TOUR_SQL, tour_id))


async def place_members(conn, segments: Iterable) -> int:
    """Every atom of these Segments is a member of its Segment and of no other. Returns the old rows removed."""
    pairs = [(s.id, atom_id) for s in segments for atom_id in s.atom_ids]
    if not pairs:
        return 0
    left = rows_affected(await conn.execute(
        LEFT_MEMBERS_SQL, [sid for sid, _ in pairs], [atom_id for _, atom_id in pairs]))
    await conn.executemany(INSERT_MEMBER_SQL, pairs)
    return left


__all__ = ["DEAD_MEMBERS_OF_TOUR_SQL", "INSERT_MEMBER_SQL", "LEFT_MEMBERS_SQL", "drop_dead_members",
           "place_members", "rows_affected"]
