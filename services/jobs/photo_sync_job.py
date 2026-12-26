"""AA-708 — `photo_sync` job kind: copy the content team's photos from Google Drive to S3 and match them to tours and
destinations (services/photos/sync.py). No paid model calls.

AA-1413 (CIS 541): one job syncs ONE Drive source of shared.drive_source (Content > Photos > Sources; the hard-coded
folder list is gone).

Payload: {"source_id": uuid, "limit": int|None (trial: photos of the source, never marks gone), "dry_run": bool,
          "match_destinations": bool (default False: a photo without a destination gets one when its label names
          exactly one place of its tour; True also re-matches the automatic destinations of the tours whose places
          were read — see sync.sync_folder, AA-671 S257; a hand-set destination never changes),
          "trigger": "schedule" | "manual" (default "manual"; copied into the result)}
A job queued before CIS 541 carries {"folders": [{"country", "folder_id"}]}: each folder is resolved to its source by
Drive id (the seed holds the seven old folders).

The run: read the source (and its country's name), walk the whole tree (drive.walk_tree, depth = setting
cis.photos.sync_walk_max_depth), sync the photos (per-run download cap = setting cis.photos.sync_max_new_per_run),
then — only after a COMPLETE walk, not a trial (limit) and not a dry run — mark the source's files the walk no longer
saw as gone. The walk does not enter a folder that is another registered source (its rows below that folder are not
gone: they move to that source on its next sync). The source row gets last_walk_at / last_ok_at / last_error and the
run's counts (the Sources page). A failed walk writes nothing but last_walk_at and last_error. Jobs of this kind run
up to cis.photos.sync_max_parallel_sources at once (the worker reads the cap on every claim: JobKind.concurrency_cap).

AA-844: a daily schedule (AA-CIS-Infra ops-probe Lambda, 21:00 UTC = 04:00 ICT) calls POST /admin/photos/sync/schedule
-> enqueue_scheduled(): one incremental job per active source, idempotency key photo_sync:<source_id>:<day> (two
sources of one country both run the same night). /admin/photos/summary reports the latest scheduled day
(last_scheduled, one entry per source).

AA-1367: each result carries the folder rules (folders_by_sku / _by_name / _unmatched / _sku_duplicate), the photos
matched by SKU and by name, the active tours of the country without a SKU and folder_report (the folders still to
rename). The name fallback follows the setting cis.content.photo_sync.name_fallback.

AA-1414 (CIS 548): a source with link rows (services/photos/folder_links.py) reports folder_links (folders per state),
link_changes (every folder whose tour changed, or new in the review list) and links_saved.

AA-1480 (CIS 572): the last step checks the files of the photos marked since the last run (place_photo.cdn_in_sync)
against the S3 tag that closes a rejected photo on the photos CDN (services/photos/reject_tag.py), at most
cis.photos.sync_max_new_per_run photos a run; the result is reject_tags {pending, checked, closed, failed}, and a
failure counts as an error of the run.
"""
from __future__ import annotations

import json
import re
from datetime import timezone
from typing import Optional

import asyncpg
import boto3
import structlog

from services.photos import policy
from shared import settings
from shared.jobs.registry import JobContext, NonRetryable, job_kind

logger = structlog.get_logger()

KIND = "photo_sync"

# The source row and its country's name (the spelling raw_tours.country and place_photo.country use, CIS 288).
SOURCE_SQL = """
    SELECT s.id::text AS id, s.drive_id, s.label, s.kind, s.active, s.country_iso2, c.name AS country
      FROM shared.drive_source s JOIN shared.countries c ON c.iso2 = s.country_iso2
     WHERE s.id = $1::uuid"""
SOURCE_BY_DRIVE_SQL = "SELECT id::text AS id FROM shared.drive_source WHERE drive_id = $1"
# The Drive ids of every other source (active or not): a walk never enters another source's folder (one file, one
# source).
OTHER_SOURCES_SQL = "SELECT drive_id FROM shared.drive_source WHERE id <> $1::uuid"
SOURCE_DONE_SQL = """
    UPDATE shared.drive_source SET last_walk_at = now(), last_ok_at = now(), last_error = NULL, counts = $2::jsonb,
           updated_at = now()
     WHERE id = $1::uuid"""
SOURCE_FAILED_SQL = """
    UPDATE shared.drive_source SET last_walk_at = now(), last_error = $2, updated_at = now() WHERE id = $1::uuid"""
TOTAL_KEYS = ("images", "downloaded", "reused", "unchanged", "deferred", "too_large", "gone", "matched_tour",
              "matched_destination", "destination_ambiguous", "destination_weak", "unmatched", "errors",
              "matched_by_sku", "matched_by_name", "folders_by_sku", "folders_by_name", "folders_unmatched",
              "folders_sku_duplicate", "folders_sku_conflict", "folders_by_hand", "tours_without_sku",
              "folders_seen", "folders_matched")


def _parallel_ceiling() -> int:
    """The most photo_sync jobs ever claimed at once: the setting's upper bound (the definition), so an administrator
    can raise the setting up to it without a deploy."""
    try:
        return max(1, int(settings.definition(policy.MAX_PARALLEL_SOURCES_KEY).max_value))
    except Exception:  # noqa: BLE001 — import must not fail on a settings problem
        return 1


def _scrub(text: str) -> str:
    return re.sub(r"key=[^&\s'\"]+", "key=***", text)[:2000]


async def _resolve_sources(conn, payload: dict) -> list[str]:
    if payload.get("source_id"):
        return [str(payload["source_id"])]
    out = []
    for f in payload.get("folders") or []:
        sid = await conn.fetchval(SOURCE_BY_DRIVE_SQL, f.get("folder_id"))
        if not sid:
            raise NonRetryable(f"no Drive source for folder {f.get('folder_id')!r} (add it in Photos > Sources)")
        out.append(sid)
    if not out:
        raise NonRetryable("the payload names no source_id")
    return out


async def _check_readable(client, drive_id: str) -> None:
    """The reader key can open the source itself. Drive answers a listing of a folder it cannot open with an EMPTY
    list, not an error: without this check a source whose sharing was turned off would walk as empty and complete,
    and every photo of it would be marked gone."""
    from services.photos.drive import DriveError
    try:
        await client.get_file(drive_id)
    except DriveError as e:
        if e.status in (403, 404):
            raise NonRetryable("the reader key cannot open this Drive source: set its sharing to "
                               "\"Anyone with the link: Viewer\"") from None
        raise


async def _gone(conn, source: dict, walked, *, limit, dry_run) -> tuple[int, Optional[str]]:
    """(rows marked gone, why none were): only after a complete, unlimited, real walk of a photo source that saw at
    least one photo (an empty walk of a source is never read as "every file was deleted")."""
    from services.photos.sync import PHOTO_KINDS, mark_gone
    if limit or dry_run or source["kind"] not in PHOTO_KINDS:
        return 0, None
    if not walked.complete:
        return 0, "incomplete_walk"
    if not walked.photos:
        return 0, "empty_walk"
    return await mark_gone(conn, source_id=source["id"], root_id=source["drive_id"],
                           seen=[w.file.id for w in walked.photos],
                           skip_paths=tuple(n["path"] for n in walked.nested_sources)), None


async def sync_one_source(conn, client, s3, source: dict, *, limit: Optional[int], dry_run: bool, match_dest: bool,
                          progress=None) -> dict:
    """Walk and sync one source; update its row. Raises on a failed walk (the row gets last_error)."""
    from services.photos.drive import walk_tree
    from services.photos.sync import sync_folder

    scale = await policy.scale_policy()
    try:
        await _check_readable(client, source["drive_id"])
        # every other registered source (active or not) owns its own folder: this walk does not enter it
        others = [r["drive_id"] for r in await conn.fetch(OTHER_SOURCES_SQL, source["id"])]
        walked = await walk_tree(client, source["drive_id"], max_depth=scale.walk_max_depth, other_sources=others)
        res = await sync_folder(conn, client, s3, country=source["country"], root_id=source["drive_id"],
                                limit=limit, dry_run=dry_run, match_destinations=match_dest, progress=progress,
                                source_id=source["id"], kind=source["kind"], walked=walked,
                                max_new=scale.max_new_per_run)
        res["gone"], held = await _gone(conn, source, walked, limit=limit, dry_run=dry_run)
        if held:
            res["gone_not_marked"] = held
        if source["kind"] == "root":
            known = {r["drive_id"] for r in await conn.fetch(
                "SELECT drive_id FROM shared.drive_source WHERE drive_id = ANY($1::text[])",
                [ch["id"] for ch in walked.children])}
            res["children"] = len(walked.children)
            res["children_unconfirmed"] = sum(1 for ch in walked.children if ch["id"] not in known)
    except Exception as e:
        if not dry_run:
            await conn.execute(SOURCE_FAILED_SQL, source["id"], _scrub(f"{type(e).__name__}: {e}"))
        raise
    res["label"] = source["label"]
    if not dry_run:
        counts = {k: v for k, v in res.items() if k not in ("folder_report", "folder_report_truncated", "label",
                                                            "country", "source_id", "link_changes")}
        await conn.execute(SOURCE_DONE_SQL, source["id"], json.dumps(counts, default=str))
    return res


# AA-1425 (lesson S313): deploy_blocking. A deploy released two running syncs (Laos, Sri Lanka) mid-walk at 02:26Z;
# the deploy gate now waits for a running sync, or one due within 15 min, before the roll.
@job_kind(KIND, concurrency=_parallel_ceiling(), concurrency_cap=policy.max_parallel_sources, max_attempts=2,
          expected_seconds=1800, deploy_blocking=True)
async def run(ctx: JobContext) -> dict:
    from services.photos.drive import DriveClient, load_credentials
    from services.photos import reject_tag
    from services.photos.place_recheck import enqueue_after_places
    from services.photos.sync import fill_destination_covers
    from shared.secrets import get_database_url

    limit = ctx.payload.get("limit")
    dry_run = bool(ctx.payload.get("dry_run"))
    match_dest = bool(ctx.payload.get("match_destinations"))
    trigger = ctx.payload.get("trigger") or "manual"
    try:
        creds = load_credentials()
    except Exception as e:
        raise NonRetryable(f"Google Drive credentials not available: {e}")

    client = DriveClient(creds)
    s3 = boto3.client("s3")
    conn = await asyncpg.connect(get_database_url())
    summary: dict = {"folders": [], "dry_run": dry_run, "match_destinations": match_dest, "trigger": trigger}
    try:
        for sid in await _resolve_sources(conn, ctx.payload):
            source = await conn.fetchrow(SOURCE_SQL, sid)
            if source is None:
                raise NonRetryable(f"Drive source {sid} not found")
            source = dict(source)
            if not source["active"] and trigger == "schedule":
                summary["folders"].append({"source_id": sid, "label": source["label"], "skipped": "inactive"})
                continue

            async def _progress(_label=source["label"], **p):
                await ctx.progress(phase="syncing", source=_label, **p)
            res = await sync_one_source(conn, client, s3, source, limit=limit, dry_run=dry_run,
                                        match_dest=match_dest, progress=_progress)
            summary["folders"].append(res)
            logger.info("photo_sync_source_done", **{k: v for k, v in res.items() if not isinstance(v, (dict, list))})
        summary["covers_set"] = await fill_destination_covers(conn) if match_dest and not dry_run else 0
        if not dry_run:        # AA-1428: the photo places and the place covers follow what this sync wrote
            summary["recheck_job"] = await enqueue_after_places(ctx.pool, reason=KIND)
            # AA-1480: what S3 or CloudFront did not take, and the photos this sync marked
            summary["reject_tags"] = await reject_tag.reconcile(
                ctx.pool, limit=(await policy.scale_policy()).max_new_per_run)
    finally:
        await conn.close()
        await client.aclose()
    # AA-1367: the folder rules (sku / name / unmatched / duplicate SKU; AA-1427 two SKUs) and the photos per rule
    totals = {k: sum(int(r.get(k) or 0) for r in summary["folders"]) for k in TOTAL_KEYS}
    totals["errors"] += summary.get("reject_tags", {}).get("failed", 0)     # shown on Content > Photos
    summary["totals"] = totals
    ctx.set_result(summary)
    await ctx.progress(phase="done", **totals)
    return summary


# ── AA-844: the daily schedule ──────────────────────────────────────────────────────────────────

SCHEDULE_CREATED_BY = "scheduler:photo-sync"
# AA-1200: the principal before it was named by job kind; rows of the last 8 days may still carry it.
LEGACY_SCHEDULE_CREATED_BY = "scheduler:aa-844"
SCHEDULE_KEY_PREFIX = "photo_sync:"
# The one advisory lock of every photo_sync enqueue (the daily run and Sync now), so a source never gets two jobs.
SCHEDULE_LOCK = f"{KIND}:schedule"

ACTIVE_SOURCES_SQL = """
    SELECT s.id::text AS id, s.label, c.name AS country
      FROM shared.drive_source s JOIN shared.countries c ON c.iso2 = s.country_iso2
     WHERE s.active ORDER BY c.name, s.label, s.id"""
# The sources with a photo_sync job queued or running (a manual Sync now, or yesterday's run still going).
_BUSY_SQL = f"""
    SELECT DISTINCT payload ->> 'source_id' AS source_id FROM shared.job
     WHERE kind = '{KIND}' AND status IN ('queued', 'running') AND payload ? 'source_id'"""
_LEGACY_BUSY_SQL = f"""
    SELECT 1 FROM shared.job
     WHERE kind = '{KIND}' AND status IN ('queued', 'running') AND NOT (payload ? 'source_id') LIMIT 1"""


def schedule_key(source_id: str, day: str) -> str:
    return f"{SCHEDULE_KEY_PREFIX}{source_id}:{day}"


async def enqueue_scheduled(pool, *, day: str, created_by: str = SCHEDULE_CREATED_BY) -> dict:
    """The daily run: one incremental photo_sync job per ACTIVE source, so one source's Drive quota stop or failure
    does not hide the others, two sources of one country both run, and the summary reads per source.

    One transaction under an advisory lock: a source whose job (a manual Sync now, or the previous run still going) is
    queued or running is skipped; a job queued before CIS 541 (folders payload) skips the whole run. Every other
    source is enqueued with idempotency_key photo_sync:<source_id>:<day>, so a Scheduler retry or a second call the
    same UTC day creates nothing new (created=False). Not skipped during a rerun wave: no LLM work, Drive and S3 I/O
    only (retention's wave check deliberately not copied). The worker runs at most
    cis.photos.sync_max_parallel_sources of them at once."""
    from shared.jobs.registry import enqueue

    async with pool.acquire() as conn:
        async with conn.transaction():
            await conn.execute("SELECT pg_advisory_xact_lock(hashtext($1))", SCHEDULE_LOCK)
            if await conn.fetchval(_LEGACY_BUSY_SQL):
                return {"enqueued": [], "skipped": f"a {KIND} job of the folder list is still queued or running"}
            busy = {r["source_id"] for r in await conn.fetch(_BUSY_SQL)}
            out, skipped = [], []
            for s in await conn.fetch(ACTIVE_SOURCES_SQL):
                if s["id"] in busy:
                    skipped.append({"source_id": s["id"], "label": s["label"], "country": s["country"]})
                    continue
                job_id, created = await enqueue(
                    conn, KIND, {"source_id": s["id"], "trigger": "schedule", "match_destinations": False},
                    idempotency_key=schedule_key(s["id"], day), created_by=created_by)
                out.append({"source_id": s["id"], "label": s["label"], "country": s["country"], "job_id": job_id,
                            "created": created})
    return {"enqueued": out, "skipped": (f"{len(skipped)} source(s) already have a {KIND} job" if skipped else None),
            "busy": skipped}


# Latest scheduled job per source over the last 8 days (a job queued before CIS 541 is keyed by its folder id and mapped
# to its source in last_scheduled). A failed job has no result (set_result is never reached), so its errors are NULL,
# which last_scheduled() does not count as ok.
LAST_SCHEDULED_SQL = f"""
    SELECT DISTINCT ON (coalesce(payload ->> 'source_id', payload -> 'folders' -> 0 ->> 'folder_id'))
           payload ->> 'source_id' AS source_id, payload -> 'folders' -> 0 ->> 'folder_id' AS folder_id,
           id::text AS id, status, created_at, finished_at, (result -> 'totals' ->> 'errors')::int AS errors,
           (result -> 'totals' ->> 'folders_seen')::int AS folders_seen,
           (result -> 'totals' ->> 'folders_matched')::int AS folders_matched,
           (result -> 'totals' ->> 'images')::int AS images, (result -> 'totals' ->> 'downloaded')::int AS downloaded
      FROM shared.job
     WHERE kind = '{KIND}' AND created_by = ANY($1::text[]) AND created_at > now() - interval '8 days'
     ORDER BY coalesce(payload ->> 'source_id', payload -> 'folders' -> 0 ->> 'folder_id'), created_at DESC
"""


RUN_COUNTS = ("folders_seen", "folders_matched", "images", "downloaded")


def scheduled_status(rows, sources: list[dict]) -> Optional[dict]:
    """{day, countries: [{source_id, label, country, status, errors, job_id, finished_at, started_at, folders_seen,
    folders_matched, images, downloaded}], all_ok, run} for the latest UTC day the schedule ran, or None when it has
    not run in the last 8 days. ``sources``: {id, label, country, drive_id} of every active source, in display order.
    A source whose latest scheduled job is older than that day is listed with status None (not run that day). all_ok
    only when every active source has a job that day that succeeded with 0 errors. (The key stays "countries" for the
    page that reads it; each entry is one source.)

    AA-1458: ``run`` is the marker of that night's run, read from the result each scheduled job writes (no table of
    its own): {started_at (first job queued), finished_at (last job done; None while one is not), sources (jobs that
    day), folders_seen, folders_matched, images, downloaded (sums over the jobs that report them; None when none
    does, e.g. jobs older than the counts)}."""
    rows = [dict(r) for r in rows]
    if not rows:
        return None
    by_drive = {s.get("drive_id"): s["id"] for s in sources}

    def _day(r):
        return r["created_at"].astimezone(timezone.utc).date()

    day = max(_day(r) for r in rows)
    by_source = {}
    for r in rows:
        sid = r.get("source_id") or by_drive.get(r.get("folder_id"))
        if sid and _day(r) == day:
            by_source[sid] = r
    out = []
    for s in sources:
        r = by_source.get(s["id"])
        out.append({"source_id": s["id"], "label": s["label"], "country": s["country"],
                    "status": r["status"] if r else None, "errors": r["errors"] if r else None,
                    "job_id": r["id"] if r else None,
                    "finished_at": r["finished_at"].isoformat() if r and r["finished_at"] else None,
                    "started_at": r["created_at"].isoformat() if r else None,
                    **{k: r.get(k) if r else None for k in RUN_COUNTS}})
    all_ok = bool(out) and all(d["status"] == "succeeded" and d["errors"] == 0 for d in out)
    return {"day": day.isoformat(), "countries": out, "all_ok": all_ok, "run": _run_marker(list(by_source.values()))}


def _run_marker(rows: list[dict]) -> dict:
    """The night's run over its scheduled jobs (scheduled_status ``run``)."""
    finished = [r["finished_at"] for r in rows]
    counts = {k: (sum(r[k] for r in rows if r.get(k) is not None)
                  if any(r.get(k) is not None for r in rows) else None) for k in RUN_COUNTS}
    return {"started_at": min(r["created_at"] for r in rows).isoformat() if rows else None,
            "finished_at": max(finished).isoformat() if rows and all(finished) else None,
            "sources": len(rows), **counts}


async def last_scheduled(conn) -> Optional[dict]:
    rows = await conn.fetch(LAST_SCHEDULED_SQL, [SCHEDULE_CREATED_BY, LEGACY_SCHEDULE_CREATED_BY])
    sources = [dict(r) for r in await conn.fetch(
        """SELECT s.id::text AS id, s.label, s.drive_id, c.name AS country
             FROM shared.drive_source s JOIN shared.countries c ON c.iso2 = s.country_iso2
            WHERE s.active ORDER BY c.name, s.label, s.id""")]
    return scheduled_status(rows, sources)
