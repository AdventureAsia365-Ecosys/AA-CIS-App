"""Reads of catalog.http.v1 over the catalog contract views (AA-976).

Every read goes to the views of schema ``catalog`` (CIS 225 / 228 / 274, contract catalog.tour.v1.3), never to the
pipeline tables, so CIS serves the CRM exactly what Booking and TripPlanner read: the same keys and the same liveness
rule (``catalog._live_tour``, root ADR 0015 decision 1). ``catalog.v_tour`` holds served tours only; the served state
of a key that left it is in ``catalog.v_tour_retired`` (``retired`` -> 410, ``paused`` -> 404, no row -> 404).

The views are read as ``aa_app_user`` on the CIS tenant pool (``app.state.tenant_pool``): that role already holds
``USAGE`` on ``catalog`` and ``SELECT`` on every view (CIS 225, 228, 274), while the CIS runtime ``cis_app`` has
neither (ADR 0015 decision 3), so no new grant is needed. The contract views do not depend on ``app.tenant_id``
(they run with ``catalog_owner``'s rights); each read still runs in a READ ONLY transaction with the GUC set to ''
so a pooled connection never carries a tenant into it. See :func:`catalog_connection`.

The tour itself is read by ``source_id`` (the contract key). The detail views are then read by the ``tour_id`` of
those rows, ``tour_id = ANY($1::uuid[])``, never by ``source_id`` (lesson S238): ``catalog._tour_day_text`` (under
``v_tour_day``) is a ``DISTINCT ON (tour_id, day)`` and ``v_tour_place`` ends in window functions partitioned by
``tour_id``, so Postgres can push a ``tour_id`` filter down to the ``raw_tours`` scan but keeps a ``source_id``
filter above them, which parses the itinerary and resolves the places of EVERY live tour on each call (EXPLAIN on
the CIS 274 state, AA-976; ``tests/integration/test_aa976_catalog_http_reader.py`` guards the plan shape). All
statements of one request share one REPEATABLE READ snapshot, so the ``tour_id`` read from ``v_tour`` is the one
the detail views see even if a Master swap commits in between.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import hashlib
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime
from typing import Any, AsyncIterator, Optional

import asyncpg

from services.catalog_http.geo import spellings
from services.catalog_http.mapping import SOURCE_SYSTEM, tour_body
from services.photos.urls import HOST_CDN, HOST_CIS

# At most this many catalog reads hold a tenant-pool connection at once per api task: the pool has 2 connections
# per task (aa544_tenant_pool.TENANT_POOL_MAX_SIZE, role CONNECTION LIMIT 15), shared with every tenant route, so a
# CRM sync can never take both.
MAX_CONCURRENT_READS = 1
ACQUIRE_TIMEOUT_S = 5.0

DEFAULT_PAGE = 20
MAX_PAGE = 50

_TOUR_COLS = ("source_id, tour_id, title, summary, country, duration_days, activities, inclusions, exclusions, "
              "published_at, updated_at, text_updated_at")
# AA-1040: text_updated_at (CIS 359, the last Master publish of the text; photos excluded) feeds the AI mark's
# generated_at. Until 359 is applied the column is absent: the reads select NULL in its place and the mark falls back
# to updated_at (an upper bound). TEXT_UPDATED_AT_SQL probes the view once per process until it answers true.
_TOUR_COLS_PRE_359 = _TOUR_COLS.replace("text_updated_at", "NULL::timestamptz AS text_updated_at")
TEXT_UPDATED_AT_SQL = """
    SELECT EXISTS (SELECT 1 FROM pg_attribute
                    WHERE attrelid = to_regclass('catalog.v_tour') AND attname = 'text_updated_at'
                      AND attnum > 0 AND NOT attisdropped) AS ok
"""

_LIST_TOURS = """
    SELECT {cols}
      FROM catalog.v_tour
     WHERE source_system = 'cis'
       AND ($1::text IS NULL OR source_id > $1::text)
       AND ($2::timestamptz IS NULL OR updated_at >= $2::timestamptz)
       AND ($3::text[] IS NULL OR lower(country) = ANY($3::text[]))
     ORDER BY source_id
     LIMIT $4
"""
_GET_TOUR = "SELECT {cols} FROM catalog.v_tour WHERE source_system = 'cis' AND source_id = $1::text"
LIST_TOURS_SQL = _LIST_TOURS.format(cols=_TOUR_COLS)
GET_TOUR_SQL = _GET_TOUR.format(cols=_TOUR_COLS)
LIST_TOURS_SQL_PRE_359 = _LIST_TOURS.format(cols=_TOUR_COLS_PRE_359)
GET_TOUR_SQL_PRE_359 = _GET_TOUR.format(cols=_TOUR_COLS_PRE_359)
RETIRED_SQL = """
    SELECT state, reason, changed_at
      FROM catalog.v_tour_retired
     WHERE source_system = 'cis' AND source_id = $1::text
"""
_DETAIL_SQL = {
    "days": "SELECT source_id, day_number, title, body FROM catalog.v_tour_day WHERE {cond}",
    "places": ("SELECT source_id, day_number, position, place_name, place_display_name, destination_id, "
               "destination_name, country, lat, lng, precision FROM catalog.v_tour_place WHERE {cond}"),
    "photos": "SELECT source_id, photo_id, path, place_label, position FROM catalog.v_tour_photo WHERE {cond}",
    "components": ("SELECT DISTINCT source_id, activity, intensity_level FROM catalog.v_tour_component "
                   "WHERE {cond}"),
    # contract 1.4 (AA-1152): the overnight destination of each day, the value TripPlanner's day cards read
    "routes": ("SELECT source_id, day_index, overnight_destination_id FROM catalog.v_tour_day_route "
               "WHERE overnight_destination_id IS NOT NULL AND {cond}"),
}
# AA-1480: with the photo host cdn the view's own URL is served (shared.photo_public_url, the rule of
# services/photos/urls.py): aa_app_user may not read the photo rows the Python builder needs.
PHOTOS_CDN_SQL = _DETAIL_SQL["photos"].replace("path,", "path, url_large,")
# tour_id, not source_id: see the module docstring (pushdown through DISTINCT ON / window functions).
DETAIL_COND = "source_system = 'cis' AND tour_id = ANY($1::uuid[])"
DESTINATION_SQL = """
    SELECT destination_id, name, country, lat, lng, geo_status
      FROM catalog.v_destination
     WHERE destination_id = $1::uuid
"""
# AA-997: catalog.v_destination still lists a merged destination (its row stays, duplicate_of set), and the merge map
# catalog.v_destination_redirect (CIS 257) is granted to tripplanner / booking only, not to aa_app_user. The merge
# state is read from the CIS table on the main pool (cis_app: SELECT on shared.destinations), the same predicate as
# that view (``duplicate_of IS NOT NULL``).
MERGED_INTO_SQL = """
    SELECT duplicate_of::text
      FROM shared.destinations
     WHERE id = $1::uuid AND duplicate_of IS NOT NULL
"""

_POOL_ERRORS = (asyncpg.PostgresConnectionError, asyncpg.TooManyConnectionsError, asyncpg.InterfaceError,
                OSError, asyncio.TimeoutError)

_gate: Optional[asyncio.Semaphore] = None
_has_text_updated_at = False   # True once TEXT_UPDATED_AT_SQL saw the column (it never goes away again)


class CatalogUnavailable(Exception):  # noqa: N818 - reads as an outcome
    """No catalog connection right now (tenant pool missing, at its limit, or the database unreachable): 503."""


class InvalidRequest(ValueError):
    """A query parameter or cursor the contract does not accept: 400 ``invalid``."""


def _semaphore() -> asyncio.Semaphore:
    global _gate
    if _gate is None:
        _gate = asyncio.Semaphore(MAX_CONCURRENT_READS)
    return _gate


def reset_gate() -> None:
    """Drop the per-process gate and the column probe (tests run each case on a new event loop)."""
    global _gate, _has_text_updated_at
    _gate = None
    _has_text_updated_at = False


async def has_text_updated_at(conn: Any) -> bool:
    """Whether ``catalog.v_tour`` has ``text_updated_at`` (CIS 359). A true answer is kept for the process; a false
    one is asked again on the next read, so the reads switch over by themselves once 359 is applied."""
    global _has_text_updated_at
    if not _has_text_updated_at:
        _has_text_updated_at = bool(await conn.fetchval(TEXT_UPDATED_AT_SQL))
    return _has_text_updated_at


async def _tour_sql(conn: Any) -> tuple[str, str]:
    """(list SQL, get SQL): the reads naming ``text_updated_at`` once CIS 359 is applied, else the pre-359 ones."""
    if await has_text_updated_at(conn):
        return LIST_TOURS_SQL, GET_TOUR_SQL
    return LIST_TOURS_SQL_PRE_359, GET_TOUR_SQL_PRE_359


@asynccontextmanager
async def catalog_connection(pool: Any) -> AsyncIterator[Any]:
    """One READ ONLY, REPEATABLE READ transaction on a tenant-pool connection with ``app.tenant_id`` = ''.

    Raises :class:`CatalogUnavailable` when there is no pool, the gate or the pool does not hand out a connection
    within :data:`ACQUIRE_TIMEOUT_S`, the connection drops, or a statement hits the pool's statement_timeout."""
    if pool is None:
        raise CatalogUnavailable("tenant pool not configured")
    gate = _semaphore()
    try:
        await asyncio.wait_for(gate.acquire(), timeout=ACQUIRE_TIMEOUT_S)
    except asyncio.TimeoutError as exc:
        raise CatalogUnavailable("catalog reads busy") from exc
    try:
        try:
            conn = await pool.acquire(timeout=ACQUIRE_TIMEOUT_S)
        except _POOL_ERRORS as exc:
            raise CatalogUnavailable(type(exc).__name__) from exc
        try:
            async with conn.transaction(isolation="repeatable_read", readonly=True):
                await conn.execute("SELECT set_config('app.tenant_id', '', true)")
                yield conn
        except (*_POOL_ERRORS, asyncpg.QueryCanceledError) as exc:
            # a dropped connection or the pool's 15 s statement_timeout: temporary, the caller retries
            raise CatalogUnavailable(type(exc).__name__) from exc
        finally:
            await pool.release(conn)
    finally:
        gate.release()


# ── cursor ────────────────────────────────────────────────────────────────────

def _fingerprint(updated_since: Optional[datetime], country: Optional[str]) -> str:
    text = f"{updated_since.isoformat() if updated_since else ''}|{country or ''}"
    return hashlib.sha256(text.encode()).hexdigest()[:8]


def encode_cursor(after: str, updated_since: Optional[datetime], country: Optional[str]) -> str:
    """Opaque keyset cursor: the last source_id of the page, bound to the filters it was made for (<= 184 chars
    for a 128-character source_id, contract maxLength 200)."""
    token = base64.urlsafe_b64encode(after.encode()).decode().rstrip("=")
    return f"v1.{token}.{_fingerprint(updated_since, country)}"


def decode_cursor(cursor: str, updated_since: Optional[datetime], country: Optional[str]) -> str:
    parts = cursor.split(".")
    if len(parts) != 3 or parts[0] != "v1":
        raise InvalidRequest("cursor is not one this API issued")
    if parts[2] != _fingerprint(updated_since, country):
        raise InvalidRequest("cursor was issued for other filters; start again without it")
    try:
        after = base64.urlsafe_b64decode(parts[1] + "=" * (-len(parts[1]) % 4)).decode()
    except (binascii.Error, UnicodeDecodeError) as exc:
        raise InvalidRequest("cursor is not one this API issued") from exc
    if not after or len(after) > 128:
        raise InvalidRequest("cursor is not one this API issued")
    return after


def country_names(code: str) -> list[str]:
    """Lower-case raw_tours.country spellings of one ISO code ('CN' -> ['china', 'tibet'])."""
    return spellings(code)


# ── reads ─────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class TourPage:
    items: list[tuple[dict, Any]]          # (Tour body, v_tour.updated_at)
    next_after: Optional[str]


def _group(rows: list[Any]) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for row in rows:
        record = dict(row)
        out.setdefault(str(record["source_id"]), []).append(record)
    return out


async def _details(conn: Any, tour_rows: list[Any], photo_host: str) -> dict[str, dict[str, list[dict]]]:
    """The day, place, photo, component and day-route rows of some served ``v_tour`` rows, keyed by source_id."""
    details: dict[str, dict[str, list[dict]]] = {str(r["source_id"]): {} for r in tour_rows}
    tour_ids = [str(r["tour_id"]) for r in tour_rows]
    for name, sql in _DETAIL_SQL.items():
        if name == "photos" and photo_host == HOST_CDN:
            sql = PHOTOS_CDN_SQL
        rows = await conn.fetch(sql.format(cond=DETAIL_COND), tour_ids)
        for sid, group in _group(rows).items():
            if sid in details:
                details[sid][name] = group
    return details


def _assemble(tour_row: Any, detail: dict[str, list[dict]], photo_base: str, photo_host: str) -> Optional[dict]:
    return tour_body(dict(tour_row), days=detail.get("days", ()), places=detail.get("places", ()),
                     photos=detail.get("photos", ()), components=detail.get("components", ()),
                     routes=detail.get("routes", ()), photo_base=photo_base, photo_host=photo_host)


async def list_tours(conn: Any, *, after: Optional[str], updated_since: Optional[datetime],
                     country: Optional[str], limit: int, photo_base: str, photo_host: str = HOST_CIS) -> TourPage:
    names = country_names(country) if country else None
    if names is not None and not names:
        return TourPage(items=[], next_after=None)
    list_sql, _ = await _tour_sql(conn)
    rows = await conn.fetch(list_sql, after, updated_since, names, limit + 1)
    more = len(rows) > limit
    rows = rows[:limit]
    details = await _details(conn, rows, photo_host) if rows else {}
    items = []
    for row in rows:
        body = _assemble(row, details.get(str(row["source_id"]), {}), photo_base, photo_host)
        if body is not None:
            items.append((body, row["updated_at"]))
    return TourPage(items=items, next_after=str(rows[-1]["source_id"]) if more and rows else None)


@dataclass(frozen=True)
class TourLookup:
    body: Optional[dict]          # the Tour when served
    state: Optional[str]          # v_tour_retired.state when not served (retired | paused | restored)
    reason: Optional[str]
    changed_at: Any = None


async def get_tour(conn: Any, source_id: str, *, photo_base: str, photo_host: str = HOST_CIS) -> TourLookup:
    _, get_sql = await _tour_sql(conn)
    row = await conn.fetchrow(get_sql, source_id)
    if row is not None:
        detail = (await _details(conn, [row], photo_host)).get(str(row["source_id"]), {})
        body = _assemble(row, detail, photo_base, photo_host)
        if body is not None:
            return TourLookup(body=body, state=None, reason=None)
    tomb = await conn.fetchrow(RETIRED_SQL, source_id)
    if tomb is None:
        return TourLookup(body=None, state=None, reason=None)
    return TourLookup(body=None, state=tomb["state"], reason=tomb["reason"], changed_at=tomb["changed_at"])


async def get_destination(conn: Any, destination_id: str) -> Optional[dict]:
    row = await conn.fetchrow(DESTINATION_SQL, destination_id)
    return dict(row) if row is not None else None


async def merged_into(pool: Any, destination_id: str) -> Optional[str]:
    """The keeper of a merged destination (AA-997), else None. Read on the CIS main pool (see
    :data:`MERGED_INTO_SQL`); None when no main pool is configured. :class:`CatalogUnavailable` on a pool or
    statement error: an unknown merge state is not served (fail closed, like the catalog reads)."""
    if pool is None:
        return None
    try:
        return await asyncio.wait_for(pool.fetchval(MERGED_INTO_SQL, destination_id), timeout=ACQUIRE_TIMEOUT_S)
    except (*_POOL_ERRORS, asyncpg.PostgresError) as exc:
        raise CatalogUnavailable(f"merge state: {type(exc).__name__}") from exc


__all__ = [
    "CatalogUnavailable", "InvalidRequest", "TourLookup", "TourPage", "SOURCE_SYSTEM", "DEFAULT_PAGE", "MAX_PAGE",
    "catalog_connection", "country_names", "decode_cursor", "encode_cursor", "get_destination", "get_tour",
    "has_text_updated_at", "list_tours", "merged_into", "reset_gate",
]
