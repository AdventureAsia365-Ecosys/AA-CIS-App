"""AA-839 — outside prod an erasure apply touches synthetic data only (fail closed).

Only ``ENVIRONMENT`` exactly ``prod`` lifts the rule; unset or any other value keeps it. "Synthetic" has one
definition, ``api.core.e2e_staff.is_synthetic_tenant`` (``is_canary`` and not the pilot). A tenant erasure needs a
synthetic tenant; a traveller erasure needs every row it would delete or redact to belong to one (a row with no
tenant, or whose tenant cannot be read, refuses). A plan that writes no row is never refused.

The DRY RUN carries the same verdict (``result.apply.synthetic_only``): counts only, no address, hash or tenant id.
"""
from __future__ import annotations

import os
import uuid
from collections import Counter
from typing import Any, Optional

import structlog

from services.erasure import plan as pl
from shared.jobs.registry import NonRetryable

logger = structlog.get_logger()

PROD = "prod"
NOT_SYNTHETIC = "not_synthetic"          # the stable refusal code
_UNTOUCHED = ("keep", "manual")          # plan actions that write nothing


def required(env: Optional[dict] = None) -> bool:
    return (env if env is not None else os.environ).get("ENVIRONMENT") != PROD


def rows_touched(rows: list[dict]) -> int:
    return sum(int(r["rows"]) for r in rows if r["action"] not in _UNTOUCHED)


def _verdict(reason: Optional[str], counts: Optional[dict] = None, *, needed: bool = True) -> dict[str, Any]:
    """``reason``: why an apply is refused (tenant | rows | unreadable), None = it is not."""
    return {"required": needed, "refused": reason is not None, "code": NOT_SYNTHETIC if reason else None,
            "reason": reason, "rows": counts}


async def _is_synthetic(conn, tenant_id: str) -> bool:
    from api.core.e2e_staff import is_synthetic_tenant   # lazy: the api package is not needed to plan an erasure
    try:
        tid = uuid.UUID(tenant_id)
    except ValueError:
        return False
    return await is_synthetic_tenant(conn, tid)


async def _traveller_counts(conn, email_sha256: str, tables: set[str], lock: bool) -> dict[str, int]:
    owners: Counter = Counter()
    for scan in pl.traveller_scans():
        if scan.action in _UNTOUCHED or scan.table not in tables:
            continue
        owner = f"({scan.tenant})::text" if scan.tenant else "NULL::text"
        for r in await conn.fetch(f"SELECT {owner} AS tenant FROM {pl.qname(scan.table)} t "
                                  f"WHERE {pl.traveller_where(scan)}{' FOR UPDATE' if lock else ''}", email_sha256):
            owners[r["tenant"]] += 1
    out = {"synthetic": 0, "not_synthetic": 0, "no_tenant": owners.pop(None, 0)}
    for tenant, n in owners.items():
        out["synthetic" if await _is_synthetic(conn, tenant) else "not_synthetic"] += n
    return out


async def verdict(conn, payload: dict, rows: list[dict], tables: set[str], *, env: Optional[dict] = None,
                  lock: bool = False) -> dict[str, Any]:
    """Would an apply of this plan be refused here? ``rows`` is the count of the same transaction. ``lock`` (the
    apply) also locks the traveller's rows, so what was judged is what is written: their number must equal the
    count, and every apply statement must then touch exactly that number."""
    if not required(env):
        return _verdict(None, needed=False)
    touched = rows_touched(rows)
    if not touched:
        return _verdict(None)
    try:
        async with conn.transaction():     # a savepoint: a failed read refuses, it does not abort the DRY RUN
            if payload["subject"] == "tenant":
                return _verdict(None if await _is_synthetic(conn, payload["tenant"]) else "tenant")
            counts = await _traveller_counts(conn, payload["email_sha256"], tables, lock)
    except Exception as e:
        logger.warning("erasure_synthetic_check_unreadable", subject=payload["subject"], error=type(e).__name__)
        return _verdict("unreadable")
    ok = counts["synthetic"] == touched and not counts["not_synthetic"] and not counts["no_tenant"]
    return _verdict(None if ok else "rows", counts)


def refusal(v: dict) -> Optional[str]:
    """The job error of a refused apply, starting with the code; None when the verdict allows it."""
    if not v["refused"]:
        return None
    why = {"tenant": "the tenant is not synthetic",
           "unreadable": "the owners of the rows could not be read"}.get(v["reason"])
    if why is None:
        c = v["rows"]
        why = (f"{c['not_synthetic']} row(s) of a tenant that is not synthetic, {c['no_tenant']} row(s) without a "
               f"tenant, {c['synthetic']} synthetic")
    return f"{NOT_SYNTHETIC}: outside prod an erasure apply touches synthetic data only ({why}); nothing written"


def enforce(v: dict) -> None:
    """Raises the refusal of a verdict that does not allow the apply; nothing else."""
    why = refusal(v)
    if why:
        raise NonRetryable(why)
