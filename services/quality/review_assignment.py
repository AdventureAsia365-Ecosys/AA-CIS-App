"""AA-1368 (S308; business owner answer 02/12/2026, question 12) — the Review Queue's reviewer and due date.

A pending Review Queue row (``silver_aa_internal.review_queue``, CIS 533 columns ``assigned_to`` / ``assigned_by`` /
``assigned_at`` / ``due_at``) gets one reviewer and a deadline. The reviewer decides "sell" (the existing approve) or
"fix" (the existing reject, with a note for the writer); each decision writes one ``review.decided`` audit row.

Settings (Platform › Settings, CIS 533; the keys live in :mod:`services.quality.review_settings`):

- ``cis.content.review.due_days``: a new assignment is due at the end (23:59:59 ICT) of the day this many days ahead;
- ``cis.content.review.default_reviewer``: ``business_owner`` (default) or ``platform_owner``; the other one is the
  fallback when the chosen person is missing, inactive or lacks ``review.act``;
- ``cis.content.review.auto_assign``: the daily pass assigns the unassigned pending rows to the default reviewer;
- ``cis.content.review.reminders_enabled``: the daily pass writes one bell row per reviewer with open rows, shown
  only to that reviewer (:func:`bell_audience_sql`);
- ``cis.content.review.reminder_hour_ict``: the ICT hour from which the daily pass is queued.

A read that fails falls back to the compiled default, and a key that is not compiled (a checkout without CIS 533) to
:data:`SEED`, so the sampler, the job and the routes never stop on a settings read.

Due states (root ADR 0025 decision 2, rule 4): ``late`` = past ``due_at``; ``today`` = not late and due by 23:59 ICT
today; ``upcoming`` otherwise; None = unassigned. The functions without ``conn`` are pure.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Iterable, Optional

import structlog

from services.quality.review_settings import (  # noqa: F401 — the keys and seed, re-exported for the callers
    ALL, AUTO_ASSIGN, DEFAULT_REVIEWER, DUE_DAYS, REMINDER_HOUR_ICT, REMINDERS_ENABLED, REVIEWER_CHOICES, SEED,
)
from shared import settings

logger = structlog.get_logger()

ICT = timezone(timedelta(hours=7))
REVIEW_ACT = "review.act"
AUTO_ACTOR = "system:auto_assign"
REMINDER_EVENT = "review.assignment.reminder"
ASSIGNED_ACTION = "review.assigned"
UNASSIGNED_ACTION = "review.unassigned"   # AA-1404: the daily pass takes its own assignment off a policy review
POLICY_RELEASE_REASON = "policy_hold"
DECIDED_ACTION = "review.decided"
DECISIONS = ("sell", "fix")
MAX_BULK = 500  # technical-constant: rows per assign call (one UPDATE batch); the rest is reported as remaining
MAX_DUE_AHEAD_DAYS = 365  # technical-constant: refuses a typo due date (2099); the due policy is the due_days setting
# The AA master tenant: the Review Queue's one tenant (api/routers/admin_pipeline/review.py _REVIEW_TENANT_ID).
MASTER_TENANT = "00000000-0000-0000-0000-000000000001"

_warned: set[str] = set()


# ── settings ───────────────────────────────────────────────────────────────────────────────────────────────────────

def _definition(key: str) -> tuple[Any, Any, Any]:
    try:
        d = settings.definition(key)
        return d.default_value, d.min_value, d.max_value
    except Exception:  # noqa: BLE001 — not compiled (a checkout without CIS 533)
        return SEED[key]


def _read(key: str) -> Any:
    try:
        return settings.get(key)
    except Exception as e:  # noqa: BLE001 — a settings read never stops a route, the sampler or the job
        if key not in _warned:
            _warned.add(key)
            logger.warning("review_assignment_setting_unreadable", key=key, error=f"{type(e).__name__}: {e}"[:200])
        return _definition(key)[0]


def _bounded_int(key: str) -> int:
    _default, lo, hi = _definition(key)
    v = int(_read(key))
    if lo is not None:
        v = max(int(lo), v)
    if hi is not None:
        v = min(int(hi), v)
    return v


def due_days() -> int:
    return _bounded_int(DUE_DAYS)


def default_reviewer_choice() -> str:
    v = _read(DEFAULT_REVIEWER)
    return v if v in REVIEWER_CHOICES else SEED[DEFAULT_REVIEWER][0]


def auto_assign() -> bool:
    return bool(_read(AUTO_ASSIGN))


def reminders_enabled() -> bool:
    return bool(_read(REMINDERS_ENABLED))


def reminder_hour_ict() -> int:
    return _bounded_int(REMINDER_HOUR_ICT)


# ── due dates (pure) ───────────────────────────────────────────────────────────────────────────────────────────────

def utc_now() -> datetime:
    """Now (aware, UTC). The admin_pipeline routers call this so their package namespace keeps one ``datetime``."""
    return datetime.now(timezone.utc)


def end_of_day(d: date) -> datetime:
    """23:59:59 ICT of ``d``, as an aware datetime."""
    return datetime.combine(d, time(23, 59, 59), tzinfo=ICT)


def ict_day(now: datetime) -> date:
    return now.astimezone(ICT).date()


def default_due_at(now: datetime, days: Optional[int] = None) -> datetime:
    """The due date of an assignment made at ``now``: the end of the ICT day ``days`` (the setting) ahead."""
    return end_of_day(ict_day(now) + timedelta(days=due_days() if days is None else days))


def latest_due_day(now: datetime) -> date:
    """The latest due day a person may pick (ICT): :data:`MAX_DUE_AHEAD_DAYS` after today."""
    return ict_day(now) + timedelta(days=MAX_DUE_AHEAD_DAYS)


def due_state(due_at: Optional[datetime], now: datetime) -> Optional[str]:
    """``late`` / ``today`` / ``upcoming``; None for an unassigned row."""
    if due_at is None:
        return None
    if due_at < now:
        return "late"
    return "today" if due_at <= end_of_day(ict_day(now)) else "upcoming"


# ── reviewers ──────────────────────────────────────────────────────────────────────────────────────────────────────

REVIEWERS_SQL = """
    SELECT u.id::text AS id, u.username, u.email, u.display_name, u.role::text AS role, u.custom_role,
           u.is_owner, u.is_business_owner, u.created_at, COALESCE(r.archived, false) AS custom_archived,
           COALESCE((SELECT array_agg(c.capability) FROM shared.staff_role_capability c
                      WHERE c.role_code = u.custom_role), ARRAY[]::text[]) AS custom_caps
      FROM shared.admin_users u
      LEFT JOIN shared.staff_role r ON r.code = u.custom_role
     WHERE u.is_active
"""


def display_name(row: dict) -> str:
    """The name the page shows: the display name, else the part of the username before any ``@``."""
    name = (row.get("display_name") or "").strip()
    return name or str(row.get("username") or "").split("@", 1)[0] or "staff"


def can_review(row: dict) -> bool:
    """An active staff row may be assigned: its role (built-in, or its custom role while not archived) holds
    review.act, and it is not a Dev E2E mailbox nor the break-glass account (S309 UAT F7: an emergency sign-in, never
    a person's daily reviewer; api/services/staff_directory.is_breakglass)."""
    from api.core.e2e_staff import is_e2e_mailbox_address
    from api.core.staff_authz import ROLE_PERMS
    from api.services.staff_directory import is_breakglass

    if is_e2e_mailbox_address(row.get("email")) or is_breakglass(row.get("username"), row.get("email")):
        return False
    if row.get("custom_role"):
        return not row.get("custom_archived") and REVIEW_ACT in (row.get("custom_caps") or ())
    return REVIEW_ACT in ROLE_PERMS.get(row.get("role") or "", frozenset())


def _pick(rows: list[dict], choice: str) -> Optional[dict]:
    if choice == "business_owner":
        return next((r for r in rows if r.get("is_business_owner")), None)
    owners = sorted((r for r in rows if r.get("is_owner")), key=lambda r: (r.get("created_at") is None,
                                                                            r.get("created_at") or 0))
    return owners[0] if owners else None


def default_reviewer(rows: list[dict], choice: Optional[str] = None) -> Optional[dict]:
    """The default reviewer among ``rows`` (reviewers only): the setting's choice, else the other one, else None."""
    choice = choice or default_reviewer_choice()
    other = next(c for c in REVIEWER_CHOICES if c != choice)
    return _pick(rows, choice) or _pick(rows, other)


async def reviewers(conn) -> list[dict]:
    """Every active staff member who may review, the default reviewer first, then by name. Each: id, name, role,
    is_business_owner, is_owner, is_default."""
    rows = [dict(r) for r in await conn.fetch(REVIEWERS_SQL)]
    ok = [r for r in rows if can_review(r)]
    default = default_reviewer(ok)
    out = [{"id": r["id"], "name": display_name(r), "role": r.get("custom_role") or r.get("role"),
            "is_business_owner": bool(r.get("is_business_owner")), "is_owner": bool(r.get("is_owner")),
            "is_default": bool(default and r["id"] == default["id"])} for r in ok]
    out.sort(key=lambda r: (not r["is_default"], r["name"].lower()))
    return out


# ── writes ─────────────────────────────────────────────────────────────────────────────────────────────────────────

ASSIGN_SQL = """
    UPDATE silver_aa_internal.review_queue
       SET assigned_to = $2::uuid, assigned_by = $3, assigned_at = now(), due_at = $4
     WHERE id = ANY($1::uuid[]) AND review_status = 'pending' AND tenant_id = $5::uuid
    RETURNING id::text AS id
"""


async def assign(conn, review_ids: list[str], *, assignee_id: str, due_at: datetime, actor: str,
                 details: Optional[dict] = None) -> list[str]:
    """Assign the pending rows of ``review_ids`` to ``assignee_id`` (already checked by the caller), due ``due_at``.
    Closed rows are skipped. One ``review.assigned`` audit row per call (ids capped at :data:`MAX_BULK`), in the same
    transaction. Returns the ids changed."""
    from services.acp_shared.audit_log import write_audit_log

    async with conn.transaction():
        rows = await conn.fetch(ASSIGN_SQL, list(review_ids)[:MAX_BULK], assignee_id, actor[:100], due_at,
                                MASTER_TENANT)
        changed = [r["id"] for r in rows]
        if changed:
            await write_audit_log(conn, tenant_id=MASTER_TENANT, actor=actor[:100], action=ASSIGNED_ACTION,
                                  resource_type="review_queue", resource_id=changed[0] if len(changed) == 1 else "bulk",
                                  details={"review_ids": changed, "assignee_id": assignee_id,
                                           "due_at": due_at.isoformat(), "count": len(changed), **(details or {})})
    return changed


DECISION_ROW_SQL = """
    SELECT assigned_to::text AS assigned_to, due_at, review_status::text AS review_status
      FROM silver_aa_internal.review_queue WHERE id = $1::uuid AND tenant_id = $2::uuid
"""


def fix_note(text: Optional[str]) -> Optional[str]:
    """The reviewer's "fix" note as stored: trimmed, None when blank."""
    return (text or "").strip() or None


async def record_decision(pool, review_id: str, decision: str, *, actor: str, has_note: bool = False,
                          now: Optional[datetime] = None) -> None:
    """After an approve / publish (``sell``) or reject (``fix``) committed: one ``review.decided`` audit row
    (decision, reviewer, assignee, due date, late or not, whether the writer got a note; the note itself is written by
    the reject's own claim, api/routers/v1_pipeline.py reject_review). Best-effort: the decision already committed,
    so a failure here is logged, never raised."""
    from services.acp_shared.audit_log import write_audit_log

    now = now or datetime.now(timezone.utc)
    try:
        async with pool.acquire() as conn:
            row = await conn.fetchrow(DECISION_ROW_SQL, review_id, MASTER_TENANT)
            if row is None:
                return
            due = row["due_at"]
            await write_audit_log(conn, tenant_id=MASTER_TENANT, actor=actor[:100], action=DECIDED_ACTION,
                                  resource_type="review_queue", resource_id=review_id,
                                  details={"decision": decision, "status": row["review_status"],
                                           "assignee_id": row["assigned_to"],
                                           "by_assignee": bool(row["assigned_to"])
                                           and actor == f"admin:{row['assigned_to']}",
                                           "due_at": due.isoformat() if due else None,
                                           "late": bool(due and due < now), "has_note": has_note})
    except Exception as e:  # noqa: BLE001 — best-effort by contract
        logger.warning("review_decision_audit_failed", review_id=review_id, decision=decision, error=repr(e)[:200])


async def record_jwt_decision(pool, review_id: str, decision: str, tenant: Optional[dict], *,
                              has_note: bool = False) -> None:
    """The decision audit of the ``/v1/pipeline/review-queue/{id}/approve|reject`` routes (JWT path). Their admin
    aliases call them with ``tenant=None`` and write the row themselves (with the staff id), so None writes nothing."""
    if tenant is None:
        return
    await record_decision(pool, review_id, decision, actor=f"jwt:{tenant.get('sub') or '-'}", has_note=has_note)


def bell_audience_sql(staff_id: Optional[str]) -> str:
    """SQL predicate on ``shared.notifications``: a review reminder shows only to its reviewer (``entity_id`` = the
    caller's staff id); every other row is left to the role scope. The id goes into the SQL only as a parsed UUID."""
    import uuid

    try:
        sid = str(uuid.UUID(str(staff_id))) if staff_id else None
    except ValueError:
        sid = None
    mine = f" OR entity_id = '{sid}'" if sid else ""
    return f"(event_type <> '{REMINDER_EVENT}'{mine})"


# ── the daily pass ─────────────────────────────────────────────────────────────────────────────────────────────────

def _pending_where() -> tuple[str, list]:
    """The Review Queue page's pending WHERE without the policy reviews (the page's ``policy=none`` view), $1 = the
    master tenant.

    AA-1404 (S311): an elephant-riding policy review (``policy_review.row_is_policy_sql``) is the business owner's own
    decision and is never reminded (business owner 08/10/2026, standing rule), so the daily pass neither auto-assigns
    it nor counts it in the reminder digest. A person may still assign one by hand (from the policy view or by id)."""
    from api.routers.admin_pipeline.review import NO_POLICY_FILTER, _review_queue_where

    where, params, _fw, _fp = _review_queue_where(MASTER_TENANT, status="pending", policy=NO_POLICY_FILTER)
    return " AND ".join(where), params


def _release_policy_sql() -> str:
    from services.quality import policy_review

    return f"""
    UPDATE silver_aa_internal.review_queue rq
       SET assigned_to = NULL, assigned_by = NULL, assigned_at = NULL, due_at = NULL
     WHERE rq.id IN (SELECT q.id FROM silver_aa_internal.review_queue q
                      WHERE q.tenant_id = $1::uuid AND q.review_status = 'pending' AND q.assigned_to IS NOT NULL
                        AND q.assigned_by = $2 AND {policy_review.row_is_policy_sql("q")}
                      ORDER BY q.created_at LIMIT {MAX_BULK})
       AND rq.review_status = 'pending' AND rq.assigned_by = $2
    RETURNING rq.id::text AS id
"""


async def release_policy_rows(conn) -> list[str]:
    """AA-1404: take the daily pass's own assignment off the pending policy reviews (reviewer and due date back to
    NULL; the CIS 533 CHECK allows both NULL). Only rows the pass assigned (``assigned_by`` = :data:`AUTO_ACTOR`):
    an assignment a person made stays. One ``review.unassigned`` audit row per call (reason ``policy_hold``, the ids,
    the count), in the same transaction. Undo: assign the row again by hand (review.act). At most :data:`MAX_BULK`
    rows per call; the next pass takes the rest. Returns the ids changed."""
    from services.acp_shared.audit_log import write_audit_log

    async with conn.transaction():
        changed = [r["id"] for r in await conn.fetch(_release_policy_sql(), MASTER_TENANT, AUTO_ACTOR)]
        if changed:
            await write_audit_log(conn, tenant_id=MASTER_TENANT, actor=AUTO_ACTOR, action=UNASSIGNED_ACTION,
                                  resource_type="review_queue", resource_id=changed[0] if len(changed) == 1 else "bulk",
                                  details={"reason": POLICY_RELEASE_REASON, "review_ids": changed,
                                           "count": len(changed)})
    return changed


async def auto_assign_pending(conn, reviewer_rows: list[dict], now: datetime) -> dict:
    """Assign every pending row with no reviewer, or whose reviewer can no longer review, to the default reviewer."""
    default = default_reviewer(reviewer_rows)
    if default is None:
        logger.warning("review_auto_assign_no_reviewer")
        return {"assigned": 0, "reviewer": None}
    where, params = _pending_where()
    params.append([r["id"] for r in reviewer_rows])
    ids = [r["id"] for r in await conn.fetch(f"""
        SELECT rq.id::text AS id FROM silver_aa_internal.review_queue rq
          JOIN silver_aa_internal.raw_tours rt ON rt.tour_id = rq.tour_id
         WHERE {where} AND (rq.assigned_to IS NULL OR NOT (rq.assigned_to::text = ANY(${len(params)}::text[])))
         ORDER BY rq.created_at LIMIT {MAX_BULK}
    """, *params)]
    if not ids:
        return {"assigned": 0, "reviewer": default["id"]}
    changed = await assign(conn, ids, assignee_id=default["id"], due_at=default_due_at(now), actor=AUTO_ACTOR,
                           details={"auto": True})
    return {"assigned": len(changed), "reviewer": default["id"]}


async def reminder_digest(conn, now: datetime) -> list[dict]:
    """Per reviewer with pending rows: open, late, due today and the next due date (the page's pending rows)."""
    where, params = _pending_where()
    params.append(now)
    params.append(end_of_day(ict_day(now)))
    n, eod = len(params) - 1, len(params)
    rows = await conn.fetch(f"""
        SELECT rq.assigned_to::text AS reviewer, count(*) AS open,
               count(*) FILTER (WHERE rq.due_at < ${n}) AS late,
               count(*) FILTER (WHERE rq.due_at >= ${n} AND rq.due_at <= ${eod}) AS due_today,
               min(rq.due_at) AS next_due
          FROM silver_aa_internal.review_queue rq
          JOIN silver_aa_internal.raw_tours rt ON rt.tour_id = rq.tour_id
         WHERE {where} AND rq.assigned_to IS NOT NULL
         GROUP BY rq.assigned_to
    """, *params)
    return [dict(r) for r in rows]


def reminder_message(name: str, open_: int, late: int, due_today: int) -> str:
    """The bell sentence (pure): who, how many, how many late / due today. No tour name, no id."""
    tours = f"{open_} held tour{'s' if open_ != 1 else ''}"
    parts = [p for p in (f"{late} late" if late else "", f"{due_today} due today" if due_today else "") if p]
    return f"{tours} wait for {name}'s review" + (f" ({', '.join(parts)})" if parts else "") + "."


# target_roles {content}: the content bell scope lets it through for content / content_lead, the staff scope for admin;
# bell_audience_sql then keeps it to the one reviewer (entity_id). Not 'admin': the overview's admin alerts skip it.
REMINDER_INSERT_SQL = """
    INSERT INTO shared.notifications (tenant_id, actor_type, event_type, entity_type, entity_id, payload, target_roles)
    SELECT $1::uuid, 'system', $2::text, 'staff', $3::text, $4::jsonb, ARRAY['content']
     WHERE NOT EXISTS (SELECT 1 FROM shared.notifications
                        WHERE event_type = $2::text AND entity_id = $3::text AND payload ->> 'day' = $5::text)
"""


async def send_reminders(conn, digest: Iterable[dict], names: dict[str, str], now: datetime) -> int:
    """One bell row per reviewer and ICT day (a retry of the same day writes nothing twice). Returns rows written."""
    import json

    day = ict_day(now).isoformat()
    sent = 0
    for d in digest:
        name = names.get(d["reviewer"]) or "a former staff member"
        payload = {"title": "Tours to review", "day": day, "assignee_id": d["reviewer"], "open": int(d["open"]),
                   "late": int(d["late"]), "due_today": int(d["due_today"]),
                   "next_due": d["next_due"].isoformat() if d.get("next_due") else None,
                   "message": reminder_message(name, int(d["open"]), int(d["late"]), int(d["due_today"])),
                   "link": "/admin/review?assignee=me"}
        status = await conn.execute(REMINDER_INSERT_SQL, MASTER_TENANT, REMINDER_EVENT, d["reviewer"],
                                    json.dumps(payload), day)
        sent += int(status.split()[-1]) if status else 0
    return sent


async def daily_pass(pool, now: Optional[datetime] = None) -> dict:
    """The job's work: close the outdated older versions (AA-1409, ``cis.content.review.expire_live_days``; 0 = a dry
    run that counts), release the policy reviews the pass assigned before (AA-1404, always), auto-assign (setting
    on), then the reminders (setting on). The close runs first, so a row about to close is never assigned or
    reminded. Database only."""
    from services.quality import review_expire

    now = now or datetime.now(timezone.utc)
    out: dict = {"day": ict_day(now).isoformat(), "auto_assign": auto_assign(), "reminders": reminders_enabled()}
    async with pool.acquire() as conn:
        out["expire"] = await review_expire.expire_pass(conn, now)
        out["policy_released"] = len(await release_policy_rows(conn))
        all_rows = [dict(r) for r in await conn.fetch(REVIEWERS_SQL)]
        ok = [r for r in all_rows if can_review(r)]
        if out["auto_assign"]:
            out.update(await auto_assign_pending(conn, ok, now))
        if out["reminders"]:
            digest = await reminder_digest(conn, now)
            names = {r["id"]: display_name(r) for r in all_rows}
            out["reviewers_with_rows"] = len(digest)
            out["reminders_sent"] = await send_reminders(conn, digest, names, now)
    return out


__all__ = ["ALL", "AUTO_ASSIGN", "DEFAULT_REVIEWER", "DUE_DAYS", "REMINDERS_ENABLED", "REMINDER_HOUR_ICT", "SEED",
           "assign", "auto_assign", "bell_audience_sql", "can_review", "daily_pass", "default_due_at",
           "default_reviewer", "due_days", "due_state", "fix_note", "latest_due_day", "record_decision",
           "record_jwt_decision", "release_policy_rows", "reminder_hour_ict", "reminder_message", "reminders_enabled",
           "reviewers"]
