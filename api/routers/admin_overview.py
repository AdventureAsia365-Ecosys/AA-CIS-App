"""AA-664 — Admin Overview dashboard: one whole-system snapshot in a single endpoint.

`GET /admin/overview` aggregates six sections — pipeline funnel (per country, 7-day deltas),
intelligence (atoms/segments/routes/hubs + research coverage), tenants, jobs, cost vs budget,
and alerts — cached in Redis for 60s. Every widget on the page links to its own detail page;
this endpoint only supplies the numbers.

Reuses existing building blocks rather than re-deriving them:
  - intelligence counts: the same SQL as admin_dashboard.dashboard_summary (platform-wide).
  - jobs: the admin_job_runner.summary SQL over shared.job + queue.worker_health.
  - cost: shared.cost_guard.day_spend + shared.spend_budget (same as admin_budgets.list_budgets), the
    month-to-date AI spend per provider from api.services.platform_cost (raw + rolled-up days, provider families:
    every bedrock* provider counts as "bedrock", ``typesafe`` counts as "jev" — S243 finding 5; today's Jev spend
    is read here from llm_call_log, display only), and the stored DFS balance snapshot.
  - jobs: ``workers_alive`` counts only workers alive NOW (same rule as /admin/platform/apps and the deploy smoke:
    ``shared.job_worker`` row not stopped and seen in the last 60 s — S243 finding 2); queue depth / running now are
    job counts (they used to count job kinds).
  - alerts: unread admin-targeted rows in shared.notifications.
Only the per-country funnel (section 1) needs new SQL, because no existing endpoint produces it.
"""
from __future__ import annotations

import json
from datetime import datetime
from typing import Literal, Optional
from uuid import UUID

import asyncpg
import structlog
from fastapi import APIRouter, Depends, Header, HTTPException, Path, Query, Request
from pydantic import BaseModel, Field

from api.core.staff_authz import staff_policy

from api.routers.admin import verify_admin_secret
from api.services import platform_cost
from api.services.ops_overview import build_ops_overview
from api.services import ops_status
from shared.cost_guard import PROVIDERS, day_spend
from shared.jobs import queue

logger = structlog.get_logger()

# AA-882 (GĐ3): staff_policy narrows every route listed in api/core/staff_authz.py POLICY by role.
router = APIRouter(prefix="/admin/overview", tags=["admin-overview"], dependencies=[Depends(staff_policy)])

_CACHE_KEY = "admin:overview:v1"
_CACHE_TTL_S = 60  # technical-constant: cache refresh of a read (Redis TTL)

# Master Content is owned by the aa_internal sentinel tenant.
_AA_INTERNAL = "00000000-0000-0000-0000-000000000001"

# ── Section 1: per-country pipeline funnel ──────────────────────────────────────────────────
# raw (active) → S1 generated → in review (pending) → published (master) → atomized, by country,
# each with the count added in the last 7 days (delta). published_tours has no country, so it is
# joined back to raw_tours; atoms are read through v_active_tour_atoms (migration 203).
# Every stage counts only tours whose raw row is still active (_ACTIVE_RAW), so a later stage can
# never exceed the raw column (S244: a trashed Bhutan tour kept its S1 drafts and showed 33 vs 32).
_ACTIVE_RAW = "rt.source_status = 'active' AND rt.deleted_at IS NULL"

_FUNNEL_SQL = f"""
WITH raw_c AS (
    SELECT country,
           count(*) AS raw_active,
           count(*) FILTER (WHERE ingest_at >= now() - interval '7 days') AS raw_7d
    FROM silver_aa_internal.raw_tours
    WHERE source_status = 'active' AND deleted_at IS NULL
    GROUP BY country
),
gen_c AS (
    SELECT rt.country,
           count(DISTINCT gc.tour_id) AS generated,
           count(DISTINCT gc.tour_id) FILTER (WHERE gc.created_at >= now() - interval '7 days') AS generated_7d
    FROM silver_aa_internal.generated_content gc
    JOIN silver_aa_internal.raw_tours rt ON rt.tour_id = gc.tour_id
    WHERE {_ACTIVE_RAW}
    GROUP BY rt.country
),
rev_c AS (
    SELECT rt.country, count(DISTINCT rq.tour_id) AS in_review
    FROM silver_aa_internal.review_queue rq
    JOIN silver_aa_internal.raw_tours rt ON rt.tour_id = rq.tour_id
    -- AA-1127 (C1): Master Content's queue only, like the Review Queue and its nav badge (admin_pipeline/review.py);
    -- an agency's T2 review rows (same table) made the funnel read 75 against the queue's 73
    WHERE rq.review_status = 'pending' AND rq.tenant_id = '{_AA_INTERNAL}'::uuid AND {_ACTIVE_RAW}
    GROUP BY rt.country
),
pub_c AS (
    SELECT rt.country,
           count(DISTINCT pt.tour_id) AS published,
           -- published or re-published in 7 days: published_at is the FIRST publish and stays put on a rewrite
           -- (AA-645 d06, migration 273); updated_at moves on every publish / promote.
           count(DISTINCT pt.tour_id) FILTER (WHERE pt.updated_at >= now() - interval '7 days') AS published_7d
    FROM gold_aa_internal.published_tours pt
    JOIN silver_aa_internal.raw_tours rt ON rt.tour_id = pt.tour_id
    WHERE pt.tenant_id = $1::uuid AND pt.master_status <> 'trashed' AND {_ACTIVE_RAW}
    GROUP BY rt.country
),
atom_c AS (
    SELECT rt.country, count(DISTINCT ta.tour_id) AS atomized
    FROM acp_contract.v_active_tour_atoms ta
    JOIN silver_aa_internal.raw_tours rt ON rt.tour_id = ta.tour_id
    WHERE {_ACTIVE_RAW}
    GROUP BY rt.country
)
SELECT
    coalesce(raw_c.country, 'Unknown')                 AS country,
    coalesce(raw_c.raw_active, 0)                      AS raw_active,
    coalesce(raw_c.raw_7d, 0)                           AS raw_7d,
    coalesce(gen_c.generated, 0)                        AS generated,
    coalesce(gen_c.generated_7d, 0)                     AS generated_7d,
    coalesce(rev_c.in_review, 0)                        AS in_review,
    coalesce(pub_c.published, 0)                        AS published,
    coalesce(pub_c.published_7d, 0)                     AS published_7d,
    coalesce(atom_c.atomized, 0)                        AS atomized
FROM raw_c
LEFT JOIN gen_c  ON gen_c.country  = raw_c.country
LEFT JOIN rev_c  ON rev_c.country  = raw_c.country
LEFT JOIN pub_c  ON pub_c.country  = raw_c.country
LEFT JOIN atom_c ON atom_c.country = raw_c.country
ORDER BY raw_c.raw_active DESC, raw_c.country
"""

# ── Section 2: intelligence totals (platform-wide — same SQL as dashboard_summary) ──────────
_INTEL_SQL = """
SELECT
    (SELECT count(*) FROM acp_contract.tour_atoms
      WHERE NOT deleted AND NOT is_empty_marker)                          AS atom_count,
    (SELECT count(DISTINCT asm.segment_id)
       FROM acp_contract.atom_segment_member asm
       JOIN acp_contract.tour_atoms ta ON ta.atom_id = asm.atom_id
      WHERE NOT ta.deleted AND NOT ta.is_empty_marker)                    AS segment_count,
    (SELECT count(*) FROM acp_contract.route WHERE superseded_at IS NULL) AS route_count,
    (SELECT count(DISTINCT h.hub_id)
       FROM acp_contract.hub h
       JOIN acp_contract.route r ON r.hub_id = h.hub_id
      WHERE r.superseded_at IS NULL)                                      AS hub_count,
    -- AA-734: current rows only (no dip during recompute)
    (SELECT count(*) FROM acp_contract.atom_ranking WHERE superseded_at IS NULL) AS score_count
"""

# Research coverage: distinct places researched vs how many are stale (>30 days old).
_RESEARCH_SQL = """
SELECT
    (SELECT count(DISTINCT canonical_place) FROM acp_contract.segment_research_log
      WHERE tier = 'volume')                                                         AS places_researched,
    (SELECT count(DISTINCT canonical_place) FROM acp_contract.segment_research_log
      WHERE tier = 'volume' AND researched_at < now() - interval '30 days')         AS places_stale,
    (SELECT count(*) FROM acp_contract.search_demand)                               AS demand_rows,
    (SELECT max(researched_at) FROM acp_contract.segment_research_log)              AS last_researched
"""

# ── Section 3: tenants ──────────────────────────────────────────────────────────────────────
_TENANTS_SQL = """
SELECT
    (SELECT count(*) FROM shared.tenants WHERE is_active)                                     AS active_tenants,
    (SELECT count(*) FROM gold_aa_internal.tenant_tour_versions
      WHERE created_at >= now() - interval '7 days')                                          AS rewrites_7d,
    (SELECT count(*) FROM acp_shared.content_piece
      WHERE created_at >= now() - interval '7 days')                                          AS pieces_7d,
    (SELECT count(*) FROM acp_shared.publish_log
      WHERE published_at >= now() - interval '7 days' AND status = 'published')               AS published_pieces_7d
"""

# Quota outliers: tenants over their alert threshold this billing month (view already computes %).
_QUOTA_SQL = """
SELECT tenant_name, plan_tier,
       round(coalesce(quota_tours_pct, 0)::numeric, 1)  AS quota_tours_pct,
       round(coalesce(quota_calls_pct, 0)::numeric, 1)  AS quota_calls_pct
FROM shared.v_tenant_monthly_usage
WHERE coalesce(quota_tours_pct, 0) >= 80 OR coalesce(quota_calls_pct, 0) >= 80
ORDER BY greatest(coalesce(quota_tours_pct, 0), coalesce(quota_calls_pct, 0)) DESC
LIMIT 10
"""

# ── Section 5: month-to-date DataForSEO (AI per provider comes from api.services.platform_cost) ─────────
# Today's Jev spend for the provider table. Jev decisions are logged as provider "typesafe"
# (shared/llm_client/decide.py). AA-642 (S0): shared.cost_guard's "jev" day spend uses the same filter, and decide.py
# checks it against the jev/global daily cap before each ask.
_JEV_DAY_SPEND_SQL = """
SELECT coalesce(sum(cost_usd), 0)::float AS cost_usd
FROM shared.llm_call_log
WHERE lower(provider) IN ('typesafe', 'jev')
  AND created_at >= date_trunc('day', now() AT TIME ZONE 'utc') AT TIME ZONE 'utc'
"""

_MTD_DFS_SQL = """
SELECT coalesce(sum(cost_usd), 0)::float AS cost_usd
FROM shared.dfs_call_log
WHERE created_at >= date_trunc('month', now() AT TIME ZONE 'utc') AT TIME ZONE 'utc'
"""

# ── Section 6: recent unread admin alerts ───────────────────────────────────────────────────
_ALERTS_SQL = """
SELECT event_type, entity_type, entity_id, payload, created_at
FROM shared.notifications
WHERE target_roles && ARRAY['admin'] AND is_read = FALSE
ORDER BY created_at DESC
LIMIT 20
"""


def _iso(v):
    return v.isoformat() if hasattr(v, "isoformat") else v


def worker_counts(health: dict) -> tuple[int, int, int]:
    """(workers alive now, queued jobs, running jobs) from queue.worker_health. "Alive" is the row's own ``alive``
    flag (not stopped, seen in the last WORKER_ALIVE_SECONDS): the rule of /admin/platform/apps and the deploy smoke.
    ``worker_health`` lists up to 20 recent workers, dead ones included, and groups jobs by kind."""
    alive = sum(1 for w in health.get("workers", []) if w.get("alive"))
    queued = sum(int(q.get("n") or 0) for q in health.get("queued", []))
    running = sum(int(r.get("n") or 0) for r in health.get("running", []))
    return alive, queued, running


async def _build_overview(pool) -> dict:
    async with pool.acquire() as conn:
        funnel_rows = await conn.fetch(_FUNNEL_SQL, _AA_INTERNAL)
        intel = await conn.fetchrow(_INTEL_SQL)
        research = await conn.fetchrow(_RESEARCH_SQL)
        tenants = await conn.fetchrow(_TENANTS_SQL)
        quota_rows = await conn.fetch(_QUOTA_SQL)
        budget_rows = await conn.fetch(
            "SELECT provider, scope, per_run_usd, per_day_usd, hard_stop, alert_pct "
            "FROM shared.spend_budget ORDER BY provider, scope")
        spent_today = {p: round(await day_spend(conn, p), 4) for p in PROVIDERS}
        spent_today["jev"] = round(float(await conn.fetchval(_JEV_DAY_SPEND_SQL) or 0.0), 4)
        mtd_dfs = await conn.fetchval(_MTD_DFS_SQL)
        alert_rows = await conn.fetch(_ALERTS_SQL)

    # jobs: counts per status (last 30d) + live worker/queue health
    job_rows = await pool.fetch(
        "SELECT status, count(*)::int AS n FROM shared.job "
        "WHERE created_at >= now() - interval '30 days' GROUP BY status")
    job_counts: dict[str, int] = {r["status"]: r["n"] for r in job_rows}
    try:
        health = await queue.worker_health(pool)
        workers_alive, queue_depth, running_now = worker_counts(health)
    except Exception as e:  # worker health must never sink the whole overview
        logger.warning("overview_worker_health_failed", error=str(e)[:200])
        workers_alive = queue_depth = running_now = None

    # DFS balance (stored snapshot, never a live DFS call)
    dfs_balance = None
    try:
        from shared.dfs_client.balance import read_latest_balance
        dfs_balance = await read_latest_balance(pool)
    except Exception as e:
        logger.warning("overview_dfs_balance_failed", error=str(e)[:200])

    # month-to-date AI per provider family: the cost module's own query (raw + rolled-up days), so the sum equals
    # the AI column of /admin/platform/cost for this month.
    mtd = await platform_cost.ai_spend_by_provider(pool)
    mtd_by_provider: dict[str, float] = dict(mtd["by_provider"])
    mtd_by_provider["dfs"] = round(float(mtd_dfs or 0.0), 4)

    budgets = []
    for r in budget_rows:
        d = dict(r)
        for k in ("per_run_usd", "per_day_usd"):
            d[k] = float(d[k]) if d[k] is not None else None
        budgets.append(d)

    return {
        "pipeline_funnel": [dict(r) for r in funnel_rows],
        "intelligence": {**dict(intel),
                         "research": {k: _iso(v) for k, v in dict(research).items()}},
        "tenants": {**dict(tenants),
                    "quota_outliers": [dict(r) for r in quota_rows]},
        "jobs": {"counts": job_counts, "workers_alive": workers_alive,
                 "queue_depth": queue_depth, "running_now": running_now},
        "cost": {"spent_today_usd": spent_today,
                 "month_to_date_usd": mtd_by_provider,
                 "month_to_date_breakdown": mtd["breakdown"],
                 "ai_month_to_date_usd": mtd["total_usd"],
                 "budgets": budgets,
                 "dfs_balance": dfs_balance},
        "alerts": [{"event_type": r["event_type"], "entity_type": r["entity_type"],
                    "entity_id": r["entity_id"],
                    "payload": r["payload"], "created_at": _iso(r["created_at"])}
                   for r in alert_rows],
    }


@router.get("", summary="Whole-system overview (cached 60s)")
async def get_overview(request: Request, x_admin_secret: str = Header(None)):
    verify_admin_secret(x_admin_secret)
    redis = getattr(request.app.state, "redis", None)
    if redis is not None:
        try:
            cached = await redis.get(_CACHE_KEY)
            if cached:
                data = json.loads(cached)
                data["_cached"] = True
                return data
        except Exception as e:
            logger.warning("overview_cache_read_failed", error=str(e)[:200])

    data = await _build_overview(request.app.state.pool)
    data["_cached"] = False
    if redis is not None:
        try:
            await redis.set(_CACHE_KEY, json.dumps(data, default=str), ex=_CACHE_TTL_S)
        except Exception as e:
            logger.warning("overview_cache_write_failed", error=str(e)[:200])
    return data


@router.get("/ops", summary="Ops overview: app health, TripPlanner, Booking funnel, cost per app")
async def get_ops_overview(request: Request, x_admin_secret: str = Header(None)):
    """The business view on top of /admin/overview (admin-only, ops.read). Four sections, each cached on its own
    (health/TripPlanner/Booking 5 min, cost 15 min) and each degrading to ``status: unavailable`` with a plain
    ``message`` instead of failing the call. See api/services/ops_overview/__init__.py for sources and cost.
    Not a machine route: the CI smoke keeps using GET /admin/overview."""
    verify_admin_secret(x_admin_secret)
    redis = getattr(request.app.state, "redis", None)
    return await build_ops_overview(request.app.state.pool, redis)


@router.get("/status", summary="Ecosystem status: verdict, apps, signals, runtimes, jobs, AI, cost, events")
async def get_ecosystem_status(
    request: Request,
    range_: str = Query("24h", alias="range", pattern="^(1h|6h|24h|7d|custom)$",
                        description="1h, 6h, 24h, 7d or custom (then from and to)"),
    from_: str | None = Query(None, alias="from", max_length=40, description="ISO date-time with a zone (custom)"),
    to: str | None = Query(None, max_length=40, description="ISO date-time with a zone (custom)"),
    compare: bool = Query(False, description="add the previous period of the same length to the signals"),
    part: str | None = Query(None, pattern="^(now|trends|reference)$",
                             description="only what one tab shows: now (verdict, apps; never compares), trends "
                                         "(charts, changes, cost, AI, forecast, jobs) or reference (services, "
                                         "resources, external checks, delivery, events; never compares); omitted: "
                                         "everything"),
    x_admin_secret: str = Header(None),
):
    """The Ecosystem status page (admin-only, ops.read). Every section carries its own ``as_of`` and degrades on its
    own; a signal with no source yet is ``not_measured``, never green. See api/services/ops_status/__init__.py.
    ``part`` reads and answers only what one tab shows (``ops_status.PARTS``).
    422 for a range the page cannot show (reversed, in the future, older than cis.ops.status_history_days)."""
    verify_admin_secret(x_admin_secret)
    from api.services.platform_apps import relay_authorization

    try:
        return await ops_status.build_status(request.app.state.pool, getattr(request.app.state, "redis", None),
                                             range_key=range_, start=from_, end=to, compare=compare, part=part,
                                             authorization=relay_authorization(request),
                                             can_ack=await _can_ack(request))
    except ops_status.RangeError as e:
        raise HTTPException(status_code=422, detail={"code": "bad_range", "message": str(e)}) from e


# ── AA-1141 (P1): ack / snooze / mute of a Needs-attention item, and saved views ─────────────────────────────────────

ACK_ROUTE = "/admin/overview/status/acks"
_ITEM_ID = r"^[A-Za-z0-9_.:@ -]{1,200}$"


class AckBody(BaseModel):
    item_id: str = Field(..., min_length=1, max_length=200, pattern=_ITEM_ID)
    action: Literal["ack", "snooze", "mute"]
    until: Optional[datetime] = Field(None, description="mute, or snooze until tomorrow: when it ends (ISO with a "
                                                        "zone)")
    snooze_hours: Optional[int] = Field(None, ge=1, le=168, description="snooze: one of the lengths offered "
                                        "(cis.ops.status_snooze_choices_hours); the end is computed by the API")
    reason: str = Field(..., max_length=2000)
    range: Literal["1h", "6h", "24h", "7d"] = Field("24h", description="the page's range (the item ids depend on it)")


class ClearBody(BaseModel):
    reason: Optional[str] = Field(None, max_length=2000)


class ViewBody(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    query: dict = Field(default_factory=dict)


def _actor(request: Request) -> str:
    from api.core.tenant_scope import staff_id_of

    sid = staff_id_of(request)
    return f"admin:{sid}" if sid else "admin"


async def _business_owner_state(request: Request) -> Optional[bool]:
    """Is the caller the business owner (``shared.admin_users.is_business_owner``)? None when it cannot be read: the
    page then hides the buttons and a write is refused (fail closed, unlike the assistant's read-only Summary rule)."""
    from api.core.tenant_scope import staff_id_of
    from api.services.ops_assist.evidence import BUSINESS_OWNER_SQL

    sid = staff_id_of(request)
    if not sid:
        return False
    try:
        return bool(await request.app.state.pool.fetchval(BUSINESS_OWNER_SQL, sid))
    except Exception as e:  # noqa: BLE001
        logger.warning("ops_status_business_owner_read_failed", error=repr(e)[:200])
        return None


async def _can_ack(request: Request) -> bool:
    """The caller may ack (the page shows the buttons): the ack route's policy passes for this principal (ops.write,
    not read-only, not a view-as session, not a read-only E2E identity) and the caller is not the business owner."""
    from api.core.staff_authz import denial_reason, principal_from_role, request_staff_identity

    principal = principal_from_role(request.headers.get("x-admin-role"), request_staff_identity(request))
    if principal.kind != "staff" or denial_reason(principal, "POST", ACK_ROUTE) is not None:
        return False
    return await _business_owner_state(request) is False


async def _refuse_business_owner(request: Request) -> None:
    state = await _business_owner_state(request)
    if state is None:
        raise HTTPException(status_code=503, detail={"code": "staff_unknown",
                                                     "message": "Your staff record could not be read; try again"})
    if state:
        raise HTTPException(status_code=403, detail={"code": "business_owner_reads_only",
                                                     "message": "The business owner reads the status page; the "
                                                                "people on duty acknowledge alerts"})


@router.post("/status/acks", summary="Acknowledge, snooze or mute one Needs-attention item (audited)")
async def post_status_ack(body: AckBody, request: Request, x_admin_secret: str = Header(None)):
    """ops.write, never the business owner. The item must be on the status page now (404 otherwise); the reason must
    be at least ``cis.ops.status_ack_reason_min_chars`` characters; a snooze lasts ``snooze_hours`` (one of
    ``cis.ops.status_snooze_choices_hours``) or ends at ``until`` the next morning, a mute at ``until`` (at most
    ``cis.ops.status_mute_max_days`` ahead), an ack after ``cis.ops.status_ack_hours``. One audit row per write."""
    verify_admin_secret(x_admin_secret)
    await _refuse_business_owner(request)
    from api.services.ops_assist.evidence import find_item
    from api.services.ops_status import acks
    from api.services.platform_apps import relay_authorization

    pool = request.app.state.pool
    status = await ops_status.build_status(pool, getattr(request.app.state, "redis", None), range_key=body.range,
                                           authorization=relay_authorization(request))
    item = find_item(status, body.item_id)
    if item is None:
        raise HTTPException(status_code=404, detail={"code": "no_such_item",
                                                     "message": "No item with this id on the status page now"})
    try:
        out = await acks.set_ack(pool, item=item, action=body.action, until=body.until, reason=body.reason,
                                 actor=_actor(request), snooze_hours=body.snooze_hours)
    except acks.AckError as e:
        raise HTTPException(status_code=422, detail={"code": e.code, "message": str(e)}) from e
    except asyncpg.exceptions.UndefinedTableError as e:
        raise HTTPException(status_code=503, detail={"code": "not_migrated", "message": acks.NOT_MIGRATED}) from e
    logger.info("ops_status_ack", item_id=body.item_id, action=body.action, until=out["until"])
    return out


@router.post("/status/acks/{item_id}/clear", summary="End the ack, snooze or mute of one item now (audited)")
async def post_status_ack_clear(body: ClearBody, request: Request,
                                item_id: str = Path(..., pattern=_ITEM_ID),
                                x_admin_secret: str = Header(None)):
    """ops.write, never the business owner. 404 when nothing is in force for the item."""
    verify_admin_secret(x_admin_secret)
    await _refuse_business_owner(request)
    from api.services.ops_status import acks

    try:
        out = await acks.clear(request.app.state.pool, item_id=item_id, actor=_actor(request), reason=body.reason)
    except asyncpg.exceptions.UndefinedTableError as e:
        raise HTTPException(status_code=503, detail={"code": "not_migrated", "message": acks.NOT_MIGRATED}) from e
    if out is None:
        raise HTTPException(status_code=404, detail={"code": "nothing_in_force",
                                                     "message": "Nothing is set aside for this item now"})
    logger.info("ops_status_ack_cleared", item_id=item_id)
    return out


def _own_staff_id(request: Request) -> str:
    from api.core.tenant_scope import staff_id_of

    sid = staff_id_of(request)
    if not sid:
        raise HTTPException(status_code=403, detail={"code": "no_staff_id",
                                                     "message": "Saved views need a signed-in staff member"})
    return sid


@router.get("/views", summary="The caller's saved views of the status page")
async def get_status_views(request: Request, x_admin_secret: str = Header(None)):
    verify_admin_secret(x_admin_secret)
    from api.services.ops_status import views

    return await views.list_views(request.app.state.pool, _own_staff_id(request))


@router.post("/views", summary="Save (or replace by name) one view of the status page")
async def post_status_view(body: ViewBody, request: Request, x_admin_secret: str = Header(None)):
    verify_admin_secret(x_admin_secret)
    from api.services.ops_status import views

    try:
        return await views.save_view(request.app.state.pool, _own_staff_id(request), body.name, body.query)
    except views.ViewError as e:
        raise HTTPException(status_code=422, detail={"code": e.code, "message": str(e)}) from e
    except asyncpg.exceptions.UndefinedTableError as e:
        raise HTTPException(status_code=503, detail={"code": "not_migrated", "message": views.NOT_MIGRATED}) from e


@router.delete("/views/{view_id}", summary="Delete one of the caller's saved views")
async def delete_status_view(request: Request, view_id: UUID, x_admin_secret: str = Header(None)):
    verify_admin_secret(x_admin_secret)
    from api.services.ops_status import views

    try:
        gone = await views.delete_view(request.app.state.pool, _own_staff_id(request), str(view_id))
    except asyncpg.exceptions.UndefinedTableError as e:
        raise HTTPException(status_code=503, detail={"code": "not_migrated", "message": views.NOT_MIGRATED}) from e
    if gone is None:
        raise HTTPException(status_code=404, detail={"code": "no_such_view", "message": "No such view of yours"})
    return {"deleted": str(view_id)}
