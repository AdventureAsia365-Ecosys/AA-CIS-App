"""AA-921 WM-28 — tenant preference summaries (CIPHER-style, <= 5 sentences), gated like rules (app ADR 0010).

With few edits per tenant a short summary of the tenant's voice learns faster than examples. It can still smuggle in
an unsourced promise ("always mention the free hotel pick-up"), so it goes through the same gates as a rule: drafted
on the judge route from that tenant's own `pass` signals only (masked text), linted (shape: <= 5 sentences / 125
words; constraint_only; `unsourced_claim`, below; no other tenant's brand; PREDICT), stored as a `preference_summary`
rule of the tenant (`shared.writing_rule`, CIS 280: tenant scope only, <= 250 tokens with the tenant's other rules,
trigger writing_rule_token_cap) and reaching a writer only inside an approved tenant release (R0 -> R2 -> shadow ->
one click), where insertion.rule_line renders it as "- Voice: ...".

  unsourced_claim   the quarantine check of WM-28: a summary fails (stored `rejected` by the lint, `quarantine:
                    true`) when it names a promise word (fact_filter.PROMISE_WORDS: free, included, guaranteed ...),
                    a specific (a digit, or a mask token [N] / [PRICE] / [TIME] / [URL] / [NAME]) or an add-verb
                    (lint.constraint_only). A voice summary describes tone and form; it never states a fact.

The drafter is OFF by default: the setting `cis.writing_memory.pref_summary_enabled` (CIS 509, Platform > Settings;
it replaced the worker env WRITING_MEMORY_PREF_SUMMARY) is false, so `run_preference` makes no call and returns
`state: needs_llm_path`, and the admin route answers 409 `needs_llm_path`. Its thresholds are settings too (CIS 509):
`cis.writing_memory.pref_min_signals` (>= 4 edits) on `cis.writing_memory.pref_min_pieces` (>= 2 pieces) of one tenant
and writer, and at most `cis.writing_memory.pref_max_drafts_per_run` (10) calls a run. A run may be narrowed to one
tenant (and one writer): the Tenant 360 Brand & voice tab drafts for its tenant only (S300).
The calls go through the Model Gateway (stage `writing_memory_mine`, the judge route of CIS 280), under the same run
($1) and month ($25) caps as the miner, and each one writes its llm_call_log row.
"""
from __future__ import annotations

import asyncio
import json
import re
from collections import defaultdict
from dataclasses import dataclass
from typing import Iterable, Optional

import structlog

from services.writing_memory import config as cfg
from services.writing_memory import lint as lint_mod
from services.writing_memory.masking import excerpt
from shared import settings

logger = structlog.get_logger()

ENABLED_SETTING = "cis.writing_memory.pref_summary_enabled"
MIN_SIGNALS_SETTING = "cis.writing_memory.pref_min_signals"
MIN_PIECES_SETTING = "cis.writing_memory.pref_min_pieces"
MAX_DRAFTS_SETTING = "cis.writing_memory.pref_max_drafts_per_run"
KIND = "preference_summary"
WRITERS = ("t2", "t9_blog", "t9_social")
MAX_EXAMPLES = 10
# S271: 400 -> 4096 (same reason as drafter.MAX_TOKENS: the judge route's reasoning model thinks inside the ceiling)
MAX_TOKENS = 4096
STATE_OFF = "needs_llm_path"
_SPECIFIC_RE = re.compile(r"\d|\[(?:N|PRICE|TIME|URL|NAME)\]")

SYSTEM_PROMPT = """You summarise how ONE travel brand edits the drafts a writer produced for it, as a short voice guide.

The examples show text the writer produced (BEFORE) and what the brand changed it to (AFTER). Specific facts are
masked: [NAME] = a place, operator or brand name, [N] = a number, [PRICE], [TIME], [URL].

Write at most 5 short sentences about TONE and FORM only: register, sentence length, person, rhythm, words the brand
cuts or avoids, formatting. Hard limits:
- Never tell the writer to add, mention, include, promise or highlight anything; never name a service, inclusion,
  place, time, price, number, discount or offer; no masked token.
- Plain English, imperative or descriptive ("Keep sentences short.", "Avoid exclamation marks.").
- match_phrases: 1 to 5 short phrases, exactly as they appear in the BEFORE texts, that the brand removed.
If the examples show no consistent voice preference, return summary "NONE" and match_phrases ["NONE"]."""

SUMMARY_SCHEMA = {
    "name": "preference_summary",
    "schema": {
        "type": "object",
        "additionalProperties": False,
        "required": ["summary", "match_phrases"],
        "properties": {"summary": {"type": "string"},
                       "match_phrases": {"type": "array", "items": {"type": "string"}}},
    },
}


def enabled() -> bool:
    """The administrator's switch (CIS 509; default off: no call)."""
    return bool(settings.get(ENABLED_SETTING))


def min_signals() -> int:
    return max(1 + cfg.PREDICT_MIN_EXPLAINED, int(settings.get(MIN_SIGNALS_SETTING)))


def min_pieces() -> int:
    return max(2, int(settings.get(MIN_PIECES_SETTING)))


def max_drafts() -> int:
    return max(1, int(settings.get(MAX_DRAFTS_SETTING)))


def state() -> dict:
    """What the admin pages show: the switch (and the key that turns it), the thresholds in force."""
    on = enabled()
    return {"enabled": on, "state": "ready" if on else STATE_OFF, "setting": ENABLED_SETTING,
            "min_signals": min_signals(), "min_pieces": min_pieces(), "max_drafts_per_run": max_drafts()}


@dataclass
class Group:
    tenant_id: str
    writer: str
    signals: list

    @property
    def cluster_key(self) -> str:
        return f"{self.writer}|pref:voice"

    def support(self) -> dict:
        return {"signals": len(self.signals), "pieces": len({s["source_id"] for s in self.signals}), "tenants": 0,
                "reviewers": 0}

    def channels(self) -> list[str]:
        return sorted({s["channel"] for s in self.signals if s.get("channel")})[:8]


def usable(s: dict) -> bool:
    """A signal the drafter may learn from: a tenant human edit with text that passed the fact filter."""
    return not (s.get("scope") != "tenant" or not s.get("tenant_id") or s.get("writer") not in WRITERS
                or s.get("fact_status") != "pass" or s.get("actor_type") not in ("admin", "tenant")
                or s.get("after_text") is None or not (s.get("before_text") or "").strip())


def build_groups(signals: Iterable[dict], *, need_signals: Optional[int] = None,
                 need_pieces: Optional[int] = None) -> list[Group]:
    """Usable signals per (tenant, writer), over the thresholds (the settings unless given). Never another tenant's
    signal in a group; deterministic order (tenant, writer, signal id)."""
    need_s = min_signals() if need_signals is None else need_signals
    need_p = min_pieces() if need_pieces is None else need_pieces
    by: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for s in signals:
        if usable(s):
            by[(s["tenant_id"], s["writer"])].append(s)
    out = []
    for (tid, writer), sigs in sorted(by.items()):
        sigs = sorted(sigs, key=lambda x: x["signal_id"])
        if len(sigs) >= need_s and len({x["source_id"] for x in sigs}) >= need_p:
            out.append(Group(tid, writer, sigs))
    return out


def eligibility(signals: Iterable[dict], tenant_id: str) -> dict[str, dict]:
    """Per writer of one tenant: its usable edits and pieces against the thresholds ($0; the Brand & voice tab)."""
    need_s, need_p = min_signals(), min_pieces()
    out = {w: {"signals": 0, "pieces": 0, "need_signals": need_s, "need_pieces": need_p, "eligible": False}
           for w in WRITERS}
    pieces: dict[str, set] = defaultdict(set)
    for s in signals:
        if usable(s) and str(s["tenant_id"]) == str(tenant_id):
            out[s["writer"]]["signals"] += 1
            pieces[s["writer"]].add(s["source_id"])
    for w, row in out.items():
        row["pieces"] = len(pieces[w])
        row["eligible"] = row["signals"] >= need_s and row["pieces"] >= need_p
    return out


def split(group: Group) -> tuple[list[dict], list[dict]]:
    """(shown, held out for PREDICT): always >= PREDICT_MIN_EXPLAINED held out."""
    n = len(group.signals)
    shown = max(1, min(MAX_EXAMPLES, n - cfg.PREDICT_MIN_EXPLAINED))
    return group.signals[:shown], group.signals[shown:]


def build_user_prompt(group: Group, shown: list[dict]) -> str:
    lines = [f"Writer: {group.writer} (channels: {', '.join(group.channels()) or 'any'}).", "", "Examples:"]
    for i, s in enumerate(shown, 1):
        before, after = excerpt(s.get("before_text"), s.get("after_text"))
        lines.append(f"{i}. BEFORE: {before or '(none)'}")
        lines.append(f"   AFTER: {after or '(cut)'}")
    return "\n".join(lines)


def parse_summary(content: str) -> dict:
    obj = json.loads(content)
    if not isinstance(obj, dict) or not isinstance(obj.get("summary"), str) or not obj["summary"].strip():
        raise ValueError("reply has no summary")
    phrases = obj.get("match_phrases")
    if not isinstance(phrases, list) or not all(isinstance(p, str) for p in phrases):
        raise ValueError("match_phrases is not a list of strings")
    return {"summary": " ".join(obj["summary"].split()),
            "match_phrases": [p.strip() for p in phrases if p.strip()][: cfg.MAX_MATCH_PHRASES]}


def unsourced_claim(summary: str) -> dict:
    """The WM-28 quarantine check: no promise word, no specific, no add-verb (see the module docstring)."""
    from services.writing_memory.fact_filter import added_promises
    found = [f"promise '{w}'" for w in added_promises("", summary or "")]
    found += [f"specific '{m}'" for m in sorted(set(_SPECIFIC_RE.findall(summary or "")))]
    adds = lint_mod.constraint_only(summary or "")
    if not adds["ok"]:
        found.append(adds["detail"])
    ok = not found
    return {"ok": ok, "detail": "; ".join(found[:3]), **({} if ok else {"quarantine": True})}


def lint_summary(summary: str, match_phrases: list[str], *, held_out: list[dict], other_names: Iterable[str]) -> dict:
    """Every check of a drafted summary; `ok` only when all pass, `quarantine` when unsourced_claim failed."""
    out = {
        "shape": lint_mod.shape(KIND, summary, None, match_phrases),
        "constraint_only": lint_mod.constraint_only(summary),
        "unsourced_claim": unsourced_claim(summary),
        "five_gram_overlap": lint_mod.five_gram_overlap([summary, *match_phrases], set(), other_names),
        "predict": lint_mod.predict(match_phrases, held_out),
    }
    out["ok"] = all(v["ok"] for v in out.values() if isinstance(v, dict))
    out["scope"] = "tenant"
    out["basis"] = "tenant_preference"
    if not out["unsourced_claim"]["ok"]:
        out["quarantine"] = True
    return out


def _generate_sync(user_prompt: str):
    from shared.llm_client.client import LLMClient
    from shared.llm_client.models import LLMRequest
    return LLMClient().generate(LLMRequest(system_prompt=SYSTEM_PROMPT, user_prompt=user_prompt, stage=cfg.MINE_STAGE,
                                           max_tokens=MAX_TOKENS, temperature=0.0, json_schema=SUMMARY_SCHEMA))


async def draft_summary(pool, *, user_prompt: str, cluster_key: str, tenant_id: str) -> tuple[dict, str, float]:
    """One judge-route call through the Model Gateway; its llm_call_log row (or billed_unusable row) is written before
    it returns / raises. (parsed reply, model, cost)."""
    from shared.llm_client.call_log import billed_fields, record_call_with_pool, record_unusable
    resp = await asyncio.to_thread(_generate_sync, user_prompt)
    signal = {"app": "cis", "issue": "AA-921", "cluster_key": cluster_key[:200], "kind": KIND}
    try:
        d = parse_summary(resp.content)
    except Exception as e:
        await record_unusable(resp, stage=cfg.MINE_STAGE, role=cfg.MINE_ROLE, error=e, quality_signal_extra=signal,
                              tenant_id=tenant_id)
        raise
    await record_call_with_pool(
        pool, stage=cfg.MINE_STAGE, role=cfg.MINE_ROLE, model=resp.model_used,
        tokens_in=getattr(resp, "input_tokens", None), tokens_out=getattr(resp, "output_tokens", None),
        cost_usd=resp.cost_usd, quality_signal={**signal, "json_parsed": True,
                                                "none": d["summary"].upper() == "NONE"},
        stop_reason=getattr(resp, "stop_reason", None), account=getattr(resp, "satellite_account", None),
        fallback_used=getattr(resp, "fallback_used", None), provider=getattr(resp, "provider", None),
        tenant_id=tenant_id, **billed_fields(resp))
    return d, resp.model_used, float(resp.cost_usd or 0.0)


_SIGNALS_SQL = """
    SELECT signal_id::text AS signal_id, writer, channel, scope, tenant_id::text AS tenant_id, before_text, after_text,
           actor_type, fact_status, source_id
      FROM shared.writing_signal
     WHERE scope = 'tenant' AND fact_status = 'pass' AND writer IN ('t2', 't9_blog', 't9_social')
       AND created_at >= now() - make_interval(days => $1)
       AND ($2::uuid IS NULL OR tenant_id = $2::uuid)
     ORDER BY signal_id
"""


async def tenant_signals(conn, tenant_id: str) -> list[dict]:
    """The usable-signal candidates of one tenant (explicit tenant filter: cis_app's policies are USING (true))."""
    return [dict(r) for r in await conn.fetch(_SIGNALS_SQL, cfg.SIGNAL_WINDOW_DAYS, str(tenant_id))]


async def admission(pool, tenant_id: Optional[str], writer: Optional[str]) -> tuple[Optional[dict], dict]:
    """May the admin queue a drafting run now? (refusal detail for a 409, or None; the payload keys to add). Off: the
    switch; AA-900 W0: no R1 record (the drafter is mining too); one tenant: some (asked) writer must be eligible."""
    if not enabled():
        return {"detail": f"Voice summary drafting is switched off (Platform > Settings: {ENABLED_SETTING})",
                "code": STATE_OFF}, {}
    from services.writing_memory import r1_gate
    if r1_gate.gate_on():
        async with pool.acquire() as conn:
            r1 = await r1_gate.records(conn)
        if not r1:
            return {"detail": r1_gate.detail("any writer", "Preference-summary drafting"), "code": r1_gate.CODE}, {}
    extra: dict = {"mode": KIND}
    if tenant_id:
        async with pool.acquire() as conn:
            elig = eligibility(await tenant_signals(conn, tenant_id), tenant_id)
        if not any(v["eligible"] for w, v in elig.items() if writer in (None, w)):
            return {"detail": "Not enough of this tenant's edits yet for a voice summary", "code": "not_eligible",
                    "eligibility": elig}, {}
        extra.update({"tenant_id": tenant_id, **({"writer": writer} if writer else {})})
    return None, extra


_SUMMARIES_SQL = """
    SELECT DISTINCT ON (writer) rule_id::text AS rule_id, writer, status, rule_text, lint, support_signals,
           support_pieces, drafted_by, approved_at, rejected_by, rejected_reason, created_at, updated_at
      FROM shared.writing_rule
     WHERE scope = 'tenant' AND tenant_id = $1::uuid AND kind = 'preference_summary'
     ORDER BY writer, (status IN ('active', 'approved', 'candidate')) DESC, created_at DESC
"""
_LINT_CHECKS = ("shape", "constraint_only", "unsourced_claim", "five_gram_overlap", "predict")


def summary_verdict(row: dict) -> dict:
    """One summary for the Brand & voice tab: text, status and, from its stored lint, whether it was quarantined
    (unsourced claim) and which checks failed (names and short details only)."""
    lint = row.get("lint")
    if isinstance(lint, str):
        try:
            lint = json.loads(lint)
        except ValueError:
            lint = {}
    lint = lint if isinstance(lint, dict) else {}
    failed = [{"check": c, "detail": str((lint.get(c) or {}).get("detail") or "")[:200]}
              for c in _LINT_CHECKS if isinstance(lint.get(c), dict) and lint[c].get("ok") is False]
    quarantined = bool(lint.get("quarantine")) and row.get("status") == "rejected"
    out = {k: v for k, v in row.items() if k != "lint"}
    return {**out, "shown_status": "quarantined" if quarantined else row.get("status"), "quarantined": quarantined,
            "lint_ok": bool(lint.get("ok")), "failed_checks": failed}


async def tenant_summaries(conn, tenant_id: str) -> list[dict]:
    """The newest preference summary per writer of one tenant (any status, open ones first), as summary_verdict."""
    return [summary_verdict(dict(r)) for r in await conn.fetch(_SUMMARIES_SQL, str(tenant_id))]


async def _preflight(pool, ctx, writer: Optional[str]) -> tuple[Optional[dict], Optional[dict]]:
    """(the $0 refusal of a run, or None; the R1 records when the freeze is on). A script's own pool reads the
    approved settings first. AA-900 W0 (ADR 0020, critic F4): the drafter is mining too; frozen at $0 until some writer
    has an R1 record, and it drafts only for writers that have one."""
    if pool is not None and ctx is None:
        await settings.ensure_fresh(pool)
    if not enabled():
        return {"ran": False, "mode": KIND, "state": STATE_OFF, "calls": 0, "cost_usd": 0.0}, None
    if writer is not None and writer not in WRITERS:
        raise ValueError(f"writer must be one of {list(WRITERS)}")
    from services.writing_memory import r1_gate
    if not r1_gate.gate_on():
        return None, None
    async with pool.acquire() as conn:
        r1 = await r1_gate.records(conn)
    if not r1:
        return {"ran": False, "mode": KIND, "state": r1_gate.CODE, "calls": 0, "cost_usd": 0.0,
                "refused": r1_gate.detail("any writer", "Preference-summary drafting")}, None
    return None, r1


async def run_preference(pool, ctx, *, max_calls: Optional[int] = None, tenant_id: Optional[str] = None,
                         writer: Optional[str] = None) -> dict:
    """One preference-summary run (the writing_memory_mine job with mode preference_summary). Off: no call, the
    `needs_llm_path` state. On: one draft per tenant and writer over threshold that has no open summary, linted and
    stored (candidate, or rejected by the lint with `quarantine` when it made a claim). `tenant_id` / `writer` narrow
    the run to one tenant (and one of its writers)."""
    refused, r1 = await _preflight(pool, ctx, writer)
    if refused:
        return refused
    max_calls = max_drafts() if max_calls is None else max_calls
    from shared.cost_guard import load_run_budget
    from services.writing_memory import rules as rules_mod
    from services.writing_memory.budget import load_month_budget
    from services.writing_memory.mining import _corpora

    async with pool.acquire() as conn:
        sigs = [dict(r) for r in await conn.fetch(_SIGNALS_SQL, cfg.SIGNAL_WINDOW_DAYS, tenant_id)]
        open_keys = await rules_mod.open_cluster_keys(conn)
        month = await load_month_budget(conn)
        _, names, missing = await _corpora(conn)
    run_budget = await load_run_budget(pool, "bedrock", cfg.MINE_STAGE, day_scope="kind")
    groups = [g for g in build_groups(sigs) if writer is None or g.writer == writer]
    result: dict = {"ran": True, "mode": KIND, "state": "ready", "groups": len(groups), "skipped_open": 0,
                    "tenant_id": tenant_id, "writer": writer, "max_calls": max_calls,
                    "candidates": 0, "quarantined": 0, "lint_rejected": 0, "none": 0, "unusable": 0, "calls": 0,
                    "cost_usd": 0.0, "stopped": None, "rules": []}
    for g in groups:
        if r1 is not None and g.writer not in r1:
            result["skipped_no_r1"] = result.get("skipped_no_r1", 0) + 1
            continue
        if (g.writer, "tenant", g.tenant_id, g.cluster_key) in open_keys:
            result["skipped_open"] += 1
            continue
        if result["calls"] >= max_calls:
            result["stopped"] = "max_calls"
            break
        try:
            month.check(cfg.MINE_CALL_ESTIMATE_USD)
            run_budget.check(cfg.MINE_CALL_ESTIMATE_USD)
        except Exception as e:  # noqa: BLE001 — BudgetExceeded: stop cleanly
            result["stopped"] = f"budget: {e}"
            break
        shown, held = split(g)
        result["calls"] += 1
        try:
            d, model, cost = await draft_summary(pool, user_prompt=build_user_prompt(g, shown),
                                                 cluster_key=g.cluster_key, tenant_id=g.tenant_id)
        except Exception as e:  # noqa: BLE001 — one bad reply skips one group (its row is already logged)
            result["unusable"] += 1
            logger.warning("aa921_pref_draft_failed", writer=g.writer, error=f"{type(e).__name__}: {str(e)[:200]}")
            continue
        month.charge(cost)
        run_budget.charge(cost)
        result["cost_usd"] = round(result["cost_usd"] + cost, 6)
        if ctx is not None:     # the job's cost comes from the summary's llm_call_log row (AA-1051 follow-up)
            await ctx.progress(calls=result["calls"], cost_usd=result["cost_usd"])
        if d["summary"].upper() == "NONE":
            result["none"] += 1
            continue
        others = [n for t, v in names.items() if t != g.tenant_id for n in v]
        lint = lint_summary(d["summary"], d["match_phrases"], other_names=others,
                            held_out=[{"before_text": s.get("before_text"), "after_text": s.get("after_text")}
                                      for s in held])
        if "names" in missing or "forbidden" in missing:
            lint["five_gram_overlap"] = {"ok": False, "detail": "tenant names unavailable"}
            lint["ok"] = False
        async with pool.acquire() as conn:
            rid = await rules_mod.insert_candidate(
                conn, kind=KIND, scope="tenant", tenant_id=g.tenant_id, writer=g.writer, cluster_key=g.cluster_key,
                rule_text=d["summary"], match_phrases=d["match_phrases"], applies_to=g.channels(),
                signal_ids=[s["signal_id"] for s in g.signals], support=g.support(), lint=lint, drafted_by=model,
                mine_job_id=getattr(ctx, "job_id", None))
        if rid:
            key = "candidates" if lint["ok"] else ("quarantined" if lint.get("quarantine") else "lint_rejected")
            result[key] += 1
            result["rules"].append({"rule_id": rid, "writer": g.writer, "tenant_id": g.tenant_id, "ok": lint["ok"]})
    result["month"] = month.summary()
    result["run_budget"] = run_budget.summary()
    return result


__all__ = ["ENABLED_SETTING", "KIND", "MAX_DRAFTS_SETTING", "MIN_PIECES_SETTING", "MIN_SIGNALS_SETTING", "STATE_OFF",
           "SUMMARY_SCHEMA", "SYSTEM_PROMPT", "build_groups", "build_user_prompt", "draft_summary", "eligibility",
           "enabled", "lint_summary", "max_drafts", "min_pieces", "min_signals", "parse_summary", "run_preference",
           "split", "state", "tenant_signals", "unsourced_claim", "usable"]
