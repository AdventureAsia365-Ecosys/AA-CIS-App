"""AA-1427: the tour SKU when a version becomes the live one of its key (service.supersede, service.set_active).

The SKU follows the tour, not the sheet or the version: a re-upload with a blank SKU keeps the live one, and a SKU
another tour has is refused with the row named (the tour keeps its SKU, a new tour gets none). The rules of a SKU
itself (format, holders, the audit row): services/content_workspace/sku.py.
"""
from __future__ import annotations

from typing import Any, Iterable, Mapping, Optional

import structlog

from services.content_workspace import sku as _sku

logger = structlog.get_logger()


def live_sku(rows: Iterable[Mapping]) -> Optional[str]:
    """The SKU of the live version(s) an action just superseded (the first one that has a SKU), else None."""
    return next((_sku.normal(r["sku"]) for r in rows if _sku.normal(r["sku"])), None)


async def payload_of(conn, payload: dict, status: str, live_key: Optional[str],
                     group_key: Optional[str]) -> tuple[dict, Optional[dict]]:
    """The staged payload a supersede writes. When the version becomes the live one (``status`` active) its SKU is
    the one ``sku.version_sku`` gives; ``group_key``: the source group whose live version it replaces, else None.
    Returns (payload, refusal or None)."""
    if status != "active":
        return payload, None
    key, refused = await _sku.version_sku(conn, payload, live_key=live_key, group_key=group_key)
    return {**payload, "sku": key}, refused


async def after_supersede(conn, out: Any, actor: str, payload: dict, live_key: Optional[str],
                          refused: Optional[dict]) -> None:
    """After a supersede's cascade: the refusal in ``out.extra``, and the ``tour.sku_changed`` audit row when the
    version replaced a live one with another SKU (written last: its trigger holds a transaction lock)."""
    if refused:
        out.extra["sku_refused"] = refused
        logger.warning("aa1427_staged_sku_refused", tour_id=out.tour_id, sku=refused["sku"], kept=refused["kept"])
    if out.extra.get("superseded") and payload["sku"] != live_key:
        await _sku.audit_version_change(conn, actor=actor, tour_id=out.tour_id, sku=payload["sku"],
                                        previous=live_key, source="upload", country=payload.get("country"),
                                        name=payload.get("src_name"))


async def version_switch(conn, v: Mapping, live_rows: list, out: Any) -> Optional[dict]:
    """The SKU of a version set_active makes live (None when ``v`` is already the live one). The version takes the
    live version's SKU (staff may have set it in the editor after that version was superseded); with no live SKU it
    keeps its own unless another tour has it (then none, the refusal in ``out.extra``). Writes the version's SKU;
    returns the audit fields when the tour's SKU changed (a live version existed), else None."""
    if v["source_status"] == "active":
        return None
    live_key = live_sku(live_rows)
    row = await conn.fetchrow("SELECT src_name, sku, country FROM silver_aa_internal.raw_tours "
                              "WHERE tour_id = $1::uuid", out.tour_id)
    if live_key:
        key = live_key
    else:
        key, refused = await _sku.version_sku(conn, dict(row), live_key=None, group_key=v["source_group_id"])
        if refused:
            out.extra["sku_refused"] = refused
            logger.warning("aa1427_set_active_sku_refused", tour_id=out.tour_id, sku=refused["sku"])
    if key != (row["sku"] or None):
        await conn.execute("UPDATE silver_aa_internal.raw_tours SET sku = $2 WHERE tour_id = $1::uuid", out.tour_id,
                           key)
    if live_rows and key != live_key:
        return {"sku": key, "previous": live_key, "source": "set_active", "country": row["country"],
                "name": row["src_name"]}
    return None


async def audit_switch(conn, actor: str, tour_id: str, change: Optional[dict]) -> None:
    """The ``tour.sku_changed`` audit row of a version switch (``version_switch``'s result); written last, after the
    cascade: its trigger holds a transaction lock."""
    if change:
        await _sku.audit_version_change(conn, actor=actor, tour_id=tour_id, **change)
