"""AA-1428 slice 3 — the database half of ``copy_repair``, for ``scripts/aa1428/copy_repair_masters.py``.

The store of the fixed-field recompose does the work: the selection, the reasons a Master is left alone (``standing``),
the new approved version, its score row and contract record, the publish through ``process_export``, resume and
``rolled_back`` (``s1_recompose_store``, with ``KIND`` instead of its own). This module adds the three steps:

1. ``plan_one`` per active Master ($0, no write): ``clean``, ``code_only`` (only facts with no value), ``model`` (the
   writer is needed), ``resume``, or why it is left alone. ``plan_pin`` pins the set.
2. ``generate``: one writer call per ``model`` tour, at most ``CONCURRENCY`` at a time, none started that could pass the
   cost limit; the answers are checked and come back as proposals. No tour is written.
3. ``decide_apply`` per proposal ($0): the same answers through the same checks on the served page must give exactly the
   page the proposal holds (``page_sha``). Then ``s1_recompose_store.apply_one`` writes and publishes it.

Nothing is unpublished and nothing goes to a review. A tour the publish would refuse (locked by a person, made by hand,
elephant policy) is skipped before any call. A tour repaired only in part is written: the final contract records (report
mode), ``process_export`` never demotes on it, and its verdict today is no worse than the served page's today. The
verdict stored before the copy checks existed is not the yardstick: every flagged page is worse than that.
"""
from __future__ import annotations

import asyncio
import functools
import hashlib
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Optional

import structlog

from . import copy_repair as cr
from . import s1_recompose as rc
from . import s1_recompose_store as st

logger = structlog.get_logger()

WRITER = "copy-repair-v1"
KIND = st.Kind(lineage="copy_repair_of", stamp="copy_repair", writer=WRITER, actor="system:copy-repair",
               optional_fields=st.OPTIONAL_FIELDS)

CLEAN, CODE_ONLY, NEEDS_MODEL, RESUME = "clean", "code_only", "model", st.RESUME
UNMAPPED = "unmapped"
HUMAN_LOCKED, HAND_MADE = "human_locked", "hand_made"
DUE = (CODE_ONLY, NEEDS_MODEL)
# after the answers
GROUNDING_WORSE, MODEL_ERROR, COST_STOP = "grounding_worse", "model_error", "cost_stop"
WRITABLE = (cr.REPAIRED, cr.PARTLY)
# an apply
APPLIED, MOVED, CHANGED = "already_applied", "moved", "changed"

CONCURRENCY = 4
CHUNK = 16                 # tours per round: the answers are checked and saved after each round
OUT_TOKENS_BASE = 1200     # technical-constant: the estimate's output tokens per call before the sentences (thinking)
RESERVE = 2.0              # technical-constant: a running call may cost this many times its estimate


# ── 1. the plan ─────────────────────────────────────────────────────────────────────────────────────────────────────


def page_of(row: Any) -> dict:
    """The served page with every field a reader sees; a NULL stays a NULL."""
    page = {**st.page_of(row), "mobile_card_text": st._get(row, "mobile_card_text")}
    return {**page, **{f: None for f in ("itineraries", "seo_title", "seo_meta")
                       if not page[f] and st._get(row, f"aa_{f}" if f == "itineraries" else f) is None}}


def _left_alone(row: Any, page: dict, tour: dict, words: list[str], include_human_edited: bool) -> str:
    """Why a flagged Master is not repaired ("" = it is), besides ``st.standing``."""
    if st._get(row, "human_locked"):
        return HUMAN_LOCKED
    if st._get(row, "hand_made"):
        return HAND_MADE
    if st._get(row, "human_edited") and not include_human_edited:
        return rc.HUMAN_EDITED
    with rc.no_model():
        policy = rc.contract_pair(row, page, page, tour, words)["policy"]
    return rc.POLICY if policy else ""


def plan_one(row: Any, words: list[str], *, include_human_edited: bool = False) -> dict:
    """One Master: {tour_id, version_id, name, state, served, tour, plan, new_version_id?, error?}. Never raises."""
    out: dict = {"tour_id": str(st._get(row, "tour_id")), "version_id": str(st._get(row, "generated_content_id")),
                 "name": st._get(row, "aa_name") or "", "words": words, "state": CLEAN}
    try:
        out["served"], out["tour"] = page_of(row), st.tour_of(row)
        out["plan"] = plan = cr.plan_page(out["served"], out["tour"])
        if not plan.found:
            return out
        held, newer_id = st.standing(row)
        if held == st.RESUME:
            return {**out, "state": RESUME, "new_version_id": newer_id}
        held = held or _left_alone(row, out["served"], out["tour"], words, include_human_edited)
        due = NEEDS_MODEL if plan.flags else CODE_ONLY if plan.code_fixed else UNMAPPED
        return {**out, "state": held or due}
    except Exception as e:  # noqa: BLE001 — one Master's failure is counted, the run goes on
        return {**out, "state": st.ERROR, "error": f"{type(e).__name__}: {str(e)[:160]}"}


def _pin(keys: list[str]) -> str:
    return f"{len(keys)}:{hashlib.md5(','.join(sorted(keys)).encode()).hexdigest()}"


def plan_pin(plans: list[dict]) -> str:
    """``count:md5`` of ``tour:served version`` over the Masters due: what a GENERATE must find again."""
    return _pin([f"{p['tour_id']}:{p['version_id']}" for p in plans if p["state"] in DUE])


def forbidden_of(words: list[str]) -> list[str]:
    from .forbidden_words import all_forbidden
    return all_forbidden(words)


def prices(model: str) -> tuple[float, float]:
    """USD per input and per output token of ``model`` (the gateway's price: catalogue, else its code table)."""
    from shared.llm_client.pricing import calc_cost
    million = 1_000_000
    return calc_cost(model, million, 0) / million, calc_cost(model, 0, million) / million


def estimate_usd(plan: dict, rates: tuple[float, float]) -> float:
    """The expected cost of one tour's call (0 when code is enough)."""
    flags = plan["plan"].flags
    if not flags:
        return 0.0
    chars = cr.prompt_chars(plan["plan"], plan["tour"], forbidden_of(plan["words"]))
    out_tokens = OUT_TOKENS_BASE + sum(len(f.text) // 4 + 12 for f in flags)
    return (chars // 4 + 1) * rates[0] + out_tokens * rates[1]


def plan_lines(plans: list[dict], rates: tuple[float, float]) -> list[str]:
    """The PLAN report: counts, the estimate, the findings nobody could locate, the pin."""
    due = [p for p in plans if p["state"] in DUE]
    states = Counter(p["state"] for p in plans)
    out = [f"masters={len(plans)} " + " ".join(f"{k}={v}" for k, v in sorted(states.items())),
           f"due={len(due)} solved_by_code={sum(len(p['plan'].code_fixed) for p in due)} "
           f"for_the_model={sum(len(p['plan'].flags) for p in due)} "
           f"unmapped={sum(len(p['plan'].unmapped) for p in plans if 'plan' in p)}",
           f"estimated_usd={sum(estimate_usd(p, rates) for p in due):.2f}"]
    for p in plans:
        if p.get("error"):
            out.append(f"  {p['tour_id'][:8]} error {p['error']}")
        for u in p["plan"].unmapped if "plan" in p else ():
            out.append(f"  {p['tour_id'][:8]} unmapped {u['field']}: {u['sentence'][:200]}")
    return out + [f"PIN={plan_pin(plans)}"]


# ── 2. the answers ──────────────────────────────────────────────────────────────────────────────────────────────────


def judge(row: Any, plan: dict, replies: list[Optional[str]]) -> dict:
    """The answers of one tour on its served page: ``plan`` with {state, page?, changed, lines, verdict?,
    failure_codes?, page_sha?}. No model call."""
    served, tour = plan["served"], plan["tour"]
    res = cr.settle(served, plan["plan"], tour, replies, forbidden_of(plan["words"]))
    out = {**plan, "state": res.state, "lines": res.lines, "changed": res.changed}
    if res.state == cr.UNREPAIRED:
        return out
    if cr.grounding_worse(served, res.page, tour):
        return {**out, "state": GROUNDING_WORSE}
    with rc.no_model():
        con = rc.contract_pair(row, served, res.page, tour, plan["words"])
    out["verdict"] = {k: con[k] for k in ("old", "new", "stored", "old_blocks", "new_blocks")}
    if con["worse_today"]:
        return {**out, "state": rc.CONTRACT_WORSE}
    return {**out, "page": res.page, "page_sha": cr.page_sha(res.page), "failure_codes": con["new_failure_codes"]}


@dataclass
class Spend:
    """The money of one run. A call starts only when the limit holds even if every running call costs its reserve."""
    limit: float
    spent: float = 0.0
    held: float = 0.0
    stopped: bool = False

    def start(self, estimate: float) -> Optional[float]:
        reserve = estimate * RESERVE
        if self.stopped or self.spent + self.held + reserve > self.limit:
            self.stopped = True
            return None
        self.held += reserve
        return reserve

    def end(self, reserve: float, billed: float) -> None:
        self.held -= reserve
        self.spent += billed


def _call(plan: dict, model: str, repair: Optional[Callable[..., dict]]) -> dict:
    """One tour's writer call, in a thread: {replies, error, usd}. The ledger rows carry the tour. ``usd`` is every
    billed attempt, the gateway's own included: a reply cut at its ceiling is billed, and so is its retry."""
    from shared.llm_client.call_log import bind_attribution, meter_calls
    with bind_attribution(tour_id=plan["tour_id"]), meter_calls(gateway=True) as billed:
        try:
            res = cr.ask(plan["plan"], plan["tour"], forbidden_of(plan["words"]), model=model, repair=repair)
        except Exception as e:  # noqa: BLE001 — one tour's failure is reported with what it cost, the run goes on
            res = {"replies": None, "error": f"{type(e).__name__}: {str(e)[:160]}"}
    return {**res, "usd": sum(usd for _stage, usd in billed)}


async def _answer(plan: dict, rates: tuple[float, float], spend: Spend, gate: asyncio.Semaphore, model: str,
                  repair: Optional[Callable[..., dict]]) -> dict:
    if not plan["plan"].flags:
        return {"replies": [], "error": "", "usd": 0.0}
    async with gate:
        estimate = estimate_usd(plan, rates)
        reserve = spend.start(estimate)
        if reserve is None:
            return {"replies": None, "error": COST_STOP, "usd": 0.0}
        usd = estimate
        try:
            res = await asyncio.to_thread(_call, plan, model, repair)
            # a failed call can have an attempt nobody saw billed: at least its estimate
            usd = max(res["usd"], estimate) if res["error"] else res["usd"]
            return {**res, "usd": usd}
        finally:
            spend.end(reserve, usd)


def _settled(row: Any, plan: dict, answer: dict) -> dict:
    """One tour after its call."""
    if answer["error"]:
        state = COST_STOP if answer["error"] == COST_STOP else MODEL_ERROR
        return {**plan, "state": state, "error": answer["error"], "cost_usd": answer["usd"], "lines": []}
    try:
        return {**judge(row, plan, answer["replies"]), "cost_usd": answer["usd"], "replies": answer["replies"]}
    except Exception as e:  # noqa: BLE001
        return {**plan, "state": st.ERROR, "error": f"{type(e).__name__}: {str(e)[:160]}", "lines": [],
                "cost_usd": answer["usd"]}


@dataclass
class Run:
    results: list[dict] = field(default_factory=list)
    spend: Spend = field(default_factory=lambda: Spend(0.0))


async def generate(due: list[tuple[Any, dict]], *, max_usd: float, rates: tuple[float, float], model: str = cr.MODEL,
                   repair: Optional[Callable[..., dict]] = None,
                   on_round: Optional[Callable[[list[dict], Run], None]] = None) -> Run:
    """The answers for ``due`` ((row, plan) pairs), in rounds of ``CHUNK``: first the calls, then the checks, because
    the checks replace the gateway client while they run (``s1_recompose.no_model``). ``on_round`` gets each round's
    results as they come, so a run that stops has saved what it paid for."""
    run, gate = Run(spend=Spend(max_usd)), asyncio.Semaphore(CONCURRENCY)
    for i in range(0, len(due), CHUNK):
        part = due[i:i + CHUNK]
        answers = await asyncio.gather(*[_answer(plan, rates, run.spend, gate, model, repair) for _row, plan in part])
        done = [_settled(row, plan, a) for (row, plan), a in zip(part, answers)]
        run.results += done
        if on_round is not None:
            on_round(done, run)
    return run


# ── the proposals ───────────────────────────────────────────────────────────────────────────────────────────────────


def proposals(results: list[dict]) -> list[dict]:
    """The tours an APPLY may write, as plain JSON: the answers and the sha of the page they give."""
    return [{"tour_id": r["tour_id"], "version_id": r["version_id"], "name": r["name"], "state": r["state"],
             "page_sha": r["page_sha"], "cost_usd": round(r["cost_usd"], 6), "replies": r["replies"],
             "sentences": [f.text for f in r["plan"].flags], "lines": r["lines"]}
            for r in results if r["state"] in WRITABLE]


def proposals_pin(tours: list[dict]) -> str:
    """``count:md5`` of ``tour:version:page_sha``: the pages a person read."""
    return _pin([f"{t['tour_id']}:{t['version_id']}:{t['page_sha']}" for t in tours])


def result_lines(results: list[dict]) -> list[str]:
    """Before and after of every sentence, for a person to read. Page text only (customer copy), never source text."""
    out = []
    for r in results:
        out.append(f"TOUR {r['tour_id'][:8]} {r['state']} usd={r['cost_usd']:.4f} {r['name'][:80]}"
                   + (f" ({r['error']})" if r.get("error") else ""))
        for ln in r["lines"]:
            where = ln["field"] + (f" day {ln['day']}" if ln["day"] is not None else "")
            mark = "ok" if ln["ok"] else f"REFUSED: {ln['why']}"
            out.append(f"  [{where}] {mark}" + (f" | look: {'; '.join(ln['notes'])}" if ln["notes"] else ""))
            out.append(f"    - {ln['before']}")
            if ln["after"] is not None:
                out.append(f"    + {ln['after'] or '(deleted)'}")
    return out


def result_summary(results: list[dict]) -> str:
    states = Counter(r["state"] for r in results)
    lines = [ln for r in results for ln in r["lines"]]
    return (" ".join(f"{k}={v}" for k, v in sorted(states.items()))
            + f" sentences_ok={sum(1 for ln in lines if ln['ok'])} refused={sum(1 for ln in lines if not ln['ok'])}"
            + f" usd={sum(r['cost_usd'] for r in results):.4f}")


# ── 3. the apply ────────────────────────────────────────────────────────────────────────────────────────────────────


def decide_apply(row: Any, words: list[str], proposal: dict, *, include_human_edited: bool = False) -> dict:
    """One proposal against what the Master serves now: a decision ``st.apply_one`` can write (state REPAIRED, PARTLY
    or RESUME), or why not. ``moved``: another version is served, or its sentences are not the ones answered;
    ``changed``: the checks of today no longer give the page the person read."""
    if row is None:
        return {"tour_id": proposal["tour_id"], "version_id": proposal["version_id"], "state": MOVED}
    plan = plan_one(row, words, include_human_edited=include_human_edited)
    md = rc._json(st._get(row, "metadata"), {})
    if md.get(KIND.lineage) == proposal["version_id"]:
        return {**plan, "state": APPLIED}
    if plan["version_id"] != proposal["version_id"]:
        return {**plan, "state": MOVED}
    if plan["state"] not in DUE:
        return plan
    if [f.text for f in plan["plan"].flags] != proposal["sentences"]:
        return {**plan, "state": MOVED}
    try:
        out = judge(row, plan, proposal["replies"])
    except Exception as e:  # noqa: BLE001
        return {**plan, "state": st.ERROR, "error": f"{type(e).__name__}: {str(e)[:160]}"}
    if out["state"] in WRITABLE and out["page_sha"] != proposal["page_sha"]:
        return {**out, "state": CHANGED}
    return {**out, "cost_usd": proposal["cost_usd"],
            "report": {"state": out["state"], "sentences": [
                {k: ln[k] for k in ("field", "day", "before", "after", "ok")} for ln in out["lines"]]}}


APPLY_STATES = WRITABLE + (RESUME,)


async def apply_one(pool: Any, decision: dict, *, publish: Optional[Callable[..., Awaitable[dict]]] = None) -> dict:
    """Write and publish one decision (``s1_recompose_store.apply_one`` with this kind)."""
    return await st.apply_one(pool, decision, publish=publish, kind=KIND)


load = functools.partial(st.load, kind=KIND)

__all__ = ["APPLY_STATES", "DUE", "KIND", "WRITABLE", "WRITER", "Run", "Spend", "apply_one", "decide_apply",
           "estimate_usd", "generate", "judge", "load", "plan_lines", "plan_one", "plan_pin", "prices", "proposals",
           "proposals_pin", "result_lines", "result_summary"]
