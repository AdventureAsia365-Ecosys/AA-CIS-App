"""AA-606: orchestrate S1-rewrite attempt-1 over Bedrock Batch Inference.

Hybrid rerun for the ~763-tour S1 backlog:
  submit_s1_batch(tour_ids)  → materialize each tour's attempt-1 (system,user) prompt (the SAME
    builder generate_node uses) into a JSONL manifest, upload to S3, CreateModelInvocationJob.
  ingest_s1_batch(job)       → poll to completion, read output, and for each tour hand the raw
    writer text to admin_pipeline._execute_run_tour(batch_text=...), which runs the identical
    validate → judge → gate → persist → export/review-queue path. A tour whose batch write fails
    the gate falls into the existing on-demand retry loop (generate_node attempt-2/3) inside that
    same call — so nothing about post-gate behaviour changes, only WHERE attempt-1 was written.

Why the writer prompt is materialized here rather than reused from _execute_run_tour: Batch needs
every record BEFORE any model call, whereas _execute_run_tour builds one prompt per invocation. The
prompt builder (batch_prompt.materialize_s1_prompt) is pure and shared, so the manifest prompt is
byte-identical to what generate_node would have sent. SEO context is fetched the same way both here
(for the prompt) and in _execute_run_tour (for validate/persist); DataForSEO is Redis-cached per
country/seed so the two reads agree in practice.

NOTE: the writer here is Haiku only (the S1 writer tier). The judge (s1_judge route) never batches — it
runs on-demand inside _execute_run_tour. Do not route the judge through this module.
"""
from __future__ import annotations

import uuid
from typing import Optional

import asyncpg
import structlog

from shared.llm_client import bedrock_batch, call_log, pricing
from shared.llm_client.bedrock_batch import BatchUnavailable
from shared.llm_client.errors import classify
from shared.secrets import get_database_url  # AA-838 D9: default application_name
from services.content_generation.batch_prompt import materialize_s1_prompt

logger = structlog.get_logger()

_MASTER_TENANT_ID = "00000000-0000-0000-0000-000000000001"
_TENANT_SLUG_MAP = {"aa_internal": _MASTER_TENANT_ID}

# AA-642 S7 (ledger part) / AA-804: the llm_call_log rows of a batch, one per record. The writer stage and the Model
# Key the batch runs (submit_batch_job(model="haiku"): the legacy Haiku profile = catalog haiku-4-5), priced at the
# batch rate (pricing.quote, Usage.batch: pricing_mode '<basis>+batch').
BATCH_STAGE = "s1_generate"
BATCH_MODEL_KEY = "haiku-4-5"
BATCH_PROVIDER = "bedrock-satellite"


def _usage_tokens(usage: dict) -> tuple[int, int, int, int]:
    """(uncached input, output, cache read, cache write) of one batch record's Anthropic usage."""
    def n(key: str) -> int:
        v = (usage or {}).get(key)
        return v if isinstance(v, int) and not isinstance(v, bool) and v > 0 else 0
    return (n("input_tokens"), n("output_tokens"), n("cache_read_input_tokens"), n("cache_creation_input_tokens"))


def batch_ledger_rows(outputs: dict, tour_ids: list[str], *, account: str, batch_id: str) -> list[dict]:
    """AA-642 S7 / AA-804: one shared.llm_call_log row per record of the batch (call_log.record_calls rows), in
    tour_ids order: a record with usage is billed (cost at the batch rate, status ok / truncated, or billed_unusable
    when its text cannot be used); a record with an error and no usage, or a tour with no output line, is a 0 USD
    'error' row. Platform rows (tenant NULL); tour_id, units 1 / unit_kind 'record' and the batch id on every row."""
    rows: list[dict] = []
    for tid in tour_ids:
        rec = outputs.get(str(tid))
        signal = {"batch": True, "batch_id": str(batch_id)}
        common = dict(tour_id=str(tid), units=1, unit_kind="record")
        usage = getattr(rec, "usage", None) or {}
        in_tok, out_tok, cache_read, cache_write = _usage_tokens(usage)
        if rec is None or not (in_tok or out_tok or cache_read or cache_write):
            error = "missing_output" if rec is None else (rec.error or "empty output")
            cls = classify(error)
            rows.append(call_log.gateway_failure_row(
                stage=BATCH_STAGE, role="writer", model=BATCH_MODEL_KEY,
                status="refused" if cls in ("access_denied", "quota_exhausted", "throttled") else "error",
                error_class=cls if cls in ("access_denied", "quota_exhausted", "throttled") else "other",
                error=error, provider=BATCH_PROVIDER, connection_key=account, quality_signal_extra=signal, **common))
            continue
        quote = pricing.quote(BATCH_MODEL_KEY, pricing.Usage(input_tokens=in_tok, output_tokens=out_tok,
                                                             cache_read_tokens=cache_read,
                                                             cache_write_tokens=cache_write, batch=True))
        row = dict(stage=BATCH_STAGE, role="writer", model=BATCH_MODEL_KEY,
                   tokens_in=in_tok + cache_read + cache_write, tokens_out=out_tok, cost_usd=quote.cost_usd,
                   quality_signal=dict(signal), stop_reason=rec.stop_reason, account=account, fallback_used=False,
                   provider=BATCH_PROVIDER, cache_read_tokens=cache_read, cache_write_tokens=cache_write,
                   pricing_mode=quote.pricing_mode, connection_key=account, **common)
        if not rec.ok:
            # Billed, but no usable text (an error line with usage, an unexpected modelOutput shape): no ok-rate key.
            row["quality_signal"].update({"billed_unusable": True, "error": str(rec.error or "no text")[:300]})
            row["status"] = call_log.STATUS_BILLED_UNUSABLE
        rows.append(row)
    return rows


async def _load_prompt_state(conn, tour_id: str, tenant_uuid: str, *,
                             seo_mode: str = "standard",
                             rewrite_language: str = "en-US",
                             subtitle_focus: str = "standard") -> Optional[dict]:
    """Build the graph-state-shaped dict the prompt builder needs for one tour: tour data +
    resolved brand rule + SEO context (the AA-132 lessons append is retired, AA-923 WM-34). Returns None if the tour
    is missing/trashed.

    Deliberately mirrors _execute_run_tour's own context load (raw_tours row shape, brand resolve,
    SEO fetch) so the materialized prompt matches
    the synchronous writer prompt.
    Imported lazily from admin_pipeline to reuse _resolve_brand_rule without a circular import."""
    from api.routers.admin_pipeline import _resolve_brand_rule
    import json as _json

    row = await conn.fetchrow(
        "SELECT * FROM silver_aa_internal.raw_tours WHERE tour_id = $1::uuid", tour_id,
    )
    if not row:
        logger.warning("s1_batch_tour_missing", tour_id=tour_id)
        return None
    if row.get("source_status") and str(row["source_status"]) == "trashed":
        logger.info("s1_batch_tour_trashed_skip", tour_id=tour_id)
        return None
    if row.get("source_status") and str(row["source_status"]) == "superseded":
        logger.info("s1_batch_tour_superseded_skip", tour_id=tour_id)  # AA-702
        return None

    src_highlights = row["src_highlights"]
    if not isinstance(src_highlights, list):
        src_highlights = _json.loads(src_highlights) if src_highlights else []

    tour = {
        "name":        row["src_name"],
        "subtitle":    row["src_subtitle"],
        "summary":     row["src_summary"],
        "description": row["src_description"],
        "highlights":  src_highlights,
        "itineraries": row["src_itineraries"],
        "country":     row["country"],
        "duration":    row["duration"],
        "price":       row["price_raw"],
        "inclusions":  row["inclusions"],
        "exclusions":  row["exclusions"],
        "provider":    row.get("provider"),      # AA-1492: the do-not-use list only
    }

    brand_rules: dict = {}
    try:
        br_row = await _resolve_brand_rule(conn, tenant_uuid, None, None)
        if br_row:
            _voice = br_row["voice_examples"]
            brand_rules = {
                "system_prompt":   br_row["system_prompt"] or "",
                "style_guide":     br_row["style_guide"] or "",
                "forbidden_words": (
                    list(br_row["forbidden_words"]) if isinstance(br_row["forbidden_words"], list)
                    else _json.loads(br_row["forbidden_words"] or "[]")
                ),
                "core_idea":        br_row.get("core_idea") or "",
                "customer_segment": br_row.get("customer_segment") or "",
                "customer_mindset": br_row.get("customer_mindset") or "",
                "voice_examples":   (
                    list(_voice) if isinstance(_voice, list) else _json.loads(_voice or "[]")
                ),
                "good_examples":    br_row.get("good_examples") or "",
            }
    except Exception as _br_err:
        logger.warning("s1_batch_brand_fetch_failed", tour_id=tour_id, error=str(_br_err))

    seo_data: dict = {}
    _SEO_MODE_MAP = {"standard": "dataforseo", "aggressive": "dataforseo", "minimal": "disabled"}
    effective_seo_mode = _SEO_MODE_MAP.get(seo_mode, seo_mode)
    try:
        from services.seo_intelligence.handler import S1_REWRITE_BUDGET_KIND, process_seo
        from services.seo_intelligence.seed_builder import activity_terms, build_seed, idea_seeds, title_place_terms
        seed = build_seed(row.get("country"), row.get("activities"), row.get("src_name")) or row.get("src_name", "")
        if seed:
            seo_result = await process_seo(
                tour_id=tour_id, destination=seed, seed=seed,
                tenant_id=tenant_uuid, seo_mode=effective_seo_mode,
                # AA-702 — same multi-seed keyword ideas as the single-tour S1 path.
                extra_seeds=idea_seeds(row.get("country"), row.get("activities"), row.get("src_name"))[1:],
                place_terms=title_place_terms(row.get("src_name"), row.get("country")),
                activity_words=activity_terms(row.get("activities")),
                country=row.get("country") or "",
                # AA-642 (S0): the same per-tour DataForSEO cap as the S1 rewrite (dfs / job:s1_rewrite).
                budget_kind=S1_REWRITE_BUDGET_KIND,
            )
            seo_data = seo_result.get("data", {})
            if "keywords" in seo_data and "top_keywords" not in seo_data:
                seo_data["top_keywords"] = seo_data["keywords"].get("top_keywords", [])
            elif "top_keywords" in seo_data and "keywords" not in seo_data:
                seo_data["keywords"] = {"top_keywords": seo_data["top_keywords"]}
            seo_data.setdefault("top_keywords", [])
            seo_data.setdefault("people_also_ask", [])
    except Exception as _seo_err:
        logger.warning("s1_batch_seo_failed", tour_id=tour_id, error=str(_seo_err))

    return {
        "tour": tour,
        "seo": seo_data,
        "few_shots": [],
        "subtitle_focus": subtitle_focus,
        "rewrite_language": brand_rules.get("rewrite_language", rewrite_language),
        "brand_system_prompt": brand_rules.get("system_prompt", ""),
        "brand_style_guide": brand_rules.get("style_guide", ""),
        "brand_forbidden_words": brand_rules.get("forbidden_words", []),
        "brand_core_idea": brand_rules.get("core_idea", ""),
        "brand_customer_segment": brand_rules.get("customer_segment", ""),
        "brand_customer_mindset": brand_rules.get("customer_mindset", ""),
        "brand_voice_examples": brand_rules.get("voice_examples", []),
        "brand_good_examples": brand_rules.get("good_examples", ""),
    }


async def _refuse_pii_stage() -> None:
    """BatchUnavailable when BATCH_STAGE is ``pii`` (shared.llm_role_config.pii_class, CIS 373) or its class could
    not be read (role_config fails closed as pii)."""
    from shared.llm_client import data_scope, role_config
    cfg = await role_config.get_stage_config(BATCH_STAGE)
    pii = data_scope.normalize_pii_class(getattr(cfg, "pii_class", None))
    if pii == data_scope.PII_PERSONAL:
        logger.warning("s1_batch_refused_pii_stage", stage=BATCH_STAGE, reason=data_scope.pii_reason(pii))
        raise BatchUnavailable(f"stage {BATCH_STAGE} may not use Bedrock Batch ({data_scope.pii_reason(pii)}): "
                               "run the tours on demand (the stage route)")


# S271 W0 (root ADR 0020, AA-900 l16): the batch seeds attempt 1 with TODAY's (v1) writer prompt; the graph then keeps
# that draft on v1 (s1_writer_v2_live.applies is False on a batch seed), so with writer v2 live a batch run would write
# the catalogue with the writer v2 replaced, outside its fact sheet and eval. Refused while writer v2 is on.
WRITER_V2_REFUSAL = (
    "S1 Bedrock Batch is refused while the S1 writer v2 is live: the batch seeds attempt 1 with the v1 writer prompt "
    "and the graph keeps that draft on v1 (root ADR 0020 W0). Rewrite through the per-tour path instead.")


def writer_v2_refusal() -> Optional[str]:
    """The refusal reason when the S1 writer v2 is on (the live A1 writer), else None."""
    from services.content_generation import s1_writer_v2_live
    return WRITER_V2_REFUSAL if s1_writer_v2_live.enabled() else None


async def submit_s1_batch(
    tour_ids: list[str],
    *,
    tenant_id: str = _MASTER_TENANT_ID,
    account: str = "acc3",
    max_tokens: int = 8192,  # AA-639: same ceiling as graph.GENERATE_MAX_TOKENS (4096 truncated long tours)
    enforce_min: bool = True,
) -> dict:
    """Materialize attempt-1 prompts for tour_ids, upload the JSONL manifest, and submit a Bedrock
    Batch job. Returns {"job_arn","job_slug","output_uri","account","tour_ids","record_count"}.

    enforce_min: reject a batch below MIN_BATCH_RECORDS (Bedrock rejects small Claude jobs) — set
    False only for a live quota probe once the real minimum is confirmed.

    AA-1039 (review S268): refused (BatchUnavailable, before any prompt is read) when the writer stage is a
    personal-data stage, or its class cannot be read: Batch runs the legacy Haiku profile (a ``global.`` profile,
    outside the deployment plan), so the tours run on demand on the stage route, which keeps a pii stage on our AWS
    accounts in the US."""
    if (refused := writer_v2_refusal()) is not None:   # S271 W0: before any prompt is read
        raise BatchUnavailable(refused)
    await _refuse_pii_stage()
    tenant_uuid = _TENANT_SLUG_MAP.get(tenant_id, tenant_id)
    job_slug = uuid.uuid4().hex[:12]

    conn = await asyncpg.connect(get_database_url())
    records: list[tuple[str, dict]] = []
    included: list[str] = []
    try:
        for tid in tour_ids:
            state = await _load_prompt_state(conn, tid, tenant_uuid)
            if state is None:
                continue
            system, user, _pv = materialize_s1_prompt(state)
            records.append((tid, bedrock_batch.build_model_input(system, user, max_tokens=max_tokens)))
            included.append(tid)
    finally:
        await conn.close()

    if not records:
        raise BatchUnavailable("no eligible tours to batch (all missing/trashed)")
    if enforce_min and len(records) < bedrock_batch.MIN_BATCH_RECORDS:
        raise BatchUnavailable(
            f"batch has {len(records)} records, below Bedrock minimum "
            f"{bedrock_batch.MIN_BATCH_RECORDS} — add more tours or split differently"
        )

    jsonl = bedrock_batch.build_manifest_jsonl(records)
    input_uri = bedrock_batch.upload_manifest(jsonl, account=account, job_slug=job_slug)
    job = bedrock_batch.submit_batch_job(
        input_uri, account=account, model="haiku", job_slug=job_slug,
    )
    logger.info("s1_batch_submitted", job_arn=job.get("job_arn"), record_count=len(records),
                account=account)
    return {**job, "tour_ids": included, "record_count": len(records)}


async def ingest_s1_batch(
    *,
    job_arn: str,
    output_uri: str,
    account: str,
    tour_ids: list[str],
    batch_id: str,
    seo_mode: str = "standard",
    poll: bool = True,
    hold_for_approval: bool = False,
    started_by: str | None = None,
) -> dict:
    """Poll the batch job (optional), read its output, then run each tour through the existing
    persist path via _execute_run_tour(batch_text=...). Returns a per-tour summary.

    AA-1024 A2 (ADR 0009 decision 5): no model_tier (it was "haiku"): the on-demand retries and a tour the batch could
    not write run on the s1_generate stage route, like every other rewrite.

    Uses batch_id as TourRunRequest.batch_id so pipeline_runs accounting and generated_content
    metadata carry the same batch traceability the synchronous ingest already records.

    AA-1393: ``hold_for_approval`` (the submit route derives it from the caller's role) sends every approved version to
    the Review Queue instead of the S1 auto publish. AA-1410: ``started_by`` (the submit route's verified person) goes
    on each tour's run, for the auto-publish switch's audit row."""
    from api.routers.admin_pipeline import TourRunRequest, _execute_run_tour

    if poll:
        status = bedrock_batch.poll_batch_job(job_arn, account=account)
        if status not in ("Completed", "PartiallyCompleted"):
            raise BatchUnavailable(f"batch job terminal status={status}, nothing to ingest")

    outputs = bedrock_batch.read_batch_output(output_uri, account=account)

    # AA-642 S7 (ledger part): the batch's own llm_call_log rows, one per record, before any tour is processed (the
    # on-demand retries inside _execute_run_tour write their own rows as usual). One transaction; never raises.
    ledger_rows = batch_ledger_rows(outputs, tour_ids, account=account, batch_id=batch_id)
    await call_log.record_calls(ledger_rows)

    summary = {"ingested": 0, "gate_fail_retry": 0, "batch_write_failed": 0, "missing_output": 0,
               "ledger_rows": len(ledger_rows), "per_tour": []}
    for tid in tour_ids:
        rec = outputs.get(str(tid))
        if rec is None:
            summary["missing_output"] += 1
            summary["per_tour"].append({"tour_id": tid, "outcome": "missing_output"})
            continue
        if not rec.ok:
            # No usable text from the batch write — let the tour rewrite entirely on-demand so it
            # still gets a version (the writer retry loop starts from generate, not the seed node).
            summary["batch_write_failed"] += 1
            req = TourRunRequest(tour_id=tid, batch_id=batch_id, tenant_id=_MASTER_TENANT_ID,
                                 seo_mode=seo_mode, hold_for_approval=hold_for_approval,
                                 started_by=started_by)
            try:
                await _execute_run_tour(req)
                summary["per_tour"].append({"tour_id": tid, "outcome": "batch_failed_fell_back_sync"})
            except Exception as e:
                summary["per_tour"].append({"tour_id": tid, "outcome": "error", "error": str(e)[:300]})
            continue

        req = TourRunRequest(tour_id=tid, batch_id=batch_id, tenant_id=_MASTER_TENANT_ID,
                             seo_mode=seo_mode, hold_for_approval=hold_for_approval,
                             started_by=started_by)
        try:
            result = await _execute_run_tour(
                req,
                batch_text=rec.text,
                batch_model_used="satellite-batch-haiku-4-5",
                batch_account=account,
            )
            summary["ingested"] += 1
            # retry_count > 0 in the result means the batch write missed the gate and the on-demand
            # loop rewrote it — surfaced for observability, not an error.
            if (result.get("retry_count") or 0) > 0:
                summary["gate_fail_retry"] += 1
            summary["per_tour"].append({
                "tour_id": tid, "outcome": "ingested",
                "version_id": result.get("version_id"),
                "quality_score": result.get("quality_score"),
                "retry_count": result.get("retry_count"),
            })
        except Exception as e:
            summary["per_tour"].append({"tour_id": tid, "outcome": "error", "error": str(e)[:300]})

    logger.info("s1_batch_ingested", job_arn=job_arn, **{k: v for k, v in summary.items() if k != "per_tour"})
    return summary
