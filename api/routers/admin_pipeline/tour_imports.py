# api/routers/admin_pipeline/tour_imports.py — the preview and the save of an import as a job (Import tours).
"""AA-1488 routes (services/ingestion/import_jobs.py):

  POST /admin/tour-imports            start a preview (``dry_run``, the default) or a save; answers the job that already
                                      does it when there is one. The limits are checked here, so a refusal is immediate
  GET  /admin/tour-imports/{job_id}   its state, the phase and the rows done, and at the end the answer of
                                      POST /admin/ingest-s3 or the reason of the failure

Both need ``content.write``: the preview shows the supplier's net prices, as the synchronous route does.
"""
import asyncio
import os
from typing import Optional
from uuid import UUID

import boto3 as _boto3
from botocore.exceptions import ClientError
from fastapi import Header, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from api.routers.admin import verify_admin_secret
from api.routers.admin_pipeline._publish import request_actor
from api.routers.admin_pipeline._shared import MatchPair, router
from services.ingestion import import_jobs, upload_limits
from shared.aws_client.bronze import bronze_bucket


class StartImportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    s3_key: str = Field(pattern=r"^raw-inbox/")            # what POST /admin/upload-url gave
    dry_run: bool = True
    tabs: Optional[list[str]] = None                       # None = the tour tabs CIS finds
    matches: Optional[list[MatchPair]] = None


def _check_stored(s3_key: str) -> None:
    s3 = _boto3.client("s3", region_name=os.environ.get("AWS_REGION", "us-west-1"))
    try:
        upload_limits.check_stored_size(s3, bronze_bucket(), s3_key)
    except upload_limits.FileTooLarge as e:
        raise HTTPException(status_code=413, detail=str(e))
    except ClientError as e:
        if e.response.get("Error", {}).get("Code") in ("404", "NoSuchKey"):
            raise HTTPException(status_code=404, detail="The uploaded file is no longer there. Choose the file again.")
        raise


@router.post("/tour-imports", status_code=202)
async def start_tour_import(body: StartImportRequest, request: Request, x_admin_secret: str = Header(None)):
    verify_admin_secret(x_admin_secret)
    await asyncio.to_thread(_check_stored, body.s3_key)
    pool = request.app.state.pool
    await import_jobs.drop_old_previews(pool)
    return await import_jobs.start(pool, s3_key=body.s3_key, tabs=body.tabs, dry_run=body.dry_run,
                                   matches=[m.model_dump() for m in body.matches or []], actor=request_actor(request))


@router.get("/tour-imports/{job_id}")
async def read_tour_import(job_id: UUID, request: Request, x_admin_secret: str = Header(None)):
    verify_admin_secret(x_admin_secret)
    found = await import_jobs.read(request.app.state.pool, str(job_id))
    if found is None:
        raise HTTPException(status_code=404, detail="No such import")
    return found
