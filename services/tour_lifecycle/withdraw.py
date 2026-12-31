"""AA-1494: take back the new tours of one import, the counterpart of service.insert_new_sources."""
from __future__ import annotations

# raw_tours.deleted_by of a tour an import undo took away (AA-1494). The import never holds a row against such a tour
# (services/ingestion/tour_match.py, near_duplicate.py): the undo means "as if it was never imported".
UNDO_MARK = "import_undo"
_WITHDRAW_SQL = """
    UPDATE silver_aa_internal.raw_tours rt
       SET source_status = 'trashed'::silver_aa_internal.source_status_enum, deleted_at = NOW(), deleted_by = $2
     WHERE rt.tour_id = ANY($1::uuid[]) AND rt.source_status = 'active' AND rt.source_version = 1
       AND NOT EXISTS (SELECT 1 FROM gold_aa_internal.published_tours p WHERE p.tour_id = rt.tour_id)
    RETURNING rt.tour_id::text AS tour_id
"""


async def withdraw_new_sources(conn, tour_ids: list[str], *, mark: str) -> list[str]:
    """The counterpart of insert_new_sources: trash new keys (version 1, live) that never had a Master. Such a key has
    no served state, no review and no tenant job, so nothing cascades and no event is written (ADR 0015 decision 2); a
    tour with a Master is left alone (retire_source is its way out). Returns the ids it trashed; the caller owns the
    transaction and the audit row."""
    return [r["tour_id"] for r in await conn.fetch(_WITHDRAW_SQL, tour_ids, mark)]
