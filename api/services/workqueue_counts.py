"""CIS open-item counts for another app's Today (AA-1389, root ADR 0025 decision 6, contract ``workqueue.counts.v1``).

The route (``api/routers/workqueue.py``) verifies the peer token and resolves the person; this module answers what waits
for that person in CIS, counts only:

- **Queues.** The My work tiles the person may act on (:func:`api.routers.admin_my_work.tiles_for`, the same capability,
  role and business-owner rules), each counted by the tile's own counter, which runs the WHERE of the list page the tile
  opens. A queue is answered only when its key is in the registry (:data:`QUEUES`, the CIS block of the root file
  ``docs/contracts/rules/workqueue.registry.v1.json``, byte copy in this repo; a test keeps the two in step). The
  queues have no due-date concept (``late`` and ``due_today`` null), except the per-person ``review_assigned_to_me``
  (AA-1368, registry due ``dated``, :data:`DATED`): its rows carry the reviewer's own deadline, so it answers how many
  are late and how many fall due today (the Review Queue's ``?due=late`` / ``?due=today`` for the same person). The
  person is the staff row the route resolved (``Viewer.staff_id``), so "assigned to me" is the caller's own rows.
- **Band per viewer** (AA-1406): a key whose My work group depends on what the viewer may publish
  (:func:`api.routers.admin_my_work.publish_kinds`) is answered only when the viewer's band equals the registry band.
- **Tabs per role** (AA-1390): a queue is answered only when the page it opens is one of the caller's tabs
  (:data:`QUEUE_TABS`, :func:`visible`; the tabs from :mod:`api.core.role_tabs`, the same call as the admin session), so
  another app never links to a page the CIS admin hides from that person. My work itself does not narrow by tab.
- **Read only.** Every counter runs inside one ``READ ONLY`` transaction with ``statement_timeout``
  :data:`STATEMENT_TIMEOUT_MS` (a write is refused by the database itself); each counter in its own savepoint, so a
  counter that times out or meets a missing table answers ``available: false`` and the others still count.
- **One deadline** (:data:`COUNT_DEADLINE_MS`): the counters share one budget a little under the relay's 2 s timeout;
  each counter's ``statement_timeout`` is the smaller of :data:`STATEMENT_TIMEOUT_MS` and what is left, and a counter
  that would start after the deadline is not run (``available: false``), so a slow database never holds a pooled
  connection for long after the relay gave up.
- **Switches and limits** (:class:`Limits`): the admin settings ``cis.platform.workqueue.serve_enabled``,
  ``.serve_per_minute`` and ``.serve_per_client_per_minute`` (CIS 534, Platform > Settings, single approval: one
  administrator action, audited, effective in this task at once and in the others within the cache window). Values are
  clamped in code (ADR 0025 6.7). **Phase B fence:** outside dev / test / local the switch reads as off whatever the
  setting says until :data:`PHASE_B_LIVE` is true (a code change, made only with root ADR 0025 Phase B: the
  audience-bound token and ``forbid_aud`` live in every verifier copy).
- **Rate limit** (:class:`MinuteWindow`): per person ``(iss, sub)`` and per peer client, one fixed window per minute,
  in memory per ECS task (the effective limit is the number of tasks times the setting). Both windows are checked
  before either is counted (:meth:`MinuteWindow.hit_all`), so a request one window refuses uses no slot of the other:
  one person over their limit cannot spend the peer client's budget for everyone else.

No money, names, ids, oldest times, filters or free text leave this module (contract field policy).
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Collection, Literal, Optional

import asyncpg
import structlog
from pydantic import BaseModel, ConfigDict, Field

from api.routers.admin_my_work import TILES, Tile, Viewer, tiles_for
from api.services.open_items import BASE_BAND

logger = structlog.get_logger()

CONTRACT = "workqueue.counts.v1"
APP = "cis"
GRANTED, NONE, LINK_REQUIRED, MFA_REQUIRED = "granted", "none", "link_required", "mfa_required"

# technical-constant: one counter statement (ADR 0025 6.4); the relay's own timeout is 2 s
STATEMENT_TIMEOUT_MS = 1500
# technical-constant: every counter of one request together, under the relay's 2 s timeout (the rest answer unavailable)
COUNT_DEADLINE_MS = 1800
MIN_COUNTER_MS = 50  # technical-constant: below this many milliseconds left a counter is not started
# Root ADR 0025 Phase B (audience-bound token, forbid_aud live in all four verifier copies): until it is live, the serve
# switch reads as off outside dev / test / local, whatever the setting says. Set to True only in the Phase B PR set.
PHASE_B_LIVE = False
MAX_COUNT = 100_000  # technical-constant: the contract's bound on one count (workqueue.counts.v1)

# The CIS block of the root registry: key -> band (a test compares it with docs/contracts/rules/...). My work group ->
# band: approve -> decide, work / platform -> do, watch -> watch.
QUEUES: dict[str, str] = {
    "settings_to_approve": "decide",
    "compliance_exceptions_to_approve": "decide",
    "erasure_to_approve": "decide",
    "review_assigned_to_me": "decide",
    "review_waiting": "decide",
    "content_to_publish": "decide",
    "supply_drafts": "decide",
    "supply_no_description": "do",
    "aa_content_drafts": "decide",
    "compliance_holds": "do",
    "ops_open_problems": "do",
    "review_held_by_policy": "watch",
    "sent_for_approval": "watch",
    "tours_without_cover": "watch",
    "s1_decided_for_you": "watch",
}
# AA-1390: the tab (api/core/role_tabs.TABS) of the page each queue opens, None for a page outside the tabs (always
# shown). The same answer as frontend/lib/roleTabs.ts tabOf on the registry path; a test compares the two.
QUEUE_TABS: dict[str, Optional[str]] = {
    "settings_to_approve": "platform/settings",
    "compliance_exceptions_to_approve": "platform/compliance",
    "erasure_to_approve": "tenants/data-erasure",
    "review_assigned_to_me": "review",
    "review_waiting": "review",
    "content_to_publish": None,
    "supply_drafts": "supply-content",
    "supply_no_description": "supply-content",
    "aa_content_drafts": "aa-content",
    "compliance_holds": "tenant-qa/compliance",
    "ops_open_problems": "overview",
    "review_held_by_policy": "review",
    "sent_for_approval": None,
    "tours_without_cover": "photos",
    "s1_decided_for_you": "review",
}
# Registry due ``dated`` (AA-1368): the queues whose rows carry their own deadline, so ``late`` and ``due_today`` are
# counts (the counter answers them); every other key is due ``none`` (null). A test keeps this set in step with the
# registry and with the My work tiles that read their own deadline (``Tile.own_due``).
DATED: frozenset[str] = frozenset({"review_assigned_to_me"})

# The admin settings (CIS 534), full keys so the settings lint finds their reader.
SERVE_ENABLED = "cis.platform.workqueue.serve_enabled"
SERVE_PER_MINUTE = "cis.platform.workqueue.serve_per_minute"
SERVE_PER_CLIENT_PER_MINUTE = "cis.platform.workqueue.serve_per_client_per_minute"
DEV_ENVIRONMENTS = frozenset({"dev", "test", "local"})


class QueueCount(BaseModel):
    """One queue of the contract (documents the route; the handler builds plain dicts in the same shape)."""

    model_config = ConfigDict(extra="forbid")
    key: str = Field(pattern=r"^[a-z][a-z0-9_]{1,63}$")
    band: Literal["late", "due_today", "decide", "do", "watch"]
    counted: Optional[int] = Field(default=None, ge=0, le=MAX_COUNT)
    late: Optional[int] = Field(default=None, ge=0, le=MAX_COUNT)
    due_today: Optional[int] = Field(default=None, ge=0, le=MAX_COUNT)
    available: bool


class WorkqueueCounts(BaseModel):
    """``workqueue.counts.v1``: counts only, never money, names, ids, links or free text."""

    model_config = ConfigDict(extra="forbid")
    contract: Literal["workqueue.counts.v1"] = CONTRACT
    app: Literal["cis", "booking", "partner"] = APP
    checked_at: str
    access: Literal["granted", "none", "link_required", "mfa_required"]
    queues: list[QueueCount] = Field(default_factory=list, max_length=64)


def _clamp(value: Any, low: int, high: int, default: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, number))


async def _setting(key: str, default: Any) -> Any:
    """The admin setting ``key`` in force (CIS 534), or ``default`` when it cannot be read
    (the switch then reads as off: fail closed). ``aget`` re-reads the database once the snapshot is older than the
    key's cache window, or at once after an approval in this process (the registry invalidates the reader), so an
    administrator's "off" applies on the next request here and within 30 s in the other API tasks."""
    from shared import settings  # noqa: PLC0415 - the reader is process-wide

    try:
        return await settings.aget(key)
    except Exception:  # noqa: BLE001 - an unknown key or a reader fault never opens the route
        return default


@dataclass(frozen=True)
class Limits:
    serve_enabled: bool
    per_person: int
    per_client: int

    @classmethod
    async def current(cls) -> "Limits":
        """The values in force: the settings (off when unreadable), clamped; off outside Dev before Phase B."""
        dev = os.environ.get("ENVIRONMENT", "").strip().lower() in DEV_ENVIRONMENTS
        enabled = await _setting(SERVE_ENABLED, False) is True and (dev or PHASE_B_LIVE)
        return cls(serve_enabled=enabled,
                   per_person=_clamp(await _setting(SERVE_PER_MINUTE, 30), 1, 120, 30),
                   per_client=_clamp(await _setting(SERVE_PER_CLIENT_PER_MINUTE, 300), 10, 3000, 300))


class MinuteWindow:
    """Fixed one-minute windows per key, in memory (bounded: the table is cleared when it grows past ``max_keys``)."""

    def __init__(self, max_keys: int = 10_000, clock=time.time) -> None:
        self._counts: dict[str, tuple[int, int]] = {}
        self._max = max_keys
        self._clock = clock

    def hit(self, key: str, limit: int) -> Optional[int]:
        """None when allowed (counted), else the seconds until the window ends (the Retry-After value)."""
        return self.hit_all([(key, limit)])

    def hit_all(self, limits: list[tuple[str, int]]) -> Optional[int]:
        """Every window checked first, then all counted: None when all allow (each counted once), else the seconds
        until the minute ends (Retry-After) and NO window counted (a refused request uses no slot anywhere)."""
        now = self._clock()
        minute = int(now // 60)
        current = {}
        for key, limit in limits:
            window, count = self._counts.get(key, (minute, 0))
            current[key] = count if window == minute else 0
            if current[key] >= limit:
                return max(1, 60 - int(now) % 60)
        if len(self._counts) + len(limits) > self._max:
            self._counts.clear()
        for key, _limit in limits:
            self._counts[key] = (minute, current[key] + 1)
        return None

    def clear(self) -> None:
        self._counts.clear()


LIMITER = MinuteWindow()


def rate_limited(iss: str, sub: str, client_id: str, limits: Limits) -> Optional[int]:
    """Retry-After seconds when the person or the peer client is over its limit this minute, else None. The person's
    window is checked first and neither is counted on a refusal (:meth:`MinuteWindow.hit_all`)."""
    return LIMITER.hit_all([(f"person|{iss}|{sub}", limits.per_person), (f"client|{client_id}", limits.per_client)])


def _count(value: Any) -> Optional[int]:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return max(0, min(MAX_COUNT, number))


def _queue(tile: Tile, got: Optional[dict], available: bool) -> dict:
    dated = available and tile.key in DATED
    got = got or {}
    return {"key": tile.key, "band": QUEUES[tile.key], "counted": _count(got.get("count")) if available else None,
            "late": _count(got.get("late")) if dated else None,
            "due_today": _count(got.get("due_today")) if dated else None, "available": available}


def visible(key: str, tabs: Optional[Collection[str]]) -> bool:
    """Does the caller's tab list show the page queue ``key`` opens? ``None`` = not narrowed (every tab)."""
    tab = QUEUE_TABS[key]
    return tabs is None or tab is None or tab in tabs


async def count_queues(pool: Any, viewer: Viewer, *, tabs: Optional[Collection[str]]) -> list[dict]:
    """The viewer's queues, counted read-only (one READ ONLY transaction, one savepoint per counter). ``tabs``: the
    tabs the person sees (:func:`api.core.role_tabs.tabs_for`), None = not narrowed (required: no caller forgets)."""
    # AA-1406: a tile is served only in its registry band: a viewer who only watches a publisher queue (the content
    # writer's copy of supply_drafts) gets nothing for it here, so another app never shows it as work to decide
    tiles = [t for t in tiles_for(viewer.perms, viewer.role, is_business_owner=viewer.is_business_owner,
                                  publishes=viewer.publishes)
             if t.key in QUEUES and BASE_BAND.get(t.group) == QUEUES[t.key] and visible(t.key, tabs)]
    if not tiles:
        return []
    out: list[dict] = []
    deadline = time.monotonic() + COUNT_DEADLINE_MS / 1000
    async with pool.acquire() as conn:
        async with conn.transaction(readonly=True):
            for tile in tiles:
                left_ms = int((deadline - time.monotonic()) * 1000)
                if left_ms < MIN_COUNTER_MS:
                    logger.warning("workqueue_counts_queue_unavailable", app=APP, queue=tile.key, error="deadline")
                    out.append(_queue(tile, None, False))
                    continue
                await conn.execute(f"SET LOCAL statement_timeout = {min(STATEMENT_TIMEOUT_MS, left_ms)}")
                try:
                    async with conn.transaction():
                        got = await tile.count(conn, viewer)
                except (asyncpg.PostgresError, asyncpg.InterfaceError) as exc:
                    logger.warning("workqueue_counts_queue_unavailable", app=APP, queue=tile.key,
                                   error=type(exc).__name__)
                    out.append(_queue(tile, None, False))
                    continue
                out.append(_queue(tile, got, True))
    return out


def body(access: str, queues: list[dict]) -> dict:
    return {"contract": CONTRACT, "app": APP,
            "checked_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "access": access, "queues": queues}


def registry_keys() -> tuple[str, ...]:
    """Every queue key CIS may answer (for tests and the docs)."""
    return tuple(t.key for t in TILES if t.key in QUEUES)
