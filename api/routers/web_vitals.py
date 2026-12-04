"""AA-1201 (S304, the Web Vitals slice; CIS 522) — the Web Vitals ingest and the admin page Platform › Web Vitals.

  POST /content/web-vitals/v1/samples   PUBLIC: one report of one page view (called by each app's own server route,
                                       never by a browser); rate limited per caller address and app and for all
                                       callers together, size capped, origin checked, sampled, upserted per
                                       page-view metric (api/services/web_vitals.py)
  GET  /admin/platform/web-vitals      the 75th percentile per app, per app and day, per route        ops.read (admin)
       [?days=1..][&app=cis|booking|crm|tripplanner][&route=/path]; days above cis.retention.web_vital_days read as
       that many (the answer's window.days), so a stale link never fails

Ingest answers: 202 {"stored": n, "sampled": bool} (0 when the page view is not in the sample), 413 too_large,
422 <reason>, 403 origin_refused, 429 rate_limited (Retry-After), 503 unavailable. The app server routes always answer
the browser 204 whatever happens here (a refused report must never be a console error of the page).

Rate limit: the key is the caller's address as ``login_throttle.client_ip`` reads it plus the app id. Every app sends
from its own server, so behind it all visitors share one address and the limit (``cis.web_vitals.ingest_requests_per_
minute``) caps one app's whole traffic, like the academy web's verify route (api/routers/learn.py). A second count over
all callers (``cis.web_vitals.ingest_global_per_minute``) bounds what a flood from many addresses can write; a caller
already over its own limit is refused before it uses the shared count. One fixed window per minute in Redis, an
in-process window when Redis is unavailable.

The admin read runs in a read-only transaction with a statement timeout and lists at most
``cis.web_vitals.max_routes_shown`` routes, so a table full of distinct routes cannot make the page slow or unbounded.

The admin router is included in main.py WITHOUT an include prefix: staff_policy reads the route template from
scope["route"].path.
"""
from __future__ import annotations

import time
from typing import Literal, Optional

import asyncpg
import structlog
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from api.core import login_throttle
from api.core.staff_authz import staff_policy
from api.services import web_vitals as wv
from shared import web_vitals_settings as cfg

logger = structlog.get_logger()

public_router = APIRouter(tags=["web-vitals"])
router = APIRouter(prefix="/admin/platform/web-vitals", tags=["admin-platform-web-vitals"],
                   dependencies=[Depends(staff_policy)])


class IngestAnswer(BaseModel):
    """202: how many metric values were stored (0 when the page view is outside the sample)."""
    stored: int
    sampled: bool


class IngestRefusal(BaseModel):
    """403 / 413 / 422 / 429 / 503: a short machine reason (origin_refused, too_large, rate_limited ...)."""
    error: str


NO_STORE = {"Cache-Control": "no-store"}
ACQUIRE_TIMEOUT_S = 5.0  # technical-constant: pool acquire bound, as the other public routes
READ_STATEMENT_TIMEOUT = "10s"  # technical-constant: the admin read, below the 30 s API Gateway timeout
LOCAL_WINDOW_MAX = 10_000  # technical-constant: keys kept by the in-process window before it is reset
_window: dict[str, int] = {}
_DB_DOWN = (asyncpg.PostgresConnectionError, asyncpg.InterfaceError, asyncpg.TooManyConnectionsError,
            asyncpg.UndefinedTableError, OSError, TimeoutError)


def _answer(status: int, body: dict, headers: Optional[dict] = None) -> JSONResponse:
    return JSONResponse(status_code=status, content=body, headers={**NO_STORE, **(headers or {})})


def _local_count(key: str) -> int:
    if len(_window) > LOCAL_WINDOW_MAX:
        _window.clear()
    _window[key] = _window.get(key, 0) + 1
    return _window[key]


async def _count(request: Request, key: str) -> int:
    """Add one to a per-minute counter and return it (Redis, else in process)."""
    redis = getattr(request.app.state, "redis", None)
    if redis is not None:
        try:
            count = await redis.incr(key)
            if count == 1:
                await redis.expire(key, 120)
            if isinstance(count, int) and not isinstance(count, bool):
                return count
        except Exception as exc:  # noqa: BLE001 - fall back to the in-process window
            logger.warning("web_vitals_redis_error", error=type(exc).__name__)
    return _local_count(key)


async def report_count(request: Request, app: str) -> int:
    """This minute's reports from the caller's address for one app."""
    minute = int(time.time() // 60)
    return await _count(request, f"web_vitals:{login_throttle.client_ip(request)}:{app}:{minute}")


async def global_count(request: Request) -> int:
    """This minute's reports from all callers together."""
    return await _count(request, f"web_vitals:all:{int(time.time() // 60)}")


async def _read_capped(request: Request, limit: int) -> Optional[bytes]:
    """The body, or None when it is (or claims to be) larger than ``limit`` bytes."""
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > limit:
        return None
    chunks, size = [], 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > limit:
            return None
        chunks.append(chunk)
    return b"".join(chunks)


def _app_of(request: Request) -> str:
    """The app id the caller names (header X-Web-Vitals-App, set by its server route) for the rate-limit key, before
    the body is read; an unknown value shares one bucket."""
    app = (request.headers.get("x-web-vitals-app") or "").strip().lower()
    return app if app in wv.APPS else "other"


@public_router.post("/content/web-vitals/v1/samples", status_code=202,
                    responses={202: {"model": IngestAnswer},
                               **{c: {"model": IngestRefusal} for c in (403, 413, 422, 429, 503)}},
                    summary="Web Vitals of one page view from an app's server route (public, rate limited, sampled)")
async def ingest_samples(request: Request) -> JSONResponse:
    app = _app_of(request)
    retry = {"Retry-After": str(60 - int(time.time()) % 60)}
    if await report_count(request, app) > cfg.ingest_requests_per_minute():
        logger.info("web_vitals_throttled", app=app, scope="caller")
        return _answer(429, {"error": "rate_limited"}, retry)
    if await global_count(request) > cfg.ingest_global_per_minute():
        logger.info("web_vitals_throttled", app=app, scope="all")
        return _answer(429, {"error": "rate_limited"}, retry)
    body = await _read_capped(request, cfg.max_body_bytes())
    if body is None:
        logger.info("web_vitals_too_large", app=app)
        return _answer(413, {"error": "too_large"})
    try:
        report = wv.parse_report(body, max_metrics=cfg.max_metrics_per_report(),
                                 allowed_hosts=cfg.allowed_origin_hosts())
    except wv.Refused as exc:
        logger.info("web_vitals_refused", app=app, reason=exc.reason)
        return _answer(exc.status, {"error": exc.reason})
    if not wv.sampled(report.nav_id, cfg.sample_pct()):
        return _answer(202, {"stored": 0, "sampled": False})
    pool = getattr(request.app.state, "pool", None)
    if pool is None:
        return _answer(503, {"error": "unavailable"}, {"Retry-After": "5"})
    try:
        async with pool.acquire(timeout=ACQUIRE_TIMEOUT_S) as conn:
            stored = await wv.store(conn, report)
    except _DB_DOWN as exc:
        logger.error("web_vitals_db_unavailable", error=type(exc).__name__)
        return _answer(503, {"error": "unavailable"}, {"Retry-After": "5"})
    return _answer(202, {"stored": stored, "sampled": True})


@router.get("", summary="Web Vitals p75 per app, per app and day, per route, rated with the thresholds in force")
async def get_web_vitals(
    request: Request,
    days: int = Query(7, ge=1, description="whole UTC days including today; above "
                      "cis.retention.web_vital_days it reads as that many (window.days of the answer)"),
    app: Optional[Literal["cis", "booking", "crm", "tripplanner"]] = Query(None, description="one app, or all"),
    route: Optional[str] = Query(None, max_length=2048, description="one route (normalised like the ingest)"),
):
    days = min(days, cfg.retention_days())
    try:
        async with request.app.state.pool.acquire(timeout=ACQUIRE_TIMEOUT_S) as conn:
            async with conn.transaction(readonly=True):
                await conn.execute(f"SET LOCAL statement_timeout = '{READ_STATEMENT_TIMEOUT}'")
                body = await wv.summary(conn, days=days, app=app, route=route)
    except asyncpg.QueryCanceledError:
        logger.warning("web_vitals_summary_timeout", days=days, app=app)
        raise HTTPException(status_code=503, detail="the read took too long; pick fewer days or one app") from None
    return JSONResponse(body, headers={"Cache-Control": "private, no-store"})
