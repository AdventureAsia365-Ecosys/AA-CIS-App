"""AA-1309 — the WHERE clauses of the Tenant content QA reads (pieces, content log, review log, statistics, slate).

One place turns the filter bar's values into SQL, so the same tenant / channel / date range means the same thing in
every section. Values are always bound parameters; the only text put into the SQL is the column expression a caller in
this repo writes. An empty value (None or "") is no filter.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional

from fastapi import HTTPException

from services.quality import registry as qr
from shared.repository.jsonb_sql import FLAGS, GATE_LEDGER

PIECE_CHANNEL = "COALESCE(cp.channel, agr.channel)"
WRITTEN = "cp.status <> 'processing'"
# The one source of what the gates found on piece ``cp``: one row per gate, from the ledger and the flags together (a
# warning can be kept in the flags only). A gate recorded more than once counts once: a failed entry before a passed
# one, then a blocking one, then the ledger's. A flag is a failure unless it says it passed (within_tenant_reuse stores
# no "passed") and never blocks. /stats counts these rows, the pieces list filters on them, so a number and the list it
# opens can not differ.
GATE_RESULTS = f"""(SELECT DISTINCT ON (gate) e->>'gate' AS gate, e AS entry,
                    NOT COALESCE((e->>'passed')::boolean, ord <= jsonb_array_length({GATE_LEDGER})) AS failed,
                    COALESCE((e->>'passed')::boolean = false, false) AND COALESCE((e->>'blocking')::boolean, true)
                        AND ord <= jsonb_array_length({GATE_LEDGER}) AS blocking_failed
             FROM jsonb_array_elements({GATE_LEDGER} || {FLAGS}) WITH ORDINALITY AS x(e, ord)
             ORDER BY gate, failed DESC, blocking_failed DESC, ord)"""
# Flags that are no finding about the text: the edit logs, and the marker of a run that was degraded. The gate numbers
# leave them out (and a flag without a gate name); the pieces list still takes them as a filter.
NOT_A_FINDING = (*qr.EDIT_LOG_FLAGS, "degraded")
_NOT_A_FINDING_SQL = ", ".join(f"'{g}'" for g in NOT_A_FINDING)
# /stats: one row per gate with a result on a written piece; the caller adds its own conditions with AND.
GATE_RUNS = f"""FROM acp_shared.content_piece cp
            LEFT JOIN acp_shared.angle_gate_request agr ON agr.request_id = cp.angle_gate_request_id
            CROSS JOIN LATERAL {GATE_RESULTS} g
            WHERE {WRITTEN} AND g.gate NOT IN ({_NOT_A_FINDING_SQL})"""
_PUBLISHED_PIECE = ("EXISTS (SELECT 1 FROM acp_shared.publish_log pub "
                    "WHERE pub.piece_id = cp.piece_id AND pub.status = 'published')")


def as_day(value: Any, name: str) -> Optional[date]:
    """An ISO day as a date (asyncpg binds a ``::date`` parameter from a date, never from text); 422 when it is not."""
    if value in (None, "") or isinstance(value, date):
        return value or None
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        raise HTTPException(status_code=422, detail=f"{name} must be a day written as YYYY-MM-DD") from None


class Where:
    """``AND``-ed conditions and their positional parameters."""

    def __init__(self, *conditions: str) -> None:
        self.conditions: list[str] = list(conditions)
        self.params: list[Any] = []

    def bind(self, value: Any) -> str:
        """The next ``$n`` for ``value``."""
        self.params.append(value)
        return f"${len(self.params)}"

    def eq(self, column: str, value: Any, cast: str = "") -> "Where":
        if value not in (None, ""):
            self.conditions.append(f"{column} = {self.bind(value)}{cast}")
        return self

    def days(self, column: str, date_from: Any, date_to: Any) -> "Where":
        """An inclusive day range on ``column``."""
        start, end = as_day(date_from, "date_from"), as_day(date_to, "date_to")
        if start:
            self.conditions.append(f"{column} >= {self.bind(start)}::date")
        if end:
            self.conditions.append(f"{column} < ({self.bind(end)}::date + interval '1 day')")
        return self

    @property
    def sql(self) -> str:
        return " AND ".join(self.conditions) or "true"


def piece_filters(tenant_id, channel, status, gate, q, *, published=None, date_from=None, date_to=None,
                  ) -> tuple[str, list]:
    """The pieces list: ``cp`` content_piece, ``agr`` its request, ``ago`` the chosen angle."""
    w = Where("true").eq("cp.tenant_id", tenant_id, "::uuid").eq(PIECE_CHANNEL, channel).eq("cp.status", status)
    if gate:
        w.conditions.append(
            f"EXISTS (SELECT 1 FROM {GATE_RESULTS} g WHERE g.gate = {w.bind(gate)} AND g.failed)")
        if not status:   # what a gate found counts once the piece is written: the same pieces /stats counts
            w.conditions.append(WRITTEN)
    if q:
        n = w.bind(f"%{q}%")
        w.conditions.append(f"(cp.seo_title ILIKE {n} OR ago.name ILIKE {n} OR cp.content_text ILIKE {n})")
    if published in ("yes", "no"):
        w.conditions.append(_PUBLISHED_PIECE if published == "yes" else f"NOT {_PUBLISHED_PIECE}")
    w.days("cp.created_at", date_from, date_to)
    return w.sql, w.params


def content_log_filters(*, piece_id, tenant_id, tour_id, status, channel, published, date_from, date_to) -> Where:
    """The content log: ``cp``, ``agr`` and ``pl`` (the published row of publish_log, LEFT JOIN)."""
    w = (Where("1 = 1").eq("cp.piece_id", piece_id, "::uuid").eq("cp.tenant_id", tenant_id, "::uuid")
         .eq("agr.trip_id", tour_id, "::uuid").eq("cp.status", status).eq(PIECE_CHANNEL, channel)
         .days("cp.created_at", date_from, date_to))
    if published in ("yes", "no"):
        w.conditions.append(f"pl.publish_id IS {'NOT ' if published == 'yes' else ''}NULL")
    return w


def stats_window(days: int, tenant_id, date_from, date_to) -> tuple[str, list, Optional[date]]:
    """The gate statistics' period and its first day: the chosen days when there are any, else whole days from ``days``
    days ago (UTC, as the database). The pieces list given that first day reads exactly the same period."""
    if not (date_from or date_to):
        date_from = datetime.now(timezone.utc).date() - timedelta(days=days)
    w = Where().days("cp.created_at", date_from, date_to).eq("cp.tenant_id", tenant_id, "::uuid")
    return w.sql, w.params, as_day(date_from, "date_from")
