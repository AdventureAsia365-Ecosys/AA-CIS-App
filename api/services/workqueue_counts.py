"""CIS open-item counts for another app's Today (AA-1389, root ADR 0025 decision 6, contract ``workqueue.counts.v1``).

The route (``api/routers/workqueue.py``) verifies the peer token and resolves the person; this module answers what waits
for that person in CIS, counts only:

- **Queues.** The My work tiles the person may act on (:func:`api.routers.admin_my_work.tiles_for`, the same capability,
  role and business-owner rules), each counted by the tile's own counter, which runs the WHERE of the list page the tile
  opens. A queue is answered only when its key is in the registry (:data:`QUEUES`, the CIS block of the root file
  ``docs/contracts/rules/workqueue.registry.v1.json``, byte copy in this repo; a test keeps the two in step). CIS has no
  due-date concept: ``late`` and ``due_today`` are null.
- **Read only.** Every counter runs inside one ``READ ONLY`` transaction with ``statement_timeout``
  :data:`STATEMENT_TIMEOUT_MS` (a write is refused by the database itself); each counter in its own savepoint, so a
  counter that times out or meets a missing table answers ``available: false`` and the others still count.
- **Switches and limits** (:class:`Limits`): the settings ``cis.platform.workqueue.serve_enabled``,
  ``.serve_per_minute`` and ``.serve_per_client_per_minute`` once seeded (admin-editable); until then the code defaults
  (on in dev / test / local only, 30 and 300). Values are clamped in code (ADR 0025 6.7).
- **Rate limit** (:class:`MinuteWindow`): per person ``(iss, sub)`` and per peer client, one fixed window per minute,
  in memory per ECS task (the effective limit is the number of tasks times the setting).

No money, names, ids, oldest times, filters or free text leave this module (contract field policy).
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Literal, Optional

import asyncpg
import structlog
from pydantic import BaseModel, ConfigDict, Field

from api.routers.admin_my_work import TILES, Tile, Viewer, tiles_for

logger = structlog.get_logger()

CONTRACT = "workqueue.counts.v1"
APP = "cis"
GRANTED, NONE, LINK_REQUIRED, MFA_REQUIRED = "granted", "none", "link_required", "mfa_required"

# technical-constant: one counter statement (ADR 0025 6.4); the relay's own timeout is 2 s
STATEMENT_TIMEOUT_MS = 1500
MAX_COUNT = 100_000

# The CIS block of the root registry: key -> band (a test compares it with docs/contracts/rules/...). My work group ->
# band: approve -> decide, work / platform -> do, watch -> watch.
QUEUES: dict[str, str] = {
    "settings_to_approve": "decide",
    "compliance_exceptions_to_approve": "decide",
    "erasure_to_approve": "decide",
    "review_waiting": "decide",
    "supply_drafts": "do",
    "supply_no_description": "do",
    "aa_content_drafts": "do",
    "compliance_holds": "do",
    "ops_open_problems": "do",
    "review_held_by_policy": "watch",
    "place_cards_to_review": "watch",
    "tours_without_cover": "watch",
}

SETTING_PREFIX = "cis.platform.workqueue."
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


def _setting(name: str, default: Any) -> Any:
    """The admin setting ``cis.platform.workqueue.<name>`` in force, or ``default`` while it is not seeded."""
    from shared import settings  # noqa: PLC0415 - the reader is process-wide

    try:
        return settings.get(SETTING_PREFIX + name)
    except KeyError:
        return default


@dataclass(frozen=True)
class Limits:
    serve_enabled: bool
    per_person: int
    per_client: int

    @classmethod
    def current(cls) -> "Limits":
        default_on = os.environ.get("ENVIRONMENT", "").strip().lower() in DEV_ENVIRONMENTS
        enabled = _setting("serve_enabled", default_on)
        return cls(serve_enabled=enabled is True,
                   per_person=_clamp(_setting("serve_per_minute", 30), 1, 120, 30),
                   per_client=_clamp(_setting("serve_per_client_per_minute", 300), 10, 3000, 300))


class MinuteWindow:
    """Fixed one-minute windows per key, in memory (bounded: the table is cleared when it grows past ``max_keys``)."""

    def __init__(self, max_keys: int = 10_000, clock=time.time) -> None:
        self._counts: dict[str, tuple[int, int]] = {}
        self._max = max_keys
        self._clock = clock

    def hit(self, key: str, limit: int) -> Optional[int]:
        """None when allowed, else the seconds until the window ends (the Retry-After value)."""
        now = self._clock()
        minute = int(now // 60)
        window, count = self._counts.get(key, (minute, 0))
        if window != minute:
            window, count = minute, 0
        if count >= limit:
            return max(1, 60 - int(now) % 60)
        if len(self._counts) >= self._max and key not in self._counts:
            self._counts.clear()
        self._counts[key] = (window, count + 1)
        return None

    def clear(self) -> None:
        self._counts.clear()


LIMITER = MinuteWindow()


def rate_limited(iss: str, sub: str, client_id: str, limits: Limits) -> Optional[int]:
    """Retry-After seconds when the person or the peer client is over its limit this minute, else None."""
    return (LIMITER.hit(f"client|{client_id}", limits.per_client)
            or LIMITER.hit(f"person|{iss}|{sub}", limits.per_person))


def _count(value: Any) -> Optional[int]:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return max(0, min(MAX_COUNT, number))


def _queue(tile: Tile, counted: Optional[int], available: bool) -> dict:
    return {"key": tile.key, "band": QUEUES[tile.key], "counted": counted if available else None,
            "late": None, "due_today": None, "available": available}


async def count_queues(pool: Any, viewer: Viewer) -> list[dict]:
    """The viewer's queues, counted read-only (one READ ONLY transaction, one savepoint per counter)."""
    tiles = [t for t in tiles_for(viewer.perms, viewer.role, is_business_owner=viewer.is_business_owner)
             if t.key in QUEUES]
    if not tiles:
        return []
    out: list[dict] = []
    async with pool.acquire() as conn:
        async with conn.transaction(readonly=True):
            await conn.execute(f"SET LOCAL statement_timeout = {STATEMENT_TIMEOUT_MS}")
            for tile in tiles:
                try:
                    async with conn.transaction():
                        got = await tile.count(conn, viewer)
                except (asyncpg.PostgresError, asyncpg.InterfaceError) as exc:
                    logger.warning("workqueue_counts_queue_unavailable", app=APP, queue=tile.key,
                                   error=type(exc).__name__)
                    out.append(_queue(tile, None, False))
                    continue
                out.append(_queue(tile, _count(got.get("count")), True))
    return out


def body(access: str, queues: list[dict]) -> dict:
    return {"contract": CONTRACT, "app": APP,
            "checked_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "access": access, "queues": queues}


def registry_keys() -> tuple[str, ...]:
    """Every queue key CIS may answer (for tests and the docs)."""
    return tuple(t.key for t in TILES if t.key in QUEUES)
