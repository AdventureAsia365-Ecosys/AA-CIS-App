"""AA-1427 step 2 (S315, tech lead 17/12/2026: the SKU is a field of the tour editor; a bulk list only helps the first
fill) — the tour SKU (``silver_aa_internal.raw_tours.sku``) as staff set it.

  check        is this SKU free for this tour? (the editor asks while the person types)
  set_one      the editor's save: a SKU another active tour carries is refused (409 ``sku_taken``, the tour named);
               a change of a SKU the tour already had needs a reason (422 ``reason_required``); one audit row
  report       the tours without a SKU and the SKUs two or more tours share (conflicts), for the first fill
  bulk         the list's save: many tours at once, DRY RUN first, one reason, the same refusals per row

A SKU is compared as services/photos/match.py ``sku_key`` does (spaces collapsed, upper case) and stored that way. Two
tours never share one: the photo sync refuses a shared SKU (no folder matches it), so a second holder would take the
photos away from the first. The versions of one tour (one source group) count as one tour.

AA-1482: a tour that moves to the new format (CC-AAA-YYNNN, sku_format.py) keeps its old SKU as an alias
(sku_alias.py). An alias counts as held: no other tour can take it, and a sheet row with it keeps the tour's new SKU.

After a save that changed a SKU, the photo match runs again for the tour's country (job kind ``photo_match``, parts
``folders``, trigger ``sku_edit``): a folder whose name carries the new SKU moves to the tour, one that carried the old
one is scored again. The run is queued by the system with a short debounce (one run per country for a burst of
saves), and only writes to Drive sources whose folders were already reviewed (services/jobs/photo_match_job.py).
"""
from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from typing import Iterable, Mapping, Optional

import structlog

from services.content_workspace import sku_alias
from services.photos.match import MIN_SKU_LEN
from shared import admin_limits

logger = structlog.get_logger()

AUDIT_ACTION = "tour.sku_changed"
AUDIT_RESOURCE = "raw_tour"
SKU_MAX_LEN = 40   # technical-constant: a code, never a sentence; folder names carry it as one token
VIEWS = ("missing", "conflicts", "all")
_SKU_RE = re.compile(r"^[A-Z0-9](?:[A-Z0-9._-]*[A-Z0-9])?$")

# Outcomes of one bulk row. SET is the one an apply writes.
SET, UNCHANGED, INVALID_SKU, NOT_FOUND = "set", "unchanged", "invalid_sku", "not_found"
SKU_TAKEN, SKU_REPEATED, TOUR_REPEATED, CHANGED_MEANWHILE = "sku_taken", "sku_repeated", "tour_repeated", \
    "changed_meanwhile"

_KEY_SQL = "upper(regexp_replace(btrim(coalesce(rt.sku, '')), '\\s+', ' ', 'g'))"
ACTIVE_SQL = f"""
    SELECT rt.tour_id::text AS tour_id, rt.src_name, rt.country, btrim(rt.country_iso2::text) AS country_iso2,
           rt.entry_origin, rt.sku, {_KEY_SQL} AS sku_key, COALESCE(rt.source_group_id, rt.tour_id)::text AS group_key
      FROM silver_aa_internal.raw_tours rt
     WHERE rt.source_status = 'active' AND rt.deleted_at IS NULL"""
# Every SKU an active tour answers to: the one it has and its old ones (AA-1482).
CARRIERS_SQL = f"""
    SELECT c.* FROM ({ACTIVE_SQL}) c
    UNION ALL
    SELECT c.tour_id, c.src_name, c.country, c.country_iso2, c.entry_origin, c.sku, a.sku_key, c.group_key
      FROM ({ACTIVE_SQL}) c JOIN silver_aa_internal.tour_sku_alias a ON a.group_key::text = c.group_key"""
HOLDERS_SQL = f"SELECT * FROM ({CARRIERS_SQL}) h WHERE h.sku_key = ANY($1::text[]) ORDER BY h.src_name, h.tour_id"
TOURS_FOR_UPDATE_SQL = ACTIVE_SQL + " AND rt.tour_id = ANY($1::uuid[]) ORDER BY rt.tour_id FOR UPDATE OF rt"
TOUR_SQL = f"""
    SELECT rt.tour_id::text AS tour_id, rt.src_name, rt.country, btrim(rt.country_iso2::text) AS country_iso2,
           rt.sku, {_KEY_SQL} AS sku_key, COALESCE(rt.source_group_id, rt.tour_id)::text AS group_key,
           rt.source_status::text AS source_status, rt.deleted_at
      FROM silver_aa_internal.raw_tours rt WHERE rt.tour_id = $1::uuid"""
UPDATE_SQL = "UPDATE silver_aa_internal.raw_tours SET sku = $2 WHERE tour_id = $1::uuid"
LOCK_SQL = "SELECT pg_advisory_xact_lock(hashtext('aa1427.tour_sku:' || $1)) AS locked"
PHOTO_COUNTRY_SQL = """
    SELECT c.name AS country FROM shared.drive_source s JOIN shared.countries c ON c.iso2 = s.country_iso2
     WHERE s.active AND s.kind IN ('auto', 'tour_folders', 'place_library') AND btrim(s.country_iso2::text) = $1
     LIMIT 1"""


class SkuError(Exception):
    """A refused SKU save: the HTTP status, a stable code, a message for the person and extra fields."""

    def __init__(self, status: int, code: str, message: str, extra: Optional[dict] = None):
        super().__init__(status, code, message, extra)
        self.status, self.code, self.message, self.extra = status, code, message, extra or {}

    def detail(self) -> dict:
        return {"code": self.code, "message": self.message, **self.extra}


# ── pure ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def normal(raw: Optional[str]) -> str:
    """The SKU as it is stored and compared: spaces trimmed and collapsed, upper case ("" for blank)."""
    return " ".join((raw or "").split()).upper()


def problem_of(key: str) -> Optional[str]:
    """Why a (normalised, non-blank) SKU cannot be used, or None."""
    if len(key) < MIN_SKU_LEN:
        return "too_short"
    if len(key) > SKU_MAX_LEN:
        return "too_long"
    if not _SKU_RE.match(key):
        return "bad_characters"
    return None


PROBLEM_TEXT = {
    "too_short": f"A SKU has at least {MIN_SKU_LEN} characters",
    "too_long": f"A SKU has at most {SKU_MAX_LEN} characters",
    "bad_characters": "A SKU uses only letters, digits, hyphens, dots and underscores, with no space",
}


def editor_fields(row: Mapping) -> dict:
    """The SKU fields of the tour editor (store.read_tour): the SKU field (PUT /tours/{id}/sku) is open for any
    active tour."""
    return {"sku": row.get("sku"),
            "active": row.get("source_status") == "active" and row.get("deleted_at") is None}


def holder_view(row: Mapping) -> dict:
    return {"tour_id": row["tour_id"], "name": row["src_name"], "country": row["country"]}


def others(holders: Iterable[Mapping], tour_id: Optional[str], group_key: Optional[str]) -> list[dict]:
    """The holders that are another tour (not this tour, not another version of it)."""
    return [holder_view(h) for h in holders
            if h["tour_id"] != tour_id and (not group_key or h["group_key"] != group_key)]


def taken_message(key: str, holders: list[dict]) -> str:
    first = holders[0]
    more = f" and {len(holders) - 1} more" if len(holders) > 1 else ""
    where = f" ({first['country']})" if first.get("country") else ""
    return f"SKU {key} is already on \u201c{first['name']}\u201d{where}{more}. Two tours never share a SKU."


@dataclass
class BulkRow:
    line: int
    tour_id: str
    sku: str
    outcome: str = SET
    message: Optional[str] = None
    name: Optional[str] = None
    country: Optional[str] = None
    previous_sku: Optional[str] = None
    holders: list = field(default_factory=list)

    def as_dict(self) -> dict:
        return {"line": self.line, "tour_id": self.tour_id, "sku": self.sku, "outcome": self.outcome,
                "message": self.message, "name": self.name, "country": self.country,
                "previous_sku": self.previous_sku, "holders": self.holders}


def _row_outcome(r: BulkRow, tour: Optional[Mapping], holders: list) -> None:
    if tour is None:
        r.outcome, r.message = NOT_FOUND, "No active tour with this id"
        return
    r.name, r.country, r.previous_sku = tour["src_name"], tour["country"], tour["sku_key"] or None
    problem = problem_of(r.sku) if r.sku else "too_short"
    if problem:
        r.outcome, r.message = INVALID_SKU, PROBLEM_TEXT[problem]
    elif tour["sku_key"] == r.sku:
        r.outcome = UNCHANGED
    elif (held := others(holders, tour["tour_id"], tour["group_key"])):
        r.outcome, r.message, r.holders = SKU_TAKEN, taken_message(r.sku, held), held


def _refuse_repeats(rows: list[BulkRow]) -> None:
    """One SKU for two tours, or two SKUs for one tour, in the same request: those rows are refused."""
    by_sku: dict[str, list[BulkRow]] = {}
    by_tour: dict[str, list[BulkRow]] = {}
    for r in rows:
        if r.outcome in (SET, UNCHANGED):
            by_sku.setdefault(r.sku, []).append(r)
            by_tour.setdefault(r.tour_id, []).append(r)
    for group, code, text in ((by_sku, SKU_REPEATED, "This SKU is given to two tours in this list"),
                              (by_tour, TOUR_REPEATED, "This tour gets two SKUs in this list")):
        for same in group.values():
            if len({(r.tour_id, r.sku) for r in same}) > 1:
                for r in same:
                    r.outcome, r.message = code, text


def plan_bulk(items: Iterable[Mapping], tours: Mapping[str, Mapping], holders: Iterable[Mapping]) -> list[BulkRow]:
    """Pure: the outcome of every row. ``tours``: the active tours of the request by id (ACTIVE_SQL rows);
    ``holders``: the active tours that carry one of the requested SKUs (HOLDERS_SQL rows)."""
    by_key: dict[str, list] = {}
    for h in holders:
        by_key.setdefault(h["sku_key"], []).append(h)
    rows = []
    for n, item in enumerate(items, start=1):
        r = BulkRow(n, str(item.get("tour_id") or ""), normal(item.get("sku")))
        _row_outcome(r, tours.get(r.tour_id), by_key.get(r.sku, []))
        rows.append(r)
    _refuse_repeats(rows)
    return rows


def summary(rows: list[BulkRow]) -> dict:
    counts: dict[str, int] = {}
    for r in rows:
        counts[r.outcome] = counts.get(r.outcome, 0) + 1
    return counts


def _match_view(row: Mapping, view: str, shared: Mapping[str, int]) -> bool:
    if view == "missing":
        return not row["sku_key"]
    if view == "conflicts":
        return shared.get(row["sku_key"] or "", 0) > 1
    return True


def build_report(rows: Iterable[Mapping], *, view: str = "missing", country: Optional[str] = None, q: str = "",
                 limit: int = 50, offset: int = 0) -> dict:
    """Pure: the SKU list of the active tours (ACTIVE_SQL rows). Counts are over every active tour; ``items`` are the
    rows of ``view`` in the country and matching ``q`` (name or SKU), conflicts grouped by SKU."""
    rows = list(rows)
    groups: dict[str, set] = {}
    for r in rows:
        if r["sku_key"]:
            groups.setdefault(r["sku_key"], set()).add(r["group_key"])
    shared = {k: len(v) for k, v in groups.items()}
    conflict_tours = [r for r in rows if shared.get(r["sku_key"] or "", 0) > 1]
    needle = q.strip().lower()
    picked = [r for r in rows if _match_view(r, view, shared)
              and (not country or (r["country_iso2"] or "").upper() == country.upper())
              and (not needle or needle in (r["src_name"] or "").lower() or needle in (r["sku_key"] or "").lower())]
    picked.sort(key=lambda r: ((r["sku_key"] or "") if view == "conflicts" else "", (r["country"] or ""),
                               (r["src_name"] or "").lower(), r["tour_id"]))
    items = [{"tour_id": r["tour_id"], "name": r["src_name"], "country": r["country"],
              "country_iso2": r["country_iso2"], "entry_origin": r["entry_origin"], "sku": r["sku_key"] or None,
              "shared_by": shared.get(r["sku_key"] or "", 0) if r["sku_key"] else 0}
             for r in picked[offset:offset + limit]]
    return {"view": view, "total": len(picked), "items": items, "active": len(rows),
            "with_sku": sum(1 for r in rows if r["sku_key"]), "missing": sum(1 for r in rows if not r["sku_key"]),
            "conflict_tours": len(conflict_tours), "conflict_skus": sum(1 for n in shared.values() if n > 1)}


# ── database ──────────────────────────────────────────────────────────────────────────────────────────────────────
def _uuid_or_none(value: Optional[str]) -> Optional[str]:
    try:
        return str(uuid.UUID(str(value))) if value else None
    except ValueError:
        return None


async def check(pool, raw: Optional[str], tour_id: Optional[str] = None) -> dict:
    """May ``tour_id`` take this SKU? {sku, ok, problem, message, holders}. A read, nothing is locked."""
    key = normal(raw)
    if not key:
        return {"sku": "", "ok": True, "problem": None, "message": None, "holders": []}
    problem = problem_of(key)
    if problem:
        return {"sku": key, "ok": False, "problem": problem, "message": PROBLEM_TEXT[problem], "holders": []}
    tid = _uuid_or_none(tour_id)
    async with pool.acquire() as conn:
        group = await conn.fetchval("SELECT COALESCE(source_group_id, tour_id)::text AS g FROM "
                                    "silver_aa_internal.raw_tours WHERE tour_id = $1::uuid", tid) if tid else None
        held = others(await conn.fetch(HOLDERS_SQL, [key]), tid, group)
    if held:
        return {"sku": key, "ok": False, "problem": SKU_TAKEN, "message": taken_message(key, held), "holders": held}
    return {"sku": key, "ok": True, "problem": None, "message": None, "holders": []}


async def _audit(conn, *, actor: str, tour_id: str, sku: Optional[str], previous: Optional[str], reason: Optional[str],
                 source: str, country: Optional[str], name: Optional[str]) -> None:
    from services.acp_shared.audit_log import write_audit_log

    await write_audit_log(conn, tenant_id=None, actor=(actor or "admin")[:64], action=AUDIT_ACTION,
                          resource_type=AUDIT_RESOURCE, resource_id=tour_id,
                          details={"sku": sku, "previous_sku": previous, "reason": reason, "source": source,
                                   "country": country, "tour_name": name})


def _refuse_one(tour, key: str, reason: Optional[str]) -> None:
    if tour is None:
        raise SkuError(404, "not_found", "Tour not found")
    if tour["source_status"] != "active" or tour["deleted_at"] is not None:
        raise SkuError(409, "tour_not_active", "Only an active tour takes a SKU: this one is an old version or trashed")
    if key and (problem := problem_of(key)):
        raise SkuError(422, "invalid_sku", PROBLEM_TEXT[problem], {"problem": problem})
    if tour["sku_key"] and admin_limits.reason_too_short(reason):
        raise SkuError(422, "reason_required",
                       f"Changing a tour's SKU needs a reason (at least {admin_limits.reason_min()} characters)",
                       {"previous_sku": tour["sku_key"]})


async def set_one(pool, tour_id: str, raw: Optional[str], *, reason: Optional[str], actor: str) -> dict:
    """The editor's save of one tour's SKU (blank clears it). The photo match of the country runs again after a
    change."""
    key = normal(raw)
    reason = (reason or "").strip() or None
    async with pool.acquire() as conn:
        async with conn.transaction():
            if key:
                await conn.fetchval(LOCK_SQL, key)    # two saves of one SKU on two tours: the second sees the first
            tour = await conn.fetchrow(TOUR_SQL + " FOR UPDATE OF rt", tour_id)
            if tour is not None and (tour["sku_key"] or "") == key:
                return {"tour_id": tour_id, "sku": key or None, "previous_sku": key or None, "changed": False,
                        "photo_match": None}
            _refuse_one(tour, key, reason)
            held = others(await conn.fetch(HOLDERS_SQL, [key]), tour_id, tour["group_key"]) if key else []
            if held:
                raise SkuError(409, SKU_TAKEN, taken_message(key, held), {"holders": held})
            await conn.execute(UPDATE_SQL, tour_id, key or None)
            await sku_alias.keep_old(conn, tour_id, old=tour["sku_key"], new=key, actor=actor)
            # the id as the database writes it, not the URL's text: import_undo.py finds a person's change through it
            await _audit(conn, actor=actor, tour_id=tour["tour_id"], sku=key or None, previous=tour["sku_key"] or None,
                         reason=reason, source="tour_editor", country=tour["country"], name=tour["src_name"])
        rematch = await enqueue_rematch(conn, [tour["country_iso2"]])
    logger.info("aa1427_tour_sku_set", tour_id=tour_id, sku=key or None, previous=tour["sku_key"] or None)
    return {"tour_id": tour_id, "sku": key or None, "previous_sku": tour["sku_key"] or None, "changed": True,
            "photo_match": rematch.get(tour["country_iso2"] or "")}


async def report(pool, *, view: str = "missing", country: Optional[str] = None, q: str = "", limit: int = 50,
                 offset: int = 0) -> dict:
    async with pool.acquire() as conn:
        rows = await conn.fetch(ACTIVE_SQL)
    return build_report(rows, view=view, country=country, q=q, limit=limit, offset=offset)


async def _plan_in(conn, items: list[Mapping], *, lock: bool) -> list[BulkRow]:
    ids = sorted({i for i in (_uuid_or_none(it.get("tour_id")) for it in items) if i})
    keys = sorted({k for k in (normal(it.get("sku")) for it in items) if k})
    if lock:
        for k in keys:            # in one order: two bulk saves never wait on each other in a circle
            await conn.fetchval(LOCK_SQL, k)
    tours = {r["tour_id"]: r for r in await conn.fetch(TOURS_FOR_UPDATE_SQL if lock else
                                                     ACTIVE_SQL + " AND rt.tour_id = ANY($1::uuid[])", ids)}
    holders = await conn.fetch(HOLDERS_SQL, keys) if keys else []
    return plan_bulk(items, tours, holders)


async def bulk(pool, items: list[Mapping], *, reason: str, dry_run: bool, actor: str) -> dict:
    """The list's save: DRY RUN (default) answers every row's outcome; the apply plans again inside one transaction,
    writes the ``set`` rows, one audit row each (written last), then queues the photo match of each country."""
    async with pool.acquire() as conn:
        if dry_run:
            rows = await _plan_in(conn, items, lock=False)
            return {"dry_run": True, "rows": [r.as_dict() for r in rows], "summary": summary(rows)}
        async with conn.transaction():
            rows = await _plan_in(conn, items, lock=True)
            written = [r for r in rows if r.outcome == SET]
            for r in written:
                await conn.execute(UPDATE_SQL, r.tour_id, r.sku)
                await sku_alias.keep_old(conn, r.tour_id, old=r.previous_sku, new=r.sku, actor=actor)
            for r in written:   # audit rows last: the audit chain trigger takes a transaction lock (QRY-4)
                await _audit(conn, actor=actor, tour_id=r.tour_id, sku=r.sku, previous=r.previous_sku, reason=reason,
                             source="sku_list", country=r.country, name=r.name)
            countries = sorted({t["country_iso2"] for t in await conn.fetch(
                ACTIVE_SQL + " AND rt.tour_id = ANY($1::uuid[])", [r.tour_id for r in written])
                if t["country_iso2"]})
        rematch = await enqueue_rematch(conn, countries) if written else {}
    logger.info("aa1427_tour_sku_bulk", written=len(written), rows=len(rows))
    return {"dry_run": False, "rows": [r.as_dict() for r in rows], "summary": summary(rows), "written": len(written),
            "photo_match": rematch}


async def enqueue_rematch(db, iso2s: Iterable[Optional[str]], *,
                          reason: str = "tour SKU changed") -> dict[str, Optional[str]]:
    """Queue the photo match of each country that has a Drive photo source (one queued run per country absorbs a
    burst of saves). Best effort: a SKU save never fails on it. {iso2: job id, or None (no source / not queued)}."""
    from services.jobs.photo_match_job import FOLDERS, KIND, SKU_TRIGGER
    from shared.jobs.coalesce import enqueue_coalesced

    out: dict[str, Optional[str]] = {}
    for iso2 in sorted({(i or "").strip().upper() for i in iso2s if (i or "").strip()}):
        try:
            country = await db.fetchval(PHOTO_COUNTRY_SQL, iso2)
            if not country:
                out[iso2] = None
                continue
            match = {"trigger": SKU_TRIGGER, "country": country}
            out[iso2], _ = await enqueue_coalesced(
                db, KIND, {"parts": [FOLDERS], "dry_run": False, **match, "reason": reason},
                match=match, created_by="system:sku_edit")
        except Exception as exc:  # noqa: BLE001 — the SKU is saved; the nightly sync matches the folders anyway
            logger.warning("aa1427_sku_rematch_enqueue_failed", country=iso2, error=type(exc).__name__)
            out[iso2] = None
    return out


# ── upload (AA-1427, open from S313: "a shared SKU is refused with the row named") ─────────────────────────────────
def row_label(row: Mapping) -> str:
    """How the Upload names a sheet row: its tab and sheet row when known, else its tour name."""
    where = row.get("source_row_from")
    tab = row.get("source_tab")
    name = row.get("src_name") or "(no name)"
    if where:
        return f"Row {where}{f' of {tab}' if tab else ''} (\u201c{name}\u201d)"
    return f"\u201c{name}\u201d"


async def upload_refusal(conn, row: Mapping, in_file: dict[str, str], *, group_key: Optional[str] = None,
                         kept: Optional[str] = None) -> Optional[dict]:
    """The SKU of a row the Upload writes, refused when another active tour carries it or an earlier row of the file
    took it: the row is named. None when it is kept (or blank). ``in_file``: SKU key -> label of the row that took it;
    the caller adds a kept SKU to it. ``group_key``: the source group the row becomes a version of (its own versions
    are not another tour). ``kept``: the SKU the tour keeps instead (a re-upload of a tour that has one); without it
    the tour is written without a SKU."""
    key = normal(row.get("sku"))
    if not key:
        return None
    if key in in_file:
        holder = in_file[key]
    elif (held := others(await conn.fetch(HOLDERS_SQL, [key]), None, group_key)):
        holder = f"\u201c{held[0]['name']}\u201d" + (f" ({held[0]['country']})" if held[0].get("country") else "")
    else:
        return None
    outcome = (f"The tour keeps its SKU {kept}." if kept else
               "The tour is saved without a SKU; give it its own SKU in the tour editor.")
    return {"sku": key, "row": row_label(row), "holder": holder, "reason": "sku_shared", "kept": kept or None,
            "message": f"{row_label(row)}: SKU {key} is already on {holder}. {outcome}"}


async def version_sku(conn, row: Mapping, *, live_key: Optional[str],
                      group_key: Optional[str]) -> tuple[Optional[str], Optional[dict]]:
    """The SKU a version is written with when it becomes the live one of a tour (the Upload's staged accept:
    replace / update / create_new). ``live_key``: the SKU of the live version it replaces (staff may have set it in
    the editor, or the S313 backfill), None for a new tour. A blank sheet SKU keeps ``live_key``; the same SKU is
    kept; another one is taken only when no other tour has it, else the tour keeps ``live_key`` and the refusal names
    the row. Returns (SKU key to write or None, refusal or None)."""
    live_key = normal(live_key) or None
    key = normal(row.get("sku"))
    if not key or key == live_key:
        return live_key, None
    if live_key and await sku_alias.is_alias_of(conn, key, group_key):
        return live_key, None             # AA-1482: the sheet still has the tour's old SKU
    await conn.fetchval(LOCK_SQL, key)    # a save of the same SKU on another tour waits for this transaction
    refused = await upload_refusal(conn, row, {}, group_key=group_key, kept=live_key)
    if refused:
        return live_key, refused
    return key, None


async def audit_version_change(conn, *, actor: str, tour_id: str, sku: Optional[str], previous: Optional[str],
                               source: str, country: Optional[str], name: Optional[str]) -> None:
    """The ``tour.sku_changed`` row of a SKU that a sheet re-upload or a version switch changed (no reason asked:
    the person chose the sheet or the version, not the SKU)."""
    await sku_alias.keep_old(conn, tour_id, old=normal(previous), new=normal(sku), actor=actor)
    await _audit(conn, actor=actor, tour_id=tour_id, sku=sku, previous=previous, reason=None, source=source,
                 country=country, name=name)
