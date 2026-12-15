"""AA-1254 (S308; root ADR 0025 decision 2) — the ``open_items.v1`` fields of the CIS My work summary, read by the
Today page (/admin/today): each queue's band, severity, due time, late and due-today counts, its oldest items by name,
the deploy hold chip and the unread alerts. The My work count itself stays in api/routers/admin_my_work.py.

Bands (the order Today draws): ``late`` → ``due_today`` → ``decide`` → ``do`` → ``watch``. A queue's base band comes
from its My work group (approve → decide; work and platform → do; watch → watch). An item is due when it entered its
queue plus the queue's allowed hours (api/services/today_settings.py, CIS 531); a queue whose oldest item is past due is
``late``, one whose oldest item falls due before 23:59 ICT today is ``due_today``. A watch queue is never late.

A row that carries its own deadline is due then instead (``ItemSource.own_due``; tech lead S309, UAT finding F2): an
assigned Review Queue row is late by its reviewer's due date (review_queue.due_at), as the Review Queue page and its
``?due=late`` filter count it; only the unassigned rows keep the waiting-time rule. So Today and the Review Queue agree.

Same WHERE as the count (the My work parity rule extends to the items): every item source below reads the FROM / WHERE
constant the tile's own counting helper reads (compliance_exceptions.PROPOSED_FROM, tenant_erasure.store
AWAITING_APPROVAL_FROM, review.review_queue_from, supply_content.review SUMMARY_FROM, aa_content.store LIST_FROM,
admin_tenant_compliance.SUMMARY_FROM, ops_status.store OPEN_PROBLEMS_FROM, AA-1406 content_generation.to_publish
TO_PUBLISH_FROM; settings_registry.open_proposals for settings), so the late and due-today counts are parts of the
tile's count and the items are rows of its page.

Labels are names a person reads (a tour, a setting, an agency); never a UUID, pipeline code or issue id. Items never
leave CIS (decision 2 rule 1). Read-only, no LLM.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from typing import Any, Awaitable, Callable, Optional
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

import asyncpg
import structlog

from api.services.bell_scope import bell_visibility_sql

logger = structlog.get_logger()

CONTRACT = "open_items.v1"
ICT = ZoneInfo("Asia/Ho_Chi_Minh")
BANDS: tuple[str, ...] = ("late", "due_today", "decide", "do", "watch")
BASE_BAND = {"approve": "decide", "work": "do", "platform": "do", "watch": "watch"}
SEVERITY = {"late": "danger", "due_today": "warn", "decide": "info", "do": "info", "watch": "neutral"}
# The contract's upper bound of items per queue (decision 2 rule 2), not a policy value.
MAX_ITEMS = 5  # technical-constant: open_items.v1 contract bound


# ── bands and due times (pure) ──────────────────────────────────────────────────────────────────────────────────────


def end_of_today_ict(now: datetime) -> datetime:
    """23:59:59.999999 ICT of ``now``'s ICT day, as an aware UTC instant."""
    day = now.astimezone(ICT).date()
    return datetime.combine(day, time.max, tzinfo=ICT).astimezone(timezone.utc)


def due_at(entered: Optional[datetime], sla_hours: Optional[int]) -> Optional[datetime]:
    """When an item that entered its queue at ``entered`` is due; None without an entry time or an allowed time."""
    if entered is None or not sla_hours:
        return None
    return entered + timedelta(hours=sla_hours)


def band_of(group: str, due: Optional[datetime], now: datetime) -> str:
    """The band of a queue (its oldest item's due time) or of one item (its own)."""
    base = BASE_BAND.get(group, "do")
    if base == "watch" or due is None:
        return base
    if due < now:
        return "late"
    if due <= end_of_today_ict(now):
        return "due_today"
    return base


def cutoffs(now: datetime, sla_hours: int) -> tuple[datetime, datetime]:
    """(late_before, due_today_before): an item that entered before the first is late; before the second, due today."""
    span = timedelta(hours=sla_hours)
    return now - span, end_of_today_ict(now) - span


def queue_fields(group: str, count: Optional[int], oldest_at: Optional[datetime], sla_hours: Optional[int],
                 now: datetime) -> dict:
    """band, severity and due_at of a queue from its count and oldest item (no read)."""
    due = due_at(oldest_at, sla_hours) if count else None
    return due_fields(group, due, now)


def due_fields(group: str, due: Optional[datetime], now: datetime) -> dict:
    """band, severity and due_at of a queue whose earliest due time is ``due``. AA-1406 F3 (S313): a watch queue
    shows no due time, even when its rows carry their own deadline (the writer's "Review Queue: ready to review"
    rows are another person's to decide; a date there read as her deadline)."""
    if BASE_BAND.get(group) == "watch":
        due = None
    band = band_of(group, due, now)
    return {"band": band, "severity": SEVERITY[band], "due_at": due}


def mixed_due(own_earliest: Optional[datetime], oldest_undated: Optional[datetime],
              sla_hours: Optional[int]) -> Optional[datetime]:
    """The earliest due time of a queue whose dated rows carry their own deadline (earliest ``own_earliest``) and
    whose other rows are due by the waiting time (the oldest of them entered at ``oldest_undated``)."""
    dues = [d for d in (own_earliest, due_at(oldest_undated, sla_hours)) if d is not None]
    return min(dues) if dues else None


def item_out(group: str, sla_hours: Optional[int], now: datetime, *, ident: str, label: str, href: str,
             entered: Optional[datetime], type_: str, own_due: Optional[datetime] = None) -> dict:
    """One item; ``own_due`` (the row's own deadline, S309 F2) wins over its entry plus the queue's allowed hours.
    AA-1406 F3: an item of a watch queue has no due time (it is not the viewer's to act on)."""
    due = own_due if own_due is not None else due_at(entered, sla_hours)
    if BASE_BAND.get(group) == "watch":
        due = None
    age = int((now - entered).total_seconds()) if entered is not None else None
    return {"id": ident, "label": label, "type": type_, "href": href, "entered_at": entered,
            "age_s": max(0, age) if age is not None else None, "due_at": due, "band": band_of(group, due, now)}


# ── item sources (same FROM / WHERE as each tile's count) ──────────────────────────────────────────────────────────


@dataclass(frozen=True)
class ItemSource:
    """How to list a queue's items: the count's FROM / WHERE, its parameters, the entry time, the id, the label."""
    from_where: Callable[[], str]
    params: Callable[[Any, Any], Awaitable[list]]
    entered: str
    ident: str
    label: str
    type_: str
    # (row id, the queue's link) -> the item's link
    href: Callable[[str, str], str] = lambda _id, queue_href: queue_href
    # the capability the label needs beyond the tile's own (the name shown is one the queue's page shows only with
    # it); without it the item reads as its type ("Agency content")
    label_needs: Optional[str] = None
    # S309 F2: the row's own deadline (SQL, NULL for a row without one), which wins over the waiting-time rule
    own_due: Optional[str] = None
    # AA-1406: the row's own link and type (SQL), when they differ per row (a tour's wording draft or fact draft, a
    # hand-made tour in the content workspace or a sheet tour in Master Content); None = ``href`` / ``type_``
    link: Optional[str] = None
    type_sql: Optional[str] = None


async def _no_params(_conn, _viewer) -> list:
    return []


def _ce_from() -> str:
    from api.services import compliance_exceptions
    return compliance_exceptions.PROPOSED_FROM


async def _ce_params(conn, viewer) -> list:
    from api.services import compliance_exceptions
    return [await compliance_exceptions.proposed_own(conn, viewer.actor)]


def _erasure_from() -> str:
    from services.tenant_erasure import store
    return store.AWAITING_APPROVAL_FROM


def _erasure_entered() -> str:
    from services.tenant_erasure import store
    return store.AWAITING_APPROVAL_ENTERED


def _review_from() -> str:
    from api.routers.admin_pipeline.review import NO_POLICY_FILTER, review_queue_from
    return review_queue_from(status="pending", policy=NO_POLICY_FILTER)[0]


async def _review_params(_conn, _viewer) -> list:
    from api.routers.admin_pipeline.review import NO_POLICY_FILTER, review_queue_from
    return list(review_queue_from(status="pending", policy=NO_POLICY_FILTER)[1])


def _supply_from() -> str:
    from services.supply_content import review
    return review.SUMMARY_FROM


def _supply_entered() -> str:
    from services.supply_content import review
    return review.SUMMARY_ENTERED


def _supply_params(**filt: Any):
    async def params(_conn, _viewer) -> list:
        from services.supply_content import review
        return list(review.summary_params(**filt))
    return params


def _aa_content_from() -> str:
    from services.aa_content import store
    return store.LIST_FROM


async def _aa_content_params(_conn, _viewer) -> list:
    from services.aa_content import store
    return list(store.summary_params(status="draft"))


def _holds_from() -> str:
    from api.routers import admin_tenant_compliance
    return admin_tenant_compliance.SUMMARY_FROM


async def _holds_params(_conn, _viewer) -> list:
    from api.routers import admin_tenant_compliance
    return list(admin_tenant_compliance.summary_params(state="open"))


def _ops_from() -> str:
    from api.services.ops_status import store
    return store.OPEN_PROBLEMS_FROM


async def _ops_params(_conn, _viewer) -> list:
    from api.services.ops_status import store
    return [list(store.OPEN_PROBLEM_KINDS)]


def _to_publish_from() -> str:
    from services.content_generation import to_publish
    return to_publish.TO_PUBLISH_FROM


def _to_publish_params(mine: bool):
    async def params(_conn, viewer) -> list:
        from services.content_generation import to_publish
        return to_publish.params(getattr(viewer, "actor", None), mine)
    return params


def _to_publish_source(mine: bool) -> ItemSource:
    from services.content_generation import to_publish
    return ItemSource(_to_publish_from, _to_publish_params(mine), to_publish.ENTERED, to_publish.IDENT,
                      to_publish.LABEL, "Tour content", link=to_publish.LINK, type_sql=to_publish.TYPE_SQL)


def _review_href(tour_id: str, _queue_href: str) -> str:
    return "/admin/review?" + urlencode({"policy": "none", "tour_id": tour_id})


_TENANT_NAME = "(SELECT t.name FROM shared.tenants t WHERE t.tenant_id = {col})"

SOURCES: dict[str, ItemSource] = {
    "compliance_exceptions_to_approve": ItemSource(
        _ce_from, _ce_params, "proposed_at", "exception_id", "title", "Compliance exception"),
    "erasure_to_approve": ItemSource(
        _erasure_from, _no_params, "", "r.request_id",
        "coalesce(" + _TENANT_NAME.format(col="r.tenant_id") + ", 'Tenant')", "Data erasure"),
    "review_waiting": ItemSource(
        _review_from, _review_params, "rq.created_at", "rq.tour_id",
        "coalesce((SELECT pt.aa_name FROM gold_aa_internal.published_tours pt WHERE pt.tour_id = rq.tour_id), "
        "rt.src_name)", "Tour", _review_href, own_due="rq.due_at"),
    "supply_drafts": ItemSource(
        _supply_from, _supply_params(has_draft=True), "", "e.id", "e.title", "Hotel or service"),
    "supply_no_description": ItemSource(
        _supply_from, _supply_params(status="draft"), "", "e.id", "e.title", "Hotel or service"),
    "aa_content_drafts": ItemSource(
        _aa_content_from, _aa_content_params, "nv.created_at", "i.content_id", "coalesce(nv.title, i.group_key)",
        "AA content"),
    "compliance_holds": ItemSource(
        _holds_from, _holds_params, "f.created_at", "f.flag_id",
        "coalesce(" + _TENANT_NAME.format(col="f.tenant_id") + ", 'Agency content')", "Agency content",
        label_needs="tenant_content.read"),
    "ops_open_problems": ItemSource(
        _ops_from, _ops_params, "occurred_at", "event_id", "title", "Platform problem"),
    # AA-1406: tour wording sent for approval and open fact drafts (never the viewer's own); the writer's own ones
    "content_to_publish": _to_publish_source(False),
    "sent_for_approval": _to_publish_source(True),
}
# Sources whose entry time is a helper constant (read at call time, never copied).
_ENTERED: dict[str, Callable[[], str]] = {
    "erasure_to_approve": _erasure_entered, "supply_drafts": _supply_entered, "supply_no_description": _supply_entered,
}


def _entered(key: str, src: ItemSource) -> str:
    return _ENTERED[key]() if key in _ENTERED else src.entered


def counts_sql(from_where: str, entered: str, n_params: int, own_due: Optional[str] = None) -> str:
    """late / due_today of a queue: $a = late_before, $b = due_today_before (:func:`cutoffs`). With ``own_due`` (S309
    F2) a row that has its own deadline is late past it and due today when it falls before the end of the ICT day
    ($c = now, $d = end of today, :func:`own_due_params`); the rows without one keep the waiting-time rule."""
    a, b = n_params + 1, n_params + 2
    if own_due is None:
        return (f"SELECT count(*) FILTER (WHERE ({entered}) < ${a}) AS late, "
                f"count(*) FILTER (WHERE ({entered}) >= ${a} AND ({entered}) < ${b}) AS due_today {from_where}")
    c, d = n_params + 3, n_params + 4
    own = f"({own_due})"
    return (f"SELECT count(*) FILTER (WHERE ({own} IS NOT NULL AND {own} < ${c}) "
            f"OR ({own} IS NULL AND ({entered}) < ${a})) AS late, "
            f"count(*) FILTER (WHERE ({own} IS NOT NULL AND {own} >= ${c} AND {own} <= ${d}) "
            f"OR ({own} IS NULL AND ({entered}) >= ${a} AND ({entered}) < ${b})) AS due_today {from_where}")


def own_due_params(now: datetime) -> tuple[datetime, datetime]:
    """($c, $d) of :func:`counts_sql` with ``own_due``: now and the end of today (ICT)."""
    return now, end_of_today_ict(now)


def items_sql(from_where: str, entered: str, ident: str, label: str, n_params: int,
              own_due: Optional[str] = None, link: Optional[str] = None, type_sql: Optional[str] = None) -> str:
    own = f"({own_due})" if own_due else "NULL::timestamptz"
    extra = (f", ({link})::text AS item_link" if link else "") + (f", ({type_sql})::text AS item_type" if type_sql
                                                                  else "")
    return (f"SELECT ({ident})::text AS item_id, ({label})::text AS item_label, ({entered}) AS item_entered, "
            f"{own} AS item_due{extra} {from_where} ORDER BY 3 ASC NULLS LAST, 1 LIMIT ${n_params + 1}")


async def queue_detail(conn, key: str, group: str, queue_href: str, viewer: Any, *, sla_hours: Optional[int],
                       limit: int, now: datetime) -> dict:
    """late, due_today and the oldest ``limit`` items of one queue. A queue with no item source (the watch backlog)
    answers nulls and no items; a missing table answers the same (the tile already says not available)."""
    if key == "settings_to_approve":
        return await _settings_detail(conn, group, viewer, sla_hours=sla_hours, limit=limit, now=now)
    src = SOURCES.get(key)
    if src is None:
        return {"late": None, "due_today": None, "items": []}
    entered = _entered(key, src)
    from_where = src.from_where()
    params = await src.params(conn, viewer)
    out: dict = {"late": None, "due_today": None, "items": []}
    try:
        if sla_hours:
            extra = own_due_params(now) if src.own_due else ()
            row = await conn.fetchrow(counts_sql(from_where, entered, len(params), src.own_due), *params,
                                      *cutoffs(now, sla_hours), *extra)
            out["late"], out["due_today"] = int(row["late"] or 0), int(row["due_today"] or 0)
        if limit > 0:
            rows = await conn.fetch(items_sql(from_where, entered, src.ident, label_sql(src, viewer), len(params),
                                              src.own_due, src.link, src.type_sql), *params, limit)
            out["items"] = [item_out(group, sla_hours, now, ident=r["item_id"], label=_label(r["item_label"], src),
                                     href=(r.get("item_link") if src.link else None) or src.href(r["item_id"],
                                                                                                  queue_href),
                                     entered=r["item_entered"],
                                     type_=(r.get("item_type") if src.type_sql else None) or src.type_,
                                     own_due=r.get("item_due")) for r in rows]
    except (asyncpg.UndefinedTableError, asyncpg.UndefinedColumnError) as exc:
        logger.warning("open_items_queue_unavailable", queue=key, error=type(exc).__name__)
        return {"late": None, "due_today": None, "items": []}
    return out


def label_sql(src: ItemSource, viewer: Any) -> str:
    """The label expression of a source for this viewer: NULL (the type label) when the viewer lacks the capability
    the name needs (a custom role with quality.write but not tenant_content.read sees no agency name)."""
    if src.label_needs and src.label_needs not in (getattr(viewer, "perms", None) or frozenset()):
        return "NULL"
    return src.label


def _label(value: Optional[str], src: ItemSource) -> str:
    text = (value or "").strip()
    return text[:160] if text else src.type_


async def _settings_detail(conn, group: str, viewer: Any, *, sla_hours: Optional[int], limit: int,
                           now: datetime) -> dict:
    from api.services import settings_registry
    rows = sorted(await settings_registry.open_proposals(conn, viewer=viewer.actor),
                  key=lambda rd: (rd[0]["proposed_at"], rd[0]["key"]))
    out: dict = {"late": None, "due_today": None, "items": []}
    if sla_hours:
        late_before, today_before = cutoffs(now, sla_hours)
        out["late"] = sum(1 for r, _d in rows if r["proposed_at"] < late_before)
        out["due_today"] = sum(1 for r, _d in rows if late_before <= r["proposed_at"] < today_before)
    out["items"] = [
        item_out(group, sla_hours, now, ident=r["key"], label=d.label or r["key"], type_="Setting",
                 href="/admin/platform/settings?" + urlencode({"app": d.app, "key": r["key"], "pending": "1"}),
                 entered=r["proposed_at"])
        for r, d in rows[:limit]]
    return out


# ── deploy hold and unread alerts ──────────────────────────────────────────────────────────────────────────────────


async def deploy_hold(pool) -> dict:
    """The "Deploys: hold" chip (DM-11.4): hold while the CIS deploy gate says no (an open rerun wave, a running or
    due deploy-blocking job, an ECS exec script) or any job of the CIS job table is queued or running. Booking and
    the CRM keep their own job tables, which CIS may not read (their own Today pages show theirs). ``state``:
    ``hold`` | ``clear`` | ``unknown`` (the gate could not be read: never shown as clear)."""
    from shared.jobs.worker import deploy_gate_status
    try:
        gate = await deploy_gate_status(pool)
    except Exception as e:  # noqa: BLE001 - an unreadable gate is "unknown", never "clear"
        logger.warning("today_deploy_gate_unreadable", error=repr(e)[:200])
        return {"state": "unknown", "reasons": [], "open_waves": None, "active_jobs": None}
    active = int(gate.get("active") or 0)
    reasons = list(gate.get("blocked_by") or [])
    if active:
        reasons.append(f"{active} job(s) queued or running in the CIS job table")
    hold = bool(reasons) or not gate.get("safe_to_deploy", False)
    return {"state": "hold" if hold else "clear", "reasons": reasons, "open_waves": int(gate.get("open_waves") or 0),
            "active_jobs": active}


async def unread_alerts(conn, role: Optional[str], staff_id: Optional[str]) -> Optional[dict]:
    """The bell's unread count in the bell's own predicate (bell_scope.bell_visibility_sql, the one the bell routes
    use: role scope + AA-1368 reviewer clause), with the oldest unread time."""
    try:
        row = await conn.fetchrow("SELECT count(*) AS n, min(created_at) AS oldest FROM shared.notifications "
                                  f"WHERE is_read = FALSE AND {bell_visibility_sql(role, staff_id)}")
    except (asyncpg.UndefinedTableError, asyncpg.UndefinedColumnError):
        return None
    return {"count": int(row["n"] or 0), "oldest_at": row["oldest"]}
