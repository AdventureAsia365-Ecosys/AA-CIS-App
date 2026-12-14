"""AA-1413 (CIS 541) — the Drive source registry (shared.drive_source): the reads of Content > Photos > Sources, the
Preview's suggestions and the one-job-per-source enqueue of Sync now and POST /admin/photos/sync.

The routes are in api/routers/admin_photo_sources.py; the sync of one source is services/jobs/photo_sync_job.py.
"""
from __future__ import annotations

import json
import re
from typing import Optional

SOURCE_KINDS = ("auto", "tour_folders", "place_library", "sheets", "root")

# Every source (or one: $1) with its country's name, the photos it stored, gone and in error, and its latest job.
SOURCES_SQL = """
    SELECT s.id::text AS id, s.country_iso2, c.name AS country, s.drive_id, s.label, s.kind, s.supplier_hint, s.active,
           s.last_walk_at, s.last_ok_at, s.last_error, s.counts, s.created_by, s.created_at, s.updated_at,
           (SELECT count(*) FROM shared.place_photo p WHERE p.drive_source_id = s.id AND p.status <> 'gone')
               AS photos_stored,
           (SELECT count(*) FROM shared.place_photo p WHERE p.drive_source_id = s.id AND p.status = 'gone')
               AS photos_gone,
           (SELECT count(*) FROM shared.place_photo p WHERE p.drive_source_id = s.id AND p.status = 'error')
               AS photos_error,
           j.id::text AS job_id, j.status AS job_status, j.created_at AS job_created_at
      FROM shared.drive_source s
      JOIN shared.countries c ON c.iso2 = s.country_iso2
      LEFT JOIN LATERAL (SELECT id, status, created_at FROM shared.job
                          WHERE kind = 'photo_sync' AND payload ->> 'source_id' = s.id::text
                          ORDER BY created_at DESC LIMIT 1) j ON true
     WHERE ($1::uuid IS NULL OR s.id = $1::uuid)
     ORDER BY c.name, s.label, s.id"""

ACTIVE_JOB_SQL = """SELECT id::text AS id, status FROM shared.job
                     WHERE kind = 'photo_sync' AND status IN ('queued', 'running') AND payload ->> 'source_id' = $1
                     ORDER BY created_at DESC LIMIT 1"""


def source_row(row) -> dict:
    """One SOURCES_SQL row as the page reads it (times as ISO text, counts as an object, no key in an error)."""
    d = dict(row)
    for k in ("last_walk_at", "last_ok_at", "created_at", "updated_at", "job_created_at"):
        d[k] = d[k].isoformat() if d.get(k) else None
    counts = d.get("counts")
    d["counts"] = json.loads(counts) if isinstance(counts, str) else (counts or {})
    if d.get("last_error"):
        d["last_error"] = re.sub(r"key=[^&\s'\"]+", "key=***", d["last_error"])
    d["url"] = f"https://drive.google.com/drive/folders/{d['drive_id']}"
    return d


def suggest_kind(walked) -> str:
    """The kind a Preview proposes: a flat folder of photos is a place library; no photo but spreadsheets = sheets; no
    photo but child folders = root; else auto."""
    if walked.photos:
        return "place_library" if walked.max_depth == 0 else "auto"
    if walked.sheets:
        return "sheets"
    return "root" if walked.children else "auto"


async def suggest_country(conn, name: str) -> Optional[str]:
    """The ISO-2 code of the one country whose name or alias is a word of the folder name ("SRI-LANKA", "LAOS - TIGER
    TRAIL"), or None (none, or more than one). Staff still pick the country; this only prefills it."""
    text = " " + re.sub(r"[^a-z]+", " ", name.lower()) + " "
    found = set()
    for r in await conn.fetch("SELECT iso2, name, aliases FROM shared.countries"):
        for n in [r["name"], *(r["aliases"] or [])]:
            words = re.sub(r"[^a-z]+", " ", n.lower()).strip()
            if words and f" {words} " in text:
                found.add(r["iso2"].strip())
    return found.pop() if len(found) == 1 else None


async def enqueue_source_sync(pool, source_id: str, payload: dict, actor: Optional[str]) -> tuple[str, bool]:
    """One photo_sync job for one source; the queued or running one when there is already one (a double click, or the
    night run still going)."""
    from services.jobs.photo_sync_job import SCHEDULE_LOCK
    from shared.jobs.registry import enqueue
    async with pool.acquire() as conn:
        async with conn.transaction():
            # the daily run's lock too: it skips a source with a queued job, and Sync now returns the scheduled one
            await conn.execute("SELECT pg_advisory_xact_lock(hashtext($1))", SCHEDULE_LOCK)
            active = await conn.fetchrow(ACTIVE_JOB_SQL, source_id)
            if active:
                return active["id"], False
            return await enqueue(conn, "photo_sync", {**payload, "source_id": source_id, "trigger": "manual"},
                                 created_by=f"admin:{actor or 'unknown'}")
