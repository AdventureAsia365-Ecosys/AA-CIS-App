"""AA-1310 — the budget-health strip of Spend and AI gateway: "is spend OK" in one answer.

``GET /admin/ai-gateway/budget-health`` lists every budget with a day or month cap: its period (UTC), spent, cap,
percent and state. No figure and no level is computed here a second time: each line is read through the function that
rings the budget's bell (``shared.notifications``), so the strip and a bell of the same moment show one percent:

  provider / job   ``cost_guard.RunBudget`` (``run_budget_of``: a job's daily cap is the smaller of its row and the
                   provider's), ``alert_pct`` of the row;
  central          ``central_budget.read_spend`` + the row's ``alert_pct`` (one line per capped period);
  connection       ``cost_guard.connection_budgets`` (registry budget, cost policy, the CIS share's month spend);
  tenant           ``cost_guard.tenant_budget_check`` (the budget the gateway enforces for the tenant);
  app              ``ops_checks.APP_SPEND_SQL`` (TripPlanner's daily cap), setting ``cis.ops.app_spend_near_pct``; the
                   partner CRM's daily budget: the spend and the alert level the CRM answers (:func:`_read_crm`);
  app_stage        TripPlanner's daily cap per stage when set, at ``tripplanner.spend.near_cap_pct``;
  copy_refresh     ``t2_follow.read_budget`` and its cap / alert settings.

Why a bell of 84 % met a page that said 0 %: both were right, for two periods. A budget starts again at 00:00 UTC (a
day cap every day, a month cap on the 1st), the pages show the running period only, and the bell named neither its
period nor its budget. So a line also carries its last ``warning`` (figures from the bell's own payload, with the period
they belong to) while that is the running or the previous period, and the bell links to its line (:func:`bell_href`).

States: ``ok`` | ``warning`` (at or over the alert level) | ``reached`` (at or over the cap) | ``no_spend`` (a cap of 0
with nothing spent: spending is switched off, not a problem) | ``off`` (the connection is switched off). Nothing here
stops a call: the caps act where they always did.
"""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable, Optional
from urllib.parse import urlencode

import structlog

from shared import cost_guard, ops_checks, ops_thresholds

logger = structlog.get_logger()

DAY, MONTH = "day", "month"
TIME_ZONE = "UTC"
PAGE = "/admin/ai-gateway"
APP_PROVIDER = "app"
CRM = "crm"
CRM_SOURCE = "crm_budget"
COPY_REFRESH_KEY = "t2_follow/t2_rerun"
# Of the API pool, per request: two open pages must not hold the whole pool.
MAX_CONNECTIONS = 2  # technical-constant: concurrent pool connections of one request
_APP_CHECK = ops_checks.EVENT_TYPE_PREFIX + "llm_spend_alert."
SEVERITY = {"reached": 0, "warning": 1, "ok": 2, "no_spend": 3, "off": 4}
EVENTS = [cost_guard.BUDGET_ALERT_EVENT,
          *(f"{_APP_CHECK}{app}.{level}" for app in ops_checks.APP_SPEND_APPS for level in ("near", "cap"))]

# The bells since $2 (the previous month's start), newest first, and the asked one ($3) however old it is.
WARNINGS_SQL = """
    SELECT id, event_type, payload, created_at
      FROM shared.notifications
     WHERE event_type = ANY($1::text[]) AND (created_at >= $2 OR id = $3::bigint)
     ORDER BY created_at DESC, id DESC
"""
TENANT_NAMES_SQL = "SELECT tenant_id::text AS tenant_id, name FROM shared.tenants WHERE tenant_id = ANY($1::uuid[])"


# ── pure ────────────────────────────────────────────────────────────────────────────────────────────────────────────

def period_start(period: str, at: datetime) -> datetime:
    """The UTC start of the day / month ``at`` is in. Pure."""
    at = at.astimezone(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    return at if period == DAY else at.replace(day=1)


def next_start(period: str, start: datetime) -> datetime:
    """When the period starting at ``start`` ends and its budget starts again. Pure."""
    if period == DAY:
        return start + timedelta(days=1)
    return (start + timedelta(days=32)).replace(day=1)  # technical-constant: any day of the next month


def period_name(period: str, start: datetime) -> str:
    """"2026-11-30" (a day) or "2026-11" (a month); the page words it in its language. Pure."""
    return start.strftime("%Y-%m-%d" if period == DAY else "%Y-%m")


def percent(cap: float, spent: float) -> float:
    """The share of a cap spent, as the bells count it (a cap of 0 with any spend is all spent). Pure."""
    if cap <= 0:
        return 100.0 if spent > 0 else 0.0
    return 100.0 * spent / cap


def line(*, provider: str, scope: str, tier: str, period: str, now: datetime, cap: float, spent: float,
         alert_pct: float, stops: Optional[bool], off: bool = False, **extra: Any) -> dict:
    """One line of the strip. ``key`` = the provider and scope a bell of this budget carries. Pure."""
    pct = percent(cap, spent)
    if off:
        state = "off"
    elif cap <= 0 and spent <= 0:
        state = "no_spend"
    elif pct >= 100:
        state = "reached"
    else:
        state = "warning" if pct >= alert_pct else "ok"
    start = period_start(period, now)
    return {"key": f"{provider}/{scope}", "tier": tier, "provider": provider, "scope": scope, "period": period,
            "period_name": period_name(period, start), "resets_at": next_start(period, start).isoformat(),
            "spent_usd": round(spent, 4), "cap_usd": cap, "used_pct": round(pct, 4), "alert_pct": alert_pct,
            "stops": stops, "state": state, "warning": None, **extra}


def budget_key(event_type: str, payload: Optional[dict]) -> Optional[str]:
    """The line key of a budget bell, None for any other bell. Pure."""
    p = payload or {}
    if event_type.startswith(_APP_CHECK):
        return f"{APP_PROVIDER}/{event_type[len(_APP_CHECK):].rsplit('.', 1)[0]}"
    if event_type == cost_guard.BUDGET_ALERT_EVENT and p.get("provider") and p.get("scope"):
        return f"{p['provider']}/{p['scope']}"
    return None


def bell_href(event_type: str, payload: Optional[dict], notice_id: Optional[int] = None) -> Optional[str]:
    """The page link of a budget bell: AI gateway › Budgets with its line open; None for any other bell. Pure."""
    key = budget_key(event_type, payload)
    if key is None:
        return None
    q = {"tab": "budgets", "budget": key, **({"notice": notice_id} if notice_id else {})}
    return f"{PAGE}?{urlencode(q)}"


def _num(value: Any) -> Optional[float]:
    try:
        return None if value is None else float(value)
    except (TypeError, ValueError):
        return None


def warning_of(row: dict) -> Optional[dict]:
    """The figures of one bell row, from its own payload: the period, spent, cap and percent it rang with. A central
    budget with both a day and a month cap rang for the higher share. Pure."""
    raw = row.get("payload")
    p = json.loads(raw) if isinstance(raw, str) else dict(raw or {})
    key = budget_key(row["event_type"], p)
    if key is None:
        return None
    details = p.get("details") if isinstance(p.get("details"), dict) else {}
    options = [(period, _num(cap), _num(spent)) for period, cap, spent in (
        (DAY, p.get("per_day_usd"), p.get("day_spent_usd")),
        (MONTH, p.get("per_month_usd"), p.get("month_spent_usd")),
        (MONTH, p.get("monthly_budget_usd"), p.get("month_spent_usd")),       # connection
        (MONTH, p.get("monthly_usd"), p.get("month_spent_usd")),              # tenant
        (MONTH, p.get("cap_usd"), p.get("committed_usd")),                    # agency copy refresh
        (DAY, details.get("cap_usd"), details.get("spent_usd")),              # app (ops check)
    )]
    known = [(percent(cap, spent), period, cap, spent) for period, cap, spent in options
             if cap is not None and spent is not None]
    pct, period, cap, spent = max(known, key=lambda x: x[0]) if known else (None, DAY, None, None)
    at = row["created_at"]
    return {"key": key, "id": int(row["id"]), "at": at.isoformat(), "period": period,
            "period_name": period_name(period, period_start(period, at)), "spent_usd": spent, "cap_usd": cap,
            "used_pct": None if pct is None else round(pct, 4), "message": p.get("message") or ""}


def resolve_key(key: Optional[str], keys: set) -> Optional[str]:
    """The line a bell key belongs to: its own, or the provider's day cap when a job without a cap of its own was
    checked against it. Pure."""
    if key is None or key in keys:
        return key
    fallback = f"{key.split('/', 1)[0]}/global"
    return fallback if fallback in keys else None


def attach_warnings(lines: list[dict], warnings: Iterable[dict], *, now: datetime,
                    notice: Optional[int] = None) -> Optional[str]:
    """Put on each line its newest bell of the running or the previous period, and the asked bell whatever its age.
    Returns the key of the asked bell's line. ``warnings``: newest first."""
    by = {(x["key"], x["period"]): x for x in lines}
    keys = {x["key"] for x in lines}
    focus = None
    for w in warnings:
        key = resolve_key(w["key"], keys)
        x = by.get((key, w["period"]))
        asked = notice is not None and w["id"] == notice
        if asked:
            focus = key
        if x is None:
            continue
        this = period_start(x["period"], now)
        previous = period_start(x["period"], this - timedelta(days=1))
        if asked or (x["warning"] is None and w["period_name"] in (x["period_name"],
                                                                    period_name(x["period"], previous))):
            x["warning"] = {k: v for k, v in w.items() if k != "key"} | {
                "running": w["period_name"] == x["period_name"]}
    return focus


# ── reads (one per tier; the figures are the bells' own) ────────────────────────────────────────────────────────────

async def _spend_budgets(conn, now: datetime) -> list[dict]:
    from api.services import ai_gateway

    rows = [dict(r) for r in await conn.fetch(ai_gateway.BUDGET_ROWS_SQL)]
    by: dict[str, dict[str, dict]] = {}
    for r in rows:
        if r["provider"] in cost_guard.PROVIDERS:
            by.setdefault(r["provider"], {})[r["scope"]] = r
    out = []
    for provider, scopes in by.items():
        if all(r["per_day_usd"] is None for r in scopes.values()):
            continue                                                    # per-run caps only: no period to show
        provider_spent = await cost_guard.day_spend(conn, provider)
        for scope, r in scopes.items():
            if r["per_day_usd"] is None:
                continue
            kind = scope[4:] if scope.startswith("job:") else None
            day_scope = cost_guard.day_scope_of(provider, kind) if kind else "provider"
            spent = await cost_guard.kind_day_spend(conn, kind) if day_scope == "kind" else provider_spent
            b = cost_guard.run_budget_of(provider, scope, {k: v for k, v in scopes.items() if k in (scope, "global")},
                                         spent, provider_spent, day_scope=day_scope)
            out.append(line(provider=provider, scope=scope, tier="job" if kind else "provider", period=DAY, now=now,
                            cap=b.per_day_usd, spent=b.day_spent, alert_pct=b.alert_pct, stops=b.day_is_hard))
    return out


async def _central(conn, now: datetime) -> list[dict]:
    from api.services import ai_gateway
    from shared.llm_client import central_budget as cb

    out = []
    for r in await conn.fetch(ai_gateway.CENTRAL_ROWS_SQL):
        row = cb.row_of(json.loads(r["row"]) if isinstance(r["row"], str) else dict(r["row"]))
        if row is None or (row.per_day_usd is None and row.per_month_usd is None):
            continue
        spend = await cb.read_spend(conn, row, now=now)
        for period, cap, spent in ((DAY, row.per_day_usd, spend.day_usd), (MONTH, row.per_month_usd, spend.month_usd)):
            if cap is not None and spent is not None:
                out.append(line(provider=cb.PROVIDER, scope=row.scope, tier="central", period=period, now=now, cap=cap,
                                spent=spent, alert_pct=row.alert_pct, stops=row.hard_stop))
    return out


async def _connections(conn, now: datetime) -> list[dict]:
    from shared.llm_client import connections as registry_reader

    registry = await registry_reader.fetch_connections(conn)
    budgets = await cost_guard.connection_budgets(conn, {k: c.monthly_budget_usd for k, c in registry.items()},
                                                  enabled={k: c.enabled for k, c in registry.items()})
    out = []
    for key, b in budgets.items():
        c = registry[key]
        out.append(line(provider="llm_connection", scope=f"connection:{key}", tier="connection", period=MONTH, now=now,
                        cap=b.monthly_budget_usd, spent=b.month_spent_usd, alert_pct=b.alert_pct, stops=b.hard_stop,
                        off=not b.enabled, connection_key=key, kind=c.kind, label=c.label or key,
                        account_id=c.resolved_account_id() if c.kind == "bedrock" else None))
    return out


async def _tenants(conn, now: datetime) -> list[dict]:
    ids = sorted(await cost_guard.budgeted_tenants(conn) or ())
    names = {r["tenant_id"]: r["name"] for r in await conn.fetch(TENANT_NAMES_SQL, ids)} if ids else {}
    out = []
    for tenant_id in ids:
        b = await cost_guard.tenant_budget_check(conn, tenant_id)
        if b is not None:
            out.append(line(provider="tenant_ai", scope=f"tenant:{tenant_id}", tier="tenant", period=MONTH, now=now,
                            cap=b.monthly_usd, spent=b.month_spent_usd, alert_pct=b.alert_pct, stops=b.stops,
                            label=names.get(tenant_id)))
    return out


def _stops(env: Optional[str]) -> Optional[bool]:
    """Whether an app's daily budget stops its AI in this spend environment; None when the environment is not known."""
    from api.services import spend_rules_view

    return None if env is None else env != spend_rules_view.PROD


async def _apps(conn, now: datetime) -> list[dict]:
    from api.services import spend_rules_view

    near = 100.0 * ops_thresholds.app_spend_near_ratio()
    rows = await conn.fetch(ops_checks.APP_SPEND_SQL, now, list(ops_checks.APP_SPEND_APPS))
    stops = _stops(spend_rules_view.environment(spend_rules_view.TP_ENV_KEY))
    return [line(provider=APP_PROVIDER, scope=r["app"], tier="app", period=DAY, now=now, cap=float(r["cap_usd"]),
                 spent=float(r["spent_usd"] or 0), alert_pct=near, stops=stops,
                 label=ops_checks.APP_SPEND_NAMES.get(r["app"], r["app"])) for r in rows]


async def _app_stages(conn, now: datetime) -> list[dict]:
    """TripPlanner's daily cap per online stage (0 = none, no line), with the spend its card shows."""
    from api.services import platform_apps, spend_rules_view

    near = spend_rules_view.tp_near_ratio()
    if near is None:
        raise ValueError("the TripPlanner cap settings cannot be read")
    caps = {stage: cap for stage, cap in spend_rules_view.tp_stage_caps().items() if cap is not None}
    if not caps:
        return []
    app = platform_apps.APPS["tripplanner"]
    rows = await conn.fetch(platform_apps.TP_SPEND_TODAY_SQL, list(caps), app.llm_app)
    spent = {r["stage"]: float(r["cost_usd"]) for r in rows}
    stops = _stops(spend_rules_view.environment(spend_rules_view.TP_ENV_KEY))
    return [line(provider=APP_PROVIDER, scope=f"{app.id}:{stage}", tier="app_stage", period=DAY, now=now, cap=cap,
                 spent=spent.get(stage, 0.0), alert_pct=100.0 * near, stops=stops, label=app.label)
            for stage, cap in caps.items()]


async def _copy_refresh(conn, now: datetime) -> list[dict]:
    from services.quality import t2_follow

    b = await t2_follow.read_budget(conn, now)
    provider, scope = COPY_REFRESH_KEY.split("/")
    return [line(provider=provider, scope=scope, tier="copy_refresh", period=MONTH, now=now, cap=b.cap_usd,
                 spent=b.committed_usd(0), alert_pct=b.alert_pct, stops=True)]


SOURCES = {"spend_budgets": _spend_budgets, "central_budgets": _central, "llm_connections": _connections,
           "tenant_budgets": _tenants, "app_budgets": _apps, "app_stage_caps": _app_stages,
           "copy_refresh": _copy_refresh}


def _failed(source: str, e: Exception) -> dict:
    """The ``errors`` entry of a source that could not be read (its class only; the log has the text)."""
    logger.warning("budget_health_source_failed", source=source, error=str(e)[:200])
    return {"source": source, "error": type(e).__name__}


async def _read_source(pool, name: str, now: datetime, slots: asyncio.Semaphore) -> tuple[list[dict], Optional[dict]]:
    try:
        async with slots, pool.acquire() as conn:
            return await SOURCES[name](conn, now), None
    except Exception as e:  # noqa: BLE001 — one unreadable source is named, the others still answer
        return [], _failed(name, e)


def crm_spent(body: dict) -> float:
    """The CRM's spend of the asked day. An answer without its rows, or a row without a cost, raises: it is not $0."""
    if not isinstance(body.get("rows"), list):
        raise ValueError("the CRM answer has no rows")
    return sum(float(row["cost_usd"]) for row in body["rows"])


async def _read_crm(pool, now: datetime, authorization: Optional[str],
                    slots: asyncio.Semaphore) -> tuple[list[dict], Optional[dict]]:
    """The partner CRM's daily budget (every agency together). Its calls are in its own ledger and its alert level in
    its own registry, so both are asked of the CRM with the caller's token; no DB connection is held meanwhile."""
    from api.services import platform_apps, spend_rules_view

    try:
        async with slots:
            cap = await pool.fetchval(platform_apps.TP_PROFILE_CAP_SQL, CRM)
        if cap is None:
            return [], None
        today = now.astimezone(timezone.utc).date()
        (body, problem), near, env = await asyncio.gather(
            platform_apps.crm_llm_usage_rows(authorization, today, today),
            spend_rules_view.crm_near_pct(authorization), spend_rules_view.crm_environment(authorization))
        if body is None:
            return [], {"source": CRM_SOURCE, "error": str(problem.get("reason") or problem.get("status"))}
        if near is None:
            return [], {"source": CRM_SOURCE, "error": "alert_level_unreadable"}
        return [line(provider=APP_PROVIDER, scope=CRM, tier="app", period=DAY, now=now, cap=float(cap),
                     spent=crm_spent(body), alert_pct=near, stops=_stops(env),
                     label=platform_apps.APPS[CRM].label)], None
    except Exception as e:  # noqa: BLE001 — see _read_source
        return [], _failed(CRM_SOURCE, e)


async def _read_warnings(pool, now: datetime, notice: Optional[int]) -> list[dict]:
    from api.services.notification_labels import plain_message      # lazy: that module links bells through this one

    since = period_start(MONTH, period_start(MONTH, now) - timedelta(days=1))
    async with pool.acquire() as conn:
        rows = await conn.fetch(WARNINGS_SQL, EVENTS, since, notice)
    return [{**w, "message": plain_message(w["message"])} for w in (warning_of(dict(r)) for r in rows) if w is not None]


async def read(pool, *, budget: Optional[str] = None, notice: Optional[int] = None,
               now: Optional[datetime] = None, authorization: Optional[str] = None) -> dict:
    """The strip (module docstring). ``budget`` / ``notice``: the line and the bell a link asked for (``focus``).
    ``authorization``: the caller's own token, for the CRM. A source that cannot be read is named in ``errors``: its
    budgets are missing, never shown as fine."""
    now = now or datetime.now(timezone.utc)
    slots = asyncio.Semaphore(MAX_CONNECTIONS)
    results = await asyncio.gather(*(_read_source(pool, name, now, slots) for name in SOURCES),
                                   _read_crm(pool, now, authorization, slots))
    lines = [x for got, _ in results for x in got]
    errors = [e for _, e in results if e]
    focus = None
    try:
        focus = attach_warnings(lines, await _read_warnings(pool, now, notice), now=now, notice=notice)
    except Exception as e:  # noqa: BLE001 — see _read_source
        errors.append(_failed("warnings", e))
    lines.sort(key=lambda x: (SEVERITY[x["state"]], -x["used_pct"], x["key"], x["period"]))
    counts = {s: sum(1 for x in lines if x["state"] == s) for s in SEVERITY}
    return {"generated_at": now.isoformat(), "time_zone": TIME_ZONE, "lines": lines, "counts": counts,
            "focus": focus or resolve_key(budget, {x["key"] for x in lines}), "errors": errors}
