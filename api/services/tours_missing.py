"""AA-1316 — "Tours missing data": which live tours miss what, by country, most gaps first (slice 1 of the AA-1417
design, root docs/audits/2026-12-15-S313-tour-workspace/ sections 2.1 and 4.9; no score, no weights).

Nothing here defines "missing". A tour's list is the tour workspace's list (:mod:`api.services.tour_workspace`):

- the data coverage rows of a live tour, read for all tours at once (:mod:`api.services.data_coverage.by_tour`) and
  evaluated by the workspace's :func:`api.services.data_coverage.tour.gaps_of`;
- the reference price, Booking price, trip plan and supplier items by the workspace's own ``extra_gaps``, from one
  set-based read each.

So one report is about a dozen statements whatever the number of tours. It is built once and cached like the data
coverage page's database counts (same TTL, one computation at a time); filters and pages are cut from the cached copy.

Counts: ``missing`` of an item counts the tours that list it. A page row can also have an *expected* gap (e.g. tours
kept on the first writer on purpose): such a tour does not list the item and is counted in ``expected``, so ``missing +
expected`` summed over the countries is the data coverage row's own "missing".

Fail soft per source: the items of a source that could not be read are ``null`` with the reason (``unknown``), never 0.
Only the tour list itself is required. A source that is ``unavailable`` until a deploy or a migration gave its final
answer (``data_coverage.build.settled``): the report is cached in full, with that source's items still ``null``.
"""
from __future__ import annotations

import asyncio
import math
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Optional

import structlog

from api.services import tour_workspace as TW
from api.services.data_coverage import by_tour
from api.services.data_coverage import tour as coverage_tour
from api.services.data_coverage.build import LOCK_TTL_S, TIER_TTL_S, settled
from api.services.data_coverage.defs import LIVE, MASTER_TENANT
from api.services.data_coverage.sources import Ctx, _cis_rows, run_source
from api.services.ops_overview import cache

logger = structlog.get_logger()

KEY_PREFIX = "admin:tours-missing"
NO_COUNTRY = "No country"
REFERENCE_PREFIX = "reference_price."

TOURS_SQL = f"""
WITH {LIVE}
SELECT l.tour_id::text AS tour_id, l.source_key, l.published_id::text AS published_id,
       coalesce(pt.aa_name, rt.src_name) AS name, rt.country, rt.supplier_id::text AS supplier_id,
       rt.source_status::text AS source_status, rt.lifecycle_stage::text AS lifecycle_stage,
       pt.master_status::text AS master_status
  FROM live l
  JOIN silver_aa_internal.raw_tours rt ON rt.tour_id = l.tour_id
  JOIN gold_aa_internal.published_tours pt ON pt.id = l.published_id"""


class ReportUnavailable(Exception):
    """The report could not be built (or is being built by another request); ``args[0]`` is the sentence to show."""


class UnknownItem(ValueError):
    pass


def _catalogue() -> list[dict]:
    """Every item of the report, in the workspace's order: the data coverage rows, then the extra items."""
    rows = [{"id": r.id, "label": coverage_tour.TOUR_LABELS[r.id], "group": r.group, "kind": r.kind, "drill": r.drill}
            for r in coverage_tour.ROWS]
    extra = [{"id": i, "label": label, "group": group, "kind": "backlog", "drill": drill}
             for i, (label, group, drill) in TW.EXTRA_ITEMS.items()]
    return rows + extra


CATALOGUE: list[dict] = _catalogue()
KIND_OF = {i["id"]: i["kind"] for i in CATALOGUE}


# ── reading ──────────────────────────────────────────────────────────────────────────────────────────────────────────
async def _reference_rows(ctx: Ctx) -> dict:
    from services.reference_price import store as RP

    return {r["source_key"]: {"available": True, "status": RP.status_of(dict(r))}
            for r in await _cis_rows(ctx, RP.SCOPE_SQL)}


async def _plan_rows(ctx: Ctx) -> dict:
    from services.content_workspace import impact as IM

    return {r["source_id"]: int(r["plans"]) for r in await _cis_rows(ctx, IM.BOOKING_PLANS_BY_KEY_SQL)}


async def _priced_keys(ctx: Ctx) -> dict:
    from services.content_workspace import impact as IM

    return {r["source_id"]: True for r in await _cis_rows(ctx, IM.BOOKING_PRICED_KEYS_SQL)}


EXTRA_SOURCES: dict[str, Callable[[Ctx], Awaitable[dict]]] = {
    "reference": _reference_rows, "plans": _plan_rows, "from_price": _priced_keys,
}


async def _read(pool: Any) -> tuple[list[dict], dict, dict]:
    ctx = Ctx(pool)
    tours = [dict(r) for r in await _cis_rows(ctx, TOURS_SQL, MASTER_TENANT)]
    coverage, *extras = await asyncio.gather(
        by_tour.read_all(ctx), *(run_source(f"tours_missing.{k}", ctx, "fast", fn) for k, fn in EXTRA_SOURCES.items()))
    return tours, coverage, dict(zip(EXTRA_SOURCES, extras, strict=True))


# ── one tour ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def _why(source: dict) -> str:
    return source.get("reason") or source["status"]


def _extra_of(tour: dict, extras: dict) -> tuple[list[str], dict[str, str]]:
    """(the extra items the tour misses by the workspace's ``extra_gaps``, {item not known: reason})."""
    key, unknown = tour["source_key"], {}
    ref, plans, priced = extras["reference"], extras["plans"], extras["from_price"]
    reference = ref["values"].get(key) if ref["status"] == "ok" else None
    if reference is None:
        why = "no_row" if ref["status"] == "ok" else _why(ref)
        unknown.update({i: why for i in TW.EXTRA_ITEMS if i.startswith(REFERENCE_PREFIX)})
    booking: dict = {"available": plans["status"] == "ok"}
    if booking["available"]:
        booking.update(plans=plans["values"].get(key, 0),
                       from_price=(key in priced["values"]) if priced["status"] == "ok" else None)
        if booking["plans"] and booking["from_price"] is None:
            unknown["booking.no_from_price"] = _why(priced)
    else:
        unknown.update({i: _why(plans) for i in ("booking.no_trip_plan", "booking.no_from_price")})
    prices = {"reference": reference or {"available": False}, "booking": booking,
              "from_price": True if booking.get("from_price") else None}
    # A supplier id is a link even when Booking's list cannot be read (the workspace's rule).
    supplier = {"available": True, "supplier": tour["supplier_id"]}
    return [i["id"] for i in TW.extra_gaps(prices, supplier, {"state": TW.state_of(tour)})], unknown


def tour_entry(tour: dict, coverage: dict, extras: dict, as_of: str) -> dict:
    """One tour with the items it misses, the ones accepted as expected and the ones not known."""
    g = coverage_tour.gaps_of(by_tour.sources_of(coverage, tour["tour_id"]), as_of)
    items = [i["id"] for i in g["items"] if i["status"] != "na"]
    unknown = {i["id"]: i["reason"] or "not_read" for i in g["items"] if i["status"] == "na"}
    extra, extra_unknown = _extra_of(tour, extras)
    return {
        "catalog_key": tour["source_key"], "tour_id": tour["tour_id"], "name": tour["name"],
        "country": (tour["country"] or "").strip() or NO_COUNTRY,
        "items": items + extra, "unknown": {**unknown, **extra_unknown},
        "expected": [r["id"] for r in g["rows"] if r["status"] == "ok" and (r["missing"] or 0) > 0],
    }


def assemble(tours: list[dict], coverage: dict, extras: dict, as_of: str) -> list[dict]:
    return [tour_entry(t, coverage, extras, as_of) for t in tours]


async def _compute(pool: Any) -> dict:
    as_of = datetime.now(timezone.utc).isoformat()
    tours, coverage, extras = await _read(pool)
    # Off the event loop: some 20 rules per tour, plus the parse of its price text.
    entries = await asyncio.to_thread(assemble, tours, coverage, extras, as_of)
    final = all(settled(s) for s in (*coverage.values(), *extras.values()))
    return {"status": "ok" if final else "partial", "as_of": as_of, "tours": entries}


# ── the answer ───────────────────────────────────────────────────────────────────────────────────────────────────────
def _gaps(tour: dict) -> list[str]:
    """What needs work: the items of kind must / backlog (an info item is listed, never counted as a gap)."""
    return [i for i in tour["items"] if KIND_OF[i] != "info"]


def _tally(tours: list[dict], ids: list[str]) -> dict[str, dict]:
    """Per item: tours that list it, tours accepted as expected, tours not known. ``missing`` is null when nothing
    could be read."""
    out: dict[str, dict] = {i: {"missing": 0, "expected": 0, "unknown": 0} for i in ids}
    for t in tours:
        for field, held in (("missing", t["items"]), ("expected", t["expected"]), ("unknown", t["unknown"])):
            for i in held:
                if i in out:
                    out[i][field] += 1
    for c in out.values():
        if c["unknown"] and not c["missing"]:
            c["missing"] = None
    return out


def _country(name: str, tours: list[dict], ids: list[str]) -> dict:
    counts = _tally(tours, ids)
    return {"country": name, "live": len(tours), "with_gap": sum(1 for t in tours if _gaps(t)),
            "gaps": sum(len(_gaps(t)) for t in tours),
            "missing": {i: c["missing"] for i, c in counts.items()}}


def _tour_order(t: dict) -> tuple:
    gaps = _gaps(t)
    must = sum(1 for i in gaps if KIND_OF[i] == "must")
    return (-len(gaps), -must, t["country"].lower(), (t["name"] or "").lower(), t["catalog_key"])


def _hide_reference(tours: list[dict]) -> list[dict]:
    def keep(i: str) -> bool:
        return not i.startswith(REFERENCE_PREFIX)
    return [{**t, "items": [i for i in t["items"] if keep(i)],
             "unknown": {i: why for i, why in t["unknown"].items() if keep(i)}} for t in tours]


def view(report: dict, *, reference_price_read: bool, country: Optional[str] = None, item: Optional[str] = None,
         page: int = 1, page_size: int = 50) -> dict:
    """The answer for one caller: the counts of every item in the scope (all countries, or ``country``), the countries
    and the tours of the filter, both most gaps first (by ``item`` when one is chosen). A ``page`` past the end gives
    the last page, with its number."""
    catalogue = [i for i in CATALOGUE if reference_price_read or not i["id"].startswith(REFERENCE_PREFIX)]
    ids = [i["id"] for i in catalogue]
    if item and item not in ids:
        raise UnknownItem(item)
    tours = report["tours"] if reference_price_read else _hide_reference(report["tours"])
    by_country: dict[str, list[dict]] = {}
    for t in tours:
        by_country.setdefault(t["country"], []).append(t)
    countries = [_country(name, ts, ids) for name, ts in by_country.items()]
    if item:
        countries = [c for c in countries if c["missing"][item] != 0]
    countries.sort(key=lambda c: (-((c["missing"][item] or 0) if item else c["gaps"]), -c["gaps"],
                                  c["country"].lower()))
    scope = by_country.get(country, []) if country else tours
    counts = _tally(scope, ids)
    reasons: dict[str, str] = {}
    for t in scope:
        reasons.update(t["unknown"])
    rows = sorted((t for t in scope if (item in t["items"] if item else t["items"] or t["unknown"])), key=_tour_order)
    page = min(page, max(1, math.ceil(len(rows) / page_size)))
    start = (page - 1) * page_size
    return {
        "as_of": report["as_of"], "stale": bool(report.get("_stale")),
        "live": len(scope), "with_gap": sum(1 for t in scope if _gaps(t)),
        "items": [{**i, **counts[i["id"]], "reason": reasons.get(i["id"])} for i in catalogue],
        "country_names": sorted(by_country, key=str.lower),
        "countries": countries,
        "tours": {"total": len(rows), "page": page, "page_size": page_size, "rows": [
            {"catalog_key": t["catalog_key"], "tour_id": t["tour_id"], "name": t["name"], "country": t["country"],
             "gaps": len(_gaps(t)), "items": t["items"], "unknown": sorted(t["unknown"])}
            for t in rows[start:start + page_size]]},
    }


async def report(pool: Any, redis: Any) -> dict:
    """The whole report, cached. Raises :class:`ReportUnavailable` when the live tours could not be read."""
    out = await cache.cached_section(redis, "report", TIER_TTL_S["fast"], lambda: _compute(pool), needs_cache=False,
                                     key_prefix=KEY_PREFIX, single_flight=True, lock_ttl_s=LOCK_TTL_S)
    if "tours" not in out:
        raise ReportUnavailable(out.get("message") or "The report could not be loaded. Try again in a minute.")
    return out
