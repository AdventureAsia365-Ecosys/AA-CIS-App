"""AA-1427 (S313, business owner on Jira CON-44) — set the SKU of existing tours from a reviewed mapping file.

The business owner's folder sheet names, per Drive photo folder, the catalogue tour and its SKU, with a status (Match,
Check, No match, Not a trip folder). Only six of 991 CIS tours had a SKU, so the photo sync (match.py) had
nothing to match by SKU. POST /admin/photos/sku-backfill takes the rows (country, catalogue tour name, SKU, status) as
JSON: the sheet itself stays out of the repo and out of this code.

- Only rows with status Match are written; every other row is listed (``skipped_status``) for the content staff.
- The tour is found in the row's country by its name (match.resolve_tour_name, the name rule of the photo sync):
  exact title first; a title only similar (one clear best) is written only with ``include_similar``; a tie is
  ``ambiguous``, nothing written.
- A tour that already has a different SKU is never overwritten (``tour_has_other_sku``); a SKU an active tour already
  carries is never given to a second one (``sku_on_other_tour``); one SKU for two tours, or two SKUs for one tour, in
  the same file refuses those rows (``sku_repeated`` / ``tour_repeated``).
- DRY RUN by default (no write). Apply: one transaction, the plan is made again inside it, the UPDATE only fills an
  empty SKU (a SKU written meanwhile is reported ``changed_meanwhile``), then one acp_shared.audit_log row per tour
  (written last, QRY-4). Running the same file again changes nothing (the rows are ``unchanged``).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, Mapping, Optional

from services.content_workspace.sku_alias import alias_rows  # noqa: F401  (the route reads it with load_tours)
from services.photos.match import (TOUR_AMBIGUOUS, TOUR_EXACT, TOUR_SIMILAR, build_sku_index, resolve_tour_name,
                                   sku_key)

AUDIT_ACTION = "tour.sku_backfilled"
AUDIT_RESOURCE = "raw_tour"
MATCH_STATUS = "match"

# Outcomes of one row. SET / SET_SIMILAR are the rows an apply writes (SET_SIMILAR only with include_similar).
SET, SET_SIMILAR, UNCHANGED = "set", "set_similar", "unchanged"
SKIPPED_STATUS, INVALID_SKU, NOT_FOUND, AMBIGUOUS = "skipped_status", "invalid_sku", "not_found", "ambiguous"
TOUR_HAS_OTHER_SKU, SKU_ON_OTHER_TOUR = "tour_has_other_sku", "sku_on_other_tour"
SKU_REPEATED, TOUR_REPEATED, DUPLICATE_ROW = "sku_repeated", "tour_repeated", "duplicate_row"
CHANGED_MEANWHILE = "changed_meanwhile"   # apply only: the tour got a SKU between the plan and the write
OUTCOMES = (SET, SET_SIMILAR, UNCHANGED, SKIPPED_STATUS, INVALID_SKU, NOT_FOUND, AMBIGUOUS, TOUR_HAS_OTHER_SKU,
            SKU_ON_OTHER_TOUR, SKU_REPEATED, TOUR_REPEATED, DUPLICATE_ROW, CHANGED_MEANWHILE)

TOURS_SQL = """
    SELECT rt.tour_id::text AS tour_id, rt.country, rt.country_iso2, rt.src_name, rt.sku,
           (SELECT gc.aa_name FROM silver_aa_internal.generated_content gc
             WHERE gc.tour_id = rt.tour_id ORDER BY gc.created_at DESC LIMIT 1) AS aa_name
      FROM silver_aa_internal.raw_tours rt
     WHERE rt.source_status = 'active' AND rt.deleted_at IS NULL"""
# Fills an EMPTY SKU only: a SKU that appeared between the plan and the write is never overwritten.
UPDATE_SQL = """
    UPDATE silver_aa_internal.raw_tours SET sku = $2
     WHERE tour_id = $1::uuid AND btrim(coalesce(sku, '')) = ''
       AND source_status = 'active' AND deleted_at IS NULL"""


def _text(value) -> str:
    return " ".join(str(value or "").split())


def _country_key(value) -> str:
    return _text(value).lower()


@dataclass
class RowPlan:
    line: int
    country: str
    tour_name: str
    sku: str
    status: str
    outcome: str
    tour_id: Optional[str] = None
    tour_src_name: Optional[str] = None
    current_sku: Optional[str] = None
    candidates: list = field(default_factory=list)
    other_tours: list = field(default_factory=list)
    score: Optional[float] = None

    def as_dict(self) -> dict:
        return {"line": self.line, "country": self.country, "tour_name": self.tour_name, "sku": self.sku,
                "status": self.status, "outcome": self.outcome, "tour_id": self.tour_id,
                "tour_src_name": self.tour_src_name, "current_sku": self.current_sku, "candidates": self.candidates,
                "other_tours": self.other_tours, "score": self.score}


@dataclass
class Plan:
    rows: list

    def writes(self, include_similar: bool) -> list:
        allowed = (SET, SET_SIMILAR) if include_similar else (SET,)
        return [r for r in self.rows if r.outcome in allowed]

    def summary(self, include_similar: bool) -> dict:
        by_outcome = {o: 0 for o in OUTCOMES}
        per: dict[str, dict] = {}
        for r in self.rows:
            by_outcome[r.outcome] += 1
            c = per.setdefault(r.country or "?", {"country": r.country or "?", **{o: 0 for o in OUTCOMES}})
            c[r.outcome] += 1
        statuses: dict[str, int] = {}
        for r in self.rows:
            statuses[r.status or "?"] = statuses.get(r.status or "?", 0) + 1
        return {"rows": len(self.rows), "match_rows": sum(1 for r in self.rows if r.status.lower() == MATCH_STATUS),
                "to_write": len(self.writes(include_similar)), "by_outcome": by_outcome, "by_status": statuses,
                "countries": sorted(per.values(), key=lambda c: c["country"])}


def _country_index(tours: list) -> dict[str, list]:
    """Country (name or ISO2, lower case) -> the (tour_id, src_name, aa_name) rows resolve_tour_name reads."""
    by_country: dict[str, list] = {}
    for t in tours:
        for key in {_country_key(t.get("country")), _country_key(t.get("country_iso2"))} - {""}:
            by_country.setdefault(key, []).append((t["tour_id"], t["src_name"], t.get("aa_name")))
    return by_country


def _new_row(n: int, raw: Mapping) -> RowPlan:
    return RowPlan(line=int(raw.get("line") or n), country=_text(raw.get("country")),
                   tour_name=_text(raw.get("tour_name")), sku=_text(raw.get("sku")), status=_text(raw.get("status")),
                   outcome=NOT_FOUND)


def _sku_holders(index, key: str, tour_id: str) -> list:
    """The active tours other than ``tour_id`` that already carry SKU ``key``."""
    held = index.duplicates.get(key, ()) or ([index.tours[key]] if key in index.tours else [])
    return sorted(t for t in held if t != tour_id)


def _place_sku(r: RowPlan, key: str, found, tour: Mapping, index) -> None:
    """The outcome of a row whose tour was found: unchanged, refused (the tour or the SKU is taken) or a write."""
    r.tour_id, r.tour_src_name, r.score = found.tour_id, tour["src_name"], found.score
    current = sku_key(tour["sku"])
    r.current_sku = _text(tour["sku"]) or None
    holders = _sku_holders(index, key, found.tour_id)
    if current == key:
        r.outcome = UNCHANGED
    elif current:
        r.outcome = TOUR_HAS_OTHER_SKU
    elif holders:
        r.outcome, r.other_tours = SKU_ON_OTHER_TOUR, holders
    else:
        r.outcome = SET if found.outcome == TOUR_EXACT else SET_SIMILAR


def _row_outcome(r: RowPlan, index, by_id: dict, by_country: dict) -> None:
    """The outcome of one mapping row against the active tours (before the in-file repeat pass)."""
    if r.status.lower() != MATCH_STATUS:
        r.outcome = SKIPPED_STATUS
        return
    key = sku_key(r.sku)
    if not key:
        r.outcome = INVALID_SKU
        return
    found = resolve_tour_name(r.tour_name, by_country.get(_country_key(r.country), []))
    if found.outcome == TOUR_AMBIGUOUS:
        r.outcome, r.candidates = AMBIGUOUS, list(found.candidates)
    elif found.outcome not in (TOUR_EXACT, TOUR_SIMILAR):
        r.outcome = NOT_FOUND
    else:
        _place_sku(r, key, found, by_id[found.tour_id], index)


def _repeat_maps(live: list) -> tuple[dict, dict]:
    """SKU -> the tours the file gives it, and tour -> the SKUs the file gives it."""
    tours_of_sku: dict[str, set] = {}
    skus_of_tour: dict[str, set] = {}
    for r in live:
        tours_of_sku.setdefault(sku_key(r.sku), set()).add(r.tour_id)
        skus_of_tour.setdefault(r.tour_id, set()).add(sku_key(r.sku))
    return tours_of_sku, skus_of_tour


def _refuse_in_file_repeats(out: list) -> None:
    """Inside the file: one SKU for two tours, or two SKUs for one tour, refuses those rows; the same pair twice is
    written once (the later rows are duplicate_row)."""
    live = [r for r in out if r.outcome in (SET, SET_SIMILAR, UNCHANGED)]
    tours_of_sku, skus_of_tour = _repeat_maps(live)
    seen: set = set()
    for r in live:
        k = sku_key(r.sku)
        if len(tours_of_sku[k]) > 1:
            r.outcome, r.other_tours = SKU_REPEATED, sorted(t for t in tours_of_sku[k] if t != r.tour_id)
        elif len(skus_of_tour[r.tour_id]) > 1:
            r.outcome = TOUR_REPEATED
        elif (r.tour_id, k) in seen:
            r.outcome = DUPLICATE_ROW
        seen.add((r.tour_id, k))


def plan_rows(rows: Iterable[Mapping], tours: Iterable[Mapping], aliases: Iterable[tuple] = ()) -> Plan:
    """Pure: the outcome of every mapping row against the active tours (TOURS_SQL rows). The SKU index is global (a
    SKU is one tour's code whatever its country), the name match is per country. ``aliases``: (tour id, old SKU)
    rows; an old SKU is taken too (AA-1482)."""
    tours = [dict(t) for t in tours]
    index = build_sku_index([*((t["tour_id"], t["sku"]) for t in tours), *aliases])
    by_id = {t["tour_id"]: t for t in tours}
    by_country = _country_index(tours)
    out = [_new_row(n, raw) for n, raw in enumerate(rows, 1)]
    for r in out:
        _row_outcome(r, index, by_id, by_country)
    _refuse_in_file_repeats(out)
    return Plan(out)


async def load_tours(conn) -> list:
    return [dict(r) for r in await conn.fetch(TOURS_SQL)]


async def apply_plan(conn, plan: Plan, *, include_similar: bool, actor: str, source: Optional[str]) -> int:
    """Write the plan (inside the caller's transaction): fill each empty SKU, then one audit row per tour written.
    Returns the number of tours written; a tour whose SKU appeared meanwhile is marked changed_meanwhile."""
    from services.acp_shared.audit_log import write_audit_log

    written: list[RowPlan] = []
    for r in plan.writes(include_similar):
        res = await conn.execute(UPDATE_SQL, r.tour_id, r.sku)
        if res.split()[-1] == "1":
            written.append(r)
        else:
            r.outcome = CHANGED_MEANWHILE
    for r in written:   # audit rows last: the audit chain trigger takes a transaction lock (QRY-4)
        await write_audit_log(conn, tenant_id=None, actor=(actor or "admin")[:64], action=AUDIT_ACTION,
                              resource_type=AUDIT_RESOURCE, resource_id=r.tour_id,
                              details={"sku": r.sku, "previous_sku": None, "match": r.outcome, "score": r.score,
                                       "line": r.line, "country": r.country, "tour_name": r.tour_name,
                                       "source": source or "mapping file"})
    return len(written)
