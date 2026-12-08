"""AA-518 Việc C + AA-505 — admin-only LLM ops: per-stage model config + cost/quality monitoring.

Two concerns, one router (they share the same `stage` vocabulary, see migration 137's header):
  - GET/PATCH /admin/llm-config     — Việc C, admin picks the model for each of the 16 stages.
  - GET /admin/llm-usage/tree       — AA-505, Tenant -> Model -> Stage cost+quality rollup.
  - GET /admin/llm-usage/calls      — AA-505, flat recent-calls list (reused by AA-501's own
                                        AA/A4 piece view via ?content_piece_id=, and by the tree
                                        page's own "show recent calls for this branch" drill-in).
  - GET /admin/dfs-usage/runs       — AA-665 C2, DataForSEO spend by job (Cost Operations › DataForSEO).
  - GET /admin/cost-ops/forecast    — AA-665 C3, month-end forecast vs budget (Cost Operations › Overview).

Auth: the admin secret on every route (router-level Depends(verify_admin_secret), S241). Until
S241 the reads relied on the BFF alone (frontend/app/api/admin/[...path]/route.ts), which left them
public on the API domain; the BFF already sends X-Admin-Secret on GET, so callers are unchanged.
The writes keep their own inline verify_admin_secret() call as before.
"""
from __future__ import annotations

import asyncio
import json
import os
from datetime import date, datetime, timedelta, timezone
from typing import Optional

import structlog
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from pydantic import BaseModel, Field, model_validator

from api.core.error_ref import log_exception_ref, new_error_ref, public_error
from api.core.staff_authz import staff_policy
from api.services import llm_usage_tree
from services.quality import edit_gate
from services.quality.registry import threshold_reader
from api.routers.admin import verify_admin_secret
from shared.aws_client import accounts as aws_accounts
from shared.aws_client.cost_explorer import (
    CostExplorerUnavailable,
    fetch_all_accounts_cost,
    read_cost_range,
    record_snapshot,
)
from shared.dfs_client.balance import read_latest_balance, record_balance_snapshot
from shared.dfs_client.unmapped_market import list_unmapped_market_requests
from shared.llm_client.catalog import (
    CatalogPolicyBlocked,
    CatalogPriceReadOnly,
    CatalogPriceRequired,
    list_catalog_rows,
    list_models,
    serving_accounts,
    set_catalog_price,
)
from shared.llm_client import connections as llm_connections
from shared.llm_client import data_scope
from shared.llm_client import deployments as llm_deployments
from shared.llm_client import family_rule, invariant, route_evidence
from shared.llm_client.client import legacy_acc2_native_enabled
from shared.llm_client.role_config import (
    list_stage_configs,
    set_stage_config,
    set_stage_enabled,
    set_stage_route,
)

# AA-627 — DFS low-balance alert threshold (USD). Env-driven to match the repo's config
# convention (ADMIN_SECRET, DATAFORSEO_*, SECRET_* are all env). Default $10 per the issue.
_DFS_BALANCE_ALERT_THRESHOLD_USD = float(os.environ.get("DFS_BALANCE_ALERT_THRESHOLD_USD", "10"))


async def dfs_balance_threshold(pool) -> float:
    """AA-1017 (registry v2, migration 322): the DataForSEO low-balance threshold, from its connection row
    (``dataforseo.low_balance_usd``), else the env DFS_BALANCE_ALERT_THRESHOLD_USD / $10 above. Never raises."""
    from shared.llm_client import connections as conn_registry

    row = await conn_registry.provider_connection(pool, "dataforseo")
    value = row.low_balance_usd if row is not None else None
    return float(value) if value is not None else float(_DFS_BALANCE_ALERT_THRESHOLD_USD)
# Platform sentinel tenant (silver_aa_internal / master content) — the low-balance notification
# is platform-wide, not tenant-scoped, so it is attributed to this sentinel (shared.notifications
# requires a NOT NULL tenant_id). Same UUID used across ingestion/canary/s1_batch.
_PLATFORM_TENANT_ID = "00000000-0000-0000-0000-000000000001"
_DFS_BALANCE_LOW_EVENT = "platform.dfs_balance.low"

logger = structlog.get_logger()

# S241 (GĐ −1): every route of this router needs the admin secret. Router-level so a new GET can not
# ship open again (the reads here were public until S241). The inline verify_admin_secret() calls in
# the write routes are kept as-is (same check, run twice).
# AA-882 (GĐ1): staff_policy narrows the writes listed in api/core/staff_authz.py POLICY by role.
router = APIRouter(prefix="/admin", tags=["admin-llm-ops"],
                   dependencies=[Depends(verify_admin_secret), Depends(staff_policy)])

# ── Static availability metadata (AA-518 STEP0, docs/implementation-notes/AA-518.md) ──────────
# Not queried live on every request — this reflects the real Bedrock/OpenAI access state
# confirmed via STEP0 (AA-518/AA-351), which changes on the order of "AWS Support unblocks
# GPT-5.6" events, not per-request. Update this table (not the DB) when that STEP0 picture
# changes — it is presentation metadata for the dropdown, not itself a source of truth for what
# a stage IS configured to (that's shared.llm_role_config).
# AA-658 / ADR 0005 — options now come from shared.llm_model_catalog. These two lists are only
# the fallback when the catalog is unreachable.
_WRITER_OPTIONS = [
    {"model_id": "haiku", "label": "Claude Haiku 4.5", "via": "Bedrock", "available": True},
    {"model_id": "sonnet", "label": "Claude Sonnet 4.5", "via": "Bedrock", "available": True},
]
# S235: GPT-4.1 is retired — shown but not selectable.
_JUDGE_OPTIONS = [
    {"model_id": "gpt-4.1", "label": "GPT-4.1", "via": "OpenAI API", "available": False,
     "reason": "S235: retired; OpenAI API kept only as last-resort fallback via gpt-6-luna-openai"},
]
# AA-998: acc3 is the only satellite account (llm_role_config CHECK, migration 295). The admin shows its AWS
# account ID, never the key (shared/aws_client/accounts.py), so the label is built per request.
_ACCOUNT_ROUTE_VALUES = (aws_accounts.LLM_ACCOUNT_KEY,)


def _account_route_options() -> list[dict]:
    return [{"value": k, "label": aws_accounts.account_label(k)} for k in _ACCOUNT_ROUTE_VALUES]
# Permanently rejected — never shown, not even as "blocked".
# Palmyra X5: hard 1 req/min channel-program throttle, AA-334/AA-392 permanently rejected.

# Used only when the catalog is unreachable; catalog rows win (_via_map).
_LEGACY_VIA = {"gpt-4.1": "OpenAI API"}


def _bedrock_via(keys) -> str:
    """"Bedrock <account ID> → <account ID>" for account keys in serving order (AA-998: IDs, never the keys)."""
    names = [aws_accounts.account_name(k) for k in keys]
    return "Bedrock " + " → ".join(n for n in names if n) if names else "Bedrock"


def _legacy_claude_via() -> str:
    """Legacy haiku/sonnet chain (LLMClient._legacy_chain): the acc3 satellite (AA-998: no
    cross-account fallback); AA-843 — acc2-native leads only when LLM_LEGACY_ACC2_NATIVE is on."""
    if legacy_acc2_native_enabled():
        return _bedrock_via((aws_accounts.MAIN_ACCOUNT_KEY, aws_accounts.LLM_ACCOUNT_KEY))
    return _bedrock_via((aws_accounts.LLM_ACCOUNT_KEY,))


def model_via(m) -> str:
    """AA-714 — where a Model Key is really served, for the admin UI. GPT models run either on
    Bedrock (acc3 only: the OpenAI-on-Bedrock agreement exists on acc3, not acc2) or on the
    OpenAI platform API; the same model name can be both (gpt-6-luna vs gpt-6-luna-openai)."""
    if m.provider == "openai":
        return "OpenAI API"
    if m.model_key in ("haiku", "sonnet"):
        return _legacy_claude_via()
    accts = [a for a in serving_accounts() if a in (m.bedrock_profile_ids or {})]
    if m.api_style == "embed" and not accts:
        return _bedrock_via((aws_accounts.MAIN_ACCOUNT_KEY,))
    return _bedrock_via(accts)


def _via_map(models: Optional[list]) -> dict[str, str]:
    out = {**_LEGACY_VIA, "haiku": _legacy_claude_via(), "sonnet": _legacy_claude_via()}
    for m in models or []:
        out[m.model_key] = model_via(m)
    return out


def _route_view(row: dict, models: Optional[list]) -> dict:
    """AA-714 — the stage route as the gateway runs it: primary, fallbacks in order, shadow."""
    labels = {m.model_key: m.label for m in models or []}
    via = _via_map(models)

    def item(key: str) -> dict:
        return {"model_id": key, "label": labels.get(key, key), "via": via.get(key)}

    chain = [row["model_id"], *(row.get("fallback_model_ids") or [])]
    shadow = row.get("shadow_model_id")
    return {
        "chain": [item(k) for k in chain],
        "shadow": ({**item(shadow), "sample_pct": row.get("shadow_sample_pct") or 0} if shadow else None),
    }


# AA-1024 A4: the refusal reasons the admin shows next to an unavailable model (English UI copy).
_REASON_NOT_ENABLED = "Not enabled in the model catalog"
_REASON_NOT_CALLABLE = "This model cannot be called through the gateway"
_REASON_JUDGE_FAMILY = ("A judge must be of another model family than the writers it scores "
                        f"(writers are {family_rule.WRITER_FAMILY} models, ADR 0009 decision 12)")
_REASON_WRITER_FAMILY = (f"Writer stages stay on {family_rule.WRITER_FAMILY} models until the qualification ladder "
                         "passes (ADR 0009 decision 12); the judge that scores them is of another family")


def _catalog_options(role: str, stage: str, models: list, scopes: Optional[tuple] = None,
                     reach: Optional[dict] = None) -> list[dict]:
    """AA-659: every stage now runs through the gateway route, so availability depends only on
    the catalog row and the writer/judge rule. AA-1024 A4 (ADR 0009 decision 12): the rule reads the model FAMILY
    (``CatalogModel.family_key``, migration 320), not the vendor: writers are of ``family_rule.WRITER_FAMILY``
    (Anthropic), judges never are. ADR 0008: `validate` stages (extraction/checks the judge never
    scores, e.g. s1_source_facts) may use any family. AA-1002 (S5): and on the stage's data scopes
    (`scopes`, None = no stage policy): a model none of whose connections (`reach`, `_reach_scopes`)
    the stage allows cannot be selected."""
    options = []
    for m in models:
        # AA-685: embedding stages only offer embedding models, and text stages never do.
        if (m.api_style == "embed") != (role == "embed"):
            continue
        reason = None
        if not m.enabled:
            reason = m.blocked_reason or _REASON_NOT_ENABLED
        elif role == "embed":
            pass
        elif "llm_client" not in m.callable_via:
            reason = _REASON_NOT_CALLABLE
        elif role == "judge" and m.family_key == family_rule.WRITER_FAMILY:
            reason = _REASON_JUDGE_FAMILY
        elif role == "writer" and m.family_key != family_rule.WRITER_FAMILY:
            reason = _REASON_WRITER_FAMILY
        elif not _scope_reaches(scopes, reach, m.model_key):
            reason = _SCOPE_REASON.format(scopes=", ".join(scopes or ()))
        opt = {"model_id": m.model_key, "label": m.label, "via": model_via(m),
               "available": reason is None}
        if reason:
            opt["reason"] = reason
        options.append(opt)
    options.sort(key=lambda o: (not o["available"], o["label"]))
    return options


async def _load_catalog() -> Optional[list]:
    try:
        return await list_models()
    except Exception as e:
        logger.warning("llm_model_catalog_unavailable_for_admin", error=str(e))
        return None


# ── AA-1002 (S5) — data scopes as data (shared/llm_client/data_scope.py) ──────────────────────────────────────────
# Replaces the S235 constant (an OpenAI platform API model only as the last fallback): a model is judged by the data
# scopes of the connections its deployments are on, a stage by its allowed_scopes (migration 311, migration-only).

_SCOPE_REASON = "This stage may not send content outside AWS (data scopes: {scopes})"

_VENDOR_DIRECT_LAST_RESORT_ONLY = (
    "S235: a model reached only outside AWS (data scope vendor_direct, e.g. the OpenAI platform API) may only be the "
    "last fallback of a route (Bedrock outage), or sit right behind the same model served inside AWS (its twin, "
    "e.g. gpt-6-luna-openai right after gpt-6-luna), never the primary or the shadow")


def _reach_scopes(models: Optional[list]) -> dict[str, frozenset]:
    """Model key -> the data scopes of the connections its deployments are on (every row, enabled or not: the switch is
    an operation, the scope a policy). A model the registry does not describe (or an unreadable registry) by its
    provider, as the gateway's no-registry path calls it: an OpenAI platform API row on openai-direct's scope, any
    other row on acc3's. Sync (registry caches): the handlers run it in a thread. Never raises."""
    try:
        rows = llm_connections.registry_rows_sync()
    except Exception as e:  # noqa: BLE001
        logger.warning("llm_admin_scope_registry_failed", error=str(e)[:200])
        rows = {}
    out: dict[str, frozenset] = {}
    for m in models or []:
        scopes: set[str] = set()
        if rows:
            try:
                for d in llm_deployments.deployments_for_sync(m.model_key, enabled_only=False):
                    c = rows.get(d.connection_key)
                    if c is not None:
                        scopes.add(c.data_scope)
            except Exception as e:  # noqa: BLE001
                logger.warning("llm_admin_scope_deployments_failed", model=m.model_key, error=str(e)[:200])
        if not scopes:
            builtin = llm_connections.BUILTIN_CONNECTIONS["openai-direct" if m.provider == "openai" else "acc3"]
            scopes.add(builtin.data_scope)
        out[m.model_key] = frozenset(scopes)
    return out


async def _load_reach(models: Optional[list]) -> dict[str, frozenset]:
    return await asyncio.to_thread(_reach_scopes, models)


def _scope_reaches(scopes: Optional[tuple], reach: Optional[dict], model_key: str) -> bool:
    """True when a stage with `scopes` (None = no stage policy) can call `model_key` on at least one connection."""
    if scopes is None or reach is None or model_key not in reach:
        return True
    return bool(reach[model_key] & set(scopes))


def _check_scopes(stage: str, scopes: Optional[tuple], reach: dict, keys: list) -> None:
    """422 when the route names a model the stage's data scopes never let the gateway call."""
    blocked = [k for k in keys if k and not _scope_reaches(scopes, reach, k)]
    if blocked:
        raise HTTPException(status_code=422, detail=(
            f"stage {stage!r} may not send content outside AWS (data scopes: {', '.join(scopes or ())}): "
            f"{', '.join(blocked)} is reached only through a vendor API. Allowing a stage to use vendor APIs is a "
            "migration (shared.llm_role_config.allowed_scopes), not an admin setting"))


def _pii_usable_models(models: Optional[list]) -> frozenset:
    """AA-1039 (CIS 373): the model keys with at least one deployment a personal-data stage may use (an aws_only
    connection of an AWS kind, a US deployment: ``data_scope.pii_allows``), every row enabled or not (the switch is an
    operation, the class a policy). A model the registry does not describe is not usable (the gateway refuses that
    path for a pii stage). Sync (registry caches): run in a thread. Never raises."""
    try:
        rows = llm_connections.registry_rows_sync()
    except Exception as e:  # noqa: BLE001
        logger.warning("llm_admin_pii_registry_failed", error=str(e)[:200])
        return frozenset()
    out: set[str] = set()
    for m in models or []:
        try:
            for d in llm_deployments.deployments_for_sync(m.model_key, enabled_only=False):
                c = rows.get(d.connection_key)
                if c is not None and data_scope.pii_allows(data_scope.PII_PERSONAL, c.data_scope, d.wire_id, c.region,
                                                           c.kind):
                    out.add(m.model_key)
                    break
        except Exception as e:  # noqa: BLE001
            logger.warning("llm_admin_pii_deployments_failed", model=m.model_key, error=str(e)[:200])
    return frozenset(out)


async def _check_pii(stage: str, current: dict, models: Optional[list], keys: list) -> None:
    """AA-1039 (root ADR 0019 d12): 422 when a personal-data stage (pii_class 'pii') names a model with no deployment
    on our AWS accounts in the US: the gateway would never call it for that stage. A content stage is not checked."""
    if data_scope.normalize_pii_class(current.get("pii_class")) != data_scope.PII_PERSONAL:
        return
    usable = await asyncio.to_thread(_pii_usable_models, models)
    blocked = [k for k in keys if k and k not in usable]
    if blocked:
        raise HTTPException(status_code=422, detail=(
            f"stage {stage!r} handles personal data (pii_class pii): {', '.join(blocked)} has no deployment on our "
            "AWS accounts in the US (a us. profile or an in-region model), so the gateway would never call it. "
            "A stage's data class is a migration (shared.llm_role_config.pii_class), not an admin setting"))


def _check_aws_before_vendor(stage: str, scopes: Optional[tuple], reach: dict, chain: list,
                             twins: Optional[dict] = None) -> None:
    """AA-1026 (S263, tech lead T-3: go outside AWS only as the last resort; relaxed S267). 422 when a stage open to
    vendor_direct names a model reachable inside AWS AFTER a model reached ONLY outside AWS (every deployment on a
    vendor API, e.g. gpt-6-luna-openai): the vendor-only rungs are the end of the route (the ``vendor_not_last`` rule
    of ``api/services/llm_route_chains.py``). ``reach`` counts every deployment, enabled or not (the switch is an
    operation, the scope a policy); a model the registry does not describe counts as inside AWS (the gateway calls it
    on acc3). An aws_only stage (or no stage policy) never reaches a vendor API, so it is not checked.

    S267 (tech lead, root ADR 0009 decision 5 amendment: "prefer the same model first, then go outside"): a model
    with BOTH an AWS and a vendor API deployment may now sit before an AWS model. The gateway's default model-first
    order calls that model on acc3, then on its vendor API, then the next model on acc3 (e.g. [sonnet-5-5, sonnet-4-6,
    haiku-4-5, gpt-6-luna-openai]); S263 refused exactly that interleaving. And a model reached only outside AWS that
    is the VENDOR TWIN of the rung right before it (``twins`` = ``data_scope.vendor_twins``: the same model on its
    vendor API as a separate catalog row, gpt-6-luna-openai behind gpt-6-luna) is part of that model's slot, so it
    may sit before the next AWS model ("openai-direct for a GPT twin if one exists", S267 Q2)."""
    if scopes is None or data_scope.VENDOR_DIRECT not in scopes:
        return
    keys = [k for k in chain if k]
    for i, first in enumerate(keys):
        first_reach = reach.get(first, frozenset({data_scope.AWS_ONLY}))
        if not first_reach or data_scope.AWS_ONLY in first_reach or data_scope.in_twin_slot(keys, i, twins or {}):
            continue
        later = [k for k in dict.fromkeys(keys[i + 1:])
                 if k != first and data_scope.AWS_ONLY in reach.get(k, frozenset({data_scope.AWS_ONLY}))]
        if later:
            raise HTTPException(status_code=422, detail=(
                f"stage {stage!r} may leave AWS only as the last resort of its route: {first} is reached only through "
                f"a vendor API, so it must come after every model served inside AWS ({', '.join(later)}). Put "
                f"{', '.join(later)} ahead of {first}, or leave it out"))


def _writer_last_resort(role: str, scopes: Optional[tuple], models: Optional[list], outside: frozenset,
                        model_key: str) -> bool:
    """AA-1026 (S263, tech lead T-3): a writer stage a migration opened to vendor_direct may END its route on a model
    of another maker that is reached only outside AWS (today GPT-6 Luna on the OpenAI API, migration 327): the last
    resort when every AWS path is blocked. The writer / judge family rule still decides the primary, every other
    fallback and the shadow. The caller checks the position (the last fallback only)."""
    if role != "writer" or model_key not in outside:
        return False
    if scopes is None or data_scope.VENDOR_DIRECT not in scopes:
        return False
    m = next((m for m in models or [] if m.model_key == model_key), None)
    return m is not None and m.enabled and "llm_client" in m.callable_via and m.api_style != "embed"


def _options_for(role: str, stage: str, models: Optional[list], scopes: Optional[tuple] = None,
                 reach: Optional[dict] = None) -> list[dict]:
    if models is None:
        if role == "embed":
            return []
        return _JUDGE_OPTIONS if role == "judge" else _WRITER_OPTIONS
    return _catalog_options(role, stage, models, scopes, reach)


class _ChangeEvidence(BaseModel):
    """AA-1026 D7 (ADR 0009 decision 12, T-19): what backs a change of a writer / judge stage's models: the eval run
    (shared.prompt_eval_runs.id) or, when no eval can run, a break-glass reason (audited, raises an admin bell)."""
    eval_run_id: Optional[str] = Field(None, max_length=64)
    break_glass_reason: Optional[str] = Field(None, max_length=route_evidence.BREAK_GLASS_MAX_CHARS)


class LlmConfigPatch(_ChangeEvidence):
    model_id: str
    account_route: Optional[str] = None


async def _change_evidence(role: str, body: _ChangeEvidence, stage: Optional[str] = None, *,
                           required: bool = False, what: Optional[str] = None) -> Optional[dict]:
    """422 when a writer / judge model change (AA-1052 W6: or a change of a stage of the gated prefixes) carries no
    usable evidence; the evidence for the audit row otherwise (None for a stage that needs none)."""
    try:
        return await route_evidence.require(role, stage=stage, required=required, what=what,
                                            eval_run_id=body.eval_run_id, break_glass_reason=body.break_glass_reason)
    except route_evidence.EvidenceRefused as e:
        raise HTTPException(status_code=422, detail=str(e))
    except Exception as e:  # noqa: BLE001 — the eval run table could not be read: refuse, never wave through
        logger.warning("llm_route_evidence_unreadable", error=str(e)[:200])
        raise HTTPException(status_code=503, detail="the eval run could not be checked; try again")


async def _refuse_if_frozen(surface: str, stages, request: Optional[Request]) -> None:
    """AA-1052 W6 (services/quality/edit_gate.py): 409 while a rerun wave is open and the edit touches a gated stage;
    503 when the wave table cannot be read (fail closed, never wave through)."""
    pool = getattr(getattr(getattr(request, "app", None), "state", None), "pool", None)
    try:
        await edit_gate.refuse_if_frozen(surface, stages, pool=pool)
    except edit_gate.EditFrozen as e:
        raise HTTPException(status_code=409, detail=str(e))
    except Exception as e:  # noqa: BLE001
        logger.warning("llm_edit_gate_wave_unreadable", surface=surface, error=str(e)[:200])
        raise HTTPException(status_code=503, detail="open rerun waves could not be checked; try again")


# ── AA-1024 A6 — the failure-domain rule on a saved route (report only) ─────────────────────────────────────────────

def route_warnings(report: dict, stage: str) -> list[str]:
    """The warnings of one stage from the failure-domain report (invariant.read; pure): a breach only (a stage with a
    second domain or a declared degrade mode passes). Report only: the change is saved either way (blocking waits for
    prod go-live, ADR 0009 decision 5)."""
    if not report or not report.get("ready"):
        return []
    result = next((s for s in report.get("stages") or [] if s.get("stage") == stage), None)
    if result is None or result.get("status") != "breach":
        return []
    why = result.get("reason") or "no enabled, funded deployment on the route"
    return [f"Failure-domain rule (report only): stage {stage!r} has no enabled, funded fallback in another failure "
            f"domain and no declared degrade mode ({why}). The change is saved; add a fallback on another connection "
            "or declare a degrade mode."]


async def _route_warnings(request: Optional[Request], stage: str) -> list[str]:
    """The rule the nightly digest and /admin/llm-availability run (invariant.read with the connections whose circuit
    refuses now), on the route just saved. Never fails the change: an unreadable registry gives no warning."""
    from api.services import llm_availability
    pool = getattr(getattr(getattr(request, "app", None), "state", None), "pool", None)
    if pool is None:
        return []
    try:
        async with pool.acquire() as conn:
            now = datetime.now(timezone.utc)
            _ready, conns = await llm_availability.read_connections(conn, now=now)
            report = await invariant.read(conn, blocked=llm_availability.blocked_from(conns), now=now)
    except Exception as e:  # noqa: BLE001
        logger.warning("llm_route_invariant_check_failed", stage=stage, error=str(e)[:200])
        return []
    return route_warnings(report, stage)


@router.get("/llm-config", summary="Việc C — list all 16 per-stage LLM configs + option metadata")
async def get_llm_config():
    rows = await list_stage_configs()
    models = await _load_catalog()
    reach = await _load_reach(models) if models is not None else None
    for r in rows:
        r["updated_at"] = r["updated_at"].isoformat() if r["updated_at"] else None
        # AA-1002 (S5): read-only here (a migration sets it); None until migration 311 is applied
        r["allowed_scopes"] = r.get("allowed_scopes")
        # AA-1039 (CIS 373) / AA-1113 (CIS 451): the data class and the free-text mark, read-only (None before them)
        r["pii_class"], r["free_text"] = r.get("pii_class"), r.get("free_text")
        r["options"] = _options_for(r["role"], r["stage"], models,
                                    data_scope.normalize(r["allowed_scopes"]), reach)
        r["account_route_options"] = _account_route_options() if r["provider"] == "claude" else []
        r["route"] = _route_view(r, models)
        # AA-1052 W6: a model / chain edit of this stage needs evidence and is frozen during a wave (edit_gate)
        r["gated"] = edit_gate.is_gated_stage(r["stage"], r["role"])
    return {"stages": rows}


@router.patch("/llm-config/{stage}", summary="Việc C — change one stage's model (admin-only, confirm-gated on the FE)")
async def patch_llm_config(
    stage: str,
    body: LlmConfigPatch,
    x_admin_secret: str = Header(None),
    x_admin_user_id: Optional[str] = Header(None),
    request: Request = None,  # AA-919: injected by FastAPI (the reverify scan's pool); None in direct calls
):
    verify_admin_secret(x_admin_secret)
    admin_actor = x_admin_user_id or "unknown"  # same fallback shape as admin_a4.py::force_unpublish
    # AA-658 — only a model the stage can really execute may be saved (the UI must not claim a
    # change that never takes effect).
    current = next((r for r in await list_stage_configs() if r["stage"] == stage), None)
    if current is None:
        raise HTTPException(status_code=404, detail=f"unknown stage: {stage!r}")
    models = await _load_catalog()
    reach = await _load_reach(models) if models is not None else {}
    scopes = data_scope.normalize(current.get("allowed_scopes"))
    # AA-1002 (S5): the stage's data scopes first (the clearer refusal), then the S235 last-resort rule.
    _check_scopes(stage, scopes, reach, [body.model_id])
    await _check_pii(stage, current, models, [body.model_id])        # AA-1039: personal data stays US / our accounts
    if body.model_id in data_scope.outside_aws_only(reach):
        raise HTTPException(status_code=422, detail=_VENDOR_DIRECT_LAST_RESORT_ONLY)
    allowed = {o["model_id"] for o in _options_for(current["role"], stage, models, scopes, reach) if o["available"]}
    if body.model_id not in allowed:
        raise HTTPException(status_code=422,
                            detail=f"model {body.model_id!r} is not selectable for stage {stage!r}")
    _check_aws_before_vendor(stage, scopes, reach, [body.model_id, *(current.get("fallback_model_ids") or [])],
                             data_scope.vendor_twins(models or [], reach))
    # AA-998: only acc3 (or no value = acc3) — the retired fallback account is refused here, before the DB CHECK.
    if body.account_route is not None and body.account_route not in _ACCOUNT_ROUTE_VALUES:
        raise HTTPException(status_code=422,
                            detail="This account route is not allowed: models run on the LLM account only")
    # AA-1052 W6: a gated stage's route row is frozen while a rerun wave is open (409).
    if edit_gate.is_gated_stage(stage, current["role"]):
        await _refuse_if_frozen(f"the model of stage {stage}", [stage], request)
    # AA-1026 D7: a new primary model of a writer / judge stage needs its eval run or a break-glass reason
    # (AA-1052 W6: any stage of the gated prefixes too).
    evidence = (await _change_evidence(current["role"], body, stage)) \
        if body.model_id != current["model_id"] else None
    try:
        updated = await set_stage_config(
            stage, body.model_id, body.account_route, updated_by=f"admin:{admin_actor}",
            audit_actor=f"admin:{admin_actor}", evidence=evidence,
        )
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    updated["updated_at"] = updated["updated_at"].isoformat() if updated["updated_at"] else None
    updated["route"] = _route_view(updated, await _load_catalog())
    logger.info("admin_llm_config_changed", stage=stage, model_id=body.model_id,
                account_route=body.account_route, admin_actor=admin_actor,
                evidence=sorted(evidence) if evidence else None)
    await _wm_reverify(request, stage, admin_actor)
    updated["warnings"] = await _route_warnings(request, stage)   # AA-1024 A6 (report only)
    return updated


# ── AA-686 — PATCH a stage route (fallback chain + shadow) ─────────────────────────────────────
# Separate from PATCH /llm-config/{stage} (which sets the primary model): the route is the ordered
# fallbacks + optional shadow (ADR 0006). Every model named must be a catalog model that
# _options_for() marks `available` for the stage — the same family + enabled rule as the model
# PATCH — so the UI can never save a route the gateway would refuse to run.


class LlmRoutePatch(_ChangeEvidence):
    fallback_model_ids: Optional[list[str]] = None
    shadow_model_id: Optional[str] = None
    shadow_sample_pct: Optional[int] = None


@router.patch("/llm-config/{stage}/route",
              summary="Change one stage's fallback chain + shadow (admin-only)")
async def patch_llm_route(
    stage: str,
    body: LlmRoutePatch,
    x_admin_secret: str = Header(None),
    x_admin_user_id: Optional[str] = Header(None),
    request: Request = None,  # AA-919: injected by FastAPI (the reverify scan's pool); None in direct calls
):
    verify_admin_secret(x_admin_secret)
    admin_actor = x_admin_user_id or "unknown"
    current = next((r for r in await list_stage_configs() if r["stage"] == stage), None)
    if current is None:
        raise HTTPException(status_code=404, detail=f"unknown stage: {stage!r}")

    primary = current["model_id"]
    # Keep whatever the current row has for any field the caller omits (partial update).
    fallbacks = body.fallback_model_ids if body.fallback_model_ids is not None \
        else list(current.get("fallback_model_ids") or [])
    # An explicit `"shadow_model_id": null` clears the shadow; omitting the field keeps it.
    shadow = body.shadow_model_id if "shadow_model_id" in body.model_fields_set \
        else current.get("shadow_model_id")
    sample_pct = body.shadow_sample_pct if body.shadow_sample_pct is not None \
        else (current.get("shadow_sample_pct") or 0)

    if not 0 <= sample_pct <= 100:
        raise HTTPException(status_code=422, detail="shadow_sample_pct must be between 0 and 100")
    if shadow is None:
        sample_pct = 0  # no shadow model → nothing to sample

    models = await _load_catalog()
    reach = await _load_reach(models) if models is not None else {}
    scopes = data_scope.normalize(current.get("allowed_scopes"))
    # AA-1002 (S5): every model the route names must be callable within the stage's data scopes; a model reached only
    # outside AWS stays the S235 last resort (never a non-last fallback, never the shadow).
    _check_scopes(stage, scopes, reach, [*fallbacks, shadow])
    await _check_pii(stage, current, models, [*fallbacks, shadow])  # AA-1039: personal data stays US / our accounts
    allowed = {o["model_id"] for o in _options_for(current["role"], stage, models, scopes, reach) if o["available"]}
    outside = data_scope.outside_aws_only(reach)
    # S267 (model first): a vendor-only model right behind its AWS twin is part of that model's slot, not a mid-chain
    # exit (gpt-6-luna -> gpt-6-luna-openai -> gpt-5.6-luna); any other vendor-only model is still the last fallback.
    twins = data_scope.vendor_twins(models or [], reach)
    chain = [primary, *fallbacks]
    if any(m in outside and not data_scope.in_twin_slot(chain, i + 1, twins) for i, m in enumerate(fallbacks[:-1])) \
            or (shadow is not None and shadow in outside):
        raise HTTPException(status_code=422, detail=_VENDOR_DIRECT_LAST_RESORT_ONLY)

    # Fallback list: no duplicates, must not contain the primary, every entry available.
    if len(fallbacks) != len(set(fallbacks)):
        raise HTTPException(status_code=422, detail="fallback_model_ids has duplicates")
    if primary in fallbacks:
        raise HTTPException(status_code=422,
                            detail=f"fallback_model_ids must not contain the primary model {primary!r}")
    for i, m in enumerate(fallbacks):
        if m not in allowed and not (i == len(fallbacks) - 1
                                     and _writer_last_resort(current["role"], scopes, models, outside, m)):
            raise HTTPException(status_code=422,
                                detail=f"fallback model {m!r} is not selectable for stage {stage!r}")

    # Shadow: != primary, and available for the stage.
    if shadow is not None:
        if shadow == primary:
            raise HTTPException(status_code=422,
                                detail="shadow_model_id must differ from the primary model")
        if shadow not in allowed:
            raise HTTPException(status_code=422,
                                detail=f"shadow model {shadow!r} is not selectable for stage {stage!r}")
    # AA-1026 review: T-3 (outside AWS only when the AWS paths are blocked) holds for the whole route.
    _check_aws_before_vendor(stage, scopes, reach, chain, twins)
    # AA-1026 D7: a new fallback chain of a writer / judge stage needs its eval run or a break-glass reason. A
    # shadow-only change does not (the shadow never serves a reply; it is how the evidence is gathered).
    chain_changed = list(fallbacks) != list(current.get("fallback_model_ids") or [])
    # AA-1052 W6: frozen during a wave for a gated stage (the shadow too: it adds paid calls mid-wave).
    if edit_gate.is_gated_stage(stage, current["role"]):
        await _refuse_if_frozen(f"the route of stage {stage}", [stage], request)
    evidence = (await _change_evidence(current["role"], body, stage)) if chain_changed else None

    try:
        updated = await set_stage_route(
            stage, fallback_model_ids=fallbacks, shadow_model_id=shadow,
            shadow_sample_pct=sample_pct, updated_by=f"admin:{admin_actor}",
            audit_actor=f"admin:{admin_actor}", evidence=evidence,
        )
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    updated["updated_at"] = updated["updated_at"].isoformat() if updated["updated_at"] else None
    updated["route"] = _route_view(updated, await _load_catalog())
    logger.info("admin_llm_route_changed", stage=stage, fallback_model_ids=fallbacks,
                shadow_model_id=shadow, shadow_sample_pct=sample_pct, admin_actor=admin_actor,
                evidence=sorted(evidence) if evidence else None)
    await _wm_reverify(request, stage, admin_actor)
    # AA-1024 A6: the failure-domain rule on the saved route, as the nightly digest reports it (200 + warnings[]).
    updated["warnings"] = await _route_warnings(request, stage)
    return updated


# ── AA-642 A1 — the stage kill switch ───────────────────────────────────────────────────────────────────────────
# llm_role_config.is_active (migration 326 gives it this meaning): off = every call of the stage is refused before any
# provider attempt (a 0 USD ledger row, status refused, error_class disabled); jobs fail without a retry and are
# re-queued with "Re-queue refused jobs" once the stage is on again (the bulk re-queue holds them while it is off).


class LlmStageSwitch(BaseModel):
    model_config = {"extra": "forbid"}
    enabled: bool
    reason: Optional[str] = Field(None, max_length=500)

    @model_validator(mode="after")
    def _reason_when_off(self):
        self.reason = (self.reason or "").strip() or None
        if not self.enabled and (self.reason is None or len(self.reason) < 3):
            raise ValueError("say why the stage is switched off (reason, at least 3 characters)")
        return self


@router.patch("/llm-config/{stage}/switch",
              summary="Switch one stage on or off (the kill switch; admin-only, audited)")
async def patch_llm_stage_switch(
    stage: str,
    body: LlmStageSwitch,
    x_admin_secret: str = Header(None),
    x_admin_user_id: Optional[str] = Header(None),
    request: Request = None,  # AA-900 W0: the reverify scan's pool; None in direct calls
):
    verify_admin_secret(x_admin_secret)
    admin_actor = x_admin_user_id or "unknown"
    try:
        updated = await set_stage_enabled(stage, enabled=body.enabled, reason=body.reason,
                                          updated_by=f"admin:{admin_actor}", audit_actor=f"admin:{admin_actor}")
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    updated["updated_at"] = updated["updated_at"].isoformat() if updated.get("updated_at") else None
    logger.info("admin_llm_stage_switched", stage=stage, enabled=body.enabled, admin_actor=admin_actor)
    await _wm_reverify(request, stage, admin_actor)     # AA-900 W0: on/off is part of the route row
    return updated


async def _wm_reverify(request: Request, stage: Optional[str], admin_actor: str) -> None:
    """AA-919 (WM-18 scope 5): a route change of a writer stage or of the writing-memory judge flags the active
    releases whose fingerprint names the old route (`reverify`; they keep serving). Its own transaction, after the
    route change committed; never fails the route change. AA-900 W0: any stage on a writer's path
    (writing_memory.config_fp.on_any_path: the repair, FAQ-check, T10 and eval stages too), and `stage=None` (a
    catalog row or a connection: no single stage) always scans."""
    from services.writing_memory.config_fp import on_any_path
    from services.writing_memory.releases import reverify_scan_safe
    pool = getattr(getattr(getattr(request, "app", None), "state", None), "pool", None)
    if pool is None or (stage is not None and not on_any_path(stage)):
        return
    await reverify_scan_safe(pool, actor=f"admin:{admin_actor}")


# ── AA-686 — model catalog read + price/enabled edit ───────────────────────────────────────────


class LlmCatalogPatch(_ChangeEvidence):
    price_in_per_mtok: Optional[float] = Field(None, ge=0)
    price_out_per_mtok: Optional[float] = Field(None, ge=0)
    price_source: Optional[str] = None
    enabled: Optional[bool] = None


_EVIDENCE_FIELDS = ("eval_run_id", "break_glass_reason")


def gated_stages_of(model_key: str, stage_rows: list[dict]) -> list[str]:
    """AA-1052 W6 (pure): the gated stages whose route serves ``model_key`` (primary or fallback; a shadow never
    serves a reply). A catalog switch of such a model changes what those stages answer with."""
    return sorted(r["stage"] for r in stage_rows
                  if (r.get("model_id") == model_key or model_key in (r.get("fallback_model_ids") or []))
                  and edit_gate.is_gated_stage(r["stage"], r.get("role")))


@router.get("/llm-catalog", summary="Every catalog row (prices, provenance, enabled)")
async def get_llm_catalog():
    models = await list_catalog_rows()
    try:
        stage_rows = await list_stage_configs()
    except Exception as e:  # noqa: BLE001 — the catalog read never fails on the route read (the PATCH re-checks)
        logger.warning("llm_catalog_gated_stages_unreadable", error=str(e)[:200])
        stage_rows = None
    for m in models:
        # AA-1052 W6: a switch of a model on a gated stage's route needs evidence (null = not known now)
        m["gated_stages"] = gated_stages_of(m["model_key"], stage_rows) if stage_rows is not None else None
    return {"models": models}


@router.patch("/llm-catalog/{model_key}",
              summary="Switch a catalog row on or off (admin-only; prices change by migration only)")
async def patch_llm_catalog(
    model_key: str,
    body: LlmCatalogPatch,
    x_admin_secret: str = Header(None),
    x_admin_user_id: Optional[str] = Header(None),
    request: Request = None,  # AA-900 W0: the reverify scan's pool; None in direct calls
):
    verify_admin_secret(x_admin_secret)
    admin_actor = x_admin_user_id or "unknown"
    fields = {k: v for k, v in body.model_dump(exclude_unset=True).items() if k not in _EVIDENCE_FIELDS}
    if not fields:
        raise HTTPException(status_code=422, detail="no fields to update")
    # AA-1052 W6: switching a model that serves a gated stage is frozen during a wave and needs evidence.
    evidence = None
    gated_on: list[str] = []
    if "enabled" in fields:
        try:
            gated_on = gated_stages_of(model_key, await list_stage_configs())
        except Exception as e:  # noqa: BLE001 — the routes could not be read: refuse, never wave a switch through
            logger.warning("llm_catalog_gate_routes_unreadable", model_key=model_key, error=str(e)[:200])
            raise HTTPException(status_code=503, detail="the stage routes could not be read; try again")
    if gated_on:
        await _refuse_if_frozen(f"the catalog row {model_key}", gated_on, request)
        evidence = await _change_evidence(
            None, body, required=True,
            what=f"catalog switch of {model_key} (it serves the gated stage(s) {', '.join(gated_on[:6])})")
    try:
        updated = await set_catalog_price(
            model_key, fields=fields, updated_by=f"admin:{admin_actor}",
            audit_actor=f"admin:{admin_actor}", evidence=evidence,
        )
    except (CatalogPriceRequired, CatalogPolicyBlocked, CatalogPriceReadOnly) as e:
        raise HTTPException(status_code=422, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    logger.info("admin_llm_catalog_changed", model_key=model_key, fields=list(fields),
                admin_actor=admin_actor, evidence=sorted(evidence) if evidence else None)
    await _wm_reverify(request, None, admin_actor)      # AA-900 W0: a catalog row is part of config_fp
    return updated


# ── AA-686 — shadow A/B report (shared.llm_shadow_log) ─────────────────────────────────────────
# Groups shadow rows by (stage, primary_model, shadow_model) and reports, per group: n, shadow
# errors, agreement rate (same pass/fail), mean |score delta|, cost (sum + per call) for primary
# vs shadow, shadow latency p50/p95, and repeat-scoring variance (stddev of primary and of shadow
# scores among rows that share a request_sha256). Scores/pass are parsed per stage with the
# EXISTING judge parsers (parse_judge_json + the per-stage field each judge stage already reads);
# rows whose output cannot be parsed are counted as `unparsed`, never dropped silently.

_SHADOW_REPORT_SQL = """
    SELECT stage, primary_model, shadow_model, primary_output, shadow_output, shadow_error,
           primary_cost_usd, shadow_cost_usd, shadow_latency_ms, request_sha256
      FROM shared.llm_shadow_log
     WHERE created_at >= now() - ($1 || ' days')::interval
     ORDER BY stage, primary_model, shadow_model
"""


# The judge pass line judge_node._MIN_QUALITY reads (thresholds.yaml a1.judge_pass; AA-926). The registry
# imports nothing from the LLM pipeline, so this router's import graph stays small.
_judge_pass_line = threshold_reader("a1.judge_pass")   # S279 L2: a setting, read per call


def _parse_judge_output(stage: str, raw: Optional[str]) -> Optional[dict]:
    """Return {"passed": bool, "score": Optional[float]} for one judge output, or None if the
    output cannot be parsed. Reuses the production judge parser (parse_judge_json) and reads the
    SAME fields each judge stage already reads downstream — no new ad-hoc regex (AA-686 contract):

      * s1_judge / t2_judge*       — brand-fit JSON: numeric `brand_fit_score`, pass derived from it.
      * s1_brand_audit             — {"brand_audit": {"status": ...}} (or flat `status`); pass/fail only.
      * t10_judge                  — rubric `items[].score` (1/0) and/or `status`: score = pass fraction.
    """
    if not raw or not raw.strip():
        return None
    from shared.llm_client.judge import parse_judge_json
    try:
        data = parse_judge_json(raw)
    except Exception:
        return None
    if not isinstance(data, dict):
        return None

    # brand_audit nests its result under "brand_audit".
    if "brand_audit" in data and isinstance(data["brand_audit"], dict):
        data = data["brand_audit"]

    score: Optional[float] = None
    passed: Optional[bool] = None

    # Rubric judges (F8/F9, t10): list of items each scored 1/0.
    items = data.get("items")
    if isinstance(items, list) and items:
        scored = [str(i.get("score")) for i in items if isinstance(i, dict)]
        if scored:
            ones = sum(1 for s in scored if s == "1")
            score = ones / len(scored)
            passed = ones == len(scored)

    # A numeric brand-fit / overall score (s1_judge, t2 judge).
    for key in ("brand_fit_score", "overall_score", "score", "judge_score"):
        v = data.get(key)
        if isinstance(v, (int, float)):
            score = float(v)
            break

    # A status string is the authoritative pass/fail when present (brand_audit, F9).
    status = data.get("status")
    if isinstance(status, str):
        passed = status.strip().lower() == "pass"
    elif passed is None and isinstance(data.get("passed"), bool):
        passed = data["passed"]

    # The A1 brand-fit judge returns only a 1-10 score; the pipeline's pass line is the judge gate
    # (`judge_node._MIN_QUALITY`, 7.0) — derive pass/fail from it so agreement is measurable.
    if passed is None and score is not None and stage.startswith(("s1_judge", "t2_judge")):
        passed = score >= _judge_pass_line()

    if score is None and passed is None:
        return None
    return {"passed": passed, "score": score}


def _percentile(values: list[float], pct: float) -> Optional[float]:
    """Nearest-rank percentile (pct in 0..100). None for an empty list."""
    if not values:
        return None
    s = sorted(values)
    if len(s) == 1:
        return s[0]
    import math
    rank = max(0, min(len(s) - 1, math.ceil(pct / 100 * len(s)) - 1))
    return s[rank]


def _stddev(values: list[float]) -> Optional[float]:
    """Population standard deviation; None for <2 values (one value has no spread to report)."""
    if len(values) < 2:
        return None
    mean = sum(values) / len(values)
    return (sum((v - mean) ** 2 for v in values) / len(values)) ** 0.5


def _summarize_shadow_group(stage: str, rows: list[dict]) -> dict:
    n = len(rows)
    shadow_error = sum(1 for r in rows if r["shadow_error"])
    primary_cost = sum(float(r["primary_cost_usd"] or 0) for r in rows)
    shadow_cost = sum(float(r["shadow_cost_usd"] or 0) for r in rows)
    latencies = [r["shadow_latency_ms"] for r in rows if r["shadow_latency_ms"] is not None]

    agree_total = 0
    agree_same = 0
    deltas: list[float] = []
    unparsed = 0
    # request_sha256 -> parsed primary / shadow scores, for repeat-scoring variance.
    by_sha_primary: dict[str, list[float]] = {}
    by_sha_shadow: dict[str, list[float]] = {}

    for r in rows:
        p = _parse_judge_output(stage, r["primary_output"])
        s = None if r["shadow_error"] else _parse_judge_output(stage, r["shadow_output"])
        if p is None or (s is None and not r["shadow_error"]):
            unparsed += 1
            continue
        if s is not None:
            if p["passed"] is not None and s["passed"] is not None:
                agree_total += 1
                if p["passed"] == s["passed"]:
                    agree_same += 1
            if p["score"] is not None and s["score"] is not None:
                deltas.append(abs(p["score"] - s["score"]))
        sha = r["request_sha256"]
        if sha:
            if p["score"] is not None:
                by_sha_primary.setdefault(sha, []).append(p["score"])
            if s is not None and s["score"] is not None:
                by_sha_shadow.setdefault(sha, []).append(s["score"])

    # Repeat-scoring variance: over shas scored more than once, the stddev of the repeated scores,
    # averaged across such shas (how much the same model disagrees with itself on the same input).
    def _repeat_variance(by_sha: dict[str, list[float]]) -> Optional[float]:
        stds = [_stddev(v) for v in by_sha.values() if len(v) > 1]
        stds = [x for x in stds if x is not None]
        return (sum(stds) / len(stds)) if stds else None

    return {
        "stage": stage,
        "primary_model": rows[0]["primary_model"],
        "shadow_model": rows[0]["shadow_model"],
        "n": n,
        "shadow_error": shadow_error,
        "unparsed": unparsed,
        "agreement_rate": (agree_same / agree_total) if agree_total else None,
        "agreement_sample": agree_total,
        "mean_abs_score_delta": (sum(deltas) / len(deltas)) if deltas else None,
        "score_delta_sample": len(deltas),
        "primary_cost_usd": primary_cost,
        "shadow_cost_usd": shadow_cost,
        "primary_cost_per_call": (primary_cost / n) if n else None,
        "shadow_cost_per_call": (shadow_cost / n) if n else None,
        "shadow_latency_p50_ms": _percentile([float(x) for x in latencies], 50),
        "shadow_latency_p95_ms": _percentile([float(x) for x in latencies], 95),
        "primary_repeat_score_stddev": _repeat_variance(by_sha_primary),
        "shadow_repeat_score_stddev": _repeat_variance(by_sha_shadow),
    }


@router.get("/llm-shadow/report",
            summary="Shadow A/B comparison (agreement, score delta, cost, variance)")
async def get_llm_shadow_report(request: Request, days: int = Query(30, ge=1, le=365)):
    pool = request.app.state.pool
    async with pool.acquire() as conn:
        rows = await conn.fetch(_SHADOW_REPORT_SQL, str(days))
    groups: dict[tuple, list[dict]] = {}
    for r in rows:
        d = dict(r)
        groups.setdefault((d["stage"], d["primary_model"], d["shadow_model"]), []).append(d)
    report = [_summarize_shadow_group(stage, grp) for (stage, _p, _s), grp in groups.items()]
    report.sort(key=lambda g: (g["stage"], g["primary_model"], g["shadow_model"]))
    logger.info("admin_llm_shadow_report_queried", days=days, group_count=len(report))
    return {"days": days, "groups": report}


# ── AA-623 follow-up — one time window for every External Spend endpoint ───────────────────────
# `days` = rolling preset (7/30/90). `start`/`end` (calendar dates, UTC, end INCLUSIVE) override it
# so the page can pin an exact window, e.g. "from the day X shipped" -- and so LLM/DFS estimated
# and Cost Explorer actual (daily, UTC-bucketed) cover the same days.
_MAX_WINDOW_DAYS = 366


def _resolve_window(days: int, start: Optional[date], end: Optional[date]) -> tuple[datetime, datetime]:
    """-> (since, until), tz-aware UTC, half-open [since, until)."""
    if start is None and end is None:
        until = datetime.now(timezone.utc)
        return until - timedelta(days=days), until
    today = datetime.now(timezone.utc).date()
    end = end or today
    start = start or (end - timedelta(days=days - 1))
    if start > end:
        raise HTTPException(status_code=422, detail="start must be on or before end")
    if (end - start).days + 1 > _MAX_WINDOW_DAYS:
        raise HTTPException(status_code=422, detail=f"window longer than {_MAX_WINDOW_DAYS} days")
    since = datetime.combine(start, datetime.min.time(), tzinfo=timezone.utc)
    until = datetime.combine(end + timedelta(days=1), datetime.min.time(), tzinfo=timezone.utc)
    return since, until


def _window_meta(days: int, since: datetime, until: datetime) -> dict:
    return {"days": days, "since": since.isoformat(), "until": until.isoformat()}


# ── AA-505 — Tenant -> Model -> Stage cost/quality tree ────────────────────────────────────────

_TREE_SQL = """
    SELECT
        -- AA-702: internal work is logged both as NULL and as the aa_internal UUID; fold them into
        -- one NULL key so External Spend shows one "aa_internal" row, not two.
        NULLIF(l.tenant_id, '00000000-0000-0000-0000-000000000001'::uuid)::text AS tenant_id,
        COALESCE(t.slug, 'aa_internal') AS tenant_label,
        l.model, l.stage, l.role,
        -- AA-617: account (acc2/acc3, NULL for OpenAI/legacy; older rows may hold the AA-998
        -- retired fallback account) + provider so the tree can split satellite spend per account,
        -- which l.model alone can't (model no longer carries
        -- the "satellite-" prefix). COALESCE keeps legacy NULL rows grouped under a visible label.
        COALESCE(l.account, 'unknown') AS account,
        COALESCE(l.provider, 'unknown') AS provider,
        COUNT(*) FILTER (WHERE l.fallback_used) AS fallback_count,
        COUNT(*) AS call_count,
        COALESCE(SUM(l.cost_usd), 0)::float AS total_cost_usd,
        -- AA-622: token totals so the External Spend UI can show cost/1K-token per model
        -- (the standard unit for "is this model expensive per unit of work"). Only /calls had
        -- per-call tokens before; the tree never rolled them up.
        COALESCE(SUM(l.tokens_in), 0)  AS tokens_in_total,
        COALESCE(SUM(l.tokens_out), 0) AS tokens_out_total,
        -- "ok" = any of the boolean-shaped success keys this task's 16 stages actually log
        -- (see docs/implementation-notes/AA-518.md's per-stage quality_signal table) — a
        -- generic OR across all of them since different stages name their own signal
        -- differently (judge stages: "passed"; heuristic stages: "landed_in_clamp"/
        -- "meta_landed_in_band"/"required_markers_present"/"produced_statement"/"json_parsed";
        -- brand_audit: status='pass').
        COUNT(*) FILTER (WHERE
            (l.quality_signal->>'passed') = 'true'
            OR (l.quality_signal->>'landed_in_clamp') = 'true'
            OR (l.quality_signal->>'meta_landed_in_band') = 'true'
            OR (l.quality_signal->>'required_markers_present') = 'true'
            OR (l.quality_signal->>'produced_statement') = 'true'
            OR (l.quality_signal->>'json_parsed') = 'true'
            OR (l.quality_signal->>'output_parsed') = 'true'
            OR (l.quality_signal->>'status') = 'pass'
        ) AS ok_count,
        COUNT(*) FILTER (WHERE
            l.quality_signal ? 'passed' OR l.quality_signal ? 'landed_in_clamp'
            OR l.quality_signal ? 'meta_landed_in_band' OR l.quality_signal ? 'required_markers_present'
            OR l.quality_signal ? 'produced_statement' OR l.quality_signal ? 'json_parsed'
            OR l.quality_signal ? 'output_parsed' OR l.quality_signal ? 'status'
        ) AS ok_eligible_count,
        AVG((l.quality_signal->>'atoms_extracted')::numeric) AS avg_atoms_extracted,
        AVG((l.quality_signal->>'output_len_chars')::numeric) AS avg_output_len_chars,
        -- AA-493: how many of this branch's calls were cut off at the token limit rather than
        -- finishing normally — the whole point of persisting stop_reason. NULL stop_reason
        -- (any row written before migration 141, or a call site not yet threaded through) is
        -- correctly excluded here, not counted as truncated.
        COUNT(*) FILTER (WHERE l.stop_reason = 'max_tokens') AS truncated_count,
        MAX(l.created_at) AS last_call_at
    FROM shared.llm_call_log l
    LEFT JOIN shared.tenants t
           ON t.tenant_id = NULLIF(l.tenant_id, '00000000-0000-0000-0000-000000000001'::uuid)
    WHERE l.created_at >= $1 AND l.created_at < $2
    GROUP BY 1, t.slug, l.model, l.stage, l.role, l.account, l.provider
    ORDER BY tenant_label, l.account, l.model, l.stage
"""


@router.get("/llm-usage/tree", summary="Tenant -> Model -> Stage cost/quality rollup")
async def get_llm_usage_tree(
    request: Request, days: int = Query(30, ge=1, le=365),
    start: Optional[date] = None, end: Optional[date] = None,
):
    since, until = _resolve_window(days, start, end)
    pool = request.app.state.pool
    async with pool.acquire() as conn:
        # AA-1209: closed days from the daily rollup (CIS 527), the rest raw; _TREE_SQL when nothing is rolled.
        rows = await llm_usage_tree.read_tree(conn, since, until, _TREE_SQL)
    branches = []
    for r in rows:
        d = dict(r)
        d["last_call_at"] = d["last_call_at"].isoformat() if d["last_call_at"] else None
        d["avg_atoms_extracted"] = float(d["avg_atoms_extracted"]) if d["avg_atoms_extracted"] is not None else None
        d["avg_output_len_chars"] = float(d["avg_output_len_chars"]) if d["avg_output_len_chars"] is not None else None
        d["ok_rate"] = (d["ok_count"] / d["ok_eligible_count"]) if d["ok_eligible_count"] else None
        branches.append(d)
    logger.info("admin_llm_usage_tree_queried", days=days, since=since.isoformat(), branch_count=len(branches))
    return {**_window_meta(days, since, until), "branches": branches}


@router.get(
    "/llm-usage/calls",
    summary="Flat recent-calls list, filterable; used by the piece view and the fallback drill-down",
)
async def get_llm_usage_calls(
    request: Request,
    content_piece_id: Optional[str] = None,
    angle_gate_request_id: Optional[str] = None,
    tenant_id: Optional[str] = None,
    stage: Optional[str] = None,
    account: Optional[str] = None,
    fallback_used: Optional[bool] = None,   # AA-622: drill into which calls fell back (route/GPT)
    days: Optional[int] = Query(None, ge=1, le=365),
    limit: int = Query(50, ge=1, le=500),
    start: Optional[date] = None,
    end: Optional[date] = None,
):
    pool = request.app.state.pool
    # (column, sql_type, value) — stage/role/account columns are text, attribution columns are uuid.
    filters = [
        ("content_piece_id", "uuid", content_piece_id),
        ("angle_gate_request_id", "uuid", angle_gate_request_id),
        ("tenant_id", "uuid", tenant_id),
        ("stage", "text", stage),
        ("account", "text", account),
    ]
    clauses, params = [], []
    for column, sql_type, value in filters:
        if value:
            params.append(value)
            clauses.append(f"{column} = ${len(params)}::{sql_type}")
    # AA-622: fallback_used is a real boolean — filter on it explicitly (None = no filter, not "false")
    if fallback_used is not None:
        params.append(fallback_used)
        clauses.append(f"fallback_used = ${len(params)}::bool")
    if start is not None or end is not None:
        since, until = _resolve_window(days or 30, start, end)
        params.extend([since, until])
        clauses.append(f"created_at >= ${len(params) - 1} AND created_at < ${len(params)}")
    elif days is not None:
        params.append(str(days))
        clauses.append(f"created_at >= now() - (${len(params)} || ' days')::interval")
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    params.append(limit)
    sql = f"""
        SELECT id::text, tenant_id::text, stage, role, model, account, provider, fallback_used,
               tokens_in, tokens_out,
               cost_usd::float, quality_signal, content_piece_id::text, angle_gate_request_id::text,
               stop_reason, created_at
        FROM shared.llm_call_log
        {where}
        ORDER BY created_at DESC
        LIMIT ${len(params)}
    """
    async with pool.acquire() as conn:
        rows = await conn.fetch(sql, *params)
    calls = []
    for r in rows:
        d = dict(r)
        d["created_at"] = d["created_at"].isoformat() if d["created_at"] else None
        calls.append(d)
    return {"calls": calls, "total": len(calls)}


# ── AA-618 — DataForSEO usage/cost rollup (shared.dfs_call_log) ─────────────────────────────────

_DFS_TREE_SQL = """
    SELECT
        d.endpoint,
        -- AA-702: same NULL/aa_internal fold as the LLM tree, and a slug label instead of a raw
        -- UUID, so the same tenant carries the same key on every External Spend tab.
        NULLIF(d.tenant_id, '00000000-0000-0000-0000-000000000001'::uuid)::text AS tenant_id,
        COALESCE(t.slug, 'aa_internal')                                         AS tenant_label,
        COUNT(*)                                    AS call_count,
        COUNT(*) FILTER (WHERE d.fetched_live)      AS live_count,
        COUNT(*) FILTER (WHERE d.cache_hit)         AS cache_hit_count,
        COALESCE(SUM(d.cost_usd), 0)::float         AS total_cost_usd,
        COALESCE(SUM(d.keyword_count), 0)           AS keywords_total,
        MAX(d.created_at)                           AS last_call_at
    FROM shared.dfs_call_log d
    LEFT JOIN shared.tenants t
           ON t.tenant_id = NULLIF(d.tenant_id, '00000000-0000-0000-0000-000000000001'::uuid)
    WHERE d.created_at >= $1 AND d.created_at < $2
    GROUP BY d.endpoint, 2, t.slug
    ORDER BY total_cost_usd DESC NULLS LAST, d.endpoint
"""

_DFS_SUMMARY_SQL = """
    SELECT
        COUNT(*)                              AS total_calls,
        COUNT(*) FILTER (WHERE fetched_live)  AS live_calls,
        COUNT(*) FILTER (WHERE cache_hit)     AS cache_hits,
        COALESCE(SUM(cost_usd), 0)::float     AS total_cost_usd
    FROM shared.dfs_call_log
    WHERE created_at >= $1 AND created_at < $2
"""


@router.get("/dfs-usage", summary="DataForSEO cost/cache-hit rollup by endpoint+tenant")
async def get_dfs_usage(
    request: Request, days: int = Query(30, ge=1, le=365),
    start: Optional[date] = None, end: Optional[date] = None,
):
    since, until = _resolve_window(days, start, end)
    pool = request.app.state.pool
    async with pool.acquire() as conn:
        rows = await conn.fetch(_DFS_TREE_SQL, since, until)
        summary = await conn.fetchrow(_DFS_SUMMARY_SQL, since, until)
    branches = []
    for r in rows:
        d = dict(r)
        d["last_call_at"] = d["last_call_at"].isoformat() if d["last_call_at"] else None
        # real per-DFS-call cache-hit rate (distinct from the Redis-global one on the dashboard)
        total = d["call_count"] or 0
        d["cache_hit_rate"] = (d["cache_hit_count"] / total) if total else None
        branches.append(d)
    s = dict(summary) if summary else {}
    total = s.get("total_calls") or 0
    s["cache_hit_rate"] = (s.get("cache_hits", 0) / total) if total else None
    logger.info("admin_dfs_usage_queried", days=days, branch_count=len(branches))
    return {**_window_meta(days, since, until), "summary": s, "branches": branches}


# ── AA-665 C2 — DataForSEO spend by the job that made the calls (shared.dfs_call_log.job_id, CIS 293) ─────────────
# (No /dfs-usage/{param} route exists, so route order does not matter.) infer_unlinked: best-effort match of rows
# without a job to the jobs running at the time (api/services/cost_ops.py), windows of at most 31 days.


@router.get("/dfs-usage/runs", summary="DataForSEO spend grouped by the job that made the calls")
async def get_dfs_usage_runs(
    request: Request, days: int = Query(30, ge=1, le=365),
    start: Optional[date] = None, end: Optional[date] = None,
    infer_unlinked: bool = False, limit: int = Query(200, ge=1, le=1000),
):
    from api.services.cost_ops import dfs_runs

    since, until = _resolve_window(days, start, end)
    try:
        out = await dfs_runs(request.app.state.pool, since, until, infer_unlinked=infer_unlinked, limit=limit)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    logger.info("admin_dfs_runs_queried", days=days, runs=len(out["runs"]), infer_unlinked=infer_unlinked)
    return {**_window_meta(days, since, until), **out}


# ── AA-622 — DFS spend by DataForSEO location_code -> country name ──────────────────────────────
# dfs_call_log stores location_code (INTEGER, DFS's buyer-market code) not a country string, so
# the External Spend UI maps the codes we actually target here. Unknown/NULL codes fall through to
# a "—" label rather than dropping the row (a real spend row must always be counted somewhere).
# Source: DataForSEO location list — only the markets AA/tenants target are listed; extend as new
# markets are added (a code with no entry shows as its raw number, still counted).
_DFS_LOCATION_NAMES: dict[int, str] = {
    2840: "United States", 2826: "United Kingdom", 2036: "Australia", 2124: "Canada",
    2356: "India", 2276: "Germany", 2250: "France", 2392: "Japan", 2410: "South Korea",
    2702: "Singapore", 2458: "Malaysia", 2764: "Thailand", 2704: "Vietnam", 2360: "Indonesia",
    2554: "New Zealand", 2380: "Italy", 2724: "Spain", 2528: "Netherlands", 2756: "Switzerland",
    2784: "United Arab Emirates",
}

_DFS_COUNTRY_SQL = """
    SELECT
        location_code,
        COUNT(*)                                    AS call_count,
        COUNT(*) FILTER (WHERE fetched_live)        AS live_count,
        COUNT(*) FILTER (WHERE cache_hit)           AS cache_hit_count,
        COALESCE(SUM(cost_usd), 0)::float           AS total_cost_usd,
        COALESCE(SUM(keyword_count), 0)             AS keywords_total
    FROM shared.dfs_call_log
    WHERE created_at >= $1 AND created_at < $2
    GROUP BY location_code
    ORDER BY total_cost_usd DESC NULLS LAST
"""


@router.get("/dfs-usage/by-country", summary="DataForSEO spend grouped by target market (location_code)")
async def get_dfs_usage_by_country(
    request: Request, days: int = Query(30, ge=1, le=365),
    start: Optional[date] = None, end: Optional[date] = None,
):
    since, until = _resolve_window(days, start, end)
    pool = request.app.state.pool
    async with pool.acquire() as conn:
        rows = await conn.fetch(_DFS_COUNTRY_SQL, since, until)
    out = []
    for r in rows:
        d = dict(r)
        code = d.get("location_code")
        d["country"] = _DFS_LOCATION_NAMES.get(code) or (str(code) if code is not None else "—")
        total = d["call_count"] or 0
        d["cache_hit_rate"] = (d["cache_hit_count"] / total) if total else None
        out.append(d)
    logger.info("admin_dfs_by_country_queried", days=days, row_count=len(out))
    return {**_window_meta(days, since, until), "countries": out}


# ── AA-622 — daily spend time-series (LLM + DFS) for the External Spend trend chart ─────────────
# The tree/dfs-usage endpoints GROUP BY dimension, not day, so they can't drive a trend line.
# One row per (day, source) where source is 'llm' or 'dfs' — the FE pivots this into a stacked
# area chart. gap-fill of zero-days is done client-side (simpler than a generate_series join here).
_DAILY_SPEND_SQL = """
    SELECT day::date AS day, source, cost_usd, call_count FROM (
        SELECT date_trunc('day', created_at) AS day, 'llm' AS source,
               COALESCE(SUM(cost_usd), 0)::float AS cost_usd, COUNT(*) AS call_count
          FROM shared.llm_call_log
         WHERE created_at >= $1 AND created_at < $2
         GROUP BY 1
        UNION ALL
        SELECT date_trunc('day', created_at) AS day, 'dfs' AS source,
               COALESCE(SUM(cost_usd), 0)::float AS cost_usd, COUNT(*) AS call_count
          FROM shared.dfs_call_log
         WHERE created_at >= $1 AND created_at < $2
         GROUP BY 1
    ) u
    ORDER BY day, source
"""


@router.get("/spend/daily", summary="Daily LLM + DFS spend time-series for the trend chart")
async def get_spend_daily(
    request: Request, days: int = Query(30, ge=1, le=365),
    start: Optional[date] = None, end: Optional[date] = None,
):
    since, until = _resolve_window(days, start, end)
    pool = request.app.state.pool
    async with pool.acquire() as conn:
        rows = await conn.fetch(_DAILY_SPEND_SQL, since, until)
    points = []
    for r in rows:
        d = dict(r)
        d["day"] = d["day"].isoformat() if d["day"] else None
        points.append(d)
    logger.info("admin_spend_daily_queried", days=days, point_count=len(points))
    return {**_window_meta(days, since, until), "points": points}


# ── AA-627 — DataForSEO account balance: daily check + low-balance alert ────────────────────────
# Two concerns, one pair of endpoints:
#   POST /admin/dfs-balance/check — the once-a-day job. Reads the FREE DFS balance, stores a
#       snapshot, and (if below threshold) raises a low-balance notification, throttled to at
#       most one unread alert per 24h so a persistently-low balance does not spam the bell.
#       Secret-gated because the EventBridge->Lambda scheduler supplies X-Admin-Secret (mirrors
#       the s4_trigger Lambda's INTERNAL_API_KEY convention).
#   GET  /admin/dfs-balance — the External Spend page reads the LATEST stored snapshot (never
#       calls DFS live per request, per the issue). Returns balance + threshold + low flag.

# One unread low-balance notification per 24h — a persistently-low balance keeps producing a
# snapshot every day, but we only surface a fresh alert if there isn't already an unread one.
_RECENT_LOW_ALERT_SQL = """
    SELECT 1 FROM shared.notifications
     WHERE event_type = $1
       AND is_read = FALSE
       AND created_at >= now() - interval '24 hours'
     LIMIT 1
"""
_INSERT_LOW_ALERT_SQL = """
    INSERT INTO shared.notifications
        (tenant_id, actor_type, event_type, entity_type, entity_id, payload, target_roles)
    VALUES ($1::uuid, 'system', $2, 'dfs_account', 'dataforseo', $3::jsonb, ARRAY['admin','content'])
"""


async def _maybe_alert_low_balance(conn, balance_usd: float, threshold: float, *, currency: Optional[str] = None,
                                   fetched_at: Optional[str] = None) -> bool:
    """Insert a low-balance notification unless one is already unread within 24h. Returns True
    if a new alert was inserted. Best-effort: a notification failure must not fail the check
    (the snapshot + returned low flag are the source of truth; the bell is a bonus channel).
    AA-642 (S263 L2, B4): a new bell also queues the operator e-mail (at most one per UTC day)."""
    try:
        existing = await conn.fetchval(_RECENT_LOW_ALERT_SQL, _DFS_BALANCE_LOW_EVENT)
        if existing:
            return False
        payload = json.dumps({
            "message": f"DataForSEO balance ${balance_usd:.2f} is below the ${threshold:.2f} alert threshold. "
                       f"Top up the account (thu@adventure.asia) to avoid SEO fetch failures (HTTP 402).",
            "balance_usd": balance_usd,
            "threshold_usd": threshold,
        })
        await conn.execute(_INSERT_LOW_ALERT_SQL, _PLATFORM_TENANT_ID, _DFS_BALANCE_LOW_EVENT, payload)
    except Exception as e:
        logger.warning("dfs_balance_alert_insert_failed", error=str(e))
        return False
    try:
        from shared import ops_alerts
        await ops_alerts.enqueue_dfs_balance_low_email(conn, details={
            "balance_usd": balance_usd, "threshold_usd": threshold, "currency": currency, "fetched_at": fetched_at})
    except Exception as e:  # noqa: BLE001 — the bell is written; a failed e-mail enqueue is logged only
        logger.warning("dfs_balance_alert_email_failed", error=str(e)[:200])
    return True


def _iso_or_none(value) -> Optional[str]:
    return value.isoformat() if hasattr(value, "isoformat") else (str(value) if value is not None else None)


@router.post("/dfs-balance/check", summary="Daily DataForSEO balance read + low-balance alert")
async def check_dfs_balance(request: Request, x_admin_secret: str = Header(None)):
    verify_admin_secret(x_admin_secret)
    from services.seo_intelligence.dataforseo_client import (
        DFS_CONNECTION_KEY, DataForSEOClient, access_state_of, as_dfs_error)
    from shared.llm_client import connections as conn_registry

    threshold = await dfs_balance_threshold(request.app.state.pool)
    # AA-642 (S263 L2, B1): DataForSEO switched off in the admin = no call, not even the free balance read.
    if not await conn_registry.provider_enabled(DFS_CONNECTION_KEY, db=request.app.state.pool):
        logger.info("admin_dfs_balance_check_skipped", reason="switched_off")
        return {"balance_usd": None, "currency": None, "threshold_usd": threshold, "below_threshold": False,
                "alerted": False, "fetched_at": None,
                "skipped": conn_registry.switched_off_reason(DFS_CONNECTION_KEY)}
    try:
        money = await DataForSEOClient().fetch_balance()
    except Exception as e:
        logger.error("dfs_balance_check_fetch_failed", error=str(e))
        # the daily check is DataForSEO's probe: last_probe_at, and the state a 401 / 402 / 403 proves
        await conn_registry.note_provider_access(DFS_CONNECTION_KEY, access_state_of(as_dfs_error(e)), probed=True)
        raise HTTPException(status_code=502, detail=f"DataForSEO balance read failed: {e}")
    await conn_registry.note_provider_access(DFS_CONNECTION_KEY, "ok", probed=True)

    balance = money.get("balance")
    if balance is None:
        raise HTTPException(status_code=502, detail="DataForSEO balance read returned no balance")
    balance = float(balance)
    currency = money.get("currency")
    below = balance < threshold

    pool = request.app.state.pool
    snapshot = await record_balance_snapshot(
        pool, balance_usd=balance, currency=currency,
        below_threshold=below, threshold_usd=threshold, raw=money,
    )
    alerted = False
    if below:
        async with pool.acquire() as conn:
            alerted = await _maybe_alert_low_balance(conn, balance, threshold, currency=currency,
                                                     fetched_at=_iso_or_none(snapshot.get("fetched_at")))

    logger.info("admin_dfs_balance_checked", balance=balance, threshold=threshold,
                below=below, alerted=alerted)
    return {
        "balance_usd": balance,
        "currency": currency,
        "threshold_usd": threshold,
        "below_threshold": below,
        "alerted": alerted,
        "fetched_at": snapshot.get("fetched_at"),
    }


@router.get("/dfs-balance", summary="Latest stored DataForSEO balance (no live DFS call)")
async def get_dfs_balance(request: Request):
    pool = request.app.state.pool
    latest = await read_latest_balance(pool)
    threshold = await dfs_balance_threshold(pool)
    if not latest:
        return {"balance_usd": None, "currency": None, "threshold_usd": threshold,
                "below_threshold": False, "fetched_at": None, "has_data": False}
    balance = latest.get("balance_usd")
    # Recompute the low flag against the CURRENT threshold (may differ from when it was stored).
    below = balance is not None and float(balance) < threshold
    return {
        "balance_usd": balance,
        "currency": latest.get("currency"),
        "threshold_usd": threshold,
        "below_threshold": below,
        "fetched_at": latest.get("fetched_at"),
        "has_data": True,
    }


# ── AA-623 — AWS Cost Explorer actual spend: daily check + latest-snapshot read ────────────────
# Same job-then-read split as the DFS balance pair above (AA-627), for the same reason: Cost
# Explorer's own pricing API costs ~$0.01/request, so the External Spend page must never call it
# live per page view.
#   POST /admin/cost-explorer/check — fetches acc2/acc3's own CE data for a window
#       (acc2 directly, acc3 via the STS AssumeRole satellite role -- see
#       shared/aws_client/cost_explorer.py's module docstring for why there is no single
#       consolidated call) and stores one row per (account, service, day). Secret-gated.
#       NOTE: no scheduler calls this yet (unlike /admin/dfs-balance/check) -- today it only runs
#       from the page's "Refresh from AWS" button. 2 CE requests (~$0.02) per call, plus one acc2 request grouped
#       by the App tag for Platform › Cost per app (AA-884, ~$0.01).
#   GET  /admin/cost-explorer — reads stored days in the same window as the rest of the page
#       (never calls CE live per request), Bedrock vs infra split per account.


def _ce_days(since: datetime, until: datetime) -> tuple[date, date]:
    """Window -> CE's day-granular, End-exclusive [start, end). A rolling window ending mid-day
    (now) rounds out to include today's partial day."""
    end_d = until.date() if until.time() == datetime.min.time() else until.date() + timedelta(days=1)
    return since.date(), end_d


@router.post("/cost-explorer/check", summary="Fetch AWS Cost Explorer actual spend for a window")
async def check_cost_explorer(
    request: Request, x_admin_secret: str = Header(None),
    days: int = Query(7, ge=1, le=365), start: Optional[date] = None, end: Optional[date] = None,
):
    verify_admin_secret(x_admin_secret)

    start_d, end_d = _ce_days(*_resolve_window(days, start, end))
    try:
        result = fetch_all_accounts_cost(start_d.isoformat(), end_d.isoformat())
    except CostExplorerUnavailable:
        # AA-912: the exception text names every account's error (role ARN, account id) — server log only
        ref = log_exception_ref("cost_explorer_check_fetch_failed")
        raise HTTPException(status_code=502, detail=public_error("Cost Explorer read", ref))

    pool = request.app.state.pool
    written = await record_snapshot(pool, result["rows"])

    # AA-884 — the same window from acc2 grouped by the App cost-allocation tag (Platform › Cost per app): one more
    # CE request (~$0.01). Its failure is reported in `errors` and never fails the SERVICE check above.
    # AA-912: the per-account error text stays in the server log; the client gets a generic value per
    # key (same keys: acc2/acc3/acc2_app_tag) with a ref to find it.
    errors: dict[str, str] = {}
    if result["errors"]:
        ref = new_error_ref()
        logger.error("cost_explorer_check_account_errors", error_ref=ref, errors=result["errors"])
        errors = {acct: public_error("Cost Explorer read", ref) for acct in result["errors"]}
    app_rows = None
    try:
        from api.services.platform_cost import refresh_app_snapshot
        app_rows = (await refresh_app_snapshot(pool, start_d, end_d))["row_count"]
    except Exception:
        ref = log_exception_ref("cost_explorer_check_app_tag_failed")
        errors["acc2_app_tag"] = public_error("App-tag cost read", ref)

    logger.info("admin_cost_explorer_checked", row_count=written, app_tag_row_count=app_rows, errors=errors)
    return {
        "row_count": written,
        "app_tag_row_count": app_rows,
        "errors": errors,
        "period_start": start_d.isoformat(),
        "period_end_exclusive": end_d.isoformat(),
    }


# AA-998 — the admin names AWS accounts by their ID, never by the internal key. Every staff role may read it (no
# POLICY entry): the pages that show an account (Settings › Models, Cost Operations, Cost per app, Jobs) differ.
@router.get("/aws-accounts", summary="The AWS accounts the admin pages name, with their account IDs")
async def get_aws_accounts():
    return {"accounts": aws_accounts.account_directory()}


# AA-900 — LLM availability from recent real outcomes (llm_call_log successes + classified job failures), never a
# probe call. Every staff role may read it (no POLICY entry), like /llm-config on the same page.
@router.get("/llm-availability", summary="LLM availability from recent real outcomes (no probe call)")
async def get_llm_availability(request: Request, hours: int = Query(24, ge=1, le=168)):
    from api.services import llm_availability

    async with request.app.state.pool.acquire() as conn:
        return await llm_availability.read(conn, hours=hours)


# AA-1002 (gateway slice S1) — the LLM connection registry and its model deployments, read-only, no secret value.
# Admin only (POLICY: ai.admin): it names secrets, roles and endpoints. Off the routing path until slice S3.
@router.get("/llm-connections", summary="LLM connections and model deployments (read-only, no secret values)")
async def get_llm_connections(request: Request):
    from api.services import llm_connections

    async with request.app.state.pool.acquire() as conn:
        return await llm_connections.read(conn)


class LlmConnectionPatch(BaseModel):
    """AA-1002 (S4): the editable fields of a connection (api/services/llm_connections.EDITABLE). Only the fields
    sent are changed; an explicit null clears a nullable one. Identity (kind, auth mode, account, role, ExternalId,
    region, credential env) and data scope are not editable here (extra fields are refused). AA-1017 (D9, migration
    322): ``secret_name`` and ``base_url`` are accepted only to be refused with a readable 422 (they change by
    migration only); ``daily_credit_limit`` and ``low_balance_usd`` are the provider limits of 322."""
    model_config = {"extra": "forbid"}
    enabled: Optional[bool] = None
    secret_name: Optional[str] = Field(None, max_length=256,
                                       description="Read-only since migration 322: always refused (422).")
    base_url: Optional[str] = Field(None, max_length=512,
                                    description="Read-only since migration 322: always refused (422).")
    timeout_s: Optional[int] = Field(None, ge=1, le=900)
    max_retries: Optional[int] = Field(None, ge=0, le=5)
    max_concurrency: Optional[int] = Field(None, ge=1, le=1000)
    rpm_limit: Optional[int] = Field(None, ge=1, le=100000)
    monthly_budget_usd: Optional[float] = Field(None, ge=0, le=1_000_000)
    notes: Optional[str] = Field(None, max_length=2000)
    # AA-1002 (S10): the budget policy (shared.llm_connection_cost_policy, migration 317)
    budget_alert_pct: Optional[int] = Field(None, ge=1, le=100)
    budget_hard_stop: Optional[bool] = None
    usage_secret_name: Optional[str] = Field(None, max_length=256)
    usage_scope_id: Optional[str] = Field(None, max_length=128)
    # AA-1017 (migration 322): the provider limits (Geoapify credits a day; Jev / DataForSEO low-balance alert)
    daily_credit_limit: Optional[int] = Field(None, ge=0, le=10_000_000)
    low_balance_usd: Optional[float] = Field(None, ge=0, le=1_000_000)

    @model_validator(mode="after")
    def _something_to_change(self):
        if not self.model_fields_set:
            raise ValueError("send at least one field to change")
        for f in ("enabled", "budget_alert_pct", "budget_hard_stop"):
            if f in self.model_fields_set and getattr(self, f) is None:
                raise ValueError(f"{f} cannot be null")
        return self

    def changes(self) -> dict:
        out = {f: getattr(self, f) for f in self.model_fields_set}
        for f in ("secret_name", "base_url", "notes", "usage_secret_name", "usage_scope_id"):
            if isinstance(out.get(f), str):
                out[f] = out[f].strip() or None
        return out


# AA-1002 (gateway slices S2 / S4) — switch an LLM connection on or off and edit its limits (admin only, POLICY
# ai.admin; one audit row per change). Enabling refuses a policy problem or an unreadable secret (422). The worker reads
# the change within 5 minutes. AA-1017 (D9): the secret name and endpoint are migration-only (422).
@router.patch("/llm-connections/{connection_key}",
              summary="Change a provider connection: on/off and limits (admin-only, audited)")
async def patch_llm_connection(
    request: Request,
    connection_key: str,
    body: LlmConnectionPatch,
    x_admin_secret: str = Header(None),
    x_admin_user_id: Optional[str] = Header(None),
    x_admin_role: Optional[str] = Header(None),
):
    from api.services import llm_connections

    verify_admin_secret(x_admin_secret)
    admin_actor = x_admin_user_id or "unknown"
    changes = body.changes()
    try:
        async with request.app.state.pool.acquire() as conn:
            result = await llm_connections.update_connection(conn, connection_key, changes,
                                                             actor=f"admin:{admin_actor}", role=x_admin_role)
    except PermissionError as e:              # S279 thresholds L1: tighten-only (ai_ops)
        raise HTTPException(status_code=403, detail=str(e))
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except llm_connections.ConnectionToggleRefused as e:
        raise HTTPException(status_code=422, detail=str(e))
    except llm_connections.ConnectionEditUnavailable as e:
        raise HTTPException(status_code=503, detail=str(e))
    logger.info("admin_llm_connection_changed", connection_key=connection_key, fields=sorted(changes),
                changed=result["changed_fields"], admin_actor=admin_actor)
    if result.get("changed_fields"):
        await _wm_reverify(request, None, admin_actor)  # AA-900 W0: deployment rows are part of config_fp
    return result


# AA-1002 (gateway slice S10) — the month-to-date spend of each connection against its monthly budget and the nightly
# cost reconciliation rows (logged cost vs the provider's own figure). Admin only (POLICY ai.admin). Reads no secret.
@router.get("/llm-connections/costs",
            summary="LLM connection budgets (month to date) and the nightly cost reconciliation (admin-only)")
async def get_llm_connection_costs(request: Request, days: int = Query(14, ge=1, le=90)):
    from api.services import llm_connections

    async with request.app.state.pool.acquire() as conn:
        return await llm_connections.costs(conn, days=days)


class LlmCostReconcileRun(BaseModel):
    """AA-1002 (S10): the window of a manual reconcile run (complete UTC days ending with end_day, default
    yesterday). AA-1279: ``days`` left out = the nightly window setting cis.spend.llm_reconcile_nightly_days."""
    model_config = {"extra": "forbid"}
    days: Optional[int] = Field(None, ge=1, le=31)
    end_day: Optional[date] = None


# AA-1002 (gateway slice S10) — queue one llm_cost_reconcile run (admin only, POLICY ai.admin). $0: database reads, the
# stored Cost Explorer snapshot, and a provider usage API only for a connection that names a usage key.
@router.post("/llm-connections/reconcile",
             summary="Queue an LLM cost reconciliation run (admin-only, $0)")
async def post_llm_cost_reconcile(
    request: Request,
    body: Optional[LlmCostReconcileRun] = None,
    x_admin_secret: str = Header(None),
    x_admin_user_id: Optional[str] = Header(None),
):
    from api.services import llm_connections

    verify_admin_secret(x_admin_secret)
    run = body or LlmCostReconcileRun()
    actor = f"admin:{x_admin_user_id or 'unknown'}"
    try:
        result = await llm_connections.start_reconcile(request.app.state.pool, days=run.days, end_day=run.end_day,
                                                       actor=actor)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    logger.info("admin_llm_cost_reconcile_queued", job_id=result["job_id"], days=result["days"], admin_actor=actor)
    return result


class LlmConnectionTest(BaseModel):
    """AA-1002 (S4): which model to test (a deployment of it on the connection); none = the cheapest text model."""
    model_config = {"extra": "forbid"}
    model_key: Optional[str] = Field(None, max_length=64, pattern=r"^[a-z0-9][a-z0-9.-]{0,62}$")
    # AA-1018 part 2: the output budget of the test call (default 32; a reasoning model such as Kimi K3 spends a
    # short budget thinking and returns no text). Capped at TEST_MAX_TOKENS_LIMIT (512): still well under $0.01.
    max_tokens: Optional[int] = Field(None, ge=1, le=512)


# AA-1002 (gateway slice S4) — one small real call on a connection (admin only, POLICY ai.admin). Paid (a few tokens,
# well under $0.001 at catalog prices), logged in shared.llm_call_log (stage adhoc_conn_test) and audited. A provider
# failure is the answer (200, ok=false + its class); 404 unknown connection, 422 nothing testable / policy problem.
@router.post("/llm-connections/{connection_key}/test",
             summary="Test an LLM connection with one small real call (admin-only, logged, audited)")
async def test_llm_connection(
    request: Request,
    connection_key: str,
    body: Optional[LlmConnectionTest] = None,
    x_admin_secret: str = Header(None),
    x_admin_user_id: Optional[str] = Header(None),
):
    from api.services import llm_connections

    verify_admin_secret(x_admin_secret)
    admin_actor = x_admin_user_id or "unknown"
    try:
        result = await llm_connections.test_connection(
            request.app.state.pool, connection_key, model_key=body.model_key if body else None,
            actor=f"admin:{admin_actor}", max_tokens=body.max_tokens if body else None)
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except llm_connections.ConnectionToggleRefused as e:
        raise HTTPException(status_code=422, detail=str(e))
    logger.info("admin_llm_connection_tested", connection_key=connection_key, model_key=result["model_key"],
                ok=result["ok"], error_class=result.get("error_class"), admin_actor=admin_actor)
    return result


@router.get("/cost-explorer", summary="Stored AWS Cost Explorer spend for a window (no live CE call)")
async def get_cost_explorer(
    request: Request, days: int = Query(7, ge=1, le=365),
    start: Optional[date] = None, end: Optional[date] = None,
):
    start_d, end_d = _ce_days(*_resolve_window(days, start, end))
    pool = request.app.state.pool
    data = await read_cost_range(pool, start_d, end_d)
    window = {"period_start": start_d.isoformat(), "period_end_exclusive": end_d.isoformat()}
    if not data:
        return {**window, "accounts": [], "services": [], "total_usd": None, "bedrock_usd": None,
                "fetched_at": None, "has_data": False}
    return {**window, **data, "has_data": True}


# ── AA-665 C3 — Cost Operations › Overview: month-end forecast vs budget (DB only, no live CE call) ────────────────


@router.get("/cost-ops/forecast", summary="Month-end spend forecast vs budget per provider and AWS account")
async def get_cost_ops_forecast(request: Request, month: Optional[str] = Query(None, pattern=r"^\d{4}-\d{2}$")):
    from api.services import cost_explorer_daily, cost_ops
    try:
        out = await cost_ops.cost_forecast(request.app.state.pool, month)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    return await cost_explorer_daily.with_freshness(request.app.state.pool, out)  # AA-1127 C2: the "stale" badge


@router.get(
    "/unmapped-market-requests",
    summary="Tenants waiting on a market outside DFS_LOCATION_MAP, grouped by country",
)
async def get_unmapped_market_requests(request: Request):
    """Read-only admin visibility (no admin-secret gate, same convention as GET /dfs-balance
    above — sits behind the FE's own requireAdmin() BFF layer). Empty list is the healthy/
    expected steady state (no tenant is currently waiting on an unsupported market). Tier 3
    (actually adding a market to DFS_LOCATION_MAP) stays a manual admin/code change — this
    endpoint only surfaces the queue, it does not act on it."""
    pool = request.app.state.pool
    requests = await list_unmapped_market_requests(pool)
    return {"requests": requests, "total_countries_waiting": len(requests)}


# ── AA-720 — Jev credit monitoring: daily canary + 402 sweep ───────────────────────────────────
# TypeSafe has no balance API (its OpenAPI exposes only the decide endpoint + a models list), so
# credit exhaustion only shows as a 402 billing_error on an actual call. decide() fails open, so a
# silent outage would otherwise go unnoticed (S209 China rerun). These two secret-gated endpoints
# are driven once a day by the same EventBridge->Lambda that runs /dfs-balance/check (AA-627); the
# Lambda just calls these extra paths with X-Admin-Secret. No scheduler lives in the app. The
# canary itself calls TypeSafe only through decide._call_jev (never a raw endpoint here), so the
# "only the gateway talks to TypeSafe" guard (test_aa660) still holds.
#   POST /admin/jev-canary/check — one tiny real decide-endpoint probe. On 402 the decide() breaker
#       trips and a throttled bell is raised even on a day with zero pipeline traffic. On success
#       the breaker is reset (credit is back).
#   POST /admin/jev/402-sweep    — counts decision_log rows that failed on a 402 in the last 24h
#       (catches a daytime outage that happened between canary runs) and raises the same throttled
#       bell if any are found.
# AA-845: decide() logs a 402 billing_error as 'credit_exhausted' and the calls it then skips as
# 'credit_exhausted (breaker open)' — neither text contains '402'. Matching only '%402%' made the
# sweep blind to the real path: on 10/10/2026 it would have counted 0 of 5,683 such rows. '%402%'
# stays for a 402 without billing_error (raise_for_status text, the 03/10 incident shape).
# `n` counts every such row of the last 24 h (the outage's size, for the log). Only `n_open` raises the bell:
# the real 402s (not the '(breaker open)' skips) written after both the latest recorded top-up and the latest
# successful canary ($1, NULL when none since this api process started). Without that cut, the 06:15 run after a
# top-up raised a new "credit exhausted" bell + e-mail from the previous afternoon's rows right after its own
# canary had proved the credit was back (S246 review of AA-845). A breaker-open row only ever follows a real 402
# in the same process (or a canary 402, which alerts itself), so leaving it out of the cut hides no outage, and it
# keeps the cooldown's skips written after a quick top-up from re-alerting the next morning.
_JEV_402_SWEEP_SQL = """
    WITH cut AS (
        SELECT greatest(
                   coalesce((SELECT max(created_at) FROM shared.jev_credit_topup), '-infinity'::timestamptz),
                   coalesce($1::timestamptz, '-infinity'::timestamptz)) AS after_ts
    )
    SELECT count(*) AS n, max(l.created_at) AS last_seen,
           count(*) FILTER (WHERE l.error NOT LIKE '%(breaker open)%' AND l.created_at > cut.after_ts) AS n_open
      FROM shared.decision_log l CROSS JOIN cut
     WHERE l.zone = 'error'
       AND (l.error LIKE 'credit_exhausted%' OR l.error LIKE '%402%')
       AND l.created_at >= now() - interval '24 hours'
"""
# AA-845: when the canary last proved the credit present (a billable call), in this api process. The daily
# Lambda calls the canary and then the sweep in one run, so the sweep sees it. Process memory, not a table:
# with two api tasks (a rolling deploy) the sweep may land on the other task and fall back to the top-up cut.
_last_canary_ok_at: Optional[datetime] = None


JEV_CANARY_STAGE = "adhoc_jev_canary"


async def _log_jev_canary_call(pool, data: dict) -> None:
    """AA-642 (S0): the canary is a billed TypeSafe call, so it writes its llm_call_log row like decide() does
    (provider typesafe, role decide since AA-1025 D3, input tokens only) — before, it was spend no ledger or Jev cap
    saw.
    record_call_with_pool never raises (a failed write is a warning)."""
    from shared.llm_client import decide as decide_mod
    from shared.llm_client.call_log import record_call_with_pool

    model, tokens, cost = decide_mod.jev_usage(data)
    await record_call_with_pool(pool, stage=JEV_CANARY_STAGE, role=decide_mod.JEV_ROLE, model=model,
                                tokens_in=tokens,
                                tokens_out=0, cost_usd=cost, provider="typesafe",
                                quality_signal={"source": "jev_canary"},
                                connection_key=decide_mod.JEV_CONNECTION_KEY)   # AA-642 (S263 L2): account set


@router.post("/jev-canary/check", summary="Daily Jev canary: one real decide-endpoint probe")
async def check_jev_canary(request: Request, x_admin_secret: str = Header(None)):
    global _last_canary_ok_at
    verify_admin_secret(x_admin_secret)
    from shared.llm_client import connections as conn_registry
    from shared.llm_client import decide as decide_mod

    pool = request.app.state.pool
    # AA-642 (S263 L2, B1): Jev switched off in the admin = no canary call either (the switch means nothing is sent).
    if not await decide_mod.jev_connection_enabled(pool):
        logger.info("admin_jev_canary_skipped", reason="switched_off")
        return {"credit_ok": None, "billing_error": False, "alerted": False, "skipped": decide_mod.JEV_SWITCHED_OFF,
                "breaker_open": decide_mod.jev_breaker_open(), "detail": None,
                "checked_at": datetime.now(timezone.utc).isoformat()}
    # AA-1025 H1a: the app's AI switched off in its app profile = no canary call either (nothing is sent).
    from shared.llm_client import app_profile
    off = await app_profile.ai_off_async(pool)
    if off is not None:
        logger.info("admin_jev_canary_skipped", reason="app_ai_off", app=off.app)
        return {"credit_ok": None, "billing_error": False, "alerted": False,
                "skipped": app_profile.refusal_text(off.app), "breaker_open": decide_mod.jev_breaker_open(),
                "detail": None, "checked_at": datetime.now(timezone.utc).isoformat()}
    # A minimal, cheap probe. We do not care about the verdict content — only whether the call is
    # billable (credit present) or raises JevBillingError (402).
    probe_questions = {"canary": {"type": "noul", "instructions": "Reply true.",
                                  "criteria": {"true_when": "always"}}}
    ok, billing_error, detail = True, False, None
    started = datetime.now(timezone.utc)
    try:
        data = await decide_mod._call_jev("Jev credit canary probe.", probe_questions)
        decide_mod.reset_jev_breaker()        # a billable call proves credit is back
        await _log_jev_canary_call(pool, data)
    except decide_mod.JevBillingError:
        ok, billing_error = False, True
        decide_mod._trip_jev_breaker()
    except Exception:
        # Any other error (schema/timeout) still means the call was BILLABLE (it passed billing),
        # so credit is present — the canary only fails on billing_error. AA-912: the upstream text
        # stays in the server log.
        detail = public_error("Jev canary probe", log_exception_ref("admin_jev_canary_probe_error"))
    alerted = False
    if billing_error:
        async with pool.acquire() as conn:
            alerted = await decide_mod.maybe_alert_jev_credit(conn, source="canary")
    else:
        _last_canary_ok_at = started          # AA-845: the sweep's cut (see _JEV_402_SWEEP_SQL)
    # AA-642 (S263 L2, B1): the canary is Jev's probe: last_probe_at, and the access state its answer proves
    # (credit present = ok, 402 = quota_exhausted; another failure proves nothing lasting: the time only).
    await conn_registry.note_provider_access(
        decide_mod.JEV_CONNECTION_KEY, "quota_exhausted" if billing_error else ("ok" if detail is None else None),
        probed=True)
    logger.info("admin_jev_canary_checked", credit_ok=not billing_error, alerted=alerted,
                breaker_open=decide_mod.jev_breaker_open())
    return {
        "credit_ok": not billing_error,
        "billing_error": billing_error,
        "alerted": alerted,
        "breaker_open": decide_mod.jev_breaker_open(),
        "detail": detail,
        "checked_at": started.isoformat(),
    }


@router.post("/jev/402-sweep", summary="Daily sweep of decision_log for 402 billing errors")
async def sweep_jev_402(request: Request, x_admin_secret: str = Header(None)):
    verify_admin_secret(x_admin_secret)
    from shared.llm_client import decide as decide_mod

    pool = request.app.state.pool
    async with pool.acquire() as conn:
        row = await conn.fetchrow(_JEV_402_SWEEP_SQL, _last_canary_ok_at)
        n = int(row["n"]) if row and row["n"] is not None else 0
        n_open = int(row["n_open"]) if row and row["n_open"] is not None else 0
        last_seen = row["last_seen"] if row else None
        alerted = await decide_mod.maybe_alert_jev_credit(conn, source="402_sweep") if n_open > 0 else False
    logger.info("admin_jev_402_sweep", errors_24h=n, open_402s=n_open, alerted=alerted)
    return {
        "errors_24h": n,
        # AA-845: real 402s after the latest top-up and the latest successful canary; only these raise the bell.
        "open_402s": n_open,
        "last_seen": last_seen.isoformat() if last_seen else None,
        "alerted": alerted,
    }
