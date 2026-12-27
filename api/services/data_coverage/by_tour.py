"""AA-1316 — the data coverage rules for EVERY live tour at once: one row per tour from each page statement.

The third reading of the same statements (the page: :mod:`.build`; one tour: :mod:`.tour`), never a second definition:
:func:`by_tour` adds the tour to the page statement's outer SELECT and groups by it, so the counts of a tour are
what the narrowed one-tour statement answers, and their sum is the page's number. Every statement stays set-based (one
scan per source for all tours) under the page's own connection gate and statement timeout
(:func:`.sources.run_source`).
``PHOTO`` is made of scalar subqueries, so its per-tour text sits next to it (:data:`.queries.PHOTO_BY_TOUR`).

The proof on seeded tours: tests/integration/test_aa1316_tours_missing_db.py.
"""
from __future__ import annotations

import asyncio
from typing import Any, Awaitable, Callable

from . import queries as q
from .defs import MASTER_TENANT
from .sources import Ctx, _cis_rows, run_source
from .tour import TOUR_SOURCES

_OUTER = "\nSELECT "   # the outer SELECT starts its line; the CTEs' SELECTs are indented or inside a parenthesis

# The tour of a row of each statement's outer FROM.
TOUR_COLUMN = {"master": "tour_id", "seo": "l.tour_id", "atoms": "l.tour_id", "rank": "l.tour_id",
               "route": "l.tour_id", "geo": "l.tour_id", "card": "l.tour_id"}

# CARD reads the place atoms of live tours, so a tour without one has no row: its count is 0, not unknown. Every other
# statement answers a row per live tour, and a tour missing there (published meanwhile) stays unknown.
ABSENT: dict[str, dict] = {"card": {"tours_with_a_card": 0}}


def by_tour(sql: str, column: str) -> str:
    """The page statement ``sql`` with one row per tour: ``column`` selected as ``tour_key`` and grouped by."""
    head, sep, tail = sql.rpartition(_OUTER)
    if not sep or _OUTER in head:
        raise ValueError("the statement must have one outer SELECT at the start of a line")
    return f"{head}{_OUTER}{column}::text AS tour_key, {tail}\n GROUP BY {column}"


STATEMENTS: dict[str, tuple[str, tuple[Any, ...]]] = {
    name: (q.PHOTO_BY_TOUR if name == "photo" else by_tour(sql, TOUR_COLUMN[name]), extra)
    for name, (sql, extra) in TOUR_SOURCES.items()
}


def _reader(sql: str, extra: tuple[Any, ...]) -> Callable[[Ctx], Awaitable[dict]]:
    async def fn(ctx: Ctx) -> dict:
        return {r["tour_key"]: dict(r) for r in await _cis_rows(ctx, sql, MASTER_TENANT, *extra)}
    return fn


async def read_all(ctx: Ctx) -> dict[str, dict]:
    """Every source of :data:`.tour.TOUR_SOURCES`, ``values`` keyed by tour id; a failed source keeps its status and
    reason (never raises)."""
    names = list(STATEMENTS)
    results = await asyncio.gather(*(run_source(n, ctx, "fast", _reader(*STATEMENTS[n])) for n in names))
    return dict(zip(names, results, strict=True))


def sources_of(all_sources: dict[str, dict], tour_id: str) -> dict[str, dict]:
    """The sources of one tour in the shape :func:`.tour.gaps_of` reads."""
    return {name: {**s, "values": s["values"].get(tour_id, ABSENT.get(name, {}))} for name, s in all_sources.items()}
