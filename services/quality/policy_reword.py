"""AA-1404 (S311, tech lead scope change, owner agenda item 1) — the elephant-riding policy rows are rewording work.

The elephant-riding hold (``policy_review`` marker on a Review Queue row) is not a business-owner decision: the content
writer adjusts a few words so the tour no longer offers riding an elephant, then the row follows the normal approve and
publish (publish rights unchanged, never an automatic publish). This module holds that routing:

- **Who** (:func:`assignee`): the setting ``cis.content.review.policy_assignee`` (CIS 537): ``content_writer``
  (default) = the active staff member holding the CIS role of the people-role preset ``content_b2b_desk`` (CIS 532;
  the oldest account when several), ``platform_owner`` = the oldest active platform owner, ``none`` = nobody. A person
  who is missing, inactive or cannot review (:func:`review_assignment.can_review`) is nobody: the rows stay unassigned
  and are only counted.
- **Routing** (:func:`route_pass`, a step of the daily ``review_assignment_tick`` pass): the pending policy rows with no
  reviewer (only while ``cis.content.review.auto_assign`` is on) and the rows the pass itself assigned
  (``assigned_by = system:auto_assign``) to someone else go to the assignee, due ``cis.content.review.due_days`` later.
  That moves the ~45 rows the old pass gave the business owner once; an assignment a person made is never moved. With
  nobody to give them to, the pass's own assignments are taken back (unassigned). One audit row per moved row
  (``review.assigned`` / ``review.unassigned``, actor ``system:auto_assign``, reason ``policy_reword``, the previous
  reviewer and due date), so every move can be undone by hand. The rows never count in the reviewer reminder (the
  digest reads the ``policy=none`` view), so the business owner gets no reminder and no late count for them.
- **Rewording done** (:func:`after_draft_save`, in the transaction of ``PUT /admin/tours/{id}/draft``): when a saved
  draft of the row's version no longer offers riding on its page text, the row loses the policy marker
  (``escalate_detail`` without the policy items, ``failure_summary`` without the policy prefix; audit
  ``review.policy_reworded`` with the values before), and a row the pass had routed goes on to the default reviewer
  like any other row (or back to unassigned when the auto-assign is off). From then on it is an ordinary pending row:
  the person with publish rights approves or publishes it. Riding in the raw source alone does not keep the marker (the
  writer cannot change the source); the publish guard still asks the publish itself to be a person's (tour_lifecycle).
- **What to show** (:func:`passages`, :data:`REWORD_HINT`): the detector's matches in the version's page text with a
  little context, and a short plain hint. No model call.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Optional

import structlog

from services.quality import elephant_policy, policy_review
from services.quality.review_settings import CONTENT_PRESET, POLICY_ASSIGNEE, POLICY_ASSIGNEE_CHOICES, POLICY_SEED
from shared import settings

logger = structlog.get_logger()

CONTENT_WRITER, PLATFORM_OWNER, NOBODY = POLICY_ASSIGNEE_CHOICES
REWORD_REASON = "policy_reword"          # the routing of a policy row to the writer
REWORDED_REASON = "policy_reworded"      # the hand-off after the writer's rewording
REWORDED_ACTION = "review.policy_reworded"
MASTER_TENANT = "00000000-0000-0000-0000-000000000001"
REWORD_HINT = ("Reword the highlighted words so the tour no longer offers riding an elephant, for example: watch, "
               "feed or bathe the elephants, or walk beside them. Keep the rest of the text as it is.")
PASSAGE_CONTEXT = 60   # technical-constant: characters of text shown each side of a highlighted match
MAX_PASSAGES = 3       # technical-constant: passages shown per row (the review page shows every match)
_FIELD_LABELS = {"name": "name", "subtitle": "subtitle", "summary": "summary", "description": "description",
                 "highlights": "highlights", "itineraries": "itinerary", "seo_title": "SEO title",
                 "seo_meta": "SEO description"}

_warned: set[str] = set()


# ── the setting ────────────────────────────────────────────────────────────────────────────────────────────────────

def assignee_choice() -> str:
    """The setting's value; the seed (content_writer) when it cannot be read or is not a choice."""
    try:
        value = settings.get(POLICY_ASSIGNEE)
    except Exception as e:  # noqa: BLE001 — a settings read never stops the job or a save
        if POLICY_ASSIGNEE not in _warned:
            _warned.add(POLICY_ASSIGNEE)
            logger.warning("policy_reword_setting_unreadable", error=f"{type(e).__name__}: {e}"[:200])
        value = None
    return value if value in POLICY_ASSIGNEE_CHOICES else POLICY_SEED[POLICY_ASSIGNEE][0]


# ── who rewords (pure pick + one read) ─────────────────────────────────────────────────────────────────────────────

PRESET_ROLE_SQL = ("SELECT cis_role FROM shared.staff_role_preset WHERE code = $1 AND NOT archived")


def _oldest(rows: list[dict]) -> Optional[dict]:
    ordered = sorted(rows, key=lambda r: (r.get("created_at") is None, r.get("created_at") or 0, str(r.get("id"))))
    return ordered[0] if ordered else None


def pick(reviewer_rows: list[dict], choice: str, preset_role: Optional[str]) -> Optional[dict]:
    """The assignee among ``reviewer_rows`` (staff who may review, :func:`review_assignment.can_review`): the holder of
    the preset's CIS role (``custom_role``, or a built-in ``role`` with no custom role), the oldest platform owner, or
    None (``none``, or nobody fits)."""
    if choice == CONTENT_WRITER:
        if not preset_role:
            return None
        return _oldest([r for r in reviewer_rows if (r.get("custom_role") or r.get("role")) == preset_role])
    if choice == PLATFORM_OWNER:
        return _oldest([r for r in reviewer_rows if r.get("is_owner")])
    return None


async def assignee(conn, reviewer_rows: list[dict], choice: Optional[str] = None) -> Optional[dict]:
    choice = choice or assignee_choice()
    preset_role = await conn.fetchval(PRESET_ROLE_SQL, CONTENT_PRESET) if choice == CONTENT_WRITER else None
    return pick(reviewer_rows, choice, preset_role)


# ── the routing step of the daily pass ─────────────────────────────────────────────────────────────────────────────

def _candidates_sql(limit: int) -> str:
    return f"""
    SELECT rq.id::text AS id, rq.assigned_to::text AS assigned_to, rq.assigned_by, rq.due_at
      FROM silver_aa_internal.review_queue rq
     WHERE rq.tenant_id = $1::uuid AND rq.review_status = 'pending' AND {policy_review.row_is_policy_sql("rq")}
       AND ((rq.assigned_to IS NULL AND $2::boolean AND $3::uuid IS NOT NULL)
            OR (rq.assigned_by = $4 AND rq.assigned_to IS DISTINCT FROM $3::uuid))
     ORDER BY rq.created_at, rq.id
     LIMIT {int(limit)}
       FOR UPDATE OF rq SKIP LOCKED
"""


_SET_SQL = """
    UPDATE silver_aa_internal.review_queue
       SET assigned_to = $2::uuid, assigned_by = CASE WHEN $2::uuid IS NULL THEN NULL ELSE $3 END,
           assigned_at = CASE WHEN $2::uuid IS NULL THEN NULL ELSE now() END, due_at = $4
     WHERE id = ANY($1::uuid[]) AND review_status = 'pending'
    RETURNING id::text AS id
"""

UNASSIGNED_COUNT_SQL = f"""
    SELECT count(*) AS n FROM silver_aa_internal.review_queue rq
     WHERE rq.tenant_id = $1::uuid AND rq.review_status = 'pending' AND rq.assigned_to IS NULL
       AND {policy_review.row_is_policy_sql("rq")}
"""


def _iso(v: Any) -> Optional[str]:
    return v.isoformat() if v is not None else None


async def _move(conn, rows: list[dict], target_id: Optional[str], due_at: Optional[datetime], *, actor: str,
                reason: str) -> list[str]:
    """Set ``rows`` to ``target_id`` (None = unassigned) and write one audit row per row moved, with what it was."""
    from services.acp_shared.audit_log import write_audit_log
    from services.quality import review_assignment as ra

    if not rows:
        return []
    changed = {r["id"] for r in await conn.fetch(_SET_SQL, [r["id"] for r in rows], target_id, actor[:100],
                                                 due_at if target_id else None)}
    for r in rows:
        if r["id"] not in changed:
            continue
        await write_audit_log(
            conn, tenant_id=MASTER_TENANT, actor=actor[:100],
            action=ra.ASSIGNED_ACTION if target_id else ra.UNASSIGNED_ACTION,
            resource_type="review_queue", resource_id=r["id"],
            details={"reason": reason, "review_ids": [r["id"]], "count": 1, "auto": True,
                     "assignee_id": target_id, "due_at": _iso(due_at) if target_id else None,
                     "from": {"assignee_id": r.get("assigned_to"), "assigned_by": r.get("assigned_by"),
                              "due_at": _iso(r.get("due_at"))}})
    return [r["id"] for r in rows if r["id"] in changed]


async def route_pass(conn, reviewer_rows: list[dict], now: datetime, *, include_unassigned: bool) -> dict:
    """The daily pass's policy step: give the pending policy rows to the assignee (module doc). Returns the job
    result fields: ``policy_assignee`` (id or None), ``policy_assigned`` (from unassigned), ``policy_moved`` (from
    another reviewer), ``policy_released`` (taken back, nobody to give them to), ``policy_unassigned`` (left
    unassigned after the step, the count the Review Queue shows)."""
    from services.quality import review_assignment as ra

    target = await assignee(conn, reviewer_rows)
    tid = target["id"] if target else None
    due = ra.default_due_at(now) if tid else None
    async with conn.transaction():
        rows = [dict(r) for r in await conn.fetch(_candidates_sql(ra.MAX_BULK), MASTER_TENANT, include_unassigned,
                                                  tid, ra.AUTO_ACTOR)]
        changed = set(await _move(conn, rows, tid, due, actor=ra.AUTO_ACTOR, reason=REWORD_REASON))
    done = [r for r in rows if r["id"] in changed]
    out = {"policy_assignee": tid,
           "policy_assigned": sum(1 for r in done if tid and not r.get("assigned_to")),
           "policy_moved": sum(1 for r in done if tid and r.get("assigned_to")),
           "policy_released": sum(1 for r in done if not tid),
           "policy_unassigned": int(await conn.fetchval(UNASSIGNED_COUNT_SQL, MASTER_TENANT) or 0)}
    if tid is None and out["policy_unassigned"]:
        logger.info("policy_reword_no_assignee", choice=assignee_choice(), unassigned=out["policy_unassigned"])
    return out


# ── the rewording is done: the marker clears ───────────────────────────────────────────────────────────────────────

_ROW_SQL = f"""
    SELECT rq.id::text AS id, rq.escalate_detail::text AS escalate_detail, rq.failure_summary,
           rq.assigned_to::text AS assigned_to, rq.assigned_by, rq.due_at, rt.country
      FROM silver_aa_internal.review_queue rq
      JOIN silver_aa_internal.generated_content gc ON gc.id = rq.generated_content_id
      JOIN silver_aa_internal.raw_tours rt ON rt.tour_id = rq.tour_id
     WHERE rq.tour_id = $1::uuid AND rq.tenant_id = $2::uuid AND rq.review_status = 'pending'
       AND gc.version_num = $3 AND {policy_review.row_is_policy_sql("rq")}
     ORDER BY rq.created_at DESC, rq.id LIMIT 1
       FOR UPDATE OF rq
"""
_CLEAR_SQL = """
    UPDATE silver_aa_internal.review_queue SET escalate_detail = $2::jsonb, failure_summary = $3
     WHERE id = $1::uuid AND review_status = 'pending'
"""


def page_hits(fields: dict, country: Optional[str] = None) -> list[dict]:
    """The detector's hits on a version's page text only (``aa_*`` / ``seo_*`` keys, the draft fields), never the
    source."""
    return elephant_policy.scan(elephant_policy.version_content_from_row(fields), None, country=country)


def cleared_detail(escalate_detail: Any) -> Optional[str]:
    """``escalate_detail`` (list or JSON text) without the policy items, as JSON text; None when nothing is left."""
    value = escalate_detail
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (TypeError, ValueError):
            return None
    if not isinstance(value, list):
        return None
    kept = [i for i in value if not (isinstance(i, dict) and i.get("check_id") == policy_review.CHECK_ID)]
    return json.dumps(kept) if kept else None


def cleared_summary(summary: Optional[str]) -> Optional[str]:
    """``failure_summary`` without the policy prefix (and its "; " joiner); None when nothing is left."""
    text = (summary or "").strip()
    if text.startswith(policy_review.SUMMARY_PREFIX):
        text = text[len(policy_review.SUMMARY_PREFIX):].lstrip("; ").strip()
    return text or None


async def after_draft_save(conn, *, tour_id: str, base_version_num: Optional[int], fields: dict, actor: str,
                           now: Optional[datetime] = None) -> Optional[dict]:
    """Called inside the draft save's transaction with the draft's fields after the save. When the pending policy row
    of the draft's base version exists and the saved page text no longer offers riding: clear its marker (audited)
    and hand a row the pass routed on to the default reviewer. Returns what happened, or None (no such row)."""
    from services.acp_shared.audit_log import write_audit_log
    from services.quality import review_assignment as ra

    if base_version_num is None:
        return None
    row = await conn.fetchrow(_ROW_SQL, tour_id, MASTER_TENANT, int(base_version_num))
    if row is None:
        return None
    hits = page_hits(fields, row["country"])
    if hits:
        return {"review_id": row["id"], "cleared": False, "hits": len(hits)}
    now = now or datetime.now(timezone.utc)
    detail, summary = cleared_detail(row["escalate_detail"]), cleared_summary(row["failure_summary"])
    await conn.execute(_CLEAR_SQL, row["id"], detail, summary)
    await write_audit_log(conn, tenant_id=MASTER_TENANT, actor=actor[:100], action=REWORDED_ACTION,
                          resource_type="review_queue", resource_id=row["id"],
                          details={"reason": REWORD_REASON, "tour_id": tour_id,
                                   "base_version_num": int(base_version_num),
                                   "before": {"escalate_detail": row["escalate_detail"],
                                              "failure_summary": row["failure_summary"]}})
    out: dict = {"review_id": row["id"], "cleared": True, "handed_to": None}
    if row["assigned_by"] == ra.AUTO_ACTOR and row["assigned_to"]:
        target = None
        if ra.auto_assign():
            ok = [dict(r) for r in await conn.fetch(ra.REVIEWERS_SQL)]
            target = ra.default_reviewer([r for r in ok if ra.can_review(r)])
        tid = target["id"] if target else None
        await _move(conn, [dict(row)], tid, ra.default_due_at(now) if tid else None, actor=ra.AUTO_ACTOR,
                    reason=REWORDED_REASON)
        out["handed_to"] = tid
    logger.info("policy_reword_cleared", review_id=row["id"], tour_id=tour_id, handed_to=out["handed_to"])
    return out


# ── what the row shows ─────────────────────────────────────────────────────────────────────────────────────────────

def passages(page: dict, country: Optional[str] = None, *, limit: int = MAX_PASSAGES) -> list[dict]:
    """The detector's matches in a version's page text (``aa_*`` / ``seo_*`` keys), each with a little text around it:
    [{field, label, before, match, after}], at most ``limit``. Pure."""
    doc = elephant_policy.version_content_from_row(page)
    out: list[dict] = []
    for field in elephant_policy.CONTENT_FIELDS:
        text = elephant_policy._as_text(doc.get(field))
        if not text:
            continue
        for start, end, _words in elephant_policy.riding_spans(text, country):
            lo, hi = max(0, start - PASSAGE_CONTEXT), min(len(text), end + PASSAGE_CONTEXT)
            out.append({"field": field, "label": _FIELD_LABELS.get(field, field),
                        "before": ("…" if lo > 0 else "") + text[lo:start].replace("\n", " "),
                        "match": text[start:end],
                        "after": text[end:hi].replace("\n", " ") + ("…" if hi < len(text) else "")})
            if len(out) >= limit:
                return out
    return out


__all__ = ["CONTENT_WRITER", "NOBODY", "PLATFORM_OWNER", "REWORDED_ACTION", "REWORDED_REASON", "REWORD_HINT",
           "REWORD_REASON", "after_draft_save", "assignee", "assignee_choice", "cleared_detail", "cleared_summary",
           "page_hits", "passages", "pick", "route_pass"]
