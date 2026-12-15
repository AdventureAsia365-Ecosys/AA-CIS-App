"""AA-1181 slice (d) (S299) — the facts draft of a published hand-made tour.

A change to the facts of a published (live or switched off) hand-made tour no longer writes the served columns. The
facts save (PUT /admin/content-workspace/tours/{id}/facts, services/content_workspace/store.save_facts) holds it as
the tour's open draft in ``silver_aa_internal.raw_tour_fact_draft`` (CIS 457), the table the Excel re-import drafts
use, and the served tour keeps its published facts until a person publishes the draft through the same routes:

  GET    /admin/tours/{id}/fact-draft          the draft with its diff against the live facts (``kind`` workspace)
  POST   /admin/tours/{id}/fact-draft/publish  the publish gate: the two-person rule (cis.content.publish_two_person)
                                               counts every person who saved the draft, a live source, a stale check
                                               against the live values it was made from, the required list on the
                                               draft's facts; then one write of the served columns, one history row
                                               (raw_tour_revision, staff_edit, the draft's author and reason), one
                                               audit row, and the source fan-out after the commit
  DELETE /admin/tours/{id}/fact-draft          discard it (kept as history)

A workspace draft is told from a sheet draft by its content: ``after`` holds the whole stored form under
``manual_facts`` (a sheet draft holds only the merge fields of services/ingestion/excel_merge.py). Its ``after`` is the
complete target (the rendered text columns, country, provider, supplier and the form, images and places included), so
what the reviewer sees is what goes live; ``fields`` names the columns that differ from the live tour; ``before`` the
live values of those columns when the draft first named them (the stale check). One open draft per tour (CIS 457
partial unique index): a later save updates it; a save that brings every field back to the live values discards it.

Who wrote it: the draft's ``author`` (the first save) and every person whose save changed it (the audit rows
``raw_tour.facts_draft_saved`` of the draft, each with the values that save changed). The publish passes them to the
two-person gate as the editors. The history row of the publish names the author (raw_tour_revision has one actor
column), the publish audit row names every editor; facts_editors (store.py) skips the history row of a publish whose
publisher was not one of the editors (reviewed), and counts every editor of a publish whose publisher was one.

The version: a draft's version is its form's save stamp (``version`` in the GET); a publish carries the one the
reviewer saw (``expected_version``) and is refused (409 ``fact_draft_changed``) when someone saved the draft since.
Only the columns the draft names in ``fields`` come from it (the editor's overlay, the required list, the publish
write); every other served value is the live tour's, so a supplier link made while a draft waits is kept.

No DB objects of its own: no migration. The required list runs at publish only, so a person can save an incomplete
draft and finish it later; the editor shows the list of the draft's facts.
"""
from __future__ import annotations

import json
from typing import Any, Awaitable, Callable, Optional

import structlog

from services.acp_shared.audit_log import write_audit_log
from services.content_workspace import facts as F
from services.ingestion import excel_merge as em

logger = structlog.get_logger()

FORM = "manual_facts"
SAVED, PUBLISHED, DISCARDED = ("raw_tour.facts_draft_saved", "raw_tour.facts_draft_published",
                               "raw_tour.facts_draft_discarded")
RESOURCE = "raw_tour"
# The served columns a workspace draft may change, in the order the diff shows them.
DIFF_COLS = ("src_name", "country", "provider", "supplier_id", "duration", "group_size", "src_summary",
             "src_itineraries", "inclusions", "exclusions", "src_description", "best_time_to_go")

_OPEN_SQL = """
    SELECT id, tour_id::text AS tour_id, staging_id::text AS staging_id, fields, before::text AS before,
           after::text AS after, author, reason, created_at
      FROM silver_aa_internal.raw_tour_fact_draft
     WHERE tour_id = $1::uuid AND status = 'draft'
"""
_INSERT_SQL = """
    INSERT INTO silver_aa_internal.raw_tour_fact_draft (tour_id, staging_id, fields, before, after, resolutions,
                                                        author, reason)
    VALUES ($1::uuid, NULL, $2::text[], $3::jsonb, $4::jsonb, '{}'::jsonb, $5, $6)
    RETURNING id
"""
_UPDATE_SQL = """
    UPDATE silver_aa_internal.raw_tour_fact_draft
       SET fields = $2::text[], before = $3::jsonb, after = $4::jsonb, reason = $5
     WHERE id = $1 AND status = 'draft'
"""
_DECIDE_SQL = """
    UPDATE silver_aa_internal.raw_tour_fact_draft
       SET status = $2, decided_by = $3, decided_at = now(), revision_num = $4
     WHERE id = $1 AND status = 'draft'
"""
_ANY_OPEN_SQL = """
    SELECT 1 AS open FROM silver_aa_internal.raw_tour_fact_draft WHERE tour_id = $1::uuid AND status = 'draft'
"""
# facts_editors (store.py): a history row written by the publish of a draft that a person who did not write it
# published is reviewed (the publish audit row names the editors and the revision); r = raw_tour_revision.
REVIEWED_SQL = """
       AND NOT EXISTS (SELECT 1 FROM acp_shared.audit_log a
                        WHERE a.action = 'raw_tour.facts_draft_published' AND a.resource_id = r.tour_id::text
                          AND a.details ->> 'revision_num' = r.revision_num::text
                          AND NOT (COALESCE(a.details -> 'editors', '[]'::jsonb) ? a.actor))
"""
# ... and every editor of a draft one of its own editors published since the tour's last publish still counts
_SELF_PUBLISHED_SQL = """
    SELECT DISTINCT e.actor FROM acp_shared.audit_log a
     CROSS JOIN LATERAL jsonb_array_elements_text(COALESCE(a.details -> 'editors', '[]'::jsonb)) AS e (actor)
      LEFT JOIN gold_aa_internal.published_tours pt ON pt.tour_id = $2::uuid
     WHERE a.action = 'raw_tour.facts_draft_published' AND a.resource_id = $1
       AND a.details -> 'editors' ? a.actor AND (pt.tour_id IS NULL OR a.created_at > pt.updated_at)
"""
_EDITORS_SQL = """
    SELECT DISTINCT a.actor FROM acp_shared.audit_log a
     WHERE a.action = $1 AND a.resource_id = $2 AND a.details ->> 'fact_draft_id' = $3
"""


def _json(text: Any) -> dict:
    return json.loads(text) if isinstance(text, str) else dict(text or {})


def _bare(facts: Any) -> dict:
    """A stored form without its save stamp (what a comparison of two forms looks at)."""
    return {k: v for k, v in _json(facts).items() if k != "saved_at"}


def is_workspace(d: Any) -> bool:
    """True for a draft written by the content workspace (its ``after`` holds the stored form)."""
    return d is not None and FORM in _json(d["after"])


async def open_draft(conn, tour_id: str, *, lock: bool = False):
    """The tour's open workspace draft row, or None (no draft, or a sheet draft)."""
    d = await conn.fetchrow(_OPEN_SQL + (" FOR UPDATE" if lock else ""), tour_id)
    return d if is_workspace(d) else None


def facts_of(d) -> dict:
    """The stored form the draft holds (with its save stamp)."""
    return _json(_json(d["after"])[FORM])


def version(d) -> Optional[str]:
    """The draft's version: its form's save stamp (every save of the draft sets a new one)."""
    return facts_of(d).get("saved_at")


def _own(d) -> dict:
    """The served values the draft changes (the columns its ``fields`` name), from its target."""
    after, fields = _json(d["after"]), set(d["fields"])
    return {c: after.get(c) for c in DIFF_COLS if c in fields}


async def self_published_editors(conn, tour_id: str) -> list[str]:
    """Every editor of a facts draft that one of its own editors published since the tour's last publish (switch
    off): those facts went live without a second person."""
    return [r["actor"] for r in await conn.fetch(_SELF_PUBLISHED_SQL, tour_id, tour_id)]


def overlay(row, d) -> dict:
    """The tour row as it will be once the draft is published: the draft's served values, its form, and the ISO code
    of its country (the required list and the editor read the row)."""
    from shared import countries

    out = {**dict(row), **_own(d), FORM: json.dumps(_json(d["after"])[FORM])}
    if "country" in d["fields"]:
        c = countries.resolve(out["country"]) if out.get("country") else None
        out["country_iso2"] = c.iso2 if c else None
    return out


async def editors(conn, d) -> list[str]:
    """Everyone who wrote the draft: its author and every person whose save changed it."""
    rows = await conn.fetch(_EDITORS_SQL, SAVED, d["tour_id"], str(d["id"]))
    return sorted({d["author"], *(r["actor"] for r in rows if r["actor"])})


def _live_value(row, field: str):
    return _bare(row[FORM]) if field == FORM else row[field]


def stale(row, d) -> list[str]:
    """The fields whose live value is no longer the one the draft was made from (someone changed the tour since, for
    example a supplier link): publishing would silently undo that change."""
    before = _json(d["before"])
    return em.stale_fields({f: _live_value(row, f) for f in before}, before)


def _photo_diff(live: dict, draft: dict) -> list[dict]:
    """The image picks (AA-1181 f) render into no text column: the cover and each day's photos, when they differ."""
    out = []
    if live.get("cover_photo") != draft.get("cover_photo"):
        out.append({"field": "cover_photo", "before": live.get("cover_photo"), "after": draft.get("cover_photo")})
    old_days, new_days = live.get("days") or [], draft.get("days") or []
    for i in range(max(len(old_days), len(new_days))):
        a = (old_days[i] if i < len(old_days) else {}).get("photos") or []
        b = (new_days[i] if i < len(new_days) else {}).get("photos") or []
        if a != b:
            out.append({"field": "day_photos", "day": i + 1, "before": a, "after": b})
    return out


def diff(row, d) -> list[dict]:
    """What publishing changes, against the live tour: {field, before (live now), after (the draft), current, stale}
    per changed served column (the shape of a sheet draft's fields), then the image picks."""
    after, gone = _json(d["after"]), set(stale(row, d))
    fields = set(d["fields"])
    out = [{"field": c, "before": row[c], "after": after.get(c), "current": row[c], "stale": c in gone}
           for c in DIFF_COLS if c in fields]
    live_facts = F.facts_from_row(row)
    for item in _photo_diff(live_facts, facts_of(d)):
        out.append({**item, "current": item["before"], "stale": False})
    return out


async def describe(conn, row, d) -> dict:
    """The draft as the editor and the tour drawer show it (``row``: the live tour row)."""
    return {"id": d["id"], "kind": "workspace", "version": version(d), "staging_id": None, "author": d["author"],
            "editors": await editors(conn, d), "reason": d["reason"],
            "created_at": d["created_at"].isoformat() if d["created_at"] else None, "resolutions": {},
            "stale": stale(row, d), "fields": diff(row, d)}


async def _audit(conn, action: str, *, actor: str, tour_id: str, details: dict) -> None:
    await write_audit_log(conn, tenant_id=None, actor=actor, action=action, resource_type=RESOURCE,
                          resource_id=tour_id, details=details)


async def discard(conn, tour_id: str, d, *, actor: str, why: str = "discarded") -> None:
    """Close the draft (status discarded, kept as history) with its audit row."""
    await conn.execute(_DECIDE_SQL, d["id"], "discarded", actor[:64], None)
    await _audit(conn, DISCARDED, actor=actor, tour_id=tour_id,
                 details={"fact_draft_id": d["id"], "fields": list(d["fields"]), "why": why})


async def save(conn, row, d, *, stored: dict, plan: tuple, reason: str, actor: str, now: str) -> dict:
    """Hold a facts save of a published hand-made tour as its open draft (in the caller's transaction; the tour row
    is locked). ``plan`` is store._plan_save against the LIVE tour: (column values, supplier id, changed fields, live
    values, new values). Nothing served changes."""
    tour_id = row["tour_id"]
    new_cols, sup, changed, live_before, _new = plan
    if not changed:                       # every field is back to the live value: nothing waits any more
        if d is not None:
            await discard(conn, tour_id, d, actor=actor, why="back_to_live")
        return {"tour_id": tour_id, "saved": d is not None, "saved_at": _json(row[FORM]).get("saved_at"),
                "fields": [], "draft": False}
    if d is not None and _bare(facts_of(d)) == _bare(stored) and _json(d["after"]).get("supplier_id") == sup:
        return {"tour_id": tour_id, "saved": False, "saved_at": facts_of(d).get("saved_at"), "draft": True,
                "fact_draft_id": d["id"]}
    if d is None and await conn.fetchval(_ANY_OPEN_SQL, tour_id):
        from services.content_workspace import store
        raise store.WorkspaceError(409, "fact_draft_open", "This tour has a supplier sheet draft waiting: discard the "
                                   "sheet draft in the tour drawer first")
    stored = {**stored, "saved_at": now}
    after = {**new_cols, "supplier_id": sup, FORM: stored}
    before = {**live_before, **{k: v for k, v in (_json(d["before"]) if d else {}).items() if k in changed}}
    changes = _this_save(row, d, after, changed)
    if d is None:
        draft_id = await conn.fetchval(_INSERT_SQL, tour_id, sorted(changed), json.dumps(before, default=str),
                                       json.dumps(after, default=str, ensure_ascii=False), actor[:64], reason)
    else:
        draft_id = d["id"]
        await conn.execute(_UPDATE_SQL, draft_id, sorted(changed), json.dumps(before, default=str),
                           json.dumps(after, default=str, ensure_ascii=False), reason)
    await _audit(conn, SAVED, actor=actor, tour_id=tour_id, details={
        "fact_draft_id": draft_id, "fields": sorted(changed), "reason": reason, "new": d is None, "changes": changes})
    logger.info("aa1181_facts_draft_saved", tour_id=tour_id, fact_draft_id=draft_id, fields=sorted(changed))
    return {"tour_id": tour_id, "saved": True, "saved_at": now, "fields": sorted(changed), "draft": True,
            "fact_draft_id": draft_id}


def _this_save(row, d, after: dict, changed: list) -> dict:
    """{field: new value} of the fields this save changed: against the draft before it (else the live tour)."""
    prev = _json(d["after"]) if d is not None else {c: _live_value(row, c) for c in changed}
    out = {}
    for f in changed:
        new, old = (_bare(after[FORM]), _bare(prev.get(FORM))) if f == FORM else (after.get(f), prev.get(f))
        if new != old:
            out[f] = new
    return out


Gate = Callable[[Any, list], Awaitable[None]]


async def _publish_checks(pool, conn, row, d, gate: Gate, expected_version: Optional[str]) -> list[str]:
    """The gate of a workspace draft's publish, in the publish transaction; returns the draft's editors. Raises
    store.WorkspaceError (the router maps it) or the gate's 403."""
    from services.content_workspace import policy, store

    if row is None or row["entry_origin"] != "manual":
        raise store.WorkspaceError(409, "not_hand_made", "This draft belongs to a tour that is not made by hand")
    wrote = await editors(conn, d)
    await gate(conn, wrote)
    if not expected_version:
        raise store.WorkspaceError(422, "expected_version_required", "Say which version of the draft you reviewed "
                                   "(expected_version): reload the tour and publish again")
    if expected_version != version(d):
        raise store.WorkspaceError(409, "fact_draft_changed", "Someone saved this draft since you opened it: reload "
                                   "it, check the changes, then publish", {"version": version(d)})
    if store._state(row) == "retired":
        raise store.WorkspaceError(409, "tour_retired", "This tour was deleted: restore it before you publish its "
                                   "facts, or discard the draft")
    gone = stale(row, d)
    if gone:
        raise store.WorkspaceError(409, "fact_draft_stale", "The tour changed since this draft was saved: discard the "
                                   "draft and make the change again", {"fields": gone})
    target = {**dict(row), **_own(d)}
    await store._refuse_incomplete_live(pool, conn, row["tour_id"], facts_of(d), target["country"],
                                        target["supplier_id"], await policy.limits())
    return wrote


async def publish(pool, conn, tour_id: str, d, *, actor: str, gate: Gate,
                  expected_version: Optional[str] = None, audit_extra: Optional[dict] = None) -> dict:
    """Publish the open workspace draft ``d`` (locked by the caller, in its transaction): the checks, then the write
    of the served columns, the history row, the draft's status and the audit row. The caller runs the source fan-out
    after the commit with ``changed_at`` and ``fanout``. ``audit_extra``: more fields of the publish audit row (AA-1407
    PR 3: the draft's send mark)."""
    from api.routers.admin_pipeline.tour_detail import record_raw_revision
    from services.content_workspace import store

    row = await conn.fetchrow(store._TOUR_SQL + " FOR UPDATE OF rt", tour_id)
    wrote = await _publish_checks(pool, conn, row, d, gate, expected_version)
    after, fields = _json(d["after"]), list(d["fields"])
    # only the columns the draft changes (a value another writer set in a column the draft leaves alone stays), and
    # the form (its save stamp is the next save's expected_saved_at)
    cols = [c for c in DIFF_COLS if c in fields]
    sets = "".join(f"{c} = ${i + 3}{'::uuid' if c == 'supplier_id' else ''}, " for i, c in enumerate(cols))
    changed_at = await conn.fetchval(
        f"UPDATE silver_aa_internal.raw_tours SET {sets}manual_facts = $2::jsonb WHERE tour_id = $1::uuid "
        "RETURNING now() AS changed_at", tour_id, json.dumps(after[FORM], ensure_ascii=False),
        *[after[c] for c in cols])
    new = {f: (_bare(after[FORM]) if f == FORM else after.get(f)) for f in fields}
    # the history row names the draft's author (one actor column); the audit row the publisher and every editor
    revision = await record_raw_revision(conn, tour_id, source="staff_edit", before=_json(d["before"]), after=new,
                                         actor=d["author"], reason=d["reason"])
    await conn.execute(_DECIDE_SQL, d["id"], "published", actor[:64], revision)
    await _audit(conn, PUBLISHED, actor=actor, tour_id=tour_id, details={
        "fact_draft_id": d["id"], "fields": fields, "author": d["author"], "editors": wrote, "reason": d["reason"],
        "before": _json(d["before"]), "after": new, "revision_num": revision, **(audit_extra or {})})
    logger.info("aa1181_facts_draft_published", tour_id=tour_id, fact_draft_id=d["id"], fields=fields)
    return {"published": True, "tour_id": tour_id, "fact_draft_id": d["id"], "updated": fields,
            "revision_num": revision, "changed_at": changed_at, "fanout": [f for f in fields if f != FORM]}


__all__ = ["DIFF_COLS", "DISCARDED", "FORM", "PUBLISHED", "REVIEWED_SQL", "SAVED", "describe", "diff", "discard",
           "editors", "facts_of", "is_workspace", "open_draft", "overlay", "publish", "save", "self_published_editors",
           "stale", "version"]
