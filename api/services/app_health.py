"""One health definition for every admin page (S243 UI verify, finding 1).

Before this module the admin console had two answers to "is this app healthy?": /admin/overview judged each app
from CloudWatch traffic (AA-858) and /admin/platform/apps from its own probes (AA-884), so TripPlanner read
"Healthy" on one page and "Unknown" on the other. Both pages now take an app's status from ``overall_status``:

- **traffic** — the CloudWatch section of AA-858 (``ops_overview.cloudwatch.collect_health``: API Gateway or Lambda
  requests, server errors, throttles and firing alarms, last 24 h). ``traffic_section`` is the ONE cached accessor
  (Redis key ``admin:overview:ops:health:v1``, 5 min, never an AWS call without Redis), shared by both pages.
- **probe** — an app's own check where it has one: CIS (live workers on the API's commit, schema ready) and Booking
  (``/booking/health`` + ``/health/ready``). TripPlanner has no health endpoint, so traffic alone decides.

Rule: each known signal maps to ok / degraded / down; the app's status is the worst of them. CloudWatch with no data
is not a problem by itself; the status is ``unknown`` only when no signal is known.

Two choices made on purpose (S243 review):
- A health check that did NOT answer (timeout, DNS, TLS: probe status ``unknown``) is its own signal, "degraded"
  with basis ``PROBE_NO_ANSWER_BASIS``. An app that has a health check which stays silent needs a look even when its
  traffic looks normal, and the page must not say "it has no health check" for it.
- Firing CloudWatch alarms map to "degraded" (Needs a look), not "down". The alarms on these apps include latency and
  throttle alarms, which fire while the app still answers; "down" is kept for a health endpoint that answers with an
  error, the one signal that says the app itself is failing. The reason line names the firing alarms.
"""
from __future__ import annotations

import asyncio
from datetime import datetime
from typing import Any, Optional

from api.services.health_reasons import say, told

HEALTH_TTL_S = 300  # technical-constant: cache refresh of a read (Redis TTL)

# CloudWatch app state (cloudwatch.app_state) -> app status. Firing alarms or a high 5xx share make an app
# "degraded", not "down": the app still answers; "down" comes only from a failing health endpoint.
TRAFFIC_TO_STATUS = {"ok": "ok", "warn": "degraded", "alarm": "degraded"}
_RANK = {"ok": 0, "degraded": 1, "down": 2}

TRAFFIC_BASIS = "Traffic, last 24 hours (AWS CloudWatch)"
PROBE_BASIS = "Health check"
PROBE_NO_ANSWER_BASIS = "Health check (did not answer)"


async def traffic_section(redis: Any, now: Optional[datetime] = None) -> dict:
    """The CloudWatch traffic section, cached on its own key (see module docstring). Never raises."""
    from api.services.ops_overview import cache, cloudwatch

    async def compute() -> dict:
        return await asyncio.to_thread(cloudwatch.collect_health, now)

    return await cache.cached_section(redis, "health", HEALTH_TTL_S, compute, needs_cache=True)


def traffic_for(section: Optional[dict], app_id: str) -> Optional[dict]:
    """One app's entry of the traffic section, or None when the section is unavailable."""
    if not section or section.get("status") != "ok":
        return None
    return next((a for a in section.get("apps") or [] if a.get("app") == app_id), None)


def traffic_summary(section: Optional[dict], app_id: str) -> Optional[dict]:
    """The few traffic numbers the Apps page shows next to a card (same source as the overview tiles)."""
    app = traffic_for(section, app_id)
    if app is None:
        return None
    alarms = app.get("alarms") or {}
    return {
        "state": app.get("state"), "reason": app.get("state_reason"), "has_data": app.get("has_data"),
        "requests": app.get("requests"), "errors": app.get("errors"), "error_rate_pct": app.get("error_rate_pct"),
        "throttles": app.get("throttles"), "p95_ms": app.get("p95_ms"),
        "alarms_total": alarms.get("total"), "alarms_firing": len(alarms.get("firing") or []),
        "kind": app.get("kind"), "resources": app.get("resources"),
        "window_hours": section.get("window_hours") if section else None,
        "as_of": section.get("as_of") if section else None,
    }


def _why(part: dict, fallback: str = "") -> dict:
    return {"reason": part.get("reason") or fallback, "reasons": part.get("reasons") or None}


def _traffic_why(traffic: dict) -> dict:
    return _why({"reason": traffic.get("state_reason"), "reasons": traffic.get("state_reasons")})


def _unknown_why(probe: Optional[dict], traffic: Optional[dict]) -> dict:
    """Why no signal is known: what the probe and the traffic entry say, or that there is neither."""
    parts = [w for w in (_why(probe or {}), _traffic_why(traffic or {})) if w["reason"]]
    if not parts:
        return told(say("nothing_known"))
    said = [probe["reason"]] if probe and probe.get("reason") else []
    if traffic and traffic.get("state_reason"):
        said.append(f"traffic: {traffic['state_reason'].lower()}")
    coded = all(w["reasons"] for w in parts)
    return {"reason": "; ".join(said), "reasons": [r for w in parts for r in w["reasons"]] if coded else None}


def overall_status(probe: Optional[dict], traffic: Optional[dict]) -> dict:
    """{status: ok|degraded|down|unknown, reason, reasons, basis[]} from an app's probe and its traffic entry.

    ``probe``: ``{"status": ok|degraded|down|unknown, "reason": str}`` or None (the app has no probe); ``unknown``
    means the app has a health check that did not answer, which counts as "degraded" (module docstring).
    ``traffic``: one app of the traffic section (``state``, ``state_reason``) or None (section unavailable).
    ``reasons`` is ``reason`` as codes (health_reasons), None when a part came without them."""
    signals: list[tuple[str, dict, str]] = []           # (status, reason + reasons, basis)
    if probe and probe.get("status") in _RANK:
        signals.append((probe["status"], _why(probe), PROBE_BASIS))
    elif probe and probe.get("status") == "unknown":
        signals.append(("degraded", _why(probe, "Health check did not answer"), PROBE_NO_ANSWER_BASIS))
    if traffic and traffic.get("state") in TRAFFIC_TO_STATUS:
        signals.append((TRAFFIC_TO_STATUS[traffic["state"]], _traffic_why(traffic), TRAFFIC_BASIS))
    if not signals:
        return {"status": "unknown", "basis": [], **_unknown_why(probe, traffic)}
    worst = max(signals, key=lambda s: _RANK[s[0]])
    why = told(say("all_ok")) if worst[0] == "ok" and len(signals) > 1 else worst[1]
    return {"status": worst[0], **why, "basis": [s[2] for s in signals]}
