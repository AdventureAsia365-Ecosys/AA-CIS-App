"""AA-1281 (S306) — the paid part of the weekly golden-subset eval (the plan, baseline and verdict rules: weekly.py).

One run = one writer of one ISO week: a shared.prompt_eval_runs row (pipeline writing_memory, run_kind r2, no
release, triggered_by ``golden_weekly:<week>:<stage>:<trigger>``, details.weekly = the report; R2's own verdict stays
``informative``, so it can never become a release's evidence) and one shared.eval_item_result row per sample (arm
candidate, mode regenerate). Writing Lab › Eval runs opens it like any run (its samples, flagged claims, the output).

Per sample: today's writer (services/writing_memory/eval_writers.regenerate with the owner's active writing memory,
memory off when none) writes the output, the pinned claim instrument judges it (instrument.judge_output, the W5 chain
byte for byte, its reply identity checked), and the judge must be of another model family than the models that wrote
(AA-1024 A4, family_rule). Every model call goes through the Model Gateway and writes one shared.llm_call_log row
(**billed_fields), relabelled by call_log.bind_eval_stage to stage ``golden_weekly_eval`` with
quality_signal.eval_run = the run id (no tenant usage, no production stage).

Stops (the weekly cap ``cis.spend.golden_weekly_cap_usd`` is read once per job):
  * each writer's share = what the ISO week has left (cap - every golden_weekly_eval ledger row since Monday 00:00 UTC)
    divided by the writers still to run; a writer whose share is below one sample's reservation is skipped at $0;
  * before each sample: the run's ledger spend + the sample's reservation (r2.item_estimate: the median logged cost of
    the writer's last candidate samples x the R2 margin) must fit the share, else the run stops (budget_cap);
  * the judge checks every call's worst case against the share (instrument._Output), so it never passes it;
  * the job payload carries ``cap_usd`` (the weekly cap when queued): the gateway's run cap (shared/llm_client/run_cap,
    class eval) refuses any call once the job's ledger spend reaches it.
A writer's single call may cost more than its reservation; the overrun is recorded (details.weekly.overspend_usd).

Refused at $0 (nothing stored): an unreadable plan, a sample id that is not a non-trap item of the writer in the active
golden set, a judge of the writer's model family.
"""
from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Optional

import structlog

from services.writer_proof import weekly as wk
from services.writer_proof import weekly_settings as ws
from services.writing_memory import r2
from shared.llm_client import family_rule

logger = structlog.get_logger()

CLAIMS_DETAIL_BYTES = 9000  # technical-constant: room for the quoted claims under the 16 KiB details CHECK (CIS 284)

PREREG_RUN_SQL = """
    SELECT p.id::text AS run_id
      FROM shared.prompt_eval_runs p
     WHERE p.pipeline = 'writing_memory' AND p.writer = $2 AND p.details->'prereg'->>'id' = $1
       AND coalesce(p.details->'prereg'->>'arm', 'B') = 'B'
       AND EXISTS (SELECT 1 FROM shared.eval_item_result r WHERE r.run_id = p.id AND r.arm = 'candidate')
     ORDER BY p.created_at, p.id
     LIMIT 1
"""
# The candidate rows of one run (the baseline proof's B arm), counted: no text leaves the database.
RESULT_ROWS_SQL = """
    SELECT g.sample_id, g.input_sha256, r.verdict, r.judge_version,
           CASE WHEN jsonb_typeof(r.details->'claims_flagged') = 'number' THEN (r.details->>'claims_flagged')::int
                WHEN jsonb_typeof(r.details->'judge_claims') = 'array'
                     THEN jsonb_array_length(r.details->'judge_claims')
                ELSE 0 END AS claims
      FROM shared.eval_item_result r
      JOIN shared.eval_golden_item g ON g.item_id = r.item_id
     WHERE r.run_id = $1::uuid AND r.arm = 'candidate' AND r.mode = 'regenerate' AND r.verdict IN ('pass', 'fail')
       AND g.sample_id = ANY($2::text[])
"""
# The earliest weekly result of each sample (the baseline of a sample the proofs never measured), other runs only.
WEEKLY_FIRST_SQL = r"""
    SELECT DISTINCT ON (g.sample_id) g.sample_id, g.input_sha256, r.verdict, r.judge_version, p.id::text AS run_id,
           CASE WHEN jsonb_typeof(r.details->'claims_flagged') = 'number' THEN (r.details->>'claims_flagged')::int
                WHEN jsonb_typeof(r.details->'judge_claims') = 'array'
                     THEN jsonb_array_length(r.details->'judge_claims')
                ELSE 0 END AS claims
      FROM shared.eval_item_result r
      JOIN shared.prompt_eval_runs p ON p.id = r.run_id
      JOIN shared.eval_golden_item g ON g.item_id = r.item_id
     WHERE p.pipeline = 'writing_memory' AND p.triggered_by LIKE 'golden\_weekly:%' AND p.writer = $1
       AND p.id <> $3::uuid AND r.arm = 'candidate' AND r.mode = 'regenerate' AND r.verdict IN ('pass', 'fail')
       AND g.sample_id = ANY($2::text[])
     ORDER BY g.sample_id, r.created_at, r.result_id
"""


class WeeklyStore:
    """cis_app on the shared RDS: R2's store (golden set, items, views, run rows) plus the weekly reads."""

    def __init__(self, pool):
        self.pool = pool
        self.pg = r2.PgStore(pool, stages=(wk.WEEKLY_STAGE,))

    async def week_spend(self, start: datetime) -> float:
        async with self.pool.acquire() as conn:
            return float(await conn.fetchval(wk.WEEK_SPEND_SQL, wk.WEEKLY_STAGE, start) or 0.0)

    async def prereg_run(self, prereg_id: str, writer: str) -> Optional[str]:
        async with self.pool.acquire() as conn:
            return await conn.fetchval(PREREG_RUN_SQL, prereg_id, writer)

    async def result_rows(self, run_id: str, sample_ids: list[str]) -> dict[str, dict]:
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(RESULT_ROWS_SQL, run_id, sample_ids)
        return {r["sample_id"]: dict(r) for r in rows}

    async def weekly_first(self, writer: str, sample_ids: list[str], exclude_run: str) -> dict[str, dict]:
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(WEEKLY_FIRST_SQL, writer, sample_ids, exclude_run)
        return {r["sample_id"]: dict(r) for r in rows}


@dataclass
class Deps:
    """The paid calls, injectable (unit tests pass fakes; production: eval_writers / the instrument / the ledger)."""
    writer_fn: Callable[..., Awaitable[dict]]
    judge_fn: Callable[..., Awaitable[Any]]
    flush: Callable[[], Awaitable[None]]
    family_models: Optional[list] = None
    progress: Optional[Callable[..., Awaitable[None]]] = None


@dataclass
class StageRun:
    """The state of one writer's run (one prompt_eval_runs row)."""
    sp: wk.StagePlan
    run_id: str
    share: float
    started: datetime
    reserve: float
    results: dict[str, dict] = field(default_factory=dict)
    errors: int = 0
    stop: Optional[str] = None
    overspend: float = 0.0


# ── per sample ─────────────────────────────────────────────────────────────────────────────────────────────────────

async def _write(deps: Deps, writer: str, item: dict, view, shared_inputs) -> tuple[dict, list[str]]:
    with family_rule.trace_models() as seen:
        output = await deps.writer_fn(writer, item["input"], view=view, shared_inputs=shared_inputs)
    return output, family_rule.labels(seen, "writer")


def _claims_detail(v) -> dict:
    """The flagged claims count, and as many quoted claims as fit (the details CHECK is 16 KiB)."""
    claims = list(getattr(v, "claims", None) or [])
    kept: list = []
    for c in claims:
        if len(json.dumps(kept + [c], ensure_ascii=False, default=str).encode("utf-8")) > CLAIMS_DETAIL_BYTES:
            break
        kept.append(c)
    return {"claims_flagged": len(claims), "judge_claims": kept, "claims_truncated": len(kept) < len(claims)}


def result_row(run: StageRun, item: dict, *, verdict: str, output: Optional[dict] = None, v=None, cost: float = 0.0,
               det: Optional[dict] = None, judge_model: Optional[str] = None) -> dict:
    """One eval_item_result row of a weekly sample (arm candidate, mode regenerate)."""
    from services.writing_memory import eval_checks as ec
    details = {"weekly": True, **(det or {})}
    if v is not None:
        details.update({**_claims_detail(v), "counts": getattr(v, "counts", None) or {}, **r2.judge_detail(v)})
    return {"run_id": run.run_id, "item_id": item["item_id"], "writer": run.sp.writer, "scope": item["scope"],
            "tenant_id": item.get("tenant_id"), "arm": "candidate", "mode": "regenerate",
            "phase": ec.result_phase(item), "scored_result_id": None, "output": output,
            "output_sha256": r2.sha256_json(output) if output else None, "verdict": verdict,
            "score": getattr(v, "score", None), "failure_codes": list(getattr(v, "failure_codes", None) or [])[:50],
            "hard_stop": False, "judge_model": getattr(v, "model", None),
            "judge_version": r2.row_judge_version(v, judge_model) if v is not None else None,
            "cost_usd": round(max(cost, 0.0), 6), "details": details}


async def _judged(deps: Deps, run: StageRun, item: dict, output: dict, wrote: list[str], shared_inputs) -> Any:
    from services.writing_memory.eval_judge import evidence_view
    ev = evidence_view(run.sp.writer, item["input"], output, shared_inputs)
    v = await deps.judge_fn(None, writer=run.sp.writer, source_text=ev.source, output_text=ev.output,
                            run_id=run.run_id, item_id=item["item_id"], arm="candidate", cap_usd=run.share)
    judge_label = getattr(v, "model", None)
    if wrote and judge_label:
        await asyncio.to_thread(family_rule.check_pair, wrote, [judge_label], models=deps.family_models,
                                what="the weekly judge")
    return v


async def one_sample(deps: Deps, run: StageRun, item: dict, view, shared_inputs, judge_model: str) -> dict:
    """Write, judge, row. A failure is an error row (never a verdict); the judge's cap stop ends the run."""
    from services.writer_proof.instrument import InstrumentBudgetStop
    try:
        output, wrote = await _write(deps, run.sp.writer, item, view, shared_inputs)
    except Exception as e:  # noqa: BLE001 — the writer path failed or the gateway refused: an error row
        logger.warning("golden_weekly_writer_failed", run_id=run.run_id, sample=item["sample_id"],
                       error=f"{type(e).__name__}: {str(e)[:200]}")
        return result_row(run, item, verdict="error", det={"error": type(e).__name__})
    try:
        v = await _judged(deps, run, item, output, wrote, shared_inputs)
    except InstrumentBudgetStop:
        run.stop = "budget_cap"
        return result_row(run, item, verdict="error", output=output, det={"error": "InstrumentBudgetStop"})
    except Exception as e:  # noqa: BLE001 — the judge failed, was refused or is of the writer's family: no verdict
        logger.warning("golden_weekly_judge_failed", run_id=run.run_id, sample=item["sample_id"],
                       error=f"{type(e).__name__}: {str(e)[:200]}")
        return result_row(run, item, verdict="error", output=output, det={"error": type(e).__name__})
    return result_row(run, item, verdict=v.verdict, output=output, v=v, judge_model=judge_model)


# ── one writer ─────────────────────────────────────────────────────────────────────────────────────────────────────

async def plan_items(store: WeeklyStore, sp: wk.StagePlan, n: int) -> tuple[dict, list[dict]]:
    """(golden set, the first n plan samples as items). WeeklyRefused at $0 when one is not a non-trap item."""
    gs = await store.pg.golden_set()
    if gs is None:
        raise wk.WeeklyRefused(f"no active golden set {r2.GOLDEN_SET!r}")
    by = {it["sample_id"]: it for it in await store.pg.items(gs["set_id"], sp.writer, None)}
    want = list(sp.sample_ids[:n])
    bad = [s for s in want if s not in by or by[s].get("trap")]
    if bad:
        raise wk.WeeklyRefused(f"{sp.stage}: samples not in the golden set {gs['name']}@{gs['version']}: {bad}")
    return gs, [by[s] for s in want]


async def baseline_of(store: WeeklyStore, sp: wk.StagePlan, sample_ids: list[str]) -> tuple[dict, dict]:
    """(sample id -> baseline row, {prereg, run_id}) from the first baseline pre-registration with a B run."""
    for pre in sp.baseline_preregs:
        run_id = await store.prereg_run(pre, sp.writer)
        if run_id:
            rows = await store.result_rows(run_id, sample_ids)
            return {s: {**r, "source": "prereg"} for s, r in rows.items()}, {"prereg": pre, "run_id": run_id}
    return {}, {"prereg": None, "run_id": None}


async def _views_for(store: WeeklyStore, writer: str, cache: dict, tenant_id: Optional[str]):
    if tenant_id not in cache:
        cache[tenant_id] = r2.build_views(writer, await store.pg.active_parts(writer, tenant_id), None)[1]
    return cache[tenant_id]


async def _spent(store: WeeklyStore, deps: Deps, run: StageRun) -> float:
    await deps.flush()
    return await store.pg.run_spend(run.run_id, run.started)


async def _loop(store: WeeklyStore, deps: Deps, run: StageRun, items: list[dict], gs: dict, judge_model: str) -> None:
    from shared.llm_client.call_log import bind_eval_stage
    cache: dict = {}
    with bind_eval_stage(wk.WEEKLY_STAGE, run.run_id):
        for i, item in enumerate(items):
            before = await _spent(store, deps, run)
            if before + run.reserve > run.share + 1e-9:
                run.stop = "budget_cap"
                return
            view = await _views_for(store, run.sp.writer, cache, item.get("tenant_id"))
            row = await one_sample(deps, run, item, view, gs.get("shared_inputs") or {}, judge_model)
            after = await _spent(store, deps, run)
            row["cost_usd"] = round(max(after - before, 0.0), 6)
            run.overspend = max(run.overspend, round(after - run.share, 6))
            await store.pg.insert_result(row)
            run.results[item["sample_id"]] = {"verdict": row["verdict"], "input_sha256": item.get("input_sha256"),
                                              "judge_version": row["judge_version"],
                                              "claims": (row["details"] or {}).get("claims_flagged", 0)}
            run.errors += row["verdict"] == "error"
            if deps.progress:
                await deps.progress(stage=run.sp.stage, done=i + 1, total=len(items))
            if run.stop:
                return


def _items_view(sample_ids: list[str], week: dict, baseline: dict) -> list[dict]:
    """Per sample, counts only: this week's verdict and flagged claims, the baseline's and where it came from."""
    out = []
    for s in sample_ids:
        w, b = week.get(s) or {}, baseline.get(s) or {}
        out.append({"sample_id": s, "verdict": w.get("verdict"), "claims": w.get("claims"),
                    "baseline_verdict": b.get("verdict"), "baseline_claims": b.get("claims"),
                    "baseline_source": b.get("source")})
    return out


async def report_of(store: WeeklyStore, run: StageRun, sample_ids: list[str], baseline: dict, base_info: dict, *,
                    margin: float) -> dict:
    """The weekly report of a finished writer run (weekly.decide_stage on the paired samples)."""
    missing = [s for s in sample_ids if s not in baseline]
    if missing:
        first = await store.weekly_first(run.sp.writer, missing, run.run_id)
        baseline = {**baseline, **{s: {**r, "source": "weekly"} for s, r in first.items()}}
    design = wk.prereg_decision(base_info.get("prereg") or run.sp.baseline_preregs[0])
    rep = wk.decide_stage(sample_ids, run.results, baseline, margin=margin, design=design, min_pairs=wk.min_pairs())
    sources = [(baseline.get(s) or {}).get("source") for s in sample_ids]
    rep["baseline"] = {**base_info, "from_prereg": sources.count("prereg"), "from_weekly": sources.count("weekly")}
    rep["items"] = _items_view(sample_ids, run.results, baseline)
    return rep


async def _finish(store: WeeklyStore, deps: Deps, run: StageRun, weekly: dict) -> float:
    cost = await _spent(store, deps, run)
    stop = run.stop = run.stop or ("error" if run.results and run.errors == len(run.results) else "completed")
    if run.overspend > 0:
        weekly["overspend_usd"] = run.overspend
    await store.pg.finish_run(run.run_id, {
        "tour_count": len(run.results), "cost_usd": round(cost, 6),
        "regression_detected": weekly.get("verdict") == "inferior", "details": {"weekly": weekly,
                                                                                  "log_stage": wk.WEEKLY_STAGE},
        "stop_reason": stop, "verdict": "informative", "judge_kappa": None, "judge_counts": False})
    return cost


async def run_stage(store: WeeklyStore, deps: Deps, plan: wk.Plan, sp: wk.StagePlan, *, share: float, n: int,
                    margin: float, week: str, trigger: str) -> dict:
    """One writer of the week. Returns its report (also stored in the run's details.weekly)."""
    gs, items = await plan_items(store, sp, n)
    sample_ids = [it["sample_id"] for it in items]
    reserve = r2.item_estimate(sp.writer, await store.pg.item_cost_samples(sp.writer))["item_usd"]
    head = {"stage": sp.stage, "writer": sp.writer, "week": week, "trigger": trigger, "share_usd": share,
            "reserve_usd": reserve, "golden_set": f"{gs['name']}@{gs['version']}", "plan": plan.id}
    if share < reserve:
        return {**head, "verdict": "skipped", "skipped_reason": "budget_short", "cost_usd": 0.0}
    baseline, base_info = await baseline_of(store, sp, sample_ids)
    run_id = await store.pg.create_run({
        "prompt_version": r2.prompt_version(sp.writer, None, plan.model_key, plan.instrument),
        "triggered_by": f"{wk.TRIGGER_PREFIX}:{week}:{sp.stage}:{trigger}"[:128], "run_kind": "r2",
        "writer": sp.writer, "release_id": None, "golden_set_id": gs["set_id"], "tiers": [], "cost_cap_usd": share,
        "fingerprint": await store.pg.fingerprint(sp.writer),
        "details": {"weekly": head, "log_stage": wk.WEEKLY_STAGE, "candidate": "current",
                    "judge": {"model_key": plan.model_key, "connection": plan.connection, "pinned": True,
                              "instrument": plan.instrument}}})
    run = StageRun(sp, run_id, share, datetime.now(timezone.utc), reserve)
    weekly = dict(head)
    try:
        await _loop(store, deps, run, items, gs, plan.model_key)
        weekly.update(await report_of(store, run, sample_ids, baseline, base_info, margin=margin))
        if run.stop == "budget_cap":
            weekly["stopped"] = "budget_cap"
    except Exception as e:  # noqa: BLE001 — the run row is always finished, then the error is re-raised
        run.stop = "error"
        weekly.update({"verdict": "invalid", "error": f"{type(e).__name__}: {str(e)[:300]}"})
        await _finish(store, deps, run, weekly)
        raise
    weekly["cost_usd"] = round(await _finish(store, deps, run, weekly), 6)
    return {**weekly, "run_id": run_id, "stop_reason": run.stop or "completed"}


# ── the week ───────────────────────────────────────────────────────────────────────────────────────────────────────

def production_deps(pool, plan: wk.Plan, progress=None) -> Deps:
    from services.writer_proof import instrument
    from services.writing_memory.eval_writers import regenerate

    async def judge(_pool, **kw):
        return await instrument.judge_output(pool, instrument=plan.instrument, stages=(wk.WEEKLY_STAGE,), **kw)
    return Deps(writer_fn=regenerate, judge_fn=judge, flush=r2.flush_call_log, progress=progress)


async def run_week(pool, *, trigger: str = "manual", now: Optional[datetime] = None,
                   store: Optional[WeeklyStore] = None, deps: Optional[Deps] = None, plan: Optional[wk.Plan] = None,
                   progress=None) -> dict:
    """Every writer of the plan, in order, under this ISO week's cap. Returns the job result (no text)."""
    plan = plan or wk.load_plan()
    store = store or WeeklyStore(pool)
    deps = deps or production_deps(pool, plan, progress)
    from shared import settings
    await settings.ensure_fresh(pool)
    cap, n, margin = ws.cap_usd(), ws.items_per_stage(), ws.margin_claims()
    week, start = wk.iso_week(now or datetime.now(timezone.utc))
    spent_before = await store.week_spend(start)
    out: dict[str, Any] = {"week": week, "trigger": trigger, "cap_usd": cap, "items_per_stage": n,
                           "margin_claims": margin, "spent_before_usd": round(spent_before, 6), "stages": []}
    for i, sp in enumerate(plan.stages):
        deps.family_models = await r2.check_judge_family(sp.writer, plan.model_key)   # R2Refused at $0
        share = wk.stage_share(cap, await store.week_spend(start), len(plan.stages) - i)
        rep = await run_stage(store, deps, plan, sp, share=share, n=n, margin=margin, week=week, trigger=trigger)
        out["stages"].append({k: rep.get(k) for k in ("stage", "writer", "run_id", "verdict", "paired", "planned",
                                                      "mean_diff", "upper_bound", "cost_usd", "stop_reason",
                                                      "skipped_reason", "share_usd")})
    out["spent_after_usd"] = round(await store.week_spend(start), 6)
    out["run_cost_usd"] = round(out["spent_after_usd"] - spent_before, 6)
    logger.info("golden_weekly_done", week=week, trigger=trigger, cost_usd=out["run_cost_usd"],
                verdicts={s["stage"]: s["verdict"] for s in out["stages"]})
    return out


# ── CLI (inside the api / worker container) ────────────────────────────────────────────────────────────────────────

async def dry_plan(pool, *, now: Optional[datetime] = None) -> dict:
    """$0: the plan, the settings in force, this week's spend and each writer's baseline and reservation."""
    from shared import settings
    plan = wk.load_plan()
    store = WeeklyStore(pool)
    await settings.ensure_fresh(pool)
    week, start = wk.iso_week(now or datetime.now(timezone.utc))
    n = ws.items_per_stage()
    out = {"week": week, "settings": wk.settings_view(), "spent_usd": await store.week_spend(start), "stages": []}
    for sp in plan.stages:
        _gs, items = await plan_items(store, sp, n)
        ids = [it["sample_id"] for it in items]
        base, info = await baseline_of(store, sp, ids)
        est = r2.item_estimate(sp.writer, await store.pg.item_cost_samples(sp.writer))
        out["stages"].append({"stage": sp.stage, "samples": ids, "baseline": info, "baseline_pairs": len(base),
                              "reserve_usd": est["item_usd"], "estimate_source": est["source"]})
    return out


async def _main(argv=None) -> int:
    import argparse

    import asyncpg

    from shared.secrets import get_database_url
    p = argparse.ArgumentParser(description="AA-1281 weekly golden-subset eval")
    p.add_argument("cmd", choices=("plan", "enqueue"))
    p.add_argument("--confirm", default=None, help="enqueue: CONFIRM (queues a paid run under the weekly cap)")
    a = p.parse_args(argv)
    pool = await asyncpg.create_pool(get_database_url().strip(), ssl="require", min_size=1, max_size=2)
    try:
        if a.cmd == "plan":
            print(json.dumps(await dry_plan(pool), indent=1, default=str))
            return 0
        if a.confirm != "CONFIRM":
            print("enqueue queues a PAID run: add --confirm CONFIRM")
            return 2
        from shared.jobs.registry import enqueue
        from services.jobs import golden_weekly_job  # noqa: F401  (registers the kind)
        job_id, created = await enqueue(pool, wk.KIND, {"trigger": "manual", "cap_usd": ws.cap_usd()},
                                        created_by="cli:golden-weekly-eval")
        print(json.dumps({"job_id": job_id, "created": created}))
        return 0
    finally:
        await pool.close()


__all__ = ["CLAIMS_DETAIL_BYTES", "Deps", "PREREG_RUN_SQL", "RESULT_ROWS_SQL", "StageRun", "WEEKLY_FIRST_SQL",
           "WeeklyStore", "baseline_of", "dry_plan", "one_sample", "plan_items", "production_deps", "report_of",
           "result_row", "run_stage", "run_week"]

if __name__ == "__main__":
    raise SystemExit(asyncio.run(_main()))
