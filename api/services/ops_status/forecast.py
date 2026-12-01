"""AA-1141 (P1 feature 4) — the capacity forecast of the Ecosystem status page: in how many days does each limit fill
at today's pace (S285 review idea 4, New Relic / Railway style)?

- **RDS free storage.** A least-squares line through the daily-ish minimum of ``FreeStorageSpace`` over
  ``cis.ops.status_forecast_window_days`` (one CloudWatch GetMetricData metric, 6-hour points, cached ``STORAGE_TTL_S``
  in Redis and never read without Redis: at most 4 reads a day, about 0.001 USD a month). Two answers: the days until
  free storage reaches its warn limit at today's size (the CIS 477 share of the allocated storage, from the sampler's
  database row), and, when storage autoscaling is on, the days until the used storage reaches the autoscaling
  ceiling (MaxAllocatedStorage) — the real limit, so the level follows it when it is known.
- **AI caps.** Per LLM connection with a monthly budget (AI gateway › Budgets; the CIS share of the connection the
  CIS gateway enforces), the month-to-date spend as a straight line: the day it reaches the cap, or "not this month".
  The budget read scans this month's ledger once and is cached ``REFRESH_S`` in Redis (single flight, last good
  value), so the page's 60 s refresh, an ack POST and the digest reuse it.
- **GitHub Actions cache** (AA-1198). One row per repo from the sampler's ``actions_cache`` samples (the GitHub API
  cache usage, read every ``cis.ops.status_actions_cache_every_minutes``): the size now against
  ``cis.ops.status_actions_cache_limit_gb`` (GitHub's 10 GB per repo; above it GitHub evicts the oldest caches, so CI
  restores less), the trend over the forecast window and the days until the limit, with the sample's own ``as_of`` (a
  row older than ``cis.ops.status_stale_factor`` x the read interval is ``stale``). No sample yet: "not measured yet".

Level: ``crit`` at or under ``cis.ops.status_forecast_crit_days`` days left, ``warn`` at or under
``cis.ops.status_forecast_warn_days`` (CIS 483), ``ok`` otherwise or when the limit is not reached this month / the
trend does not shrink. A ``crit`` row is a SEV3 Needs-attention item. Pure parts (:func:`trend`, :func:`storage_rows`,
:func:`ai_rows`, :func:`level_of`) are unit-tested.
"""
from __future__ import annotations

import asyncio
import calendar
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

import structlog

from api.services.ops_overview import cache, cloudwatch
from api.services.ops_status import cw_series, store
from shared import ops_status_thresholds as th

logger = structlog.get_logger()

STORAGE_TTL_S = 6 * 3600  # technical-constant: cache life of the storage trend read (Redis TTL)
STORAGE_PERIOD_S = 6 * 3600  # technical-constant: the CloudWatch point of the trend (4 a day)
REFRESH_S = 900  # technical-constant: the section's refresh time and the cache life of the AI budget read
KEY_PREFIX = "admin:overview:status"
NOT_MEASURED = "not_measured"
ACTIONS_CACHE_REASON = "No GitHub Actions cache sample yet (the 5-minute sampler reads it on its interval)."


def level_of(days: Optional[float], lim: dict) -> str:
    """ok / warn / crit of a days-left value (None = not reached in the horizon: ok). Pure."""
    if days is None:
        return "ok"
    if days <= float(lim["crit"]):
        return "crit"
    return "warn" if days <= float(lim["warn"]) else "ok"


def trend(points: list[tuple[datetime, float]]) -> Optional[dict]:
    """Least-squares line of (time, value): {slope_per_day, latest, at}; None with fewer than 2 points or no time
    spread. Pure."""
    pts = sorted((t, v) for t, v in points if v is not None)
    if len(pts) < 2:
        return None
    t0 = pts[0][0]
    xs = [(t - t0).total_seconds() / 86400.0 for t, _ in pts]
    ys = [float(v) for _, v in pts]
    n = len(xs)
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    if sxx <= 0:
        return None
    slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx
    return {"slope_per_day": round(slope, 4), "latest": round(ys[-1], 3), "at": pts[-1][0].isoformat(), "points": n}


def _days(room: float, per_day: float) -> Optional[float]:
    """Days until ``room`` is used at ``per_day`` (None when nothing is used). Pure."""
    if per_day <= 0:
        return None
    return round(max(0.0, room) / per_day, 1)


def storage_rows(tr: Optional[dict], db: Optional[dict], lim: dict) -> list[dict]:
    """The RDS storage rows from the free storage trend (GiB) and the sampler's database value (allocated, max).
    Pure."""
    v = db or {}
    alloc, max_alloc = v.get("allocated_gib"), v.get("max_allocated_gib")
    free_lim = th.rds_free_storage(alloc)
    if tr is None:
        return [{"id": "rds_free", "label": "Database free storage", "status": NOT_MEASURED,
                 "reason": "Not enough CloudWatch points yet for a trend.", "level": "none"}]
    shrink = -float(tr["slope_per_day"])
    free = float(tr["latest"])
    to_warn = _days(free - float(free_lim["warn"]), shrink) if free > float(free_lim["warn"]) else 0.0
    row = {"id": "rds_free", "label": "Database free storage", "status": "ok", "unit": "GiB", "latest": free,
           "per_day": round(-shrink, 3), "days_to_warn": to_warn, "warn_gib": free_lim["warn"],
           "allocated_gib": alloc, "max_allocated_gib": max_alloc, "days_to_ceiling": None, "basis": "warn_limit"}
    days = to_warn
    if alloc and max_alloc and float(max_alloc) > float(alloc):
        used = float(alloc) - free
        row["days_to_ceiling"] = _days(float(max_alloc) - used, shrink)
        row["basis"] = "autoscaling_ceiling"
        days = row["days_to_ceiling"]
    row["days_left"] = days
    row["level"] = level_of(days, lim)
    return [row]


def month_bounds(now: datetime) -> tuple[datetime, datetime]:
    now = now.astimezone(timezone.utc)
    start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    days = calendar.monthrange(now.year, now.month)[1]
    return start, start + timedelta(days=days)


def ai_rows(budgets: list[dict], now: datetime, lim: dict) -> list[dict]:
    """One row per LLM connection with a monthly budget: month-to-date as a straight line to the cap. Pure."""
    start, end = month_bounds(now)
    elapsed = max((now - start).total_seconds() / 86400.0, 1.0 / 24)
    left_in_month = round((end - now).total_seconds() / 86400.0, 1)
    out = []
    for b in budgets:
        cap = b.get("monthly_budget_usd")
        if cap is None or not b.get("enabled", True):
            continue
        cap, spent = float(cap), float(b.get("month_spent_usd") or 0.0)
        rate = spent / elapsed
        forecast = round(spent + rate * left_in_month, 2)
        if spent >= cap:
            days: Optional[float] = 0.0
        else:
            days = _days(cap - spent, rate)
            if days is not None and days > left_in_month:
                days = None   # not reached before the month (and the cap) starts again
        out.append({"id": f"ai:{b['connection_key']}", "label": b.get("label") or b["connection_key"],
                    "connection_key": b["connection_key"], "status": "ok", "unit": "USD", "latest": round(spent, 2),
                    "cap_usd": cap, "per_day": round(rate, 3), "forecast_usd": forecast, "days_left": days,
                    "month_days_left": left_in_month, "level": level_of(days, lim)})
    return out


def actions_cache_row() -> dict:
    return {"id": "actions_cache", "label": "GitHub Actions cache", "status": NOT_MEASURED,
            "reason": ACTIONS_CACHE_REASON, "level": "none"}


def actions_cache_rows(samples: list[dict], now: datetime, lim: dict, rules: dict, stale_factor: float) -> list[dict]:
    """One row per repo from its ``actions_cache`` samples of the window (``sampled_at``, ``subject``, ``state``,
    ``value``), newest last or in any order. The newest readable sample is the size now; a trend through the readable
    ones gives the pace and the days until ``rules["limit_gb"]`` (0 when at or over it). Pure."""
    by_repo: dict[str, list[dict]] = {}
    for s in samples:
        by_repo.setdefault(str(s["subject"]), []).append(s)
    if not by_repo:
        return [actions_cache_row()]
    limit = float(rules["limit_gb"])
    every_s = int(rules["every_minutes"]) * 60
    out = []
    for repo in sorted(by_repo):
        rows = sorted(by_repo[repo], key=lambda r: r["sampled_at"])
        ok = [r for r in rows if r.get("state") == "ok" and isinstance((r.get("value") or {}).get("bytes"), int)]
        base = {"id": f"actions_cache:{repo}", "label": f"GitHub Actions cache · {repo}", "repo": repo,
                "app": rows[-1].get("app") or "shared", "limit_gb": limit}
        if not ok:
            reason = (rows[-1].get("value") or {}).get("reason") or "no answer"
            out.append({**base, "status": "unavailable", "reason": f"GitHub did not answer ({reason}).",
                        "level": "none", "as_of": rows[-1]["sampled_at"].isoformat()})
            continue
        newest = ok[-1]
        gb = round(newest["value"]["bytes"] / 1_000_000_000, 3)
        tr = trend([(r["sampled_at"], r["value"]["bytes"] / 1_000_000_000) for r in ok])
        per_day = float(tr["slope_per_day"]) if tr else 0.0
        days = 0.0 if gb >= limit else _days(limit - gb, per_day)
        age = (now - newest["sampled_at"]).total_seconds()
        out.append({**base, "status": "ok", "unit": "GB", "latest": gb, "per_day": round(per_day, 3) if tr else None,
                    "days_left": days, "count": newest["value"].get("count"),
                    "used_pct": round(100.0 * gb / limit, 1) if limit else None,
                    "as_of": newest["sampled_at"].isoformat(), "stale": age > stale_factor * every_s,
                    "level": level_of(days, lim)})
    return out


# ── reads ────────────────────────────────────────────────────────────────────────────────────────────────────────

def _storage_points(window_days: int, now: datetime, env: Optional[str] = None, client: Any = None) -> dict:
    """Sync (run it in a thread): the FreeStorageSpace minimum per 6 hours over the window, in GiB. One metric."""
    env = env or cloudwatch.environment()
    client = client or cloudwatch.aws_client("cloudwatch")
    start = now - timedelta(days=window_days)
    q = [{"Id": "free", "ReturnData": True, "MetricStat": {"Metric": {
        "Namespace": "AWS/RDS", "MetricName": "FreeStorageSpace",
        "Dimensions": [{"Name": "DBInstanceIdentifier", "Value": cw_series.db_instance(env)}]},
        "Period": STORAGE_PERIOD_S, "Stat": "Minimum"}}]
    try:
        results, _calls = cloudwatch.get_metric_data(client, q, start, now)
    except Exception as e:  # noqa: BLE001 — AWS / network: the row says why
        logger.warning("ops_status_forecast_storage_failed", error=repr(e)[:300])
        return {"status": "unavailable", "reason": "not_permitted" if cloudwatch.is_denied(e) else "aws_error"}
    r = next((x for x in results if x.get("Id") == "free"), {})
    pts = [[t.isoformat() if hasattr(t, "isoformat") else str(t), round(float(v) / cw_series.GIB, 3)]
           for t, v in zip(r.get("Timestamps") or [], r.get("Values") or [])]
    return {"status": "ok", "as_of": now.isoformat(), "points": pts}


async def _storage(redis: Any, now: datetime, window_days: int) -> dict:
    async def compute() -> dict:
        return await asyncio.to_thread(_storage_points, window_days, now)

    slot = int(now.timestamp()) // STORAGE_TTL_S
    out = await cache.cached_section(redis, f"forecast_storage:{window_days}:{slot}", STORAGE_TTL_S, compute,
                                     needs_cache=True, key_prefix=KEY_PREFIX)
    out.pop("_cached", None)
    return out


async def _budgets(pool: Any, redis: Any) -> dict:
    """The LLM connection budgets with this month's spend (one month-to-date ledger scan), cached ``REFRESH_S`` in
    Redis with one computer at a time and the last good value meanwhile, so the 60 s page refresh of every open tab,
    an ack POST and the daily digest do not scan the ledger each time. Without Redis it is read directly."""
    from api.services.ai_gateway import read_connection_budgets

    async def compute() -> dict:
        return {"status": "ok", "rows": await read_connection_budgets(pool)}

    out = await cache.cached_section(redis, "forecast_budgets", REFRESH_S, compute, needs_cache=False,
                                     single_flight=True, key_prefix=KEY_PREFIX)
    out.pop("_cached", None)
    out.pop("_stale", None)
    return out


ACTIONS_CACHE_SQL = """
    SELECT sampled_at, subject, app, state, value FROM acp_shared.ops_sample
     WHERE kind = 'actions_cache' AND sampled_at >= $1
     ORDER BY sampled_at
"""


async def _actions_cache_samples(pool: Any, since: datetime) -> list[dict]:
    """The ``actions_cache`` samples of the window (7 repos x at most one an hour by default: ~1,200 rows a week)."""
    from api.services.ops_status.store import _json

    return [{**dict(r), "value": _json(r["value"])} for r in await pool.fetch(ACTIONS_CACHE_SQL, since)]


async def collect(pool: Any, redis: Any, now: Optional[datetime] = None) -> dict:
    """{status, as_of, refresh_s, data: {rows, window_days, warn, crit}}: storage, AI caps and the Actions cache."""
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    lim = th.forecast()
    window = int(lim["window_days"])
    storage, budgets, latest, cache_samples = await asyncio.gather(
        _storage(redis, now, window), _budgets(pool, redis),
        store.latest(pool, ["database"], now - timedelta(days=th.history_days())),
        _actions_cache_samples(pool, now - timedelta(days=window)), return_exceptions=True)
    rows: list[dict] = []
    if isinstance(storage, dict) and storage.get("status") == "ok":
        pts = []
        for t, v in storage.get("points") or []:
            try:
                pts.append((datetime.fromisoformat(str(t).replace("Z", "+00:00")), float(v)))
            except (TypeError, ValueError):
                continue
        db = next((r["value"] for r in latest if r.get("subject") == "rds"), None) \
            if isinstance(latest, list) else None
        rows += storage_rows(trend(pts), db, lim)
    else:
        why = storage.get("message") or storage.get("reason") if isinstance(storage, dict) else type(storage).__name__
        rows.append({"id": "rds_free", "label": "Database free storage", "status": "unavailable",
                     "reason": str(why or "error"), "level": "none"})
    if isinstance(budgets, dict) and budgets.get("status") == "ok":
        rows += ai_rows(budgets.get("rows") or [], now, lim)
    else:
        why = (budgets.get("message") or budgets.get("reason")) if isinstance(budgets, dict) \
            else type(budgets).__name__
        logger.warning("ops_status_forecast_budgets_failed", error=repr(why)[:200])
        rows.append({"id": "ai", "label": "AI connection caps", "status": "unavailable",
                     "reason": str(why or "error"), "level": "none"})
    if isinstance(cache_samples, list):
        rows += actions_cache_rows(cache_samples, now, lim, th.actions_cache(), th.stale_factor())
    else:
        logger.warning("ops_status_forecast_actions_cache_failed", error=repr(cache_samples)[:200])
        rows.append({**actions_cache_row(), "status": "unavailable", "reason": type(cache_samples).__name__})
    return {"status": "ok", "as_of": now.isoformat(), "refresh_s": REFRESH_S,
            "data": {"rows": rows, "window_days": window, "warn": lim["warn"], "crit": lim["crit"],
                     "warn_key": lim["warn_key"], "crit_key": lim["crit_key"], "window_key": lim["window_key"]}}
