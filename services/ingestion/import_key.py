"""AA-1488 — what "this file was imported before" means: the same bytes AND the same chosen tabs.

A supplier workbook may hold one tab per country, imported tab by tab. The check used to compare the hash of the whole
file, so the second tab of a workbook came back as "already imported" and nothing of it was saved.

``silver_aa_internal.raw_sources.file_hash`` (unique, 64 characters) now holds :func:`import_key`. A workbook with at
most one tab that can be imported keeps the plain file hash, so the files imported before this change are still known.
An import that failed never blocks a retry: it leaves no source row (one transaction, handler.py), and a source row an
older failed import left behind is ignored here and its key released by :func:`release_failed`.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any, Iterable, Mapping, Optional

_BEFORE_SQL = """
SELECT rs.id, rs.filename, rs.parsed_at
FROM silver_aa_internal.raw_sources rs
LEFT JOIN shared.pipeline_runs pr ON pr.batch_id = rs.batch_id
WHERE rs.file_hash = $1 AND pr.status IS DISTINCT FROM 'ingest_failed'
"""
_RELEASE_SQL = """
UPDATE silver_aa_internal.raw_sources rs SET file_hash = NULL
FROM shared.pipeline_runs pr
WHERE pr.batch_id = rs.batch_id AND rs.file_hash = $1 AND pr.status = 'ingest_failed'
"""
IMPORTED_MESSAGE = "This file was already imported on {when}."
IMPORTED_TABS_MESSAGE = ("These tabs of this file were already imported on {when}. To import other tabs, choose them "
                         "in the details.")


def _several(tabs: list) -> bool:
    return sum(1 for t in tabs if t.importable) > 1


def import_key(file_hash: str, tabs: Iterable[Any]) -> str:
    """The key of one import: the file hash, with the chosen tabs when the workbook has several to choose from.
    ``tabs``: the parser's TabReports (excel_parser.py)."""
    tabs = list(tabs or [])
    if not _several(tabs):
        return file_hash
    chosen = sorted(t.name for t in tabs if t.selected)
    return hashlib.sha256(json.dumps([file_hash, chosen], ensure_ascii=False).encode()).hexdigest()


async def imported_before(conn: Any, key: str) -> Optional[Mapping[str, Any]]:
    """The earlier import of the same file and tabs, or None (a failed one does not count)."""
    return await conn.fetchrow(_BEFORE_SQL, key)


async def release_failed(conn: Any, key: str) -> None:
    """Free the key a failed import of before AA-1488 still holds."""
    await conn.execute(_RELEASE_SQL, key)


def imported_message(before: Mapping[str, Any], tabs: Iterable[Any] = ()) -> str:
    """What the preview says of such a file; a workbook with several tour tabs is told how to import the others."""
    at = before.get("parsed_at")
    message = IMPORTED_TABS_MESSAGE if _several(list(tabs or [])) else IMPORTED_MESSAGE
    return message.format(when=at.date().isoformat() if at else "an earlier date")
