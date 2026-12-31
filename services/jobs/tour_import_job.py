"""AA-1488 — job kind ``tour_import``: the preview or the save of one import, on the worker (a country tab
does not fit in the 29 seconds of the API gateway). Queued by POST /admin/tour-imports, read by GET
/admin/tour-imports/{job_id} (services/ingestion/import_jobs.py).

Payload: {"s3_key", "tabs": [name] | null, "matches": [{"sku", "tour_id"}], "dry_run": bool (default TRUE: a preview,
nothing written), "imported_by": the audit actor, "request_key"}.
Result: {"answer": what POST /admin/ingest-s3 answers, "counts": numbers only}.

Safe to run again, so a deploy may release it: a preview writes nothing; a save is one transaction whose batch id is the
job id and which leaves its result on the job row, so a second attempt answers that result and writes no tour. A refusal
(an unknown tab, too many tours, a file that is no workbook) ends the job at once with its sentence. An error text never
holds a row of the file."""
from __future__ import annotations

import asyncio
import os
from zipfile import BadZipFile

import asyncpg
import boto3
import structlog
from botocore.exceptions import ClientError
from fastapi.encoders import jsonable_encoder

from services.ingestion import import_jobs, import_run, upload_limits
from services.ingestion.import_steps import Steps
from shared.aws_client.bronze import bronze_bucket
from shared.jobs.registry import JobContext, Refused, job_kind

logger = structlog.get_logger()

KIND = import_jobs.KIND
NOT_A_WORKBOOK = "This file cannot be read as an Excel workbook. Save it as .xlsx and choose it again."
FILE_GONE = "The uploaded file is no longer there. Choose the file again."
_COUNTS = ("tours_found", "tours_checked", "ready_count", "review_count", "blocked_count", "tours_written",
           "tours_staged", "rows_parsed", "rows_dropped", "rows_failed")


class ImportFailed(Exception):
    """An unexpected failure, with a text that is safe to keep (the runner tries again)."""


def _s3():
    return boto3.client("s3", region_name=os.environ.get("AWS_REGION", "us-west-1"))


def _result(answer: dict) -> dict:
    """The job result; the answer in the JSON the synchronous route sends (dates as ISO text)."""
    return {"answer": jsonable_encoder(answer), "status": answer.get("status"),
            "counts": {k: answer[k] for k in _COUNTS if answer.get(k) is not None}}


async def _preview(ctx: JobContext, steps: Steps) -> dict:
    s3, bucket, key = _s3(), bronze_bucket(), ctx.payload["s3_key"]
    await asyncio.to_thread(upload_limits.check_stored_size, s3, bucket, key)
    return _result(await import_run.preview_file(ctx.pool, s3, bucket, key, tabs=ctx.payload.get("tabs"),
                                                 matches=ctx.payload.get("matches"), steps=steps))


async def _save(ctx: JobContext, steps: Steps) -> dict:
    from services.ingestion.handler import process_file

    async def keep(conn, result: dict) -> None:
        await import_jobs.keep_answer(conn, ctx.job_id, _result(import_run.save_answer(result)))

    p = ctx.payload
    done = await import_jobs.kept_result(ctx.pool, ctx.job_id)
    if done is not None:
        logger.info("tour_import_already_saved")
        return done
    result = await process_file(bronze_bucket(), p["s3_key"], tabs=p.get("tabs"), matches=p.get("matches"),
                                imported_by=p.get("imported_by"), batch_id=ctx.job_id, steps=steps, on_saved=keep)
    # "imported before" by this very job: an attempt that lost its lease was still finishing
    return await import_jobs.kept_result(ctx.pool, ctx.job_id) or _result(import_run.save_answer(result))


# expected_seconds: 400 rows take under 10 s of comparing here and the model gates ask 8 rows at a time, so a full file
# is a few minutes on the worker (docs/implementation-notes/AA-1488-import-job.md).
@job_kind(KIND, concurrency=2, max_attempts=2, expected_seconds=300)
async def run(ctx: JobContext) -> dict:
    from services.ingestion.handler import failure_text

    steps = Steps(ctx.progress)
    try:
        result = await (_preview if ctx.payload.get("dry_run", True) is not False else _save)(ctx, steps)
    except (ValueError, upload_limits.FileTooLarge) as e:
        raise Refused(import_jobs.REFUSED, failure_text(e)) from None
    except BadZipFile:
        raise Refused(import_jobs.REFUSED, NOT_A_WORKBOOK) from None
    except ClientError as e:
        if e.response.get("Error", {}).get("Code") in ("404", "NoSuchKey"):
            raise Refused(import_jobs.REFUSED, FILE_GONE) from None
        raise
    except asyncpg.PostgresError as e:
        raise ImportFailed(f"{type(e).__name__}: {failure_text(e)}") from None
    await import_jobs.drop_old_previews(ctx.pool)
    logger.info("tour_import_done", dry_run=ctx.payload.get("dry_run", True), **result["counts"])
    return result
