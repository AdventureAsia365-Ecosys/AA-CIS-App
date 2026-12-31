"""AA-1494 — undo of one import: what may go, what stays and why, and the removal.

Only a tour this import made, that nobody has worked on since, goes. :func:`plan` answers the count first; :func:`undo`
plans again under row locks and removes exactly what that second plan allows, in one transaction.

A tour stays, with the first reason that holds (:data:`REASONS`):

    replaced     the row became a version of a tour CIS already had (Replace, Keep both): an undo would not bring the
                 old text back, so the answer carries the id of the old version
    superseded   a later import replaced it
    deleted      somebody deleted it already
    published    it was published at least once
    rewritten    it has a rewritten text or a review row, or a job is working on it
    edited       a person changed it: a field, the facts, the SKU, the price, a photo, or its review mark
    waiting      a row of another import waits in Duplicate Review against it

Booking and TripPlanner read tours through ``catalog.*`` only, and every view there starts from a published version
(``catalog._live_tour``), so ``published`` also covers "used in Booking or TripPlanner": CIS cannot read their schemas,
and a tour that never had a published version never reached them.

What an undo also does: the rows of the import nobody decided leave Duplicate Review, and the file is no longer
"imported before". The removed tours are trashed (Restore still works) with ``deleted_by`` = :data:`UNDO_MARK`; the
import never holds a row against such a tour (tour_match.py, near_duplicate.py), so the same file can be imported again
as new tours.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Iterable, Mapping, Optional

from services.ingestion import policy
from services.ingestion.import_report import SKU_SHARED, place
from services.tour_lifecycle import UNDO_MARK, withdraw_new_sources

REASONS = ("replaced", "superseded", "deleted", "published", "rewritten", "edited", "waiting")
OPEN, UNDONE, EXPIRED, OFF, NOT_RECORDED, UNFINISHED = (
    "open", "undone", "expired", "off", "not_recorded", "unfinished")
REFUSALS = {
    UNDONE: "This import was already undone.",
    EXPIRED: "This import is older than the time an undo is allowed. Delete single tours instead.",
    OFF: "Undo of an import is switched off in Platform settings.",
    NOT_RECORDED: "This import was made before CIS kept a line per row, so it cannot be undone.",
    UNFINISHED: "This import is not finished.",
}

_IMPORT_SQL = """
SELECT pr.batch_id::text AS batch_id, pr.status, pr.ingest_details::text AS details, rs.filename, rs.parsed_at
  FROM shared.pipeline_runs pr
  JOIN silver_aa_internal.raw_sources rs ON rs.batch_id = pr.batch_id
 WHERE pr.batch_id = $1::uuid AND rs.tenant_id = $2::uuid
 ORDER BY rs.parsed_at DESC LIMIT 1
"""
_LOCK_TOURS_SQL = """
SELECT tour_id FROM silver_aa_internal.raw_tours WHERE batch_id = $1::uuid ORDER BY tour_id FOR UPDATE
"""
# One row per tour of the import with every fact that keeps it. $2: the tenant.
_FACTS_SQL = """
SELECT rt.tour_id::text AS tour_id, rt.src_name, rt.sku, rt.source_tab, rt.source_row_from,
       (SELECT o.tour_id::text FROM silver_aa_internal.raw_tours o
         WHERE COALESCE(o.source_group_id, o.tour_id) = COALESCE(rt.source_group_id, rt.tour_id)
           AND o.source_version < rt.source_version
         ORDER BY o.source_version DESC LIMIT 1) AS previous_tour_id,
       rt.source_version > 1 AS replaced,
       rt.source_status::text = 'superseded' OR EXISTS (
           SELECT 1 FROM silver_aa_internal.raw_tours n
            WHERE COALESCE(n.source_group_id, n.tour_id) = COALESCE(rt.source_group_id, rt.tour_id)
              AND n.source_version > rt.source_version) AS superseded,
       rt.source_status::text = 'trashed' OR rt.deleted_at IS NOT NULL AS deleted,
       EXISTS (SELECT 1 FROM gold_aa_internal.published_tours p WHERE p.tour_id = rt.tour_id) AS published,
       EXISTS (SELECT 1 FROM silver_aa_internal.generated_content g WHERE g.tour_id = rt.tour_id)
           OR EXISTS (SELECT 1 FROM silver_aa_internal.review_queue q WHERE q.tour_id = rt.tour_id)
           OR EXISTS (SELECT 1 FROM shared.job j
                       WHERE j.status IN ('queued', 'running')
                         AND (j.payload ->> 'tour_id' = rt.tour_id::text
                              OR (jsonb_typeof(j.payload -> 'tour_ids') = 'array'
                                  AND j.payload -> 'tour_ids' ? rt.tour_id::text))) AS rewritten,
       rt.manual_facts IS NOT NULL OR rt.supplier_id IS NOT NULL OR rt.reviewed_at IS NOT NULL
           OR rt.review_notes IS NOT NULL
           OR EXISTS (SELECT 1 FROM silver_aa_internal.raw_tour_revision r WHERE r.tour_id = rt.tour_id)
           OR EXISTS (SELECT 1 FROM silver_aa_internal.raw_tour_fact_draft d WHERE d.tour_id = rt.tour_id)
           OR EXISTS (SELECT 1 FROM silver_aa_internal.tour_reference_price p
                       WHERE p.source_key = COALESCE(rt.source_group_id, rt.tour_id)::text
                         AND (p.origin <> 'parsed' OR p.reviewed_at IS NOT NULL))
           OR EXISTS (SELECT 1 FROM shared.place_photo f
                       WHERE f.tour_id = rt.tour_id
                         AND (f.match_source = 'manual' OR f.photo_kind = 'tour_cover')) AS edited,
       EXISTS (SELECT 1 FROM silver_aa_internal.upload_staging s
                WHERE s.decision = 'pending' AND s.batch_id <> rt.batch_id
                  AND (s.matched_tour_id = rt.tour_id
                       OR s.matched_source_group_id = COALESCE(rt.source_group_id, rt.tour_id))) AS waiting
  FROM silver_aa_internal.raw_tours rt
 WHERE rt.batch_id = $1::uuid AND rt.tenant_id = $2::uuid
 ORDER BY rt.source_tab, rt.source_row_from, rt.src_name
"""
_WAITING_SQL = """
SELECT count(*) FROM silver_aa_internal.upload_staging WHERE batch_id = $1::uuid AND decision = 'pending'
"""
# The tab and row of each, as the lines of the import have them: the report names only these as taken out by the undo.
_DROP_WAITING_SQL = """
DELETE FROM silver_aa_internal.upload_staging WHERE batch_id = $1::uuid AND decision = 'pending'
RETURNING jsonb_build_array(parsed_payload -> 'source_tab', parsed_payload -> 'source_row_from')::text AS place
"""
_RELEASE_FILE_SQL = "UPDATE silver_aa_internal.raw_sources SET file_hash = NULL WHERE batch_id = $1::uuid"
_MARK_SQL = """
UPDATE shared.pipeline_runs SET ingest_details = ingest_details || jsonb_build_object('undo', $2::jsonb)
 WHERE batch_id = $1::uuid
"""


class UndoRefused(Exception):
    """A refused undo: ``code`` is a key of REFUSALS, or ``nothing_to_undo`` / ``changed``."""

    def __init__(self, code: str, message: Optional[str] = None):
        super().__init__(code, message)
        self.code, self.message = code, message or REFUSALS[code]


def details_of(raw: Any) -> dict:
    return json.loads(raw) if isinstance(raw, str) else dict(raw or {})


def until(parsed_at: Optional[datetime]) -> Optional[datetime]:
    days = policy.undo_days()
    return parsed_at + timedelta(days=days) if parsed_at and days else None


def state_of(status: Optional[str], details: Mapping[str, Any], parsed_at: Optional[datetime], *,
             recorded: Optional[bool] = None) -> str:
    """Whether the import can be undone now. ``recorded``: given by a reader that did not load the lines."""
    if details.get("undo"):
        return UNDONE
    if status == "ingest_failed":
        return UNFINISHED
    if not (bool(details.get("rows")) if recorded is None else recorded):
        return NOT_RECORDED
    end = until(parsed_at)
    if end is None:
        return OFF
    return OPEN if datetime.now(timezone.utc) <= end else EXPIRED


async def load(conn: Any, tenant_id: str, batch_id: str) -> Optional[dict]:
    """The import: filename, status, parsed_at and its ``details``; None when there is no such import."""
    row = await conn.fetchrow(_IMPORT_SQL, batch_id, tenant_id)
    return {**dict(row), "details": details_of(row["details"])} if row else None


def lines_by_tour(rows: Iterable[Mapping[str, Any]]) -> Callable[[Mapping[str, Any]], Optional[Mapping[str, Any]]]:
    """The line a tour of the import came from: by its tour id, or by :func:`place` for a tour a decision of Duplicate
    Review made. None when two lines have that place (tabs whose names differ only by the spaces around them)."""
    by_id, by_place = {}, {}
    for line in rows:
        if line.get("tour_id"):
            by_id[line["tour_id"]] = line
        by_place[place(line)] = None if place(line) in by_place else line
    return lambda tour: by_id.get(tour["tour_id"]) or by_place.get(place(tour))


def _sku_changed(tour: Mapping[str, Any], line: Optional[Mapping[str, Any]]) -> bool:
    """A person gave the tour another SKU than the sheet, or took it away. A tour the import itself saved without its
    SKU (another tour has it) is no change. In doubt it is one, so the tour stays: no line, or a tour of Duplicate
    Review without the SKU of its row (the line does not say whether the decision refused it)."""
    from services.content_workspace.sku import normal

    if line is None:
        return True
    if not normal(tour["sku"]) and SKU_SHARED in (line.get("reasons") or ()):
        return False
    return normal(tour["sku"]) != normal(str(line.get("sku") or ""))


def reason_of(tour: Mapping[str, Any], line: Optional[Mapping[str, Any]]) -> Optional[str]:
    """Why the tour stays, or None when the undo removes it. ``line``: its line of the import."""
    facts = {**dict(tour), "edited": tour["edited"] or _sku_changed(tour, line)}
    return next((r for r in REASONS if facts[r]), None)


async def plan(conn: Any, tenant_id: str, found: Mapping[str, Any]) -> dict:
    """{remove: [tour id], kept: [{tour_id, src_name, sku, source_tab, source_row_from, reason, previous_tour_id}],
    waiting: rows of the import still in Duplicate Review}. Reads only."""
    line_of = lines_by_tour(found["details"].get("rows") or [])
    remove, kept = [], []
    for tour in await conn.fetch(_FACTS_SQL, found["batch_id"], tenant_id):
        reason = reason_of(tour, line_of(tour))
        if reason is None:
            remove.append(tour["tour_id"])
        else:
            kept.append({**{k: tour[k] for k in ("tour_id", "src_name", "sku", "source_tab", "source_row_from",
                                                 "previous_tour_id")}, "reason": reason})
    return {"remove": remove, "kept": kept, "waiting": await conn.fetchval(_WAITING_SQL, found["batch_id"])}


async def undo(conn: Any, tenant_id: str, batch_id: str, *, expected: int, actor: str) -> Optional[dict]:
    """Remove what :func:`plan` allows, in the caller's transaction; None when there is no such import. ``expected``:
    the number of tours the person confirmed; another number of tours now is refused (``changed``). The number of
    waiting rows is not checked: those still undecided at this moment go, and the answer says how many."""
    await conn.fetchval("SELECT 1 FROM shared.pipeline_runs WHERE batch_id = $1::uuid FOR UPDATE", batch_id)
    found = await load(conn, tenant_id, batch_id)
    if found is None:
        return None
    state = state_of(found["status"], found["details"], found["parsed_at"])
    if state != OPEN:
        raise UndoRefused(state)
    # An edit or a publish that holds a tour is finished before the plan.
    await conn.fetch(_LOCK_TOURS_SQL, batch_id)
    planned = await plan(conn, tenant_id, found)
    if not planned["remove"] and not planned["waiting"]:
        raise UndoRefused("nothing_to_undo", "No tour of this import can be removed.")
    if len(planned["remove"]) != expected:
        raise UndoRefused("changed", f"The import changed meanwhile: {len(planned['remove'])} tours can be removed "
                                     f"now, not {expected}. Look at the list again.")
    removed = await withdraw_new_sources(conn, planned["remove"], mark=UNDO_MARK)
    if len(removed) != len(planned["remove"]):
        raise UndoRefused("changed", "The import changed meanwhile. Look at the list again.")
    dropped = await conn.fetch(_DROP_WAITING_SQL, batch_id)
    await conn.execute(_RELEASE_FILE_SQL, batch_id)
    at = datetime.now(timezone.utc).isoformat()
    await conn.execute(_MARK_SQL, batch_id, json.dumps({
        "at": at, "by": actor, "removed": len(removed), "kept": len(planned["kept"]), "waiting_dropped": len(dropped),
        "waiting_rows": [json.loads(d["place"]) for d in dropped]}))
    from services.acp_shared.audit_log import PlatformAuditAction, write_audit_log
    await write_audit_log(conn, tenant_id=None, actor=actor, action=PlatformAuditAction.TOUR_IMPORT_UNDONE,
                          resource_type="tour_import", resource_id=batch_id, details={
                              "removed": len(removed), "removed_tour_ids": removed, "waiting_dropped": len(dropped),
                              "kept": [{"tour_id": k["tour_id"], "reason": k["reason"]} for k in planned["kept"]]})
    return {"batch_id": batch_id, "at": at, "removed": len(removed), "kept": planned["kept"],
            "waiting_dropped": len(dropped)}
