"""AA-804 (UI parts 1 and 2, root ADR 0009) — the read side of the admin "AI providers" page (/admin/ai-gateway).

The reads, all $0 (database only; no provider is called):

- ``read_providers(pool)`` — ``GET /admin/ai-gateway/providers``: one row per paid source.
    * every LLM connection (``shared.llm_provider_connection``): its circuit health (``shared.llm_provider_health``
      through ``api.services.llm_availability.read_connections``), its spend today and this month from
      ``shared.llm_call_log`` (rows whose ``account`` is the connection key, the same attribution as the monthly
      budget, ``shared.cost_guard.connection_budgets``) and its monthly budget state;
    * Jev (TypeSafe): the estimated credit left (``shared.jev_credit.estimate``: top-ups minus logged spend; TypeSafe
      has no balance API), its spend (``llm_call_log`` provider ``typesafe``) and the last 24 h of verdicts
      (``shared.decision_log``: calls, errors, mean latency of uncached calls);
    * DataForSEO: the latest stored balance (``shared.dfs_balance_snapshot``, written by the daily check; never a live
      call) and its spend (``shared.dfs_call_log``);
    * Geoapify: the credits used today (``geo.geocode_call``, the UTC day = Geoapify's credit window) against the
      daily credit limit the geocoder enforces (``GEOAPIFY_DAILY_CREDIT_LIMIT``) and its spend.
  Every row also carries its provider-wide daily cap (``shared.spend_budget``, scope ``global``) with today's spend
  against it. Each source is read on its own: a source that fails gives its rows ``status = unknown`` and an
  ``error`` text, the other rows still show.
  AA-1127 C2: ``totals.llm_month_*`` is platform_cost.ai_spend_by_provider, the Overview's AI month (no DFS/geo/CRM).
- ``trace_job(pool, job_id)`` — ``GET /admin/ai-gateway/trace?job_id=``: every logged paid call of one job, in time
  order, from the four ledgers that carry a job id: ``shared.llm_call_log`` (index ``llm_call_log_job_idx``),
  ``shared.dfs_call_log`` (``idx_dfs_call_log_job``), ``shared.decision_log`` (``decision_log_job_idx``, migration
  319) and ``geo.geocode_call`` (no job index: its read is bounded by the job's run window, ``started_at`` ..
  ``finished_at`` or now; ``started_at`` keeps the first attempt's start, shared/jobs/queue.py). Jev comes only from
  ``decision_log``: its ``typesafe`` rows in ``llm_call_log`` repeat the same calls and cost and are left out.
- ``trace_tour(pool, tour_id)`` — ``GET /admin/ai-gateway/trace?tour_id=`` (AA-804 UI part 3): the same, for every
  job whose payload names the tour (``shared.job.payload ->> 'tour_id'``), the content pieces those jobs wrote
  (``llm_call_log.content_piece_id``) and the ``tour_id`` columns of ``llm_call_log`` and ``dfs_call_log``.
- ``read_budgets(pool)`` — ``GET /admin/ai-gateway/budgets``: every spending cap by tier (provider daily caps and
  job caps from ``shared.spend_budget``, the monthly budget of each LLM connection, the tenant tier still empty),
  today's spend per provider, and a coverage checklist (does every paid source have a cap). AA-1025 A7: the central
  LLM caps (``spend_budget`` provider ``llm``) as their own tier and the coverage per call site.

Since ledger v2 (migration 319, CIS #1201) every attempt has a row with its ``status`` (ok, refused, error,
billed_unusable, truncated), ``error_class`` and ``latency_ms``; older rows have none of them (the trace says so with
the ``rows_before_ledger_v2`` note). The call list of the Calls tab is ``api/services/ai_gateway_calls.py``.

AA-1017 (registry v2, migration 322): Jev, DataForSEO and Geoapify are rows of ``shared.llm_provider_connection``
(kinds typesafe / dataforseo / geoapify). Their provider rows here carry the registry row's key, label, enabled flag,
failure domain, access state and balance source, and their thresholds come from the row (Jev / DataForSEO
``low_balance_usd``, Geoapify ``daily_credit_limit``), with the env / constant default when the row is missing (before
322: the rows of today). The LLM rows are the LLM kinds only (``connections.fetch_connections``).

AA-1025 C1 (S263 gateway plan): every row carries ``stats`` — calls, errors, refused, error % and p50 / p95 latency of
the last 24 h and 7 d (``LLM_STATS_SQL`` / ``DFS_STATS_SQL`` / ``GEO_STATS_SQL``; Jev from its ledger rows with
connection_key ``typesafe``) — with the 24 h figures at the top (``latency_p50_ms``, ``latency_p95_ms``,
``error_pct``). Jev / DataForSEO / Geoapify carry their real switch (``enabled``, ``switchable``: the B1 clients read
it; the page calls PATCH /admin/llm-connections/{key}); Geoapify's "is the configured geocoder" is ``configured``.
Three more rows: **Partner CRM AI** and **Bedrock Guardrails (CRM scrub)** from one crm.ops.v1 ``GET /llm/usage``
read (the CRM's daily rollup, no per-agency access) with the caller's own staff token
(``read_providers(crm_usage_rows=)``; the guard rows are the CRM's stage ``crm_scrub``): spend, and calls / failed calls
over whole UTC days (today, last 7 days; the rollup counts a refusal as a failed call and holds no latency, so the rows
say ``stats_basis = "utc_days"``). The row-level ledger ``GET /llm/calls`` is never read here: it writes an
``ops_read`` event into every agency's access log. And a static **Mapbox** row (TripPlanner maps, free tier, nothing
logged).

AA-1025 B3 / B5: the Jev / DataForSEO / Geoapify rows carry ``circuit`` (their shared circuit,
``shared.provider_health`` through shared/provider_circuit.read_views; open or half-open makes the row "open" unless
it is switched off), and every LLM connection whose ``balance_source`` is ``topups_minus_spend`` (the vendor APIs,
migration 343) carries ``balance`` estimated from the credit ledger (shared/provider_credit.balances: recorded balance
minus the spend logged since), "low" below its ``low_balance_usd``.

AA-1279 part 2: every LLM connection of kind anthropic / openai carries ``vendor_cost``
(services/llm_cost/vendor_status.py): whether its read-only admin cost report is connected (``not_connected`` without a
usage key, which is today's state), the vendor's month-to-date figure next to the ledger's, and the credit left on the
vendor's own figures. Read from the stored reconciliation rows only: a page view never calls a vendor.
"""
from __future__ import annotations

import asyncio
import json
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable, Optional

import asyncpg
import structlog

from api.core.error_ref import log_exception_ref, public_error
from api.services import platform_cost
from shared.llm_client.expected_refusal import EXPECTED_SQL

logger = structlog.get_logger()

# ── shared ──────────────────────────────────────────────────────────────────────────────────────────────────────────

# The LLM connection kinds in the order the page lists them (an unknown kind sorts last).
KIND_ORDER = ("bedrock", "anthropic", "openai", "azure_openai", "mock")
# shared.spend_budget provider of each connection kind (shared/cost_guard.py PROVIDERS); mock has no budget.
BUDGET_PROVIDER_OF_KIND = {"bedrock": "bedrock", "anthropic": "anthropic", "openai": "openai",
                           "azure_openai": "azure_openai"}
WARN_PCT = 80.0
DECISION_WINDOW_HOURS = 24


def day_and_month_start(now: datetime) -> tuple[datetime, datetime]:
    """The UTC midnight and the UTC first of the month of ``now`` (the windows cost_guard uses)."""
    now = now.astimezone(timezone.utc)
    day = now.replace(hour=0, minute=0, second=0, microsecond=0)
    return day, day.replace(day=1)


def budget_provider(provider: Optional[str]) -> Optional[str]:
    """The spend_budget provider a call-log ``provider`` value counts against (cost_guard._DAY_SPEND_SQL rules:
    ``bedrock%`` is bedrock; Jev is logged as ``typesafe``)."""
    if not provider:
        return None
    p = provider.lower()
    if p.startswith("bedrock"):
        return "bedrock"
    if p in ("typesafe", "jev"):
        return "jev"
    return p


def _iso(v: Any) -> Any:
    return v.isoformat() if hasattr(v, "isoformat") else v


def _f(v: Any) -> Optional[float]:
    return None if v is None else round(float(v), 6)


def _pct(used: Optional[float], limit: Optional[float]) -> Optional[float]:
    if used is None or not limit:
        return None
    return round(100.0 * float(used) / float(limit), 1)


async def _guard(source: str, fn: Callable[[], Awaitable[Any]]) -> tuple[Any, Optional[str]]:
    """(result, None), or (None, public error text) when the read raised: one source never breaks the page."""
    try:
        return await fn(), None
    except Exception:  # noqa: BLE001 — logged with a ref; the client gets the generic text
        ref = log_exception_ref("ai_gateway_source_failed", source=source)
        return None, public_error(f"{source} read", ref)


# ── providers ───────────────────────────────────────────────────────────────────────────────────────────────────────

# Month-to-date LLM ledger per (provider, account): today's and the month's spend, the calls and the newest call.
# The created_at index serves the month range ($2 .. $3); $1 is today's UTC midnight.
LEDGER_SQL = """
    SELECT provider, account,
           coalesce(sum(cost_usd) FILTER (WHERE created_at >= $1), 0)::float AS today_usd,
           coalesce(sum(cost_usd), 0)::float AS month_usd,
           count(*)::int AS month_calls,
           max(created_at) AS last_call_at
      FROM shared.llm_call_log
     WHERE created_at >= $2 AND created_at < $3
     GROUP BY provider, account
"""

BUDGETS_SQL = """
    SELECT provider, per_day_usd, hard_stop, alert_pct
      FROM shared.spend_budget
     WHERE scope = 'global'
"""

# AA-1025 D3: the decision_log error texts of a Jev ask that the gateway or the provider refused with nothing answered
# (shared/llm_client/decide.py: the Jev switch, the app profile and the circuit end with the suffix; the daily cap, the
# credit breaker and a 402 are the exact texts). Their llm_call_log row says status refused; the Calls tab says so too.
JEV_REFUSED_SUFFIX = "nothing was sent to the provider"
JEV_REFUSED_ERRORS = ("budget_exceeded", "credit_exhausted", "credit_exhausted (breaker open)")


def jev_verdict_status(r: dict) -> str:
    """decision_log has no status column. AA-1025 D3: an ask refused before an answer (``JEV_REFUSED_*``, or a
    ``skipped`` verdict with a reason: the tenant guard) is ``refused``; another verdict with an error (zone
    ``error`` or an error text) is ``error``; else ``ok``. The SQL twin is ``JEV_STATUS_SQL``. Pure."""
    error = r.get("error")
    if error and (str(error).endswith(JEV_REFUSED_SUFFIX) or error in JEV_REFUSED_ERRORS
                  or r.get("zone") == "skipped"):
        return "refused"
    return "error" if error or r.get("zone") == "error" else "ok"


JEV_STATUS_SQL = (
    "CASE WHEN error IS NOT NULL AND (error LIKE '%" + JEV_REFUSED_SUFFIX + "' OR error IN ("
    + ", ".join(f"'{e}'" for e in JEV_REFUSED_ERRORS) + ") OR zone = 'skipped') THEN 'refused' "
    "WHEN error IS NOT NULL OR zone = 'error' THEN 'error' ELSE 'ok' END")


# S275: errors are the asks that failed at the provider (JEV_STATUS_SQL 'error'); an ask the gateway refused before
# sending (the switch, the cap, the credit breaker, an open circuit) is counted in ``refused``. The 09/11 burst wrote
# 4,997 circuit-open refusals next to 20 real failures: counted as errors they made Jev look 24 % failed.
DECISIONS_SQL = f"""
    SELECT count(*)::int AS calls,
           count(*) FILTER (WHERE {JEV_STATUS_SQL} = 'error')::int AS errors,
           count(*) FILTER (WHERE {JEV_STATUS_SQL} = 'refused')::int AS refused,
           count(*) FILTER (WHERE cached)::int AS cached,
           avg(latency_ms) FILTER (WHERE NOT cached AND latency_ms IS NOT NULL)::float AS mean_latency_ms,
           max(created_at) AS last_at
      FROM shared.decision_log
     WHERE created_at >= $1 AND created_at < $2
"""

DFS_SPEND_SQL = """
    SELECT coalesce(sum(cost_usd) FILTER (WHERE created_at >= $1), 0)::float AS today_usd,
           coalesce(sum(cost_usd), 0)::float AS month_usd,
           count(*)::int AS month_calls,
           count(*) FILTER (WHERE fetched_live)::int AS month_live_calls,
           max(created_at) AS last_call_at
      FROM shared.dfs_call_log
     WHERE created_at >= $2 AND created_at < $3
"""

DFS_BALANCE_SQL = """
    SELECT balance_usd::float AS balance_usd, currency, fetched_at
      FROM shared.dfs_balance_snapshot
     ORDER BY fetched_at DESC
     LIMIT 1
"""

# Credits as the geocoder's daily guard counts them (services/places/store.geocoder_requests_today): rows older than
# migration 255 carry no credits and count one per request.
GEO_SQL = """
    SELECT coalesce(sum(coalesce(credits, requests)) FILTER (WHERE called_at >= $1), 0)::int AS credits_today,
           coalesce(sum(cost_usd) FILTER (WHERE called_at >= $1), 0)::float AS today_usd,
           coalesce(sum(cost_usd), 0)::float AS month_usd,
           coalesce(sum(requests), 0)::int AS month_requests,
           max(called_at) AS last_call_at
      FROM geo.geocode_call
     WHERE provider = $4 AND called_at >= $2 AND called_at < $3
"""


# ── AA-1025 C1: latency and error rate per connection, last 24 h and last 7 days ────────────────────────────────────
# One grouped scan per ledger, both windows in it (FILTER): $1 = now - 24 h, $2 = now - 7 d, $3 = now (the created_at
# indexes serve the 7 d range). ``calls`` = attempts that reached the provider (not refused), ``errors`` = the failed
# ones (error, billed_unusable, truncated), ``refused`` = our own guard or a switch said no (nothing sent; not in the
# error rate). p50 / p95 over the non-refused attempts' latency (percentile_cont ignores NULL).
STATS_WINDOWS = (("24h", "$1"), ("7d", "$2"))
FAILED_STATUSES = ("error", "billed_unusable", "truncated")


def _stats_columns(ts: str, attempt: str, error: str, refused: str, latency: Optional[str],
                   expected: Optional[str] = None) -> str:
    """The select list of one stats query: calls / errors / refused / p50 / p95 per window. ``attempt``, ``error`` and
    ``refused`` are SQL conditions on one row; ``latency`` its latency column (None: the ledger has none). AA-900
    (S271 l11): ``expected`` (the LLM ledger's expected refusal, ``shared/llm_client/expected_refusal.py``) is counted
    as ``expected_refused`` and left out of ``refused``; other ledgers have none (0)."""
    cols = []
    for w, since in STATS_WINDOWS:
        inside = f"{ts} >= {since}"
        cols += [f"count(*) FILTER (WHERE {inside} AND {attempt})::int AS calls_{w}",
                 f"count(*) FILTER (WHERE {inside} AND {error})::int AS errors_{w}"]
        if expected:
            cols += [f"count(*) FILTER (WHERE {inside} AND {refused} AND NOT {expected})::int AS refused_{w}",
                     f"count(*) FILTER (WHERE {inside} AND {expected})::int AS expected_refused_{w}"]
        else:
            cols += [f"count(*) FILTER (WHERE {inside} AND {refused})::int AS refused_{w}"]
        for name, q in (("p50", "0.5"), ("p95", "0.95")):
            cols.append(f"percentile_cont({q}) WITHIN GROUP (ORDER BY {latency}) "
                        f"FILTER (WHERE {inside} AND {attempt})::float AS {name}_{w}" if latency
                        else f"NULL::float AS {name}_{w}")
    return ",\n           ".join(cols)


_FAILED_SQL = "(" + ", ".join(f"'{st}'" for st in FAILED_STATUSES) + ")"

# Every LLM connection and Jev (its rows carry connection_key 'typesafe' since B1); ledger v2 rows only.
LLM_STATS_SQL = f"""
    SELECT coalesce(connection_key, account) AS connection_key,
           {_stats_columns("created_at", "status <> 'refused'", f"status IN {_FAILED_SQL}", "status = 'refused'",
                           "latency_ms", expected=EXPECTED_SQL)}
      FROM shared.llm_call_log
     WHERE created_at >= $2 AND created_at < $3 AND status IS NOT NULL
       AND coalesce(connection_key, account) IS NOT NULL
     GROUP BY 1
"""

# DataForSEO: cache hits made no provider call and are left out.
DFS_STATS_SQL = f"""
    SELECT {_stats_columns("created_at", "status <> 'refused'", "status = 'error'", "status = 'refused'",
                           "latency_ms")}
      FROM shared.dfs_call_log
     WHERE created_at >= $2 AND created_at < $3 AND status IS NOT NULL AND NOT cache_hit
"""

# Geoapify: one row per batch of requests with its failed ones. AA-1025 D3 (migration 346): a batch written since 346
# carries latency_ms (the sum over its requests), so p50 / p95 are of the mean request latency of each batch; older
# batches have none (percentile_cont ignores NULL). Read through to_jsonb so this runs before 346 is applied.
_GEO_PER_REQUEST_MS = ("((to_jsonb(geocode_call) ->> 'latency_ms')::float / nullif(requests, 0))")
GEO_STATS_SQL = f"""
    SELECT coalesce(sum(requests) FILTER (WHERE called_at >= $1), 0)::int AS calls_24h,
           coalesce(sum(coalesce(failed_requests, 0)) FILTER (WHERE called_at >= $1), 0)::int AS errors_24h,
           0 AS refused_24h,
           percentile_cont(0.5) WITHIN GROUP (ORDER BY {_GEO_PER_REQUEST_MS})
               FILTER (WHERE called_at >= $1)::float AS p50_24h,
           percentile_cont(0.95) WITHIN GROUP (ORDER BY {_GEO_PER_REQUEST_MS})
               FILTER (WHERE called_at >= $1)::float AS p95_24h,
           coalesce(sum(requests), 0)::int AS calls_7d,
           coalesce(sum(coalesce(failed_requests, 0)), 0)::int AS errors_7d,
           0 AS refused_7d,
           percentile_cont(0.5) WITHIN GROUP (ORDER BY {_GEO_PER_REQUEST_MS})::float AS p50_7d,
           percentile_cont(0.95) WITHIN GROUP (ORDER BY {_GEO_PER_REQUEST_MS})::float AS p95_7d
      FROM geo.geocode_call
     WHERE provider = $4 AND called_at >= $2 AND called_at < $3
"""


def window_stats(r: Optional[dict], window: str) -> dict:
    """One window of a stats row (None or no call: zeros, null rates). Pure."""
    r = r or {}
    calls = int(r.get(f"calls_{window}") or 0)
    errors = int(r.get(f"errors_{window}") or 0)

    def ms(v: Any) -> Optional[int]:
        return None if v is None else int(round(float(v)))

    out = {"calls": calls, "errors": errors, "refused": int(r.get(f"refused_{window}") or 0),
           # AA-900 (S271 l11): refused rows of a model with no grant yet on an account that answers (not in refused)
           "expected_refused": int(r.get(f"expected_refused_{window}") or 0),
           "error_pct": _pct(errors, calls), "latency_p50_ms": ms(r.get(f"p50_{window}")),
           "latency_p95_ms": ms(r.get(f"p95_{window}"))}
    return out


def with_stats(row: dict, r: Optional[dict]) -> dict:
    """``row`` with ``stats`` (24 h and 7 d) and the 24 h figures at the top (latency_p50_ms, latency_p95_ms,
    error_pct). ``r`` None and the source unreadable is the caller's ``stats_unreadable``. Pure."""
    stats = {w: window_stats(r, w) for w, _ in STATS_WINDOWS}
    day = stats["24h"]
    return {**row, "stats": stats, "latency_p50_ms": day["latency_p50_ms"], "latency_p95_ms": day["latency_p95_ms"],
            "error_pct": day["error_pct"]}


def stats_unreadable(row: dict) -> dict:
    return {**row, "stats": None, "latency_p50_ms": None, "latency_p95_ms": None, "error_pct": None}


async def _read_llm_stats(pool, now: datetime) -> dict[str, dict]:
    """{connection_key: stats row} of every LLM connection and Jev."""
    rows = await _fetch(pool, LLM_STATS_SQL, now - timedelta(hours=24), now - timedelta(days=7), now)
    return {r["connection_key"]: r for r in rows}


# ── AA-1025 C1: the partner CRM's AI path and its guardrail (crm.ops.v1, the caller's own staff token) ─────────────

CRM_GUARD_STAGE = "crm_scrub"            # the CRM's ApplyGuardrail rows (AA-Partner app/privacy/guardrails.py)
CRM_STATS_DAYS = 7                       # the "7 d" window of the CRM rows: today and the six UTC days before it
MAPBOX_USAGE_URL = "https://console.mapbox.com/"
CrmRead = Callable[..., Awaitable[tuple[Optional[dict], dict]]]


def crm_part(stage: Optional[str]) -> str:
    """Which CRM row a rollup stage belongs to: ``guard`` (the scrub's guardrail rows) or ``llm``. Pure."""
    return "guard" if stage == CRM_GUARD_STAGE else "llm"


def _usage_rows(rows: Any):
    """(UTC day text, part, calls, failed calls, cost) of each crm.ops.v1 /llm/usage row that parses. Pure."""
    for r in rows if isinstance(rows, list) else []:
        if not isinstance(r, dict):
            continue
        try:
            cost, calls = float(r.get("cost_usd") or 0), int(r.get("calls") or 0)
            failed = int(r.get("failed_calls") or 0)
        except (TypeError, ValueError):
            continue
        yield str(r.get("day") or "")[:10], crm_part(r.get("stage")), calls, failed, cost


def crm_usage_spend(rows: list, today: datetime) -> dict[str, dict]:
    """{"llm" | "guard": {today, month, calls, last}} over crm.ops.v1 /llm/usage rows (day, stage, calls, cost_usd as
    text); only the days of ``today``'s month count (the read may start earlier for the 7 d window). Rows that do not
    parse are skipped; ``last`` stays None (the rollup has no call time). Pure."""
    out = {p: {"today": 0.0, "month": 0.0, "calls": 0, "last": None} for p in ("llm", "guard")}
    day, month = today.date().isoformat(), today.date().replace(day=1).isoformat()
    for d, part, calls, _failed, cost in _usage_rows(rows):
        if d < month or d > day:
            continue
        acc = out[part]
        acc["month"] += cost
        acc["calls"] += calls
        if d == day:
            acc["today"] += cost
    return out


def crm_usage_stats(rows: list, today: datetime) -> dict[str, dict]:
    """{"llm" | "guard": a stats row like the SQL ones (calls_24h … p95_7d)} over crm.ops.v1 /llm/usage rows, by whole
    UTC days: "24h" is today's UTC day, "7d" today and the six days before. ``errors`` are the rollup's failed calls,
    which include refusals (the rollup does not tell them apart), so ``refused`` is 0; the rollup holds no latency, so
    p50 / p95 are None. Pure."""
    day = today.date()
    first = {"24h": day.isoformat(), "7d": (day - timedelta(days=CRM_STATS_DAYS - 1)).isoformat()}
    out = {p: {f"{k}_{w}": 0 for k in ("calls", "errors", "refused") for w in first}
           | {f"{k}_{w}": None for k in ("p50", "p95") for w in first} for p in ("llm", "guard")}
    for d, part, calls, failed, _cost in _usage_rows(rows):
        for w, start in first.items():
            if start <= d <= day.isoformat():
                out[part][f"calls_{w}"] += calls
                out[part][f"errors_{w}"] += failed
    return out


def crm_problem_reason(problem: Optional[dict]) -> str:
    """Why the CRM could not be asked, as a page reason. Pure."""
    p = problem or {}
    if p.get("reason") == "cognito_session_required":
        return "crm_sign_in_needed"
    if p.get("status") == "refused":
        return "crm_refused"
    return "crm_unreachable"


def crm_status(day: dict, problem: Optional[dict]) -> tuple[str, Optional[str]]:
    """Status of a CRM row from its figures of today (UTC): unknown with a reason when the CRM could not be read;
    Degraded when most attempts failed; OK with calls; no call = unknown without a reason ("No recent calls"). Pure."""
    if problem is not None:
        return "unknown", crm_problem_reason(problem)
    calls, errors = day.get("calls") or 0, day.get("errors") or 0
    if calls and errors * 2 > calls:
        return "degraded", "most_calls_failed"
    return ("ok", None) if calls else ("unknown", None)


def crm_row(part: str, spend: Optional[dict], stats: Optional[dict], problem: Optional[dict], *,
            registry=None) -> dict:
    """The Partner CRM AI row (``part`` llm) or the Bedrock Guardrails row (``part`` guard). ``spend`` / ``stats``:
    this part of crm_usage_spend / crm_usage_stats (None when unread); ``problem``: why the CRM could not be read.
    ``registry``: the bedrock-guardrails connection row (guard only) for its facts. Pure."""
    guard = part == "guard"
    base = {
        "key": "guardrails" if guard else "crm:llm", "group": "guard" if guard else "llm",
        "provider": "bedrock_guardrails" if guard else "crm",
        "label": "Bedrock Guardrails (CRM scrub)" if guard else "Partner CRM AI",
        "connection_key": None, "account_id": None, "enabled": True, "data_scope": "aws_only",
        "health": None, "monthly_budget": None, "daily_cap": None, "balance": None, "credits": None, "error": None,
        "app": "crm", "switch": "crm_settings", "switchable": False, "stats_basis": "utc_days",
        "spend": None if spend is None else _spend(spend["today"], spend["month"], spend["calls"], spend["last"]),
    }
    row = with_stats(base, stats) if stats is not None else stats_unreadable(base)
    row["status"], row["status_reason"] = crm_status(row["stats"]["24h"] if row["stats"] else {}, problem)
    if guard:
        view = registry_view(registry)
        # the CRM's client reads its own settings (SCRUB_GUARDRAIL_*), not the registry switch: keep the row "in use"
        row |= {k: v for k, v in view.items() if k not in ("enabled", "switchable", "label")}
        row["from_registry"] = bool(view)
    return row


async def _read_crm(now: datetime, crm_usage_rows: Optional[CrmRead]) -> dict:
    """The CRM's daily usage rollup from the earlier of the month start and six days ago, to today: one aggregate read
    (crm.ops.v1 GET /llm/usage, no per-agency access, no audit write in the CRM). Never raises: a read that cannot be
    made gives ``problem``."""
    if crm_usage_rows is None:
        return {"usage": None, "problem": {"status": "unavailable", "reason": "not_asked"}}
    day, month = day_and_month_start(now)
    start = min(month.date(), day.date() - timedelta(days=CRM_STATS_DAYS - 1))
    usage, problem = await crm_usage_rows(start, day.date())
    if usage is None:
        return {"usage": None, "problem": problem or {"status": "error"}}
    return {"usage": usage.get("rows"), "problem": None}


def crm_rows(crm: dict, now: datetime, registry_guard=None) -> list[dict]:
    """The two CRM rows (Partner CRM AI, Bedrock Guardrails) from a _read_crm result. Pure."""
    if crm.get("problem") is not None:
        return [crm_row("llm", None, None, crm["problem"]),
                crm_row("guard", None, None, crm["problem"], registry=registry_guard)]
    day, _ = day_and_month_start(now)
    usage = crm.get("usage") or []
    spend, stats = crm_usage_spend(usage, day), crm_usage_stats(usage, day)
    return [crm_row("llm", spend["llm"], stats["llm"], None),
            crm_row("guard", spend["guard"], stats["guard"], None, registry=registry_guard)]


def mapbox_row() -> dict:
    """TripPlanner's Mapbox maps (T-13): a static row. The free tier covers it and nothing is logged, so it has no
    spend, status ``untracked`` (never "Need a look") and a link to the Mapbox console for usage. Pure."""
    return {"key": "mapbox", "group": "data", "provider": "mapbox", "label": "Mapbox (TripPlanner maps)",
            "connection_key": None, "account_id": None, "enabled": True, "data_scope": "vendor_direct",
            "status": "untracked", "status_reason": "free_tier_not_logged", "health": None, "spend": None,
            "monthly_budget": None, "daily_cap": None, "balance": None, "credits": None, "error": None,
            "app": "tripplanner", "switchable": False, "usage_url": MAPBOX_USAGE_URL,
            "stats": None, "latency_p50_ms": None, "latency_p95_ms": None, "error_pct": None}


def _spend(today: float = 0.0, month: float = 0.0, calls: int = 0, last: Any = None) -> dict:
    return {"today_usd": _f(today) or 0.0, "month_usd": _f(month) or 0.0, "month_calls": int(calls or 0),
            "last_call_at": _iso(last)}


def daily_cap(provider: Optional[str], budgets: Optional[dict], spent_today: dict) -> Optional[dict]:
    """The provider-wide daily cap of ``provider`` (spend_budget scope global) with today's spend against it; None when
    the provider has no row or the row has no daily figure. Pure."""
    if not provider or not budgets or provider not in budgets:
        return None
    b = budgets[provider]
    cap = b.get("per_day_usd")
    if cap is None:
        return None
    spent = float(spent_today.get(provider, 0.0))
    pct = _pct(spent, cap)
    return {"budget_provider": provider, "per_day_usd": float(cap), "spent_today_usd": round(spent, 4),
            "used_pct": pct, "hard_stop": bool(b.get("hard_stop")), "alert_pct": b.get("alert_pct"),
            "state": "cap_reached" if pct is not None and pct >= 100 else
                     ("alert" if pct is not None and b.get("alert_pct") and pct >= float(b["alert_pct"]) else "ok")}


def ledger_by_account(rows: list[dict]) -> dict[str, dict]:
    """{account: spend} over the ledger rows, Jev rows left out (they are the Jev row's). Pure."""
    out: dict[str, dict] = {}
    for r in rows:
        if budget_provider(r.get("provider")) == "jev" or not r.get("account"):
            continue
        acc = out.setdefault(r["account"], {"today": 0.0, "month": 0.0, "calls": 0, "last": None})
        _add(acc, r)
    return out


def ledger_by_budget_provider(rows: list[dict]) -> dict[str, dict]:
    """{spend_budget provider: spend} over the ledger rows. Pure."""
    out: dict[str, dict] = {}
    for r in rows:
        p = budget_provider(r.get("provider")) or "unknown"
        _add(out.setdefault(p, {"today": 0.0, "month": 0.0, "calls": 0, "last": None}), r)
    return out


def _add(acc: dict, r: dict) -> None:
    acc["today"] += float(r.get("today_usd") or 0.0)
    acc["month"] += float(r.get("month_usd") or 0.0)
    acc["calls"] += int(r.get("month_calls") or 0)
    last = r.get("last_call_at")
    if last is not None and (acc["last"] is None or last > acc["last"]):
        acc["last"] = last


def llm_rows(connections: list[dict], health: dict[str, dict], by_account: dict[str, dict],
             budgets_month: dict[str, dict], budgets: Optional[dict], spent_today: dict) -> list[dict]:
    """One row per LLM connection. ``connections``: {connection_key, kind, label, enabled, data_scope, account_id};
    ``health``: llm_availability.build_connections entries by key; ``budgets_month``: ConnectionBudget summaries by
    key. Pure (unit-tested)."""
    rows = []
    for c in connections:
        key = c["connection_key"]
        h = health.get(key)
        spend = by_account.get(key, {})
        status = (h or {}).get("status") or ("disabled" if not c.get("enabled") else "unknown")
        monthly = budgets_month.get(key)
        reason = None
        if status == "open":
            reason = "circuit_open"
        elif monthly and monthly.get("state") == "stopped":
            status, reason = "cap_reached", "monthly_budget_reached"
        rows.append({
            "key": f"llm:{key}", "group": "llm", "provider": c.get("kind"), "label": c.get("label") or key,
            "connection_key": key, "account_id": c.get("account_id"), "enabled": bool(c.get("enabled")),
            "data_scope": c.get("data_scope"), "status": status, "status_reason": reason,
            "health": None if h is None else {
                "last_ok_at": h.get("last_ok_at"), "last_error_at": h.get("last_error_at"),
                "last_error_class": h.get("last_error_class"), "open_models": h.get("open_models", 0),
                "models": len(h.get("models") or []),
                "failing_models": sum(1 for m in (h.get("models") or [])
                                      if m.get("consecutive_failures") and not m.get("expected_refusal")),
                # AA-900 (S271 l11): models with no access yet on an account that answers (expected, not failing)
                "known_refused_models": len(h.get("known_refused_models") or [])},
            "spend": _spend(spend.get("today", 0.0), spend.get("month", 0.0), spend.get("calls", 0),
                            spend.get("last")),
            "monthly_budget": monthly,
            "daily_cap": daily_cap(BUDGET_PROVIDER_OF_KIND.get(c.get("kind") or ""), budgets, spent_today),
            "balance": None, "credits": None, "error": None,
        })
    order = {k: i for i, k in enumerate(KIND_ORDER)}
    rows.sort(key=lambda r: (not r["enabled"], order.get(r["provider"] or "", len(order)),
                             -r["spend"]["month_usd"], r["connection_key"]))
    return rows


def jev_status(estimated_left: Optional[float], threshold: float) -> tuple[str, Optional[str]]:
    if estimated_left is None:
        return "unknown", "no_topup_recorded"
    if estimated_left <= 0:
        return "cap_reached", "credit_used_up"
    if estimated_left < threshold:
        return "low", "below_threshold"
    return "ok", None


def jev_row(estimate: dict, threshold: float, spend: dict, decisions: Optional[dict], budgets: Optional[dict],
            spent_today: dict) -> dict:
    """The Jev row. ``estimate``: shared.jev_credit.estimate(); ``spend``: the ledger 'jev' entry. Pure."""
    left = estimate.get("estimated_left_usd")
    status, reason = jev_status(left, threshold)
    health = None
    if decisions is not None:
        calls = int(decisions.get("calls") or 0)
        errors = int(decisions.get("errors") or 0)
        health = {"window_hours": DECISION_WINDOW_HOURS, "calls": calls, "errors": errors,
                  "error_pct": _pct(errors, calls), "refused": int(decisions.get("refused") or 0),
                  "cached": int(decisions.get("cached") or 0),
                  "mean_latency_ms": None if decisions.get("mean_latency_ms") is None
                  else round(float(decisions["mean_latency_ms"])),
                  "last_at": _iso(decisions.get("last_at"))}
        if status == "ok" and calls and errors * 2 > calls:
            status, reason = "degraded", "most_calls_failed"
    return {
        "key": "jev", "group": "decide", "provider": "typesafe", "label": "Jev (TypeSafe decisions)",
        "connection_key": None, "account_id": None, "enabled": True, "data_scope": "vendor_direct",
        "status": status, "status_reason": reason, "health": health,
        "spend": _spend(spend.get("today", 0.0), spend.get("month", 0.0), spend.get("calls", 0), spend.get("last")),
        "monthly_budget": None, "daily_cap": daily_cap("jev", budgets, spent_today),
        "balance": {"usd": left, "estimated": True, "threshold_usd": threshold,
                    "below_threshold": left is not None and left < threshold,
                    "as_of": None, "source": "topups_minus_logged_spend",
                    "topped_up_usd": estimate.get("total_topped_up_usd"),
                    "since": estimate.get("first_topup_on")},
        "credits": None, "error": None,
    }


def dfs_row(balance: Optional[dict], threshold: float, spend: dict, budgets: Optional[dict],
            spent_today: dict) -> dict:
    """The DataForSEO row. ``balance``: the newest snapshot row or None. Pure."""
    usd = None if not balance else balance.get("balance_usd")
    below = usd is not None and float(usd) < threshold
    status, reason = ("unknown", "no_balance_snapshot") if usd is None else (
        ("low", "below_threshold") if below else ("ok", None))
    return {
        "key": "dataforseo", "group": "data", "provider": "dataforseo", "label": "DataForSEO",
        "connection_key": None, "account_id": None, "enabled": True, "data_scope": "vendor_direct",
        "status": status, "status_reason": reason, "health": None,
        "spend": _spend(spend.get("today_usd", 0.0), spend.get("month_usd", 0.0), spend.get("month_calls", 0),
                        spend.get("last_call_at")),
        "monthly_budget": None, "daily_cap": daily_cap("dfs", budgets, spent_today),
        "balance": {"usd": None if usd is None else round(float(usd), 4), "estimated": False,
                    "threshold_usd": threshold, "below_threshold": below,
                    "as_of": _iso((balance or {}).get("fetched_at")), "source": "daily_balance_check",
                    "currency": (balance or {}).get("currency")},
        "credits": None, "error": None,
        "live_calls_month": int(spend.get("month_live_calls") or 0),
    }


def geo_row(configured: bool, geo: dict, daily_limit: int, budgets: Optional[dict], spent_today: dict) -> dict:
    """The Geoapify row. ``configured``: the place pipeline's geocoder is Geoapify (GEOCODER_PROVIDER). Pure."""
    used = int(geo.get("credits_today") or 0)
    pct = _pct(used, daily_limit)
    if not configured:
        status, reason = "disabled", "not_the_configured_geocoder"
    elif pct is not None and pct >= 100:
        status, reason = "cap_reached", "daily_credits_used"
    elif pct is not None and pct >= WARN_PCT:
        status, reason = "low", "daily_credits_low"
    else:
        status, reason = "ok", None
    # AA-1025 C1: ``enabled`` is the provider switch (the registry row, laid over by _with_registry); whether the place
    # pipeline uses Geoapify at all is ``configured``.
    return {
        "key": "geoapify", "group": "data", "provider": "geoapify", "label": "Geoapify (geocoder)",
        "connection_key": None, "account_id": None, "enabled": True, "configured": configured,
        "data_scope": "vendor_direct",
        "status": status, "status_reason": reason, "health": None,
        "spend": _spend(geo.get("today_usd", 0.0), geo.get("month_usd", 0.0), geo.get("month_requests", 0),
                        geo.get("last_call_at")),
        "monthly_budget": None, "daily_cap": daily_cap("geocoder", budgets, spent_today),
        "balance": None,
        "credits": {"used_today": used, "daily_limit": daily_limit, "used_pct": pct, "window": "UTC day"},
        "error": None,
    }


def failed_row(key: str, group: str, provider: str, label: str, error: str) -> dict:
    return {"key": key, "group": group, "provider": provider, "label": label, "connection_key": None,
            "account_id": None, "enabled": True, "data_scope": None, "status": "unknown",
            "status_reason": "source_unreadable", "health": None, "spend": None, "monthly_budget": None,
            "daily_cap": None, "balance": None, "credits": None, "error": error}


async def _fetch(pool, sql: str, *args) -> list[dict]:
    return [dict(r) for r in await pool.fetch(sql, *args)]


async def _fetchrow(pool, sql: str, *args) -> Optional[dict]:
    r = await pool.fetchrow(sql, *args)
    return dict(r) if r is not None else None


async def _read_connections(pool, now: datetime) -> dict:
    """The connection registry, its health and its monthly budgets (one pooled connection). AA-1017: the LLM kinds
    become ``connections``; the decide / data rows (typesafe, dataforseo, geoapify) ``providers`` by key."""
    from api.services import llm_availability
    from shared import cost_guard
    from shared.llm_client import connections as conn_registry

    async with pool.acquire() as conn:
        everything = await conn_registry.fetch_connections(conn, llm_only=False)
        registry = {k: c for k, c in everything.items() if c.is_llm}
        _, health = await llm_availability.read_connections(conn, now=now)
        monthly = await cost_guard.connection_budgets(
            conn, {k: c.monthly_budget_usd for k, c in registry.items()})
    rows = [{"connection_key": c.connection_key, "kind": c.kind, "label": c.label, "enabled": c.enabled,
             "data_scope": c.data_scope,
             "account_id": c.resolved_account_id() if c.kind == "bedrock" else None}
            for c in registry.values()]
    return {"connections": rows, "health": {h["connection_key"]: h for h in health},
            "monthly": {k: b.summary() for k, b in monthly.items()},
            "providers": {k: c for k, c in everything.items() if not c.is_llm}}


def registry_view(row) -> dict:
    """AA-1017: the registry facts of a decide / data / guard provider row (a connections.ProviderConnection), or {}
    when the registry has no row for it (the page then shows today's fixed row). AA-1025 C1: ``switchable`` = its
    client reads the row's ``enabled`` (connections.PROVIDER_SWITCH_KINDS), so the page offers the switch. Pure."""
    from shared.llm_client.connections import PROVIDER_SWITCH_KINDS

    if row is None:
        return {}
    return {"connection_key": row.connection_key, "label": row.label, "enabled": bool(row.enabled),
            "data_scope": row.data_scope, "failure_domain": row.failure_domain, "access_state": row.access_state,
            "last_probe_at": row.last_probe_at, "balance_source": row.balance_source,
            "switchable": row.kind in PROVIDER_SWITCH_KINDS, "from_registry": True}


def _with_registry(provider: dict, row) -> dict:
    """``provider`` (a jev / dfs / geo row) with the registry row's facts laid over it. AA-1025 C1: ``enabled`` is the
    row's switch for all three (B1: each client reads it); switched off wins over the row's own status, except a
    failed read (unknown with source_unreadable keeps its reason)."""
    view = registry_view(row)
    if not view:
        return {**provider, "from_registry": False, "switchable": False}
    out = {**provider, **view}
    if not out["enabled"] and out.get("status_reason") != "source_unreadable":
        out["status"], out["status_reason"] = "disabled", "switched_off_in_registry"
    return out


def with_circuit(row: dict, circuit: Optional[dict]) -> dict:
    """AA-1025 B3: a Jev / DataForSEO / Geoapify row with its shared circuit (shared/provider_circuit.view; None = no
    row = closed). An open or half-open circuit makes the row "open" (reason circuit_open) unless it is switched off
    or unreadable (Off wins: nothing is sent either way). Pure."""
    out = {**row, "circuit": circuit}
    if circuit and circuit.get("state") in ("open", "half_open") and out.get("status") != "disabled" \
            and out.get("status_reason") != "source_unreadable":
        out["status"], out["status_reason"] = "open", "circuit_open"
    return out


def with_credit(row: dict, balance: Optional[dict]) -> dict:
    """AA-1025 B5: an LLM connection row with its estimated balance from the credit ledger (shared/provider_credit;
    only for a topups_minus_spend connection). Below the threshold an OK row becomes "low" (reason below_threshold);
    nothing left becomes "cap_reached" (credit_used_up), like the Jev row. Pure."""
    if balance is None:
        return row
    out = {**row, "balance": balance}
    left = balance.get("usd")
    if out.get("status") in ("ok", "no_recent_calls", "unknown") and left is not None:
        if left <= 0:
            out["status"], out["status_reason"] = "cap_reached", "credit_used_up"
        elif balance.get("below_threshold"):
            out["status"], out["status_reason"] = "low", "below_threshold"
    return out


async def _read_circuits(pool, now: datetime) -> dict:
    from shared import provider_circuit

    return await provider_circuit.read_views(pool, now)


async def _read_credit(pool) -> dict:
    from shared import provider_credit

    return await provider_credit.balances(pool)


async def _read_vendor_costs(pool, now: datetime) -> dict:
    from services.llm_cost import vendor_status

    return await vendor_status.read(pool, now)


def with_vendor_cost(row: dict, vendor_cost: Optional[dict]) -> dict:
    """AA-1279: an LLM connection row with what its vendor's cost report says (None: not a vendor connection). Pure."""
    return row if vendor_cost is None else {**row, "vendor_cost": vendor_cost}


async def _read_budgets(pool) -> dict:
    return {r["provider"]: r for r in await _fetch(pool, BUDGETS_SQL)}


async def _read_jev(pool, now: datetime) -> dict:
    from shared import jev_credit

    estimate = await jev_credit.estimate(pool)
    decisions = await _fetchrow(pool, DECISIONS_SQL, now - timedelta(hours=DECISION_WINDOW_HOURS), now)
    return {"estimate": estimate, "decisions": decisions, "threshold": await jev_credit.low_credit_threshold(pool)}


async def dfs_threshold(pool) -> float:
    """AA-1017: the DataForSEO row's low_balance_usd, else the env / $10 default (the daily check's own value)."""
    from api.routers.admin_llm_ops import dfs_balance_threshold

    return await dfs_balance_threshold(pool)


async def geo_settings(pool) -> tuple[bool, int]:
    """(Geoapify is the configured geocoder, its daily credit limit) — the values the geocoder itself enforces
    (AA-1017: the limit from the Geoapify connection row, else env / 2500)."""
    from services.places import geocoder

    limit = await geocoder.refresh_daily_credit_limit(pool)
    return geocoder.provider_name() == "geoapify", limit


async def read_providers(pool, *, now: Optional[datetime] = None, crm_usage_rows: Optional[CrmRead] = None) -> dict:
    """``GET /admin/ai-gateway/providers`` (see the module docstring). AA-1025 C1: ``crm_usage_rows(start, end)`` is the
    crm.ops.v1 GET /llm/usage read bound to the caller's token (None: the CRM rows say it was not asked)."""
    now = now or datetime.now(timezone.utc)
    day, month = day_and_month_start(now)
    d24, d7 = now - timedelta(hours=24), now - timedelta(days=7)
    results = await asyncio.gather(
        _guard("LLM connections", lambda: _read_connections(pool, now)),
        _guard("LLM ledger", lambda: _fetch(pool, LEDGER_SQL, day, month, now)),
        _guard("Spend budgets", lambda: _read_budgets(pool)),
        _guard("Jev credit", lambda: _read_jev(pool, now)),
        _guard("DataForSEO", lambda: asyncio.gather(_fetchrow(pool, DFS_BALANCE_SQL),
                                                    _fetchrow(pool, DFS_SPEND_SQL, day, month, now))),
        _guard("Geoapify", lambda: _fetchrow(pool, GEO_SQL, day, month, now, "geoapify")),
        _guard("LLM call stats", lambda: _read_llm_stats(pool, now)),
        _guard("DataForSEO call stats", lambda: _fetchrow(pool, DFS_STATS_SQL, d24, d7, now)),
        _guard("Geoapify call stats", lambda: _fetchrow(pool, GEO_STATS_SQL, d24, d7, now, "geoapify")),
        _guard("CRM", lambda: _read_crm(now, crm_usage_rows)),
        _guard("Provider circuits", lambda: _read_circuits(pool, now)),
        _guard("Provider credit", lambda: _read_credit(pool)),
        _guard("AI spend", lambda: platform_cost.ai_spend_by_provider(pool, None, now)),
        _guard("Vendor cost reports", lambda: _read_vendor_costs(pool, now)),
    )
    (conns, conns_err), (ledger, ledger_err), (budgets, budgets_err), (jev, jev_err), (dfs, dfs_err), \
        (geo, geo_err), (llm_stats, llm_stats_err), (dfs_stats, dfs_stats_err), (geo_stats, geo_stats_err), \
        (crm, crm_err), (circuits, circuits_err), (credit, credit_err), (ai_spend, ai_spend_err), \
        (vendor_costs, vendor_costs_err) = results
    errors = [{"source": s, "error": e} for s, e in (
        ("llm_connections", conns_err), ("llm_ledger", ledger_err), ("spend_budgets", budgets_err),
        ("jev", jev_err), ("dataforseo", dfs_err), ("geoapify", geo_err), ("llm_stats", llm_stats_err),
        ("dataforseo_stats", dfs_stats_err), ("geoapify_stats", geo_stats_err), ("crm", crm_err),
        ("provider_circuits", circuits_err), ("provider_credit", credit_err), ("ai_spend", ai_spend_err),
        ("vendor_cost", vendor_costs_err)) if e]

    ledger = ledger or []
    by_account = ledger_by_account(ledger)
    by_provider = ledger_by_budget_provider(ledger)
    dfs_balance, dfs_spend = dfs if dfs else (None, None)
    spent_today = {p: v["today"] for p, v in by_provider.items()}
    if dfs_spend:
        spent_today["dfs"] = float(dfs_spend.get("today_usd") or 0.0)
    if geo:
        spent_today["geocoder"] = float(geo.get("today_usd") or 0.0)

    def stats_of(row: dict, r: Optional[dict], unreadable: Optional[str]) -> dict:
        return stats_unreadable(row) if unreadable else with_stats(row, r)

    llm_stats = llm_stats or {}
    registry_rows = (conns or {}).get("providers") or {}
    providers: list[dict] = []
    if conns is not None:
        providers += llm_rows(conns["connections"], conns["health"], by_account if ledger_err is None else {},
                              conns["monthly"], budgets, spent_today)
        if ledger_err:
            for r in providers:
                r["spend"], r["error"] = None, ledger_err
        providers = [stats_of(r, llm_stats.get(r["connection_key"]), llm_stats_err) for r in providers]
        providers = [with_credit(r, (credit or {}).get(r["connection_key"])) for r in providers]
        providers = [with_vendor_cost(r, (vendor_costs or {}).get(r["connection_key"])) for r in providers]
    else:
        providers.append(stats_unreadable(failed_row("llm", "llm", "llm", "LLM connections", conns_err)))
    if jev is not None:
        row = jev_row(jev["estimate"], jev["threshold"], by_provider.get("jev", {}), jev["decisions"], budgets,
                      spent_today)
        if ledger_err:
            row["spend"], row["error"] = None, ledger_err
    else:
        row = failed_row("jev", "decide", "typesafe", "Jev (TypeSafe decisions)", jev_err)
    jev_out = with_circuit(_with_registry(row, registry_rows.get("typesafe")), (circuits or {}).get("typesafe"))
    if dfs is not None:
        row = dfs_row(dfs_balance, await dfs_threshold(pool), dfs_spend or {}, budgets, spent_today)
    else:
        row = failed_row("dataforseo", "data", "dataforseo", "DataForSEO", dfs_err)
    dfs_out = with_circuit(_with_registry(row, registry_rows.get("dataforseo")), (circuits or {}).get("dataforseo"))
    if geo is not None:
        configured, limit = await geo_settings(pool)
        row = geo_row(configured, geo, limit, budgets, spent_today)
    else:
        row = failed_row("geoapify", "data", "geoapify", "Geoapify (geocoder)", geo_err)
    geo_out = with_circuit(_with_registry(row, registry_rows.get("geoapify")), (circuits or {}).get("geoapify"))

    # CRM (partner app): its AI path joins the LLM section, its guardrail gets its own row (AA-1025 C1).
    crm_llm, crm_guard = crm_rows(crm or {"problem": {"status": "error"}}, now, registry_rows.get("bedrock-guardrails"))
    providers += [crm_llm, stats_of(jev_out, llm_stats.get(jev_out.get("connection_key") or "typesafe"), llm_stats_err),
                  stats_of(dfs_out, dfs_stats, dfs_stats_err), stats_of(geo_out, geo_stats, geo_stats_err),
                  mapbox_row(), crm_guard]

    # LLM spend whose account names no connection (older rows from before the S6 connection keys, an unknown key):
    # shown apart so the page's totals match the ledger.
    known = {c["connection_key"] for c in (conns or {}).get("connections", [])}
    other = {"today": 0.0, "month": 0.0, "calls": 0, "last": None}
    for r in ledger:
        if budget_provider(r.get("provider")) != "jev" and r.get("account") not in known:
            _add(other, r)
    unattributed = None if conns is None or ledger_err else _spend(other["today"], other["month"], other["calls"],
                                                                   other["last"])
    spends = [p["spend"] for p in providers if p.get("spend")] + ([unattributed] if unattributed else [])
    return {
        "generated_at": now.isoformat(), "day_start": day.isoformat(), "month_start": month.isoformat(),
        "providers": providers, "unattributed_llm": unattributed,
        "totals": {"today_usd": round(sum(s["today_usd"] for s in spends), 4),
                   "month_usd": round(sum(s["month_usd"] for s in spends), 4),
                   "llm_month_usd": ai_spend["total_usd"] if ai_spend else None,
                   "llm_month_by_family": ai_spend["by_provider"] if ai_spend else None},
        "errors": errors,
    }


# ── trace ───────────────────────────────────────────────────────────────────────────────────────────────────────────

TRACE_LIMIT = 500
TRACE_WINDOW_SLACK = timedelta(minutes=1)
ERROR_CHARS = 300
SOURCES = ("llm", "jev", "dfs", "geocoder")
# A tour trace reads the jobs whose payload names the tour, newest first, at most this many.
TOUR_JOBS_LIMIT = 200

TRACE_JOB_SQL = """
    SELECT id::text AS id, kind, status, created_at, started_at, finished_at, cost_usd::float AS cost_usd,
           payload ->> 'tour_id' AS tour_id, parent_job_id::text AS parent_job_id
      FROM shared.job
     WHERE id = $1::uuid
"""

# AA-804 UI part 3: the jobs of one tour (shared.job.payload ->> 'tour_id'). No index on the payload key; the table
# is small (a few thousand rows) and the read is one sequential scan.
TOUR_JOBS_SQL = """
    SELECT id::text AS id, kind, status, created_at, started_at, finished_at, cost_usd::float AS cost_usd,
           count(*) OVER () AS total_n
      FROM shared.job
     WHERE payload ->> 'tour_id' = $1
     ORDER BY created_at DESC, id DESC
     LIMIT $2
"""

# The columns of one event per ledger (ledger v2 columns from migration 319). count(*) / sum() OVER () are taken
# before LIMIT, so the totals cover every matching row. A Jev call writes both a ``typesafe`` llm_call_log row and one
# decision_log row per question (its share of the cost) under the same job (shared/llm_client/decide.py): the trace
# shows Jev only from decision_log, so the call is listed once and counted once.
_LLM_COLS = """created_at AS at, stage, role, model, provider, account, connection_key, job_id::text AS job_id,
           tour_id::text AS tour_id, tokens_in, tokens_out, cache_read_tokens, cache_write_tokens,
           cost_usd::float AS cost_usd, stop_reason, fallback_used, pricing_mode, status, error_class, latency_ms,
           attempt_no, coalesce(app, quality_signal ->> 'app', 'cis') AS app,
           quality_signal ->> 'route_trace' AS route_trace,
           coalesce(is_shadow, coalesce(quality_signal ->> 'shadow', '') = 'true') AS shadow,
           """ + EXPECTED_SQL + """ AS expected_refusal"""
_DFS_COLS = """created_at AS at, endpoint, keyword, location_code, keyword_count, cost_usd::float AS cost_usd,
           cache_hit, fetched_live, tour_id::text AS tour_id, job_id::text AS job_id, status, latency_ms, error,
           stage"""
# AA-1025 D3 (migration 346): the ledger columns of geo.geocode_call, read through to_jsonb so the reads run before 346
# is applied (a missing column is NULL, like a row written before it).
_GEO_COLS = """called_at AS at, provider, endpoint, requests, credits, failed_requests, cost_usd::float AS cost_usd,
           job_id::text AS job_id, to_jsonb(geocode_call) ->> 'status' AS status,
           (to_jsonb(geocode_call) ->> 'latency_ms')::int AS latency_ms,
           to_jsonb(geocode_call) ->> 'app' AS app, to_jsonb(geocode_call) ->> 'stage' AS stage"""
_DECISION_COLS = """created_at AS at, stage, question_key, subject_key, mode, zone, model, latency_ms,
           cost_usd::float AS cost_usd, error, outcome, cached, job_id::text AS job_id"""
_COUNTS = "count(*) OVER () AS total_n, coalesce(sum(cost_usd) OVER (), 0)::float AS total_cost"

TRACE_LLM_SQL = f"""
    SELECT {_LLM_COLS}, {_COUNTS}
      FROM shared.llm_call_log
     WHERE job_id = $1::uuid AND coalesce(provider, '') <> 'typesafe'
     ORDER BY created_at, id
     LIMIT $2
"""

TRACE_DFS_SQL = f"""
    SELECT {_DFS_COLS}, {_COUNTS}
      FROM shared.dfs_call_log
     WHERE job_id = $1::uuid
     ORDER BY created_at, id
     LIMIT $2
"""

# geo.geocode_call has no job index: the run window bounds the scan (geocode_call_called_at_idx).
TRACE_GEO_SQL = f"""
    SELECT {_GEO_COLS}, {_COUNTS}
      FROM geo.geocode_call
     WHERE called_at >= $2 AND called_at <= $3 AND job_id = $1::uuid
     ORDER BY called_at, id
     LIMIT $4
"""

# decision_log_job_idx (migration 319) serves the job read; no run window needed any more.
TRACE_DECISION_SQL = f"""
    SELECT {_DECISION_COLS}, {_COUNTS}
      FROM shared.decision_log
     WHERE job_id = $1::uuid
     ORDER BY created_at, id
     LIMIT $2
"""

# A tour: $1 = the tour id, $2 = its job ids (TOUR_JOBS_SQL). The LLM rows are the union of three index reads
# (llm_call_log_tour_idx, llm_call_log_job_idx, idx_llm_call_log_piece through the pieces those jobs wrote).
TOUR_LLM_SQL = f"""
    SELECT {_LLM_COLS}, {_COUNTS}
      FROM shared.llm_call_log
     WHERE id IN (SELECT id FROM shared.llm_call_log WHERE tour_id = $1::uuid
                  UNION SELECT id FROM shared.llm_call_log WHERE job_id = ANY($2::uuid[])
                  UNION SELECT l.id FROM shared.llm_call_log l
                          JOIN acp_shared.content_piece p ON p.piece_id = l.content_piece_id
                         WHERE p.job_id = ANY($2::uuid[]))
       AND coalesce(provider, '') <> 'typesafe'
     ORDER BY created_at, id
     LIMIT $3
"""

TOUR_DFS_SQL = f"""
    SELECT {_DFS_COLS}, {_COUNTS}
      FROM shared.dfs_call_log
     WHERE tour_id = $1::uuid OR job_id = ANY($2::uuid[])
     ORDER BY created_at, id
     LIMIT $3
"""

# geo.geocode_call is a small table (no job index); decision_log uses decision_log_job_idx.
TOUR_GEO_SQL = f"""
    SELECT {_GEO_COLS}, {_COUNTS}
      FROM geo.geocode_call
     WHERE job_id = ANY($1::uuid[])
     ORDER BY called_at, id
     LIMIT $2
"""

TOUR_DECISION_SQL = f"""
    SELECT {_DECISION_COLS}, {_COUNTS}
      FROM shared.decision_log
     WHERE job_id = ANY($1::uuid[])
     ORDER BY created_at, id
     LIMIT $2
"""


def parse_job_id(value: str) -> str:
    """The canonical UUID text, or ValueError."""
    return str(uuid.UUID(str(value).strip()))


def trace_window(job: dict, now: datetime) -> Optional[tuple[datetime, datetime]]:
    """The run window that bounds the geocoder read (no job index): started_at .. (finished_at or now) + slack; None
    for a job that never started (it made no call). Pure."""
    start = job.get("started_at")
    if start is None:
        return None
    end = job.get("finished_at") or now
    return start, end + TRACE_WINDOW_SLACK


def _err(text: Any) -> Optional[str]:
    return (str(text) if text else "")[:ERROR_CHARS] or None


def llm_event(r: dict) -> dict:
    """One llm_call_log row. ``outcome`` is the ledger v2 status when it is not ok (refused, error, billed_unusable,
    truncated), else shadow / fallback / ok; ``status`` is None on a row written before ledger v2."""
    status = r.get("status")
    if status and status != "ok":
        outcome = status
    else:
        outcome = "shadow" if r.get("shadow") else ("fallback" if r.get("fallback_used") else "ok")
    return {"at": _iso(r["at"]), "source": "llm", "stage": r.get("stage"), "what": r.get("role"),
            "model": r.get("model"), "provider": r.get("provider"),
            "account": r.get("account") or r.get("connection_key"),
            "outcome": outcome, "status": status, "error_class": r.get("error_class"),
            # AA-900 (S271 l11): a refusal of a model with no grant yet on an account that answers (not an error)
            "expected_refusal": bool(r.get("expected_refusal")),
            "cost_usd": _f(r.get("cost_usd")), "latency_ms": r.get("latency_ms"),
            "tokens_in": r.get("tokens_in"), "tokens_out": r.get("tokens_out"), "job_id": r.get("job_id"),
            "app": r.get("app"),
            "detail": {"stop_reason": r.get("stop_reason"), "pricing_mode": r.get("pricing_mode"),
                       "cache_read_tokens": r.get("cache_read_tokens"),
                       "cache_write_tokens": r.get("cache_write_tokens"), "attempt_no": r.get("attempt_no"),
                       "connection_key": r.get("connection_key"), "tour_id": r.get("tour_id"),
                       # AA-1042: the gateway request of the row (AI gateway > Trace opens it)
                       "route_trace": r.get("route_trace")}}


def jev_event(r: dict) -> dict:
    error = r.get("error")
    status = jev_verdict_status(r)
    return {"at": _iso(r["at"]), "source": "jev", "stage": r.get("stage"), "what": r.get("question_key"),
            "model": r.get("model"), "provider": "typesafe", "account": None,
            "outcome": r.get("zone") if status == "ok" else status, "status": status, "error_class": None,
            "cost_usd": _f(r.get("cost_usd")), "latency_ms": r.get("latency_ms"), "tokens_in": None,
            "tokens_out": None, "job_id": r.get("job_id"), "app": "cis",
            "detail": {"mode": r.get("mode"), "subject_key": r.get("subject_key"), "cached": r.get("cached"),
                       "result": r.get("outcome"), "error": _err(error)}}


def dfs_event(r: dict) -> dict:
    status = r.get("status")
    if status and status != "ok":
        outcome = status
    else:
        outcome = "cache" if r.get("cache_hit") else "live"
    return {"at": _iso(r["at"]), "source": "dfs", "stage": r.get("stage"), "what": r.get("endpoint"), "model": None,
            "provider": "dataforseo", "account": None, "outcome": outcome, "status": status, "error_class": None,
            "cost_usd": _f(r.get("cost_usd")), "latency_ms": r.get("latency_ms"), "tokens_in": None,
            "tokens_out": None, "job_id": r.get("job_id"), "app": "cis",
            "detail": {"keyword": r.get("keyword"), "location_code": r.get("location_code"),
                       "keyword_count": r.get("keyword_count"), "tour_id": r.get("tour_id"),
                       "error": _err(r.get("error"))}}


GEO_STATUSES = ("ok", "refused", "error")


def geo_status(r: dict) -> str:
    """The row's ``status`` (migration 346, AA-1025 D3); a row written before it has none: a row whose every request
    failed is ``error``, else ``ok``. Pure."""
    if r.get("status") in GEO_STATUSES:
        return r["status"]
    failed, requests = int(r.get("failed_requests") or 0), int(r.get("requests") or 0)
    return "error" if failed > 0 and failed >= requests else "ok"


def geo_event(r: dict) -> dict:
    status = geo_status(r)
    return {"at": _iso(r["at"]), "source": "geocoder", "stage": r.get("stage"), "what": r.get("endpoint"),
            "model": None, "provider": r.get("provider"), "account": None, "outcome": status, "status": status,
            "error_class": None, "cost_usd": _f(r.get("cost_usd")), "latency_ms": r.get("latency_ms"),
            "tokens_in": None, "tokens_out": None, "job_id": r.get("job_id"), "app": r.get("app") or "cis",
            "detail": {"requests": r.get("requests"), "credits": r.get("credits"),
                       "failed_requests": r.get("failed_requests")}}


EVENT_OF = {"llm": llm_event, "jev": jev_event, "dfs": dfs_event, "geocoder": geo_event}
SOURCE_LABELS = {"llm": "LLM call log", "dfs": "DataForSEO call log", "geocoder": "Geocoder call log",
                 "jev": "Jev decision log"}


def source_summary(rows: Optional[list[dict]], error: Optional[str], *, read: bool = True) -> dict:
    """{events (all matching), shown, cost_usd, truncated, read, error} of one ledger. Pure."""
    rows = rows or []
    total = int(rows[0]["total_n"]) if rows else 0
    return {"events": total, "shown": len(rows), "cost_usd": _f(rows[0]["total_cost"]) if rows else 0.0,
            "truncated": total > len(rows), "read": read and error is None, "error": error}


def _trace_events(by_source: dict[str, tuple], unread: tuple[str, ...]) -> tuple[list[dict], dict, list[str]]:
    """(events in time order, per-source summaries, notes) from each source's (rows, error). Pure."""
    events: list[dict] = []
    sources = {}
    for s in SOURCES:
        rows, error = by_source.get(s, (None, None))
        sources[s] = source_summary(rows, error, read=s not in unread)
        events += [EVENT_OF[s](r) for r in rows or []]
    events.sort(key=lambda e: (e["at"] or "", e["source"]))
    notes = []
    # Rows written before ledger v2 (migration 319) carry no status, latency or refusal rows.
    if any(e["status"] is None for e in events if e["source"] in ("llm", "dfs")):
        notes.append("rows_before_ledger_v2")
    if any(v["truncated"] for v in sources.values()):
        notes.append("truncated")
    return events, sources, notes


def _totals(sources: dict) -> dict:
    return {"events": sum(v["events"] for v in sources.values()),
            "cost_usd": round(sum(v["cost_usd"] or 0.0 for v in sources.values()), 6)}


def build_trace(job: dict, window: Optional[tuple[datetime, datetime]], by_source: dict[str, tuple],
                limit: int) -> dict:
    """The job trace answer from the job row and each source's (rows, error). Pure (unit-tested)."""
    events, sources, notes = _trace_events(by_source, () if window else ("geocoder",))
    if window is None:
        notes.append("job_not_started")
    return {
        "kind": "job",
        "job": {k: _iso(job.get(k)) for k in ("id", "kind", "status", "created_at", "started_at", "finished_at",
                                              "cost_usd", "tour_id", "parent_job_id")},
        "tour": None,
        "window": None if window is None else {"from": window[0].isoformat(), "to": window[1].isoformat()},
        "events": events,
        "sources": sources,
        "totals": _totals(sources),
        "limit_per_source": limit,
        "notes": notes,
    }


async def trace_job(pool, job_id: str, *, limit: int = TRACE_LIMIT, now: Optional[datetime] = None) -> Optional[dict]:
    """``GET /admin/ai-gateway/trace?job_id=`` (see the module docstring); None when the job does not exist."""
    now = now or datetime.now(timezone.utc)
    job = await _fetchrow(pool, TRACE_JOB_SQL, job_id)
    if job is None:
        return None
    window = trace_window(job, now)

    async def none() -> list[dict]:
        return []

    reads = {
        "llm": lambda: _fetch(pool, TRACE_LLM_SQL, job_id, limit),
        "dfs": lambda: _fetch(pool, TRACE_DFS_SQL, job_id, limit),
        "geocoder": (lambda: _fetch(pool, TRACE_GEO_SQL, job_id, window[0], window[1], limit)) if window else none,
        "jev": lambda: _fetch(pool, TRACE_DECISION_SQL, job_id, limit),
    }
    results = await asyncio.gather(*(_guard(SOURCE_LABELS[s], reads[s]) for s in SOURCES))
    return build_trace(job, window, dict(zip(SOURCES, results)), limit)


def build_tour_trace(tour_id: str, jobs: list[dict], by_source: dict[str, tuple], limit: int,
                     jobs_error: Optional[str] = None) -> dict:
    """The tour trace answer. Pure (unit-tested)."""
    events, sources, notes = _trace_events(by_source, ())
    total_jobs = int(jobs[0]["total_n"]) if jobs else 0
    if total_jobs > len(jobs):
        notes.append("jobs_truncated")
    if jobs_error:
        notes.append("jobs_unreadable")
    return {
        "kind": "tour",
        "job": None,
        "tour": {"id": tour_id, "jobs": [{k: _iso(j.get(k)) for k in ("id", "kind", "status", "created_at",
                                                                       "started_at", "finished_at", "cost_usd")}
                                         for j in jobs],
                 "jobs_total": total_jobs, "jobs_error": jobs_error},
        "window": None,
        "events": events,
        "sources": sources,
        "totals": _totals(sources),
        "limit_per_source": limit,
        "notes": notes,
    }


async def tour_job_ids(pool, tour_id: str, limit: int = TOUR_JOBS_LIMIT) -> list[dict]:
    """The newest jobs whose payload names the tour (``payload ->> 'tour_id'``)."""
    return await _fetch(pool, TOUR_JOBS_SQL, tour_id, limit)


async def trace_tour(pool, tour_id: str, *, limit: int = TRACE_LIMIT) -> dict:
    """``GET /admin/ai-gateway/trace?tour_id=``: every logged paid call of one tour, from four keys: the jobs whose
    payload names the tour (shared.job.payload ->> 'tour_id'), the content pieces those jobs wrote
    (llm_call_log.content_piece_id), and the tour_id columns of llm_call_log and dfs_call_log. A tour with no job and
    no row gives an empty trace (never a 404: the tour id is not checked against a catalog table)."""
    jobs, jobs_err = await _guard("Jobs of the tour", lambda: tour_job_ids(pool, tour_id))
    jobs = jobs or []
    ids = [j["id"] for j in jobs]
    reads = {
        "llm": lambda: _fetch(pool, TOUR_LLM_SQL, tour_id, ids, limit),
        "dfs": lambda: _fetch(pool, TOUR_DFS_SQL, tour_id, ids, limit),
        "geocoder": lambda: _fetch(pool, TOUR_GEO_SQL, ids, limit),
        "jev": lambda: _fetch(pool, TOUR_DECISION_SQL, ids, limit),
    }
    results = await asyncio.gather(*(_guard(SOURCE_LABELS[s], reads[s]) for s in SOURCES))
    return build_tour_trace(tour_id, jobs, dict(zip(SOURCES, results)), limit, jobs_err)


# ── budgets ─────────────────────────────────────────────────────────────────────────────────────────────────────────
# AA-804 UI part 2 / AA-1017 (the Budgets tab): every spending cap in one answer, by tier.
#   provider     shared.spend_budget scope 'global': the provider-wide daily cap (and a per-run default);
#   job          shared.spend_budget scope 'job:<kind>': the per-run / per-day caps of one job kind;
#   connection   shared.llm_provider_connection.monthly_budget_usd + shared.llm_connection_cost_policy (alert %, stop);
#   tenant       shared.tenant_ai_budget (AA-1016, migration 321): each tenant's monthly AI budget and this month's
#                spend (api/services/tenant_ai_budget.py); empty with tenant_ready False before 321.
# The rows are edited where they always were: PUT /admin/budgets/{provider}/{scope} for the spend_budget tiers (the
# tab's own editor), PATCH /admin/llm-connections/{key} for a connection budget (Providers › Connections). Today's
# spend is the figure the guard itself compares with the cap: cost_guard.day_spend for a provider row and for most
# job rows; cost_guard.kind_day_spend for a job kind whose run budget is kind scoped (cost_guard.KIND_DAY_SCOPED,
# AA-712), so its state never reports the provider's other stages as that job's spend.

BUDGET_ROWS_SQL = """
    SELECT provider, scope, per_run_usd::float AS per_run_usd, per_day_usd::float AS per_day_usd, hard_stop,
           alert_pct, updated_at, updated_by
      FROM shared.spend_budget
     ORDER BY provider, scope
"""


def budget_state(per_day: Optional[float], spent_today: float, alert_pct: Optional[int]) -> tuple[Optional[float], str]:
    """(used % of the daily cap, state) of one spend_budget row against today's spend. Pure."""
    if per_day is None:
        return None, "no_daily_cap"
    pct = _pct(spent_today, per_day) if per_day > 0 else (None if spent_today <= 0 else 100.0)
    if per_day <= 0 or (pct is not None and pct >= 100):
        return pct, "cap_reached"
    if pct is not None and alert_pct and pct >= float(alert_pct):
        return pct, "alert"
    return pct, "ok"


# AA-804 C4 (live finding F5): ``updated_by`` holds a staff member's admin_users id (the PUT stores
# x-admin-user-id), a migration tag ("migration-226") or an older free-text name. The page shows a person's name,
# never the raw id: ``actor_view`` gives the kind and, for a staff id, the directory name.
# C4 polish (N4): an older hand-set "<username>:<reference>" value (a staff login name and a ticket or key reference,
# e.g. "mai:ops12") is kind "login": the directory name when the username is a staff member's, else the page says
# "staff (<reference>)"; the raw value is never printed.
_UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I)
_MIGRATION_RE = re.compile(r"^migration[-_ ]?(\d{3})(?:[-_].*)?$", re.I)
_LOGIN_RE = re.compile(r"^([a-z][a-z0-9._-]{0,99}):([a-z0-9._-]{1,64})$", re.I)

ACTOR_NAMES_SQL = """
    SELECT id::text AS id, lower(username) AS username, coalesce(nullif(display_name, ''), username) AS name
      FROM shared.admin_users
     WHERE id = ANY($1::uuid[]) OR lower(username) = ANY($2::text[])
"""


def _staff_id_part(v: str) -> str:
    """"admin:<id>" (the actor form of the newer write routes) -> "<id>"; anything else unchanged."""
    return v[6:] if v.lower().startswith("admin:") and _UUID_RE.match(v[6:]) else v


def _login_user(v: str) -> Optional[str]:
    """The lower-case username of a "<username>:<reference>" actor (not "admin:<id>" or a migration tag), else None."""
    if _UUID_RE.match(v) or _MIGRATION_RE.match(v):
        return None
    m = _LOGIN_RE.match(v)
    return m.group(1).lower() if m else None


def actor_view(value: Optional[str], names: Optional[dict] = None) -> dict:
    """{updated_by_kind, updated_by_name} of an ``updated_by`` value. Kinds: staff (an admin_users id; the name from
    ``names`` {id: name}, None when the directory has no such row), migration (the name is "Migration NNN"), login
    ("<username>:<reference>"; the name from ``names`` {"user:<username>": name}, None when the username is not a
    staff member's), other (free text, shown as is), none. Pure."""
    v = _staff_id_part((value or "").strip())
    if not v:
        return {"updated_by_kind": "none", "updated_by_name": None}
    if _UUID_RE.match(v):
        return {"updated_by_kind": "staff", "updated_by_name": (names or {}).get(v.lower())}
    m = _MIGRATION_RE.match(v)
    if m:
        return {"updated_by_kind": "migration", "updated_by_name": f"Migration {m.group(1)}"}
    user = _login_user(v)
    if user:
        return {"updated_by_kind": "login", "updated_by_name": (names or {}).get(f"user:{user}")}
    return {"updated_by_kind": "other", "updated_by_name": v}


async def actor_names(conn, values) -> dict:
    """{admin_users id: name, "user:<username>": name} (name = display name, else username) for the staff ids and the
    login usernames among ``values`` (one query; {} when there is neither)."""
    vs = [_staff_id_part(v.strip()) for v in values if v and v.strip()]
    ids = sorted({v.lower() for v in vs if _UUID_RE.match(v)})
    users = sorted({u for u in (_login_user(v) for v in vs) if u})
    if not ids and not users:
        return {}
    out: dict = {}
    for r in await conn.fetch(ACTOR_NAMES_SQL, ids, users):
        if r["id"] in ids:
            out[r["id"]] = r["name"]
        username = r.get("username")
        if username and username in users:
            out[f"user:{username}"] = r["name"]
    return out


def spend_budget_row(r: dict, spent_today: dict, kind_spent_today: Optional[dict] = None,
                     names: Optional[dict] = None) -> dict:
    """One shared.spend_budget row with today's spend against its daily cap, measured the way the guard measures it:
    the provider's whole day, or (``day_scope`` "kind", cost_guard.KIND_DAY_SCOPED) only that job kind's own spend
    from ``kind_spent_today`` {job_kind: usd}. ``names``: staff names for ``updated_by`` (actor_view). Pure."""
    from shared import cost_guard

    scope = r["scope"]
    job_kind = scope[4:] if scope.startswith("job:") else None
    day_scope = cost_guard.day_scope_of(r["provider"], job_kind) if job_kind else "provider"
    if day_scope == "kind":
        spent = float((kind_spent_today or {}).get(job_kind, 0.0))
    else:
        spent = float(spent_today.get(r["provider"], 0.0))
    per_day = _f(r.get("per_day_usd"))
    used, state = budget_state(per_day, spent, r.get("alert_pct"))
    return {"provider": r["provider"], "scope": scope, "job_kind": job_kind, "day_scope": day_scope,
            "per_run_usd": _f(r.get("per_run_usd")), "per_day_usd": per_day, "hard_stop": bool(r.get("hard_stop")),
            "alert_pct": r.get("alert_pct"), "updated_at": _iso(r.get("updated_at")),
            "updated_by": r.get("updated_by"), **actor_view(r.get("updated_by"), names),
            "spent_today_usd": round(spent, 4), "used_pct": used, "state": state}


def connection_budget_rows(connections: list[dict], monthly: dict[str, dict], spend: dict[str, tuple],
                           policies: dict) -> list[dict]:
    """One row per LLM connection: its monthly budget (None = no budget) and this month's spend. ``monthly``: the
    cost_guard ConnectionBudget summaries of the capped connections; ``spend``: {key: (usd, calls)} of every
    connection; ``policies``: cost_guard.read_cost_policies. Pure."""
    from shared import cost_guard

    rows = []
    for c in connections:
        key = c["connection_key"]
        m = monthly.get(key)
        usd, calls = spend.get(key, (0.0, 0))
        p = cost_guard.policy_of(policies, key)
        rows.append({
            "connection_key": key, "kind": c.get("kind"), "label": c.get("label") or key,
            "enabled": bool(c.get("enabled")), "account_id": c.get("account_id"),
            "monthly_budget_usd": None if m is None else m["monthly_budget_usd"],
            "month_spent_usd": round(float(usd), 4), "month_calls": int(calls),
            "used_pct": None if m is None else m["used_pct"],
            "alert_pct": p.alert_pct, "hard_stop": p.hard_stop,
            "state": "no_budget" if m is None else m["state"],
        })
    order = {k: i for i, k in enumerate(KIND_ORDER)}
    rows.sort(key=lambda r: (not r["enabled"], order.get(r["kind"] or "", len(order)), r["connection_key"]))
    return rows


def budget_coverage(provider_rows: list[dict], connection_rows: Optional[list[dict]],
                    providers: tuple[str, ...]) -> list[dict]:
    """The "does every paid source have a cap" checklist: one line per spend_budget provider (a provider-wide daily
    cap, and whether it stops) and one per enabled LLM connection (a monthly budget). Pure."""
    caps = {r["provider"]: r for r in provider_rows if r["scope"] == "global" and r["per_day_usd"] is not None}
    out = [{"tier": "provider", "key": p, "capped": p in caps,
            "hard_stop": caps[p]["hard_stop"] if p in caps else None} for p in providers]
    for c in connection_rows or []:
        if c["enabled"]:
            out.append({"tier": "connection", "key": c["connection_key"], "label": c["label"], "kind": c["kind"],
                        "account_id": c["account_id"], "capped": c["monthly_budget_usd"] is not None,
                        "hard_stop": c["hard_stop"] if c["monthly_budget_usd"] is not None else None})
    return out


async def _read_spend_budgets(pool) -> dict:
    """Every spend_budget row, today's spend per provider and, for each kind-scoped job row, that kind's own spend
    today (the guard's own figures), on one connection."""
    from shared import cost_guard

    async with pool.acquire() as conn:
        rows = [dict(r) for r in await conn.fetch(BUDGET_ROWS_SQL)]
        spent = {p: round(await cost_guard.day_spend(conn, p), 4) for p in cost_guard.PROVIDERS}
        kinds = sorted({r["scope"][4:] for r in rows if r["scope"].startswith("job:")
                        and cost_guard.day_scope_of(r["provider"], r["scope"][4:]) == "kind"})
        kind_spent = {k: round(await cost_guard.kind_day_spend(conn, k), 4) for k in kinds}
        try:
            names = await actor_names(conn, [r.get("updated_by") for r in rows])
        except asyncpg.PostgresError:  # the names are a convenience: the rows still show (as "a staff member")
            names = {}
    return {"rows": rows, "spent_today": spent, "kind_spent_today": kind_spent, "names": names}


async def read_connection_budgets(pool) -> list[dict]:   # also the Ecosystem status capacity forecast (AA-1141)
    from shared import cost_guard
    from shared.llm_client import connections as conn_registry

    async with pool.acquire() as conn:
        registry = await conn_registry.fetch_connections(conn)
        policies = await cost_guard.read_cost_policies(conn)
        spend = await cost_guard.connection_month_spend(conn, sorted(registry))   # one ledger scan (AA-1141)
        monthly = await cost_guard.connection_budgets(
            conn, {k: c.monthly_budget_usd for k, c in registry.items()}, policies, spent=spend)
    connections = [{"connection_key": c.connection_key, "kind": c.kind, "label": c.label, "enabled": c.enabled,
                    "account_id": c.resolved_account_id() if c.kind == "bedrock" else None}
                   for c in registry.values()]
    return connection_budget_rows(connections, {k: b.summary() for k, b in monthly.items()}, spend, policies)


# ── AA-1025 A7: the central LLM caps (spend_budget provider 'llm', migration 340) and the coverage per call site ──
# The central tier lists every 'llm' row with its scope's spend, read with the query the gateway's check uses
# (shared/llm_client/central_budget.read_spend), so the state shown is the state enforced. The coverage per call site
# answers "which cap would stop or ring for this call": one line per CIS stage (the llm_role_config rows and the stages
# seen in the ledger this month or in the last 7 days, ad-hoc and eval labels included) with its spend, the job kinds
# that called it in the window, and the central caps whose scope it is in (app, stage, job kind, eval, ad-hoc).
# TripPlanner rows (llm_call_log.app 'tripplanner') are left out: this gateway does not check them (slice H1).

CENTRAL_ROWS_SQL = """
    SELECT to_jsonb(b) AS row
      FROM shared.spend_budget b
     WHERE b.provider = 'llm'
     ORDER BY b.scope
"""

CALL_SITES_SQL = """
    SELECT l.stage,
           coalesce(sum(l.cost_usd) FILTER (WHERE l.created_at >= $1), 0)::float AS today_usd,
           coalesce(sum(l.cost_usd) FILTER (WHERE l.created_at >= $2), 0)::float AS month_usd,
           count(*) FILTER (WHERE l.created_at >= $3)::int AS calls_7d,
           coalesce(array_agg(DISTINCT j.kind) FILTER (WHERE j.kind IS NOT NULL), ARRAY[]::text[]) AS job_kinds
      FROM shared.llm_call_log l
      LEFT JOIN shared.job j ON j.id = l.job_id
     WHERE l.created_at >= least($2, $3) AND coalesce(l.app, 'cis') = 'cis'
     GROUP BY l.stage
"""

ROUTE_STAGES_SQL = "SELECT stage, role, is_active FROM shared.llm_role_config"


def central_row_view(row, spend, names: Optional[dict] = None, raw: Optional[dict] = None) -> dict:
    """One central cap with its scope's spend (central_budget.Spend, None = unreadable) and its state. Pure."""
    from shared.llm_client import central_budget as cb

    pct = None if spend is None else cb.used_pct(row, spend)
    if spend is None:
        state = "unknown"
    elif not row.capped:
        state = "no_daily_cap"
    elif cb.breaches(row, spend, 0.0) or (pct is not None and pct >= 100):
        state = "cap_reached"
    elif pct is not None and pct >= row.alert_pct:
        state = "alert"
    else:
        state = "ok"
    raw = raw or {}
    return {"provider": cb.PROVIDER, "scope": row.scope, "scope_kind": row.kind, "target": row.target,
            "per_run_usd": row.per_run_usd, "per_day_usd": row.per_day_usd, "per_month_usd": row.per_month_usd,
            "hard_stop": row.hard_stop, "alert_pct": row.alert_pct,
            "updated_at": _iso(raw.get("updated_at")), "updated_by": raw.get("updated_by"),
            **actor_view(raw.get("updated_by"), names),
            "spent_today_usd": None if spend is None else round(spend.day_usd, 4),
            "spent_month_usd": None if spend is None or spend.month_usd is None else round(spend.month_usd, 4),
            "used_pct": None if pct is None else round(pct, 1), "state": state}


def call_site_coverage(sites: list[dict], routes: list[dict], central: list[dict]) -> list[dict]:
    """The coverage per call site (section comment). ``sites``: CALL_SITES_SQL rows; ``routes``: ROUTE_STAGES_SQL rows;
    ``central``: central_row_view rows. Pure."""
    from shared.llm_client import central_budget as cb
    from shared.llm_client.call_log import APP

    caps = {c["scope"]: c for c in central if any(c.get(k) is not None
                                                   for k in ("per_run_usd", "per_day_usd", "per_month_usd"))}
    seen = {s["stage"]: s for s in sites if s.get("stage")}
    role = {r["stage"]: r for r in routes}
    out = []
    for stage in sorted(set(seen) | set(role)):
        s, r = seen.get(stage, {}), role.get(stage, {})
        kinds = sorted(k for k in (s.get("job_kinds") or []) if k)
        scopes = cb.scopes_for(stage, app=APP, eval_stage=stage if stage in cb.EVAL_STAGES else None)
        scopes += [f"job:{k}" for k in kinds]
        covered = [{"scope": sc, "hard_stop": bool(caps[sc]["hard_stop"]), "state": caps[sc]["state"]}
                   for sc in dict.fromkeys(scopes) if sc in caps]
        out.append({"stage": stage, "role": r.get("role"), "routed": bool(r), "active": r.get("is_active", True)
                    if r else None, "today_usd": round(float(s.get("today_usd") or 0.0), 4),
                    "month_usd": round(float(s.get("month_usd") or 0.0), 4), "calls_7d": int(s.get("calls_7d") or 0),
                    "job_kinds": kinds, "caps": covered, "capped": bool(covered),
                    "hard": any(c["hard_stop"] for c in covered)})
    out.sort(key=lambda x: (-x["month_usd"], x["stage"]))
    return out


async def _read_central(pool, *, now: datetime) -> dict:
    """The central caps with their spend, and the call sites (one connection; a cap whose spend read fails shows
    state unknown)."""
    from shared.llm_client import central_budget as cb

    day, month = day_and_month_start(now)
    async with pool.acquire() as conn:
        raws = []
        for r in await conn.fetch(CENTRAL_ROWS_SQL):
            raws.append(json.loads(r["row"]) if isinstance(r["row"], str) else dict(r["row"]))
        try:
            names = await actor_names(conn, [r.get("updated_by") for r in raws])
        except asyncpg.PostgresError:
            names = {}
        rows = []
        for raw in raws:
            row = cb.row_of(raw)
            if row is None:
                continue
            try:
                spend = await cb.read_spend(conn, row, now=now)
            except asyncpg.PostgresError:
                spend = None
            rows.append(central_row_view(row, spend, names, raw))
        sites = [dict(r) for r in await conn.fetch(CALL_SITES_SQL, day, month, now - timedelta(days=7))]
        routes = [dict(r) for r in await conn.fetch(ROUTE_STAGES_SQL)]
    return {"rows": rows, "call_sites": call_site_coverage(sites, routes, rows)}


async def read_budgets(pool, *, now: Optional[datetime] = None) -> dict:
    """``GET /admin/ai-gateway/budgets``: every cap by tier (see the section comment). Each source is read on its own;
    a failing one leaves its tier empty and names itself in ``errors``."""
    from shared import cost_guard

    now = now or datetime.now(timezone.utc)
    day, month = day_and_month_start(now)
    from api.services import tenant_ai_budget

    (sb, sb_err), (conns, conns_err), (tenants, tenants_err), (central, central_err) = await asyncio.gather(
        _guard("Spend budgets", lambda: _read_spend_budgets(pool)),
        _guard("LLM connection budgets", lambda: read_connection_budgets(pool)),
        _guard("Tenant AI budgets", lambda: tenant_ai_budget.read_tier(pool, now=now)),
        _guard("Central LLM budgets", lambda: _read_central(pool, now=now)),
    )
    spent_today = (sb or {}).get("spent_today", {})
    kind_spent_today = (sb or {}).get("kind_spent_today", {})
    names = (sb or {}).get("names", {})
    rows = [spend_budget_row(r, spent_today, kind_spent_today, names) for r in (sb or {}).get("rows", [])
            if r.get("provider") != cost_guard.CENTRAL_PROVIDER]       # AA-1025 A7: the llm rows have their own tier
    provider_rows = [r for r in rows if r["scope"] == "global"]
    job_rows = [r for r in rows if r["scope"] != "global"]
    errors = [{"source": s, "error": e} for s, e in (("spend_budgets", sb_err), ("llm_connections", conns_err),
                                                       ("tenant_budgets", tenants_err),
                                                       ("central_budgets", central_err)) if e]
    return {
        "generated_at": now.isoformat(), "day_start": day.isoformat(), "month_start": month.isoformat(),
        "providers": list(cost_guard.PROVIDERS),
        # AA-1016 (C4): the tenant tier from shared.tenant_ai_budget (migration 321); tenant_ready False before it.
        "tenant_ready": bool(tenants and tenants.get("ready")),
        "tiers": {"provider": provider_rows, "job": job_rows, "connection": conns or [],
                  "tenant": (tenants or {}).get("rows", []),
                  # AA-1025 A7: the central LLM caps (provider 'llm'); empty before migration 340.
                  "central": (central or {}).get("rows", [])},
        "central_provider": cost_guard.CENTRAL_PROVIDER,
        # AA-1025 A7: which central cap covers each CIS call site (stage); empty when the read failed.
        "call_sites": (central or {}).get("call_sites", []),
        "coverage": [] if sb is None else budget_coverage(provider_rows, conns, cost_guard.PROVIDERS),
        "spent_today_usd": spent_today,
        "errors": errors,
    }
