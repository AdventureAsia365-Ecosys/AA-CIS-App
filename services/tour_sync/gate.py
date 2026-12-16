"""AA-1428 — a rerun wave closes only when the tour data is proved to be in step.

The proof is the newest run of the tour sync check: it passed, and it started after the wave's last job ended. Without
it the close answers 409 ``tour_sync_not_clean`` with the failing checks. An administrator may close anyway with a
written reason; the reason and what differed are stored with the wave (shared.rerun_wave_close) and shown on it."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

from services.tour_sync import registry, store
from services.tour_sync.runner import DIFFERS, FAILED, PASSED
from services.waves import report as waves

ERROR_CODE = "tour_sync_not_clean"
REASON_MIN, REASON_MAX = 10, 1000       # the bounds of shared.rerun_wave_close (CIS 552)
JOBS_RUNNING, NO_RUN, RUN_FAILED, RUN_NOT_READY = "jobs_running", "no_run_after_the_wave", "checks_failed", "not_ready"
WHY = {
    JOBS_RUNNING: "The wave still has jobs queued or running.",
    NO_RUN: "The tour sync check has not run since the wave's last job ended.",
    RUN_FAILED: "The tour sync check found data that is not in step with the tours.",
    RUN_NOT_READY: "The last tour sync check could not prove anything: jobs were running, or a check did not run.",
}
LAST_JOB_SQL = f"""
    WITH {waves._JOBS_CTE}
    SELECT count(*) FILTER (WHERE j.status IN ('queued', 'running'))::int AS active, max(s.finished_at) AS ended
      FROM jobs j JOIN shared.job s ON s.id = j.id"""


@dataclass(frozen=True)
class Verdict:
    run_id: Optional[str] = None         # the passing run
    why: Optional[str] = None            # None: the wave may close
    failing: list[dict] = field(default_factory=list)
    run: Optional[dict] = None


def describe(result: dict) -> dict:
    """One failing check for a person: the stored result with its sentence and repair (both languages)."""
    check = registry.BY_ID.get(result["id"])
    text = {} if check is None else {"en": check.en, "vi": check.vi, "repair": check.repair.how,
                                     "repair_en": check.repair.en, "repair_vi": check.repair.vi}
    return {"id": result["id"], "n": result["n"], "examples": result["examples"], **text}


def judge(run: Optional[dict], active: int, ended: Optional[datetime], opened: datetime) -> Verdict:
    """May the wave close on this run? Pure."""
    if active:
        return Verdict(why=JOBS_RUNNING, run=run)
    if run is None or run["started_at"] <= max(ended or opened, opened):
        return Verdict(why=NO_RUN, run=run)
    if run["status"] == PASSED:
        return Verdict(run_id=run["run_id"], run=run)
    failing = [describe(c) for c in run["checks"] if c["state"] == DIFFERS and c["id"] in registry.MUST_IDS]
    return Verdict(why=RUN_FAILED if run["status"] == FAILED else RUN_NOT_READY, failing=failing, run=run)


async def verdict(conn, wave: dict) -> Verdict:
    job = await conn.fetchrow(LAST_JOB_SQL, str(wave["id"]), list(waves.WAVE_JOB_KINDS))
    return judge(await store.latest(conn), job["active"], job["ended"], wave["created_at"])


def refusal(v: Verdict) -> dict:
    """The body of the 409."""
    run = v.run or {}
    started = run.get("started_at")
    return {"error": ERROR_CODE, "reason": v.why, "message": WHY[v.why or NO_RUN], "failing": v.failing,
            "run_id": run.get("run_id"), "run_started_at": started.isoformat() if started else None}


__all__ = ["ERROR_CODE", "REASON_MAX", "REASON_MIN", "Verdict", "describe", "judge", "refusal", "verdict"]
