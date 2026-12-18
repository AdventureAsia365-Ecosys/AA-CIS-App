"""AA-1428 — run the checks: read only, one after another, each in its own transaction under its own timeout.

A check that could not run is not a pass: it is ``error`` (a timeout, a missing table) or ``skipped`` (it only means
something once the pipeline has finished, and the pipeline was working). The queue is read before the first check and
after the last one; when work started in between, a difference found by such a check is not trusted either."""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Iterable, Optional

import asyncpg
import structlog

from services.places.store import MASTER_TENANT_ID
from services.tour_sync import registry
from services.tour_sync.defs import MUST, Check

logger = structlog.get_logger()

OK, DIFFERS, SKIPPED, ERROR = "ok", "differs", "skipped", "error"
PASSED, FAILED, NOT_READY = "passed", "failed", "not_ready"


@dataclass
class Run:
    started_at: datetime
    queue_open: int = 0
    results: list[dict] = field(default_factory=list)
    finished_at: Optional[datetime] = None

    @property
    def failing(self) -> list[dict]:
        return [r for r in self.results if r["severity"] == MUST and r["state"] == DIFFERS]

    @property
    def status(self) -> str:
        if self.failing:
            return FAILED
        proven = all(r["state"] == OK for r in self.results if r["severity"] == MUST)
        return PASSED if proven and self.queue_open == 0 else NOT_READY


def _blank(check: Check, state: str) -> dict:
    return {"id": check.id, "severity": check.severity, "state": state, "n": None, "examples": [], "ms": 0}


# Read only, bounded, with the AA master tenant pinned (published_tours and raw_tours are FORCE-RLS). Always rolled
# back, so nothing of it outlives the check.
PREPARE_SQL = ("SELECT set_config('transaction_read_only', 'on', true), set_config('statement_timeout', $1, true), "
               "set_config('app.tenant_id', $2, true)")


async def _read(conn, sql: str, timeout_s: int) -> dict:
    tr = conn.transaction()
    await tr.start()
    try:
        await conn.execute(PREPARE_SQL, f"{int(timeout_s * 1000)}", MASTER_TENANT_ID)
        return dict(await conn.fetchrow(sql))
    finally:
        await tr.rollback()


async def run_check(conn, check: Check, timeout_s: int) -> dict:
    """One check, read only. Never raises for a database answer (the state says what happened)."""
    started = time.monotonic()
    out = _blank(check, OK)
    try:
        row = await _read(conn, check.sql, timeout_s)
        out.update(n=int(row["n"] or 0), examples=[str(x) for x in (row["examples"] or [])])
        if row.get("older"):
            out["older"] = int(row["older"])
        out["state"] = DIFFERS if out["n"] else OK
    except asyncpg.PostgresError as exc:
        out.update(state=ERROR, error=type(exc).__name__)
        logger.warning("tour_sync_check_error", check=check.id, error=type(exc).__name__, detail=str(exc)[:200])
    out["ms"] = int((time.monotonic() - started) * 1000)
    return out


def distrust(results: Iterable[dict], checks: dict[str, Check]) -> None:
    """Work started while the checks ran: what differs may only be on its way."""
    for r in results:
        if r["state"] == DIFFERS and checks[r["id"]].needs_empty_queue:
            r["state"] = SKIPPED


async def run_all(pool, *, timeout_s: int, checks: Optional[Iterable[Check]] = None, progress: Any = None) -> Run:
    """Every check of the registry (``checks``: some of them, for tests)."""
    todo = tuple(registry.CHECKS if checks is None else checks)
    async with pool.acquire() as conn:
        run = Run(started_at=datetime.now(timezone.utc), queue_open=await registry.queue_open(conn))
        for i, check in enumerate(todo, 1):
            if run.queue_open and check.needs_empty_queue:
                run.results.append(_blank(check, SKIPPED))
                continue
            run.results.append(await run_check(conn, check, timeout_s))
            if progress is not None:
                await progress(step=check.id, done=i, total=len(todo))
        late = await registry.queue_open(conn) if not run.queue_open else 0
    if late:
        distrust(run.results, {c.id: c for c in todo})
        run.queue_open = late
    run.finished_at = datetime.now(timezone.utc)
    return run


__all__ = ["DIFFERS", "ERROR", "FAILED", "NOT_READY", "OK", "PASSED", "Run", "SKIPPED", "distrust", "run_all",
           "run_check"]
