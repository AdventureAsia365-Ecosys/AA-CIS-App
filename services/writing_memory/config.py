"""AA-917 — the writing-memory thresholds and caps (app ADR 0010, S245 decisions D9 / E4, cost-cuts #6).

One module so the miner (WM-12), the R0 replay filter (AA-918, "k equals the mining threshold") and the admin page
read the same numbers. Plain constants: changing one is a reviewed code change, like the decisions behind them.
"""
from __future__ import annotations

import os

from shared import settings as _settings

# ── cluster thresholds (D9; counted in code, $0, before any model call) ────────────────────────────────────────────
TENANT_MIN_SIGNALS = 2           # a tenant rule: >= 2 edits ...
TENANT_MIN_PIECES = 2            # ... on >= 2 pieces of that tenant
PLATFORM_MIN_TENANTS = 3         # a platform rule drawn from tenant evidence: >= 3 distinct tenants
PLATFORM_MIN_REVIEWERS = 2       # A1 / platform-scope human edits: >= 2 distinct reviewers
A1_GATE_REPEAT_SHARE = 0.05      # A1 system gate failures: on >= 5% of the A1 pieces ...
A1_WINDOW_DAYS = 30              # ... of the last 30 days
MIN_SUPPORT = 2                  # no cluster below 2 signals on 2 pieces, whatever the scope
SIGNAL_WINDOW_DAYS = 90          # the miner reads pass signals of the last 90 days

# ── the run trigger (cost-cuts #6) ──────────────────────────────────────────────────────────────────────────────────
MINE_MIN_NEW_PASS = 10           # an automatic run needs >= 10 new pass signals since the last run
MINE_MAX_AUTO_RUNS_PER_MONTH = 2
MINE_MAX_RUNS_PER_MONTH = 3      # 2 automatic + the run before the monthly release close (manual)
# The automatic chain (daily fact filter -> writing_memory_mine) is OFF until Nghiep approves paid unattended runs
# (S250 review): with the flag unset the fact filter only reports the trigger state; a manual run from the admin page
# still works. Set WRITING_MEMORY_AUTO_MINE=true on the worker to switch it on.
AUTO_MINE_ENV = "WRITING_MEMORY_AUTO_MINE"

# ── the drafter (WM-12 scope 3) ─────────────────────────────────────────────────────────────────────────────────────
MINE_STAGE = "writing_memory_mine"
MINE_ROLE = "judge"
MINE_MAX_CALLS = 50              # LLM calls per run
MINE_CALL_ESTIMATE_USD = 0.02    # pre-call budget check (GPT-5.6 Luna: ~2k in / 300 out ~ $0.001; deliberately high)
DRAFT_MAX_EXAMPLES = 8           # examples shown to the drafter; the rest of the cluster is held out for PREDICT
PREDICT_MIN_EXPLAINED = 2        # a rule must explain >= 2 held-out edits of its cluster
MIN_CLUSTER_FOR_DRAFT = 1 + PREDICT_MIN_EXPLAINED   # 1 shown + 2 held out: smaller clusters wait (no paid call)
EXCERPT_CHARS = 400              # per side of an example (around the change)

# ── budget (E4) ─────────────────────────────────────────────────────────────────────────────────────────────────────
# S279 thresholds L1: the learning-loop month cap is the setting `cis.writing_memory.month_cap_usd` (Platform ›
# Settings); MONTH_CAP_USD is its compiled default (the migration seed). Read `month_cap_usd()` for the cap in force.
MONTH_CAP_SETTING = "cis.writing_memory.month_cap_usd"
MONTH_CAP_USD = float(_settings.definition(MONTH_CAP_SETTING).default_value)


def month_cap_usd() -> float:
    """Learning-loop LLM spend allowed per calendar month (UTC), in force."""
    return float(_settings.get(MONTH_CAP_SETTING))


RUN_CAP_USD = 1.0                # one mining run (also the spend_budget row of CIS 280)
# Every learning-loop stage counts against the month (mine now; eval / shadow with AA-919; the WM-13 one-off).
# AA-900: `adhoc_aa900` is the llm_call_log label of an R2 run started for a prompt / model / route change (the eval
# runbook, CIS docs/llm/eval-runbook.md); it counts against the same month cap.
MEMORY_STAGES = ("writing_memory_mine", "writing_memory_eval", "writing_memory_shadow", "adhoc_wm13", "adhoc_aa900")

# ── eval: the R2 runner (AA-919 WM-19) and the targeted shadow (WM-21) ─────────────────────────────────────────────
EVAL_STAGE = "writing_memory_eval"     # the R2 judge stage (CIS 291) and the llm_call_log label of every R2 call
EVAL_ROLE = "judge"
# AA-900: the llm_call_log labels an R2 run may write under. `writing_memory_eval` (default) for a release's evidence
# run from the Releases tab; `adhoc_aa900` for the eval of a prompt / model / route change PR (stage = adhoc_<issue>,
# handbook §5.7). Only the label changes: routes, caps and verdict rules are the same.
CHANGE_EVAL_STAGE = "adhoc_aa900"
# AA-1051 (root ADR 0020 W5, D12): the label of a pre-registered W5 proof run (services/writer_proof). Its own budget:
# the D12 caps (writer_proof/prereg.py), not the learning-loop month cap, so it is not in MEMORY_STAGES.
W5_STAGE = "adhoc_aa1051"
EVAL_LOG_STAGES = (EVAL_STAGE, CHANGE_EVAL_STAGE, W5_STAGE)
# AA-1281: the label of the weekly golden-subset eval (services/writer_proof/weekly.py). Its own budget, the setting
# cis.spend.golden_weekly_cap_usd per ISO week, so it is neither in MEMORY_STAGES nor an R2 log stage.
WEEKLY_STAGE = "golden_weekly_eval"
SHADOW_STAGE = "writing_memory_shadow"  # the llm_call_log label of every shadow call (no judge, no route of its own)
R2_RUN_CAP_USD = 10.0            # E4 / D3: <= $10 per R2 run; a run may be given a LOWER cap, never a higher one
SHADOW_RUN_CAP_USD = 7.0         # qlint: allow a dollar cap (cost-cuts K3: T2 50 x $0.10 + 20 x $0.10), not a score
R2_PROBE_SIZE = 3                # WM-19 scope 1: a 3-item probe first
# WM-19 scope 4 / S255, settings since AA-921 S302 (CIS 518, Platform › Settings, maker_checker): the eval judge
# counts toward stops (an R2 run) and a writing-memory R1 run passes only at kappa >= judge_min_kappa, measured on
# >= judge_min_kappa_pairs labelled controls with >= judge_min_kappa_per_label pass AND fail labels among them (a
# one-class label set gives kappa 1.0 to a judge that never had to find a failure, or swings on one item). The floors
# of the definitions (0.6 / 10 / 3) are the old constants: an administrator may only make the bar stricter, and the
# CIS 284 CHECK (judge_counts => judge_kappa >= 0.6) stays true. Read `kappa_bar()` for the bar in force.
JUDGE_MIN_KAPPA_SETTING = "cis.writing_memory.judge_min_kappa"
JUDGE_MIN_KAPPA_PAIRS_SETTING = "cis.writing_memory.judge_min_kappa_pairs"
JUDGE_MIN_KAPPA_PER_LABEL_SETTING = "cis.writing_memory.judge_min_kappa_per_label"


def min_kappa() -> float:
    """The judge-calibration kappa bar in force."""
    return float(_settings.get(JUDGE_MIN_KAPPA_SETTING))


def min_kappa_pairs() -> int:
    """Labelled pairs the kappa must be measured on, in force."""
    return int(_settings.get(JUDGE_MIN_KAPPA_PAIRS_SETTING))


def min_kappa_per_label() -> int:
    """Pass labels AND fail labels needed among those pairs, in force."""
    return int(_settings.get(JUDGE_MIN_KAPPA_PER_LABEL_SETTING))


def kappa_bar() -> dict:
    """The whole bar in force, read once (a run holds it from its start and records it in `details`)."""
    return {"min_kappa": min_kappa(), "min_pairs": min_kappa_pairs(), "min_per_label": min_kappa_per_label()}


def kappa_bar_floor() -> dict:
    """The lowest bar the three settings accept (their definitions' min_value). It is also the bar every run before
    CIS 518 was decided on (the old constants), so the Releases tab shows it for a run that recorded no bar."""
    def floor(key: str) -> float:
        return float(_settings.definition(key).min_value)
    return {"min_kappa": floor(JUDGE_MIN_KAPPA_SETTING), "min_pairs": int(floor(JUDGE_MIN_KAPPA_PAIRS_SETTING)),
            "min_per_label": int(floor(JUDGE_MIN_KAPPA_PER_LABEL_SETTING))}


NOISE_K = 1                      # quality-system design 4.2: one shared noise_k = 1 until a tier has >= 20 items
MAX_ERROR_SHARE = 0.2            # more than 20% of the attempted items in error: the run is invalid
# Pre-call reservation per item (the cap check reserves this before each item; actuals come from llm_call_log).
# S271 W0 (RC6 / F8): the estimate is read from the ledger first: the median logged cost of the writer's last
# R2_COST_SAMPLES candidate items (eval_item_result.cost_usd of finished r2 / reverify runs, no seeded run) x
# R2_ESTIMATE_MARGIN, once R2_MIN_COST_SAMPLES exist (r2.item_estimate). These constants are the fallback for a writer
# with fewer measured items. t9_blog 0.08 -> 0.18: the two S271 runs measured a median $0.134 an item (mean $0.161) at
# effort high, so 0.08 reserved about half the real cost and both runs stopped at budget_cap at item 16 of 23. The judge
# measured a median $0.0025 a call (0.01 -> 0.005).
R2_ITEM_ESTIMATE_USD = {"a1": 0.15, "t2": 0.15, "t9_blog": 0.18, "t9_social": 0.05}
JUDGE_CALL_ESTIMATE_USD = 0.005
R2_ESTIMATE_MARGIN = 1.3
R2_COST_SAMPLES = 50
R2_MIN_COST_SAMPLES = 5
SHADOW_INPUT_ESTIMATE_USD = {"a1": 0.15, "t2": 0.15, "t9_blog": 0.06, "t9_social": 0.03}
# R2 always runs these tiers when the release touches S1 or T2 (WM-19 scope 7)
R2_FORCED_TIERS = {"a1": ("fact_dense", "long_9d"), "t2": ("fact_dense", "long_9d")}
# WM-21 scope 1 (cost-cuts K4 E2): the targeted shadow sizes
SHADOW_SIZE_DEFAULT = 20         # A1, T9 blog, LinkedIn (and the other social channels)
SHADOW_SIZE_WIDE = 50            # T2 and Facebook: the golden set cannot gate them (holdout T2 = 3 items, no Facebook)
SHADOW_SIZE_REPAIR_HINT = 10     # repair_hint-only release: <= 10 inputs where its gate fired
SHADOW_PROBE_INPUTS = 2          # a tenant release: + 1-2 inputs of another tenant (the isolation probe)
SHADOW_WINDOW_DAYS = 90          # "most recent" real inputs
# AA-920 WM-26: the post-activation check of an active release with content ($0, no model call)
POST_ACTIVATION_N = 20           # "pass" once this many writes carry the release and none violates
POST_ACTIVATION_SCAN_MAX = 200   # writes read per release per check (the newest since the activation)
POST_ACTIVATION_EVERY_S = 3600   # the api sampler queues one check job per hour while such a release is active

# ── the rule store (CIS 280; the DB enforces the same numbers) ─────────────────────────────────────────────────────
RULE_TTL_DAYS = 60
RULE_MAX_WORDS = 25
SUMMARY_MAX_WORDS = 125
RULE_MAX_CHARS = 1000
REPLACEMENT_MAX_CHARS = 200
MATCH_PHRASES_MAX_CHARS = 400   # all phrases together (char_length(array_to_string(match_phrases, '')))
SUMMARY_MAX_SENTENCES = 5
PLATFORM_TOKEN_CAP = 400
TENANT_TOKEN_CAP = 250
MAX_MATCH_PHRASES = 5


def auto_mine_enabled() -> bool:
    """True only when the worker env opts in (default off: no unattended paid run)."""
    return os.getenv(AUTO_MINE_ENV, "").strip().lower() in ("1", "true", "yes", "on")


__all__ = [n for n in dir() if n.isupper()] + ["auto_mine_enabled"]
