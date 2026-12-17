"""AA-1428 (S314 tour sync) — two guards of an A3 atomize write: only for the version the tour serves now, and never
over an atom staff deleted.

An `a3_atomize` job carries a snapshot of the text it was queued for. A late attempt of an OLD version (a retry, a job
released by a deploy) used to replace the atoms of the version that is live by then, while the live version's day
fingerprints still matched, so no later run read the days again. `hold_served_version` is asked at the start of a run
and again inside the transaction of every write: it locks the published row (FOR SHARE), so a publish either committed
before (this run stops) or waits for the write and queues its own atomize after it.

A soft delete by staff is marked on the atom (`human_seam_notes`, one `{"kind": "staff_deleted"}` entry, written by
PATCH /admin/atoms/{id} and removed by its undo). The pipeline deletes atoms too (a day that changed, a day that is
gone) and those may come back when the text names them again; a staff delete stays. Deletes from before the mark are
read from the `source_fanout` job each one queued, for as long as that job is kept.
"""
from __future__ import annotations

from typing import Optional

STAFF_DELETED = "staff_deleted"

SERVED_VERSION_SQL = """
    SELECT pt.generated_content_id::text AS version_id
      FROM gold_aa_internal.published_tours pt
     WHERE pt.tour_id = $1::uuid AND pt.deleted_at IS NULL
"""

STAFF_DELETED_SQL = f"""
    SELECT ta.atom_id FROM acp_contract.tour_atoms ta
     WHERE ta.tour_id = $1::uuid AND ta.deleted
       AND ta.human_seam_notes @> '[{{"kind": "{STAFF_DELETED}"}}]'::jsonb
    UNION
    SELECT d.atom_id FROM (
        SELECT DISTINCT ON (j.payload->>'source_ref') j.payload->>'source_ref' AS atom_id,
               j.payload->>'reason' AS reason
          FROM shared.job j
         WHERE j.kind = 'source_fanout' AND j.payload->>'source_kind' = 'atom' AND j.payload->>'tour_id' = $1::text
         ORDER BY j.payload->>'source_ref', j.created_at DESC) d
      JOIN acp_contract.tour_atoms ta ON ta.atom_id = d.atom_id AND ta.deleted
     WHERE d.reason = 'atom_deleted'
"""

# The value of human_seam_notes after a staff delete / after its undo (one mark at most; other notes are kept).
NOTES_WITHOUT_MARK = f"""COALESCE((SELECT jsonb_agg(e.note) FROM jsonb_array_elements(
    CASE WHEN jsonb_typeof(human_seam_notes) = 'array' THEN human_seam_notes ELSE '[]'::jsonb END) AS e(note)
    WHERE e.note->>'kind' IS DISTINCT FROM '{STAFF_DELETED}'), '[]'::jsonb)"""
NOTES_WITH_MARK = (f"{NOTES_WITHOUT_MARK} || jsonb_build_array("
                   f"jsonb_build_object('kind', '{STAFF_DELETED}', 'at', now()))")


class AtomizeSuperseded(Exception):
    """The tour serves another version than the one this atomize was queued for: nothing (more) of it is written."""

    def __init__(self, version_id: str, served: str):
        super().__init__(version_id, served)
        self.version_id = version_id
        self.served = served

    def __str__(self) -> str:
        return f"version {self.version_id} is no longer the served one ({self.served})"


async def hold_served_version(conn, tour_id: str, version_id: Optional[str], *, lock: bool = False) -> None:
    """Raise AtomizeSuperseded when the tour serves another version. ``lock``: inside the write's transaction, hold the
    published row until it ends. A tour with no published row (nothing to compare with) and a run without a version
    are let through."""
    if not version_id:
        return
    served = await conn.fetchval(SERVED_VERSION_SQL + (" FOR SHARE" if lock else ""), str(tour_id))
    if served is not None and str(served) != str(version_id):
        raise AtomizeSuperseded(str(version_id), str(served))


async def staff_deleted_atoms(conn, tour_id: str) -> set[str]:
    """The atoms of the tour a person deleted and nobody brought back."""
    return {r["atom_id"] for r in await conn.fetch(STAFF_DELETED_SQL, str(tour_id))}


__all__ = ["AtomizeSuperseded", "NOTES_WITHOUT_MARK", "NOTES_WITH_MARK", "SERVED_VERSION_SQL", "STAFF_DELETED",
           "STAFF_DELETED_SQL", "hold_served_version", "staff_deleted_atoms"]
