"""AA-691 (A1-1) — grounding of S1 master content against the raw source tour.

A1 had no check that the rewrite is supported by the source (apart from brand_audit's meal/time
regex), and T3 only compares a tenant rewrite with master content, so a fact invented here reached
every tenant. Two signals, per sentence of the narrative fields:

1. **Deterministic** — `find_novel_numeric_claims` (the check T3 already uses): a number the source
   never states → `UNSUPPORTED_NUMBER`, unless Jev confidently says the sentence is supported
   (a unit conversion or a sum is not a fabrication).
2. **Jev** — the Noul `a1_claim_supported` per sentence. A confident no (reject zone, enforce
   mode only) → `UNSUPPORTED_CLAIM`. Shadow/grey verdicts only log (and show as soft notes).

Violations are quoted to flag_fix with the source; revalidate re-checks them after the repair and
sends anything still unsupported to manual_check (ADR 0007: block unpublished content, never delete).
Only A1 runs this — a T2 tenant rewrite is grounded against master content by T3.

AA-756 (grounding token trim): `a1_claim_supported` was 80% of Jev spend because every sentence was
sent with the WHOLE tour source (avg 2,408 input tokens). An itinerary sentence is now asked against
a per-unit source (`unit_source`) — a compact header + its own day's source + the neighbouring days
+ inclusions/exclusions — not the whole tour (measured −62% source chars on 50 real India tours).
Every unit with ≥ MIN_WORDS words is still asked: a keyword "skip" rule missed exactly the tour
promises the policy forbids (background about a named place is allowed, a promise the source never
states is not), so there is no skip. The numeric deterministic check still runs against the FULL
source (unchanged).
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import re
from typing import Any, Optional

import structlog

from services.acp_shared.grounding import find_novel_numeric_claims
from services.ai_safety import prompt_fence as _pf  # AA-1167: the SOURCE of the sentence repair as fenced data

logger = structlog.get_logger()

STAGE = "s1_grounding"
QUESTION = "a1_claim_supported"
# AA-756 (S224): asked in the same Jev call as QUESTION, shadow only. a1_claim_supported mixes
# allowed place background (type A) with forbidden tour promises (type B, writer rule 6); this one
# isolates B so the writer policy (#629) can be measured. Same state, so it adds only its wording.
PROMISE_QUESTION = "a1_promise_unsupported"
GROUNDED_FIELDS = ("subtitle", "summary", "highlights", "itineraries")
SOURCE_FIELDS = ("name", "subtitle", "summary", "description", "highlights", "itineraries",
                 "country", "duration", "price", "inclusions", "exclusions")
MIN_WORDS = 4                 # shorter units ("Day 3 — Paro") carry no checkable claim
CONCURRENCY = 4
POOL_SIZE = 2                 # _decide holds one connection at a time; 2 is plenty for 4 in flight

# Same sentence boundary T3 uses (tenant_pipeline._SENT_SPLIT_RE).
_SENT_SPLIT_RE = re.compile(r"(?<=[.!?])\s+(?=[A-Z\"'‘’“”])")
_DAY_TITLE_RE = re.compile(r"^\s*Day\s+\d+\s*[—–-]")
# Day number off a generated itinerary title line ("Day 3 — Paro to Thimphu") — maps a rewritten
# day to its source day for unit_source. Only the leading "Day N" of a title line is read.
_GEN_DAY_NUM_RE = re.compile(r"^\s*Day\s+(\d+)\b")


def _as_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, list):
        return "\n".join(_as_text(v) for v in value)
    if isinstance(value, dict):
        return "\n".join(f"{k}: {_as_text(v)}" for k, v in value.items())
    return str(value)


_GLUED_RE = re.compile(r"(?<=[A-Za-z])(?=\d)")
_DURATION_RE = re.compile(
    r"(?<![\w.])(\d+(?:\.\d+)?)\s*(?:h|hr|hrs|hour|hours)\b\.?(?:\s*(\d{1,2})\s*(?:m|min|mins|minutes)\b)?",
    re.IGNORECASE)
_MINUTES_RE = re.compile(r"(?<![\w.])(\d+)\s*(?:m|min|mins|minutes)\b", re.IGNORECASE)
_CLOCK_RE = re.compile(r"(?<![\w.])(\d{1,2})[.:](\d{2})(?!\d)")


def _fmt(x: float) -> str:
    return f"{x:g}"


def source_number_parts(tour: dict) -> list[str]:
    """What the numeric check compares against: the raw source fields, with numbers glued to letters
    split off ("3h260km" → "3h 260km", which the check's regex otherwise cannot see), plus the
    figures a faithful rewrite derives from them — a travel time in other units ("1h30m" → 90
    minutes / 1.5 hours; "90 min" → 1.5 hours) and a clock time's parts ("12.30" → 12, 30).
    Measured in the S204 calibration: these formats were 5 of the 7 false numeric hits in 60."""
    parts = [_GLUED_RE.sub(" ", _as_text(tour.get(f))) for f in SOURCE_FIELDS]
    text = "\n".join(parts)
    derived: set[str] = set()
    for m in _DURATION_RE.finditer(text):
        hours = float(m.group(1)) + (int(m.group(2)) / 60 if m.group(2) else 0)
        derived.update({_fmt(hours), _fmt(hours * 60)})
    for m in _MINUTES_RE.finditer(text):
        minutes = int(m.group(1))
        derived.add(_fmt(minutes / 60))
    for m in _CLOCK_RE.finditer(text):
        derived.update({str(int(m.group(1))), m.group(2)})
    return parts + [" ".join(sorted(derived))]


def source_text(tour: dict) -> str:
    """The raw source the writer was given, as one labelled text (what Jev reads)."""
    parts = []
    for f in SOURCE_FIELDS:
        text = _as_text(tour.get(f)).strip()
        if text:
            parts.append(f"{f.upper()}:\n{text}")
    return "\n\n".join(parts)


def sentence_units(generated: dict) -> list[dict]:
    """Checkable units of the narrative fields: {field, sentence, day}. Highlights are one unit per
    item; itinerary day-title lines ("Day 3 — Paro to Thimphu") are skipped, their bodies are split
    and each sentence carries the ``day`` number of the title it falls under (None for
    subtitle/summary/highlights and for itinerary text before any day title). The day number lets
    ``unit_source`` send only that day's source (AA-756)."""
    units: list[dict] = []
    for field in GROUNDED_FIELDS:
        value = generated.get(field)
        if not value:
            continue
        if field == "highlights" and isinstance(value, list):
            for v in value:
                s = str(v).strip()
                if len(s.split()) >= MIN_WORDS:
                    units.append({"field": field, "sentence": s, "day": None})
            continue
        if field == "itineraries":
            day: Optional[int] = None
            for ln in _as_text(value).splitlines():
                if not ln.strip():
                    continue
                m = _GEN_DAY_NUM_RE.match(ln)
                if m:                                   # a "Day N" title line sets the current day
                    day = int(m.group(1))
                    if _DAY_TITLE_RE.match(ln):         # a title line itself carries no claim
                        continue
                for c in _SENT_SPLIT_RE.split(ln):
                    s = c.strip()
                    if len(s.split()) >= MIN_WORDS:
                        units.append({"field": field, "sentence": s, "day": day})
            continue
        for c in _SENT_SPLIT_RE.split(_as_text(value)):
            s = c.strip()
            if len(s.split()) >= MIN_WORDS:
                units.append({"field": field, "sentence": s, "day": None})
    return units


def _h(text: str, n: int) -> str:
    return hashlib.md5(text.encode("utf-8")).hexdigest()[:n]


def subject_key(source: str, sentence: str) -> str:
    """Stable per (source, sentence): an unchanged sentence re-checked after flag_fix hits the
    Verdict cache instead of paying again."""
    return f"claim:{_h(source, 10)}:{_h(sentence, 12)}"


_HEADER_FIELDS = (("name", "NAME"), ("country", "COUNTRY"), ("duration", "DURATION"))


def _tour_header(tour: dict) -> str:
    """Compact header for a per-unit source: NAME / COUNTRY / DURATION only."""
    parts = []
    for key, label in _HEADER_FIELDS:
        text = _as_text(tour.get(key)).strip()
        if text:
            parts.append(f"{label}: {text}")
    return "\n".join(parts)


def _source_days(tour: dict) -> tuple[dict[int, str], bool]:
    """Source itinerary split by day, reusing prompts.parse_source_day_word_counts (the one day
    splitter — never a second one). Returns ({day_num: text}, used_fallback).

    AA-1428: the splitter keeps the LAST block of a repeated day, the writer v2 reads every block
    (day_parse.source_days), so a correct sentence from another block was judged unsupported. A day whose
    words differ between the two takes the writer's text; every other day keeps the splitter's exact
    string, which is in the subject_key of the verdicts and reviewer labels already logged."""
    from .day_parse import source_days
    from .prompts import parse_source_day_word_counts

    itineraries = _as_text(tour.get("itineraries"))
    parsed = parse_source_day_word_counts(itineraries, tour.get("duration") or "")
    day_text = dict(parsed["day_text"])
    if not parsed["used_fallback"]:
        for d in source_days(itineraries):
            words = d.text.split()
            if d.day in day_text and [w.casefold() for w in words] != day_text[d.day].casefold().split():
                day_text[d.day] = " ".join(words)
    return day_text, parsed["used_fallback"]


def unit_source(tour: dict, unit: dict, days: Optional[tuple[dict[int, str], bool]] = None) -> str:
    """AA-756: the source a single grounding unit is judged against, instead of the whole tour.

    For an ``itineraries`` sentence with a known day number, send a compact tour header
    (NAME / COUNTRY / DURATION), the source SUMMARY (S224: writers lift tour-wide details from it;
    a temple's altitude stated only there was flagged as unsupported), that day's own source text,
    the previous and next day's source text (a writer often moves a detail one day), and
    INCLUSIONS / EXCLUSIONS (meals, transport, services live there). If the source days cannot be
    split (parser fallback / even split) or the unit has no day number, fall back to the full
    ``source_text(tour)`` — never guess a slice.
    subtitle / summary / highlights always keep the full source.

    AA-845: ``days`` is ``_source_days(tour)`` computed once by a caller that builds many units of
    one tour (``review_units``); the result is the same string either way."""
    if unit.get("field") != "itineraries" or unit.get("day") is None:
        return source_text(tour)
    day_text, used_fallback = days if days is not None else _source_days(tour)
    day = unit["day"]
    if used_fallback or day not in day_text:
        return source_text(tour)
    parts = []
    header = _tour_header(tour)
    if header:
        parts.append(header)
    summary = _as_text(tour.get("summary")).strip()
    if summary:
        parts.append(f"SUMMARY:\n{summary}")
    for d in (day - 1, day, day + 1):
        text = (day_text.get(d) or "").strip()
        if text:
            parts.append(f"DAY {d}:\n{text}")
    for f in ("inclusions", "exclusions"):
        text = _as_text(tour.get(f)).strip()
        if text:
            parts.append(f"{f.upper()}:\n{text}")
    return "\n\n".join(parts)


def classify(units: list[dict], numeric: dict[int, list[str]], verdicts: dict[int, Any]) -> dict:
    """Merge the two signals. `numeric[i]` = novel numbers of unit i; `verdicts[i]` = its Jev Verdict
    (or None when Jev was not asked). Returns {violations, notes}.

    - novel number and Jev not confidently "supported" → UNSUPPORTED_NUMBER (the deterministic hit
      stands in shadow/grey/error: fail-closed on numbers, as T3 does today);
    - Jev confidently "not supported" (enforced reject) → UNSUPPORTED_CLAIM;
    - a logged-only low probability (shadow or grey) → a soft note for the reviewer."""
    violations, notes = [], []
    for i, u in enumerate(units):
        v = verdicts.get(i)
        p = getattr(v, "probability", None)
        enforced = bool(v is not None and getattr(v, "enforced", False))
        zone = getattr(v, "zone", None)
        base = {"field": u["field"], "sentence": u["sentence"], "p": p}
        if numeric.get(i) and not (enforced and zone == "accept"):
            violations.append({**base, "code": "UNSUPPORTED_NUMBER", "novel_numbers": numeric[i]})
        elif enforced and zone == "reject":
            violations.append({**base, "code": "UNSUPPORTED_CLAIM"})
        elif v is not None and zone in ("reject", "grey") and p is not None and p < 0.5:
            notes.append({**base, "zone": zone, "mode": getattr(v, "mode", None)})
    return {"violations": violations, "notes": notes}


async def _judge_all(units: list[dict], sources: dict[int, str],
                     tenant_id: str | None = None) -> dict[int, Any]:
    """One Jev Noul per asked unit, CONCURRENCY in flight, over a small pool opened for this tour.
    ``sources[i]`` is the per-unit source for unit ``i`` (AA-756); a unit absent from ``sources``
    was skipped and is not asked. The subject_key uses that same per-unit source, so a verdict
    caches per unit."""
    import asyncpg
    from shared.llm_client.decide import decide
    from shared.pg_connection import StableSavepointConnection
    from shared.secrets import get_database_url
    pool = await asyncpg.create_pool(get_database_url(), ssl="require", connection_class=StableSavepointConnection,
                                     min_size=1, max_size=POOL_SIZE, server_settings={"application_name": "cis-job"})
    sem = asyncio.Semaphore(CONCURRENCY)

    async def one(i: int, u: dict, src: str):
        async with sem:
            d = await decide(STAGE, subject_key(src, u["sentence"]),
                             {"source": src, "sentence": u["sentence"]}, [QUESTION, PROMISE_QUESTION],
                             tenant_id=tenant_id, pool=pool)
            return i, d.verdicts.get(QUESTION)

    try:
        return dict(await asyncio.gather(*[one(i, units[i], src) for i, src in sources.items()]))
    finally:
        await pool.close()


def judge_units(units: list[dict], sources: dict[int, str], *,
                tenant_id: str | None = None) -> dict[int, Any]:
    """Sync entry for the S1 graph node (runs in LangGraph's worker thread). ``sources`` maps the
    index of each unit that should be asked to its per-unit source (AA-756). Fails open: on any
    error, or when called from a thread that already runs a loop, returns {} (no Jev signal) and the
    deterministic check still applies."""
    if not sources:
        return {}
    if not isinstance(sources, dict):
        # AA-741 pre-audit: a caller passing the whole source string (pre-#631 signature) used to
        # crash inside the pool and fail open silently ({} → no Jev signal, ever).
        raise TypeError("judge_units: sources must map unit index -> per-unit source")
    try:
        asyncio.get_running_loop()
        logger.warning("grounding_judge_on_event_loop")
        return {}
    except RuntimeError:
        pass
    try:
        return asyncio.run(_judge_all(units, sources, tenant_id))
    except Exception as exc:
        logger.warning("grounding_judge_failed", error=str(exc)[:200])
        return {}


def check_grounding(generated: dict, tour: dict, *, use_jev: bool = True) -> dict:
    """Run both signals over `generated`. Returns {violations, notes, units, jev_asked}. The numeric
    check stays on the FULL source (unchanged); Jev is asked per unit against its per-unit source
    (`unit_source`) — every unit with ≥ MIN_WORDS words is asked (AA-756: no skip rule; a keyword
    skip missed exactly the tour promises the policy forbids)."""
    tour = tour or {}
    units = sentence_units(generated or {})
    source_parts = source_number_parts(tour)
    numeric = {i: n for i, u in enumerate(units) if (n := find_novel_numeric_claims(u["sentence"], source_parts))}
    jev_errors: list[dict] = []
    no_source = False
    if use_jev and source_text(tour):
        sources = {i: unit_source(tour, u) for i, u in enumerate(units)}
        verdicts = judge_units(units, sources)
        # AA-925 degraded: an asked unit with no verdict (judge_units failed open → {}) or a zone=error
        # verdict (breaker open, outage, config error) is a Jev outage on that unit. zone=skipped (mode off,
        # tenant not allow-listed) is not.
        for i in sources:
            v = verdicts.get(i)
            if v is None or getattr(v, "zone", None) == "error":
                jev_errors.append({"unit": i, "mode": getattr(v, "mode", None) if v is not None else None})
    else:
        verdicts = {}
        no_source = bool(use_jev and units)
    out = classify(units, numeric, verdicts)
    out["units"] = len(units)
    out["jev_asked"] = len(verdicts)
    out["jev_errors"] = jev_errors
    out["no_source"] = no_source
    return out


def degraded_entries(res: Optional[dict]) -> list[dict]:
    """AA-925 — the `degraded` entries (services/quality/degraded.py) of one check_grounding result: the Jev
    outages per severity and `grounding_no_source`. Replaced, not summed, on each re-check (the latest
    content's check is what holds)."""
    from services.quality import degraded

    if not res:
        return []
    out = degraded.jev_entries(res.get("jev_errors") or [], detail="a1_claim_supported")
    if res.get("no_source"):
        out.append({"name": degraded.GROUNDING_NO_SOURCE, "count": 1, "detail": "no source text"})
    return out


REPAIR_SYSTEM = """You are Adventure Asia's fact editor. A writer rewrote a tour from a SOURCE and added
details the source does not give. Rewrite each numbered sentence so it keeps its place in the text
and its tone, but states only what the SOURCE states. Drop the unsupported detail (a figure, height,
distance, date, size, service, place or claim); never replace it with another invented one. If
nothing in the sentence is supported, return an empty string. Return strict JSON only."""


# AA-1078: quality_signal.task of the sentence repair (stage s1_flag_fix / t2_flag_fix share it with the field fix).
REPAIR_TASK = "sentence_repair"
REPAIR_RUN_KEYS = ("model_tier", "brand_forbidden_words", "prompt_fence")  # graph state keys of repair_and_recheck


def _repair_prompt(violations: list[dict], source: str, forbidden) -> str:
    listed = "\n".join(
        f'{i}. [{v["field"]}] {json.dumps(v["sentence"])}'
        + (f' (unsupported figures: {", ".join(v["novel_numbers"])})' if v.get("novel_numbers") else "")
        # AA-800 (T3 only; A1 violations never carry it, so A1's prompt is unchanged)
        + (f' (unsupported service claim: {", ".join(v["unsupported_claims"])})' if v.get("unsupported_claims")
           else "")
        for i, v in enumerate(violations, start=1)
    )
    return (f"SOURCE (the only facts you may state):\n{source}\n\nSENTENCES TO CORRECT:\n{listed}\n\n"
            + (f"Never use these words: {', '.join(sorted(forbidden))}.\n" if forbidden else "")
            + 'Return JSON mapping each number to its corrected sentence, e.g. {"1": "...", "2": ""}.')


def apply_replacements(generated: dict, violations: list[dict], replacements: dict, source_parts: list[str],
                       forbidden, *, still_unsupported=None) -> tuple[dict, list[str]]:
    """Put each accepted replacement in place of its exact sentence. A replacement is refused (the
    original kept) when it still carries a novel number or adds a forbidden word. An empty
    replacement deletes the sentence; a highlight is only deleted while 3+ remain. Returns
    (new_generated, fields_changed).

    AA-793: `still_unsupported(sentence) -> bool` replaces the default novel-number test (against
    `source_parts`) — T3 passes its own check so a kept background year is not a refusal."""
    from .forbidden_words import forbidden_in

    if still_unsupported is None:
        def still_unsupported(sentence: str) -> bool:
            return bool(find_novel_numeric_claims(sentence, source_parts))
    out = dict(generated)
    changed: set[str] = set()
    for i, v in enumerate(violations, start=1):
        new = replacements.get(str(i))
        if new is None:
            continue
        new = str(new).strip()
        old, field = v["sentence"], v["field"]
        adds_forbidden = forbidden_in(new, forbidden) - forbidden_in(old, forbidden)
        if new and (still_unsupported(new) or adds_forbidden):
            continue
        value = out.get(field)
        if field == "highlights" and isinstance(value, list):
            items = [str(x) for x in value]
            if old not in items or (not new and len(items) <= 3):
                continue
            out[field] = [x for x in items if x != old] if not new else [new if x == old else x for x in items]
        elif isinstance(value, str) and old in value:
            if new:
                out[field] = value.replace(old, new, 1)
            else:
                out[field] = re.sub(r"[ \t]*" + re.escape(old) + r"[ \t]*", " ", value, count=1)
            out[field] = re.sub(r"  +", " ", out[field]).strip() if field != "itineraries" else out[field]
        else:
            continue
        changed.add(field)
    return out, sorted(changed)


def repair(generated: dict, violations: list[dict], tour: dict, *, model_tier=None, forbidden=(),
           stage: str = "s1_flag_fix", tenant_id: Optional[str] = None, system_prompt: str = REPAIR_SYSTEM,
           still_unsupported=None, fence: Optional[bool] = None) -> dict:
    """One writer call that rewrites only the violating sentences (stage s1_flag_fix). Never raises:
    returns {generated, fields, cost_usd, error}.

    AA-793: T3 reuses it for a tenant rewrite with stage ``t2_flag_fix``, the tenant's id (cost is logged to the
    tenant), a brand-neutral fact-editor prompt and T3's own unsupported-number test. The defaults keep A1's call
    byte-identical. AA-1167: ``fence`` (None = the setting) fences the SOURCE, never the sentences."""
    from json_repair import repair_json
    from shared.llm_client.call_log import bind_task, billed_fields, record_call_sync, record_unusable_sync
    from shared.llm_client.client import LLMClient
    from shared.llm_client.models import LLMRequest

    source, parts, on = source_text(tour), source_number_parts(tour), _pf.enabled(fence)
    resp, logged = None, False  # AA-927
    try:
        with bind_task(REPAIR_TASK):     # AA-1078: the gateway's own rows of this call carry the task too
            resp = LLMClient().generate(LLMRequest(
                system_prompt=system_prompt + _pf.system_rule(on), model_tier=model_tier, stage=stage, max_tokens=4096,
                user_prompt=_repair_prompt(violations, _pf.fence("source", source, on=on), forbidden)))
        raw = resp.content.strip()
        if raw.startswith("```"):
            raw = raw.split("```")[1]
            raw = raw[4:] if raw.startswith("json") else raw
        try:
            replacements = json.loads(raw)
        except json.JSONDecodeError:
            replacements = repair_json(raw, return_objects=True)
        replacements = replacements if isinstance(replacements, dict) else {}
        new_generated, fields = apply_replacements(generated, violations, replacements, parts, forbidden,
                                                   still_unsupported=still_unsupported)
        record_call_sync(
            stage=stage, role="writer", model=resp.model_used,
            tokens_in=getattr(resp, "input_tokens", None), tokens_out=getattr(resp, "output_tokens", None),
            cost_usd=resp.cost_usd, **({"tenant_id": tenant_id} if tenant_id else {}),
            quality_signal={"source": "grounding_repair", "sentences": len(violations), "fields_changed": fields,
                            "task": REPAIR_TASK},
            stop_reason=getattr(resp, "stop_reason", None),
            account=getattr(resp, "satellite_account", None),
            fallback_used=getattr(resp, "fallback_used", None), **billed_fields(resp),
        )
        logged = True
        return {"generated": new_generated, "fields": fields, "cost_usd": resp.cost_usd, "error": ""}
    except Exception as exc:
        logger.warning("grounding_repair_failed", error=str(exc)[:200])
        if not logged:  # AA-927: billed, then applying the reply raised
            record_unusable_sync(resp, stage=stage, role="writer", error=exc,
                                 quality_signal_extra={"task": REPAIR_TASK},
                                 **({"tenant_id": tenant_id} if tenant_id else {}))
        return {"generated": generated, "fields": [], "cost_usd": 0.0, "error": str(exc)[:200]}


def _codes(violations: list[dict]) -> list[str]:
    return list(dict.fromkeys(v["code"] for v in violations))


def repair_and_recheck(generated: dict, violations: list[dict], tour: dict, *, model_tier=None,
                       brand_forbidden_words=None, prompt_fence: Optional[bool] = None) -> dict:
    """One sentence repair against the source, then a re-check. Returns {generated, violations,
    notes, fields, cost_usd}; `generated` is unchanged when the repair changed nothing."""
    from .forbidden_words import all_forbidden

    fixed = repair(generated, violations, tour, model_tier=model_tier,
                   forbidden=all_forbidden(brand_forbidden_words), fence=prompt_fence)
    if not fixed["fields"]:
        return {"generated": generated, "violations": violations, "notes": None, "fields": [],
                "cost_usd": fixed["cost_usd"], "check": None, "contract": None}
    # AA-925 repair contract: the sentence repair may only touch the fields it was asked to, add no number or
    # name the source and the field lack, cut no sentence short and break no bracket. A violating field keeps
    # its pre-repair text (its violation stays, so it goes to review as before).
    from services.quality import repair_contract
    flagged = {v["field"] for v in violations}
    repaired, contract = repair_contract.enforce_fields(generated, fixed["generated"], allowed=flagged,
                                                       source=source_text(tour))
    if not contract.ok:
        logger.warning("grounding_repair_contract_revert", fields=contract.fields(),
                       invariants=contract.invariants())
    kept = [f for f in fixed["fields"] if f not in contract.fields()]
    if not kept:
        return {"generated": generated, "violations": violations, "notes": None, "fields": [],
                "cost_usd": fixed["cost_usd"], "check": None, "contract": contract}
    res = check_grounding(repaired, tour)
    return {"generated": repaired, "violations": res["violations"], "notes": res["notes"],
            "fields": kept, "cost_usd": fixed["cost_usd"], "check": res, "contract": contract}


def _is_fact_line(line: str) -> bool:
    from .s1_train import _FACT_ONLY_LINE_RE
    return bool(_FACT_ONLY_LINE_RE.match(line))


def _day_prose_sentences(itin: str) -> dict:
    """{day number (None before any title): prose sentences} of an itinerary string. Title lines and fact lines
    ("Overnight: Velmora.") are not prose."""
    counts: dict = {}
    day = None
    for ln in itin.splitlines():
        m = _GEN_DAY_NUM_RE.match(ln)
        if m:
            day = int(m.group(1))
            if _DAY_TITLE_RE.match(ln):
                continue
        if not ln.strip() or _is_fact_line(ln):
            continue
        counts[day] = counts.get(day, 0) + len([s for s in _SENT_SPLIT_RE.split(ln) if s.strip()])
    return counts


def _cut_itinerary_sentence(itin: str, sentence: str, day) -> Optional[str]:
    """The itinerary without ``sentence`` (a prose sentence of ``day``), or None when it may not be cut: it sits in
    a title or fact line, it is not found under that day, or its day would keep no other prose sentence."""
    if _day_prose_sentences(itin).get(day, 0) <= 1:
        return None
    lines, cur = itin.splitlines(), None
    for i, ln in enumerate(lines):
        m = _GEN_DAY_NUM_RE.match(ln)
        if m:
            cur = int(m.group(1))
            if _DAY_TITLE_RE.match(ln):
                continue
        if cur != day or _is_fact_line(ln) or sentence not in ln:
            continue
        rest = " ".join(s.strip() for s in _SENT_SPLIT_RE.split(ln.replace(sentence, "", 1)) if s.strip())
        rest = re.sub(r"  +", " ", rest).strip()
        return "\n".join(lines[:i] + ([rest] if rest else []) + lines[i + 1:])
    return None


def _cut_text_sentence(text: str, sentence: str) -> Optional[str]:
    """A subtitle / summary without ``sentence``, or None when the field would keep no other sentence."""
    if sentence not in text:
        return None
    rest = re.sub(r"  +", " ", re.sub(r"[ \t]*" + re.escape(sentence) + r"[ \t]*", " ", text, count=1)).strip()
    return rest if re.search(r"[A-Za-z]", rest) else None


def cut_violations(generated: dict, violations: list[dict]) -> tuple[dict, list[str], list[dict]]:
    """AA-1049 W3 (S1 train, S277): the code stand-in of the grounding sentence repair (no model call). Each violating
    sentence is deleted when its field keeps the rest: a highlight while 3+ remain, an itinerary prose sentence while
    its day keeps another prose sentence (title and fact lines are never cut), a subtitle / summary sentence while the
    field keeps another one. Returns (new_generated, fields_changed, sentences_cut); a sentence that may not be cut
    stays (its violation goes to review as before)."""
    out = dict(generated)
    changed: set[str] = set()
    cut: list[dict] = []
    for v in violations:
        field, sentence = v.get("field"), str(v.get("sentence") or "")
        value = out.get(field)
        if not sentence or value is None:
            continue
        new = None
        if field == "highlights" and isinstance(value, list):
            items = [str(x) for x in value]
            if sentence in items and len(items) > 3:
                new = [x for x in items if x != sentence]
        elif field == "itineraries" and isinstance(value, str):
            new = _cut_itinerary_sentence(value, sentence, v.get("day"))
        elif field in GROUNDED_FIELDS and isinstance(value, str):
            new = _cut_text_sentence(value, sentence)
        if new is None:
            continue
        out[field] = new
        changed.add(field)
        cut.append({"field": field, "code": v.get("code"), "day": v.get("day")})
    return out, sorted(changed), cut


def cut_and_recheck(generated: dict, violations: list[dict], tour: dict) -> dict:
    """AA-1049 W3 (S1 train, S277): ``repair_and_recheck``'s shape with the sentence cut instead of the
    ``s1_flag_fix`` sentence repair: the cut (``cut_violations``), the repair contract over it, then a re-check
    (Jev answers the unchanged sentences from its Verdict cache). cost_usd is 0: no model call."""
    from services.quality import repair_contract

    new, fields, cut = cut_violations(generated, violations)
    if not fields:
        return {"generated": generated, "violations": violations, "notes": None, "fields": [], "cost_usd": 0.0,
                "check": None, "contract": None, "cut": []}
    flagged = {v["field"] for v in violations}
    repaired, contract = repair_contract.enforce_fields(generated, new, allowed=flagged, source=source_text(tour))
    kept = [f for f in fields if f not in contract.fields()]
    if not kept:
        return {"generated": generated, "violations": violations, "notes": None, "fields": [], "cost_usd": 0.0,
                "check": None, "contract": contract, "cut": []}
    res = check_grounding(repaired, tour)
    return {"generated": repaired, "violations": res["violations"], "notes": res["notes"], "fields": kept,
            "cost_usd": 0.0, "check": res, "contract": contract, "cut": [c for c in cut if c["field"] in kept]}


def grounding_node(state: dict) -> dict:
    """S1 graph node between brand_audit and flag_fix (A1 only): check, repair the violating
    sentences once, re-check. What is still unsupported stays in `grounding_violations` (and its
    codes in failure_codes); revalidate sends it to manual_check.

    AA-1049 W3 (S1 train, S277): with S1_CONTROL=contract on an A1 v2 draft the repair is the code cut
    (``cut_and_recheck``, route-table action ``cut``): the train's path makes no ``s1_flag_fix`` call."""
    from services.quality import degraded

    if state.get("is_tenant_rewrite"):
        return {**state, "grounding_ran": False}   # T3 checks a tenant rewrite: not a degraded path
    train_report = None
    try:
        generated, tour = state.get("generated", {}), state.get("tour", {})
        first = check_grounding(generated, tour)
        found = first["violations"]
        cost, fields, violations, notes = 0.0, [], found, first["notes"]
        last_check, contract = first, None
        if found:
            from . import s1_train
            if s1_train.active(state):
                rr = cut_and_recheck(generated, found, tour)
                train_report = {"found": len(found), "cut": rr["cut"], "left": len(rr["violations"])}
            else:
                rr = repair_and_recheck(generated, found, tour, **{k: state.get(k) for k in REPAIR_RUN_KEYS})
            generated, violations, fields, cost = rr["generated"], rr["violations"], rr["fields"], rr["cost_usd"]
            notes = rr["notes"] if rr["notes"] is not None else notes
            last_check, contract = rr.get("check") or first, rr.get("contract")
    except Exception as exc:                       # never break the rewrite
        logger.warning("grounding_node_failed", error=str(exc)[:200])
        # AA-925: grounding is a hard detector — an output it never checked is held, not passed.
        return {**state, "grounding_ran": False,
                "degraded": degraded.replace_detector(
                    state.get("degraded"), "grounding",
                    [{"name": degraded.GROUNDING_NOT_RUN, "count": 1, "detail": f"grounding_node: {exc}"}])}
    lst = degraded.replace_detector(state.get("degraded"), "grounding", degraded_entries(last_check))
    if contract is not None and not contract.ok:
        lst = degraded.add(lst, degraded.REPAIR_CONTRACT, detector="grounding_repair", count=len(contract.fields()),
                           detail=", ".join(contract.invariants()))
    logger.info("grounding_done", units=first["units"], jev_asked=first["jev_asked"], found=len(found),
                repaired_fields=fields, remaining=len(violations), notes=len(notes))
    extra = {}
    if train_report is not None:       # AA-1049 W3: the train's report (absent on main's path)
        from . import s1_train
        extra[s1_train.REPORT_KEY] = s1_train._report(state, "grounding", train_report)
    return {
        **state,
        **extra,
        "generated": generated,
        "cost_usd": state.get("cost_usd", 0) + cost,
        "failure_codes": list(dict.fromkeys((state.get("failure_codes") or []) + _codes(violations))),
        "grounding_ran": True,
        "grounding_found": found,
        "grounding_repaired_fields": fields,
        "grounding_violations": violations,
        "grounding_notes": notes,
        "degraded": lst,
    }


def regrounding(state: dict) -> Optional[dict]:
    """Re-check after flag_fix (revalidate). None when grounding did not run for this tour."""
    if not state.get("grounding_ran"):
        return None
    try:
        return check_grounding(state.get("generated", {}), state.get("tour", {}))
    except Exception as exc:
        logger.warning("regrounding_failed", error=str(exc)[:200])
        return None


# ── AA-845 — the a1_claim_supported ground-truth loop ──────────────────────────────────────────
# One builder for the units + subject keys of a stored master version, shared by the Review Queue
# approve hook, the reviewer's per-sentence label and the calibration sample, so all three stamp or
# read exactly the decision_log rows the S1 run wrote.

# decision_log.outcome `source` of a reviewer's per-sentence "unsupported" (truth=False).
REVIEW_UNSUPPORTED_SOURCE = "review_sentence_unsupported"
REVIEW_APPROVE_SOURCE = "review_approve"


def _json_list(value: Any) -> list:
    if isinstance(value, list):
        return value
    if isinstance(value, str) and value:
        try:
            parsed = json.loads(value)
        except ValueError:
            return []
        return parsed if isinstance(parsed, list) else []
    return []


def tour_from_row(row) -> dict:
    """The raw `tour` dict exactly as _execute_run_tour / s1_batch build it (SOURCE_FIELDS shape)
    from a row carrying raw_tours' src_* columns (src_highlights may arrive as a JSON string)."""
    return {
        "name":        row["src_name"],
        "subtitle":    row["src_subtitle"],
        "summary":     row["src_summary"],
        "description": row["src_description"],
        "highlights":  _json_list(row["src_highlights"]),
        "itineraries": row["src_itineraries"],
        "country":     row["country"],
        "duration":    row["duration"],
        "price":       row["price_raw"],
        "inclusions":  row["inclusions"],
        "exclusions":  row["exclusions"],
    }


def generated_from_row(row) -> dict:
    """The grounded fields of a stored generated_content row (aa_* columns), keyed like the S1
    graph's `generated` dict."""
    return {
        "subtitle":    row["aa_subtitle"],
        "summary":     row["aa_summary"],
        "highlights":  _json_list(row["aa_highlights"]),
        "itineraries": row["aa_itineraries"],
    }


def review_units(tour: dict, generated: dict) -> list[dict]:
    """sentence_units(generated), each with its ``subject_key`` (the key the grounding run asked Jev
    with: per-unit source + sentence) and ``index``. The source itinerary is split once per tour."""
    tour = tour or {}
    units = sentence_units(generated or {})
    if not units or not source_text(tour):
        return []
    days = _source_days(tour) if any(u["field"] == "itineraries" and u["day"] is not None
                                     for u in units) else None
    out = []
    for i, u in enumerate(units):
        out.append({**u, "index": i, "subject_key": subject_key(unit_source(tour, u, days), u["sentence"])})
    return out


# The verdict is the newest row of each (subject, question); the label is the newest row that HAS an
# outcome. A label belongs to the sentence: a later S1 run that asks Jev again (cache hit or not) logs
# a fresh row with outcome NULL, and that row must not hide the reviewer's mark.
_LATEST_VERDICTS_SQL = """
    SELECT v.subject_key, v.question_key, v.zone, v.mode, v.probability, v.created_at, o.outcome
      FROM (
        SELECT DISTINCT ON (subject_key, question_key)
               subject_key, question_key, zone, mode, probability::float AS probability, created_at
          FROM shared.decision_log
         WHERE question_key = ANY($1::text[]) AND subject_key = ANY($2::text[])
         ORDER BY subject_key, question_key, created_at DESC, id DESC
      ) v
      LEFT JOIN LATERAL (
        SELECT k.outcome
          FROM shared.decision_log k
         WHERE k.subject_key = v.subject_key AND k.question_key = v.question_key
           AND k.outcome IS NOT NULL
         ORDER BY k.created_at DESC, k.id DESC
         LIMIT 1
      ) o ON true
"""


def parse_outcome(raw: Any) -> Optional[dict]:
    """decision_log.outcome (TEXT holding a JSON object) → dict, or None."""
    if raw is None:
        return None
    if isinstance(raw, dict):
        return raw
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        return None
    return parsed if isinstance(parsed, dict) else None


async def latest_verdicts(conn_or_pool, subject_keys: list[str],
                          questions: tuple[str, ...] = (QUESTION,)) -> dict[tuple[str, str], dict]:
    """{(question_key, subject_key): latest logged verdict} for the given keys. Read-only; no Jev."""
    keys = sorted({k for k in subject_keys if k})
    if not keys:
        return {}
    rows = await conn_or_pool.fetch(_LATEST_VERDICTS_SQL, list(questions), keys)
    out = {}
    for r in rows:
        d = dict(r)
        d["outcome"] = parse_outcome(d.get("outcome"))
        out[(d["question_key"], d["subject_key"])] = d
    return out


async def record_rejected_outcome(conn_or_pool, subject_key_: str, *, ref: Optional[str] = None,
                                  by: Optional[str] = None) -> int:
    """AA-845 — a reviewer marked ONE sentence "unsupported": stamp `a1_claim_supported` truth=False on
    that sentence's decision_log rows. A Review reject scores the whole version and writes nothing
    (S245 scope change: it would mislabel every supported sentence of a rejected version).
    Best-effort: returns rows updated, never raises."""
    from shared.llm_client.decide import record_outcome

    return await record_outcome(conn_or_pool, QUESTION, subject_key_, truth=False,
                                source=REVIEW_UNSUPPORTED_SOURCE, ref=ref, by=by)


async def clear_rejected_outcome(conn_or_pool, subject_key_: str) -> int:
    """AA-845 — undo a reviewer's "unsupported" on one sentence (only that source's label)."""
    from shared.llm_client.decide import clear_outcome

    return await clear_outcome(conn_or_pool, QUESTION, subject_key_, REVIEW_UNSUPPORTED_SOURCE)


async def record_approved_outcome(conn_or_pool, tour: dict, generated: dict) -> int:
    """AA-756 — a human approved this master version in the Review Queue, so every grounded sentence
    is now known-supported truth. Stamp `a1_claim_supported` truth=True on each sentence unit's
    decision_log rows, keyed by the SAME subject_key the S1 run used.

    `tour` is the raw source dict (the SOURCE_FIELDS shape built in _execute_run_tour); `generated`
    is the approved version's grounded fields (keys subtitle/summary/highlights/itineraries). Uses
    the SAME per-unit source (`unit_source`) + `subject_key` as the grounding run (AA-756), so an
    approved sentence maps to exactly the row Jev wrote. Best-effort: never raises, returns rows
    updated.

    AA-845: a sentence a reviewer marked "unsupported" keeps its truth=False (keep_sources)."""
    from shared.llm_client.decide import record_outcome

    try:
        units = review_units(tour, generated)
    except Exception as exc:
        logger.warning("record_approved_outcome_build_failed", error=str(exc)[:200])
        return 0
    if not units:
        return 0
    updated = 0
    for u in units:
        updated += await record_outcome(
            conn_or_pool, QUESTION, u["subject_key"], truth=True, source=REVIEW_APPROVE_SOURCE,
            keep_sources=(REVIEW_UNSUPPORTED_SOURCE,))
    logger.info("record_approved_outcome", units=len(units), rows_updated=updated)
    return updated
