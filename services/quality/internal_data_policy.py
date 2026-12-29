"""AA-1492 (CIS NEXT_cis) — the policy values of the internal data check, from Platform › Settings (tech lead S279).

    cis.content.internal_data.publish_check_mode              what a publish does when the page or a public source cell
                                                              holds internal data: off, count (log it, publish) or
                                                              hold (the version waits in the Review Queue)
    cis.content.internal_data.supplier_short_name_min_chars   the letters a one-word short name of a supplier needs
                                                              before the writer and the check look for it

A key the compiled defaults do not hold (a checkout without the seed migration), or a value that cannot be read, serves
``SEEDED``, the seed row's default.
"""
from __future__ import annotations

from typing import Any

import structlog

MODE_KEY = "cis.content.internal_data.publish_check_mode"
SHORT_NAME_MIN_KEY = "cis.content.internal_data.supplier_short_name_min_chars"
OFF, COUNT, HOLD = "off", "count", "hold"
MODES = (OFF, COUNT, HOLD)
SEEDED: dict[str, Any] = {MODE_KEY: COUNT, SHORT_NAME_MIN_KEY: 5}
KEYS: tuple[str, ...] = tuple(SEEDED)

logger = structlog.get_logger()


def short_name_min_chars() -> int:
    from shared import settings
    try:
        return int(settings.get(SHORT_NAME_MIN_KEY))
    except Exception:  # noqa: BLE001 — a settings read never stops the writer
        return SEEDED[SHORT_NAME_MIN_KEY]


async def publish_check_mode() -> str:
    """The mode in force, refreshed when the snapshot is old, so a switch to ``hold`` applies to the next publish."""
    from shared import settings
    try:
        value = await settings.aget(MODE_KEY)
    except Exception as exc:  # noqa: BLE001
        logger.warning("internal_data_mode_unreadable", error=f"{type(exc).__name__}: {exc}"[:200])
        value = SEEDED[MODE_KEY]
    return value if value in MODES else SEEDED[MODE_KEY]


__all__ = ["COUNT", "HOLD", "KEYS", "MODES", "MODE_KEY", "OFF", "SEEDED", "SHORT_NAME_MIN_KEY", "publish_check_mode",
           "short_name_min_chars"]
