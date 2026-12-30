"""AA-1492 (CIS NEXT_cis) — the policy values of the internal data check, from Platform › Settings (tech lead S279).

    cis.content.internal_data.publish_check_mode              what a publish does when the page or a public source cell
                                                              holds internal data: off, count (log it, publish) or
                                                              hold (the version waits in the Review Queue)
    cis.content.internal_data.supplier_short_name_min_chars   the letters a one-word short name of a supplier needs
                                                              before the writer and the check look for it

A key the compiled defaults do not hold (a checkout without the seed migration) serves ``SEEDED``, the seed row's
default. The mode fails closed: when no approved values could be read, or the stored mode was refused, the value may be
an administrator's ``hold``, so ``hold`` is in force until the database answers.
"""
from __future__ import annotations

import os
from contextlib import asynccontextmanager
from typing import Any, Optional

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


class _CallerConn:
    """The caller's connection as the pool the settings reader asks for; the savepoint keeps a failed read out of the
    caller's transaction."""

    def __init__(self, conn: Any):
        self._conn = conn

    @asynccontextmanager
    async def acquire(self):
        async with self._conn.transaction():
            yield self._conn


async def publish_check_mode(conn: Optional[Any] = None) -> str:
    """The mode in force, refreshed when the snapshot is old, so a switch to ``hold`` applies to the next publish.
    ``conn`` is the publish's own connection: a process that installed no settings pool (a script that publishes)
    reads the approved value through it."""
    from shared import settings
    try:
        if conn is not None and not settings.installed():
            await settings.ensure_fresh(_CallerConn(conn))
        value = await settings.aget(MODE_KEY)
        res = settings.resolve(MODE_KEY)
    except KeyError:
        return SEEDED[MODE_KEY]
    if os.environ.get("ENVIRONMENT") != "test" and res.source == "default" and (res.refused or not settings.loaded()):
        logger.warning("internal_data_mode_unconfirmed", served=HOLD,
                       reason="stored_value_refused" if res.refused else "no_snapshot")
        return HOLD
    return value if value in MODES else HOLD


__all__ = ["COUNT", "HOLD", "KEYS", "MODES", "MODE_KEY", "OFF", "SEEDED", "SHORT_NAME_MIN_KEY", "publish_check_mode",
           "short_name_min_chars"]
