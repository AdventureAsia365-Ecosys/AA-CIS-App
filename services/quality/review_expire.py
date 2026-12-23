"""AA-1409 (S311, wave 1 of the S311 automation proposal) — close the Review Queue rows of an older version once a newer
version of the tour is live.

A pending row that holds a version older than the tour's live Master is never acted on: it clutters the business
owner's queue and the Late strip on Today, and approving it could put the older text over the live one. The daily
review assignment pass (job ``review_assignment_tick``) runs :func:`expire_pass` first, before the routing of the policy
reviews, the auto-assign and the reminders, so a row about to close is never assigned or reminded.

A row closes only when ALL of these hold (:func:`eligible_sql`):

- master tenant, an S1 row (``generated_content_id`` set; a tenant T2 row carries ``tenant_tour_version_id``), pending,
  and its source still live (``shared.tour_liveness.live_source_sql``);
- not an elephant-riding policy review (``policy_review.row_is_policy_sql``): the content writer rewords those
  (AA-1404);
- not a held staff rewrite (``failure_summary`` without ``content_publish_gate.HELD_SUMMARY``): only an approver
  closes one (AA-1393); nor a pilot or sample hold of the cheap publish gate (AA-1468; every summary of
  ``content_publish_gate.HELD_SUMMARIES``);
- the tour's Master is ``active`` with no ``master_status_reason`` (inactive, policy_hold and trashed tours are out);
- the row's ``version_num`` is LOWER than the live Master's (a newer row may carry a fact fix: kept);
- no open human draft (``status 'draft'``, ``origin 'human'``) is based on that version (``parent_version_num``);
- not reopened by an administrator before (a ``review.reopened`` audit row names it): a person decided to keep it;
- its age, counted from the later of the row's ``created_at`` and the time the current Master went live (the later of
  ``published_tours.published_at`` and ``updated_at``), is at least ``cis.content.review.expire_live_days``.

The setting (CIS 536; 0-90 days, default 0) is the threshold; 0 = off: a dry run that only counts the rows it would
close (every eligible row, whatever its age) and their ages, for the tech lead to read before setting a value.

A closed row: ``review_status = 'dismissed'`` (no new enum value), ``reviewed_by`` = :data:`ACTOR`, ``reviewed_at``,
and a note appended to ``reviewer_notes``. One ``review.expired`` audit row per closed row (rule version, threshold,
live Master version, row age). No writing-memory reason code and no grounding outcome: not a human judgement, never a
training signal. Closing never publishes and never changes live text or prices. At most :data:`MAX_PER_RUN` rows per
run; the next run takes the rest.

Undo: :func:`reopen` (POST /admin/review-queue/{id}/reopen, administrators only) puts a row this step closed back to
pending with a ``review.reopened`` audit row; it refuses when the tour is no longer active or a newer pending row of
the tour exists. Rows are never deleted.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Optional

import structlog

from services.quality.review_settings import EXPIRE_LIVE_DAYS, EXPIRE_SEED
from shared import settings

logger = structlog.get_logger()

ACTOR = "system:auto/review_expire_live"
RULE_VERSION = "rule@v1"
EXPIRED_ACTION = "review.expired"
REOPENED_ACTION = "review.reopened"
MASTER_TENANT = "00000000-0000-0000-0000-000000000001"
MAX_PER_RUN = 500  # technical-constant: rows per run (one transaction); the next run takes the rest
REOPEN_NOTE = "Reopened by an administrator"

# The reasons reopen refuses (409 detail code)
NOT_CLOSED_HERE = "not_closed_automatically"
TOUR_NOT_ACTIVE = "tour_not_active"
NEWER_PENDING = "newer_pending_row"
REOPEN_MESSAGES = {
    NOT_CLOSED_HERE: "Only a row the system closed because a newer version is live can be reopened here.",
    TOUR_NOT_ACTIVE: "The tour is no longer live, so this older version stays closed.",
    NEWER_PENDING: "A newer version of this tour already waits for review.",
}

_warned: set[str] = set()


def expire_days() -> int:
    """The setting, bounded to its 0-90 range; the compiled default (0, off) when it cannot be read."""
    default, lo, hi = EXPIRE_SEED[EXPIRE_LIVE_DAYS]
    try:
        d = settings.definition(EXPIRE_LIVE_DAYS)
        default, lo, hi = d.default_value, d.min_value, d.max_value
    except Exception:  # noqa: BLE001 — not compiled (a checkout without CIS 536)
        pass
    try:
        value = int(settings.get(EXPIRE_LIVE_DAYS))
    except Exception as e:  # noqa: BLE001 — a settings read never stops the job
        if EXPIRE_LIVE_DAYS not in _warned:
            _warned.add(EXPIRE_LIVE_DAYS)
            logger.warning("review_expire_setting_unreadable", error=f"{type(e).__name__}: {e}"[:200])
        value = int(default)
    return min(int(hi), max(int(lo), value))


def note(live_since: datetime) -> str:
    """The reviewer note of a closed row (pure): the ICT day the current Master went live."""
    day = live_since.astimezone(timezone(timedelta(hours=7))).date().isoformat()
    return f"Closed automatically: tour live since {day}; this older version was never published"


def eligible_sql() -> str:
    """The eligible rows with their facts; $1 = the master tenant, $2 = the held summaries (text[]), $3 = now, $4 = the
    minimum age in days (0 = any age). Oldest first, at most :data:`MAX_PER_RUN`; ``FOR UPDATE OF rq SKIP LOCKED`` so a
    person acting on a row at the same moment wins."""
    from api.services.content_publish_gate import HELD_ROW_MATCH
    from services.quality import policy_review
    from shared.tour_liveness import live_source_sql

    return f"""
    SELECT rq.id::text AS id, rq.tour_id::text AS tour_id, gc.version_num AS row_version,
           lgc.id::text AS master_version_id, lgc.version_num AS master_version,
           GREATEST(pt.published_at, pt.updated_at) AS live_since,
           GREATEST(rq.created_at, pt.published_at, pt.updated_at) AS age_from
      FROM silver_aa_internal.review_queue rq
      JOIN silver_aa_internal.generated_content gc ON gc.id = rq.generated_content_id
      JOIN silver_aa_internal.raw_tours rt ON rt.tour_id = rq.tour_id
      JOIN gold_aa_internal.published_tours pt ON pt.tour_id = rq.tour_id
      JOIN silver_aa_internal.generated_content lgc ON lgc.id = pt.generated_content_id
     WHERE rq.tenant_id = $1::uuid
       AND rq.generated_content_id IS NOT NULL
       AND rq.review_status = 'pending'
       AND ({live_source_sql('rt')})
       AND NOT {policy_review.row_is_policy_sql('rq')}
       AND NOT {HELD_ROW_MATCH.format(col="rq.failure_summary", arr="$2")}
       AND pt.master_status::text = 'active' AND pt.master_status_reason IS NULL
       AND gc.version_num < lgc.version_num
       AND NOT EXISTS (SELECT 1 FROM silver_aa_internal.generated_content d
                        WHERE d.tour_id = rq.tour_id AND d.status::text = 'draft' AND d.origin = 'human'
                          AND d.parent_version_num = gc.version_num)
       AND NOT EXISTS (SELECT 1 FROM acp_shared.audit_log a
                        WHERE a.action = '{REOPENED_ACTION}' AND a.resource_id = rq.id::text)
       AND GREATEST(rq.created_at, pt.published_at, pt.updated_at)
           <= $3::timestamptz - make_interval(days => $4::int)
     ORDER BY rq.created_at
     LIMIT {MAX_PER_RUN}
       FOR UPDATE OF rq SKIP LOCKED
"""


CLOSE_SQL = """
    UPDATE silver_aa_internal.review_queue
       SET review_status = 'dismissed'::review_status_enum, reviewed_at = $3, reviewed_by = $4,
           reviewer_notes = CASE WHEN COALESCE(reviewer_notes, '') = '' THEN $2
                                 ELSE reviewer_notes || E'\\n' || $2 END
     WHERE id = $1::uuid AND review_status = 'pending'
"""


def _age_days(age_from: datetime, now: datetime) -> int:
    return max(0, (now - age_from).days)


async def expire_pass(conn, now: Optional[datetime] = None, days: Optional[int] = None) -> dict:
    """The step: with ``days`` (the setting) above 0, close every eligible row at least that old, one audit row each,
    in one transaction; at 0, a dry run that changes nothing and answers ``would_close`` (every eligible row, any
    age) and their ages in days. Database only."""
    from api.services.content_publish_gate import HELD_SUMMARIES
    from services.acp_shared.audit_log import write_audit_log

    now = now or datetime.now(timezone.utc)
    days = expire_days() if days is None else days
    out: dict[str, Any] = {"expire_days": days, "rule": RULE_VERSION}
    async with conn.transaction():
        rows = [dict(r) for r in await conn.fetch(eligible_sql(), MASTER_TENANT, list(HELD_SUMMARIES), now, days)]
        if days <= 0:
            out.update(dry_run=True, would_close=len(rows),
                       ages_days=sorted(_age_days(r["age_from"], now) for r in rows))
            return out
        closed = []
        for r in rows:
            status = await conn.execute(CLOSE_SQL, r["id"], note(r["live_since"]), now, ACTOR)
            if not str(status).endswith(" 1"):
                continue
            closed.append(r["id"])
            await write_audit_log(conn, tenant_id=MASTER_TENANT, actor=ACTOR, action=EXPIRED_ACTION,
                                  resource_type="review_queue", resource_id=r["id"],
                                  details={"rule": RULE_VERSION, "threshold_days": days, "tour_id": r["tour_id"],
                                           "row_version_num": r["row_version"],
                                           "master_version_id": r["master_version_id"],
                                           "master_version_num": r["master_version"],
                                           "age_days": _age_days(r["age_from"], now),
                                           "live_since": r["live_since"].isoformat()})
    out.update(dry_run=False, closed=len(closed), review_ids=closed)
    if closed:
        logger.info("review_expire_closed", count=len(closed), threshold_days=days)
    return out


REOPEN_ROW_SQL = """
    SELECT rq.id::text AS id, rq.tour_id::text AS tour_id, rq.review_status::text AS review_status,
           rq.reviewed_by, gc.version_num AS row_version,
           (pt.master_status::text = 'active' AND pt.master_status_reason IS NULL) AS tour_active,
           EXISTS (SELECT 1 FROM silver_aa_internal.review_queue o
                     JOIN silver_aa_internal.generated_content ogc ON ogc.id = o.generated_content_id
                    WHERE o.tour_id = rq.tour_id AND o.id <> rq.id AND o.review_status = 'pending'
                      AND o.tenant_id = rq.tenant_id AND ogc.version_num > gc.version_num) AS newer_pending
      FROM silver_aa_internal.review_queue rq
      JOIN silver_aa_internal.generated_content gc ON gc.id = rq.generated_content_id
      LEFT JOIN gold_aa_internal.published_tours pt ON pt.tour_id = rq.tour_id
     WHERE rq.id = $1::uuid AND rq.tenant_id = $2::uuid
       FOR UPDATE OF rq
"""

REOPEN_SQL = """
    UPDATE silver_aa_internal.review_queue
       SET review_status = 'pending'::review_status_enum, reviewed_at = NULL, reviewed_by = NULL,
           reviewer_notes = CASE WHEN COALESCE(reviewer_notes, '') = '' THEN $2
                                 ELSE reviewer_notes || E'\\n' || $2 END
     WHERE id = $1::uuid AND review_status = 'dismissed' AND reviewed_by = $3
"""


class ReopenRefused(Exception):
    """Reopen cannot run: ``code`` is ``not_found`` or one of the :data:`REOPEN_MESSAGES` keys."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


async def reopen(conn, review_id: str, *, actor: str) -> dict:
    """Put a row this step closed back to pending (one ``review.reopened`` audit row, same transaction). Refuses
    (:class:`ReopenRefused`) a row it did not close, a tour no longer active, or a tour with a newer pending row."""
    from services.acp_shared.audit_log import write_audit_log

    async with conn.transaction():
        row = await conn.fetchrow(REOPEN_ROW_SQL, review_id, MASTER_TENANT)
        if row is None:
            raise ReopenRefused("not_found")
        if row["review_status"] != "dismissed" or row["reviewed_by"] != ACTOR:
            raise ReopenRefused(NOT_CLOSED_HERE)
        if not row["tour_active"]:
            raise ReopenRefused(TOUR_NOT_ACTIVE)
        if row["newer_pending"]:
            raise ReopenRefused(NEWER_PENDING)
        await conn.execute(REOPEN_SQL, review_id, REOPEN_NOTE, ACTOR)
        await write_audit_log(conn, tenant_id=MASTER_TENANT, actor=actor[:64], action=REOPENED_ACTION,
                              resource_type="review_queue", resource_id=review_id,
                              details={"rule": RULE_VERSION, "tour_id": row["tour_id"],
                                       "row_version_num": row["row_version"]})
    return {"status": "pending", "review_id": review_id}


def closed_where(value: Optional[str], params: list, now: Optional[datetime] = None) -> Optional[str]:
    """The Review Queue list filter ``closed`` (GET /admin/review-queue?closed=): ``auto`` = the rows this step
    closed, ``yesterday`` = those closed during yesterday (ICT; Today's count line). None for ``all`` / no filter.
    Appends its parameters to ``params``."""
    if value not in ("auto", "yesterday"):
        return None
    params.append(ACTOR)
    sql = f"rq.reviewed_by = ${len(params)}"
    if value == "yesterday":
        ict = timezone(timedelta(hours=7))
        today = (now or datetime.now(timezone.utc)).astimezone(ict).replace(hour=0, minute=0, second=0,
                                                                            microsecond=0)
        params.extend([today - timedelta(days=1), today])
        sql += f" AND rq.reviewed_at >= ${len(params) - 1} AND rq.reviewed_at < ${len(params)}"
    return sql


__all__ = ["ACTOR", "CLOSE_SQL", "EXPIRED_ACTION", "MAX_PER_RUN", "REOPENED_ACTION", "REOPEN_MESSAGES",
           "RULE_VERSION", "ReopenRefused", "closed_where", "eligible_sql", "expire_days", "expire_pass", "note",
           "reopen"]
