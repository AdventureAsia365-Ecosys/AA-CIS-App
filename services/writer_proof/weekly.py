"""AA-1281 (S306; root ecosystem audit section 7.1, risk 9) — the weekly golden-subset eval: the plan, the ISO week,
the non-inferiority report of one writer against its stored baseline and the admin read. The runner (the paid part:
the writers and the judge through the Model Gateway) is weekly_runner.py; the job kind golden_weekly_eval is
services/jobs/golden_weekly_job.py.

Why. The W5 writer proofs (services/writer_proof, AA-1051) measured each writer once on a fixed GATE sample. Nothing
measured the current writers again, so a writer that starts to invent facts was only seen in production. Once per ISO
week the job regenerates a few FIXED golden samples per writer (the tour rewrite `a1`, the agency tour writer `t2`,
the blog writer `t9_blog`) with today's writers, judges each output with the pinned claim instrument the proofs used,
run on GPT-6 Luna on Bedrock acc1 (instrument.py, the route sibling aa1048-two-step-v7-acc1 of the proofs'
aa1048-two-step-v7: same registration, prompts and votes; AA-1212, tech lead S313), and compares the flagged claims per
sample with the stored baseline. The sibling's judge_version is not v7's, so the W5 proof rows (judged by v7 on the
OpenAI API twin) never pair with a weekly row: since the switch every writer's baseline is a weekly one, and the first
week on the sibling stores it (verdict `baseline_set`).

Plan (weekly_plan.json, reviewed in a PR, never edited by a run): per writer 10 sample ids, chosen once by a seeded
hash of the ids of its baseline pre-registration's GATE sample; the run takes the first
``cis.quality.golden_weekly_items_per_stage`` (3 by default). The same samples run every week, so the weeks compare.

Baseline (no paid call). Per sample, the candidate row of the first run with results of the first baseline
pre-registration in the writer's list that has one (arm B of a W5 proof: the writers of that day, judged by the same
instrument), when its input hash and judge version are this week's; else the earliest weekly result of that sample
with this week's input hash and judge version (choose_baseline). A pair needs the same sample id, input hash and judge
version (the instrument's step tags and votes, and the pinned model): a changed golden input or judge never pairs with
an older one. The first week with no such baseline stores it (verdict `baseline_set`): after a judge re-pin or a new
golden input, the next week pairs with that week.

Decision (decision.decide, the proofs' rule): d_i = flagged claims this week - baseline, bound = mean(d) + z_(1-alpha)
sd(d)/sqrt(n); `non_inferior` when bound <= ``cis.quality.golden_weekly_margin_claims`` (4 by default), else
`inferior`. alpha is the baseline pre-registration's. Fewer paired samples than the setting's minimum of samples per
writer gives `inconclusive` (the numbers are still shown).

Money. ``cis.spend.golden_weekly_cap_usd`` (1 USD by default, tech lead 06/12/2026) is the most every weekly run of one
ISO week (Monday 00:00 UTC) may spend, read from shared.llm_call_log, stage ``golden_weekly_eval``. What is left is
split between the writers in proportion to what their samples are expected to cost (stage_share); a writer whose
share cannot start enough samples for a verdict is skipped at $0 (fits_samples). ``weekly_runner plan`` ($0) prints
each writer's planned share, expected cost and samples that fit. See weekly_runner.py for the stops.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

from services.writer_proof import decision, instrument
from services.writer_proof import weekly_settings as ws
from services.writing_memory import config as cfg

WEEKLY_STAGE = cfg.WEEKLY_STAGE         # golden_weekly_eval: the llm_call_log label of every weekly call
KIND = "golden_weekly_eval"              # the shared.job kind
TRIGGER_PREFIX = "golden_weekly"         # prompt_eval_runs.triggered_by = golden_weekly:<week>:<stage>:<trigger>
SCHEDULER = "scheduler:golden-weekly-eval"
SCHEDULE_WEEKDAY, SCHEDULE_HOUR = 0, 2   # the week's run is queued from Monday 02:00 UTC
PLAN_PATH = Path(__file__).with_name("weekly_plan.json")
PREREG_DIR = Path(__file__).with_name("prereg")
WRITERS = ("a1", "t2", "t9_blog")
METRIC = "fail_claims_per_item"
PLAN_IDS_MAX = 10                        # technical-constant: the plan lists up to 10 samples per writer (the bound)
_SAMPLE_RE = re.compile(r"^[a-z0-9-]{1,40}$")
_PREREG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
VERDICTS = ("non_inferior", "inferior", "inconclusive", "baseline_set", "invalid", "no_result", "skipped")


class WeeklyRefused(ValueError):
    """The plan or a stage cannot run (a bad plan, a sample missing from the golden set): nothing was spent."""


@dataclass(frozen=True)
class StagePlan:
    stage: str
    writer: str
    baseline_preregs: tuple[str, ...]
    sample_ids: tuple[str, ...]


@dataclass(frozen=True)
class Plan:
    id: str
    instrument: str
    model_key: str
    connection: str
    stages: tuple[StagePlan, ...]


def _stage(raw: dict) -> StagePlan:
    ids = tuple(raw.get("sample_ids") or ())
    pre = tuple(raw.get("baseline_preregs") or ())
    if raw.get("writer") not in WRITERS:
        raise WeeklyRefused(f"plan: writer {raw.get('writer')!r} is not one of {WRITERS}")
    if not 1 <= len(ids) <= PLAN_IDS_MAX or len(set(ids)) != len(ids) or not all(
            isinstance(i, str) and _SAMPLE_RE.match(i) for i in ids):
        raise WeeklyRefused(f"plan: {raw.get('stage')}: 1..{PLAN_IDS_MAX} distinct sample ids")
    if not pre or not all(isinstance(p, str) and _PREREG_RE.match(p) for p in pre):
        raise WeeklyRefused(f"plan: {raw.get('stage')}: baseline_preregs must name pre-registrations")
    return StagePlan(str(raw["stage"]), raw["writer"], pre, ids)


def load_plan(path: Path = PLAN_PATH) -> Plan:
    """The weekly plan, checked: known writers, one stage per writer, the judge = a pinned instrument's candidate."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    if raw.get("format") != 1:
        raise WeeklyRefused("plan: format must be 1")
    stages = tuple(_stage(s) for s in raw.get("stages") or ())
    if not stages or len({s.writer for s in stages}) != len(stages):
        raise WeeklyRefused("plan: one stage per writer")
    judge = raw.get("judge") or {}
    problems = instrument.judge_problems({**judge, "advisory": judge.get("instrument") in instrument.ADVISORY})
    if not judge.get("instrument") or problems:
        raise WeeklyRefused("plan: judge: " + ("; ".join(problems) or "name a pinned claim instrument"))
    return Plan(str(raw.get("id")), judge["instrument"], judge["model_key"], judge["connection"], stages)


def prereg_decision(prereg_id: str) -> dict:
    """The decision block (alpha, noise_se_k) of a baseline pre-registration file; the proofs' design."""
    doc = json.loads((PREREG_DIR / f"{prereg_id}.json").read_text(encoding="utf-8"))
    return dict(doc["decision"])


# ── the ISO week ───────────────────────────────────────────────────────────────────────────────────────────────────

def iso_week(now: datetime) -> tuple[str, datetime]:
    """("YYYY-Www", Monday 00:00 UTC of that ISO week). Pure."""
    now = now.astimezone(timezone.utc)
    year, week, _ = now.isocalendar()
    start = (now - timedelta(days=now.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
    return f"{year}-W{week:02d}", start


def due(now: datetime) -> bool:
    """Whether the scheduled run of ``now``'s ISO week may be queued (from Monday 02:00 UTC). Pure."""
    _label, start = iso_week(now)
    return now.astimezone(timezone.utc) >= start + timedelta(days=SCHEDULE_WEEKDAY, hours=SCHEDULE_HOUR)


def week_key(label: str) -> str:
    """The idempotency key of the scheduled run of one ISO week (one job a week)."""
    return f"{KIND}:{label}"


def expected_sample_usd(est: dict) -> float:
    """What one sample (its writer calls and its judge calls) is expected to cost, from `r2.item_estimate`: the ledger
    median of the writer's last candidate samples (their logged cost covers the writer and the judge) when it is
    measured, else the reservation itself (nothing measured: assume the worst). Pure."""
    if est.get("source") == "ledger":
        return round(float(est["item_usd"]) / cfg.R2_ESTIMATE_MARGIN, 6)
    return round(float(est["reserve_usd"]), 6)


def stage_need(n: int, reserve: float, expected: float) -> float:
    """What a writer's share must hold for its n samples all to start under the runner's gate (spend so far + the next
    sample's reservation <= the share): n - 1 samples at the expected cost plus the last one's reservation. Pure."""
    n = int(n)
    return round((n - 1) * float(expected) + float(reserve), 6) if n > 0 else 0.0


def fits_samples(share: float, reserve: float, expected: float, n_max: int) -> int:
    """How many samples a share lets start under the runner's gate when each costs the expected amount (0..n_max).
    Pure."""
    if share + 1e-9 < reserve or n_max <= 0:
        return 0
    if expected <= 0:
        return int(n_max)
    return min(int(n_max), 1 + int((float(share) - float(reserve) + 1e-9) // float(expected)))


def stage_share(cap_usd: float, week_spent: float, needs_left: list[float]) -> float:
    """What the writer whose turn it is may spend: what the week has left, split in proportion to the needs
    (`stage_need`) of the writers still to run, its own first; an even split when no need is known. A writer skipped
    or stopped early leaves its money to the writers after it. Pure."""
    left = max(0.0, float(cap_usd) - float(week_spent))
    needs = [max(0.0, float(x)) for x in needs_left] or [0.0]
    total = sum(needs)
    if total <= 0:
        return round(left / len(needs), 6)
    return round(left * needs[0] / total, 6)


def plan_week(cap_usd: float, week_spent: float, ests: dict[str, dict], *, n: int, floor: int) -> dict[str, dict]:
    """The $0 plan's view of the week: stage -> {share_usd, fits_samples, runs, spend_usd}, the writers in order, each
    spending its expected cost per sample started (a writer that fits fewer than `floor` samples is skipped at $0, the
    runner's rule). `ests`: stage -> {reserve_usd, expected_usd, need_usd}. Pure."""
    order = list(ests)
    out: dict[str, dict] = {}
    spent = float(week_spent)
    for i, stage in enumerate(order):
        e = ests[stage]
        share = stage_share(cap_usd, spent, [ests[s]["need_usd"] for s in order[i:]])
        fits = fits_samples(share, e["reserve_usd"], e["expected_usd"], n)
        runs = fits >= floor
        spend = round(fits * e["expected_usd"], 6) if runs else 0.0
        out[stage] = {"share_usd": share, "fits_samples": fits, "runs": runs, "spend_usd": spend}
        spent += spend
    return out


# ── the report of one writer ───────────────────────────────────────────────────────────────────────────────────────

def _paired(sid: str, week: dict, base: Optional[dict]) -> bool:
    return (base is not None and base.get("input_sha256") == week.get("input_sha256")
            and base.get("judge_version") == week.get("judge_version"))


def choose_baseline(sample_ids: list[str], week: dict[str, dict], prereg: dict[str, dict],
                    weekly: dict[tuple, dict]) -> dict[str, dict]:
    """Per sample, the baseline row that can pair with this week's result. `prereg`: sample id -> the proof's row;
    `weekly`: (sample id, input hash, judge version) -> the earliest weekly row of that key (other runs). A measured
    sample takes the proof's row when its input hash and judge version are this week's, else the earliest weekly row
    with this week's input hash and judge version, else none (this week becomes its baseline: after a judge re-pin or
    a new golden input the next week pairs with this one). A sample not measured this week keeps the proof's row for
    display. Each row gets `source` prereg | weekly. Pure."""
    out: dict[str, dict] = {}
    for s in sample_ids:
        w, p = week.get(s) or {}, prereg.get(s)
        if w.get("verdict") not in ("pass", "fail"):
            if p is not None:
                out[s] = {**p, "source": "prereg"}
            continue
        if _paired(s, w, p):
            out[s] = {**p, "source": "prereg"}
            continue
        first = weekly.get((s, w.get("input_sha256"), w.get("judge_version")))
        if first is not None:
            out[s] = {**first, "source": "weekly"}
    return out


def pairs(sample_ids: list[str], week: dict[str, dict], baseline: dict[str, dict]) -> tuple[list[str], list[str]]:
    """(paired sample ids, measured but unpaired ones), in plan order. `week` / `baseline`: sample id -> {verdict,
    claims, input_sha256, judge_version}; only pass / fail rows count. Pure."""
    measured = [s for s in sample_ids if (week.get(s) or {}).get("verdict") in ("pass", "fail")]
    paired = [s for s in measured if _paired(s, week[s], baseline.get(s))]
    return paired, [s for s in measured if s not in paired]


def _synthetic(sid: str, arm: str, row: dict) -> dict:
    mode = "rejudge" if arm == "control" else "regenerate"
    return {"sample_id": sid, "arm": arm, "mode": mode, "verdict": row["verdict"],
            "details": {"judge_claims": [None] * int(row.get("claims") or 0)}}


def decide_stage(sample_ids: list[str], week: dict[str, dict], baseline: dict[str, dict], *, margin: float,
                 design: dict, min_pairs: int) -> dict:
    """The weekly verdict of one writer (VERDICTS) with decision.decide's numbers on the paired samples. Pure."""
    paired, unpaired = pairs(sample_ids, week, baseline)
    out: dict[str, Any] = {"planned": len(sample_ids), "measured": len(paired) + len(unpaired), "paired": len(paired),
                           "unpaired": unpaired, "margin_claims": float(margin), "metric": METRIC}
    if not paired:
        out["verdict"] = "baseline_set" if unpaired else "no_result"
        return out
    rows = [r for s in paired for r in (_synthetic(s, "control", baseline[s]), _synthetic(s, "candidate", week[s]))]
    doc = {"decision": {"rule": "non_inferior", "metric": METRIC, "margin_abs": float(margin),
                        "alpha": float(design.get("alpha", 0.05)), "noise_se_k": float(design.get("noise_se_k", 0))},
           "metrics": [{"name": METRIC, "direction": "lower"}], "sample_ids": paired, "requirements": {}}
    d = decision.decide(doc, rows)
    out.update({k: d[k] for k in ("mean_a", "mean_b", "mean_diff", "se_diff", "upper_bound", "problems")})
    out["mean_baseline"], out["mean_week"] = out.pop("mean_a"), out.pop("mean_b")
    out["verdict"] = "inconclusive" if len(paired) < int(min_pairs) and d["verdict"] != "invalid" else d["verdict"]
    return out


def min_pairs() -> int:
    """The fewest paired samples a verdict needs: the minimum the samples-per-writer setting allows."""
    return ws.items_floor()


# ── the admin read ($0, no text) ───────────────────────────────────────────────────────────────────────────────────

RUNS_SQL = r"""
    SELECT p.id::text AS run_id, p.writer, p.created_at, p.finished_at, p.cost_usd::float AS cost_usd,
           p.cost_cap_usd::float AS cap_usd, p.stop_reason, p.details->'weekly' AS weekly
      FROM shared.prompt_eval_runs p
     WHERE p.pipeline = 'writing_memory' AND p.triggered_by LIKE 'golden\_weekly:%'
     ORDER BY p.created_at DESC
     LIMIT $1
"""
WEEK_SPEND_SQL = """
    SELECT coalesce(sum(cost_usd), 0)::float AS usd FROM shared.llm_call_log WHERE stage = $1 AND created_at >= $2
"""
_RUN_KEYS = ("verdict", "planned", "measured", "paired", "mean_baseline", "mean_week", "mean_diff", "upper_bound",
             "margin_claims", "baseline", "trigger", "skipped_reason", "share_usd", "need_usd", "fits_samples",
             "items")


def _j(v):
    return json.loads(v) if isinstance(v, str) else (v or {})


def run_view(r) -> dict:
    w = _j(r["weekly"])
    return {"run_id": r["run_id"], "writer": r["writer"], "stage": w.get("stage"), "week": w.get("week"),
            "created_at": r["created_at"], "finished_at": r["finished_at"], "cost_usd": r["cost_usd"],
            "cap_usd": r["cap_usd"], "stop_reason": r["stop_reason"], **{k: w.get(k) for k in _RUN_KEYS}}


def weeks_view(runs: list[dict]) -> list[dict]:
    """The runs grouped by ISO week, newest week first, with the week's cost. Pure."""
    by: dict[str, dict] = {}
    for r in runs:
        w = by.setdefault(r.get("week") or "?", {"week": r.get("week"), "runs": [], "cost_usd": 0.0})
        w["runs"].append(r)
        w["cost_usd"] = round(w["cost_usd"] + float(r.get("cost_usd") or 0.0), 6)
    return sorted(by.values(), key=lambda w: str(w["week"]), reverse=True)


def settings_view() -> dict:
    return {"enabled": ws.enabled(), "cap_usd": ws.cap_usd(), "items_per_stage": ws.items_per_stage(),
            "margin_claims": ws.margin_claims()}


async def read_weekly(conn, *, limit: int, now: Optional[datetime] = None) -> dict:
    """Writing Lab › Eval runs › Weekly: the settings in force, this week's spend and the last runs per week."""
    label, start = iso_week(now or datetime.now(timezone.utc))
    async with conn.transaction(readonly=True):
        rows = await conn.fetch(RUNS_SQL, limit)
        spent = float(await conn.fetchval(WEEK_SPEND_SQL, WEEKLY_STAGE, start) or 0.0)
    cfg = settings_view()
    return {"settings": cfg, "stage": WEEKLY_STAGE,
            "this_week": {"week": label, "start": start, "spent_usd": round(spent, 6),
                          "left_usd": round(max(0.0, cfg["cap_usd"] - spent), 6)},
            "weeks": weeks_view([run_view(r) for r in rows])}


__all__ = ["KIND", "METRIC", "PLAN_PATH", "Plan", "RUNS_SQL", "SCHEDULER", "StagePlan", "TRIGGER_PREFIX", "VERDICTS",
           "WEEKLY_STAGE", "WEEK_SPEND_SQL", "WRITERS", "WeeklyRefused", "choose_baseline", "decide_stage", "due",
           "expected_sample_usd", "fits_samples", "iso_week", "load_plan", "min_pairs", "pairs", "plan_week",
           "prereg_decision", "read_weekly", "run_view", "settings_view", "stage_need", "stage_share", "week_key",
           "weeks_view"]
