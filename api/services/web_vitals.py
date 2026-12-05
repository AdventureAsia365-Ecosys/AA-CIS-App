"""AA-1201 (S304, the Web Vitals slice; CIS 522) — the Web Vitals ingest and the admin page summary.

Flow. The kit core reporter (frontend/app/_kit/core/WebVitalsReporter.tsx, synced to the Booking staff admin, the
partner CRM web and TripPlanner) collects LCP, INP, CLS, FCP and TTFB of a page view in the browser and sends one report
to its own app's server route (``/api/web-vitals`` or ``/bff/web-vitals``). That route checks the browser is on its own
site, adds the app id, its site origin and the commit it runs, and forwards the report to
``POST /content/web-vitals/v1/samples`` (api/routers/web_vitals.py). No browser calls CIS and no secret is shared.

What the ingest checks, in order (each limit is a setting, shared/web_vitals_settings.py):
  1. the per-minute report count of the caller address and app (``ingest_requests_per_minute``), then of all callers
     together (``ingest_global_per_minute``, so a flood from many addresses cannot fill the table) -> 429;
  2. the body size (``max_body_bytes``) -> 413;
  3. the shape (:func:`parse_report`): app, origin, page view id, route, device, navigation type, commit, metrics (at
     most ``max_metrics_per_report``, known names, finite values in range, each with the browser's metric id) -> 422;
  4. the origin: https and a host of ``allowed_origin_hosts`` or a sub-domain of one (``localhost`` only outside the
     deployed environments) -> 403;
  5. the sample: the page view is kept when a hash of its random id falls under ``sample_pct`` (all metrics of one page
     view kept or dropped together) -> 202 with ``stored`` 0 when dropped.
The page view id is never stored as such: each metric row carries ``metric_key``, a one-way hash of the app, the page
view id, the metric name and the browser's metric id. web-vitals reports CLS and INP again with the SAME metric id each
time the page is hidden after the value grew, so :func:`store` upserts on ``metric_key`` and a page view keeps one row
per metric with its latest (final) value. The route is the page load's landing route (the kit reporter fixes it on the
first metric), normalised again here (:func:`normalize_route`, the same rules as the kit's ``normalizeRoute``): no
query string, id-like segments as ``:id``, the segment after a capability prefix (``/verify/``, ``/c/<kind>/``,
``/preview/tours/``, ``/trip/``) always ``:id``.

The summary (:func:`summary`) reads the 75th percentile per app, per app and day, and per route over the window, and
rates each against the thresholds in force (good / needs_improvement / poor, or few under ``min_samples``). The route
section lists at most ``max_routes_shown`` routes, the busiest of the range, and says how many there are.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Optional
from urllib.parse import urlsplit

from shared import web_vitals_settings as wv

APPS = ("cis", "booking", "crm", "tripplanner")
METRICS = wv.METRICS
DEVICES = ("mobile", "tablet", "desktop")
NAV_TYPES = ("navigate", "reload", "back-forward", "back-forward-cache", "prerender", "restore")
MAX_VALUE = 600_000.0   # technical-constant: the table's CHECK (CIS 522); a value above it is a broken clock, not data
ROUTE_MAX_CHARS = 200   # technical-constant: the table's CHECK (CIS 522)
ROUTE_MAX_SEGMENTS = 12   # technical-constant: deeper paths are cut and end in "/…" (no app route is deeper)
LOCAL_ENVIRONMENTS = ("test", "local")   # where http://localhost may report (a developer machine, CI)

NAV_ID = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
SHA = re.compile(r"^[0-9a-f]{7,40}$")
UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I)
DIGITS = re.compile(r"^\d+$")
HEX_ID = re.compile(r"^(?=.*\d)[0-9a-f]{8,}$", re.I)
LONG_TOKEN = re.compile(r"^(?=.*\d)[A-Za-z0-9_.~-]{20,}$")
# A base64url token or code with no digit: 16+ characters with an upper-case letter or "_" (app slugs are lower-case
# kebab, so a mixed-case or underscored long segment is never a page name).
MIXED_TOKEN = re.compile(r"^(?=.*[A-Z_])[A-Za-z0-9_.~-]{16,}$")
# Path prefixes whose next segment is always a capability token or a code, whatever its shape ("*" = any one segment):
# partner web /verify/<code> and /trip/<tour>, client links /c/<kind>/<token>, TripPlanner /preview/tours/<token>.
CAPABILITY_PREFIXES = (("verify",), ("trip",), ("c", "*"), ("preview", "tours"))
METRIC_ID = re.compile(r"^[A-Za-z0-9._:-]{1,80}$")


class Refused(Exception):
    """A report the ingest will not store: ``status`` (403 / 422) and a short machine reason."""

    def __init__(self, status: int, reason: str):
        super().__init__(status, reason)
        self.status = status
        self.reason = reason


@dataclass(frozen=True)
class Report:
    app: str
    origin_host: str
    nav_id: str
    route: str
    device: str
    nav_type: Optional[str]
    build_sha: Optional[str]
    metrics: tuple[tuple[str, float, str], ...]   # (name, value, metric_key)


def _id_like(segment: str) -> bool:
    return bool(UUID.match(segment) or DIGITS.match(segment) or HEX_ID.match(segment) or LONG_TOKEN.match(segment)
                or MIXED_TOKEN.match(segment) or "@" in segment or "%" in segment)


def _capability_index(parts: list[str]) -> Optional[int]:
    """The index of the segment a capability prefix makes a token, or None."""
    for prefix in CAPABILITY_PREFIXES:
        n = len(prefix)
        if len(parts) > n and all(w == "*" or w == parts[i] for i, w in enumerate(prefix)):
            return n
    return None


def normalize_route(path: Any) -> str:
    """The route of a page path: no query or fragment, id-like segments (UUID, digits, hex ids, long tokens, mixed-case
    or underscored tokens, anything with "@" or "%") and the segment after a capability prefix as ":id", at most
    ROUTE_MAX_SEGMENTS segments and ROUTE_MAX_CHARS characters. Pure; mirrors the kit's normalizeRoute."""
    text = str(path or "/").split("?", 1)[0].split("#", 1)[0]
    raw = [p for p in text.split("/") if p]
    cut = len(raw) > ROUTE_MAX_SEGMENTS
    token_at = _capability_index(raw)
    parts = [":id" if i == token_at or _id_like(p) else p for i, p in enumerate(raw[:ROUTE_MAX_SEGMENTS])]
    route = "/" + "/".join(parts) + ("/…" if cut else "")
    return route if len(route) <= ROUTE_MAX_CHARS else route[:ROUTE_MAX_CHARS - 1] + "…"


def host_allowed(host: str, allowed: list[str]) -> bool:
    host = host.lower().rstrip(".")
    return any(host == a or host.endswith("." + a) for a in allowed if a)


def check_origin(origin: Any, allowed: list[str], environment: Optional[str] = None) -> str:
    """The host of an allowed report origin, else Refused 403. https and an allowed host (or a sub-domain); http(s)
    localhost only in LOCAL_ENVIRONMENTS. Pure."""
    env = (environment if environment is not None else os.getenv("ENVIRONMENT", "dev")).strip().lower()
    if not isinstance(origin, str) or len(origin) > 200:
        raise Refused(403, "origin_refused")
    try:
        parts = urlsplit(origin)
        host = (parts.hostname or "").lower()
    except ValueError:
        raise Refused(403, "origin_refused") from None
    if parts.path not in ("", "/") or parts.query or parts.username:
        raise Refused(403, "origin_refused")
    if host == "localhost" and env in LOCAL_ENVIRONMENTS and parts.scheme in ("http", "https"):
        return host
    if parts.scheme != "https" or not host_allowed(host, allowed):
        raise Refused(403, "origin_refused")
    return host


def metric_key(app: str, nav_id: str, name: str, metric_id: str) -> str:
    """The upsert key of one metric of one page view: 32 hex characters of sha256 over the app, the random page view
    id, the metric name and the browser's metric id (one-way; links to no person). Pure."""
    return hashlib.sha256("\x1f".join((app, nav_id, name, metric_id)).encode()).hexdigest()[:32]


def _metrics(raw: Any, max_metrics: int, app: str, nav_id: str) -> tuple[tuple[str, float, str], ...]:
    """The checked (name, value, metric_key) triples of a report, else Refused 422; a metric id sent twice in one
    report keeps its last value (one row per key). Pure."""
    if not isinstance(raw, list) or not raw:
        raise Refused(422, "no_metrics")
    if len(raw) > max_metrics:
        raise Refused(422, "too_many_metrics")
    out: dict[str, tuple[str, float, str]] = {}
    for m in raw:
        if not isinstance(m, dict) or m.get("name") not in METRICS:
            raise Refused(422, "unknown_metric")
        v = m.get("value")
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not 0 <= v <= MAX_VALUE:
            raise Refused(422, "bad_value")
        mid = m.get("id")
        if not isinstance(mid, str) or not METRIC_ID.match(mid):
            raise Refused(422, "bad_metric_id")
        key = metric_key(app, nav_id, m["name"], mid)
        out.pop(key, None)
        out[key] = (m["name"], float(v), key)
    return tuple(out.values())


def _field(data: dict, key: str, ok, reason: str) -> Any:
    """``data[key]`` when ``ok(value)``, else Refused 422 ``reason``. Pure."""
    value = data.get(key)
    if not ok(value):
        raise Refused(422, reason)
    return value


def _optional(value: Any, allowed) -> Optional[str]:
    """A known optional value (navigation type, commit sha) or None: an unknown one never drops the page view."""
    if isinstance(value, str) and allowed(value.strip().lower()):
        return value.strip().lower()
    return None


def parse_report(body: bytes, *, max_metrics: int, allowed_hosts: list[str],
                 environment: Optional[str] = None) -> Report:
    """A checked report, else Refused (422 shape, 403 origin). Pure."""
    try:
        data = json.loads(body)
    except ValueError:
        raise Refused(422, "not_json") from None
    if not isinstance(data, dict):
        raise Refused(422, "not_an_object")
    app = _field(data, "app", lambda v: v in APPS, "unknown_app")
    nav_id = _field(data, "nav_id", lambda v: isinstance(v, str) and bool(NAV_ID.match(v)), "bad_nav_id")
    route = _field(data, "route", lambda v: isinstance(v, str) and v.startswith("/") and len(v) <= 2048, "bad_route")
    device = _field(data, "device", lambda v: v in DEVICES, "bad_device")
    metrics = _metrics(data.get("metrics"), max_metrics, app, nav_id)
    host = check_origin(data.get("origin"), allowed_hosts, environment)
    return Report(app=app, origin_host=host, nav_id=nav_id, route=normalize_route(route), device=device,
                  nav_type=_optional(data.get("nav_type"), lambda v: v in NAV_TYPES),
                  build_sha=_optional(data.get("build_sha"), lambda v: bool(SHA.match(v))), metrics=metrics)


def sampled(nav_id: str, pct: float) -> bool:
    """True when the page view is kept: the first 4 bytes of sha256(nav_id) as a share of 2**32, under pct %. The same
    page view always gets the same answer, so its late INP / CLS report follows its first one. Pure."""
    if pct <= 0:
        return False
    if pct >= 100:
        return True
    bucket = int.from_bytes(hashlib.sha256(nav_id.encode()).digest()[:4], "big") / 2 ** 32
    return bucket < pct / 100


UPSERT_SQL = """
    INSERT INTO acp_shared.web_vital_sample (app, metric, value, route, device, nav_type, build_sha, metric_key)
    SELECT $1, m.metric, m.value, $2, $3, $4, $5, m.metric_key
      FROM unnest($6::text[], $7::float8[], $8::text[]) AS m(metric, value, metric_key)
    ON CONFLICT (metric_key) DO UPDATE SET value = EXCLUDED.value, received_at = EXCLUDED.received_at
"""


async def store(conn, report: Report) -> int:
    """Insert each metric of the report, or replace the value of a metric this page view sent before (a CLS or INP that
    grew after the first page hide). Returns the number of metric values written."""
    names = [n for n, _, _ in report.metrics]
    values = [v for _, v, _ in report.metrics]
    keys = [k for _, _, k in report.metrics]
    await conn.execute(UPSERT_SQL, report.app, report.route, report.device, report.nav_type, report.build_sha,
                       names, values, keys)
    return len(names)


# ── admin summary ───────────────────────────────────────────────────────────────────────────────────────────────

_FILTER = "received_at >= $1 AND ($2::text IS NULL OR app = $2) AND ($3::text IS NULL OR route = $3)"
APPS_SQL = f"""
    SELECT app, metric, percentile_cont(0.75) WITHIN GROUP (ORDER BY value) AS p75, count(*) AS n
      FROM acp_shared.web_vital_sample WHERE {_FILTER}
     GROUP BY app, metric
"""
DAILY_SQL = f"""
    SELECT (received_at AT TIME ZONE 'UTC')::date AS day, app, metric,
           percentile_cont(0.75) WITHIN GROUP (ORDER BY value) AS p75, count(*) AS n
      FROM acp_shared.web_vital_sample WHERE {_FILTER}
     GROUP BY 1, app, metric
     ORDER BY 1, app, metric
"""
# The busiest routes of the window ($4 = setting max_routes_shown), and how many routes there are in all.
ROUTES_SQL = f"""
    WITH top AS (
        SELECT app, route, count(*) AS total, count(*) OVER () AS routes_total
          FROM acp_shared.web_vital_sample WHERE {_FILTER}
         GROUP BY app, route
         ORDER BY total DESC, app, route
         LIMIT $4
    )
    SELECT s.app, s.route, s.metric, percentile_cont(0.75) WITHIN GROUP (ORDER BY s.value) AS p75, count(*) AS n,
           max(top.routes_total) AS routes_total
      FROM acp_shared.web_vital_sample s
      JOIN top ON top.app = s.app AND top.route = s.route
     WHERE s.received_at >= $1
     GROUP BY s.app, s.route, s.metric
"""


def rating(p75: Optional[float], n: int, limits: dict, min_n: int) -> str:
    """good / needs_improvement / poor against the metric's pair; few under min_n samples. Pure."""
    if p75 is None or n < min_n:
        return "few"
    if p75 <= limits["good"]:
        return "good"
    return "needs_improvement" if p75 <= limits["poor"] else "poor"


def _cell(p75, n, metric, limits, min_n) -> dict:
    value = None if p75 is None else round(float(p75), 4 if metric == "CLS" else 1)
    return {"p75": value, "n": int(n), "rating": rating(value, int(n), limits[metric], min_n)}


def window(days: int, now: Optional[datetime] = None) -> tuple[datetime, datetime]:
    """[start of the UTC day days-1 back, now]: ``days`` whole UTC days including today. Pure."""
    now = now or datetime.now(timezone.utc)
    start = (now - timedelta(days=days - 1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return start, now


async def summary(conn, *, days: int, app: Optional[str] = None, route: Optional[str] = None,
                  now: Optional[datetime] = None) -> dict:
    """The page body: thresholds in force, p75 per app, per app and day, per route over the window."""
    limits = wv.thresholds()
    min_n = wv.min_samples()
    start, end = window(days, now)
    args = (start, app, normalize_route(route) if route else None)
    apps: dict[str, dict] = {}
    for r in await conn.fetch(APPS_SQL, *args):
        a = apps.setdefault(r["app"], {"app": r["app"], "samples": 0, "metrics": {}})
        a["metrics"][r["metric"]] = _cell(r["p75"], r["n"], r["metric"], limits, min_n)
        a["samples"] = max(a["samples"], int(r["n"]))
    daily: dict[tuple[str, str], dict] = {}
    for r in await conn.fetch(DAILY_SQL, *args):
        d = daily.setdefault((r["day"].isoformat(), r["app"]), {"day": r["day"].isoformat(), "app": r["app"],
                                                                 "metrics": {}})
        d["metrics"][r["metric"]] = _cell(r["p75"], r["n"], r["metric"], limits, min_n)
    routes: dict[tuple[str, str], dict] = {}
    limit = wv.max_routes_shown()
    routes_total = 0
    for r in await conn.fetch(ROUTES_SQL, *args, limit):
        routes_total = max(routes_total, int(r["routes_total"] or 0))
        x = routes.setdefault((r["app"], r["route"]), {"app": r["app"], "route": r["route"], "samples": 0,
                                                       "metrics": {}})
        x["metrics"][r["metric"]] = _cell(r["p75"], r["n"], r["metric"], limits, min_n)
        x["samples"] = max(x["samples"], int(r["n"]))
    return {
        "window": {"days": days, "from": start.isoformat(), "to": end.isoformat(), "max_days": wv.retention_days()},
        "filter": {"app": app, "route": args[2]},
        "apps_known": list(APPS),
        "metrics": list(METRICS),
        "thresholds": limits,
        "min_samples": min_n,
        "sample_pct": wv.sample_pct(),
        "apps": sorted(apps.values(), key=lambda a: APPS.index(a["app"])),
        "daily": [daily[k] for k in sorted(daily)],
        "routes": sorted(routes.values(), key=lambda x: (-x["samples"], x["app"], x["route"])),
        "routes_total": routes_total,
        "routes_limit": limit,
    }
