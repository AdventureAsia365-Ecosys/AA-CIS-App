import boto3
import asyncio
import asyncpg
import json
import os
import uuid
import structlog
from urllib.parse import unquote_plus

from .excel_parser import ExcelParser
from . import import_report, match_list
from .import_key import import_key, imported_before, release_failed
from .import_run import read_workbook
from .import_steps import READING, SAVING, Steps
from .upload_limits import check_stored_size, check_tours_to_save
from shared.pg_connection import StableSavepointConnection
from shared.repository.raw_tour_repository import RawTourRepository
from shared.repository.raw_source_repository import RawSourceRepository
from shared.secrets import get_database_url

logger = structlog.get_logger()

_AWS_REGION = os.environ.get("AWS_REGION", "us-west-1")
_s3_client = None
_sfn_client = None


def _s3():
    global _s3_client
    if _s3_client is None:
        _s3_client = boto3.client("s3", region_name=_AWS_REGION)
    return _s3_client


def _sfn():
    global _sfn_client
    if _sfn_client is None:
        _sfn_client = boto3.client("stepfunctions", region_name=_AWS_REGION)
    return _sfn_client


def normalize_group_key(src_name: str, provider: str | None) -> tuple[str, str]:
    """Return (normalized_name, normalized_provider) for dedup comparison."""
    return (src_name.lower().strip(), (provider or "").lower().strip())


def _summarize_drops(insert_failures: list[dict]) -> list[dict]:
    """Group insert_batch failures by reason for pipeline_runs.ingest_details.drops.
    sample_ids capped at 5/group — enough to trace back to the source file without
    bloating the JSONB column for a large bad batch."""
    groups: dict[str, dict] = {}
    for f in insert_failures:
        g = groups.setdefault(f["reason"], {"reason": f["reason"], "count": 0, "sample_ids": []})
        g["count"] += 1
        if len(g["sample_ids"]) < 5:
            g["sample_ids"].append(f["identifier"])
    return list(groups.values())


async def _write_ingest_details(conn, batch_id: str, rows_parsed: int, rows_landed: int, drops: list[dict],
                                skipped: list[dict] | None = None, checks: list[dict] | None = None,
                                rows: list[dict] | None = None, tabs: list[str] | None = None,
                                imported_by: str | None = None):
    """Ingest-level landed/dropped diagnostics — deliberately NOT written into
    tours_passed/tours_failed (those carry different, already-live semantics downstream:
    tours_passed is recomputed to published-count on export, tours_failed is incremented for
    S1 quality failures — see migration 091). AA-1488: ``skipped`` names every row that was not saved,
    with its reason. AA-1490: ``checks`` names the rows with a finding (the check and the cells, never the text).
    AA-1494: ``rows`` is the import's line per row (import_report.py), ``tabs`` the chosen tabs, ``imported_by`` the
    audit actor of the person."""
    details = {
        "rows_parsed":  rows_parsed,
        "rows_landed":  rows_landed,
        "rows_dropped": sum(d["count"] for d in drops),
        "drops":        drops,
        "skipped":      [{k: x.get(k) for k in ("src_name", "sku", "source_tab", "source_row_from", "reason")}
                         for x in skipped or []],
        "checks":       [{**{k: x.get(k) for k in ("src_name", "sku", "source_tab", "source_row_from", "outcome")},
                          "checks": {c["check"]: c["cells"] for c in x["checks"]}} for x in checks or []],
        "rows":         rows or [],
        "tabs":         tabs or [],
        "imported_by":  imported_by,
    }
    await conn.execute("""
        UPDATE shared.pipeline_runs
        SET ingest_details = $2::jsonb
        WHERE batch_id = $1::uuid
    """, batch_id, json.dumps(details, default=str))


def _warn_sku_refused(batch_id: str, refused: list[dict]) -> None:
    """AA-1427: log the rows whose SKU the Commit refused (written without it)."""
    if refused:
        logger.warning("aa1427_upload_sku_refused", batch_id=batch_id, rows=[x["row"] for x in refused])


async def _assess(records: list[dict], filename: str, steps: Steps) -> dict:
    """AA-690 — Jev ingest gates by row index, the same function the Upload preview uses. Asked only for rows with
    an itinerary that is long enough (AA-1490: a shorter row is skipped anyway). Only enforced, confident verdicts drop
    a row. AA-990: Jev's country guess is never written — a
    tour's country is what its source says (the column, else the file name), so a row with neither stays NULL
    (country_raw_unresolved / data coverage); the guess is a preview note."""
    from services.ingestion.jev_gates import assess_rows_standalone
    from services.ingestion.row_checks import itinerary_problem

    idx = [i for i, r in enumerate(records) if itinerary_problem(r) is None]
    return dict(zip(idx, await assess_rows_standalone([records[i] for i in idx], filename, steps=steps)))


_STAGE_SQL = """
    INSERT INTO silver_aa_internal.upload_staging
        (batch_id, tenant_id, parsed_payload, matched_tour_id, matched_source_group_id, decision)
    VALUES ($1::uuid, $2::uuid, $3::jsonb, $4::uuid, $5::uuid, 'pending')
    RETURNING id::text
"""


async def _parse_prices(conn, batch_id: str, tour_ids: list[str]) -> None:
    """AA-1492: the reference price of each new tour is parsed with the import, so a net price is marked for review
    before the tour can go live. In a savepoint: a failure never loses the import (the views Booking reads hide a net
    price by its wording, parsed or not)."""
    from services.acp_shared.audit_log import PlatformAuditAction, write_audit_log
    from services.reference_price import store as reference_price
    from services.tenant_account import currency as enabled_currency
    if not tour_ids:
        return
    actor = "system:tour_import"
    try:
        allowed = await enabled_currency.aenabled()
        async with conn.transaction():
            summary, changes = await reference_price.parse_missing(conn, actor=actor, dry_run=False, allowed=allowed,
                                                                   tour_ids=tour_ids)
            if changes:
                await write_audit_log(conn, tenant_id=None, actor=actor,
                                      action=PlatformAuditAction.REFERENCE_PRICE_PARSED,
                                      resource_type="tour_reference_price", resource_id=batch_id, details={
                                          "created": summary["created"], "updated": summary["updated"],
                                          "needs_review": summary["needs_review"],
                                          "source_keys": [c.source_key for c in changes]})
    except Exception as exc:  # noqa: BLE001 — never fails the import
        logger.warning("import_price_parse_failed", batch_id=batch_id, error=str(exc)[:200])


async def _save_rows(conn, tour_repo, tenant_uuid: str, batch_id: str, source_id: str, records: list[dict],
                     jev_by_row: dict, listed: dict | None = None, steps: Steps | None = None) -> dict:
    """Write every row of the file where the Upload preview said it goes (``RowPlacer``, one rule for both): a new
    tour, Duplicate Review (``upload_staging``), or skipped with its reason. Runs in the caller's transaction."""
    from services.ingestion.near_duplicate import Checker
    # AA-1427: a new tour never takes a SKU another active tour (or an earlier row) has; same rule as the preview
    from services.ingestion.upload_preview import FileSkus, RowPlacer, check_entries, insert_failed_entry
    from services.tour_lifecycle import insert_new_sources

    sheet_skus = [r.get("sku") for r in records]
    sku_refused: list[int] = []   # indexes of the rows saved without their SKU
    placer = RowPlacer(conn, tenant_uuid, Checker(conn, tenant_uuid), listed, steps)
    file_skus = FileSkus(conn)
    new_records: list[dict] = []
    held: list[tuple] = []        # (row, its Placement)
    skipped: list[dict] = []
    placements = await placer.place_all(records, jev_by_row)
    await placer.steps.at(SAVING)
    checks = check_entries(records, placements)      # before a refused SKU is taken off its row
    for i, (r, placed) in enumerate(zip(records, placements)):
        r["source_id"], r["batch_id"] = source_id, batch_id
        if placed.kind == "blocked":
            skipped.append(placed.entry)
        elif placed.kind == "review":
            held.append((r, placed))
        else:
            before = len(file_skus.refused)
            await file_skus.admit(r)
            if len(file_skus.refused) > before:
                sku_refused.append(i)
            r.update(source_group_id=str(uuid.uuid4()), source_version=1, source_status="active")
            new_records.append(r)

    # AA-986 L2: new keys only (version 1, live): a plain insert with no lifecycle event (ADR 0015 decision 2).
    ids, failures = await insert_new_sources(tour_repo, new_records)
    await _parse_prices(conn, batch_id, [str(i) for i in ids])
    staged_ids = []
    for r, placed in held:        # after the insert: a row may match a new tour of this very file (``earlier``)
        tour_id, group_id = placed.tour_id, placed.group_id
        if placed.earlier is not None:
            tour_id = placed.earlier.get("tour_id")      # None when the database refused that row
            group_id = placed.earlier["source_group_id"] if tour_id else None
        payload = {**r, "twice_in_file": True} if placed.twice_in_file else r      # read by the staging list
        staged_ids.append(await conn.fetchval(_STAGE_SQL, batch_id, tenant_uuid, json.dumps(payload, default=str),
                                              tour_id, group_id))
    drops = _summarize_drops(failures + [{"identifier": x["src_name"], "reason": x["reason"]} for x in skipped])
    skipped += [insert_failed_entry(f.get("record") or {"src_name": f["identifier"]}, f["reason"]) for f in failures]
    return {"ids": ids, "staged_ids": staged_ids, "skipped": skipped, "failed": len(failures), "drops": drops,
            "sku_refused": file_skus.refused, "checks": checks,
            "lines": import_report.lines(records, sheet_skus, placements,
                                         [f["record"] for f in failures if f.get("record")], sku_refused)}


async def _mark_failed(conn, batch_id: str, error: str) -> None:
    try:
        await conn.execute("""
            UPDATE shared.pipeline_runs
            SET status = 'ingest_failed',
                completed_at = NOW(),
                error_message = $2
            WHERE batch_id = $1::uuid
        """, batch_id, error[:2000])
    except Exception as mark_err:
        logger.error("pipeline_runs_fail_mark_failed", batch_id=batch_id, error=str(mark_err))


def failure_text(error: BaseException) -> str:
    """The first line of an error. asyncpg adds the refused row to the text of a constraint error (``DETAIL``), and a
    row holds the supplier's net price: it never reaches a log line, the run row or a job."""
    return (str(error).splitlines() or [""])[0][:500] or type(error).__name__


async def process_file(s3_bucket: str, s3_key: str, seo_mode: str = "standard", tabs: list[str] | None = None,
                       matches: list[dict] | None = None, imported_by: str | None = None,
                       batch_id: str | None = None, steps: Steps | None = None, on_saved=None) -> dict:
    """Download Excel từ S3, parse, insert bronze.raw_sources → bronze.raw_tours.

    AA-1415: ``tabs`` names the tabs to import (the Upload preview's choice); None = the tour tabs (template and
    block) the parser finds. Price, supplier, duplicate and reference tabs never become tours.

    AA-1491: ``matches`` is the match list (match_list.py), pairs of a new SKU and an old tour id; a wrong line is
    refused before anything is written.

    AA-1494: ``imported_by`` is the audit actor of the person (None: the S3 trigger); the import keeps one line per row.

    AA-1488: nothing is lost silently. The same file is "imported before" only with the same tabs (import_key.py); a row
    that looks like an existing tour waits in Duplicate Review; every skipped row is in ``skipped`` with its reason; the
    source, the tours and the held rows are written in one transaction, so a failed import leaves nothing behind and
    can be tried again.

    AA-1488 (the job ``tour_import``): ``batch_id`` is the job's id, so a second attempt uses the same run row;
    ``on_saved(conn, result)`` runs in the transaction of the import, last, so the result is kept exactly when the tours
    are; ``steps`` is told the phase and the rows done."""
    steps = steps or Steps()
    await steps.at(READING)

    # AA-1307: every caller meets the size limit, before the download; the size is stored with the source below.
    file_size_kb = round(check_stored_size(_s3(), s3_bucket, s3_key) / 1024, 1)

    filename = s3_key.split("/")[-1]
    parser, records, file_hash = await asyncio.to_thread(read_workbook, _s3(), s3_bucket, s3_key, tabs, ExcelParser)
    logger.info("file_downloaded", s3_key=s3_key, file_hash=file_hash[:12], seo_mode=seo_mode)
    logger.info("excel_parsed", total_rows=len(records))

    # TD-2: Dedup check — skip if the same file was already imported with the same tabs (AA-1488)
    key = import_key(file_hash, parser.tabs)
    chosen = [t.name for t in parser.tabs if t.selected]

    def _duplicate(existing) -> dict:
        logger.info("dedup_skip", file_hash=file_hash[:12], existing_id=str(existing["id"]),
                    existing_filename=existing["filename"])
        return {"status": "skipped_duplicate", "file_hash": file_hash[:12], "existing_source_id": str(existing["id"])}

    tenant_uuid = "00000000-0000-0000-0000-000000000001"
    conn_check = await asyncpg.connect(get_database_url())
    try:
        existing = await imported_before(conn_check, key)
        listed = {} if existing else await match_list.load(conn_check, tenant_uuid, matches)
    finally:
        await conn_check.close()
    if existing:
        return _duplicate(existing)
    check_tours_to_save(len(records))   # AA-1307: before the first write, so a refused file leaves nothing behind
    jev_by_row = await _assess(records, filename, steps)    # before the transaction: it waits on a model

    conn = await asyncpg.connect(get_database_url(), connection_class=StableSavepointConnection)
    tenant_slug = "aa_internal"  # Phase 1: single tenant

    source_repo = RawSourceRepository(conn, tenant_slug)
    tour_repo   = RawTourRepository(conn, tenant_uuid)
    batch_id = batch_id or str(uuid.uuid4())

    try:
        # pipeline_runs first (raw_sources.batch_id FK → pipeline_runs), outside the transaction: a failed import keeps
        # its run row with the reason (AA-343).
        await conn.execute("""
            INSERT INTO shared.pipeline_runs
                (batch_id, tenant_id, s3_source_path, status, tours_total)
            VALUES ($1::uuid, $2::uuid, $3, $4, $5)
            ON CONFLICT (batch_id) DO UPDATE SET status = EXCLUDED.status, completed_at = NULL, error_message = NULL
        """, batch_id, tenant_uuid, s3_key, "ingesting", len(records))

        async with conn.transaction():
            await release_failed(conn, key)
            source_id = await source_repo.insert({
                "tenant_id":    tenant_uuid,
                "batch_id":     batch_id,
                "filename":     filename,
                "s3_path":      s3_key,
                "row_count":    len(records),
                "file_hash":    key if records else None,     # nothing was imported: the file may be tried again
                "file_size_kb": file_size_kb,
            })
            logger.info("source_created", source_id=source_id)

            if not records:
                await source_repo.update_status(source_id, "skipped", row_count=0)
                await _write_ingest_details(conn, batch_id, rows_parsed=0, rows_landed=0, drops=[], tabs=chosen,
                                            imported_by=imported_by)
                result = {"status": "skipped", "rows": 0, "source_id": str(source_id)}
                if on_saved is not None:
                    await on_saved(conn, result)
                return result

            saved = await _save_rows(conn, tour_repo, tenant_uuid, batch_id, source_id, records, jev_by_row, listed,
                                     steps)
            ids, staged_ids, skipped = saved["ids"], saved["staged_ids"], saved["skipped"]
            await source_repo.update_status(source_id, "done", row_count=len(ids) + len(staged_ids))
            await _write_ingest_details(conn, batch_id, rows_parsed=len(records), rows_landed=len(ids),
                                        drops=saved["drops"], skipped=skipped, checks=saved["checks"],
                                        rows=saved["lines"], tabs=chosen, imported_by=imported_by)
            result = {
                "status":        "done",
                "rows":          len(ids),
                "rows_parsed":   len(records),
                "tours_written": len(ids),
                "tours_staged":  len(staged_ids),
                "staged_ids":    staged_ids,
                "source_id":     batch_id,
                "rows_dropped":  len(skipped),
                "rows_failed":   saved["failed"],
                "skipped":       skipped,
                "checks":        saved["checks"],
                "sku_refused":   saved["sku_refused"],
            }
            if on_saved is not None:
                await on_saved(conn, result)
        if skipped:
            logger.warning("ingest_rows_dropped", batch_id=batch_id, source_file=s3_key, rows_dropped=len(skipped),
                           drops=saved["drops"])
        logger.info("inserted", count=len(ids), staged=len(staged_ids), source_id=source_id)
        _warn_sku_refused(batch_id, saved["sku_refused"])

        return result

    except Exception as e:
        logger.error("processing_failed", error=failure_text(e))
        await _mark_failed(conn, batch_id, failure_text(e))
        if isinstance(e, asyncpg.UniqueViolationError) and (first := await imported_before(conn, key)):
            return _duplicate(first)     # two saves of the same file at once: the other one was first
        raise

    finally:
        await conn.close()


def _extract_supplier(s3_key: str) -> str | None:
    """Extract supplier name từ path: raw-inbox/SupplierName/file.xlsx."""
    parts = s3_key.split("/")
    return parts[1] if len(parts) >= 3 else None


# UNUSED as of AA-311 (20/07/2026) — retired call in process_file(), see AA-182 for SM bypass context.
# Kept for reference, do not re-wire without re-reading AA-182 decision.
def _start_pipeline(
    sfn_arn: str,
    batch_id: str,
    tour_ids: list[str],
    tenant_id: str,
    s3_key: str,
    seo_mode: str = "standard",
) -> None:
    """
    Start Step Functions execution with per-tour input.

    Step Functions Map state expects $.tours = list of tour objects.
    Each tour object: {tour_id, batch_id, tenant_id, retry_count}
    """
    tours_input = [
        {
            "tour_id":             tid,
            "batch_id":            batch_id,
            "tenant_id":           tenant_id,
            "retry_count":         0,
            "seo_mode":            seo_mode,
        }
        for tid in tour_ids
    ]

    execution_name = f"batch-{batch_id[:8]}-{uuid.uuid4().hex[:8]}"

    payload = {
        "batch_id":  batch_id,
        "s3_key":    s3_key,
        "tenant_id": tenant_id,
        "seo_mode":  seo_mode,
        "tours":     tours_input,
    }

    response = _sfn().start_execution(
        stateMachineArn=sfn_arn,
        name=execution_name,
        input=json.dumps(payload),
    )

    logger.info(
        "sfn_started",
        execution_arn=response["executionArn"],
        batch_id=batch_id,
        tour_count=len(tour_ids),
    )


def lambda_handler(event: dict, context) -> dict:
    """AWS Lambda entry point — triggered by S3 PutObject on Bronze bucket raw-inbox/."""
    records = event.get("Records", [])
    results = []

    for record in records:
        s3_bucket = record["s3"]["bucket"]["name"]
        s3_key    = unquote_plus(record["s3"]["object"]["key"])

        if not s3_key.startswith("raw-inbox/"):
            logger.info("skipped_non_inbox", s3_key=s3_key)
            continue

        if not s3_key.endswith((".xlsx", ".xls")):
            logger.info("skipped_non_excel", s3_key=s3_key)
            continue

        logger.info("processing", s3_bucket=s3_bucket, s3_key=s3_key)

        try:
            # Read seo_mode from S3 object metadata (set by upload-url endpoint)
            seo_mode = "standard"
            try:
                meta = _s3().head_object(Bucket=s3_bucket, Key=s3_key)
                seo_mode = meta.get("Metadata", {}).get("seo-mode", "standard")
            except Exception:
                pass
            result = asyncio.run(process_file(s3_bucket, s3_key, seo_mode=seo_mode))
            results.append({"s3_key": s3_key, **result})
        except Exception as e:
            logger.error("lambda_record_failed", s3_key=s3_key, error=str(e))
            results.append({"s3_key": s3_key, "status": "failed", "error": str(e)})

    return {"processed": len(results), "results": results}
