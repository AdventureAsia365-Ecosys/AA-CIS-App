"""AA-1492: the internal data check of a publish, as process_export calls it."""
from __future__ import annotations

import structlog

logger = structlog.get_logger()

NOT_PACKAGED = ("services.quality", "services.quality.internal_data_gate")


async def guard(conn, version_id: str, tour_id: str, contract_exit: str) -> None:
    """Supplier names, contacts and net prices never go live (services/quality/internal_data_gate.py: counted or held,
    by its setting); raises InternalDataHeldError in mode ``hold``. Skipped, with a warning, only in the legacy export
    Lambda package, which ships without services/quality: any other failed import stops the publish."""
    try:
        from services.quality import internal_data_gate
    except ModuleNotFoundError as exc:
        if exc.name not in NOT_PACKAGED:
            raise
        logger.warning("internal_data_check_not_packaged", version_id=version_id, tour_id=tour_id, missing=exc.name)
        return
    await internal_data_gate.export_guard(conn, version_id, tour_id, contract_exit)
