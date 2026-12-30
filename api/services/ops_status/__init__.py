"""AA-1140 (S289) — the Ecosystem status page: ``GET /admin/overview/status`` answers one question for the four apps
(CIS, TripPlanner, Booking, Partner CRM): what is broken or about to break now, and what happened over the chosen range.

``build_status(pool, redis, ...)`` assembles, side by side, sections that each carry their own ``as_of`` and refresh
time and degrade on their own (S285 advisory phase 1-2, mockup v2 approved 19/11):

- ``signals``  golden-signal series (CloudWatch GetMetricData in the range's chart step, read on a 5-minute grid and
               cached 5 minutes in Redis, the previous period hourly; never without Redis: no AWS call per page
               view), with the previous period when ``compare``;
- ``apps``     one tile per app: traffic totals coloured by the page's limits (the CIS client errors without the
               refused staff session checks, shown apart as ``session_checks``: :mod:`.session_checks`), overall
               health (one definition, ``app_health``), deployed commit, readiness, the activity line;
- ``runtimes`` ECS services and health checks with the uptime strip against the objective (the 5-minute sampler,
               ``acp_shared.ops_sample``, CIS 475);
- ``resources`` RDS CPU / connections / free storage, the busiest DB role, the XID age, ECS tasks;
- ``jobs``     shared.job (live backlog + failures of the range), crm.job (crm.ops.v1), booking.job not measured yet,
               the deploy gate, top failing kinds;
- ``ai``       today's spend per app against its daily cap, spend per hour by connection;
- ``cost``     month to date, forecast and budget (the Spend page's forecast, cached 15 minutes);
- ``events``   the timeline (deploys, alarms, service drops, ops check bells, job failures);
- ``delivery`` main branch state per repo and the nightly guards.

AA-1141 (P1, S291) adds, all free:
- ``changes``  "What changed": deploys, setting changes, migrations, waves and route control versions of the range
               (:mod:`.changes`), also drawn as typed annotations on every chart (``signals.annotations``);
- ``forecast`` capacity forecast: days until RDS storage, each AI connection's monthly cap and (AA-1198) each repo's
               GitHub Actions cache reach their limit (:mod:`.forecast`);
- ``anomaly``  AI cost anomaly by app x provider x route: an hour above N x its median hour (:mod:`.anomaly`);
- ``acks``     ack / snooze / mute in force on the attention items, the recent trail and the rules (:mod:`.acks`);
               ``viewer.can_ack`` says whether this caller may act (ops.write, never the business owner);
- ``pipelines`` freshness of the background producers (sampler, digest, probes, delivery summary, schema dump).

AA-1142 (P2, S292), all free but two small cached CloudWatch reads:
- ``slo``      availability per app against its objective, error budget left over the budget window, the 1 h and 6 h
               burn rates; a burn above its factor is a Needs-attention item (:mod:`.slo`);
- ``external`` the external synthetic checks (root repo workflow, every 15 min on GitHub Actions): DNS, TLS and the
               certificate's end date, the health path, per public target, as a strip next to the internal one
               (:mod:`.external`). The incident record (:mod:`.incidents`) and the per-agency drill-down
               (:mod:`.tenants`) have their own routes (api/routers/admin_ops_status_p2.py).

AA-1300 (S327): ``part`` builds only what one tab shows (:data:`PARTS`): ``now`` (the verdict with every input it
needs; no cost, changes, pipelines or previous period) or ``trends`` (the charts and their neighbours; no verdict).
Without ``part`` the answer is the whole build, which the digest, the push and the assistant use.

``verdict`` (``verdict.decide``) turns them into one sentence and the Needs attention list; ``thresholds`` lists every
limit with its settings key (``shared/ops_status_thresholds.py``, CIS 475) so the page draws it and links Settings;
``sources`` gives each section's source, refresh time, ``as_of`` and whether it is stale (older than
``cis.ops.status_stale_factor`` x its refresh time). Cost: CloudWatch about 0.00025 USD a cache miss (about 25
metrics); the current period misses at most once per 5 minutes per preset (``fetch_range``: a live range is read on
a 5-minute grid, so the 1 h view does not miss on each 60 s refresh) and the previous period once an hour, so a
view left open all day is about 288 misses, 0.07 USD a day at most (about 2 USD a month, shared by every viewer of
the same preset); everything else free reads; no new AWS service, no new IAM, no new cross-app grant.
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable, Optional

import structlog

from api.services.health_reasons import clean_reasons
from api.services.issue_refs import clean
from api.services.ops_overview import cache
from api.services.ops_status import (
    acks, anomaly, changes, cw_series, external, forecast, pipelines, sections, session_checks, slo, store, verdict,
)
from api.services.ops_status.ranges import RangeError, TimeRange, resolve
from shared import ops_status_thresholds as th

logger = structlog.get_logger()

KEY_PREFIX = "admin:overview:status"
SIGNALS_TTL_S = 300  # technical-constant: cache refresh of a read (Redis TTL)
PREVIOUS_TTL_S = 3600  # technical-constant: cache life of a complete past period (Redis TTL)
PREVIOUS_GRID_S = 3600  # technical-constant: read grid of a past period, so its cache key moves hourly
COST_TTL_S = 900  # technical-constant: cache refresh of a read (Redis TTL)

SOURCES = {
    "signals": "AWS CloudWatch GetMetricData: API Gateway (CIS, Booking APIs), Lambda (TripPlanner functions), RDS",
    "apps": "CloudWatch series of this range, the app cards of App health (health and readiness checks, deployed "
            "commit) and the activity of the range (CIS tables, TripPlanner and Booking contract views)",
    "runtimes": "The 5-minute status sampler: ECS service state and the public health checks (acp_shared.ops_sample)",
    "resources": "CloudWatch RDS metrics of this range and the sampler's database rows (busiest role, XID age)",
    "jobs": "shared.job (live), crm.job through the partner CRM ops contract (your own sign-in), the deploy gate",
    "ai": "AI gateway ledger (shared.llm_call_log today, shared.ai_usage_hourly for the range) and app profiles",
    "cost": "The Spend page forecast: LLM gateway estimates and stored Cost Explorer snapshots",
    "events": "Sampler events (deploys, alarms, service drops), ops check bells and failed jobs of the range",
    "delivery": "The published delivery summary (CI and deploys of the six repos) and the nightly probe results",
    "changes": "Sampler deploy events, approved setting values, shared.schema_versions, rerun waves and route control "
               "versions of this range",
    "forecast": "CloudWatch RDS free storage trend (cached 6 h), the AI connection budgets and their month to date",
    "anomaly": "The hourly AI usage rollup (shared.ai_usage_hourly): the last two hours against the median hour",
    "slo": "CloudWatch requests and server errors per app (5-minute period cached 5 min, hourly period cached 1 h); "
           "the partner CRM by its 5-minute health samples (acp_shared.ops_sample)",
    "external": "The root repo workflow External checks (GitHub Actions, every 15 minutes), copied by the 5-minute "
                "sampler into acp_shared.ops_external_check",
}


@dataclass(frozen=True)
class Part:
    """What one form of the answer reads and carries. ``reads`` needs ``signals`` and ``events`` (the charts' ticks and
    alarm bands come from the events)."""
    reads: tuple[str, ...]
    shows: tuple[str, ...]    # the sections in the answer; ``sources`` lists every section read
    verdict: bool = False     # the verdict, the set-aside state and the ack trail
    previous: bool = False    # the previous period, when the caller compares
    pipelines: bool = False


# AA-1300: what each tab of the page needs. ``now`` reads every input of the verdict (verdict._collect), so its verdict
# is the one of the whole build; a new verdict input must be added here (tests/unit/test_aa1300_status_parts.py).
PARTS: dict[Optional[str], Part] = {
    None: Part(reads=tuple(SOURCES), shows=tuple(SOURCES), verdict=True, previous=True, pipelines=True),
    "now": Part(reads=tuple(n for n in SOURCES if n not in ("cost", "changes")),
                shows=("signals", "apps", "anomaly", "slo"), verdict=True),
    "trends": Part(reads=("signals", "jobs", "ai", "cost", "events", "changes", "forecast", "slo"),
                   shows=("signals", "jobs", "ai", "cost", "changes", "forecast", "slo"), previous=True),
    # signals: read, not shown (the resource tiles are built from its RDS series)
    "reference": Part(reads=("signals", "runtimes", "resources", "events", "delivery", "external"),
                      shows=("runtimes", "resources", "events", "delivery", "external"), pipelines=True),
}


def range_of(range_key: Optional[str], start: Optional[str], end: Optional[str],
             now: Optional[datetime] = None) -> TimeRange:
    return resolve(range_key, start, end, now=now or datetime.now(timezone.utc), history_days=th.history_days())


def _epoch_floor(t: datetime, step_s: int) -> datetime:
    e = int(t.timestamp())
    return datetime.fromtimestamp(e - e % step_s, tz=timezone.utc)


def _epoch_ceil(t: datetime, step_s: int) -> datetime:
    f = _epoch_floor(t, step_s)
    return f if f == t else f + timedelta(seconds=step_s)


def fetch_range(rng: TimeRange, *, previous: bool = False) -> TimeRange:
    """The range actually read from CloudWatch (and the cache key) for the page's range ``rng``. Pure.

    A live preset moves with the clock (the 1 h view every minute), so reading it as is would make every refresh a
    paid cache miss. The current period is read on a grid of ``max(step, SIGNALS_TTL_S)``: its end is rounded up to
    that grid (the same span, at most 4 steps later), so the key moves at most every 5 minutes. A previous period
    (compare) is complete and will not change: it is read on an hourly grid, widened to cover the page's range, and
    cached ``PREVIOUS_TTL_S``. A custom range is fixed and read as is. Same step, so every bucket of the fetch lies
    on the page's grid (:func:`relay`)."""
    if not rng.is_live:
        return rng
    if previous:
        grid = max(rng.step_s, PREVIOUS_GRID_S)
        return TimeRange(rng.key, _epoch_floor(rng.start, grid), _epoch_ceil(rng.end, grid), rng.step_s)
    grid = max(rng.step_s, SIGNALS_TTL_S)
    end = _epoch_ceil(rng.end, grid)
    return TimeRange(rng.key, end - rng.span, end, rng.step_s)


def relay(sig: dict, src: TimeRange, dst: TimeRange) -> dict:
    """The series of a fetch over ``src`` laid on the page's range ``dst`` (same step): a step ``src`` does not
    cover is None. Totals stay those of the fetch (the same span; the steps it adds lie after now). Pure."""
    if sig.get("status") != "ok" or src == dst:
        return sig
    n_src = len(src.buckets())
    index = {int(b.timestamp()): i for i, b in enumerate(src.buckets())}
    picks = [index.get(int(b.timestamp())) for b in dst.buckets()]

    def lay(values: Any) -> Any:
        if not isinstance(values, list) or len(values) != n_src:
            return values
        return [None if i is None else values[i] for i in picks]

    out = dict(sig)
    out["apps"] = {app: {k: lay(v) for k, v in s.items()} for app, s in (sig.get("apps") or {}).items()}
    if isinstance(sig.get("rds"), dict):
        out["rds"] = {k: lay(v) for k, v in sig["rds"].items()}
    return out


async def _signals(redis: Any, rng: TimeRange, *, previous: bool = False) -> dict:
    src = fetch_range(rng, previous=previous)

    async def compute() -> dict:
        sig = await asyncio.to_thread(cw_series.collect, src)
        if previous:
            return sig
        # S290: the refused staff session checks over the same span, kept out of the CIS client error rate
        return session_checks.apply(sig, await session_checks.count(redis, src.start, src.end))

    kind = "signals_prev" if previous else "signals"
    name = f"{kind}:{src.key}:{int(src.start.timestamp())}:{int(src.end.timestamp())}:{src.step_s}"
    ttl = PREVIOUS_TTL_S if previous else SIGNALS_TTL_S
    sig = await cache.cached_section(redis, name, ttl, compute, needs_cache=True, key_prefix=KEY_PREFIX)
    return relay(sig, src, rng)


async def _cost(redis: Any, pool: Any, now: datetime) -> dict:
    async def compute() -> dict:
        return await sections.cost(pool, now)

    return await cache.cached_section(redis, "cost", COST_TTL_S, compute, needs_cache=False, key_prefix=KEY_PREFIX)


async def _cards(pool: Any, redis: Any) -> dict[str, dict]:
    from api.services import platform_apps

    if cache.cache_only_active():
        # AA-1198: the background push needs no app cards (no item is built from them), and collect_apps would write
        # the shared App health key from the worker (its own SHA as the api's, no traffic)
        return {}
    try:
        apps = await platform_apps.collect_apps(pool, redis)
        return {a["id"]: a for a in apps.get("apps", [])}
    except Exception as e:  # noqa: BLE001 — the tiles fall back to traffic alone
        logger.warning("ops_status_cards_failed", error=repr(e)[:200])
        return {}


async def _health(pool: Any, now: datetime) -> dict[str, dict]:
    fresh_after = store.fresh_since(now)
    rows = await store.latest(pool, ["app_health"], now - timedelta(days=th.history_days()))
    return {r["subject"]: {"state": r["state"] if r["sampled_at"] >= fresh_after else "no_sample",
                           "reason": clean(r["value"].get("reason"), 300),
                           "reasons": clean_reasons(r["value"].get("reasons")),
                           "sampled_at": r["sampled_at"].isoformat()}
            for r in rows}


def series_view(sig: dict, rng: TimeRange) -> dict:
    """The charts' data: step times, per-app series, the rds series stay in resources. Pure."""
    if sig.get("status") != "ok":
        return {k: v for k, v in sig.items() if k in ("status", "reason", "message")}
    apps = {}
    for app, s in (sig.get("apps") or {}).items():
        if not s.get("measured"):
            apps[app] = {"measured": False}
            continue
        req = s.get("requests") or []
        err = s.get("errors") or []
        minutes = rng.step_s / 60.0
        apps[app] = {"measured": True,
                     "rate_per_min": [None if v is None else round(v / minutes, 3) for v in req],
                     "error_pct": [None if r is None or not r or e is None else round(100.0 * e / r, 3)
                                   for r, e in zip(req, err)],
                     "requests": req, "p95_ms": s.get("p95_ms") or []}
    return {"status": "ok", "as_of": sig.get("as_of"), "apps": apps}


def freshness(name: str, section: dict, now: datetime, factor: float) -> dict:
    """One row of Sources and freshness. Pure."""
    refresh = int(section.get("refresh_s") or SIGNALS_TTL_S)
    as_of = section.get("as_of")
    stale = None
    if as_of:
        try:
            age = (now - datetime.fromisoformat(str(as_of).replace("Z", "+00:00"))).total_seconds()
            stale = age > factor * refresh
        except ValueError:
            stale = None
    state = section.get("status")
    if state == "ok" and stale:
        state = "stale"
    return {"section": name, "source": SOURCES.get(name, ""), "refresh_s": refresh, "as_of": as_of,
            "state": state, "reason": section.get("reason")}


async def _tile_inputs(pool: Any, redis: Any, rng: TimeRange, now: datetime) -> tuple[dict, dict, dict]:
    """What the app tiles need besides the signals: the app cards, the activity of the range, the health samples."""
    cards, acts, health = await asyncio.gather(
        _cards(pool, redis), sections.run("activity", sections.activity(pool, rng)), _health(pool, now))
    return cards, acts if isinstance(acts, dict) and "status" not in acts else {}, health


async def _none() -> None:
    return None


def _collectors(pool: Any, redis: Any, rng: TimeRange, now: datetime, sig: dict,
                authorization: Optional[str]) -> dict[str, Callable[[], Awaitable[dict]]]:
    """The reader of each section that has one of its own (``signals`` and ``apps`` come from the first reads). Each is
    called only when the part reads the section."""
    return {
        "runtimes": lambda: sections.runtimes(pool, rng, now),
        "resources": lambda: sections.resources(pool, sig, rng, now),
        "jobs": lambda: sections.jobs(pool, rng, authorization),
        "ai": lambda: sections.ai(pool, rng, now, authorization),
        "cost": lambda: _cost(redis, pool, now),
        "events": lambda: _events(pool, rng),
        "delivery": lambda: sections.delivery(pool, now),
        "changes": lambda: _changes(pool, rng, now),
        "forecast": lambda: forecast.collect(pool, redis, now),
        "anomaly": lambda: anomaly.collect(pool, redis, now),
        "slo": lambda: slo.collect(pool, redis, now),
        "external": lambda: external.collect(pool, rng, now),
    }


async def _acks(pool: Any, rng: TimeRange, now: datetime) -> tuple[Any, list]:
    """(the set-aside state in force or None when it could not be read, the ack trail of the range)."""
    in_force, trail = await asyncio.gather(_guarded(acks.read_in_force(pool, now), None),
                                           _guarded(acks.history(pool, rng.start), []))
    return in_force, trail


def _signals_section(sig: dict, rng: TimeRange, sig_prev: Optional[dict], prev: Optional[TimeRange],
                     events_rows: list[dict], chg: Optional[dict]) -> dict:
    """The charts' section: the series, the previous period, deploy ticks, alarm bands and change annotations (left
    out when the part does not read the changes, so "not read" never looks like "no change"). Pure."""
    out = {**series_view(sig, rng), "refresh_s": SIGNALS_TTL_S}
    if prev is not None:
        out["previous"] = {**series_view(sig_prev or {}, prev), "range": prev.as_dict()}
    out["deploys"] = [{"t": e["t"], "app": e["app"], "text": e["text"]} for e in events_rows if e["lane"] == "deploy"]
    out["alarm_bands"] = [{"start": e["t"], "end": e.get("t2"), "app": e["app"], "severity": e["severity"],
                           "text": e["text"]} for e in events_rows if e["kind"] == "alarm"]
    if chg is not None:
        out["annotations"] = annotations(chg)
    return out


def _verdict_block(secs: dict, thresholds: dict, events_rows: list[dict], ack_rows: Any, trail: list) -> dict:
    """The verdict and the ack block of an answer that has them. Pure."""
    acks_ok = ack_rows is not None   # AA-1198: the push sends nothing when the set-aside state is unknown
    in_force, names = ack_rows if acks_ok else ({}, {})
    return {"verdict": verdict.decide(secs, thresholds, events_rows, in_force, names),
            "acks": {"rules": thresholds["acks"], "recent": trail, "read_ok": acks_ok}}


async def build_status(pool: Any, redis: Any = None, *, range_key: Optional[str] = None, start: Optional[str] = None,
                       end: Optional[str] = None, compare: bool = False, authorization: Optional[str] = None,
                       now: Optional[datetime] = None, can_ack: bool = False, part: Optional[str] = None) -> dict:
    """The whole page, or the ``part`` of it one tab shows (:data:`PARTS`). RangeError on a range the page cannot show
    (the router answers 422)."""
    plan = PARTS[part]
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    rng = range_of(range_key, start, end, now)
    prev = rng.previous() if compare and plan.previous else None

    sig, sig_prev, tiles = await asyncio.gather(
        _signals(redis, rng), _signals(redis, prev, previous=True) if prev else _none(),
        _tile_inputs(pool, redis, rng, now) if "apps" in plan.reads else _none())
    collectors = _collectors(pool, redis, rng, now, sig, authorization)
    names = [n for n in plan.reads if n in collectors]
    *rows, ack_state = await asyncio.gather(*(sections.run(n, collectors[n]()) for n in names),
                                            _acks(pool, rng, now) if plan.verdict else _none())
    read = dict(zip(names, rows))
    ev = read["events"]
    events_rows = ev.get("data", []) if ev.get("status") == "ok" else []
    read["signals"] = _signals_section(sig, rng, sig_prev, prev, events_rows, read.get("changes"))
    if tiles is not None:
        read["apps"] = sections.ok(sections.app_tiles(sig, *tiles), 300, as_of=_as_of(sig, now))
    thresholds = th.snapshot()
    factor = th.stale_factor()
    out = {
        "generated_at": now.isoformat(),
        "environment": cw_series.cloudwatch.environment(),
        "range": rng.as_dict(),
        "previous": prev.as_dict() if prev else None,
        "buckets": [b.isoformat() for b in rng.buckets()],
        "thresholds": thresholds,
        "sections": {n: read[n] for n in plan.shows},
        "sources": [freshness(n, read[n], now, factor) for n in plan.reads],
        "viewer": {"can_ack": bool(can_ack)},
    }
    if ack_state is not None:
        out.update(_verdict_block(read, thresholds, events_rows, *ack_state))
    if plan.pipelines:
        out["pipelines"] = await pipelines.collect(pool, read.get("delivery"), now, factor)
    return out


def annotations(chg: dict) -> list[dict]:
    """The chart markers of the range: one per change (time, type, app, short title). Pure."""
    if not isinstance(chg, dict) or chg.get("status") != "ok":
        return []
    return [{"t": r["t"], "type": r["type"], "app": r["app"], "text": r["title"], "id": r["id"]}
            for r in (chg.get("data") or {}).get("rows") or [] if r.get("t")]


async def _guarded(coro: Any, fallback: Any) -> Any:
    try:
        return await coro
    except asyncio.CancelledError:
        raise
    except Exception as e:  # noqa: BLE001 — acks are an overlay: the page still answers without them
        logger.warning("ops_status_acks_failed", error=repr(e)[:200])
        return fallback


async def _changes(pool: Any, rng: TimeRange, now: datetime) -> dict:
    return sections.ok(await changes.collect(pool, rng), 300, as_of=now)


def _as_of(sig: dict, now: datetime) -> datetime:
    try:
        return datetime.fromisoformat(str(sig.get("as_of")).replace("Z", "+00:00"))
    except ValueError:
        return now


async def _events(pool: Any, rng: TimeRange) -> dict:
    ev, bells, failures = await sections.event_sources(pool, rng)
    return sections.ok(sections.event_rows(ev, bells, failures), 300)


__all__ = ["RangeError", "build_status", "range_of"]
