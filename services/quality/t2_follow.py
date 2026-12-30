"""AA-1442 — the agencies' copies of a tour (tenant-voice T2 versions) follow the published version when its facts
change.

When a tour's Master is published (``process_export`` queues the ``source_fanout`` job, source ``master``), the job
first marks every agency copy written before the change (``source_fanout.fan_out``, $0). Then this module decides, per
copy, what happens to it, and queues the paid rewrite where it should (``follow``; the ``source_fanout`` job calls it,
so no new job kind and nothing else to deploy):

==============  ======================================================================================================
decision        when (first match wins)
==============  ======================================================================================================
inactive        the agency is not in service (``tenant_account.reader.IN_SERVICE``: trial, active, past_due; plus
                ``is_active`` and not cancelled): suspended, offboarding, closed get nothing, no notice
locked          the agency's newest version is its own hand edit (``edit_source 'tenant_edit'``), approved or still
                ``pending`` its approval: its words are never overwritten; the agency gets one bell notice and the
                wave report shows the copy as ``locked``
in_flight       the agency's newest version is another ``pending`` one (a model rewrite): it is already running and
                reads the new Master
unchanged       the copy's stored FactSheet text (CIS 386) equals the tour FactSheet built from the raw tour now, by the
                builder version the copy's sheet was made with (AA-1492: a new builder is no new fact): the facts it
                read did not change (a wording-only edit never triggers a paid rewrite)
over_cap        the month's cap is used: the copy stays marked "source changed" and the agency gets one notice
queued          a new ``pending`` version (``edit_source 're_rewrite'``) and its ``t2_rewrite`` job (payload
                ``trigger: fact_change``); the agency's monthly rewrite quota is not charged (AA's change, not theirs)
==============  ======================================================================================================

A copy with no stored FactSheet (written before CIS 386) cannot prove that it read the new facts, so it counts as
changed: the same rule as ``source_fanout.recheck``.

The cap (Platform > Settings, area content; both read at call time, never a literal):

- ``cis.content.t2_rerun_monthly_cap_usd``: the billed model cost of the follow rewrites in a UTC calendar month. Spent
  = ``shared.llm_call_log`` rows of this month whose ``job_id`` is a ``t2_rewrite`` job with ``trigger fact_change``.
  Committed = spent + the jobs still queued or running x the measured cost of one rewrite (the mean of the succeeded
  ``t2_rewrite`` jobs since the start of the previous month). A copy is queued only while committed + one more rewrite
  stays within the cap. With no measured cost yet, a copy is queued while spent + reserve is below the cap (spent so
  far, the S1 daily-cap rule): the overshoot is then at most one fan-out's copies.
- ``cis.content.t2_rerun_alert_pct``: once committed reaches this share of the cap, one admin bell and one operator
  e-mail per UTC month; the cap itself (a copy left ``over_cap``) raises its own bell and e-mail once a month.

Every model call of a follow rewrite is the normal T2 path (``LLMClient.generate``, stages ``t2_generate`` /
``t2_judge`` / ...), so it is in ``shared.llm_call_log`` with its stage, role and ``job_id``; nothing here calls a
model.

The result (stored in the ``source_fanout`` job result under ``t2_follow``) lists every decided copy by id
(``decided``): the tour sync check ``agency_copy_not_followed`` reads it to prove no copy of a followed tour was left
out, and the wave report reads it for its ``agency_copies`` layer (``locked`` rows included).
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional

import structlog

from services.quality.source_fanout import SAME_TOUR_JOIN
from services.tenant_account.reader import IN_SERVICE

logger = structlog.get_logger()

CAP_KEY = "cis.content.t2_rerun_monthly_cap_usd"
ALERT_KEY = "cis.content.t2_rerun_alert_pct"
TRIGGER = "fact_change"                 # the t2_rewrite payload's ``trigger`` of a follow rewrite
T2_KIND = "t2_rewrite"
EDIT_SOURCE = "re_rewrite"              # tenant_tour_versions.edit_source of a follow rewrite (CHECK allows it)
HAND_EDIT = "tenant_edit"
ACTOR = "system:t2_follow"
RESULT_KEY = "t2_follow"                # the key in the source_fanout job result

INACTIVE, IN_FLIGHT, LOCKED, UNCHANGED, OVER_CAP, QUEUED = (
    "inactive", "in_flight", "locked", "unchanged", "over_cap", "queued")
DECISIONS = (INACTIVE, IN_FLIGHT, LOCKED, UNCHANGED, OVER_CAP, QUEUED)

# The tenant notices (services/notifications.EventType; the agency's bell, GET /v1/notifications).
NOTICE_LOCKED = "tour.copy_kept"
NOTICE_OVER_CAP = "tour.copy_refresh_waits"
# The admin bell (the spend budget bell row of shared/cost_guard, entity per month and threshold).
ALERT_EVENT = "spend_budget_alert"

# The newest usable copy each agency has of the tour, from any version of its key (AA-1493: ``older_version`` = written
# from a version that Replace took off sale), written before $2, with what the decision needs. Rejected / failed ones
# are skipped before the pick: the agency's page still shows the copy before them. Table and column names: root
# docs/architecture/db-schema-reference.md.
COPIES_SQL = f"""
    SELECT * FROM (
        SELECT DISTINCT ON (v.tenant_id)
               v.id::text AS version_id, v.tenant_id::text AS tenant_id, v.published_tour_id::text AS published_tour_id,
               copied.tour_id <> changed.tour_id AS older_version,
               v.version_number, v.status, v.edit_source, v.rewrite_language, v.seo_mode, v.created_at,
               fs.render_text AS fs_render, fs.builder_version AS fs_builder,
               (tn.is_active IS TRUE AND tn.cancelled_at IS NULL
                AND tn.account_status = ANY($3::text[])) AS tenant_active
          FROM gold_aa_internal.tenant_tour_versions v
          JOIN gold_aa_internal.published_tours pt ON pt.id = v.published_tour_id
          {SAME_TOUR_JOIN}
          JOIN shared.tenants tn ON tn.tenant_id = v.tenant_id
          LEFT JOIN acp_shared.fact_sheet fs ON fs.fs_id = v.fs_id
         WHERE v.status NOT IN ('rejected', 'failed')
         ORDER BY v.tenant_id, v.created_at DESC, v.version_number DESC
    ) c
     WHERE c.created_at <= $2::timestamptz
     ORDER BY c.created_at, c.version_id"""

# The served Master row of the tour (the placeholder text of a new pending version, like trigger_rewrite).
SERVED_SQL = """
    SELECT pt.id::text AS published_tour_id, pt.aa_name, pt.aa_summary
      FROM gold_aa_internal.published_tours pt
      JOIN silver_aa_internal.raw_tours rt ON rt.tour_id = pt.tour_id
     WHERE pt.tour_id = $1::uuid AND pt.master_status = 'active' AND pt.deleted_at IS NULL
       AND rt.source_status = 'active' AND rt.deleted_at IS NULL
     LIMIT 1"""

# The month's follow spend, the follow jobs still open and the measured cost of one rewrite.
# $1 kind, $2 trigger, $3 this month's start (UTC), $4 the previous month's start.
BUDGET_SQL = """
    WITH f AS (
        SELECT j.id, j.status FROM shared.job j
         WHERE j.kind = $1 AND j.payload ->> 'trigger' = $2 AND j.created_at >= $4
    ), measured AS (
        SELECT sum(l.cost_usd) AS usd
          FROM shared.llm_call_log l JOIN shared.job j ON j.id = l.job_id
         WHERE j.kind = $1 AND j.status = 'succeeded' AND j.created_at >= $4
         GROUP BY l.job_id
    )
    SELECT (SELECT coalesce(sum(l.cost_usd), 0) FROM shared.llm_call_log l
             WHERE l.job_id IN (SELECT id FROM f) AND l.created_at >= $3)::float AS spent,
           (SELECT count(*) FROM f WHERE f.status IN ('queued', 'running'))::int AS open_jobs,
           (SELECT avg(usd) FROM measured WHERE usd > 0)::float AS per_copy"""

LOCK_SQL = "SELECT pg_advisory_xact_lock(hashtext($1))"     # the key of trigger_rewrite: one rewrite per pair
PENDING_SQL = """
    SELECT id FROM gold_aa_internal.tenant_tour_versions
     WHERE tenant_id = $1::uuid AND published_tour_id = $2::uuid AND status = 'pending' LIMIT 1"""
NEXT_VERSION_SQL = """
    SELECT COALESCE(MAX(version_number), 0) + 1 FROM gold_aa_internal.tenant_tour_versions
     WHERE tenant_id = $1::uuid AND published_tour_id = $2::uuid"""
INSERT_VERSION_SQL = f"""
    INSERT INTO gold_aa_internal.tenant_tour_versions
        (tenant_id, published_tour_id, version_number, parent_version_id, rewritten_content, status, edit_source,
         rewrite_language, seo_mode)
    VALUES ($1::uuid, $2::uuid, $3, $4::uuid, $5::jsonb, 'pending', '{EDIT_SOURCE}', $6, $7)
    RETURNING id::text"""
STAMP_JOB_SQL = "UPDATE gold_aa_internal.tenant_tour_versions SET job_id = $2::uuid WHERE id = $1::uuid"

# One tenant notice per (event, copy): a later publish of the same tour does not ring the bell again for that copy.
NOTICE_SQL = """
    INSERT INTO shared.notifications (tenant_id, actor_type, event_type, entity_type, entity_id, payload, target_roles)
    SELECT $1::uuid, 'system', $2::text, 'tour', $3::text, $4::jsonb, ARRAY['tenant']
     WHERE NOT EXISTS (SELECT 1 FROM shared.notifications n WHERE n.tenant_id = $1::uuid AND n.event_type = $2::text
                          AND n.entity_id = $3::text AND n.payload ->> 'version_id' = $5::text)
    RETURNING id"""
# One admin bell per month and threshold (entity ``t2_rerun:<YYYY-MM>:<alert|cap>``).
ALERT_SQL = """
    INSERT INTO shared.notifications (tenant_id, actor_type, event_type, entity_type, entity_id, payload, target_roles)
    SELECT $1::uuid, 'system', $2::text, 'spend_budget', $3::text, $4::jsonb, ARRAY['admin']
     WHERE NOT EXISTS (SELECT 1 FROM shared.notifications n WHERE n.event_type = $2::text AND n.entity_id = $3::text)
    RETURNING id"""
PLATFORM_TENANT_ID = "00000000-0000-0000-0000-000000000001"


# ── pure ────────────────────────────────────────────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Budget:
    cap_usd: float
    alert_pct: float
    spent_usd: float
    open_jobs: int
    per_copy_usd: Optional[float]      # None: no measured rewrite yet

    @property
    def reserve_usd(self) -> float:
        return self.open_jobs * (self.per_copy_usd or 0.0)

    def allows(self, queued: int) -> bool:
        """May one more copy be queued after ``queued`` were queued in this fan-out?"""
        if self.cap_usd <= 0:
            return False
        if self.per_copy_usd is None:          # spent so far: the cost of a rewrite is unknown before it runs
            return self.spent_usd + self.reserve_usd < self.cap_usd
        return self.spent_usd + self.reserve_usd + self.per_copy_usd * (queued + 1) <= self.cap_usd

    def committed_usd(self, queued: int) -> float:
        return self.spent_usd + self.reserve_usd + (self.per_copy_usd or 0.0) * queued

    def used_pct(self, queued: int) -> float:
        return 100.0 * self.committed_usd(queued) / self.cap_usd if self.cap_usd > 0 else 100.0


@dataclass
class Decision:
    version_id: str
    tenant_id: str
    published_tour_id: str
    decision: str
    new_version_id: Optional[str] = None
    job_id: Optional[str] = None
    extra: dict = field(default_factory=dict)


def _row(r) -> dict:
    return dict(r) if not isinstance(r, dict) else r


def classify(copy: dict, current_render: Optional[str]) -> Optional[str]:
    """The decision of one copy before the cap (pure): a terminal decision, or None for a copy whose facts changed
    (a candidate for a rewrite)."""
    if not copy.get("tenant_active"):
        return INACTIVE
    if copy.get("edit_source") == HAND_EDIT:       # before pending: an agency edit waits as ``pending`` for approval
        return LOCKED
    if copy.get("status") == "pending" and not copy.get("older_version"):   # AA-1493: that one reads the old tour
        return IN_FLIGHT
    if copy.get("fs_render") is not None and current_render is not None and copy["fs_render"] == current_render:
        return UNCHANGED
    return None


def plan(copies: list, current: dict, budget: Budget) -> list[Decision]:
    """Every copy's decision (pure; oldest copy first, so a cap that runs out leaves the newest copies waiting).
    ``current``: the FactSheet text of the raw tour now per builder version (``source_fanout.current_tour_renders``)."""
    out: list[Decision] = []
    queued = 0
    for raw in copies:
        c = _row(raw)
        d = classify(c, current.get(c.get("fs_builder")))
        if d is None:
            if budget.allows(queued):
                d = QUEUED
                queued += 1
            else:
                d = OVER_CAP
        out.append(Decision(version_id=str(c["version_id"]), tenant_id=str(c["tenant_id"]),
                            published_tour_id=str(c["published_tour_id"]), decision=d))
    return out


def month_starts(now: datetime) -> tuple[datetime, datetime]:
    """(this month's start, the previous month's start), UTC."""
    now = now.astimezone(timezone.utc)
    this = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    prev = (this.replace(year=this.year - 1, month=12) if this.month == 1 else this.replace(month=this.month - 1))
    return this, prev


def summary(decisions: list[Decision], budget: Budget, *, tour_id: str, now: datetime) -> dict:
    """The ``t2_follow`` result: counts, the ids of each decision and the budget (ids and numbers only, no text)."""
    queued = sum(1 for d in decisions if d.decision == QUEUED)
    by = {k: [] for k in DECISIONS}
    for d in decisions:
        item = {"version_id": d.version_id, "tenant_id": d.tenant_id}
        if d.new_version_id:
            item.update(new_version_id=d.new_version_id, job_id=d.job_id)
        if d.extra:
            item.update(d.extra)
        by[d.decision].append(item)
    return {"tour_id": tour_id, "month": now.astimezone(timezone.utc).strftime("%Y-%m"),
            "copies": len(decisions), "counts": {k: len(v) for k, v in by.items()},
            "decided": [d.version_id for d in decisions], **by,
            "budget": {"cap_usd": budget.cap_usd, "alert_pct": budget.alert_pct,
                       "spent_usd": round(budget.spent_usd, 6), "open_jobs": budget.open_jobs,
                       "per_copy_usd": None if budget.per_copy_usd is None else round(budget.per_copy_usd, 6),
                       "committed_usd": round(budget.committed_usd(queued), 6),
                       "used_pct": round(budget.used_pct(queued), 1)},
            "llm_calls": 0}


# ── reads and writes ────────────────────────────────────────────────────────────────────────────────────────────────

async def read_budget(conn, now: datetime) -> Budget:
    from shared import settings

    this, prev = month_starts(now)
    row = _row(await conn.fetchrow(BUDGET_SQL, T2_KIND, TRIGGER, this, prev))
    return Budget(cap_usd=float(await settings.aget(CAP_KEY)), alert_pct=float(await settings.aget(ALERT_KEY)),
                  spent_usd=float(row.get("spent") or 0.0), open_jobs=int(row.get("open_jobs") or 0),
                  per_copy_usd=None if row.get("per_copy") is None else float(row["per_copy"]))


async def _queue_copy(pool, d: Decision, copy: dict, served: dict, *, tour_id: str, source_job_id: Optional[str]
                      ) -> Optional[Decision]:
    """The new pending version and its t2_rewrite job. Returns the decision filled, or an IN_FLIGHT one when a rewrite
    of the pair started meanwhile (the lock of trigger_rewrite makes the check and the insert one step)."""
    from services.acp_shared.audit_log import TenantAuditAction, write_audit_log
    from shared.jobs.registry import enqueue

    published_id = str(served["published_tour_id"])      # AA-1493: the tour on sale, not the version the copy came from
    async with pool.acquire() as conn, conn.transaction():
        await conn.execute(LOCK_SQL, f"t2_rewrite:{d.tenant_id}:{published_id}")
        if await conn.fetchval(PENDING_SQL, d.tenant_id, published_id):
            d.decision = IN_FLIGHT
            return d
        next_ver = await conn.fetchval(NEXT_VERSION_SQL, d.tenant_id, published_id)
        placeholder = json.dumps({"name": served.get("aa_name"), "summary": served.get("aa_summary"),
                                  "status": "generating"})
        new_id = await conn.fetchval(INSERT_VERSION_SQL, d.tenant_id, published_id, next_ver, d.version_id,
                                     placeholder, copy.get("rewrite_language") or "EN-US",
                                     copy.get("seo_mode") or "auto")
        await write_audit_log(
            conn, tenant_id=d.tenant_id, actor=ACTOR, action=TenantAuditAction.TOUR_REWRITE_TRIGGERED,
            resource_type="tenant_tour_version", resource_id=new_id,
            details={"published_tour_id": published_id, "version_number": next_ver, "trigger": TRIGGER,
                     "replaces_version_id": d.version_id, "tour_name": served.get("aa_name")})
    payload = {"version_id": new_id, "tenant_id": d.tenant_id, "published_tour_id": published_id,
               "rewrite_language": copy.get("rewrite_language") or "EN-US", "trigger": TRIGGER, "tour_id": tour_id,
               "replaces_version_id": d.version_id, **({"source_job_id": source_job_id} if source_job_id else {})}
    job_id, _ = await enqueue(pool, T2_KIND, payload, idempotency_key=f"{T2_KIND}:{new_id}", created_by=ACTOR)
    async with pool.acquire() as conn:
        await conn.execute(STAMP_JOB_SQL, new_id, job_id)
    d.new_version_id, d.job_id = new_id, str(job_id)
    return d


async def _notice(conn, d: Decision, event: str, *, tour_id: str, tour_name: Optional[str], month: str) -> bool:
    payload = {"tour_name": tour_name, "version_id": d.version_id, "published_tour_id": d.published_tour_id,
               "month": month}
    try:
        return await conn.fetchval(NOTICE_SQL, d.tenant_id, event, tour_id, json.dumps(payload), d.version_id) \
            is not None
    except Exception as exc:  # noqa: BLE001 — a notice never fails the follow
        logger.warning("t2_follow_notice_failed", event_type=event, tenant_id=d.tenant_id, error=str(exc)[:200])
        return False


async def _alert(conn, budget: Budget, *, threshold: str, month: str, queued: int, over_cap: int) -> bool:
    """One admin bell + one operator e-mail per month and threshold (``alert``: committed reached alert_pct of the
    cap; ``cap``: a copy was left waiting). Best effort."""
    used = budget.used_pct(queued)
    if threshold == "cap":
        message = (f"Agency copy refresh: the monthly cap of ${budget.cap_usd:.2f} is used ({used:.0f}% committed). "
                   f"{over_cap} agency cop{'ies' if over_cap != 1 else 'y'} of a tour whose facts changed stay marked "
                   "out of date and their agencies were told. Raise cis.content.t2_rerun_monthly_cap_usd to refresh "
                   "more this month.")
    else:
        message = (f"Agency copy refresh: {used:.0f}% of the monthly cap of ${budget.cap_usd:.2f} is committed "
                   f"(alert at {budget.alert_pct:.0f}%, cis.content.t2_rerun_alert_pct).")
    details = {"message": message, "provider": "t2_follow", "scope": "t2_rerun", "month": month,
               "threshold": threshold, "cap_usd": budget.cap_usd, "alert_pct": budget.alert_pct,
               "spent_usd": round(budget.spent_usd, 4), "committed_usd": round(budget.committed_usd(queued), 4),
               "used_pct": round(used, 1), "over_cap": over_cap}
    try:
        written = await conn.fetchval(ALERT_SQL, PLATFORM_TENANT_ID, ALERT_EVENT, f"t2_rerun:{month}:{threshold}",
                                      json.dumps(details))
        if written is None:
            return False
        from shared import t2_rerun_alerts
        await t2_rerun_alerts.enqueue_t2_rerun_cap_email(conn, details=details)
        logger.warning("t2_follow_budget_alert", threshold=threshold, month=month, used_pct=round(used, 1))
        return True
    except Exception as exc:  # noqa: BLE001
        logger.warning("t2_follow_budget_alert_failed", threshold=threshold, error=str(exc)[:200])
        return False


async def follow(pool, tour_id: str, changed_at: datetime, *, source_job_id: Optional[str] = None,
                 now: Optional[datetime] = None) -> dict:
    """Decide every agency copy of the tour written before ``changed_at`` and queue the rewrites the cap allows.
    Returns the ``t2_follow`` summary (ids and numbers only)."""
    from services.quality.source_fanout import RAW_ROW_SQL, current_tour_renders

    now = now or datetime.now(timezone.utc)
    month = now.astimezone(timezone.utc).strftime("%Y-%m")
    async with pool.acquire() as conn:
        served = await conn.fetchrow(SERVED_SQL, str(tour_id))
        copies = [_row(r) for r in await conn.fetch(COPIES_SQL, str(tour_id), changed_at,
                                                         sorted(IN_SERVICE))]
        budget = await read_budget(conn, now)
        current = current_tour_renders(await conn.fetchrow(RAW_ROW_SQL, str(tour_id)),
                                       (c.get("fs_builder") for c in copies)) if copies else {}
    served = _row(served) if served is not None else None
    if served is None:              # not served any more (retired / paused meanwhile): nothing is rewritten
        copies_out = [Decision(str(c["version_id"]), str(c["tenant_id"]), str(c["published_tour_id"]), INACTIVE,
                               extra={"reason": "tour_not_served"}) for c in copies]
        return summary(copies_out, budget, tour_id=str(tour_id), now=now)
    decisions = plan(copies, current, budget)
    by_id = {str(c["version_id"]): c for c in copies}
    for d in decisions:
        if d.decision == QUEUED:
            try:
                await _queue_copy(pool, d, by_id[d.version_id], served, tour_id=str(tour_id),
                                  source_job_id=source_job_id)
            except Exception as exc:  # noqa: BLE001 — one copy's failure never stops the others
                logger.warning("t2_follow_queue_failed", version_id=d.version_id, error=str(exc)[:200])
                d.decision, d.extra = OVER_CAP, {"reason": "queue_failed"}
    queued = sum(1 for d in decisions if d.decision == QUEUED)
    over_cap = sum(1 for d in decisions if d.decision == OVER_CAP)
    async with pool.acquire() as conn:
        for d in decisions:
            if d.decision in (LOCKED, OVER_CAP):
                event = NOTICE_LOCKED if d.decision == LOCKED else NOTICE_OVER_CAP
                d.extra["notified"] = await _notice(conn, d, event, tour_id=str(tour_id),
                                                    tour_name=served.get("aa_name"), month=month)
        if over_cap and budget.cap_usd >= 0:
            await _alert(conn, budget, threshold="cap", month=month, queued=queued, over_cap=over_cap)
        if budget.cap_usd > 0 and budget.used_pct(queued) >= budget.alert_pct:
            await _alert(conn, budget, threshold="alert", month=month, queued=queued, over_cap=over_cap)
    out = summary(decisions, budget, tour_id=str(tour_id), now=now)
    logger.info("t2_follow_done", tour_id=str(tour_id), **out["counts"], used_pct=out["budget"]["used_pct"])
    return out


def follows(source_kind: str, reason: str, dry_run: bool, follow_copies: bool = False) -> bool:
    """Does a fan-out of this change follow the agency copies? A real Master publish always; an admin re-check of the
    Master only when its payload asks for it (``follow_copies``: the repair script scripts/aa1442/follow_copies.py), so
    the $0 re-check route stays $0. Never a dry run, never a raw-tour edit (the copies read the Master)."""
    from services.quality.source_fanout import MASTER

    if dry_run or source_kind != MASTER:
        return False
    return reason == "master_published" or (reason == "manual_recheck" and bool(follow_copies))


__all__ = ["ALERT_KEY", "Budget", "CAP_KEY", "DECISIONS", "Decision", "IN_FLIGHT", "INACTIVE", "LOCKED",
           "NOTICE_LOCKED", "NOTICE_OVER_CAP", "OVER_CAP", "QUEUED", "RESULT_KEY", "TRIGGER", "UNCHANGED",
           "classify", "follow", "follows", "month_starts", "plan", "read_budget", "summary"]
