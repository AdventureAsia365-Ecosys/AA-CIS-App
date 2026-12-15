"""AA-1406 (S312) — tour content waiting for an approver to publish it: the "Send for approval" mark of a tour's
wording draft, and the one FROM / WHERE that the Today tile ``content_to_publish``, the writer's watch row
``sent_for_approval``, their Today items and the list page /admin/today/to-publish all read.

The mark. A person who may not publish (a custom role without content.publish) presses Send for approval on the tour's
open wording draft (POST /admin/tours/{id}/draft/send, api/routers/admin_pipeline/drafts.py). That writes
``generated_content.metadata.sent_for_approval = {by, at, text_sha, edited_at}`` (``text_sha`` the human_attest hash of
the draft's text, ``edited_at`` the draft's own column at that moment) and one audit row. It never publishes and never
changes the status. The mark is current only while both still match the draft: the next save of the draft marks it
``changed`` in the same UPDATE (:data:`WITHDRAW`, so the writer reads "changed since you sent it"), a new draft never
inherits it (the copy of the base version strips it), a facts save of the tour marks it changed too
(:data:`CLEAR_TOUR_SQL`: a hand-made tour's facts go live with its wording), and the counter also compares
``edited_at`` (:data:`TO_PUBLISH_FROM`), so a mark a writer forgot to clear never counts. The approver therefore never
publishes another text than the one that was sent. Send again replaces the mark.

What waits (``TO_PUBLISH_FROM``, parameters ``$1`` the viewer's actor ``admin:<id>`` or NULL, ``$2`` mine):

- a human wording draft (status 'draft', origin 'human') with a current mark, entered when it was sent;
- AA-1407 PR 3 (S313): a fact draft, a supply copy draft and an AA content draft with a current send mark
  (services/content_generation/send_marks.py: the audit trail is the mark), entered when it was sent. A fact draft no
  longer counts from its first save: like the wording, it waits for the writer's Send (its checks must pass);
- never a trashed tour, and never a wording draft whose base version has a pending Review Queue row: that draft is
  published from the review (Publish to Master takes the human draft whose parent is the review's version), so it
  shows in the Review Queue tiles only and nothing shows twice;
- AA-1406 F1 (S313): never a draft of a tour held by a pending elephant-riding policy row, its wording or its facts:
  the business owner decides the hold first, and the hold shows only in ``review_held_by_policy`` (watch, no due
  time, never reminded). A wording draft from another version while a held S1 run (not a policy row) waits in review
  still counts. The writer's own list (``mine``) keeps a held tour's draft, so she still sees what she sent;
- ``mine`` false: everything except what the viewer sent or wrote (an own draft is not an approval, whatever the
  two-person switch says); ``mine`` true: only that (the writer's "Sent for approval" watch row). A viewer without a
  verified company sign-in (NULL actor) excludes nothing and owns nothing.

No notification, e-mail or reminder: Today pulls it when it is opened. Read-only apart from the mark. No LLM.
"""
from __future__ import annotations

import json
from typing import Any, Optional

from services.content_generation import send_marks
from services.quality import human_attest, policy_review

MARK_KEY = "sent_for_approval"
# The jsonb expression of a draft's metadata with its mark (if any) taken back: kept, flagged ``changed`` (the save).
WITHDRAW = (f"CASE WHEN metadata ? '{MARK_KEY}' "
            f"THEN jsonb_set(metadata, '{{{MARK_KEY},changed}}', 'true'::jsonb) ELSE metadata END")

# Under the save's advisory lock: the mark of the open human draft, built from the row itself (edited_at in the
# database's own precision, so the counter's comparison is exact).
MARK_SQL = f"""
    UPDATE silver_aa_internal.generated_content
       SET metadata = COALESCE(metadata, '{{}}'::jsonb) || jsonb_build_object('{MARK_KEY}', jsonb_build_object(
               'by', $2::text, 'at', now(), 'text_sha', $3::text, 'edited_at', edited_at))
     WHERE id = $1::uuid AND status = 'draft' AND origin = 'human'
    RETURNING metadata->'{MARK_KEY}' AS mark
"""

# AA-1407 PR 3: the writer's Withdraw removes the mark (the audit row keeps who sent it and when).
UNMARK_SQL = f"""
    UPDATE silver_aa_internal.generated_content SET metadata = metadata - '{MARK_KEY}'
     WHERE id = $1::uuid AND status = 'draft' AND origin = 'human'
"""

# A facts save of the tour (content workspace): the wording draft's mark no longer covers what would go live.
CLEAR_TOUR_SQL = f"""
    UPDATE silver_aa_internal.generated_content SET metadata = {WITHDRAW}
     WHERE tour_id = $1::uuid AND status = 'draft' AND origin = 'human' AND metadata ? '{MARK_KEY}'
       AND NOT coalesce((metadata->'{MARK_KEY}'->>'changed')::boolean, false)
"""

WORDING, FACTS, SUPPLY, AA_CONTENT = "wording", "facts", "supply", "aa_content"
TYPE_LABEL = {WORDING: "Tour wording", FACTS: "Tour facts", SUPPLY: "Hotel or service copy", AA_CONTENT: "AA content"}

# AA-1407 PR 3: the fact, supply copy and AA content drafts count only with a current send mark (the audit trail,
# services/content_generation/send_marks.py); each branch names its label and link, a non-tour row has no tour_id
# (null in the list: ToPublishItem.tour_id is optional). An AA content draft opens its group's editor on the AA content
# page (``group``: the CIS 275 CHECK keeps group_key to [a-z0-9-], so it needs no URL escaping).
_FACTS_BRANCH = f"""
            SELECT '{FACTS}'::text AS kind, d.id::text AS item_id, d.tour_id, m.actor AS sent_by,
                   m.created_at AS entered_at, NULL::smallint AS base_num, NULL::text AS label,
                   NULL::text AS href
              FROM silver_aa_internal.raw_tour_fact_draft d
              JOIN {send_marks.latest_sql(send_marks.FACTS, 'd.id')} ON {send_marks.current_sql(send_marks.FACTS)}
             WHERE d.status = 'draft'"""
_SUPPLY_BRANCH = f"""
            SELECT '{SUPPLY}'::text, v.id::text, NULL::uuid, m.actor, m.created_at, NULL::smallint, e.title,
                   '/admin/supply-content/' || e.id::text
              FROM shared.supply_content_version v
              JOIN shared.supply_entity e ON e.id = v.entity_id
              JOIN {send_marks.latest_sql(send_marks.SUPPLY, 'v.id')} ON {send_marks.current_sql(send_marks.SUPPLY)}
             WHERE v.status = 'draft'
               AND NOT EXISTS (SELECT 1 FROM shared.supply_content_version n WHERE n.entity_id = v.entity_id
                                  AND n.status = 'draft' AND n.content_version > v.content_version)"""
_AA_BRANCH = f"""
            SELECT '{AA_CONTENT}'::text, v.content_id::text, NULL::uuid, m.actor, m.created_at, NULL::smallint,
                   coalesce(nullif(v.title, ''), i.group_key),
                   '/admin/aa-content?status=draft&group=' || i.group_key
              FROM gold_aa_internal.aa_content_version v
              JOIN gold_aa_internal.aa_content_item i ON i.content_id = v.content_id
              JOIN {send_marks.latest_sql(send_marks.AA_CONTENT, 'v.content_id')}
                ON {send_marks.current_sql(send_marks.AA_CONTENT)}
             WHERE v.status = 'draft' AND i.retired_at IS NULL"""

# AA-1406 F1 (S313): a tour held by a pending elephant-riding policy row never counts here, whatever the draft (its
# wording or its facts): the business owner decides the hold in the Review Queue first (review_held_by_policy).
_POLICY_HELD = (f"EXISTS (SELECT 1 FROM silver_aa_internal.review_queue ph WHERE ph.tour_id = tp.tour_id"
                f" AND ph.review_status = 'pending' AND {policy_review.row_is_policy_sql('ph')})")

TO_PUBLISH_FROM = f"""
      FROM (
            SELECT '{WORDING}'::text AS kind, gc.id::text AS item_id, gc.tour_id,
                   gc.metadata->'{MARK_KEY}'->>'by' AS sent_by,
                   (gc.metadata->'{MARK_KEY}'->>'at')::timestamptz AS entered_at, gc.parent_version_num AS base_num,
                   NULL::text AS label, NULL::text AS href
              FROM silver_aa_internal.generated_content gc
             WHERE gc.status = 'draft' AND gc.origin = 'human' AND gc.metadata ? '{MARK_KEY}'
               AND NOT coalesce((gc.metadata->'{MARK_KEY}'->>'changed')::boolean, false)
               AND (gc.metadata->'{MARK_KEY}'->>'edited_at')::timestamptz IS NOT DISTINCT FROM gc.edited_at
            UNION ALL{_FACTS_BRANCH}
            UNION ALL{_SUPPLY_BRANCH}
            UNION ALL{_AA_BRANCH}
           ) tp
      LEFT JOIN silver_aa_internal.raw_tours rt ON rt.tour_id = tp.tour_id
     WHERE (tp.tour_id IS NULL OR (rt.tour_id IS NOT NULL AND rt.deleted_at IS NULL))
       AND NOT EXISTS (SELECT 1 FROM silver_aa_internal.review_queue rq
                         JOIN silver_aa_internal.generated_content rv ON rv.id = rq.generated_content_id
                        WHERE rq.tour_id = tp.tour_id AND rq.review_status = 'pending'
                          AND rv.version_num = tp.base_num)
       AND ($2::boolean OR NOT (tp.tour_id IS NOT NULL AND {_POLICY_HELD}))
       AND CASE WHEN $2::boolean THEN tp.sent_by = $1::text
                ELSE ($1::text IS NULL OR tp.sent_by IS DISTINCT FROM $1::text) END
"""
ENTERED = "tp.entered_at"
IDENT = "tp.kind || ':' || tp.item_id"
LABEL = ("coalesce(tp.label, (SELECT pt.aa_name FROM gold_aa_internal.published_tours pt "
         "WHERE pt.tour_id = tp.tour_id), rt.src_name)")
TYPE_SQL = ("CASE tp.kind " + " ".join(f"WHEN '{k}' THEN '{v}'" for k, v in TYPE_LABEL.items())
            + " ELSE 'Tour content' END")
# A hand-made tour opens in the content workspace; a sheet tour in Master Content (its tour deep link); a supply copy
# or AA content draft its own page.
LINK = ("coalesce(tp.href, CASE WHEN rt.entry_origin = 'manual' THEN '/admin/content-workspace/' || tp.tour_id::text "
        "ELSE '/admin/master-content?tour=' || tp.tour_id::text END)")

SUMMARY_SQL = f"SELECT count(*) AS n, min({ENTERED}) AS oldest {TO_PUBLISH_FROM}"
LIST_SQL = f"""
    SELECT {IDENT} AS id, tp.kind, tp.tour_id::text AS tour_id, {LABEL} AS label, {TYPE_SQL} AS type,
           {LINK} AS href, {ENTERED} AS entered_at, tp.sent_by
      {TO_PUBLISH_FROM}
     ORDER BY {ENTERED} ASC NULLS LAST, 1
     LIMIT $3
"""


def params(actor: Optional[str], mine: bool) -> list:
    """``$1`` / ``$2`` of :data:`TO_PUBLISH_FROM`."""
    return [actor, bool(mine)]


def _meta(metadata: Any) -> dict:
    if isinstance(metadata, str):
        try:
            metadata = json.loads(metadata)
        except ValueError:
            return {}
    return metadata if isinstance(metadata, dict) else {}


def mark_of(metadata: Any) -> Optional[dict]:
    """The draft's mark, or None."""
    value = _meta(metadata).get(MARK_KEY)
    return value if isinstance(value, dict) else None


def _same_instant(stored: Any, edited_at: Any) -> bool:
    from datetime import datetime
    if edited_at is None:
        return stored is None
    if not isinstance(stored, str):
        return False
    try:
        return datetime.fromisoformat(stored) == edited_at
    except ValueError:
        return False


def _metadata_of(draft: Any) -> Any:
    """The row's metadata (a mapping or an asyncpg Record without the column answers None)."""
    try:
        return draft["metadata"]
    except (KeyError, IndexError):
        return None


def is_current(draft: Any) -> bool:
    """The draft's mark covers its text and its last save (both the text hash and ``edited_at`` match)."""
    mark = mark_of(_metadata_of(draft))
    if mark is None or mark.get("changed") is True:
        return False
    return mark.get("text_sha") == human_attest.text_sha(draft) and _same_instant(mark.get("edited_at"),
                                                                                  draft["edited_at"])


def view(draft: Any) -> Optional[dict]:
    """The draft payload's ``sent_for_approval``: {by, at, current}, or None when never sent (or stripped)."""
    mark = mark_of(_metadata_of(draft))
    if mark is None:
        return None
    return {"by": mark.get("by"), "at": mark.get("at"), "current": is_current(draft)}


async def facts_saved(conn, tour_id: str) -> None:
    """A facts save of the tour (content workspace, services/content_workspace/store.save_facts) marks the wording
    draft's mark changed: a hand-made tour's facts go live with its wording, so the approver would otherwise publish
    other facts than the ones that were sent."""
    await conn.execute(CLEAR_TOUR_SQL, tour_id)


async def summary(conn, *, actor: Optional[str], mine: bool) -> dict:
    """``{count, oldest_at}`` of :data:`TO_PUBLISH_FROM` (the Today tiles)."""
    row = await conn.fetchrow(SUMMARY_SQL, *params(actor, mine))
    return {"count": int(row["n"] or 0), "oldest_at": row["oldest"]}


async def list_items(conn, *, actor: Optional[str], mine: bool, limit: int) -> list[dict]:
    """The rows of the list page, oldest first (same FROM / WHERE as :func:`summary`)."""
    rows = await conn.fetch(LIST_SQL, *params(actor, mine), limit)
    return [{"id": r["id"], "kind": r["kind"], "tour_id": r["tour_id"],
             "label": (r["label"] or "").strip()[:160] or TYPE_LABEL.get(r["kind"], "Tour"),
             "type": r["type"], "href": r["href"], "entered_at": r["entered_at"], "mine": r["sent_by"] == actor}
            for r in rows]
