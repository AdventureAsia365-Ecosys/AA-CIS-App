"""AA-1474 — the DB-time cap of the AI waves: over it the worker starts no new wave item until the next hour.

Why: a content wave doubles the database time of the shared RDS instance and slows TripPlanner's pages. The setting
``cis.ops.wave_db_seconds_per_hour`` (Platform › Settings, read at every check, 0 = no cap) says how many seconds of
statement time the CIS login may use in one clock hour (UTC, the database's clock) while a wave is open.

What is measured. ``sum(total_exec_time)`` of this login's rows in ``pg_stat_statements``, read without the query texts:
the same number the weekly DB review reports per role, so a cap can be compared with its history. It covers everything
CIS runs, not only the wave. ``pg_stat_database.active_time`` is cheaper, but it also counts the other apps' work and
connection waits and has no history here. The sum only falls when Postgres drops rarely used entries (or on a reset):
a fall counts as 0, never as time given back. One reading scans about 20,000 entries, so it runs once a minute, and
only while a cap is set and a wave is open.

What happens over the cap (``DbBudget.tick`` -> True):

- the open waves are marked paused (``paused_by 'db_time'``, the reason names the numbers and the hour it goes on), the
  queued wave items carry the same text in ``progress.wave_db_hold``, and ``queue.claim(hold_wave_items=True)`` leaves
  the wave items (``wave_items.WAVE_ITEM_SQL``) in the queue. Running items finish; every other job is claimed as usual;
- a tour a person publishes is never held (``wave_items.PERSON_PUBLISH_ACTORS``), even when an open wave lists it;
- the next clock hour, a higher cap, or no cap lifts it. No bell: this is normal pacing, not an exception.

Several workers. Each counts from its own first reading of the hour, so their counts differ. A pause made in this hour by
any worker holds all of them, at every check: its text names the cap that was passed, and the hold lasts until the hour
ends or the cap in force is higher than that one (or removed). A worker that starts in an hour without a pause counts
from its start. Any worker lifts a pause that no longer holds, also one whose own worker is gone.

Fail open: a reading that fails holds nothing and logs ``wave_db_budget_unreadable``. Time nobody watched (no cap, failed
readings, a check that came late) is never charged to an hour: the count goes on from the next reading.
"""
from __future__ import annotations

import time
from datetime import datetime, timedelta
from typing import Callable, Optional

import structlog

from shared import settings
from shared.llm_client.capacity import WAVE_PAUSED_BY_DB_TIME

from .wave_items import HELD_SQL, WAITING_KEY, WAVE_ITEM_SQL

CAP_KEY = "cis.ops.wave_db_seconds_per_hour"
CHECK_EVERY_S = 60.0  # technical-constant: how often the counter is read (a reading itself costs DB time)
STALE_AFTER_S = 3 * CHECK_EVERY_S  # technical-constant: an older reading is no baseline, its time may be another hour's

logger = structlog.get_logger()

OPEN_WAVES_SQL = """
    SELECT date_trunc('hour', now(), 'UTC') AS hour, count(*)::int AS open_waves,
           coalesce(max(substring(pause_reason FROM '([0-9]+) seconds')::int)
                    FILTER (WHERE paused_by = $1 AND paused_at >= date_trunc('hour', now(), 'UTC')), 0) AS passed_cap,
           EXISTS (SELECT 1 FROM shared.rerun_wave p WHERE p.paused_by = $1) AS any_pause
      FROM shared.rerun_wave WHERE status = 'open'
"""
DB_SECONDS_SQL = """
    SELECT coalesce(sum(total_exec_time), 0)::float / 1000.0 AS seconds
      FROM public.pg_stat_statements(false)
     WHERE userid = (SELECT oid FROM pg_roles WHERE rolname = current_user)
       AND dbid = (SELECT oid FROM pg_database WHERE datname = current_database())
"""
# Only inside the hour the reading was made in: a pause written after the turn of the hour would hold the next one.
PAUSE_SQL = """
    UPDATE shared.rerun_wave SET paused_at = now(), paused_by = $1, pause_reason = left($2, 500)
     WHERE status = 'open' AND paused_at IS NULL AND date_trunc('hour', now(), 'UTC') = $3
 RETURNING id::text AS id
"""
RESUME_SQL = """
    UPDATE shared.rerun_wave SET paused_at = NULL, paused_by = NULL, pause_reason = NULL
     WHERE paused_by = $1
 RETURNING id::text AS id
"""
MARK_JOBS_SQL = f"""
    UPDATE shared.job j
       SET progress = coalesce(j.progress, '{{}}'::jsonb) || jsonb_build_object('{WAITING_KEY}', $1::text)
     WHERE j.status = 'queued' AND NOT {HELD_SQL} AND {WAVE_ITEM_SQL}
"""
CLEAR_JOBS_SQL = f"""
    UPDATE shared.job j SET progress = j.progress - '{WAITING_KEY}'
     WHERE j.status = 'queued' AND {HELD_SQL}
"""


def cap_seconds() -> int:
    """The cap in force, 0 = none. Never raises: a setting that cannot be read is no cap."""
    try:
        return max(0, int(settings.get(CAP_KEY)))
    except Exception as e:  # noqa: BLE001 — a cap read never stops the claim loop
        logger.warning("wave_db_budget_unreadable", step="setting", error=f"{type(e).__name__}: {str(e)[:200]}")
        return 0


def pause_reason(used: Optional[float], cap: int, hour: datetime) -> str:
    """``used`` None = another worker's count. OPEN_WAVES_SQL reads the cap back from "<cap> seconds": keep that form."""
    what = f"{cap} seconds an hour" if used is None else f"CIS used {used:.0f} of {cap} seconds this hour"
    return (f"Database time cap reached: {what}. New tours of the wave start again at "
            f"{hour + timedelta(hours=1):%H:%M} UTC; tours already running finish.")


class DbBudget:
    """One worker's count of the DB seconds used in the current clock hour, and the hold that follows from it."""

    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self._clock = clock
        self._checked_at: Optional[float] = None
        self._cap: Optional[int] = None
        self._hour: Optional[datetime] = None
        self._total: Optional[float] = None    # the counter at the last reading, None = start from the next one
        self._read_at = 0.0                    # when that reading was made
        self._used = 0.0                       # seconds since the start of _hour (or since the first reading in it)
        self._passed_cap = 0                   # the highest cap a pause of this hour names (any worker's), 0 = none
        self._any_pause = False                # a wave carries a pause of the cap (any worker's, any hour)
        self.holding = False

    async def tick(self, pool) -> bool:
        """True while the wave items must stay in the queue. Reads at most once per CHECK_EVERY_S, or at once when the
        cap changed. Never raises."""
        cap, now = cap_seconds(), self._clock()
        if self._checked_at is not None and cap == self._cap and now - self._checked_at < CHECK_EVERY_S:
            return self.holding
        first, was = self._checked_at is None, self.holding
        changed = not first and cap != self._cap
        self._checked_at, self._cap = now, cap
        if not cap or now - self._read_at > STALE_AFTER_S:
            self._total = None
        if not cap and not (first or changed or was):
            return False
        try:
            async with pool.acquire() as conn:
                reason = await self._over(conn, cap) if cap else None
                self.holding = reason is not None
                if reason:
                    async with conn.transaction():
                        await conn.fetch(PAUSE_SQL, WAVE_PAUSED_BY_DB_TIME, reason, self._hour)
                        await conn.execute(MARK_JOBS_SQL, reason)
                elif was or first or changed or self._any_pause:
                    await self._lift(conn)
        except Exception as e:  # noqa: BLE001 — fail open: a failed reading holds nothing
            logger.warning("wave_db_budget_unreadable", step="reading", error=f"{type(e).__name__}: {str(e)[:200]}")
            self.holding, self._total = False, None
            if was:
                await self._lift_safe(pool)
        if self.holding != was:
            logger.info("wave_db_budget_hold" if self.holding else "wave_db_budget_released", cap_seconds=cap,
                        used_seconds=round(self._used, 1))
        return self.holding

    async def _over(self, conn, cap: int) -> Optional[str]:
        """Why the wave items wait now, None when they may start."""
        waves = await conn.fetchrow(OPEN_WAVES_SQL, WAVE_PAUSED_BY_DB_TIME)
        hour, self._any_pause = waves["hour"], waves["any_pause"]
        if hour != self._hour:
            self._hour, self._used, self._passed_cap = hour, 0.0, 0
        if not waves["open_waves"]:
            self._total, self._passed_cap = None, 0   # nothing to hold: the next wave starts a new count
            return None
        self._passed_cap = max(self._passed_cap, waves["passed_cap"])
        total = float(await conn.fetchval(DB_SECONDS_SQL))
        if self._total is not None:
            self._used += max(0.0, total - self._total)
        self._total, self._read_at = total, self._clock()
        if self._used >= cap:
            return pause_reason(self._used, cap, hour)
        return pause_reason(None, cap, hour) if self._passed_cap >= cap else None

    @staticmethod
    async def _lift(conn) -> None:
        async with conn.transaction():
            await conn.fetch(RESUME_SQL, WAVE_PAUSED_BY_DB_TIME)
            await conn.execute(CLEAR_JOBS_SQL)

    async def _lift_safe(self, pool) -> None:
        try:
            async with pool.acquire() as conn:
                await self._lift(conn)
        except Exception as e:  # noqa: BLE001 — the claim no longer holds anything; the next check clears the text
            logger.warning("wave_db_budget_lift_failed", error=f"{type(e).__name__}: {str(e)[:200]}")
            self._checked_at = None
