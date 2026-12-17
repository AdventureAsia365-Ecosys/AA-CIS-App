"""AA-1410 (S311 wave 1): the daily AI limit of S1 runs a custom staff role starts; AA-1429 (S314): and every role
without content.publish.

A person with a CIS custom role (``custom_<name>``: the content writer of the Content + B2B desk preset, and any other
custom role) or with any staff role that does not hold ``content.publish`` (the built-in Content Team role
``content``, AA-1429) may start S1 runs up to a daily limit, in tours and in USD, per person and per UTC day (reset
00:00 UTC, 07:00 in Vietnam). Administrators, content leads and the machine secret are not limited here
(:func:`is_capped`).

- What counts (:data:`USAGE_SQL`): the person's S1 jobs created today (``shared.job.created_by`` = the verified
  ``admin:<id>``, kinds :data:`KINDS`), minus a job cancelled before it started. Tours = one per ``s1_rewrite`` job plus
  the tour list of each ``s1_batch_ingest`` job. USD = ``shared.llm_call_log`` + ``shared.dfs_call_log`` cost of those
  jobs. A deduplicated enqueue writes no row, so it does not count.
- When it is checked: before anything is queued or paid, on the five S1 entry points (api/routers/admin_pipeline/
  runs.py). USD is "spent so far": a run's cost is unknown before it runs, so the overshoot is bounded by the per-run
  cap (cis.spend.run_cap_s1_rewrite_usd, shared/llm_client/run_cap.py) times the tours still allowed.
- Fail closed: a custom role without a verified person (``admin:<id>`` of the Cognito identity) is refused, and an
  unreadable ledger answers 503 ``daily_ai_limit_unavailable``.
- The limits are settings (CIS 538, Platform › Settings, maker_checker, a raise needs a second administrator):
  ``s1_custom_role_settings.MAX_TOURS`` / ``DAILY_USD``.

- One person at a time (:func:`reserve`): the routes that queue work take a per-person transaction advisory lock
  (:data:`LOCK_SQL`), read the usage, decide and insert the job row on that one connection, and the lock is released
  when the job row commits. A second start of the same person waits and then counts the first one, so parallel tabs
  or the S1 page's parallel workers cannot all pass the same "tours left" (check-then-act). Other people are not
  blocked.

:func:`decide` is pure; :func:`check` reads (the limit-left GET); :func:`reserve` decides and holds the person's lock
while the caller queues; :func:`refusal_http` turns a refusal into the route's HTTP error.
"""
from __future__ import annotations

from contextlib import asynccontextmanager
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, AsyncIterator, Optional

import structlog

from services.content_generation import s1_custom_role_settings as keys

logger = structlog.get_logger()

KINDS = ("s1_rewrite", "s1_seo_prefetch", "s1_batch_ingest")
CODE = "daily_ai_limit"
UNAVAILABLE = "daily_ai_limit_unavailable"
NO_PERSON = "daily_ai_limit_no_person"
ASYNC_ONLY = "async_only"
# Per-person lock of the daily limit: held from the usage read until the job row commits (transaction scope, so a
# rollback or a dropped connection releases it). 1410 seeds the 64-bit hash so the key space differs from other locks.
LOCK_SQL = "SELECT pg_advisory_xact_lock(hashtextextended('s1_daily_cap:' || $1::text, 1410))"

USAGE_SQL = """
    WITH jobs AS (
        SELECT j.id, j.kind, j.payload
          FROM shared.job j
         WHERE j.kind = ANY($2::text[]) AND j.created_at >= $3 AND j.created_by = $1
           AND NOT (j.status = 'cancelled' AND j.started_at IS NULL)
    )
    SELECT coalesce((SELECT sum(CASE WHEN jobs.kind = 's1_rewrite' THEN 1
                                     WHEN jobs.kind = 's1_batch_ingest'
                                          AND jsonb_typeof(jobs.payload -> 'tour_ids') = 'array'
                                     THEN jsonb_array_length(jobs.payload -> 'tour_ids')
                                     ELSE 0 END) FROM jobs), 0)::int AS tours_used,
           (coalesce((SELECT sum(l.cost_usd) FROM shared.llm_call_log l WHERE l.job_id IN (SELECT id FROM jobs)), 0)
            + coalesce((SELECT sum(d.cost_usd) FROM shared.dfs_call_log d
                         WHERE d.job_id IN (SELECT id FROM jobs)), 0))::float8 AS usd_used
"""


@dataclass(frozen=True)
class Usage:
    tours_used: int
    usd_used: float


@dataclass(frozen=True)
class CapDecision:
    applies: bool
    allowed: bool
    code: Optional[str] = None
    message: Optional[str] = None
    resets_at: Optional[str] = None
    tours_used: int = 0
    tours_max: int = 0
    tours_left: int = 0
    usd_used: float = 0.0
    usd_max: float = 0.0

    def out(self) -> dict:
        return asdict(self)


NOT_CAPPED = CapDecision(applies=False, allowed=True)


def day_start(now: datetime) -> datetime:
    """00:00 UTC of ``now``'s UTC day."""
    now = now.astimezone(timezone.utc)
    return now.replace(hour=0, minute=0, second=0, microsecond=0)


def resets_at(now: datetime) -> datetime:
    return day_start(now) + timedelta(days=1)


def _reset_text(at: datetime) -> str:
    return f"{at:%H:%M} UTC"


def decide(usage: Usage, n: int, *, max_tours: int, cap_usd: float, now: datetime) -> CapDecision:
    """May a capped person start ``n`` more tours today? Pure. Refused when the tours would pass ``max_tours`` or the
    USD spent today has reached ``cap_usd``."""
    reset = resets_at(now)
    left = max(int(max_tours) - int(usage.tours_used), 0)
    base = dict(applies=True, resets_at=reset.isoformat(), tours_used=int(usage.tours_used), tours_max=int(max_tours),
                tours_left=left, usd_used=round(float(usage.usd_used), 4), usd_max=float(cap_usd))
    usd_reached = float(usage.usd_used) >= float(cap_usd)
    if not usd_reached and usage.tours_used + max(int(n), 0) <= max_tours:
        return CapDecision(allowed=True, **base)
    if usd_reached or left == 0:
        message = f"Today's AI limit is reached. It resets at {_reset_text(reset)}."
    else:
        tours = "tour" if left == 1 else "tours"
        message = (f"Today's AI limit allows {left} more {tours}, and this run asks for {int(n)}. "
                   f"Choose fewer tours, or wait until it resets at {_reset_text(reset)}.")
    return CapDecision(allowed=False, code=CODE, message=message, **base)


def verified_actor(request: Any) -> Optional[str]:
    """``admin:<id>`` of the Cognito identity the staff bearer middleware verified, else None (never a header)."""
    from api.core.staff_authz import request_staff_identity

    identity = request_staff_identity(request)
    admin_id = getattr(identity, "admin_id", None) if identity is not None else None
    return f"admin:{admin_id}" if admin_id else None


def is_capped(request: Any) -> bool:
    """Does the limit apply to this caller (from the verified principal)? Every staff role without content.publish,
    built-in (the Content Team role ``content``) or custom (AA-1429, the "sends for approval" rule of
    ``hold_for_approval_of``), and any CIS custom role (AA-1410, also one granted content.publish); never the machine,
    an administrator or a content lead."""
    from api.routers.admin_pipeline._publish import hold_for_approval_of, request_is_custom

    return hold_for_approval_of(request) or request_is_custom(request)


async def read_usage(conn: Any, actor: str, since: datetime) -> Usage:
    """The person's S1 usage since ``since``; raises on a read error (the caller fails closed)."""
    async with conn.transaction():      # a savepoint when the caller is in a transaction
        row = await conn.fetchrow(USAGE_SQL, actor, list(KINDS), since)
    return Usage(tours_used=int(row["tours_used"] or 0), usd_used=float(row["usd_used"] or 0.0))


async def _limits() -> tuple[int, float]:
    from shared import settings

    return int(await settings.aget(keys.MAX_TOURS)), float(await settings.aget(keys.DAILY_USD))


async def check(pool: Any, request: Any, n: int, *, now: Optional[datetime] = None) -> CapDecision:
    """The limit decision for ``request`` asking to start ``n`` tours. Not capped: :data:`NOT_CAPPED`. A capped caller
    without a verified person, or an unreadable ledger or setting, is refused (fail closed)."""
    if not is_capped(request):
        return NOT_CAPPED
    now = now or datetime.now(timezone.utc)
    actor = verified_actor(request)
    if actor is None:
        return _no_person(now)
    try:
        async with pool.acquire() as conn:
            return await _decide_on(conn, actor, n, now)
    except Exception as exc:  # noqa: BLE001 — fail closed
        return _unavailable(actor, exc, now)


def _no_person(now: datetime) -> CapDecision:
    return CapDecision(applies=True, allowed=False, code=NO_PERSON, resets_at=resets_at(now).isoformat(),
                       message="Your sign-in could not be tied to a person, so today's AI limit cannot be checked. "
                               "Sign out and sign in again.")


def _unavailable(actor: str, exc: BaseException, now: datetime) -> CapDecision:
    logger.warning("s1_daily_cap_read_failed", actor=actor, error=repr(exc)[:200])
    return CapDecision(applies=True, allowed=False, code=UNAVAILABLE, resets_at=resets_at(now).isoformat(),
                       message="Today's AI limit could not be checked. Try again in a minute.")


async def _decide_on(conn: Any, actor: str, n: int, now: datetime) -> CapDecision:
    """Read the limits and the person's usage on ``conn`` and decide; raises on a read error."""
    max_tours, cap_usd = await _limits()
    usage = await read_usage(conn, actor, day_start(now))
    decision = decide(usage, n, max_tours=max_tours, cap_usd=cap_usd, now=now)
    if not decision.allowed:
        logger.info("s1_daily_cap_refused", actor=actor, asked=n, tours_used=usage.tours_used,
                    usd_used=usage.usd_used, tours_max=max_tours, usd_max=cap_usd)
    return decision


@asynccontextmanager
async def reserve(pool: Any, request: Any, n: int, *,
                  now: Optional[datetime] = None) -> AsyncIterator[tuple[CapDecision, Any]]:
    """Decide for ``request`` asking to start ``n`` tours and, when allowed, hold the person's limit until the block
    ends. Yields ``(decision, db)``: the caller queues its job with ``db`` (``enqueue(db, ...)``).

    - Not capped: ``(NOT_CAPPED, pool)``; nothing is locked, the caller queues on the pool as before.
    - Capped: one connection, one transaction: :data:`LOCK_SQL` for the person, the usage read, the decision; a
      refusal raises :func:`refusal_http` (nothing queued). Allowed: ``db`` is that connection, so the job row the
      caller inserts commits together with the release of the lock, and the person's next start counts it. An error
      in the block rolls the transaction back (no job row, the lock released), so a failed Bedrock submit inside the
      block reserves nothing.
    - Fail closed like :func:`check`: no verified person, or a lock / ledger error, is refused (503 for the ledger).
    """
    if not is_capped(request):
        yield NOT_CAPPED, pool
        return
    now = now or datetime.now(timezone.utc)
    actor = verified_actor(request)
    if actor is None:
        raise refusal_http(_no_person(now))
    async with pool.acquire() as conn:
        async with conn.transaction():
            try:
                await conn.execute(LOCK_SQL, actor)
                decision = await _decide_on(conn, actor, n, now)
            except Exception as exc:  # noqa: BLE001 — fail closed
                decision = _unavailable(actor, exc, now)
            if not decision.allowed:
                raise refusal_http(decision)
            yield decision, conn


def refusal_http(decision: CapDecision):
    """The HTTP error of a refused decision: 503 when the ledger was unreadable, 409 otherwise."""
    from fastapi import HTTPException

    status = 503 if decision.code == UNAVAILABLE else 409
    return HTTPException(status_code=status, headers={"X-Error-Code": decision.code or CODE},
                         detail={"code": decision.code, "message": decision.message, "resets_at": decision.resets_at,
                                 "tours_used": decision.tours_used, "tours_max": decision.tours_max,
                                 "tours_left": decision.tours_left, "usd_used": decision.usd_used,
                                 "usd_max": decision.usd_max})


async def enforce(pool: Any, request: Any, n: int) -> CapDecision:
    """:func:`check`, raising :func:`refusal_http` when refused."""
    decision = await check(pool, request, n)
    if not decision.allowed:
        raise refusal_http(decision)
    return decision


def async_only_http():
    """409 ``async_only``: a capped caller may not start a synchronous run (it has no job row, so its spend could not
    be tied to the person)."""
    from fastapi import HTTPException

    return HTTPException(status_code=409, headers={"X-Error-Code": ASYNC_ONLY}, detail={
        "code": ASYNC_ONLY, "message": "Your staff role starts tour rewrites from the S1 page (queued runs), where "
                                       "today's AI limit is counted."})


__all__ = ["ASYNC_ONLY", "CODE", "CapDecision", "KINDS", "LOCK_SQL", "NOT_CAPPED", "NO_PERSON", "UNAVAILABLE",
           "USAGE_SQL", "Usage", "async_only_http", "check", "day_start", "decide", "enforce", "is_capped",
           "read_usage", "refusal_http", "reserve", "resets_at", "verified_actor"]
