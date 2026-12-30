"""AA-1300 — why an app has its health status, as a stable code plus its values, next to the English sentence.

Every sentence the App health drawer, the app rows of Ecosystem status and the health check samples show is written here
once: ``say(code, **values)`` gives ``{"code": ..., **values}`` and ``text(reasons)`` the English. An answer keeps its
``reason`` (English, the fallback of the page) and adds ``reasons``, the list the page words in its own language
(``frontend/lib/healthReasons.ts``: one EN and one VI message per code; tests/unit/test_aa1300_health_reasons.py fails
when a code has none). ``reasons`` is None when one part has no code (a cached answer of an older image): the page then
shows ``reason`` as sent, never half of it.
"""
from __future__ import annotations

from typing import Any, Callable, Optional

REASONS: dict[str, Callable[[dict], str]] = {
    # the app's own check
    "no_live_worker": lambda v: "no live worker",
    "worker_other_commit": lambda v: "a live worker runs another commit than the API",
    "workers_unreadable": lambda v: f"workers unreadable ({v['error']})",
    "exec_scripts_unreadable": lambda v: "ECS exec heartbeat unreadable (scripts/out/ list failed)",
    "schema_not_ready": lambda v: f"schema/db not ready ({v['status']})",
    "cis_ready": lambda v: "Workers on the API's commit, schema ready",
    "check_no_answer": lambda v: f"health endpoint did not answer ({v['error']})",
    "endpoint_answered": lambda v: f"{v['path']} answered {v['http_status']}",
    "endpoints_ok": lambda v: "Health and readiness endpoints answer 200",
    # its traffic (AWS CloudWatch, last 24 h)
    "alarms_firing": lambda v: f"{v['n']} alarm{'s' if v['n'] > 1 else ''} firing",
    "traffic_not_collected": lambda v: "Traffic numbers are not collected for this app; its health check and alarms "
                                       "decide",
    "no_metrics": lambda v: "No metrics available",
    "server_errors": lambda v: f"{v['pct']:g}% of requests failed with a server error",
    "throttled": lambda v: f"{v['n']} requests were throttled",
    "no_traffic": lambda v: "No traffic in the last 24 hours",
    "traffic_ok": lambda v: "Working normally",
    # the verdict over both
    "all_ok": lambda v: "Health check passes and traffic looks normal",
    "nothing_known": lambda v: "No health check and no traffic numbers right now",
    "card_missing": lambda v: "App card not available",
}


def say(code: str, **values: Any) -> dict:
    """One reason. An unknown code raises: every code is in :data:`REASONS`."""
    REASONS[code]  # noqa: B018 — a typo fails here, not on the page
    return {"code": code, **values}


def text(reasons: list[dict]) -> str:
    """The English sentence of ``reasons``, joined as the pages always joined them."""
    return "; ".join(REASONS[r["code"]](r) for r in reasons)


def told(*reasons: dict) -> dict:
    """``{"reason": English, "reasons": [...]}``, to spread into an answer."""
    return {"reason": text(list(reasons)), "reasons": list(reasons)}


def clean_reasons(value: Any) -> Optional[list[dict]]:
    """``reasons`` read back from a stored sample: the list when every part names a code, else None. Pure."""
    if isinstance(value, list) and value and all(isinstance(r, dict) and isinstance(r.get("code"), str) for r in value):
        return value
    return None
