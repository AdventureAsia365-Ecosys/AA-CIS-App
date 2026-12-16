"""AA-1156 — My work: the staff landing page (/admin/my-work), one tile per work queue. AA-1190 (slice 1): every
staff role lands here (lib/rbac.ts landingPage), approval and platform tiles join the content queues, and each tile
says which band it belongs to and whether it counts toward the page's total.

  GET /admin/my-work/summary
      The tiles the caller may act on, each with the number of items waiting, when the oldest of them entered the
      queue, its band (``group``), whether it counts toward the total (``counts_toward_total``) and the filter of the
      target page that lists exactly those items:

      key                               group     needs              target page (filter)
      settings_to_approve               approve   settings.approve   /admin/platform/settings?pending=1&app=<app>
      compliance_exceptions_to_approve  approve   compliance.write   /admin/platform/compliance?tab=exceptions
      erasure_to_approve                approve   tenant.write (*)   /admin/tenants/data-erasure?tab=offboarding
      review_assigned_to_me             approve   review.act         /admin/review?assignee=me (AA-1368; not counted:
                                                                     its rows are in the two Review Queue tiles too)
      review_waiting                    approve   review.act         /admin/review?policy=none
      content_to_publish                approve   content.publish    /admin/today/to-publish (AA-1406)
      supply_drafts                     approve   content.write      /admin/supply-content?has_draft=1
      supply_no_description             work      content.write      /admin/supply-content?status=draft
      aa_content_drafts                 approve   content.write      /admin/aa-content?status=draft
      compliance_holds                  work      quality.write      /admin/tenant-qa/compliance (default: open)
      ops_open_problems                 platform  ops.write (**)     /admin/overview
      review_held_by_policy             watch     review.act         /admin/review?policy=elephant_riding
      sent_for_approval                 watch     content.write      /admin/today/to-publish?mine=1 (AA-1406; only
                                                                     for a viewer who may not publish tour content)
      place_cards_to_review             watch     quality.write      /admin/places/cards?status=auto_checked
      tours_without_cover               watch     photos.write       /admin/photos?tab=tours&cover=missing (S309 UAT
                                                                     D1: the list of those tours, total = the count)
      s1_decided_for_you                watch     review.act         /admin/review?would_publish=1 (AA-1410: held S1
                                                                     runs the shadow switch would have published;
                                                                     only for a viewer who may publish tour content)

      Counted by (each next to its page's list query): settings_registry.open_proposals_summary,
      compliance_exceptions.proposed_summary, tenant_erasure.store.awaiting_approval_summary, review_queue_summary
      (both Review Queue tiles), supply_content.status_summary, aa_content.store.summary,
      admin_tenant_compliance.summary, ops_status.store.open_problems_summary, place_card_list.summary,
      admin_photos.tours_without_cover_summary (AA-1345: also answers ``total``, the live tours the count is a share
      of; it has no ``oldest_at``, a missing photo is backlog, not an item that entered a queue).

      (*) and the administrator role: approving an erasure needs it (admin_tenant_erasure.approve).
      (**) never for the business owner, who reads the status page and does not acknowledge (admin_overview).

Bands: ``approve`` (maker-checker: only what the caller may decide; their own proposals are left out exactly when the
approve route refuses them: for settings, a maker_checker key while two-person approval is on or the content publish
switch while it is on, ``settings_registry._own_refused``), ``work``, ``platform`` and ``watch``. A ``watch`` tile is
backlog or a decision of policy (place cards, the elephant-riding policy reviews): shown, never counted in the total
(``counts_toward_total`` false).

Shown by capability, never by person: the route needs one of the tile capabilities or ops.read (a custom role with
ops.read lands here too; POLICY, api/core/staff_authz.py) and each tile is in the answer only for a caller that may act
on it. Every count runs the page's own filter text (the counting helper sits next to the page's list query and shares
its WHERE), so a tile equals the total its target page shows for the same filter. The frontend keeps the page path
of each key (frontend/lib/myWork.ts) and adds the ``filter`` given here as the query string. A tile whose table is
missing (a migration not applied yet) answers ``available: false`` instead of failing the whole page. Read-only, no
LLM, no cache: the page loads it on open and on Refresh (no polling).

AA-1254 (S308, root ADR 0025 "Today inbox", decision 2): the same answer is the ``open_items.v1`` source of the Today
page (/admin/today; /admin/my-work redirects there). Every tile also says its ``band`` (late, due_today, decide, do,
watch), ``severity``, ``due_at`` (its oldest item's entry plus the queue's allowed hours, CIS 531 settings) and its
``href`` (path + filter). With ``?items=N`` (1-5, Today only) each tile adds ``late`` and ``due_today`` (parts of its
count, null without an allowed time) and its N oldest items by name, and the answer adds the deploy hold chip (callers
with ops.read) and the unread alerts of the bell. The rules and the item sources: api/services/open_items.py.
S309 UAT F2 (tech lead): in review_waiting an assigned row is due by its reviewer's due date (``Tile.row_due``), as the
Review Queue page counts it; only its unassigned rows are due by the waiting time.

AA-1409 (S311): with ``?items`` the answer of an administrator who is not the business owner adds
``closed_automatically`` (Today's one count line "Closed automatically yesterday: N"): the Review Queue rows the daily
pass closed yesterday (ICT) because a newer version of the tour is live, counted with the Review Queue page's own
filter (``?status=dismissed&closed=yesterday``). Null while the close is off (``cis.content.review.expire_live_days``
= 0) and nothing was closed, and always null for everyone else: the business owner gets nothing from the close. It is
not a tile: no band, never in the total, not in the cross-app work queue registry.

AA-1406 (S312): the band follows what the viewer may publish (:func:`publish_kinds`, the rule of the publish routes
and ``content_publish_gate.refusal``). ``content_to_publish`` counts the tour wording drafts sent for approval and every
open fact draft (services/content_generation/to_publish.py; never the viewer's own, never a tour with a pending Review
Queue row). The publisher's queues (``review_waiting``, ``supply_drafts``, ``aa_content_drafts``) are approval work in
``approve``; for a viewer who may not publish that kind (the content writer, a custom role without content.publish)
they are ``watch`` (shown, never counted, never late) and ``review_assigned_to_me`` is her ``work``; her own
``sent_for_approval`` watch row lists what she handed over. ``Tile.publish_kind`` / ``writer_group``; the answer's
``group`` is the viewer's. Pull only: no bell, e-mail or reminder.

AA-1428 (S314): with ``?items`` the answer of an administrator who is not the business owner adds ``tour_sync`` when the
newest tour sync check failed (how many checks differ and since when) or when no check has proved anything for longer
than cis.ops.tour_sync_unproven_alert_hours, linked to the section on Data coverage. The page shows it as a Do row.
Like ``closed_automatically`` it is a summary field, not a tile (no queue, no allowed time, not in the cross-app
registry): the items are checks of the platform, not work of an app's queue.

AA-1404 (S311, tech lead scope change): the elephant-riding policy rows are rewording work for the content writer
(``cis.content.review.policy_assignee``). ``review_assigned_to_me`` leaves them out (the business owner gets no late
count for them), and with ``?items`` the answer of a reviewer who has such rows assigned adds ``policy_reword`` (Today's
line "Tours to reword (animal interaction): N"; count, late, due today, the Review Queue link). Like
``closed_automatically`` it is a summary field, not a tile.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timezone
from typing import Annotated, Any, Awaitable, Callable, Optional
from urllib.parse import urlencode

import asyncpg
import structlog
from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel

from api.core.staff_authz import (
    COMPLIANCE_WRITE, CONTENT_PUBLISH, CONTENT_WRITE, MASTER_ADMIN, OPS_READ, OPS_WRITE, PHOTOS_WRITE, QUALITY_WRITE,
    REVIEW_ACT, SETTINGS_APPROVE, TENANT_WRITE, StaffPrincipal, request_staff_identity, staff_policy,
)
from api.core.tenant_scope import staff_id_of
from api.services import open_items, today_settings

logger = structlog.get_logger()

router = APIRouter(prefix="/admin/my-work", tags=["admin-my-work"], dependencies=[Depends(staff_policy)])

APPROVE, WORK, PLATFORM, WATCH = "approve", "work", "platform", "watch"
GROUPS: tuple[str, ...] = (APPROVE, WORK, PLATFORM, WATCH)

# AA-1406: the kinds of content a viewer may publish (publish_kinds)
TOUR, SUPPLY, AA_CONTENT = "tour", "supply", "aa_content"


def publish_kinds(perms: frozenset[str], role: Optional[str], *, switch: bool) -> frozenset[str]:
    """AA-1406: what the viewer may publish, the rule of the publish routes (POLICY) and their gate
    (``content_publish_gate.refusal`` without the per-draft same-person case; ``switch``: two-person publishing on):

    - ``tour`` (draft, fact draft, Review Queue approve: content.publish | review.act + the gate): content.publish, or
      review.act for a built-in role while the switch is off;
    - ``supply`` (review.act + the gate): review.act and (content.publish, or a built-in role while the switch is off);
    - ``aa_content`` (master.admin).
    A custom role without content.publish publishes neither tour nor supply content, whatever the switch. Pure."""
    from api.core import staff_roles

    custom = staff_roles.is_custom_code(role)
    built_in_open = not custom and not switch
    out: set[str] = set()
    if CONTENT_PUBLISH in perms or (REVIEW_ACT in perms and built_in_open):
        out.add(TOUR)
    if REVIEW_ACT in perms and (CONTENT_PUBLISH in perms or built_in_open):
        out.add(SUPPLY)
    if MASTER_ADMIN in perms:
        out.add(AA_CONTENT)
    return frozenset(out)


def switch_matters(perms: frozenset[str], role: Optional[str]) -> bool:
    """Only a built-in review.act role without content.publish publishes or not by the two-person switch."""
    from api.core import staff_roles
    return REVIEW_ACT in perms and CONTENT_PUBLISH not in perms and not staff_roles.is_custom_code(role)


async def _switch_on(conn) -> bool:
    from api.services import content_publish_gate
    return await content_publish_gate.switch_on(conn)


async def publishes_of(conn, perms: frozenset[str], role: Optional[str]) -> frozenset[str]:
    """:func:`publish_kinds` with the switch in force (read only when it decides; a failed read is on: fail
    closed, the viewer then sees the publisher queues in watch)."""
    switch = await _switch_on(conn) if switch_matters(perms, role) else False
    return publish_kinds(perms, role, switch=switch)


@dataclass(frozen=True)
class Viewer:
    """Who asks: the role, its capabilities, ``actor`` (``admin:<id>`` of a verified company sign-in, the identity the
    approve routes compare with the proposer; None otherwise) and the business-owner mark (read only when a tile needs
    it)."""
    role: Optional[str]
    perms: frozenset[str]
    actor: Optional[str] = None
    is_business_owner: bool = False
    staff_id: Optional[str] = None   # AA-1368: the caller's admin_users.id (the "assigned to me" tile)
    # AA-1406: what the viewer may publish (publishes_of); None = the rule with the switch off (sync callers)
    publishes: Optional[frozenset[str]] = None


async def _settings_to_approve(conn, viewer: Viewer) -> dict:
    from api.services import settings_registry
    got = await settings_registry.open_proposals_summary(conn, viewer=viewer.actor)
    # the page shows one app tab at a time: open the tab of the oldest proposal (by_app says where the others are)
    return {**got, "filter": {"pending": "1", **({"app": got["app"]} if got["app"] else {})}}


async def _compliance_exceptions(conn, viewer: Viewer) -> dict:
    from api.services import compliance_exceptions
    return await compliance_exceptions.proposed_summary(conn, viewer=viewer.actor)


async def _erasure_to_approve(conn, _viewer: Viewer) -> dict:
    from services.tenant_erasure import store
    return await store.awaiting_approval_summary(conn)


async def _review_waiting(conn, _viewer: Viewer) -> dict:
    from api.routers.admin_pipeline.review import NO_POLICY_FILTER, review_queue_summary
    return await review_queue_summary(conn, status="pending", policy=NO_POLICY_FILTER)


async def _review_assigned(conn, viewer: Viewer) -> dict:
    # AA-1404: without the elephant-riding policy rows (rewording work, counted by policy_reword below): the business
    # owner gets no late count for them, and the writer does not count them twice
    from api.routers.admin_pipeline.review import NO_POLICY_FILTER, review_queue_summary
    return await review_queue_summary(conn, status="pending", policy=NO_POLICY_FILTER, assignee="me",
                                      viewer_id=viewer.staff_id, with_due=True)


async def _review_held(conn, _viewer: Viewer) -> dict:
    from api.routers.admin_pipeline.review import review_queue_summary
    from services.quality import policy_review
    return await review_queue_summary(conn, status="pending", policy=policy_review.FILTER_VALUE)


async def _supply_drafts(conn, _viewer: Viewer) -> dict:
    # by open draft version, not by entity status: a redraft of published or stale content (new facts from Booking,
    # or a human edit) keeps the entity's status, and only a 'draft' entity moves to 'in_review'
    from services.supply_content import review
    return await review.status_summary(conn, has_draft=True)


async def _supply_no_description(conn, _viewer: Viewer) -> dict:
    # status 'draft' never has an open draft (the first draft moves it to in_review). A 'stale' entity with no new draft
    # yet is left out: Booking shows no text for it either, but the automatic redraft job is already queued for it
    # (the supply feed board on the page shows that job's failures)
    from services.supply_content import review
    return await review.status_summary(conn, status="draft")


async def _aa_content_drafts(conn, _viewer: Viewer) -> dict:
    from services.aa_content import store
    return await store.summary(conn, status="draft")


async def _content_to_publish(conn, viewer: Viewer) -> dict:
    from services.content_generation import to_publish
    return await to_publish.summary(conn, actor=viewer.actor, mine=False)


async def _sent_for_approval(conn, viewer: Viewer) -> dict:
    from services.content_generation import to_publish
    return await to_publish.summary(conn, actor=viewer.actor, mine=True)


async def _place_cards(conn, _viewer: Viewer) -> dict:
    from services.acp_shared import place_card_list
    return await place_card_list.summary(conn, status=place_card_list.TO_REVIEW)


async def _compliance(conn, _viewer: Viewer) -> dict:
    from api.routers import admin_tenant_compliance
    return await admin_tenant_compliance.summary(conn, state="open")


async def _s1_decided_for_you(conn, _viewer: Viewer) -> dict:
    from api.routers.admin_pipeline import review
    return await review.review_queue_summary(conn, status="pending", would_publish=True)


async def _tours_without_cover(conn, _viewer: Viewer) -> dict:
    from api.routers import admin_photos
    return await admin_photos.tours_without_cover_summary(conn)


async def _ops_open_problems(conn, _viewer: Viewer) -> dict:
    from api.services.ops_status import store
    return await store.open_problems_summary(conn)


@dataclass(frozen=True)
class Tile:
    key: str
    capability: str
    # the target page's query string for exactly these items ({} = the page's default view); a counter may answer
    # its own ``filter`` (the settings tile opens the app tab of its oldest proposal)
    filter: dict
    count: Callable[[Any, Viewer], Awaitable[dict]]
    group: str = WORK
    counts_toward_total: bool = True
    # only these roles, on top of the capability (None: any holder of it)
    roles: Optional[tuple[str, ...]] = None
    # hidden for the business owner (who may not act on it)
    not_business_owner: bool = False
    # AA-1254: the target page (frontend/lib/myWork.ts MY_WORK_TILES keeps the same path per key)
    path: str = ""
    # AA-1368: the rows carry their own deadline (review_queue.due_at, set by whoever assigns them): no
    # cis.today.sla_hours_* setting, the tile's due time and band come from its earliest row deadline
    own_due: bool = False
    # AA-1254 (S309 UAT F2, tech lead decision): SOME rows carry their own deadline (an assigned Review Queue row is
    # due by its reviewer's due date, as the Review Queue page counts it); the others keep the waiting-time rule. The
    # counter answers ``due_at`` (earliest own deadline) and ``oldest_undated`` (oldest row without one)
    row_due: bool = False
    # AA-1406: the kind of content the tile's items are published as (publish_kinds); a viewer who may not publish it
    # gets the tile in ``writer_group`` instead (None: hidden). ``publisher_hidden``: shown only to such a viewer.
    publish_kind: Optional[str] = None
    writer_group: Optional[str] = None
    publisher_hidden: bool = False


# Display order (bands first approve, work, platform, watch; the page groups them). frontend/lib/myWork.ts
# MY_WORK_TILES lists the same keys, capabilities and groups (test_aa1156_my_work keeps the two in step).
TILES: tuple[Tile, ...] = (
    Tile("settings_to_approve", SETTINGS_APPROVE, {"pending": "1"}, _settings_to_approve, APPROVE,
         path="/admin/platform/settings"),
    Tile("compliance_exceptions_to_approve", COMPLIANCE_WRITE, {"tab": "exceptions"}, _compliance_exceptions,
         APPROVE, path="/admin/platform/compliance"),
    Tile("erasure_to_approve", TENANT_WRITE, {"tab": "offboarding"}, _erasure_to_approve, APPROVE,
         roles=("admin",), path="/admin/tenants/data-erasure"),
    # AA-1406: for a viewer who may not publish tour content, the rows assigned to her are her editing work and the
    # waiting rows are only to watch
    Tile("review_assigned_to_me", REVIEW_ACT, {"assignee": "me", "policy": "none"}, _review_assigned, APPROVE,
         counts_toward_total=False, path="/admin/review", own_due=True, publish_kind=TOUR, writer_group=WORK),
    Tile("review_waiting", REVIEW_ACT, {"policy": "none"}, _review_waiting, APPROVE, path="/admin/review",
         row_due=True, publish_kind=TOUR, writer_group=WATCH),
    # AA-1406: tour wording sent for approval and open fact drafts (wait time cis.today.sla_hours_content_to_publish,
    # CIS 540)
    Tile("content_to_publish", CONTENT_PUBLISH, {}, _content_to_publish, APPROVE, path="/admin/today/to-publish",
         publish_kind=TOUR),
    Tile("supply_drafts", CONTENT_WRITE, {"has_draft": "1"}, _supply_drafts, APPROVE, path="/admin/supply-content",
         publish_kind=SUPPLY, writer_group=WATCH),
    Tile("supply_no_description", CONTENT_WRITE, {"status": "draft"}, _supply_no_description,
         path="/admin/supply-content"),
    Tile("aa_content_drafts", CONTENT_WRITE, {"status": "draft"}, _aa_content_drafts, APPROVE,
         path="/admin/aa-content", publish_kind=AA_CONTENT, writer_group=WATCH),
    Tile("compliance_holds", QUALITY_WRITE, {}, _compliance, path="/admin/tenant-qa/compliance"),
    Tile("ops_open_problems", OPS_WRITE, {}, _ops_open_problems, PLATFORM, not_business_owner=True,
         path="/admin/overview"),
    Tile("review_held_by_policy", REVIEW_ACT, {"policy": "elephant_riding"}, _review_held, WATCH,
         counts_toward_total=False, path="/admin/review"),
    # AA-1406: what the viewer sent for approval (only for a viewer who may not publish tour content)
    Tile("sent_for_approval", CONTENT_WRITE, {"mine": "1"}, _sent_for_approval, WATCH, counts_toward_total=False,
         path="/admin/today/to-publish", publish_kind=TOUR, writer_group=WATCH, publisher_hidden=True),
    Tile("place_cards_to_review", QUALITY_WRITE, {"status": "auto_checked"}, _place_cards, WATCH,
         counts_toward_total=False, path="/admin/places/cards"),
    # AA-1345 (S300 UI audit P3-T05): photo coverage of the live catalogue, backlog (never in the total). AA-1254 (S309
    # UAT D1): it opens the Tours tab listing exactly those tours (admin_photos.TOURS_WITHOUT_COVER_SQL), not the
    # Overview, where the number appeared nowhere
    Tile("tours_without_cover", PHOTOS_WRITE, {"cover": "missing", "tab": "tours"}, _tours_without_cover, WATCH,
         counts_toward_total=False, path="/admin/photos"),
    # AA-1410 follow-up: held S1 runs the shadow auto-publish switch would have published (approvers only; batch
    # approve on the Review Queue with the same filter)
    Tile("s1_decided_for_you", REVIEW_ACT, {"would_publish": "1"}, _s1_decided_for_you, WATCH,
         counts_toward_total=False, path="/admin/review", publish_kind=TOUR),
)
CAPABILITIES: tuple[str, ...] = tuple(dict.fromkeys(t.capability for t in TILES))
# The route also opens to ops.read alone: a custom role with it lands on My work (lib/rbac.ts customLanding).
ROUTE_CAPABILITIES: tuple[str, ...] = (*CAPABILITIES, OPS_READ)


class OpenItem(BaseModel):
    """AA-1254: one named item of a queue (open_items.v1 ``items[]``), CIS only."""
    id: str
    label: str
    type: str
    href: str
    entered_at: Optional[datetime] = None
    age_s: Optional[int] = None
    due_at: Optional[datetime] = None
    band: str


class DeployHold(BaseModel):
    state: str
    reasons: list[str]
    open_waves: Optional[int] = None
    active_jobs: Optional[int] = None


# AA-1254 (S309 UAT D1): the alerts row opens View all on its unread filter, so the list shows the row's count
UNREAD_ALERTS_HREF = "/admin/notifications?unread=1"


class UnreadAlerts(BaseModel):
    count: int
    oldest_at: Optional[datetime] = None
    href: str = UNREAD_ALERTS_HREF


class Viewing(BaseModel):
    is_business_owner: bool


class MyWorkTile(BaseModel):
    key: str
    capability: str
    group: str
    counts_toward_total: bool
    filter: dict[str, str]
    available: bool
    count: Optional[int] = None
    oldest_at: Optional[datetime] = None
    # AA-1345: the base a share tile's count is part of (tours_without_cover: every live tour); None for a queue tile
    total: Optional[int] = None
    # AA-1254 open_items.v1 (api/services/open_items.py)
    band: str = "do"
    severity: str = "info"
    due_at: Optional[datetime] = None
    sla_hours: Optional[int] = None
    href: str = ""
    late: Optional[int] = None
    due_today: Optional[int] = None
    items: Optional[list[OpenItem]] = None


# AA-1404: the writer's Today line opens the Review Queue on their own policy rows
POLICY_REWORD_HREF = "/admin/review?policy=elephant_riding&assignee=me"


class PolicyReword(BaseModel):
    count: int
    late: int = 0
    due_today: int = 0
    href: str = POLICY_REWORD_HREF


# AA-1409: Today's line opens the Review Queue on the rows the count used
CLOSED_AUTOMATICALLY_HREF = "/admin/review?closed=yesterday&status=dismissed"


class ClosedAutomatically(BaseModel):
    count: int
    href: str = CLOSED_AUTOMATICALLY_HREF


# AA-1428: Today's row opens the section Tour sync of Data coverage
TOUR_SYNC_HREF = "/admin/data-coverage#tour-sync"


class TourSyncOpen(BaseModel):
    count: int                                  # failing checks; 0 when the row is only about unproven_since
    oldest_at: Optional[datetime] = None
    unproven_since: Optional[datetime] = None   # the last check that proved something, when that is too long ago
    href: str = TOUR_SYNC_HREF


class MyWorkSummary(BaseModel):
    role: Optional[str]
    tiles: list[MyWorkTile]
    generated_at: datetime
    # AA-1254 open_items.v1: the contract name, the viewer's display marks, and (with ?items) the chip and alerts
    contract: str = open_items.CONTRACT
    viewer: Optional[Viewing] = None
    deploy_hold: Optional[DeployHold] = None
    alerts: Optional[UnreadAlerts] = None
    # AA-1409: the tech lead's count line (administrators who are not the business owner, Today only)
    closed_automatically: Optional[ClosedAutomatically] = None
    # AA-1404: "Tours to reword (animal interaction)": the caller's own pending elephant-riding policy rows (Today only)
    policy_reword: Optional[PolicyReword] = None
    # AA-1428: the tour sync check fails, or proves nothing for too long (administrators who are not the business owner)
    tour_sync: Optional[TourSyncOpen] = None


def effective_group(tile: Tile, publishes: frozenset[str]) -> Optional[str]:
    """AA-1406: the tile's group for a viewer who may publish ``publishes`` (None: hidden)."""
    if tile.publish_kind is None or tile.publish_kind in publishes:
        return None if tile.publisher_hidden else tile.group
    return tile.writer_group


def tiles_for(perms: frozenset[str], role: Optional[str] = None, *, is_business_owner: bool = False,
              publishes: Optional[frozenset[str]] = None) -> list[Tile]:
    """The tiles a caller holding ``perms`` (with ``role``) may act on, in display order, each in the caller's group
    (AA-1406: ``publishes`` from :func:`publishes_of`; None = :func:`publish_kinds` with the switch off). A tile the
    caller only watches never counts toward the total."""
    kinds = publish_kinds(perms, role, switch=False) if publishes is None else publishes
    out: list[Tile] = []
    for t in TILES:
        if (t.capability not in perms or (t.roles is not None and role not in t.roles)
                or (t.not_business_owner and is_business_owner)):
            continue
        group = effective_group(t, kinds)
        if group is None:
            continue
        if group != t.group:
            t = replace(t, group=group, counts_toward_total=t.counts_toward_total and group != WATCH)
        out.append(t)
    return out


def tile_href(path: str, filt: dict) -> str:
    """The tile's link: its page with the filter as the query string, keys sorted (frontend lib/myWork.ts tileHref)."""
    qs = urlencode(sorted((k, str(v)) for k, v in (filt or {}).items()))
    return f"{path}?{qs}" if qs else path


async def _one(conn, tile: Tile, viewer: Viewer, *, now: datetime, items: int = 0) -> MyWorkTile:
    sla = await today_settings.sla_hours(tile.key) if tile.group != WATCH else None
    base = {"key": tile.key, "capability": tile.capability, "group": tile.group,
            "counts_toward_total": tile.counts_toward_total, "filter": tile.filter, "sla_hours": sla}
    try:
        got = await tile.count(conn, viewer)
    except (asyncpg.UndefinedTableError, asyncpg.UndefinedColumnError) as exc:
        logger.warning("my_work_tile_unavailable", tile=tile.key, error=type(exc).__name__)
        return MyWorkTile(**base, href=tile_href(tile.path, tile.filter), available=False,
                          **open_items.queue_fields(tile.group, None, None, sla, now))
    if got.get("filter") is not None:
        base["filter"] = got["filter"]
    href = tile_href(tile.path, base["filter"])
    extra: dict = {}
    if items:
        detail = await open_items.queue_detail(conn, tile.key, tile.group, href, viewer, sla_hours=sla, limit=items,
                                               now=now)
        extra = {"late": detail["late"], "due_today": detail["due_today"], "items": detail["items"]}
    fields = open_items.queue_fields(tile.group, got["count"], got["oldest_at"], sla, now)
    if tile.own_due and got["count"]:
        fields = open_items.due_fields(tile.group, got.get("due_at"), now)
    elif tile.row_due and got["count"]:
        # a counter that does not split its rows (no ``oldest_undated``) dates them all by the waiting time
        undated = got["oldest_undated"] if "oldest_undated" in got else got["oldest_at"]
        fields = open_items.due_fields(tile.group, open_items.mixed_due(got.get("due_at"), undated, sla), now)
    return MyWorkTile(**base, href=href, available=True, count=got["count"], oldest_at=got["oldest_at"],
                      total=got.get("total"), **fields, **extra)


def _actor(request: Request) -> Optional[str]:
    """``admin:<id>`` of a verified company sign-in (the approve routes' maker-checker identity), else None."""
    identity = request_staff_identity(request)
    if identity is None or getattr(identity, "auth", None) != "cognito" or not getattr(identity, "admin_id", None):
        return None
    return f"admin:{identity.admin_id}"


async def _is_business_owner(request: Request, conn) -> bool:
    """The caller carries the business-owner mark (shared.admin_users.is_business_owner). False when unknown: the
    platform tile is a count that links to the status page, which applies the same rule itself."""
    from api.services.ops_assist.evidence import BUSINESS_OWNER_SQL

    sid = staff_id_of(request)
    if not sid:
        return False
    try:
        return bool(await conn.fetchval(BUSINESS_OWNER_SQL, sid))
    except Exception as e:  # noqa: BLE001
        logger.warning("my_work_business_owner_read_failed", error=repr(e)[:200])
        return False


@router.get("/summary", response_model=MyWorkSummary, summary="My work: what is waiting for the caller")
async def my_work_summary(
    request: Request,
    principal: StaffPrincipal = Depends(staff_policy),
    # Annotated, so a direct call (tests, other routers) gets the plain default 0, never the Query marker
    items: Annotated[int, Query(ge=0, le=open_items.MAX_ITEMS,
                                description="Today: the oldest N items of each queue (0 = counts only)")] = 0,
) -> MyWorkSummary:
    now = datetime.now(timezone.utc)
    pool = request.app.state.pool
    async with pool.acquire() as conn:
        owner = False
        if items or any(t.not_business_owner for t in tiles_for(principal.perms, principal.role)):
            owner = await _is_business_owner(request, conn)
        publishes = await publishes_of(conn, principal.perms, principal.role)
        viewer = Viewer(role=principal.role, perms=principal.perms, actor=_actor(request), is_business_owner=owner,
                        staff_id=staff_id_of(request), publishes=publishes)
        tiles = tiles_for(principal.perms, principal.role, is_business_owner=owner, publishes=publishes)
        out = [await _one(conn, t, viewer, now=now, items=items) for t in tiles]
        alerts = await _alerts(request, conn, principal) if items else None
        closed = await closed_automatically(conn, viewer) if items else None
        reword = await policy_reword(conn, viewer) if items and REVIEW_ACT in principal.perms else None
        sync = await tour_sync_open(conn, viewer) if items else None
    hold = await open_items.deploy_hold(pool) if items and OPS_READ in principal.perms else None
    return MyWorkSummary(role=principal.role, tiles=out, generated_at=now, viewer=Viewing(is_business_owner=owner),
                         deploy_hold=hold, alerts=alerts, closed_automatically=closed, policy_reword=reword,
                         tour_sync=sync)


class ToPublishItem(BaseModel):
    """AA-1406: one row of /admin/today/to-publish. ``tour_id`` is null for a hotel or service copy draft and an AA
    content draft (AA-1407 PR 3: they belong to no tour; ``href`` opens their own page)."""
    id: str
    kind: str
    tour_id: Optional[str] = None
    label: str
    type: str
    href: str
    entered_at: Optional[datetime] = None
    mine: bool = False


class ToPublishList(BaseModel):
    mine: bool
    count: int
    items: list[ToPublishItem]


# the list route's page-size bound (its page shows one page; the tile says the count)
TO_PUBLISH_MAX = 200  # technical-constant: response page-size bound, not a business threshold


@router.get("/content-to-publish", response_model=ToPublishList,
            summary="Tour content waiting for an approver (Today's content_to_publish / sent_for_approval)")
async def content_to_publish(
    request: Request,
    principal: StaffPrincipal = Depends(staff_policy),
    mine: Annotated[bool, Query(description="Only what the caller sent or wrote (the writer's watch row)")] = False,
    limit: Annotated[int, Query(ge=1, le=TO_PUBLISH_MAX)] = 100,
) -> ToPublishList:
    """AA-1406: the list behind the two Today tiles, read with the tiles' own FROM / WHERE
    (services/content_generation/to_publish.py): ``mine=false`` what waits for the caller to publish (never their
    own), ``mine=true`` what the caller sent. ``count`` equals the tile's count. Read-only."""
    from services.content_generation import to_publish

    actor = _actor(request)
    async with request.app.state.pool.acquire() as conn:
        got = await to_publish.summary(conn, actor=actor, mine=mine)
        rows = await to_publish.list_items(conn, actor=actor, mine=mine, limit=limit)
    return ToPublishList(mine=mine, count=got["count"], items=[ToPublishItem(**r) for r in rows])


async def policy_reword(conn, viewer: Viewer) -> Optional[dict]:
    """AA-1404: Today's "Tours to reword (animal interaction): N", the caller's own pending elephant-riding policy rows
    (the Review Queue's ``?policy=elephant_riding&assignee=me``), with how many are late and due today. None when the
    caller has none, or is not a verified staff sign-in. A read error is logged and leaves the line out."""
    from api.routers.admin_pipeline.review import review_queue_summary
    from services.quality import policy_review

    if not viewer.staff_id:
        return None
    try:
        got = await review_queue_summary(conn, status="pending", policy=policy_review.FILTER_VALUE, assignee="me",
                                         viewer_id=viewer.staff_id, with_due=True)
    except Exception as exc:  # noqa: BLE001 — one line never fails the Today page
        logger.warning("my_work_policy_reword_unavailable", error=type(exc).__name__)
        return None
    if not got["count"]:
        return None
    return {"count": got["count"], "late": got.get("late", 0), "due_today": got.get("due_today", 0),
            "href": POLICY_REWORD_HREF}


async def tour_sync_open(conn, viewer: Viewer) -> Optional[dict]:
    """AA-1428: what the newest tour sync check found wrong, or since when none has proved anything, for an
    administrator who is not the business owner; None when it passed lately or never ran. A read error is logged and
    leaves the row out."""
    from services.tour_sync import store
    from services.tour_sync.policy import policy

    if viewer.role != "admin" or viewer.is_business_owner:
        return None
    try:
        return await store.open_summary(conn, (await policy()).unproven_alert_hours)
    except Exception as exc:  # noqa: BLE001 — one row never fails the Today page
        logger.warning("my_work_tour_sync_unavailable", error=type(exc).__name__)
        return None


async def closed_automatically(conn, viewer: Viewer) -> Optional[dict]:
    """AA-1409: Today's "Closed automatically yesterday: N" for an administrator who is not the business owner; None
    for anyone else, and while the close is off with nothing closed. A read error is logged and leaves the line out."""
    from api.routers.admin_pipeline.review import review_queue_summary
    from services.quality import review_expire

    if viewer.role != "admin" or viewer.is_business_owner:
        return None
    try:
        count = int((await review_queue_summary(conn, status="dismissed", closed="yesterday"))["count"])
    except Exception as exc:  # noqa: BLE001 — one count line never fails the Today page
        logger.warning("my_work_closed_automatically_unavailable", error=type(exc).__name__)
        return None
    if count == 0 and review_expire.expire_days() <= 0:
        return None
    return {"count": count, "href": CLOSED_AUTOMATICALLY_HREF}


async def _alerts(request: Request, conn, principal: StaffPrincipal) -> Optional[dict]:
    """The bell's unread alerts (its own scope), for Today's alerts row; None for a caller without a role."""
    if not isinstance(principal.role, str):
        return None
    return await open_items.unread_alerts(conn, principal.role, staff_id_of(request))
