"""AA-1488 — the preview and the save of one import, wherever they run: the job ``tour_import`` (what Import tours uses)
and the synchronous POST /admin/ingest-s3, which gives the same answer in one request.

A preview reads the file, decides every row and writes nothing. A save is services/ingestion/handler.py
``process_file``; ``save_answer`` is what the page gets of it. A refusal the person can act on (an unknown tab, too many
tours, a wrong line of the match list) is a ``ValueError`` or ``upload_limits.FileTooLarge``."""
from __future__ import annotations

import asyncio
import hashlib
import os
import re
import tempfile
from contextlib import suppress
from typing import Any, Mapping, Optional, Sequence

from services.ingestion import import_key as ik, import_steps, match_list, row_checks, upload_limits
from services.ingestion.import_steps import Steps

TENANT_ID = "00000000-0000-0000-0000-000000000001"
_SOURCES_SQL = """
    SELECT filename, s3_path, row_count, parsed_at, parse_errors, file_hash
    FROM silver_aa_internal.raw_sources
    WHERE tenant_id = $1::uuid
    ORDER BY parsed_at DESC LIMIT 20
"""
_ID_IN_FRONT = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}_")


def file_name(s3_key: str) -> str:
    """The name of the file as the person knows it: the stored name without the upload's own id."""
    return _ID_IN_FRONT.sub("", s3_key.split("/")[-1])


def read_workbook(s3: Any, bucket: str, s3_key: str, tabs: Optional[Sequence[str]], parser_class: Any) -> tuple:
    """(parser, records, SHA-256 of the file) of a stored workbook; its copy in /tmp is removed again. Blocks for
    seconds: call it in a thread."""
    path = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as tmp:
            path = tmp.name
            s3.download_fileobj(bucket, s3_key, tmp)
        with open(path, "rb") as fh:
            file_hash = hashlib.sha256(fh.read()).hexdigest()
        parser = parser_class(path, source_file=s3_key, tabs=tabs)
        return parser, parser.parse(), file_hash
    finally:
        if path:
            with suppress(OSError):
                os.unlink(path)


async def preview_file(pool: Any, s3: Any, bucket: str, s3_key: str, *, tabs: Optional[Sequence[str]] = None,
                       matches: Optional[list[dict]] = None, steps: Optional[Steps] = None) -> dict:
    """What a save of this file would do with every row (AA-1415, upload_preview.py). No connection is held while the
    model gates are asked."""
    from services.ingestion.excel_parser import ExcelParser, preview_tabs
    from services.ingestion.jev_gates import assess_rows
    from services.ingestion.near_duplicate import Checker
    from services.ingestion.upload_preview import preview_rows

    steps = steps or Steps()
    await steps.at(import_steps.READING)
    parser, records, file_hash = await asyncio.to_thread(read_workbook, s3, bucket, s3_key, tabs, ExcelParser)
    async with pool.acquire() as conn:
        # AA-1488: the check of the save (the same file and tabs, whatever its name); the tabs are answered too, so the
        # person can choose the others.
        before = await ik.imported_before(conn, ik.import_key(file_hash, parser.tabs))
        if before:
            return {"status": "blocked", "reason": "duplicate_file_hash", "dry_run": True,
                    "message": ik.imported_message(before, parser.tabs), **preview_tabs(parser.tabs)}
        listed = await match_list.load(conn, TENANT_ID, matches or [])

    candidates = records[:upload_limits.limits()["max_tours"]]     # a file above the limit is refused by the save
    # AA-690: the model gates, asked only for rows with a long enough itinerary (AA-1490), as the save does.
    asked = [i for i, r in enumerate(candidates) if row_checks.itinerary_problem(r) is None]
    verdicts = await assess_rows([candidates[i] for i in asked], pool, file_name(s3_key), steps=steps)
    async with pool.acquire() as conn:
        rows = await preview_rows(conn, TENANT_ID, candidates, dict(zip(asked, verdicts)), Checker(conn, TENANT_ID),
                                  listed, steps=steps)
        sources = await conn.fetch(_SOURCES_SQL, TENANT_ID)
    return {
        "status":         "parsed",
        "dry_run":        True,
        "batch_id":       None,
        # AA-1307: the tours in the chosen tabs and how many of them this preview checked (all, up to the limit)
        "tours_found":    len(records),
        "tours_checked":  len(candidates),
        # ready (written), review (held in Duplicate Review), blocked (skipped), warnings (written, empty field)
        **rows.as_dict(),
        "match_list_unused": match_list.unused(listed, records),     # AA-1491: SKUs no row of these tabs has
        "upload_history": [dict(s) for s in sources],
        # AA-1415: every tab of the workbook, its kind and what the import leaves out (never silently).
        **preview_tabs(parser.tabs),
    }


def save_answer(result: Mapping[str, Any]) -> dict:
    """The answer of a save, from what ``process_file`` returned."""
    if result.get("status") == "skipped_duplicate":
        return {"status": "duplicate", "batch_id": None, "tour_count": 0}
    written = result.get("tours_written") or 0
    return {
        "status":        "done",
        "batch_id":      str(result.get("source_id")),
        "tour_count":    written,
        "tours_written": written,
        "tours_staged":  result.get("tours_staged", 0),
        "staged_ids":    result.get("staged_ids", []),
        "rows_parsed":   result.get("rows_parsed"),     # AA-1307: the counts of the file's result card
        "rows_dropped":  result.get("rows_dropped"),    # skipped and failed together; failed = the insert was refused
        "rows_failed":   result.get("rows_failed"),
        "skipped_rows":  result.get("skipped") or [],        # AA-1488: every row not saved, with its reason
        "check_rows":    result.get("checks") or [],         # AA-1490: rows with a finding (check_tours)
        "sku_refused":   result.get("sku_refused") or [],    # AA-1427: rows saved without their SKU
    }
