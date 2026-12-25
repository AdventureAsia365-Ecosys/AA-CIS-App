"""AA-1482 — the DRY RUN of the new tour SKUs: what each live tour's SKU would be, or why a person must decide.

  country and code  of the first place of day 1 (catalog.v_tour_place, in the order the day's text names the places)
  year              the setting cis.content.sku.year
  order             the number that ends the tour's present SKU, kept

Nothing is guessed and nothing is renamed. A tour is ``undecided`` with the first reason that applies (REASONS); the
Tour SKUs list (view New format) shows it to the content staff, who type the SKU or confirm the place's code in the
setting cis.content.sku.place_codes. The job kind ``tour_sku_proposal`` replaces the stored rows whole
(silver_aa_internal.tour_sku_proposal).
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Iterable, Mapping, Optional

from services.content_workspace import sku as SKU
from services.content_workspace.sku_format import SkuFormat, old_code, place_codes, sku_format
from services.content_workspace.sku_places import SETTING, PlaceCodes
from services.places.names import country_norm
from services.tour_sync.defs import LIVE

KIND = "tour_sku_proposal"
PROPOSED, UNDECIDED, CURRENT = "proposed", "undecided", "current"
STATES = (UNDECIDED, PROPOSED, CURRENT)

NO_PLACE, NO_COUNTRY, NO_CODE, SEVERAL_CODES, CODE_DIFFERS, NO_ORDER, CLASH = (
    "no_day1_place", "no_country", "no_place_code", "several_place_codes", "code_differs", "no_old_number",
    "order_clash")
REASONS = (NO_PLACE, NO_COUNTRY, NO_CODE, SEVERAL_CODES, CODE_DIFFERS, NO_ORDER, CLASH)
_SHOWN = 5  # technical-constant: how many places / tours one row's detail names

NO_TENANT_SQL = "SELECT set_config('app.tenant_id', '', true)"
TOURS_SQL = f"""
    WITH {LIVE}
    SELECT l.tour_id::text AS tour_id, l.source_id AS group_key, {SKU._KEY_SQL} AS sku_key
      FROM live l JOIN silver_aa_internal.raw_tours rt ON rt.tour_id = l.tour_id ORDER BY l.source_id"""
PLACES_SQL = """
    SELECT p.tour_id::text AS tour_id, p.place_name, p.place_display_name, p.destination_name, p.locality, p.country
      FROM catalog.v_tour_place p WHERE p.day_number = 1 ORDER BY p.tour_id, p.position"""
COUNTRIES_SQL = "SELECT btrim(iso2::text) AS iso2, name, iso_name, aliases FROM shared.countries"
CLEAR_SQL = "DELETE FROM silver_aa_internal.tour_sku_proposal"
STORE_SQL = """
    INSERT INTO silver_aa_internal.tour_sku_proposal
           (group_key, tour_id, current_sku, proposed_sku, state, reason, detail, job_id)
    SELECT r.group_key, r.tour_id, r.current_sku, r.proposed_sku, r.state, r.reason, r.detail, $2::uuid
      FROM jsonb_to_recordset($1::jsonb) AS r (group_key uuid, tour_id uuid, current_sku text, proposed_sku text,
                                               state text, reason text, detail jsonb)"""
LOCK_SQL = "SELECT pg_advisory_xact_lock(hashtext('aa1482.tour_sku_proposal')) AS locked"


@dataclass
class Row:
    group_key: str
    tour_id: str
    current_sku: Optional[str]
    state: str = UNDECIDED
    reason: Optional[str] = None
    proposed_sku: Optional[str] = None
    detail: dict = field(default_factory=dict)

    def undecided(self, reason: str) -> "Row":
        self.state, self.reason, self.proposed_sku = UNDECIDED, reason, None
        return self


# ── pure ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def country_index(rows: Iterable[Mapping]) -> dict[str, str]:
    """Every name of a country, as compared -> its ISO2 code."""
    out: dict[str, str] = {}
    for r in rows:
        for name in (r["iso2"], r["name"], r["iso_name"], *(r["aliases"] or [])):
            out.setdefault(country_norm(name), r["iso2"])
    return out


def _codes_of(place: Mapping, countries: Mapping[str, str], codes: PlaceCodes):
    """(country ISO2, codes, source) of one day-1 place: its own name first, then the town it is in."""
    iso2 = countries.get(country_norm(place["country"]))
    if not iso2:
        return None, frozenset(), None
    own = codes.find(iso2, (place["destination_name"], place["place_display_name"], place["place_name"]))
    return (iso2, *(own if own[0] else codes.find(iso2, (place["locality"],))))


def _decide(row: Row, places: list[Mapping], countries: Mapping[str, str], codes: PlaceCodes, fmt: SkuFormat) -> Row:
    """One tour on its own: the proposal, or the first reason a person must decide."""
    if fmt.matches(row.current_sku):
        row.state = CURRENT
        return row
    if not places:
        return row.undecided(NO_PLACE)
    row.detail["places"] = [p["place_display_name"] or p["place_name"] for p in places[:_SHOWN]]
    row.detail["old_code"] = old_code(row.current_sku)
    found = [_codes_of(p, countries, codes) for p in places]
    iso2, first, source = found[0]
    if not iso2:
        return row.undecided(NO_COUNTRY)
    row.detail["country"] = iso2
    every = sorted({c for _iso, some, _source in found for c in some})
    row.detail["codes"] = every
    if not first:
        return row.undecided(NO_CODE)
    row.detail["code_source"] = source
    if len(every) > 1:
        return row.undecided(SEVERAL_CODES)
    if source != SETTING and row.detail["old_code"] and row.detail["old_code"] != every[0]:
        return row.undecided(CODE_DIFFERS)
    order = fmt.old_order(row.current_sku)
    if order is None:
        return row.undecided(NO_ORDER)
    row.state, row.proposed_sku = PROPOSED, fmt.build(iso2, every[0], order)
    return row


def _refuse_clashes(rows: list[Row], held: Mapping[str, set[str]]) -> None:
    """A new SKU two tours would share, or that another tour has (or had): all those tours are undecided."""
    by_sku: dict[str, list[Row]] = {}
    for r in rows:
        if r.proposed_sku:
            by_sku.setdefault(r.proposed_sku, []).append(r)
    for sku, same in by_sku.items():
        groups = {r.group_key for r in same} | held.get(sku, set())
        if len(groups) > 1:
            for r in same:
                r.detail.update(wanted=sku, clashes_with=sorted(groups - {r.group_key})[:_SHOWN])
                r.undecided(CLASH)


def plan(tours: Iterable[Mapping], places: Iterable[Mapping], *, countries: Mapping[str, str], codes: PlaceCodes,
         fmt: SkuFormat, held: Mapping[str, set[str]]) -> list[Row]:
    """The row of every live tour. ``places``: PLACES_SQL rows in order; ``held``: SKU key -> the tours (group keys)
    that carry it now or as an old SKU, live or not."""
    by_tour: dict[str, list] = {}
    for p in places:
        by_tour.setdefault(p["tour_id"], []).append(p)
    rows = [_decide(Row(t["group_key"], t["tour_id"], t["sku_key"] or None), by_tour.get(t["tour_id"], []), countries,
                    codes, fmt) for t in tours]
    _refuse_clashes(rows, held)
    return rows


def counts(rows: Iterable[Row]) -> dict:
    out = {"tours": 0, **{s: 0 for s in STATES}, "reasons": {}}
    for r in rows:
        out["tours"] += 1
        out[r.state] += 1
        if r.reason:
            out["reasons"][r.reason] = out["reasons"].get(r.reason, 0) + 1
    return out


# ── database ──────────────────────────────────────────────────────────────────────────────────────────────────────
async def _held(conn) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    for r in await conn.fetch(SKU.CARRIERS_SQL):
        if r["sku_key"]:
            out.setdefault(r["sku_key"], set()).add(r["group_key"])
    return out


async def run(pool, job_id: Optional[str] = None) -> dict:
    """Work out every live tour and replace the stored rows. Returns the counts. Never writes a tour's SKU."""
    fmt, codes = await sku_format(), PlaceCodes(await place_codes())
    async with pool.acquire() as conn:
        async with conn.transaction():
            await conn.execute(NO_TENANT_SQL)
            await conn.fetchval(LOCK_SQL)
            rows = plan(await conn.fetch(TOURS_SQL), await conn.fetch(PLACES_SQL),
                        countries=country_index(await conn.fetch(COUNTRIES_SQL)), codes=codes, fmt=fmt,
                        held=await _held(conn))
            await conn.execute(CLEAR_SQL)
            await conn.execute(STORE_SQL, json.dumps([vars(r) for r in rows]), job_id)
    return counts(rows)


# A tour whose SKU changed after the run left the list: what the run said about it is out of date.
_OPEN_SQL = f"""
    FROM silver_aa_internal.tour_sku_proposal p
    JOIN silver_aa_internal.raw_tours rt ON rt.tour_id = p.tour_id
   WHERE rt.source_status = 'active' AND rt.deleted_at IS NULL
     AND {SKU._KEY_SQL} = COALESCE(p.current_sku, '')"""
COUNTS_SQL = f"SELECT p.state, p.reason, count(*)::int AS n {_OPEN_SQL} GROUP BY 1, 2"
LAST_RUN_SQL = "SELECT max(computed_at) AS at FROM silver_aa_internal.tour_sku_proposal"
_FILTER_SQL = """
     AND ($1::text IS NULL OR p.state = $1) AND ($2::text IS NULL OR p.reason = $2)
     AND ($3::text IS NULL OR rt.country_iso2 = $3)
     AND ($4 = '' OR strpos(lower(concat_ws(' ', rt.src_name, p.current_sku, p.proposed_sku)), lower($4)) > 0)"""
TOTAL_SQL = f"SELECT count(*)::int AS n {_OPEN_SQL} {_FILTER_SQL}"
ITEMS_SQL = f"""
    SELECT p.tour_id::text AS tour_id, rt.src_name AS name, rt.country, btrim(rt.country_iso2::text) AS country_iso2,
           p.current_sku, p.proposed_sku, p.state, p.reason, p.detail {_OPEN_SQL} {_FILTER_SQL}
     ORDER BY array_position(ARRAY['undecided', 'proposed', 'current'], p.state), rt.country, p.reason, rt.src_name,
              p.tour_id LIMIT $5 OFFSET $6"""


async def listing(pool, *, state: Optional[str] = None, reason: Optional[str] = None, country: Optional[str] = None,
                  q: str = "", limit: int = 50, offset: int = 0) -> dict:
    """The newest dry run as the content staff read it: counts over every tour, then the filtered rows."""
    args = (state, reason, country.upper() if country else None, q.strip())
    async with pool.acquire() as conn:
        grouped = await conn.fetch(COUNTS_SQL)
        at = await conn.fetchval(LAST_RUN_SQL)
        total = await conn.fetchval(TOTAL_SQL, *args)
        rows = await conn.fetch(ITEMS_SQL, *args, limit, offset)
    fmt = await sku_format()
    by_state = {s: sum(r["n"] for r in grouped if r["state"] == s) for s in STATES}
    return {"computed_at": at.isoformat() if at else None, "pattern": fmt.pattern, "year": fmt.year, **by_state,
            "reasons": {r["reason"]: r["n"] for r in grouped if r["reason"]}, "total": total,
            "items": [{**dict(r), "detail": json.loads(r["detail"]) if isinstance(r["detail"], str) else r["detail"]}
                      for r in rows]}


async def queue(pool, actor: str) -> tuple[str, bool]:
    """Queue one run unless one is queued or running: (job id, created)."""
    from shared.jobs.registry import enqueue

    async with pool.acquire() as conn:
        async with conn.transaction():
            await conn.fetchval(LOCK_SQL)
            waiting = await conn.fetchval("SELECT id::text FROM shared.job WHERE kind = $1 "
                                          "AND status IN ('queued', 'running') LIMIT 1", KIND)
            if waiting:
                return waiting, False
            return await enqueue(conn, KIND, {"requested_by": actor[:128]}, created_by=actor[:128])


__all__ = ["CLASH", "CODE_DIFFERS", "CURRENT", "KIND", "NO_CODE", "NO_COUNTRY", "NO_ORDER", "NO_PLACE", "PROPOSED",
           "REASONS", "SEVERAL_CODES", "STATES", "UNDECIDED", "Row", "counts", "country_index", "listing", "plan",
           "queue", "run"]
