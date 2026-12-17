"""
services/acp_contract/a3_atomize.py — A3 (platform) atomize.

Atomize runs ONLY at A3 (platform), once per tour when it is published to Master
(`a3_atomize` job from services/export/handler.py::process_export()) or when an admin re-runs it
(POST /admin/atoms/atomize). Tenants NEVER atomize — a tenant rewrites a tour (T2/T3) and then
uses the platform atoms, Segments, routes and hubs of that tour (AA-526, 04/09/2026). Every atom
produced here carries owner_scope = "platform".

This module was split out of services/acp_produce/tenant_pipeline.py (AA-757, S224): the names
there still said "T5"/"tenant" (pre-AA-526) and misled S224. tenant_pipeline.py now keeps only
the T3 (tenant rewrite QA) functions. The atomize entry point, the per-day and whole-tour paths,
`ground_day_atoms`, `atom_subject_key`, `ATOM_STAGE`/`ATOM_Q`, `_atom_forbidden_words`,
`_strip_atom_action` and their private helpers moved here unchanged in behaviour.

Decisions (unchanged, carried from the pre-AA-757 code):
- The day fingerprint's "model" input is read from the live `a3_atomize` stage config
  (`_a3_cfg.model_id`) at the top of `_atomize_per_day()`, NOT a hardcoded constant, so a model
  change (e.g. Sonnet->Haiku at AA-619, Haiku->GPT-6 Luna at AA-757) correctly invalidates every
  day's fingerprint and the atoms re-atomize with the new model (AA-508/AA-619).
- Atomize goes through the LLM gateway (`LLMClient.generate(stage="a3_atomize")`) since AA-757
  (#642), so the admin stage route (fallback + shadow) applies and a non-Claude model can be
  selected. Before that it called `invoke_claude` directly.
"""
from __future__ import annotations

import asyncio
import json
import uuid
from datetime import datetime
from typing import Callable

import structlog

from services.acp_shared.atom_extraction import (
    SYSTEM_PROMPT as _SYSTEM_PROMPT,
    build_day_user_prompt as _build_day_user_prompt,
    checkable_evidence as _checkable_evidence,
    is_logistics_atom as _is_logistics_atom,
    build_user_prompt as _build_user_prompt,
    content_hash_atom_id as _content_hash_atom_id,
    day_fingerprint as _day_fingerprint,
    derive_atom_text as _derive_atom_text,
    source_hash as _source_hash,
    atoms_from_reply as _atoms_from_reply,
)
from services.acp_contract.served_version import AtomizeSuperseded, hold_served_version, staff_deleted_atoms
from services.content_generation.itinerary_utils import parse_canonical_itinerary_days
from shared.llm_client import batch_lane
from shared.llm_client.client import LLMClient
from shared.llm_client.models import LLMRequest
from shared.llm_client.role_config import get_stage_config
from shared.llm_client.call_log import attributed, billed_fields, record_call_with_pool, record_unusable
from shared.llm_client.decide import decide
from shared.llm_client.errors import is_truncated
from shared.llm_client.token_floor import route_ended_on_cut

logger = structlog.get_logger()

# AA-757 — atomize is A3 platform only; owner_scope is always this constant (tenants never
# atomize). Was `run_t5_atomize`'s own `tenant_id` param, which every caller only ever passed
# "platform" since AA-526.
OWNER_SCOPE = "platform"

_MASTER_TENANT_ID = "00000000-0000-0000-0000-000000000001"


# AA-526 — record_call_with_pool(tenant_id=...)'s INSERT casts the value `$1::uuid`, so the
# owner_scope string "platform" (a non-UUID) would silently fail that INSERT on every atomize LLM
# call (swallowed by that function's own try/except, but a real loss of cost/usage visibility for
# a stage that runs on every published tour). Logged with no tenant attribution instead.
def _llm_log_tenant_id(owner_scope: str) -> str | None:
    try:
        uuid.UUID(owner_scope)
        return owner_scope
    except (ValueError, AttributeError, TypeError):
        return None  # not a real tenant (e.g. "platform") — log with no tenant attribution


async def _atom_forbidden_words(pool, owner_scope: str) -> list[str]:
    """S218 audit: the forbidden list (AA core + the owner's brand words) atoms must not carry —
    platform atoms use the AA master brand. 863/14,091 platform atoms held "explore" etc. because
    atoms were extracted before the AA-738 strip existed. Never raises: a lookup failure means no
    strip, not a failed atomize."""
    from services.content_generation.forbidden_words import all_forbidden
    tenant = _MASTER_TENANT_ID if owner_scope == "platform" else owner_scope
    try:
        async with pool.acquire() as conn:
            raw = await conn.fetchval(
                "SELECT forbidden_words FROM shared.tenant_brand_rules WHERE tenant_id = $1::uuid "
                "AND is_active ORDER BY (brand_name = 'default') DESC, version DESC LIMIT 1", tenant)
        words = json.loads(raw) if isinstance(raw, str) else raw
        return all_forbidden(words if isinstance(words, list) else [])
    except Exception as e:  # noqa: BLE001 — best effort, see docstring
        logger.warning("atom_forbidden_words_lookup_failed", owner_scope=owner_scope, error=str(e)[:200])
        return all_forbidden([])


def _strip_atom_action(action: str, words: list[str]) -> str:
    """Substitution-only strip of one atom's action (AA-738 map; no sentence drop — an action is a
    phrase). A word with no safe substitute is left as is."""
    if not action or not words:
        return action
    from services.content_generation.forbidden_strip import strip_forbidden
    out, _ = strip_forbidden({"action": action}, words)
    return out.get("action", action)


# AA-645 (S250) — one atomize read per day (or per tour on the legacy path) gets a second LLM call when the
# first raises or returns JSON that does not parse. S250 Thailand wave: tour 7dbbc234 lost a day to "Expecting
# property name enclosed in double quotes: line 183" and the job still ended "succeeded", so it was never retried.
# AA-1053: a reply cut at the token ceiling is NOT re-asked here. The gateway owns that retry (token_floor.py: the
# same route model once more at double the ceiling, 4096 -> 8192, the ceiling this module's own re-ask used before);
# a read still cut after it has failed, and a second ask would bill the same cut again.
_MAX_TOKENS = 4096
_READ_ATTEMPTS = 2


class AtomizeIncomplete(RuntimeError):
    """A3 atomize ended with day(s) (or the whole legacy read) still failed after the in-call retry. Raised by the
    `a3_atomize` job so its max_attempts applies: the next attempt re-reads only the failed days (the others
    already have their fingerprint row). Retryable on purpose (not NonRetryable)."""

    def __init__(self, result: dict):
        super().__init__(result.get("error") or "a3 atomize failed")
        self.result = result


class AtomizeStopped(Exception):
    """AA-993 G3: the `a3_atomize` job was cancelled (a deploy released it) while its thread was still running; the
    thread stops at the next day boundary (or between the later steps) instead of running on next to the attempt that
    re-claims the job. Atoms and fingerprints of the days already read stay committed; the next run skips them."""


async def _ask_atoms(prompt: str, role: str, *, event: str, log_fields: dict, signal_extra: dict | None = None,
                     prefetch: bool = False):
    """Up to `_READ_ATTEMPTS` gateway calls for one atomize read. Returns (atoms, llm_result, attempt, error):
    atoms is None when every attempt failed. Every billed reply that did not parse gets its own billed_unusable
    llm_call_log row here (AA-927); the caller writes the row of the reply it uses. `event` keeps the log names
    the paths had before (`<event>_llm_failed`, `<event>_parse_failed`). AA-1053: a cut read (a reply still cut after
    the gateway's truncation retry, or a cut that raised) ends the loop: only the gateway retries a cut."""
    max_tokens = _MAX_TOKENS
    error = None
    if prefetch:
        # AA-1076: a re-atomize wave sent this day through the gateway batch lane; its reply (already ledgered by the
        # batch) answers attempt 1 when it is for exactly this prompt and parses. Anything else reads live below.
        seeded = batch_lane.prefetched("a3_atomize", _SYSTEM_PROMPT, prompt)
        if seeded is not None:
            try:
                return _atoms_from_reply(seeded.content), seeded, 1, None
            except (ValueError, KeyError, TypeError) as e:
                logger.warning(f"{event}_batch_reply_unparsed", **log_fields, error=str(e)[:200])
    for attempt in range(1, _READ_ATTEMPTS + 1):
        try:
            # AA-757 — through the gateway: stage "a3_atomize" (admin route/fallback/shadow), no model_tier so
            # the stage config picks the model.
            llm_result = await asyncio.to_thread(
                LLMClient().generate,
                LLMRequest(system_prompt=_SYSTEM_PROMPT, user_prompt=prompt,
                           stage="a3_atomize", max_tokens=max_tokens),
            )
        except Exception as e:
            error = f"{type(e).__name__}: {e}"
            logger.error(f"{event}_llm_failed", **log_fields, attempt=attempt,
                         error_type=type(e).__name__, error=str(e))
            if route_ended_on_cut(e):
                # AA-1053: a rung of the route ended on a cut (refused, or billed unusable: RouteUnusableReply /
                # the route's aggregate error); the gateway already gave it its one truncation retry.
                return None, None, attempt, error
            continue
        try:
            atoms = _atoms_from_reply(llm_result.content)
            return atoms, llm_result, attempt, None
        except (ValueError, KeyError, TypeError) as e:
            cut = is_truncated(llm_result.stop_reason)
            error = (f"invalid atom JSON from model (reply cut at its token ceiling): {e}" if cut
                     else f"invalid atom JSON from model: {e}")
            logger.error(f"{event}_parse_failed", **log_fields, attempt=attempt,
                         stop_reason=llm_result.stop_reason, max_tokens=max_tokens, error=str(e),
                         gateway_retry_max_tokens=getattr(llm_result, "truncation_retry_max_tokens", None))
            await record_unusable(llm_result, stage="a3_atomize", role=role, error=e,  # AA-927
                                  tenant_id=_llm_log_tenant_id(OWNER_SCOPE),
                                  quality_signal_extra={**(signal_extra or {}), "attempt": attempt})
            if cut:
                # AA-1053: still cut after the gateway's one truncation retry: the read failed, no ask of our own.
                return None, None, attempt, error
    return None, None, _READ_ATTEMPTS, error


def atomize_row(tour_id: str, rewritten: dict) -> dict:
    """The tour row the atomize prompts are built from (run_a3_atomize; AA-1076: the batch lane's A3 consumer builds
    the same row, so a batch day prompt is byte-identical to the live one)."""
    return {
        "id": tour_id,
        "name": rewritten.get("name") or "",
        "aa_summary": rewritten.get("summary") or "",
        "aa_highlights": rewritten.get("highlights") or [],
        "itinerary_source": rewritten.get("itineraries") or "",
    }


# AA-1058: every a3_atomize ledger row (and the Jev atom check below it) names the tour.
@attributed(tour_id=lambda *a, **k: k["tour_id"] if "tour_id" in k else a[0])
async def run_a3_atomize(
    tour_id: str, rewritten: dict, pool, country: str = "",
    version_id: str | None = None, force: bool = False,
    should_stop: Callable[[], bool] | None = None,
    force_since: datetime | None = None,
) -> dict:
    """A3 atomize — decompose atoms from a published Master Content tour, owner_scope="platform".
    Reuses AA-299's proven prompt/parse pipeline (services/acp_shared/atom_extraction.py:
    _build_user_prompt, _SYSTEM_PROMPT, _atoms_from_reply) and the gateway (LLMClient.generate).

    tour_id MUST be silver_aa_internal.raw_tours.tour_id (acp_contract.tour_atoms.tour_id's FK
    target) — the caller passes published_tours.tour_id (same value), not tenant_tour_versions.id
    or published_tours.id.

    AA-445-02 / AA-754 — country: the tour's raw_tours.country. It used to drive the
    competitor-index lookup for distinctiveness scoring; AA-754 removed that end-to-end, so the
    param is now retained only for call-site compatibility and is no longer read.

    AA-508 — dispatches to one of two paths, per STEP0/STEP0b (docs/claude_audit/AA-508-step0*.md):

    - `_atomize_per_day()`: the new default. Splits `rewritten["itineraries"]` into individual
      days (parse_canonical_itinerary_days()), then atomizes/fingerprints/UPSERTs one day at a
      time instead of the whole tour in one shot. Requires `version_id` (the fingerprint table's
      key, acp_contract.atomize_day_fingerprint) — the one real call site always has it.
    - `_atomize_whole_tour_legacy()`: the pre-AA-508 behavior, byte-for-byte. Used when the
      itinerary isn't in canonical day format (parse_canonical_itinerary_days() returns {}) or
      `version_id` is omitted (defensive).

    AA-645 step 0 — `force=True` (the admin promote of an older version) re-reads every day even when the version's
    day fingerprints match, and the legacy path ignores its whole-tour hash skip: making a version current again must
    bring back that version's atoms. Both paths now also retire atoms the new text no longer has: the per-day path
    soft-deletes atoms on a day the itinerary no longer has (C6) and legacy rows with no day; the legacy path
    soft-deletes the tour's earlier atoms after a successful read (L1: its ids are random, so nothing was ever
    replaced).

    AA-993 G3 — `should_stop()` (the job's cancel event) is asked before each day's read; True raises AtomizeStopped.
    A day already being read finishes (its atoms and fingerprint row commit together), so a stop never leaves a half
    day. The legacy whole-tour path is one read, asked once before it. `force_since` (per-day path only): see
    `_atomize_per_day`.

    AA-1428 (S314) — the atoms follow the version the tour SERVES. A run of a version that is not (or no longer) the
    served one writes nothing (more) and returns status "superseded": checked before the first read and again in the
    transaction of every write (services/acp_contract/served_version.py). A paid read that came back too late is still
    in the ledger. An atom staff deleted stays deleted when the text names it again.
    """
    try:
        async with pool.acquire() as conn:
            await hold_served_version(conn, tour_id, version_id)
        return await _atomize(tour_id, rewritten, pool, country, version_id, force, should_stop, force_since)
    except AtomizeSuperseded as exc:
        logger.info("a3_atomize_superseded", tour_id=tour_id, version_id=version_id, served_version_id=exc.served)
        return {"status": "superseded", "atom_count": 0, "served_version_id": exc.served}


async def _atomize(tour_id: str, rewritten: dict, pool, country: str, version_id: str | None, force: bool,
                   should_stop: Callable[[], bool] | None, force_since: datetime | None) -> dict:
    """The run behind `run_a3_atomize`: per day, or the legacy whole-tour read."""
    row = atomize_row(tour_id, rewritten)
    # Whole-tour hash — AA-508 keeps this (STEP0 build-task instruction: "giữ lại source_hash
    # cấp-tour hiện có làm fallback/audit"). Still written onto every atom row either path
    # produces; no longer what decides skip-or-not in the per-day path (the fingerprint table
    # does), but still readable for audit/debugging and still what the legacy path skips on.
    source_hash = _source_hash(row)

    forbidden_words = await _atom_forbidden_words(pool, OWNER_SCOPE)   # S218 audit
    days = parse_canonical_itinerary_days(row["itinerary_source"])
    if not days or not version_id:
        stop_if_asked(should_stop, tour_id, "legacy_read")
        return await _atomize_whole_tour_legacy(tour_id, row, source_hash, pool, country,
                                                forbidden_words=forbidden_words, force=force,
                                                version_id=version_id)
    return await _atomize_per_day(
        tour_id, version_id, row, days, source_hash, pool, country,
        forbidden_words=forbidden_words, force=force, should_stop=should_stop, force_since=force_since,
    )


def stop_if_asked(should_stop: Callable[[], bool] | None, tour_id: str, before: str) -> None:
    """AA-993 G3: raise AtomizeStopped when the job asked this run to stop (its cancel event is set)."""
    if should_stop is not None and should_stop():
        logger.info("a3_atomize_stopped", tour_id=tour_id, before=before)
        raise AtomizeStopped(f"a3 atomize of {tour_id} stopped before {before} (job cancelled)")


# AA-645 step 0 (C6) — atoms on a day the current itinerary no longer has (v2 rewrote 4 days into 1: days 2–4 kept
# live atoms that TripPlanner tour detail, the Slate and T8 seeds still served), and legacy-path atoms with no day.
_RETIRE_ORPHAN_DAYS_SQL = """
    UPDATE acp_contract.tour_atoms SET deleted = true, updated_at = now()
    WHERE tour_id = $1::uuid AND owner_scope = $2 AND NOT deleted
      AND (itinerary_day IS NULL OR NOT (itinerary_day = ANY($3::smallint[])))
"""

# AA-645 step 0 (L1) — the legacy path inserts random ids, so after a successful read every earlier live atom of the
# tour is replaced by this read's rows.
_RETIRE_REPLACED_SQL = """
    UPDATE acp_contract.tour_atoms SET deleted = true, updated_at = now()
    WHERE tour_id = $1::uuid AND owner_scope = $2 AND NOT deleted AND NOT (atom_id = ANY($3::text[]))
"""


def _raise_if(exc: Exception | None) -> None:
    if exc is not None:
        raise exc


def _rowcount(status) -> int:
    try:
        return int(str(status).split()[-1])
    except (ValueError, IndexError):
        return 0


async def _retire_orphan_days(pool, tour_id: str, day_numbers, version_id: str | None = None) -> int:
    async with pool.acquire() as conn, conn.transaction():
        await hold_served_version(conn, tour_id, version_id, lock=True)
        status = await conn.execute(_RETIRE_ORPHAN_DAYS_SQL, tour_id, OWNER_SCOPE, sorted(int(d) for d in day_numbers))
    n = _rowcount(status)
    if n:
        logger.info("a3_atomize_orphan_days_retired", tour_id=tour_id, atoms=n, days=sorted(day_numbers))
    return n


async def _write_legacy_read(conn, tour_id: str, atoms: list[dict], source_hash: str,
                             forbidden_words: list[str] | None) -> tuple[int, int]:
    """One whole-tour read: insert its atoms (random ids) or the zero-atom marker, retire the earlier ones.
    Returns (atoms inserted, earlier atoms retired)."""
    inserted = 0
    kept_ids: list[str] = []
    if atoms:
        for atom in atoms:
            atom_id = f"atom_{uuid.uuid4().hex[:10]}"
            kept_ids.append(atom_id)
            place = atom.get("place") or ""
            action = _strip_atom_action(atom.get("action") or "", forbidden_words)   # S218 audit
            text = _derive_atom_text(place, action)
            await conn.execute("""
                INSERT INTO acp_contract.tour_atoms
                    (atom_id, tour_id, owner_scope, text, place, action, activity_type,
                     emotional_hook, visual_potential, persona_fit, season_note, starred,
                     deleted, weight, source_hash, itinerary_day,
                     created_at, updated_at)
                VALUES ($1, $2::uuid, $3, $4, $5, $6, $7, $8, $9, $10::jsonb, $11, $12, $13,
                        $14, $15, $16, now(), now())
            """, atom_id, tour_id, OWNER_SCOPE, text, place or None, action or None,
                atom.get("activity_type"), atom.get("emotional_hook"),
                atom.get("visual_potential", 1), json.dumps(atom.get("persona_fit") or []),
                atom.get("season_note"), False, False, 1.0, source_hash,
                atom.get("itinerary_day"))
            inserted += 1
    else:
        marker_id = f"atom_marker_{uuid.uuid4().hex[:10]}"
        kept_ids.append(marker_id)
        await conn.execute("""
            INSERT INTO acp_contract.tour_atoms
                (atom_id, tour_id, owner_scope, text, starred, deleted,
                 is_empty_marker, weight, source_hash, created_at, updated_at)
            VALUES ($1, $2::uuid, $3, $4, $5, $6, $7, $8, $9, now(), now())
        """, marker_id, tour_id, OWNER_SCOPE,
            "(zero-atom marker — no content, see is_empty_marker)",
            False, False, True, 1.0, source_hash)
    # AA-645 step 0 (L1): this read replaces every earlier live atom of the tour (random ids never upsert).
    replaced = _rowcount(await conn.execute(_RETIRE_REPLACED_SQL, tour_id, OWNER_SCOPE, kept_ids))
    return inserted, replaced


async def _atomize_whole_tour_legacy(
    tour_id: str, row: dict, source_hash: str, pool, country: str,
    forbidden_words: list[str] | None = None, force: bool = False, version_id: str | None = None,
) -> dict:
    """Pre-AA-508 behavior, unchanged (see run_a3_atomize()'s own docstring for when this runs).
    Random atom_id, one LLM call for the whole itinerary, source_hash-over-the-whole-tour skip."""
    async with pool.acquire() as conn:
        latest_hash = await conn.fetchval(
            """SELECT source_hash FROM acp_contract.tour_atoms
               WHERE tour_id = $1::uuid AND owner_scope = $2
               ORDER BY created_at DESC LIMIT 1""",
            tour_id, OWNER_SCOPE,
        )
    if latest_hash is not None and latest_hash == source_hash and not force:
        logger.info("a3_atomize_skipped", tour_id=tour_id, owner_scope=OWNER_SCOPE,
                    reason="source unchanged (hash match)")
        return {"status": "skipped", "atom_count": 0}

    prompt = _build_user_prompt(row)
    # AA-757 — atomize runs through the gateway (LLMClient.generate), stage "a3_atomize", so the
    # admin stage route (fallback + shadow) applies and a non-Claude model can be selected. No
    # model_tier is passed: the stage config decides the model. _a3_cfg is still read for the
    # record_call role (the call itself no longer reads account_route — the gateway owns routing).
    _a3_cfg = await get_stage_config("a3_atomize")
    atoms, llm_result, attempt, error = await _ask_atoms(
        prompt, _a3_cfg.role, event="a3_atomize", log_fields={"tour_id": tour_id, "owner_scope": OWNER_SCOPE})
    if atoms is None:
        return {"status": "failed", "error": error}
    atoms = [a for a in atoms if not _is_logistics_atom(a.get("place") or "", a.get("action") or "")]  # S224

    # AA-754 — distinctiveness scoring was removed end-to-end. Atoms no longer carry a
    # distinctiveness value. The `country` param is retained for call-site compatibility but no
    # longer read here.
    superseded = None
    try:
        async with pool.acquire() as conn, conn.transaction():
            await hold_served_version(conn, tour_id, version_id, lock=True)   # AA-1428
            inserted, replaced = await _write_legacy_read(conn, tour_id, atoms, source_hash, forbidden_words)
    except AtomizeSuperseded as exc:
        superseded, inserted, replaced = exc, 0, 0     # the read was paid: its ledger row is written below
    if replaced:
        logger.info("a3_atomize_legacy_replaced", tour_id=tour_id, atoms=replaced)

    logger.info("a3_atomize_done", tour_id=tour_id, owner_scope=OWNER_SCOPE, atom_count=inserted)
    # AA-505 — real, computed quality_signal: how many atoms this exact call actually produced
    # vs. a zero-atom marker (a real proxy for a stage with no judge — see docs/implementation-
    # notes/AA-518.md).
    # AA-757 — cost/model/account/fallback/provider all come from the gateway response now
    # (LLMClient.generate computes cost + routing), not recomputed here from _a3_cfg.
    await record_call_with_pool(
        pool, stage="a3_atomize", role=_a3_cfg.role, model=llm_result.model_used,
        tokens_in=llm_result.input_tokens, tokens_out=llm_result.output_tokens,
        cost_usd=llm_result.cost_usd,
        tenant_id=_llm_log_tenant_id(OWNER_SCOPE),
        quality_signal={"atoms_extracted": inserted, "is_empty_marker": inserted == 0, "attempt": attempt},
        stop_reason=llm_result.stop_reason,
        account=llm_result.satellite_account, fallback_used=llm_result.fallback_used,
        provider=llm_result.provider, **billed_fields(llm_result),
    )
    _raise_if(superseded)
    return {"status": "success", "atom_count": inserted, "replaced_atoms_deleted": replaced}


# AA-694 A3-1 — atoms are "verbatim-derived" by prompt only. The Jev Question a3_atom_in_text
# (migration 188) checks each extracted atom against its day's text before it is stored; a
# confident no (enforce only, ADR 0007) drops it.
ATOM_STAGE = "a3_atomize"
ATOM_Q = "a3_atom_in_text"


def atom_subject_key(day_text: str, place: str, action: str) -> str:
    """The subject_key the a3_atom_in_text verdict is logged under: `atom:<md5(day_text)[:10]>:<label>`
    where label = derive_atom_text(place, action)[:200]. The single builder for this format — reused
    by ground_day_atoms (write) and the AA-756 atom soft-delete outcome hook (read)."""
    import hashlib

    text_key = hashlib.md5((day_text or "").strip().encode("utf-8")).hexdigest()[:10]
    label = _derive_atom_text(place or "", action or "")
    return f"atom:{text_key}:{label[:200]}"


async def ground_day_atoms(atoms: list[dict], day: dict, owner_scope: str, tour_id: str, day_num: int,
                           pool) -> list[dict]:
    """The atoms Jev does not confidently reject for this day's text (all of them in shadow)."""
    if not atoms:
        return atoms

    day_text = f"{day.get('title') or ''}\n{day.get('body') or ''}".strip()
    tenant = _llm_log_tenant_id(owner_scope)

    async def _keep(atom: dict) -> bool:
        key = atom_subject_key(day_text, atom.get("place") or "", atom.get("action") or "")
        dec = await decide(ATOM_STAGE, key, {"day_text": day_text, "atom": _derive_atom_text(
            atom.get("place") or "", atom.get("action") or "")}, [ATOM_Q], tenant_id=tenant, pool=pool)
        return not dec.rejected(ATOM_Q)

    keep = await asyncio.gather(*[_keep(a) for a in atoms])
    kept = [a for a, k in zip(atoms, keep) if k]
    if len(kept) < len(atoms):
        logger.info("a3_atomize_atoms_dropped_by_jev", tour_id=tour_id, day_number=day_num,
                    dropped=len(atoms) - len(kept), kept=len(kept))
    return kept


async def _write_day(conn, tour_id: str, version_id: str, day_num: int, day: dict, atoms: list[dict], fp: str,
                     source_hash: str, forbidden_words: list[str] | None) -> list[str]:
    """Store one day's read in the caller's transaction: its atoms (or the zero-atom marker), the retirement of the
    day's other atoms, and its fingerprint row. Returns the ids written."""
    staff_deleted = await staff_deleted_atoms(conn, tour_id) if atoms else set()
    new_atom_ids: list[str] = []
    if atoms:
        for atom in atoms:
            place = atom.get("place") or ""
            # S218 audit: strip before the content-hash id and text are derived.
            action = _strip_atom_action(atom.get("action") or "", forbidden_words)
            text = _derive_atom_text(place, action)
            # AA-610 — evidence: the verbatim source-text span `said` (atom_ranking.py)
            # should measure, not `text`'s place—action join. checkable_evidence()
            # falls back to the whole day's body if the model's quote doesn't actually
            # check out against it, per its own docstring — never None here.
            evidence = _checkable_evidence(atom.get("evidence") or "", day["body"])
            atom_id = _content_hash_atom_id(OWNER_SCOPE, tour_id, day_num, place, action)
            # ON CONFLICT never touches starred/weight — starred is a human curation
            # flag, weight is content_metrics.py's own learned value (usage-log-derived). AA-1428: an atom
            # staff deleted stays deleted ($18); one the pipeline had retired comes back.
            await conn.execute("""
                INSERT INTO acp_contract.tour_atoms
                    (atom_id, tour_id, owner_scope, text, place, action, evidence,
                     activity_type, emotional_hook, visual_potential, persona_fit,
                     season_note, starred, deleted, weight, source_hash, itinerary_day,
                     created_at, updated_at)
                VALUES ($1, $2::uuid, $3, $4, $5, $6, $7, $8, $9, $10, $11::jsonb, $12,
                        $13, $14, $15, $16, $17, now(), now())
                ON CONFLICT (atom_id) DO UPDATE SET
                    text = excluded.text, place = excluded.place,
                    action = excluded.action, evidence = excluded.evidence,
                    activity_type = excluded.activity_type,
                    emotional_hook = excluded.emotional_hook,
                    visual_potential = excluded.visual_potential,
                    persona_fit = excluded.persona_fit,
                    season_note = excluded.season_note,
                    source_hash = excluded.source_hash,
                    deleted = $18, updated_at = now()
            """, atom_id, tour_id, OWNER_SCOPE, text, place or None, action or None,
                evidence, atom.get("activity_type"), atom.get("emotional_hook"),
                atom.get("visual_potential", 1),
                json.dumps(atom.get("persona_fit") or []), atom.get("season_note"),
                False, False, 1.0, source_hash, day_num, atom_id in staff_deleted)
            new_atom_ids.append(atom_id)
    else:
        marker_id = _content_hash_atom_id(
            OWNER_SCOPE, tour_id, day_num, "__empty__", "__empty__",
        )
        await conn.execute("""
            INSERT INTO acp_contract.tour_atoms
                (atom_id, tour_id, owner_scope, text, starred, deleted,
                 is_empty_marker, weight, source_hash, itinerary_day, created_at, updated_at)
            VALUES ($1, $2::uuid, $3, $4, $5, $6, $7, $8, $9, $10, now(), now())
            ON CONFLICT (atom_id) DO UPDATE SET
                deleted = false, source_hash = excluded.source_hash, updated_at = now()
        """, marker_id, tour_id, OWNER_SCOPE,
            "(zero-atom marker — no content, see is_empty_marker)",
            False, False, True, 1.0, source_hash, day_num)
        new_atom_ids.append(marker_id)

    # AA-508 — this day's content changed (that's why it was in `to_ask`) and may now
    # produce FEWER atoms than a prior read of the same day did; soft-delete whichever of
    # THIS day's previously-live atoms this read did not reproduce. Mirrors aa-social-
    # media's own delete_missing() — soft, not hard, per this table's existing admin-PATCH
    # soft-delete convention (no hard DELETE precedent on tour_atoms).
    await conn.execute("""
        UPDATE acp_contract.tour_atoms SET deleted = true, updated_at = now()
        WHERE tour_id = $1::uuid AND owner_scope = $2 AND itinerary_day = $3
          AND NOT deleted AND atom_id != ALL($4::text[])
    """, tour_id, OWNER_SCOPE, day_num, new_atom_ids)

    await conn.execute("""
        INSERT INTO acp_contract.atomize_day_fingerprint
            (tenant_tour_version_id, day_number, fingerprint_hash, atomized_at)
        VALUES ($1::uuid, $2, $3, now())
        ON CONFLICT (tenant_tour_version_id, day_number) DO UPDATE SET
            fingerprint_hash = excluded.fingerprint_hash, atomized_at = now()
    """, version_id, day_num, fp)
    return new_atom_ids


async def _atomize_per_day(
    tour_id: str, version_id: str, row: dict, days: dict,
    source_hash: str, pool, country: str, forbidden_words: list[str] | None = None,
    force: bool = False, should_stop: Callable[[], bool] | None = None,
    force_since: datetime | None = None,
) -> dict:
    """AA-508 — one day at a time: fingerprint-gated skip (blocks the LLM call, not just logged
    after one), content-hash atom_id, real UPSERT. See atom_extraction.py::content_hash_atom_id()/
    day_fingerprint() for the two hash formulas and their reasoning vs. the reference repo's.

    Days are read SEQUENTIALLY, not concurrently (unlike aa-social-media's own 16-wide
    ThreadPoolExecutor) — AA-418's own prior investigation found concurrent invoke_claude() calls
    unverified-safe on this codebase's Bedrock satellite setup; one call at a time keeps this
    inside the pattern already load-tested here. A day that fails does not lose days already read:
    each day's atoms + fingerprint row are written (and committed) before moving to the next day.
    A day whose LLM call or JSON parse fails is asked once more right away (`_ask_atoms`, AA-645 S250); a day
    that still fails keeps no fingerprint row for itself, so the next call (the `a3_atomize` job's next attempt,
    see AtomizeIncomplete) re-asks exactly that day and only that day.

    AA-993 G3 review — `force_since` (the forced job's first-attempt start): under `force`, a day whose fingerprint
    matches AND was written at or after it was already re-read by this same job (an attempt a deploy released, or one
    that ended AtomizeIncomplete), so it is skipped instead of paid for again. Without it `force` re-reads every day.
    """
    # AA-619 — resolve the stage config ONCE, up front, so the day-fingerprint is keyed to the
    # SAME model the call below actually uses (read from DB config, not a hardcoded constant).
    # This is what makes a model change (e.g. Sonnet->Haiku, AA-619) correctly invalidate every
    # day's fingerprint so they re-atomize with the new model, instead of silently keeping the
    # old model's atoms.
    _a3_cfg = await get_stage_config("a3_atomize")

    async with pool.acquire() as conn:
        existing = await conn.fetch(
            """SELECT day_number, fingerprint_hash, atomized_at FROM acp_contract.atomize_day_fingerprint
               WHERE tenant_tour_version_id = $1::uuid""",
            version_id,
        )
    existing_fp = {r["day_number"]: r["fingerprint_hash"] for r in existing}
    read_at = {r["day_number"]: r.get("atomized_at") for r in existing}

    def _read_by_this_job(day_num: int) -> bool:
        at = read_at.get(day_num)
        return force_since is not None and at is not None and at >= force_since

    to_ask = []
    for day_num in sorted(days):
        day = days[day_num]
        fp = _day_fingerprint(day["title"], day["body"], _a3_cfg.model_id)
        if existing_fp.get(day_num) != fp or (force and not _read_by_this_job(day_num)):
            to_ask.append((day_num, day, fp))

    # AA-645 step 0 (C6): whatever is read below, a day this itinerary does not have keeps no live atom. Cheap (one
    # UPDATE), and done before the all-skipped return too.
    orphans = await _retire_orphan_days(pool, tour_id, days.keys(), version_id)

    if not to_ask:
        logger.info("a3_atomize_all_days_skipped", tour_id=tour_id, version_id=version_id,
                    day_count=len(days))
        return {
            "status": "skipped", "atom_count": 0,
            "days_total": len(days), "days_read": 0, "days_skipped": len(days),
            "orphan_atoms_deleted": orphans,
        }

    # AA-754 — distinctiveness scoring was removed end-to-end. Atoms no longer carry a
    # distinctiveness value. The `country` param is retained for call-site compatibility but no
    # longer read here.

    inserted = 0
    days_read = 0
    days_from_batch = 0
    days_failed = []
    day_errors: dict[str, str] = {}
    for day_num, day, fp in to_ask:
        stop_if_asked(should_stop, tour_id, f"day {day_num}")   # AA-993 G3: day boundary
        prompt = _build_day_user_prompt(row, day_num, day["title"], day["body"])
        atoms, llm_result, attempt, error = await _ask_atoms(
            prompt, _a3_cfg.role, event="a3_atomize_day",
            log_fields={"tour_id": tour_id, "version_id": version_id, "day_number": day_num},
            signal_extra={"day_number": day_num}, prefetch=True)
        if atoms is None:
            days_failed.append(day_num)
            day_errors[str(day_num)] = (error or "")[:300]
            continue

        atoms = [a for a in atoms if not _is_logistics_atom(a.get("place") or "", a.get("action") or "")]  # S224
        atoms = await ground_day_atoms(atoms, day, OWNER_SCOPE, tour_id, day_num, pool)   # AA-694 A3-1

        superseded = None
        try:
            async with pool.acquire() as conn, conn.transaction():
                await hold_served_version(conn, tour_id, version_id, lock=True)   # AA-1428
                new_atom_ids = await _write_day(conn, tour_id, version_id, day_num, day, atoms, fp, source_hash,
                                                forbidden_words)
            inserted += len(new_atom_ids) if atoms else 0
        except AtomizeSuperseded as exc:
            superseded, new_atom_ids = exc, []         # the read was paid: its ledger row is written below
        days_read += 1
        if batch_lane.already_ledgered(llm_result):
            # AA-1076: a gateway batch reply: the batch wrote its llm_call_log row (one per request) at ingest.
            days_from_batch += 1
            logger.info("a3_atomize_day_from_batch", tour_id=tour_id, day_number=day_num,
                        atoms_extracted=len(new_atom_ids))
            _raise_if(superseded)
            continue
        # AA-505 — per-day atom count, real and immediate (same reasoning as the legacy path).
        # AA-757 — cost/model/account/fallback/provider from the gateway response.
        await record_call_with_pool(
            pool, stage="a3_atomize", role=_a3_cfg.role, model=llm_result.model_used,
            tokens_in=llm_result.input_tokens,
            tokens_out=llm_result.output_tokens,
            cost_usd=llm_result.cost_usd,
            tenant_id=_llm_log_tenant_id(OWNER_SCOPE),
            quality_signal={"atoms_extracted": len(new_atom_ids), "day_number": day_num,
                             "is_empty_marker": not atoms, "attempt": attempt},
            stop_reason=llm_result.stop_reason,
            account=llm_result.satellite_account, fallback_used=llm_result.fallback_used,
            provider=llm_result.provider, **billed_fields(llm_result),
        )
        _raise_if(superseded)

    result = {
        "status": "failed" if days_failed else "success",
        "atom_count": inserted, "days_total": len(days),
        "days_read": days_read, "days_skipped": len(days) - len(to_ask),
        "orphan_atoms_deleted": orphans,
    }
    if days_from_batch:
        result["days_from_batch"] = days_from_batch      # AA-1076
    if days_failed:
        result["error"] = (
            f"day(s) {days_failed} failed to atomize "
            f"({days_read} day(s) succeeded and were kept)"
        )
        result["days_failed"] = days_failed
        result["day_errors"] = day_errors
    logger.info("a3_atomize_per_day_done", tour_id=tour_id, version_id=version_id, **{
        k: v for k, v in result.items() if k not in ("error", "day_errors")
    })
    return result
