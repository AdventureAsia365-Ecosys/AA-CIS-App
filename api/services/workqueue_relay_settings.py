"""The switch and the limits of the CIS relay (AA-1390, root ADR 0025 decision 6.7): the CIS Today asking the other apps
what waits for the signed-in person there. Five admin settings, ``cis.platform.workqueue.relay_*`` (CIS 591), with the
bounds and values of the Booking relay (bk-113). The serve side has its own (:mod:`~api.services.workqueue_counts`).

- **Off when in doubt.** The switch reads as off when its value is not a real ``true``, when it cannot be read, and
  while a process that has a database never managed to read the settings (the compiled default is then a guess, not
  what an administrator stored). Outside dev / test / local it is off until root ADR 0025 Phase B, like the serve
  side.
- **Clamped.** A limit outside its bounds is moved to the nearest bound, an unreadable one is its seeded value.
- An administrator's change applies here at once and within the 30 s cache window in the other API tasks.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

import structlog

from api.services import workqueue_counts as wc

logger = structlog.get_logger()

# Full keys, so the settings lint finds their reader.
RELAY_ENABLED = "cis.platform.workqueue.relay_enabled"
RELAY_FRESH_S = "cis.platform.workqueue.relay_fresh_s"
RELAY_STALE_MAX_S = "cis.platform.workqueue.relay_stale_max_s"
RELAY_TIMEOUT_MS = "cis.platform.workqueue.relay_timeout_ms"
RELAY_MAX_PARALLEL = "cis.platform.workqueue.relay_max_parallel"

# (low, high, seeded value) of each limit: the bounds of CIS 591, which the settings page enforces on a change.
_FRESH_S = (10, 300, 60)
_STALE_MAX_S = (0, 900, 900)
_TIMEOUT_MS = (500, 3000, 2000)
_MAX_PARALLEL = (1, 32, 8)
TIMEOUT_MS_HIGH = _TIMEOUT_MS[1]


@dataclass(frozen=True)
class RelayValues:
    enabled: bool
    fresh_s: int
    stale_max_s: int
    timeout_ms: int
    max_parallel: int


def _clamped(value: Any, bounds: tuple[int, int, int]) -> int:
    low, high, seed = bounds
    if isinstance(value, bool):
        return seed
    try:
        return max(low, min(high, int(value)))
    except (TypeError, ValueError, OverflowError):
        return seed


async def _confirmed() -> bool:
    """False while this process has a database but never read the settings from it."""
    from shared import settings  # noqa: PLC0415 - the reader is process-wide

    if os.environ.get("ENVIRONMENT") == "test" or not settings.installed():
        return True
    return await settings.ensure_loaded()


async def current() -> RelayValues:
    """The values in force. Never raises: a fault is the switch off."""
    from shared import settings  # noqa: PLC0415 - the reader is process-wide

    async def read(key: str) -> Any:
        try:
            return await settings.aget(key)
        except Exception as exc:  # noqa: BLE001 - an unknown key or a reader fault never opens the relay
            logger.warning("workqueue_relay_setting_unreadable", key=key, error=type(exc).__name__)
            return None

    dev = os.environ.get("ENVIRONMENT", "").strip().lower() in wc.DEV_ENVIRONMENTS
    enabled = (dev or wc.PHASE_B_LIVE) and await _confirmed() and await read(RELAY_ENABLED) is True
    return RelayValues(
        enabled=enabled,
        fresh_s=_clamped(await read(RELAY_FRESH_S), _FRESH_S),
        stale_max_s=_clamped(await read(RELAY_STALE_MAX_S), _STALE_MAX_S),
        timeout_ms=_clamped(await read(RELAY_TIMEOUT_MS), _TIMEOUT_MS),
        max_parallel=_clamped(await read(RELAY_MAX_PARALLEL), _MAX_PARALLEL),
    )
