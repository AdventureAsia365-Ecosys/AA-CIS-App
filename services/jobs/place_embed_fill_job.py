"""AA-1263 — job kind ``place_embed_fill``: fill the missing ``geo.tour_place.embedding`` of live tours, one country
or all (``services/places/embed_fill.py``).

Payload: {"mode": "dry_run" | "fill", "country"?: "<country name>" (absent = every country), "cost_cap_usd": number
(fill only, 0 < cap <= the re-embed ceiling, for the whole job: what earlier attempts spent counts against it),
"max_rows"?, "batch_size"?, "requested_by"}. DRY RUN by default. Queued by an operator script (``enqueue_manual``);
the result is on /admin/jobs.

Paid calls: dry_run none; fill one embedding call per page (Cohere: up to 96 texts), ledger stage ``adhoc_aa1263``.
Resumable: a fill reads only rows still without a vector. concurrency 1, background (never takes the worker's last
free slots), like the other place kinds.
"""
from __future__ import annotations

from typing import Optional

from services.places import embed_fill
from shared.jobs.registry import JobContext, NonRetryable, enqueue, job_kind

KIND = "place_embed_fill"


def check_payload(p: dict) -> dict:
    """The normalised payload, or ValueError."""
    mode = p.get("mode") or "dry_run"
    if mode not in embed_fill.MODES:
        raise ValueError(f"mode must be one of {embed_fill.MODES}")
    out: dict = {"mode": mode, "requested_by": p.get("requested_by")}
    country = p.get("country")
    if country is not None:
        if not isinstance(country, str):
            raise ValueError("country must be a country name")
        canon, _ = embed_fill.resolve_country(country)
        if canon:
            out["country"] = canon
    if mode == "fill":
        out["cost_cap_usd"] = embed_fill.check_cap(p.get("cost_cap_usd"))
        for key, hi in (("batch_size", 96), ("max_rows", 1_000_000)):
            if p.get(key) is not None:
                v = p[key]
                if not isinstance(v, int) or isinstance(v, bool) or not 1 <= v <= hi:
                    raise ValueError(f"{key} must be an integer 1..{hi}")
                out[key] = v
    return out


@job_kind(KIND, concurrency=1, max_attempts=3, expected_seconds=900, background=True)
async def run(ctx: JobContext) -> Optional[dict]:
    try:
        p = check_payload(ctx.payload or {})
    except ValueError as e:
        raise NonRetryable(str(e))
    try:
        if p["mode"] == "dry_run":
            result = await embed_fill.dry_run(ctx.pool, p.get("country"))
        else:
            # the job's cost is its ledger rows (AA-1051): earlier attempts count against the cap, nothing via add_cost
            spent_before = await ctx.llm_spend()
            result = await embed_fill.fill(ctx.pool, p.get("country"), cost_cap_usd=p["cost_cap_usd"],
                                           max_rows=p.get("max_rows"), batch_size=p.get("batch_size"),
                                           progress=ctx.progress, already_spent=spent_before)
    except embed_fill.FillRefused as e:
        raise NonRetryable(str(e))
    await ctx.progress(step="done")
    return result


async def enqueue_manual(pool, payload: dict, *, actor: str) -> tuple[str, bool]:
    """One run (``check_payload`` first)."""
    p = check_payload({**payload, "requested_by": actor})
    return await enqueue(pool, KIND, p, created_by=actor)
