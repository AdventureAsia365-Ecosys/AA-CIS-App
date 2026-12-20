"""AA-1436 — the data coverage rules for ONE tour: the "missing data" list of the tour workspace.

Nothing here is a second definition. Each statement is the data coverage page's own (:mod:`.queries`) with its live-tour
CTE (:data:`.defs.LIVE`, the ``catalog._live_tour`` rule) narrowed to one catalog key (:func:`one_tour`); the rows are
the page's own :data:`.registry.ROWS` and their status is :func:`.build.evaluate`, so "missing" means exactly what it
means on the page. Because every per-tour row counts live tours, the page's ``missing`` of a row is the sum of the
per-tour ``missing`` over the live keys (tests/integration/test_aa1436_tour_workspace_db.py proves it on seeded tours).

Which rows: :data:`TOUR_ROW_IDS`, the page rows whose unit is a live tour and whose sources are all statements of the
fast tier that read the live set (:data:`TOUR_SOURCES`). Left out on purpose: ``seg.tours`` (its expected gap is the
slow tier's Python classification), the system-wide rows (files, rows, atoms, components, markets, tenants) and the rows
of other apps that do not read the CIS live set (TripPlanner catalog, CRM). A tour that is not live has no row here:
the page counts live tours only, and the workspace says the tour is not live instead.

Each item carries the page row's id, so the workspace links to the same row of /admin/data-coverage; ``label`` is the
one-tour wording of the row (display only, :data:`TOUR_LABELS`).
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Optional

from services.acp_shared.real_questions import TOPUP_MARKET

from . import queries as q
from . import registry as reg
from .build import evaluate
from .defs import LIVE, MASTER_TENANT
from .sources import Ctx, _cis_row, run_source

# source key -> (the page's statement, its arguments after $1 = the AA master tenant)
TOUR_SOURCES: dict[str, tuple[str, tuple[Any, ...]]] = {
    "master": (q.MASTER, ()),
    "seo": (q.SEO, ()),
    "atoms": (q.ATOMS, ()),
    "rank": (q.RANK, (TOPUP_MARKET,)),
    "route": (q.ROUTE, ()),
    "geo": (q.GEO, ()),
    "card": (q.CARD, ()),
    "photo": (q.PHOTO, ()),
}

TOUR_ROW_IDS: tuple[str, ...] = (
    "master.writer_v2", "master.quality_score", "master.newer_waiting", "master.newer_rejected",
    "seo.with_row", "seo.fresh", "seo.with_paa",
    "atoms.tours", "atoms.older_than_master", "rank.tours", "route.tours",
    "geo.built", "geo.served", "geo.built_not_served", "geo.graph", "card.tours", "photo.tours",
)

TOUR_LABELS: dict[str, str] = {
    "master.writer_v2": "Master text is not on the current writer",
    "master.quality_score": "No quality score",
    "master.newer_waiting": "A newer version waits for review",
    "master.newer_rejected": "The newer version was rejected or failed",
    "seo.with_row": "No SEO research",
    "seo.fresh": "SEO research is old",
    "seo.with_paa": "No 'people also ask' questions",
    "atoms.tours": "No atoms",
    "atoms.older_than_master": "Atoms are older than the Master text",
    "rank.tours": "Segments have no ranking",
    "route.tours": "No route",
    "geo.built": "Places not built",
    "geo.served": "No place served to the planner",
    "geo.built_not_served": "Places built, none served",
    "geo.graph": "Not in the current tour graph",
    "card.tours": "No place card",
    "photo.tours": "No photo",
}

ROWS: tuple[reg.Row, ...] = tuple(r for r in reg.ROWS if r.id in TOUR_ROW_IDS)


def live_one(n: int) -> str:
    """:data:`.defs.LIVE` narrowed to the catalog key ``$n``: the same rule, one key."""
    if not LIVE.endswith(")"):
        raise ValueError("defs.LIVE changed shape: it must end with the CTE's closing parenthesis")
    return f"{LIVE[:-1]}\n       AND rt.source_key = ${n})"


def one_tour(sql: str, n: int) -> str:
    """The page's statement ``sql`` with its live set narrowed to the catalog key ``$n``."""
    if LIVE not in sql:
        raise ValueError("the statement does not read defs.LIVE")
    return sql.replace(LIVE, live_one(n), 1)


def _reader(sql: str, extra: tuple[Any, ...], key: str) -> Callable[[Ctx], Awaitable[dict]]:
    narrowed = one_tour(sql, 2 + len(extra))

    async def fn(ctx: Ctx) -> dict:
        return await _cis_row(ctx, narrowed, MASTER_TENANT, *extra, key)
    return fn


async def tour_sources(pool: Any, key: str) -> dict:
    """Every source of :data:`TOUR_SOURCES` for the one catalog key, as ``run_source`` answers (never raises)."""
    ctx = Ctx(pool)
    out = {}
    for name, (sql, extra) in TOUR_SOURCES.items():   # one after another: one page read holds one connection at a time
        out[name] = await run_source(name, ctx, "fast", _reader(sql, extra, key))
    return out


def gaps_of(sources: dict, as_of: Optional[str] = None) -> dict:
    """The per-tour rows evaluated by the page's own rule. ``items``: rows with something missing for this tour (a
    must / backlog row whose status is ``gap``, or an info row with ``missing`` > 0) and rows that could not be read
    (``na``, with the reason)."""
    as_of = as_of or datetime.now(timezone.utc).isoformat()
    rows = [evaluate(r, sources, {"fast": as_of}) for r in ROWS]
    group_of = {r.id: r.group for r in ROWS}
    items = []
    for r in rows:
        missing = r["missing"]
        if r["status"] == "gap" or r["status"] == "na" or (r["status"] == "info" and (missing or 0) > 0):
            items.append({
                "id": r["id"], "label": TOUR_LABELS[r["id"]], "report_label": r["label"], "group": group_of[r["id"]],
                "kind": r["kind"], "status": r["status"], "missing": missing, "expected_gap": r["expected_gap"],
                "reason": r["reason"], "issue": r["issue"], "drill": r["drill"],
            })
    live = None
    atoms = sources.get("atoms") or {}
    if atoms.get("status") == "ok":
        live = int(atoms["values"].get("live") or 0) > 0
    return {"live": live, "as_of": as_of, "rows": rows, "items": items}


async def tour_gaps(pool: Any, key: str) -> dict:
    """The "missing data" list of one tour (catalog key ``key``) by the data coverage page's rules."""
    return gaps_of(await tour_sources(pool, key))
