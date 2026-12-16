"""AA-1414 (CIS 548) — job kind `photo_match`: decide again which tour each stored photo folder belongs to
(services/photos/folder_links.py: hand decision, SKU, score), from what is in the database. No Drive or S3 call, no
model call, $0.

Payload: {"dry_run": bool (default TRUE: counts and the folders that would change, nothing written),
          "source_id": uuid | None, "country": str | None (the country's name; neither = every active source),
          "parts": ["folders"]}

The first apply of a source writes its link rows; only then does the photo_sync use the score for it (the
bootstrap gate: an unreviewed scorer never reaches the photos on a night run). In that first run a folder whose photos
were all set to one tour by hand becomes a hand link (decided_by backfill:AA-1414). Later runs keep hand
decisions and compare the rest with the links they have.

A photo without its Drive folder yet (its source was not synced since CIS 548) is counted as photos_without_folder and
left alone. A source without link rows that still has such photos is not applied (``stopped: folders_missing`` on the
source, and on the run when no source is left): its first rows would open the gate for folders nobody reviewed. Sync the
whole source first.

The run stops (``stopped: photo_sync_running``) while a photo_sync is running. An apply is one transaction: the rows
and the photos change together; a folder decided by a person meanwhile is skipped (``decided_meanwhile``).
Result: folders and photos per source and state, and every folder that changes (``changes``) with its score and reason.
"""
from __future__ import annotations

import asyncio
from collections import Counter
from typing import Any, Optional

import structlog

from shared.jobs.registry import JobContext, NonRetryable, job_kind

logger = structlog.get_logger()

KIND = "photo_match"
PARTS = ("folders",)
FOLDERS_MISSING = "folders_missing"
CHANGES_MAX = 1000   # technical-constant: keeps shared.job.result readable; changes_total is complete
SYNC_RUNNING_SQL = "SELECT 1 FROM shared.job WHERE kind = 'photo_sync' AND status = 'running' LIMIT 1"
SOURCES_SQL = """
    SELECT s.id::text AS source_id, s.label, s.kind, s.supplier_hint, s.country_iso2, c.name AS country
      FROM shared.drive_source s JOIN shared.countries c ON c.iso2 = s.country_iso2
     WHERE s.kind IN ('auto', 'tour_folders', 'place_library')
       AND CASE WHEN $1::uuid IS NULL THEN s.active ELSE s.id = $1::uuid END
       AND ($2::text IS NULL OR c.name = $2)
     ORDER BY c.name, s.label, s.id"""
PHOTOS_SQL = """
    SELECT p.drive_source_id::text AS source_id, p.drive_folder_id, p.folder_path, p.file_name, p.match_source,
           p.status, p.gone_at, p.tour_id::text AS tour_id, COALESCE(rt.source_group_id, rt.tour_id)::text AS source_key
      FROM shared.place_photo p
      LEFT JOIN silver_aa_internal.raw_tours rt ON rt.tour_id = p.tour_id
     WHERE p.drive_source_id = ANY($1::uuid[]) AND p.status <> 'gone'
     ORDER BY p.drive_source_id, p.drive_folder_id, p.file_name, p.id"""


def _flag(payload: dict, name: str, default: bool) -> bool:
    raw = payload.get(name, default)
    if not isinstance(raw, bool):
        raise NonRetryable(f"{name} must be true or false")
    return raw


def _parts(payload: dict) -> list[str]:
    parts = payload.get("parts") or list(PARTS)
    if not isinstance(parts, list) or not set(parts) <= set(PARTS):
        raise NonRetryable(f"parts must be a list of: {', '.join(PARTS)}")
    return parts


def _linked_tours(rows: list[dict]) -> tuple[Optional[tuple], Optional[tuple]]:
    """((tour, source key) every photo was set to by hand, (tour, source key) most automatic photos have)."""
    live = [r for r in rows if r["status"] != "rejected"]
    manual = {(r["tour_id"], r["source_key"]) for r in live if r["match_source"] == "manual"}
    if live and len(manual) == 1 and all(r["match_source"] == "manual" for r in live) and next(iter(manual))[0]:
        return next(iter(manual)), None
    auto = Counter((r["tour_id"], r["source_key"]) for r in live if r["match_source"] == "auto" and r["tour_id"])
    return None, min(auto, key=lambda t: (-auto[t], t[0])) if auto else None


def stored_folders(rows, sources: dict) -> tuple[list, Counter]:
    """(the folders the stored photos show, photos without their Drive folder per source). Pure."""
    from services.photos.folder_links import PATH_SEP, SeenFolder

    groups: dict[tuple[str, str], list[dict]] = {}
    missing: Counter = Counter()
    for r in rows:
        if r["drive_folder_id"]:
            groups.setdefault((r["source_id"], r["drive_folder_id"]), []).append(dict(r))
        elif not r["gone_at"]:       # a rejected photo that left Drive keeps its status and never gets a folder
            missing[r["source_id"]] += 1
    seen = []
    for (source_id, folder_id), photos in groups.items():
        hand, current = _linked_tours(photos)
        path = tuple(p for p in photos[-1]["folder_path"].split(PATH_SEP) if p)
        seen.append(SeenFolder(folder_id, sources[source_id], path, tuple(p["file_name"] for p in photos),
                               *(current or (None, None)), *(hand or (None, None))))
    return seen, missing


def sources_to_sync_first(sources, missing: Counter, links: dict) -> set[str]:
    """The sources an apply may not open yet: no link row, and photos whose Drive folder is not known."""
    opened = {row["drive_source_id"] for row in links.values()}
    return {s for s in sources if missing.get(s) and s not in opened}


def summarise(plans: list, labels: dict[str, str], missing: Counter, waiting: set[str]) -> list[dict]:
    """Per source: folders and photos per action and per state, and why it cannot be applied (``stopped``)."""
    out: dict[str, dict] = {}
    for source_id, label in labels.items():
        out[source_id] = {"source_id": source_id, "label": label, "folders": 0, "photos": 0, "by_state": {},
                          "by_action": {}, "photos_without_folder": missing.get(source_id, 0),
                          "stopped": FOLDERS_MISSING if source_id in waiting else None}
    for p in plans:
        s = out[p.seen.source.source_id]
        s["folders"] += 1
        s["photos"] += p.photos
        for group, key in (("by_state", p.state), ("by_action", p.action)):
            cell = s[group].setdefault(key, {"folders": 0, "photos": 0})
            cell["folders"] += 1
            cell["photos"] += p.photos
    return list(out.values())


async def _apply(conn, plans: list) -> dict:
    from services.photos import folder_links as FL

    async with conn.transaction():
        meanwhile = {p.seen.folder_id for p in await FL.save_plans(conn, plans)}
        moved = await FL.move_plans(conn, [p for p in plans if p.seen.folder_id not in meanwhile])
    return {"rows_saved": len(plans) - len(meanwhile), "photos_moved": moved, "decided_meanwhile": len(meanwhile)}


@job_kind(KIND, concurrency=1, max_attempts=2, expected_seconds=300, background=True)
async def run(ctx: JobContext) -> dict:
    from services.photos import folder_links as FL

    payload = ctx.payload or {}
    dry_run, parts = _flag(payload, "dry_run", True), _parts(payload)
    res: dict[str, Any] = {"dry_run": dry_run, "parts": parts, "source_id": payload.get("source_id"),
                           "country": payload.get("country"), "stopped": None}
    if await ctx.pool.fetchval(SYNC_RUNNING_SQL):
        res["stopped"] = "photo_sync_running"
        ctx.set_result(res)
        return res
    async with ctx.pool.acquire() as conn:
        rows = await conn.fetch(SOURCES_SQL, payload.get("source_id"), payload.get("country"))
        if not rows:
            raise NonRetryable("no Drive source with photos for this source_id / country")
        sources = {r["source_id"]: FL.Source(r["source_id"], r["kind"], r["country_iso2"].strip(), r["country"],
                                             r["supplier_hint"]) for r in rows}
        match = await FL.load_context(conn)
        seen, missing = stored_folders(await conn.fetch(PHOTOS_SQL, list(sources)), sources)
        links = await FL.load_links(conn, sources, [s.folder_id for s in seen])
        await ctx.progress(phase="scoring", folders=len(seen), tours=len(match.tours.tours))
        # CPU work (seconds for the whole catalogue): off the worker's event loop
        plans = await asyncio.to_thread(FL.plan_folders, seen, links, match)
        waiting = sources_to_sync_first(sources, missing, links)
        writable = plans if dry_run else [p for p in plans if p.seen.source.source_id not in waiting]
        changed = [p for p in writable if FL.is_change(p)]
        res.update(settings=match.policy.as_dict(), name_match=match.name_match,
                   sources=summarise(plans, {r["source_id"]: r["label"] for r in rows}, missing, waiting),
                   changes=[FL.describe(p, match) for p in changed[:CHANGES_MAX]], changes_total=len(changed))
        if not dry_run:
            res["stopped"] = FOLDERS_MISSING if waiting == set(sources) else None
            res.update(await _apply(conn, writable))
    ctx.set_result(res)
    await ctx.progress(phase="done", folders=len(plans), changes=len(changed))
    logger.info("photo_match_done", job_id=ctx.job_id, dry_run=dry_run, folders=len(plans), changes=len(changed),
                photos_moved=res.get("photos_moved", 0))
    return res
