"""AA-1415 (S314) — the sheet reconcile for the admin page /admin/upload/reconcile: the content team's sheet tours next
to the tours in CIS, per country, with the reason of every row.

Sheet side: one JSON object of sheet tour records in the bronze bucket, ``content-sheets/latest.json``, built by
``scripts/aa1415/sheets_to_cis.py snapshot`` (schema aa1415.sheets.v1: titles, countries, day counts, which fields have
text, the removal flag, file name / tab / row). It carries no file id, no supplier and no source text, and this reader
keeps the known keys only, so a richer file uploaded by mistake still shows nothing more. No object yet = status
``no_sheet_data`` (a normal answer, not an error); an unreadable one = SheetDataUnavailable (route: 503).

CIS side: one SELECT of the AA tenant's raw tours at the time of the call (flags and lengths; the itinerary text is only
counted here and never returned). The matcher is services/ingestion/sheet_reconcile.py, run in a worker thread; its two
score limits are the settings cis.content.sheet_reconcile.min_score and cis.content.sheet_backfill.min_match_score.

Read only: nothing is written, no paid call. The answer is kept in this process for CACHE_TTL_S.
"""
from __future__ import annotations

import asyncio
import json
import os
import time
from datetime import datetime, timezone
from typing import Any, Optional

import structlog

from services.ingestion import policy
from services.ingestion import sheet_reconcile as sr

logger = structlog.get_logger()

SHEETS_KEY = "content-sheets/latest.json"
CACHE_TTL_S = 60  # technical-constant: in-process cache refresh of a read
MAX_OBJECT_BYTES = 20 * 1024 * 1024  # technical-constant: ~0.5 MB today; refuse anything absurd rather than load it
AA_TENANT = "00000000-0000-0000-0000-000000000001"

_TOUR_KEYS = ("key", "country", "countries", "title", "aliases", "days", "itinerary_day_count", "fields", "removal")
_SOURCE_KEYS = ("file", "tab", "row")

# One row per raw tour of the AA tenant, every version and state (the matcher leaves superseded versions out).
CIS_TOURS_SQL = """
    SELECT rt.tour_id::text AS tour_id, rt.country AS country, rt.country_iso2 AS country_iso2,
           rt.src_name AS title, rt.duration AS duration, rt.src_itineraries AS itinerary,
           (rt.src_highlights IS NOT NULL
            AND rt.src_highlights::text NOT IN ('null', '[]', '{}', '""')) AS has_highlights,
           (coalesce(btrim(rt.inclusions), '') <> '') AS has_inclusions,
           (coalesce(btrim(rt.exclusions), '') <> '') AS has_exclusions,
           (coalesce(btrim(rt.best_time_to_go), '') <> '') AS has_best_time,
           (coalesce(btrim(rt.price_raw), '') <> '') AS has_price,
           rt.source_status::text AS source_status, rt.lifecycle_stage::text AS lifecycle_stage,
           (rt.deleted_at IS NOT NULL) AS deleted, pt.master_status::text AS master_status,
           (pt.tour_id IS NOT NULL AND pt.deleted_at IS NULL) AS published
      FROM silver_aa_internal.raw_tours rt
      LEFT JOIN gold_aa_internal.published_tours pt ON pt.tour_id = rt.tour_id
     WHERE rt.tenant_id = $1::uuid
"""


class SheetDataUnavailable(Exception):
    """The sheet records could not be read, or are not aa1415.sheets.v1."""


def _s3_client():
    import boto3

    return boto3.client("s3", region_name=os.environ.get("AWS_REGION", "us-west-1"))


def _is_missing(err: Exception) -> bool:
    response = getattr(err, "response", None)
    code = response.get("Error", {}).get("Code") if isinstance(response, dict) else None
    return code in ("NoSuchKey", "404", "NotFound")


def _read_object() -> Optional[bytes]:
    """The stored sheet records; None when nothing has been published yet."""
    from shared.aws_client.bronze import bronze_bucket

    try:
        obj = _s3_client().get_object(Bucket=bronze_bucket(), Key=SHEETS_KEY)
        body = obj["Body"].read(MAX_OBJECT_BYTES + 1)
    except Exception as err:  # botocore ClientError, or a fake in tests
        if _is_missing(err):
            return None
        logger.warning("sheet_records_read_failed", error=type(err).__name__)
        raise SheetDataUnavailable("The sheet data could not be read from storage") from err
    if len(body) > MAX_OBJECT_BYTES:
        raise SheetDataUnavailable("The stored sheet data is larger than this page reads")
    return body


def known_keys_only(doc: dict) -> dict:
    """The document with the keys the report uses; a file id, a supplier or a text field never gets past this point."""
    tours = []
    for t in doc.get("tours") or []:
        kept = {k: t.get(k) for k in _TOUR_KEYS}
        kept["source"] = {k: (t.get("source") or {}).get(k) for k in _SOURCE_KEYS}
        tours.append(kept)
    return {"schema": doc.get("schema"), "read_at": doc.get("read_at"), "tours": tours}


def parse_sheets(body: bytes) -> dict:
    try:
        doc = json.loads(body)
        return sr.prepare_sheets(known_keys_only(doc) if isinstance(doc, dict) else doc)
    except (ValueError, AttributeError, TypeError) as err:   # not JSON, not the schema, a tour without a key
        logger.warning("sheet_records_invalid", error=type(err).__name__)
        raise SheetDataUnavailable("The stored sheet data is not in the expected format") from err


def cis_record(row: Any) -> dict:
    """A CIS_TOURS_SQL row as the matcher reads it: the day counts instead of the duration and itinerary text."""
    r = dict(row)
    itinerary, duration = r.pop("itinerary"), r.pop("duration")
    return {**r, "days": sr.days_from_duration(duration), "itinerary_day_count": sr.itinerary_day_count(itinerary),
            "has_itinerary": bool((itinerary or "").strip())}


def build(sheets: dict, cis_rows: list, min_score: float, high_score: float) -> dict:
    """The page's answer from the prepared sheet records and the CIS rows (CPU only: the route runs it in a thread)."""
    cis = sr.prepare_cis({"schema": sr.CIS_SCHEMA, "tours": [cis_record(r) for r in cis_rows]})
    rep = sr.report(sr.reconcile(sheets, cis, min_score, high_score))
    files = {t["source"]["file"] for t in sheets["tours"] if t["source"]["file"]}
    return {"status": "ready", "sheets": {"read_at": sheets.get("read_at"), "files": len(files)}, **rep}


_cache: dict[str, Any] = {"value": None, "at": 0.0}
_lock = asyncio.Lock()


def reset_cache() -> None:
    _cache.update(value=None, at=0.0)


async def _load(pool: Any) -> dict:
    as_of = datetime.now(timezone.utc).isoformat()
    body = await asyncio.to_thread(_read_object)
    if body is None:
        return {"status": "no_sheet_data", "as_of": as_of}
    sheets = await asyncio.to_thread(parse_sheets, body)
    async with pool.acquire() as conn:
        rows = await conn.fetch(CIS_TOURS_SQL, AA_TENANT)
    view = await asyncio.to_thread(build, sheets, rows, policy.reconcile_min_score(), policy.backfill_min_score())
    return {**view, "as_of": as_of}


async def load_view(pool: Any) -> dict:
    """The reconcile, at most CACHE_TTL_S old. Callers that arrive together share one computation."""
    async with _lock:
        if _cache["value"] is None or time.monotonic() - _cache["at"] > CACHE_TTL_S:
            _cache.update(value=await _load(pool), at=time.monotonic())
        return _cache["value"]
