"""AA-921 WM-27 — the voice part of an R2 run of a tenant release: does the candidate write closer to what the tenant's
people actually publish, without copying its pinned examples? Pure functions, no DB, no model call.

The golden set holds, per tenant writer, items whose frozen output is the tenant's own hand edit (`post_edit`, fixture
`output_post_edit`): that text is the target. For each such item of a tenant release's run:

  candidate   the word edit distance of the candidate output to the human edit, normalised by the longer text
              (0 = the same words in the same order, 1 = nothing in common), lowercase word tokens, the first
              VOICE_MAX_WORDS words of each side;
  control     the same distance for the control: the item's stored control output when the run has one (the owner's
              active tenant release's eval output), else one extra write with the control view (the owner's active
              pointers, no candidate) made in the run under its eval label and its cap. That write is never stored as
              a result row (a control is regenerated only in a reverify run, CIS 284); the candidate row keeps the
              two numbers, the control text's sha256 and the write's own spend (`cost_usd`) in `details.voice`.
              The row's own `cost_usd` is the candidate's alone (it is set before the voice write): it feeds the
              ledger median behind every later R2 reservation (r2_w5.ITEM_COST_SAMPLES_SQL), one row = one write.
              No voice write for a candidate that hard-stopped (the run stops on it anyway): `control_source`
              `hard_stop`, unpaired.
  overlap     a target that shares a distinctive 6-word run with one of the release's pinned examples (the same
              check as the carry-over, eval_checks.exemplar_copies) is circular evidence: a low distance would come
              from the copied example, not from the voice. Such a record keeps `target_overlap` (the example ids)
              and is left out of the paired counts and means (`target_overlap` counts them).

The run's `details.voice` (voice_summary) counts the measured items, the paired ones (both numbers, no target overlap),
how many got closer / further, the two means over the paired items, the voice writes' spend and `carried_over`: the
candidates of the whole run that hold an `exemplar:<id>` QA trace (eval_checks.exemplar_copies, the n-gram check).
`result`:
  carried_over   at least one candidate copied a pinned example (whatever the distances say);
  not_measured   no paired item (no post_edit item planned, or every control write failed);
  lower          the candidate mean is below the control mean;
  not_lower      otherwise.
It is evidence for the WM-27 Done-when ("lower edit distance, 0 carried-over facts"), reported on the release's
evidence card; it never changes the run's verdict (n is 2 per tenant writer in the golden set).

Also here (S301): `calibration_scope_items`, the items the R2 judge calibration reads: the writer's items of EVERY
owner. A tenant release plans only its own tenant's items, but one tenant never holds MIN_KAPPA_PAIRS labelled items
(the golden set has 2 to 8 per tenant and writer), so an owner-only calibration refused every tenant release at $0.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import re
from typing import Any, Awaitable, Callable, Iterable, Optional

import structlog

logger = structlog.get_logger()

VOICE_MAX_WORDS = 1500  # technical-constant: bounds the pure-Python O(n*m) word edit distance; gates nothing
_WORD_RE = re.compile(r"[a-z0-9]+(?:'[a-z]+)?")
RESULTS = ("carried_over", "not_measured", "lower", "not_lower")


def voice_words(text: Optional[str]) -> list[str]:
    """Lowercase word tokens, the first VOICE_MAX_WORDS."""
    return _WORD_RE.findall((text or "").lower())[:VOICE_MAX_WORDS]


def word_edit_distance(a: list[str], b: list[str]) -> int:
    """Levenshtein distance over word tokens (insert, delete, substitute one word = 1)."""
    if a == b:
        return 0
    if not a or not b:
        return max(len(a), len(b))
    if len(a) < len(b):
        a, b = b, a
    prev = list(range(len(b) + 1))
    for i, wa in enumerate(a, 1):
        cur = [i]
        for j, wb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (wa != wb)))
        prev = cur
    return prev[-1]


def voice_distance(text: Optional[str], target: Optional[str]) -> Optional[float]:
    """The normalised word edit distance of `text` to `target` (0..1), None when either side has no word."""
    a, b = voice_words(text), voice_words(target)
    if not a or not b:
        return None
    return round(word_edit_distance(a, b) / max(len(a), len(b)), 4)


def carried_codes(qa_codes: Iterable[str]) -> list[str]:
    """The `exemplar:<id>` traces among a candidate's QA codes."""
    return sorted({c for c in qa_codes or () if isinstance(c, str) and c.startswith("exemplar:")})


def voice_summary(records: Iterable[dict], carried_over: int) -> dict:
    """The run's `details.voice` from the per-item records ({candidate, control, ...}) and its carry-over count."""
    records = [r for r in records if r]
    recs = [r for r in records if r.get("candidate") is not None]
    overlap = [r for r in recs if r.get("target_overlap")]
    paired = [r for r in recs if r.get("control") is not None and not r.get("target_overlap")]
    out: dict = {"items": len(recs), "paired": len(paired), "lower": 0, "higher": 0, "same": 0,
                 "candidate_mean": None, "control_mean": None, "carried_over": int(carried_over),
                 "target_overlap": len(overlap),
                 "cost_usd": round(sum(float(r.get("cost_usd") or 0.0) for r in records), 6)}
    for r in paired:
        key = "lower" if r["candidate"] < r["control"] else "higher" if r["candidate"] > r["control"] else "same"
        out[key] += 1
    if paired:
        out["candidate_mean"] = round(sum(r["candidate"] for r in paired) / len(paired), 4)
        out["control_mean"] = round(sum(r["control"] for r in paired) / len(paired), 4)
    if carried_over:
        out["result"] = "carried_over"
    elif not paired:
        out["result"] = "not_measured"
    else:
        out["result"] = "lower" if out["candidate_mean"] < out["control_mean"] else "not_lower"
    return out


def summary_view(voice: Any) -> dict:
    """The whitelisted part of a run's `details.voice` for the admin page ({"voice": {...}} or {}): the result word
    and the counts / means only (never a sha or a text)."""
    if not isinstance(voice, dict) or voice.get("result") not in RESULTS:
        return {}
    keep = ("items", "paired", "lower", "higher", "same", "candidate_mean", "control_mean", "carried_over",
            "target_overlap")
    return {"voice": {"result": voice["result"], **{k: voice[k] for k in keep
                                                     if isinstance(voice.get(k), (int, float))
                                                     and not isinstance(voice.get(k), bool)}}}


async def calibration_scope_items(store: Any, set_id: str, writer: str, owner_tenant: Optional[str],
                                  items: list[dict]) -> list[dict]:
    """The items the R2 judge calibration reads: a platform run's `items` (already every owner); for a tenant
    release's run its own items plus the writer's items of the other owners (judged only: never a candidate, never a
    control, each result row keeps its own item's tenant id)."""
    if not owner_tenant:
        return items
    seen = {it["item_id"] for it in items}
    return list(items) + [it for it in await store.items(set_id, writer, None) if it["item_id"] not in seen]


def voice_on(release: Optional[dict], seed_fault: Optional[str] = None) -> bool:
    """Voice is measured in the run of a tenant release (never a seeded-fault run)."""
    return bool(release) and release.get("scope") == "tenant" and not seed_fault


def voice_items(planned: list[dict], release: Optional[dict], seed_fault: Optional[str] = None) -> int:
    """The planned post_edit items of a tenant release's run (each may cost one extra control write: the DRY RUN)."""
    if not voice_on(release, seed_fault):
        return 0
    return sum(1 for it in planned if it.get("post_edit") and not it.get("trap"))


def _sha(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()


class VoiceProbe:
    """The voice part of one R2 run. `views_for(tenant)` -> (control view, candidate view) and `writer_fn` are the
    run's own; `stop` is the run's stop exception (a refused reservation leaves the item unpaired, never stops);
    `spent()` is the run's logged spend (a voice write's own cost); `exemplars` the pinned (id, masked text)."""

    def __init__(self, release: Optional[dict], seed_fault: Optional[str], writer: str, writer_fn: Callable,
                 shared_inputs: Any, views_for: Callable[[Optional[str]], Awaitable[tuple]], stop: type,
                 spent: Optional[Callable[[], Awaitable[float]]] = None,
                 exemplars: Iterable[tuple[str, str]] = ()):
        self.on = voice_on(release, seed_fault)
        self.writer, self.writer_fn, self.shared_inputs, self.views_for, self.stop = (
            writer, writer_fn, shared_inputs, views_for, stop)
        self.spent, self.exemplars = spent, [e for e in exemplars or () if e and e[1]]
        self.records: list[dict] = []
        self.carried = 0

    async def observe(self, item: dict, row: dict, controls: dict, reserve: Callable[[], Awaitable[None]], *,
                      stored: Optional[dict] = None, hard_stop: bool = False) -> None:
        """After a candidate row is built and costed, before it is stored: count a carried-over example; on a
        post_edit item add the voice record to the row's details. The control is the run's re-judged one, else the
        item's stored release output (`stored`, also when its re-judge failed), else one voice write (never after a
        hard stop)."""
        if not self.on or row.get("verdict") == "error" or not row.get("output"):
            return
        if carried_codes(row["details"].get("qa_artefacts") or ()):
            self.carried += 1
        if item.get("post_edit") and not item.get("trap"):
            ctl = (controls.get(item["item_id"]) or {}).get("output")
            row["details"]["voice"] = await self.record(item, row["output"], ctl if ctl is not None else stored,
                                                        reserve, hard_stop=hard_stop)

    async def _spent(self) -> float:
        return float(await self.spent()) if self.spent else 0.0

    async def _control(self, item: dict, reserve) -> tuple[Optional[dict], str]:
        try:
            await reserve()
            control_view, _ = await self.views_for(item.get("tenant_id"))
            out = await self.writer_fn(self.writer, item["input"], view=control_view, shared_inputs=self.shared_inputs)
            return out, "voice_write"
        except self.stop:
            return None, "budget"
        except Exception as e:  # noqa: BLE001 — a failed voice write leaves the item unpaired, never a verdict
            logger.warning("aa921_r2_voice_control_failed", item_id=item.get("item_id"),
                           error=f"{type(e).__name__}: {str(e)[:200]}")
            return None, "error"

    async def record(self, item: dict, output: dict, stored: Optional[dict], reserve, *, hard_stop: bool = False
                     ) -> dict:
        from services.writing_memory.eval_checks import exemplar_copies, flatten_text
        target = flatten_text(item.get("control_output") or {})
        cost = None
        if stored is not None:
            ctl, source = stored, "stored"
        elif hard_stop:
            ctl, source = None, "hard_stop"
        else:
            before = await self._spent()
            ctl, source = await self._control(item, reserve)
            cost = round(max(await self._spent() - before, 0.0), 6)
        cand_d = await asyncio.to_thread(voice_distance, flatten_text(output), target)
        ctl_d = await asyncio.to_thread(voice_distance, flatten_text(ctl), target) if ctl is not None else None
        overlap = [c.split(":", 1)[1] for c in await asyncio.to_thread(exemplar_copies, target, self.exemplars)]
        rec = {"target": "post_edit", "candidate": cand_d, "control": ctl_d, "control_source": source,
               "control_sha256": _sha(ctl) if ctl is not None else None, "cost_usd": cost,
               "target_overlap": overlap or None}
        self.records.append(rec)
        return rec

    def attach(self, details: dict) -> None:
        """The run's `details.voice` (only for a tenant release's run)."""
        if self.on:
            details["voice"] = voice_summary(self.records, self.carried)


__all__ = ["RESULTS", "VOICE_MAX_WORDS", "VoiceProbe", "calibration_scope_items", "carried_codes", "summary_view",
           "voice_distance", "voice_items", "voice_on", "voice_summary", "voice_words", "word_edit_distance"]
