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
  draft of the row's version no longer offers riding on its page text, the policy items of ``escalate_detail`` are
  replaced by one *reworded* item (``REWORDED_CHECK_ID``, which keeps the policy items and the old
  ``failure_summary``: the undo) and ``failure_summary`` loses the policy prefix; audit ``review.policy_reworded``. A
  row the pass had routed goes on to the default reviewer like any other row (or back to unassigned when the
  auto-assign is off): the person with publish rights publishes the edited copy (the Review Queue's Publish to Master,
  which publishes the open draft). The row still points at the unreworded version, so a plain Approve of a reworded
  row is refused (:func:`approve_refusal`, 409 ``reworded_copy_waiting``; the list says so, ``reworded_copy``): it
  would put the riding text back on sale. Riding in the raw source alone does not keep the marker (the writer cannot
  change the source); the publish guard still asks the publish itself to be a person's (tour_lifecycle).
- **Rewording undone** (:func:`after_draft_discard`, and :func:`after_draft_save` when a later save offers riding
  again): the reworded item gives the policy items and the summary back (audit ``review.policy_reword_undone``), and a
  row the pass assigned goes back to the person who rewords. The row is a policy row again (badge, passages, the
  held-Master approve that records the policy's human review).
- **What to show** (:func:`passages`, :func:`reword_hint`): the detector's matches in the version's page text with a
  little context, and the hint of the setting ``cis.content.review.policy_reword_hint`` (CIS 537, one line per
  language, English the fallback; :func:`hint_problem` is its Settings API check). No model call.
"""
from __future__ import annotations

import json
import re
import unicodedata
from datetime import datetime, timezone
from typing import Any, Optional

import structlog

from services.quality import elephant_policy, policy_review
from services.quality.review_settings import (CONTENT_PRESET, POLICY_ASSIGNEE, POLICY_ASSIGNEE_CHOICES,
                                             POLICY_HINT_SEED, POLICY_REWORD_HINT, POLICY_SEED)
from shared import settings

logger = structlog.get_logger()

CONTENT_WRITER, PLATFORM_OWNER, NOBODY = POLICY_ASSIGNEE_CHOICES
REWORD_REASON = "policy_reword"          # the routing of a policy row to the writer
REWORDED_REASON = "policy_reworded"      # the hand-off after the writer's rewording
REWORDED_ACTION = "review.policy_reworded"
UNDONE_ACTION = "review.policy_reword_undone"
# The item that replaces the policy items of a reworded row (never matched by policy_review.row_is_policy_sql).
REWORDED_CHECK_ID = f"{policy_review.CHECK_ID}_reworded"
REWORDED_JSON = json.dumps([{"check_id": REWORDED_CHECK_ID}])
REWORDED_COPY_WAITING = "reworded_copy_waiting"   # the 409 code of a plain approve of a reworded row
MASTER_TENANT = "00000000-0000-0000-0000-000000000001"
HINT_FALLBACK_LANG = "en"
HINT_MAX_CHARS = 400   # technical-constant: the shape of a one-line hint (validator bound, not a policy value)
_LANG_RE = re.compile(r"^[a-z]{2}$")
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


def hint_problem(value: Any) -> Optional[str]:
    """Why ``value`` is not a valid ``cis.content.review.policy_reword_hint`` (None when it is): an object of
    two-letter language code to one non-empty line of at most :data:`HINT_MAX_CHARS` characters, with ``en``. The
    Settings API answers 422 with this reason (api/services/settings_registry.shape_problem)."""
    if not isinstance(value, dict) or not value:
        return "value must be a JSON object of language code to hint line, with \"en\""
    if HINT_FALLBACK_LANG not in value:
        return "the hint must have an English line (\"en\"): it is the fallback of every other language"
    for lang, line in value.items():
        if not isinstance(lang, str) or not _LANG_RE.match(lang):
            return f"language code {lang!r} must be two lowercase letters (en, vi, ...)"
        if not isinstance(line, str) or not line.strip():
            return f"the {lang} line must not be empty"
        if any(unicodedata.category(ch)[0] == "C" or unicodedata.category(ch) in ("Zl", "Zp") for ch in line):
            return f"the {lang} line must be one line of plain text (no tab, line break or control character)"
        if len(line.strip()) > HINT_MAX_CHARS:
            return f"the {lang} line is longer than {HINT_MAX_CHARS} characters"
    return None


def reword_hint() -> dict[str, str]:
    """The rewording hint in force, one line per language: the setting's value when it reads and fits
    :func:`hint_problem`, else the CIS 537 seed (never raises; logged once per process)."""
    try:
        value = settings.get(POLICY_REWORD_HINT)
    except Exception as e:  # noqa: BLE001 — a settings read never stops the list or the review page
        if POLICY_REWORD_HINT not in _warned:
            _warned.add(POLICY_REWORD_HINT)
            logger.warning("policy_reword_setting_unreadable", key=POLICY_REWORD_HINT,
                           error=f"{type(e).__name__}: {e}"[:200])
        value = None
    problem = hint_problem(value) if value is not None else "unset"
    if problem:
        if value is not None and f"{POLICY_REWORD_HINT}:shape" not in _warned:
            _warned.add(f"{POLICY_REWORD_HINT}:shape")
            logger.warning("policy_reword_setting_refused", key=POLICY_REWORD_HINT, problem=problem)
        return dict(POLICY_HINT_SEED)
    return {lang: line.strip() for lang, line in value.items()}


def hint_for(lang: Optional[str] = None, hint: Optional[dict] = None) -> str:
    """The hint line in ``lang`` (the English line when the setting has none for it)."""
    hint = hint or reword_hint()
    return hint.get((lang or HINT_FALLBACK_LANG).lower()[:2]) or hint[HINT_FALLBACK_LANG]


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


# ── the rewording is done: the marker becomes the reworded item; undone on discard ──────────────────────────────────

_ROW_SQL = f"""
    SELECT rq.id::text AS id, rq.escalate_detail::text AS escalate_detail, rq.failure_summary,
           rq.assigned_to::text AS assigned_to, rq.assigned_by, rq.due_at, rt.country,
           ({policy_review.row_is_policy_sql("rq")}) AS marked
      FROM silver_aa_internal.review_queue rq
      JOIN silver_aa_internal.generated_content gc ON gc.id = rq.generated_content_id
      JOIN silver_aa_internal.raw_tours rt ON rt.tour_id = rq.tour_id
     WHERE rq.tour_id = $1::uuid AND rq.tenant_id = $2::uuid AND rq.review_status = 'pending'
       AND gc.version_num = $3
       AND ({policy_review.row_is_policy_sql("rq")} OR COALESCE(rq.escalate_detail @> '{REWORDED_JSON}'::jsonb, false))
     ORDER BY rq.created_at DESC, rq.id LIMIT 1
       FOR UPDATE OF rq
"""
_SET_DETAIL_SQL = """
    UPDATE silver_aa_internal.review_queue SET escalate_detail = $2::jsonb, failure_summary = $3
     WHERE id = $1::uuid AND review_status = 'pending'
"""
_PENDING_DETAIL_SQL = """
    SELECT escalate_detail::text AS escalate_detail FROM silver_aa_internal.review_queue
     WHERE id = $1::uuid AND review_status = 'pending'
"""


def _items(escalate_detail: Any) -> list:
    value = escalate_detail
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (TypeError, ValueError):
            return []
    return value if isinstance(value, list) else []


def _is(item: Any, check_id: str) -> bool:
    return isinstance(item, dict) and item.get("check_id") == check_id


def page_hits(fields: dict, country: Optional[str] = None) -> list[dict]:
    """The detector's hits on a version's page text only (``aa_*`` / ``seo_*`` keys, the draft fields), never the
    source."""
    return elephant_policy.scan(elephant_policy.version_content_from_row(fields), None, country=country)


def reworded_detail(escalate_detail: Any, failure_summary: Optional[str], draft_version_num: Optional[int]) -> str:
    """``escalate_detail`` of a reworded row, as JSON text: the other items kept, the policy items replaced by one
    reworded item that holds them and the old ``failure_summary`` (``was``, what :func:`restored` gives back)."""
    items = _items(escalate_detail)
    n = int(draft_version_num) if draft_version_num is not None else None
    item = {"check_id": REWORDED_CHECK_ID, "where": None, "field": None, "draft_version_num": n,
            "description": (f"Reworded in the edited copy v{n}: publish that copy. Approve would put this version "
                            "on sale as it is") if n is not None else "Reworded in an edited copy: publish that copy",
            "source_span": None, "suggested_fix": None,
            "was": {"policy_items": [i for i in items if _is(i, policy_review.CHECK_ID)],
                    "failure_summary": failure_summary}}
    return json.dumps([i for i in items if not _is(i, policy_review.CHECK_ID) and not _is(i, REWORDED_CHECK_ID)]
                      + [item])


def reworded_item(escalate_detail: Any) -> Optional[dict]:
    """The reworded item of a row's ``escalate_detail``, or None (not reworded)."""
    return next((i for i in _items(escalate_detail) if _is(i, REWORDED_CHECK_ID)), None)


def restored(escalate_detail: Any) -> Optional[tuple[str, Optional[str]]]:
    """(``escalate_detail`` JSON text, ``failure_summary``) of a reworded row put back: the policy items and the
    summary it had; None when the row is not reworded (or its item lost what it was)."""
    item = reworded_item(escalate_detail)
    was = item.get("was") if item else None
    if not isinstance(was, dict) or not was.get("policy_items"):
        return None
    others = [i for i in _items(escalate_detail) if not _is(i, REWORDED_CHECK_ID)]
    return json.dumps(others + list(was["policy_items"])), was.get("failure_summary")


def cleared_summary(summary: Optional[str]) -> Optional[str]:
    """``failure_summary`` without the policy prefix (and its "; " joiner); None when nothing is left."""
    text = (summary or "").strip()
    if text.startswith(policy_review.SUMMARY_PREFIX):
        text = text[len(policy_review.SUMMARY_PREFIX):].lstrip("; ").strip()
    return text or None


def refusal(escalate_detail: Any) -> Optional[dict]:
    """Why a plain Approve of this row is refused (None = it is not): the row was reworded in an edited copy, and the
    row's own version still offers riding. {code, draft_version_num, message}. Pure."""
    item = reworded_item(escalate_detail)
    if item is None:
        return None
    n = item.get("draft_version_num")
    copy = f"the edited copy v{n}" if n is not None else "an edited copy"
    return {"code": REWORDED_COPY_WAITING, "draft_version_num": n,
            "message": (f"This version was reworded in {copy}, so approving it would put the elephant riding back on "
                        "sale: publish the edited copy (Publish to Master on the review page). To put this version on "
                        "sale as it is, discard the edited copy first.")}


async def approve_refusal(conn, review_id: str) -> Optional[dict]:
    """:func:`refusal` of a pending Review Queue row (v1_pipeline.approve_review answers 409 with it)."""
    row = await conn.fetchrow(_PENDING_DETAIL_SQL, str(review_id))
    return refusal(row["escalate_detail"]) if row else None


async def _reviewers(conn) -> list[dict]:
    from services.quality import review_assignment as ra
    return [r for r in (dict(x) for x in await conn.fetch(ra.REVIEWERS_SQL)) if ra.can_review(r)]


async def _reword(conn, row, *, tour_id: str, base_version_num: int, actor: str, now: datetime) -> dict:
    from services.acp_shared.audit_log import write_audit_log
    from services.quality import review_assignment as ra

    detail = reworded_detail(row["escalate_detail"], row["failure_summary"], await _draft_num(conn, tour_id))
    await conn.execute(_SET_DETAIL_SQL, row["id"], detail, cleared_summary(row["failure_summary"]))
    await write_audit_log(conn, tenant_id=MASTER_TENANT, actor=actor[:100], action=REWORDED_ACTION,
                          resource_type="review_queue", resource_id=row["id"],
                          details={"reason": REWORD_REASON, "tour_id": tour_id, "base_version_num": base_version_num,
                                   "before": {"escalate_detail": row["escalate_detail"],
                                              "failure_summary": row["failure_summary"]}})
    out: dict = {"review_id": row["id"], "cleared": True, "handed_to": None}
    if row["assigned_by"] == ra.AUTO_ACTOR and row["assigned_to"]:
        target = ra.default_reviewer(await _reviewers(conn)) if ra.auto_assign() else None
        tid = target["id"] if target else None
        await _move(conn, [dict(row)], tid, ra.default_due_at(now) if tid else None, actor=ra.AUTO_ACTOR,
                    reason=REWORDED_REASON)
        out["handed_to"] = tid
    logger.info("policy_reword_cleared", review_id=row["id"], tour_id=tour_id, handed_to=out["handed_to"])
    return out


async def _restore(conn, row, *, tour_id: str, base_version_num: int, actor: str, cause: str,
                   now: datetime) -> Optional[dict]:
    from services.acp_shared.audit_log import write_audit_log
    from services.quality import review_assignment as ra

    back = restored(row["escalate_detail"])
    if back is None:
        return None
    await conn.execute(_SET_DETAIL_SQL, row["id"], *back)
    await write_audit_log(conn, tenant_id=MASTER_TENANT, actor=actor[:100], action=UNDONE_ACTION,
                          resource_type="review_queue", resource_id=row["id"],
                          details={"reason": REWORD_REASON, "cause": cause, "tour_id": tour_id,
                                   "base_version_num": base_version_num,
                                   "before": {"escalate_detail": row["escalate_detail"],
                                              "failure_summary": row["failure_summary"]}})
    out: dict = {"review_id": row["id"], "restored": True, "returned_to": None}
    if row["assigned_by"] == ra.AUTO_ACTOR and row["assigned_to"]:
        # a row the pass assigned goes back to the person who rewords now (the daily pass would move it too)
        target = await assignee(conn, await _reviewers(conn))
        tid = target["id"] if target else None
        if tid != row["assigned_to"]:
            await _move(conn, [dict(row)], tid, ra.default_due_at(now) if tid else None, actor=ra.AUTO_ACTOR,
                        reason=REWORD_REASON)
        out["returned_to"] = tid
    logger.info("policy_reword_undone", review_id=row["id"], tour_id=tour_id, cause=cause,
                returned_to=out["returned_to"])
    return out


async def _draft_num(conn, tour_id: str) -> Optional[int]:
    return await conn.fetchval("SELECT version_num FROM silver_aa_internal.generated_content WHERE tour_id = $1::uuid "
                               "AND status = 'draft' ORDER BY version_num DESC LIMIT 1", tour_id)


async def after_draft_save(conn, *, tour_id: str, base_version_num: Optional[int], fields: dict, actor: str,
                           now: Optional[datetime] = None) -> Optional[dict]:
    """Called inside the draft save's transaction with the draft's fields after the save. The pending policy row of
    the draft's base version: when the saved page text no longer offers riding, its marker becomes the reworded item
    (audited) and a row the pass routed is handed on to the default reviewer; a reworded row whose draft offers riding
    again is a policy row again (:func:`after_draft_discard`'s undo). Returns what happened, or None (no such row)."""
    if base_version_num is None:
        return None
    row = await conn.fetchrow(_ROW_SQL, tour_id, MASTER_TENANT, int(base_version_num))
    if row is None:
        return None
    hits = page_hits(fields, row["country"])
    now = now or datetime.now(timezone.utc)
    if not row["marked"]:   # already reworded
        if not hits:
            return {"review_id": row["id"], "cleared": True, "unchanged": True}
        return await _restore(conn, row, tour_id=tour_id, base_version_num=int(base_version_num), actor=actor,
                              cause="draft_saved_with_riding", now=now)
    if hits:
        return {"review_id": row["id"], "cleared": False, "hits": len(hits)}
    return await _reword(conn, row, tour_id=tour_id, base_version_num=int(base_version_num), actor=actor, now=now)


async def after_draft_discard(conn, *, tour_id: str, base_version_num: Optional[int], actor: str,
                              now: Optional[datetime] = None) -> Optional[dict]:
    """Called inside the draft discard's transaction: the reworded row of the discarded draft's base version is a
    policy row again (marker and summary back, audited ``review.policy_reword_undone``; a row the pass assigned goes
    back to the person who rewords). None when there is no such row."""
    if base_version_num is None:
        return None
    row = await conn.fetchrow(_ROW_SQL, tour_id, MASTER_TENANT, int(base_version_num))
    if row is None or row["marked"]:
        return None
    return await _restore(conn, row, tour_id=tour_id, base_version_num=int(base_version_num), actor=actor,
                          cause="draft_discarded", now=now or datetime.now(timezone.utc))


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


__all__ = ["CONTENT_WRITER", "NOBODY", "PLATFORM_OWNER", "REWORDED_ACTION", "REWORDED_CHECK_ID",
           "REWORDED_COPY_WAITING", "REWORDED_REASON", "REWORD_REASON", "UNDONE_ACTION", "after_draft_discard",
           "after_draft_save", "approve_refusal", "assignee", "assignee_choice", "cleared_summary", "hint_for",
           "hint_problem", "page_hits", "passages", "pick", "refusal", "restored", "reword_hint", "reworded_detail",
           "reworded_item", "route_pass"]
