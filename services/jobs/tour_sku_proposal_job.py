"""AA-1482 (S322) — job kind ``tour_sku_proposal``: the DRY RUN of the new tour SKUs (services/content_workspace/
sku_proposal.py). $0, no model, no external call. It stores a proposal or a reason per live tour and never changes a
tour's SKU. Payload: {"requested_by"?: "admin:<id>"}. Queued by POST /admin/content-workspace/skus/proposal."""
from __future__ import annotations

import structlog

from services.content_workspace import sku_proposal
from shared.jobs.registry import JobContext, job_kind

logger = structlog.get_logger()


@job_kind(sku_proposal.KIND, concurrency=1, max_attempts=2, expected_seconds=60)
async def run(ctx: JobContext) -> dict:
    result = {"dry_run": True, **await sku_proposal.run(ctx.pool, ctx.job_id)}
    logger.info("tour_sku_proposal_done", job_id=ctx.job_id, **result)
    return result
