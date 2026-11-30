"""
services.acp_angle_gate.service — T8 request lifecycle.

AA-522 (04/09/2026) — Luồng B removed. Every angle_gate_request is now created by
services.acp_shared.slate.pick_subject() (atom_id/trip_id/channel/subject_id all set at INSERT
time, from the picked Subject) — this module no longer creates requests itself. create_request()
(the old atom-only, no-Subject creation path) and set_channel() (the old post-angle-choice
Channel step, AA-469 Việc 4's workflow step 8) are both DELETED along with their FE — channel is
now always fixed from the Subject at creation, never chosen here. This also means the AA-451
slot-CTA prefill (_fetch_slot_cta()/_compute_and_persist_slot_cta(), which lived inside
set_channel()) is gone with it — pick_subject() does not populate `cta` either, so it stays NULL
for every real request today; services/acp_content_writing/service.py's own ask-the-tenant
fallback (MissingCTAError) is now the ONLY way a CTA gets resolved. See AA-522's implementation
notes for the full before/after and why this is an acceptable, deliberate simplification rather
than a regression (the slot-CTA prefill was already unreachable for the current Subject-driven
flow — channel being fixed at creation meant the FE's Channel-step card, its only caller, never
rendered for a Subject-driven request).

DB tables: acp_shared.angle_gate_request / angle_gate_option (migration 113, channel now
nullable per migration 126, subject_id migration 133).
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from uuid import UUID

import structlog

from services.acp_angle_gate.brand_audience import fetch_brand_audience
from services.acp_contract.segment_matching import live_segment_labels
from services.acp_shared.place_cards import ensure_place_cards
from services.acp_angle_gate.channel_style import get_channel_style
from services.acp_angle_gate.generate import generate_angles
from services.acp_angle_gate.goals import get_goal
from services.acp_angle_gate.ranking import rank_angles, verify_answers
from services.acp_angle_gate.route_digest import render_digest, route_moments, with_focus
from services.acp_shared.channel_spec import apply_spec, channel_spec, sanitize_best_final_style
from services.acp_planning.tenant_pool import fetch_tenant_trips
from services.acp_shared.atom_seed import atom_seed_text
from services.acp_shared.dfs_relevance import SearchDemandSignal, fetch_search_demand_signal, score_dfs_relevance
from services.acp_shared.real_questions import collect_real_questions
from services.acp_shared import walk_focus
from services.acp_shared.route_guard import request_route_segment_ids
from services.acp_shared.piece_history import fetch_piece_history

logger = structlog.get_logger()


class AngleGateError(Exception):
    """Base class for angle-gate lifecycle errors — this module's own domain errors, distinct
    from generate.py's AngleGenerationError (which propagates through unchanged when it happens
    mid-lifecycle, e.g. inside set_goal_and_generate())."""


class AtomNotFoundError(AngleGateError):
    pass


class RequestNotFoundError(AngleGateError):
    pass


class InvalidGoalError(AngleGateError):
    pass


class WrongStatusError(AngleGateError):
    """Raised when an action is attempted on a request in the wrong lifecycle state (e.g.
    choosing an angle before a goal has been set, or setting a goal twice)."""


_ATOM_QUERY = """
    SELECT atom_id, tour_id, text
    FROM acp_contract.v_active_tour_atoms
    WHERE atom_id = $1 AND owner_scope IN ('platform', $2) AND NOT deleted AND NOT is_empty_marker
"""

async def _fetch_atom_for_tenant(tenant_id: UUID, atom_id: str, pool) -> dict:
    """AA-567 correction: this docstring used to claim "tenant-scoped... not a new security
    pattern," following `tenant_pool.py`'s T7 precedent — that precedent does not actually apply
    here. T7's `owner_scope=tenant_id`-only convention answers a different question ("how many
    atoms has THIS tenant personally produced via their own T5 rewrite," matching Marketplace's
    inventory count) than this function does ("what is the text of the ONE atom this
    Slate-proposed Segment/Subject already resolved to, so T8/T9 can write about it"). Since
    AA-526, atomize is platform-wide by default (`owner_scope='platform'`) — this atom_id was
    already accepted by `slate.py::_resolve_representative_atom()`'s own (now-fixed, AA-567)
    `owner_scope IN ('platform', tenant_id)` check before an `angle_gate_request` was ever
    created for it, so re-checking it here with the OLD, narrower, tenant-only filter would
    reject the exact same atom a moment later — the actual bug AA-567 fixes. Kept a tenant-owned
    atom acceptable too, unchanged from before."""
    async with pool.acquire() as conn:
        row = await conn.fetchrow(_ATOM_QUERY, atom_id, str(tenant_id))
        # AA-768 — angles are generated from the same rich seed T9 writes from (evidence, hook,
        # Segment siblings), not the atom's short label.
        seed = await atom_seed_text(conn, atom_id, str(tenant_id)) if row is not None else None
    if row is None:
        raise AtomNotFoundError(f"atom_id={atom_id!r} not found (deleted, or not a live platform/tenant atom)")
    return {"atom_id": row["atom_id"], "trip_id": row["tour_id"], "text": seed or row["text"]}


# AA-859 wave 4 — module level so the tests can mutate them (forgotten-WHERE check). Every statement keeps its own
# tenant filter; on the tenant pool (ANGLE_GATE_READ_FLAG / REVIEWS_FLAG) RLS also holds the boundary: 229 on
# angle_gate_request, 241 on angle_gate_option (through its parent), 265 on subject.
_REQUEST_ROW_SQL = """
    SELECT request_id, tenant_id, atom_id, trip_id, channel, goal, cta, status,
           dfs_paa_snapshot, created_at, updated_at, route_segment_ids, subject_id
    FROM acp_shared.angle_gate_request
    WHERE request_id = $1 AND tenant_id = $2
"""
_OPTIONS_SQL = """
    SELECT option_id, idx, name, why_it_works, formula_fit, best_final_style,
           recommended, chosen, answers, violations
    FROM acp_shared.angle_gate_option
    WHERE request_id = $1
    ORDER BY idx
"""
# AA-512 — fixed header data (Subject + Channel). atom_segment / route are platform tables (no tenant column;
# 265 grants the tenant role SELECT on them, the platform read allowlist); the subject row is the tenant's own.
_SUBJECT_HEADER_SQL = """
    SELECT s.score, s.segment_id, asg.canonical_place, asg.canonical_action, r.hub_name
    FROM acp_shared.subject s
    LEFT JOIN acp_contract.atom_segment asg ON asg.segment_id = s.segment_id
    LEFT JOIN acp_contract.route r ON r.route_id = s.route_id
    WHERE s.subject_id = $1 AND s.tenant_id = $2
"""
# AA-764 — outcome of the latest angle-generation job (shared.job: no tenant column, main pool only).
_LAST_GENERATION_SQL = """
    SELECT status FROM shared.job
    WHERE kind = $1 AND payload->>'request_id' = $2
    ORDER BY created_at DESC LIMIT 1
"""
_GENERATION_FAILED_STATES = ("failed", "cancelled", "stopped_budget")


async def _fetch_request_row_on(conn, tenant_id: UUID, request_id: UUID):
    row = await conn.fetchrow(_REQUEST_ROW_SQL, request_id, tenant_id)
    if row is None:
        raise RequestNotFoundError(f"request_id={request_id} not found for this tenant")
    return row


async def _fetch_request_row(tenant_id: UUID, request_id: UUID, pool):
    async with pool.acquire() as conn:
        return await _fetch_request_row_on(conn, tenant_id, request_id)


async def set_goal_and_generate(tenant_id: UUID, request_id: UUID, goal_key: str, pool) -> dict:
    """Workflow steps 2-6: tenant picks a goal -> auto brand audience (step 3) -> formula (step
    4) -> generate 3 angles (step 5) -> recommend (step 6) — one call, matching the build task's
    own endpoint list (POST .../goal does all of steps 2-6 in a single request, no separate
    round trip between 'goal chosen' and 'angles ready')."""
    req = await _fetch_request_row(tenant_id, request_id, pool)
    if req["status"] != "pending_goal":
        raise WrongStatusError(
            f"request_id={request_id} is status={req['status']!r}, expected 'pending_goal' — "
            "a goal has already been set for this request."
        )
    goal = get_goal(goal_key)
    if goal is None:
        raise InvalidGoalError(f"Unknown goal key: {goal_key!r}")
    # AA-772 (S233) — the atom's place card (built here in the t8_angles job if missing) is part
    # of the seed the angles are written from. Soft-fail: no card → the plain seed.
    try:
        await ensure_place_cards([req["atom_id"]], pool)
    except Exception as e:  # noqa: BLE001
        logger.warning("t8_place_cards_failed", request_id=str(request_id), error=str(e)[:200])
    inputs = await angle_inputs(tenant_id, req, goal, pool)
    brand_audience, search_demand, tour_paa = inputs.brand_audience, inputs.search_demand, inputs.tour_paa

    angles, recommended_index, reason, cost_usd = await generate_angles(
        **inputs.generate_kwargs(),
        tenant_id=tenant_id, request_id=request_id, pool=pool,  # AA-505
    )

    # AA-512 — measurable ranking (ADR 0004), replacing the LLM's own opinion, ONLY when channel
    # is already known (a Subject-driven request — channel fixed from the Subject at creation).
    # Avoid-list violations are channel-scoped and genuinely can't be computed before a channel is
    # known — never true for the legacy atom-picker path (channel picked at step 8, AFTER angles
    # already exist) — so that path keeps the LLM's own recommended_index unchanged, no
    # regression. See docs/claude_audit/AA-512-step0-investigation.md §2.
    ranking_evidence = None
    if inputs.channel:
        ranking_evidence, recommended_index = measurable_rank(angles, inputs)
        ranking_evidence, recommended_index, jev_dropped = await verify_answers(   # AA-700 T8-1
            angles, ranking_evidence, tenant_id,
        )
        logger.info(
            "angle_gate_measurable_ranking", request_id=str(request_id),
            recommended_index=recommended_index, jev_dropped=jev_dropped,
            scores=[e.score for e in ranking_evidence],
        )

    # AA-501 (migration 127) — snapshot, not a live re-fetch: persist exactly the
    # SearchDemandSignal the LLM saw for THIS request, so a later T2 DFS re-run on the same tour
    # can never silently change what the review screen shows for an already-generated angle. None
    # (no trip_id, or no seo_context row) stays NULL, not an empty object — same "absent means no
    # signal" convention fetch_search_demand_signal() itself uses.
    # S245 (AA-779) — a blog snapshot also keeps the tour-level list on its own, so T9 can tell the
    # tour's questions from the Segment/place ones it reads again (texts only: the tenant sees this).
    snapshot = asdict(search_demand) if search_demand else None
    if snapshot is not None and tour_paa is not None:
        snapshot["tour_people_also_ask"] = tour_paa
    dfs_paa_snapshot = json.dumps(snapshot) if snapshot is not None else None

    # AA-771 (S234, C7) — the brief may not set a voice against the brand's, prescribe the opening,
    # or (non-editorial brands) address travel professionals. Stripped in code, never retried, so
    # the tenant and the writer both see the clean brief.
    sanitize_briefs(angles, brand_audience, request_id=request_id)

    async with pool.acquire() as conn:
        async with conn.transaction():
            await conn.execute(
                """
                UPDATE acp_shared.angle_gate_request
                SET goal = $2, status = 'pending_choice', updated_at = now(),
                    dfs_paa_snapshot = $3::jsonb
                WHERE request_id = $1
                """,
                request_id, goal_key, dfs_paa_snapshot,
            )
            for i, a in enumerate(angles):
                evidence = ranking_evidence[i] if ranking_evidence else None
                await conn.execute(
                    """
                    INSERT INTO acp_shared.angle_gate_option
                        (request_id, idx, name, why_it_works, formula_fit, best_final_style,
                         recommended, answers, violations)
                    VALUES ($1, $2, $3, $4, $5, $6, $7, $8::jsonb, $9::jsonb)
                    """,
                    request_id, i, a["name"], a["why_it_works"], a["formula_fit"],
                    a["best_final_style"], i == recommended_index,
                    json.dumps(evidence.answers) if evidence else None,
                    json.dumps(evidence.violations) if evidence else None,
                )
    logger.info(
        "angle_gate_goal_set", request_id=str(request_id), goal=goal_key,
        recommended_index=recommended_index, recommendation_reason=reason, cost_usd=cost_usd,
    )
    return await fetch_request(tenant_id, request_id, pool)


@dataclass
class AngleInputs:
    """Everything T8 reads for one request before its one LLM call (angle_inputs). AA-790 round 8 (S255): the live
    job and the A/B harness (scripts/aa790/t9_writer_repanel.py --angles regen) build the angle call from this one
    object, so the A/B writes its angles from exactly the seed, brand, channel, questions and history the live job
    would use."""
    request: dict
    goal: dict
    content_seed: str
    moments: list[dict] | None
    brand_audience: dict
    channel: str | None
    channel_style: dict | None
    trip_name: str | None
    destination: str | None
    search_demand: SearchDemandSignal | None
    tour_paa: list[str] | None
    piece_history: list

    def generate_kwargs(self) -> dict:
        """generate_angles' arguments, without the attribution (tenant_id / request_id / pool) or the brief mode."""
        return {
            "content_seed": self.content_seed, "goal": self.goal,
            "brand_audience": self.brand_audience, "destination": self.destination, "trip_name": self.trip_name,
            "search_demand": self.search_demand, "piece_history": self.piece_history,
            # AA-771 (S233) — the angle is shaped for the request's channel (always set by the Slate)
            "channel_style": self.channel_style,
            **({"moments": self.moments, "is_route": True} if self.moments else {}),
        }


async def angle_inputs(tenant_id: UUID, req, goal: dict, pool) -> AngleInputs:
    """The angle call's inputs for one request row ($0: DB reads only, no LLM call, no write). The place card build
    (ensure_place_cards, an LLM step) stays with the caller."""
    # AA-914 — the stored Route snapshot can hold ids that now belong to another tour's Segment (or
    # none): only the Segments the trip has a live atom in reach the digest and the question chain.
    if req["route_segment_ids"]:
        req = {**dict(req), "route_segment_ids": await request_route_segment_ids(
            pool, req, tenant_id=tenant_id, consumer="t8_angles")}
    atom = await _fetch_atom_for_tenant(tenant_id, req["atom_id"], pool)
    brand_audience = await fetch_brand_audience(tenant_id, pool)
    # S234 (C7) — a Route request writes its angles from the whole walk (day order, fact counts,
    # anchor candidates / thin moments), not from route_segment_ids[0] alone.
    content_seed, moments = atom["text"], None
    if req["route_segment_ids"]:
        moments, single_place = await _route_moments(tenant_id, req, pool)
        if moments:
            content_seed = render_digest(moments)
        elif single_place:
            # AA-741 (S271 review) — a Segment-grain Blog Subject whose own moment is thin or off the walk is a
            # single-place piece (T9 applies the same rule): the atom seed, and only its own questions below.
            req = {**dict(req), "route_segment_ids": []}
    # AA-771 (S234) — LinkedIn's use case / structure / avoid list follow the brand's register.
    channel_style = apply_spec(get_channel_style(req["channel"]), channel_spec(req["channel"], brand_audience)) \
        if req["channel"] and get_channel_style(req["channel"]) else None

    trip_name = None
    destination = None
    if req["trip_id"]:
        trips = await fetch_tenant_trips(tenant_id, pool)
        trip = next((t for t in trips if t.id == req["trip_id"]), None)
        if trip:
            trip_name = trip.name
            destination = trip.destination

    # AA-469 Việc 4 — DFS/PAA search-demand signal, the confirmed real gap from both this
    # task's STEP0 and the prior AA-469 STEP0 (docs/claude_audit/
    # AA-469-viec4-step0-t8-t11-chain-investigation.md §1-2): angle generation never read
    # seo_context at any layer. Only fetched when the request has a trip_id (matches
    # trip_name/destination's own guard just above — seo_context is keyed by tour_id, no
    # signal to fetch for a tripless atom). `fetch_search_demand_signal()` returns None when
    # this tour has no seo_context row at all — that's the common case for tours DFS hasn't
    # run against, not an error; build_user_prompt() below omits the block entirely for None.
    search_demand = None
    if req["trip_id"]:
        search_demand = await fetch_search_demand_signal(req["trip_id"], pool)
    # S245 (AA-779 item 2A) — a blog's angles see the real questions of its own Segments and places
    # first (atom_matches, search_demand; $0 DB reads), the tour's PAA after them.
    tour_paa = None
    if req["channel"] == "blog":
        search_demand, tour_paa = await _blog_search_demand(req, search_demand, pool)

    # AA-498 (Decision 4) — real prior pieces for this exact atom (this tenant), so a rewrite
    # doesn't converge on the same angle again. Empty for the common case today (first time this
    # atom is being written, or no prior piece produced a summary yet) — see fetch_piece_history's
    # own docstring for why that's not an error.
    piece_history = await fetch_piece_history(
        tenant_id, req["atom_id"], pool, exclude_request_id=req["request_id"],
    )
    return AngleInputs(
        request=req, goal=goal, content_seed=content_seed, moments=moments, brand_audience=brand_audience,
        channel=req["channel"], channel_style=channel_style, trip_name=trip_name, destination=destination,
        search_demand=search_demand, tour_paa=tour_paa, piece_history=piece_history,
    )


def measurable_rank(angles: list[dict], inputs: AngleInputs):
    """AA-512 measurable ranking before the Jev answer check ($0): (evidence per angle, recommended idx). Only for a
    request with a channel (the caller checks)."""
    channel_style, brand_audience = inputs.channel_style, inputs.brand_audience
    avoid_text = channel_style["avoid"] if channel_style else ""
    # AA-771 (S233) — the tenant's own forbidden words count as avoid-list hits too.
    tenant_forbidden = [w for w in (brand_audience.get("forbidden_words") or []) if "," not in w]
    if tenant_forbidden:
        avoid_text = ", ".join(p for p in (avoid_text, ", ".join(tenant_forbidden)) if p)
    asked_questions = inputs.search_demand.people_also_ask if inputs.search_demand else []
    return rank_angles(
        angles, claimed_answers=[a.get("answers", []) for a in angles],
        asked_questions=asked_questions, avoid_text=avoid_text,
        thin_anchors=[a.get("thin_anchor") for a in angles] if inputs.moments else None,  # S234 C7
    )


def sanitize_briefs(angles: list[dict], brand_audience: dict, *, request_id=None) -> None:
    """AA-771 (S234, C7) — the brief may not set a voice against the brand's, prescribe the opening, or
    (non-editorial brands) address travel professionals. Stripped in code (in place), never retried, so the tenant
    and the writer both see the clean brief."""
    for i, a in enumerate(angles):
        clean, stripped = sanitize_best_final_style(a["best_final_style"], brand_audience)
        if stripped:
            logger.info("angle_gate_style_sanitized", request_id=str(request_id), idx=i, stripped=stripped[:5])
            a["best_final_style"] = clean


# S245 (AA-779) — how many questions a blog's angle prompt / ranking reads (real ones first).
T8_QUESTIONS_MAX = 12


async def _blog_search_demand(req, search_demand: SearchDemandSignal | None, pool):
    """(signal for the angle prompt and ranking, tour-level PAA list or None). The signal's
    `people_also_ask` is the real-question chain (services/acp_shared/real_questions.py) for the
    request atom and its Route Segments; None tour list = chain not applied (nothing found)."""
    tour_paa = list(search_demand.people_also_ask) if search_demand else []
    segment_ids = req["route_segment_ids"]
    if isinstance(segment_ids, str):
        segment_ids = json.loads(segment_ids)
    chain = await collect_real_questions(pool, atom_ids=[req["atom_id"]], segment_ids=segment_ids or [],
                                         tour_paa=tour_paa)
    if not chain:
        return search_demand, None
    merged = [r.question for r in chain][:T8_QUESTIONS_MAX]
    signal = SearchDemandSignal(
        relevance=search_demand.relevance if search_demand else score_dfs_relevance([]),
        people_also_ask=merged,
        related_keywords=search_demand.related_keywords if search_demand else [],
    )
    return signal, tour_paa


async def _route_moments(tenant_id: UUID, req, pool) -> tuple[list[dict] | None, bool]:
    """S234 — the Route's moments, from the same day-ordered, merged seed blocks T9 writes from.
    None (single-atom seed, as before) when the walk cannot be read.

    AA-741 (S271 review) — a Segment-grain Blog Subject (walk_focus.subject_focus_segment) walks around its own
    moment: the moments come back with that one marked FOCUS (route_digest.with_focus) when it is on the walk and
    not thin (walk_focus.usable_focus, the rule T9 applies to the same blocks); otherwise (None, True): a
    single-place piece. A Route-grain Subject or no Subject: the whole walk, no focus, as before. The bool is True
    only for that single-place fallback."""
    # local import: content_writing.service imports this module
    from services.acp_content_writing.service import _fetch_route_segments
    segment_ids = req["route_segment_ids"]
    if isinstance(segment_ids, str):
        segment_ids = json.loads(segment_ids)
    try:
        trip_id = str(req["trip_id"]) if req["trip_id"] else None
        focus_segment = None
        if req.get("subject_id"):
            async with pool.acquire() as conn:
                focus_segment = await walk_focus.subject_focus_segment(conn, tenant_id, req["subject_id"])
        focus_out: list = []
        segments = await _fetch_route_segments(
            tenant_id, trip_id, segment_ids, pool,
            **({"focus_segment_id": focus_segment, "focus_out": focus_out} if focus_segment else {}))
    except Exception as e:  # noqa: BLE001 — the single-atom seed still works
        logger.warning("t8_route_digest_failed", request_id=str(req["request_id"]), error=str(e)[:200])
        return None, False
    if focus_segment:
        idx = walk_focus.usable_focus(segments, focus_out[0] if focus_out else None)
        if idx is None:
            logger.info("t8_walk_focus_single_place", request_id=str(req["request_id"]), segment_id=focus_segment,
                        moments=len(segments), on_walk=bool(focus_out and focus_out[0] is not None))
            return None, True
        return with_focus(route_moments(segments), idx), False
    return (route_moments(segments) if len(segments) > 1 else None), False


T8_ANGLES_KIND = "t8_angles"


async def start_goal_generation(tenant_id: UUID, request_id: UUID, goal_key: str, pool) -> dict:
    """AA-764 (G5, ADR 0003) — the HTTP half of POST .../goal: validate, record the goal and
    enqueue a `t8_angles` job (services/jobs/t8_angles_job.py), which runs
    set_goal_and_generate() on the worker. Before this the LLM + Jev calls ran inside the request
    (15–19 s in the S231 pilot, one 502 at API Gateway's 29 s limit in S229).

    "Generating" needs no new status: status stays 'pending_goal' and `goal` is set — a
    pending_goal request otherwise always has goal NULL (only set_goal_and_generate() writes it,
    together with 'pending_choice'). The conditional UPDATE and the enqueue share one transaction,
    so a double click gets 409 and a crash between the two cannot leave a request "generating"
    with no job. The job's on_terminal hook clears `goal` again so the tenant can retry."""
    req = await _fetch_request_row(tenant_id, request_id, pool)
    if req["status"] != "pending_goal":
        raise WrongStatusError(
            f"request_id={request_id} is status={req['status']!r}, expected 'pending_goal' — "
            "a goal has already been set for this request."
        )
    if get_goal(goal_key) is None:
        raise InvalidGoalError(f"Unknown goal key: {goal_key!r}")

    from shared.jobs.registry import enqueue  # local: keeps this module importable without the runner
    from shared import tour_liveness as _tl
    async with pool.acquire() as conn:
        # AA-986 L3 (ADR 0015 decision 5): no T8 spend on a tour AA no longer serves or has paused (409, the
        # router maps TourNotServedError). Before: two job runs, then a generic "generation failed".
        tour_of = (await _tl.request_tours(conn, tenant_id, [request_id])).get(str(request_id))
        await _tl.ensure_served(conn, tour_of, "choose a goal for this post", tenant_id=tenant_id)
        async with conn.transaction():
            claimed = await conn.fetchval(
                """
                UPDATE acp_shared.angle_gate_request SET goal = $3, updated_at = now()
                WHERE request_id = $1 AND tenant_id = $2 AND status = 'pending_goal' AND goal IS NULL
                RETURNING request_id
                """,
                request_id, tenant_id, goal_key,
            )
            if claimed is None:
                raise WrongStatusError(
                    f"request_id={request_id} is already generating angles — wait for it to finish."
                )
            job_id, _ = await enqueue(
                conn, T8_ANGLES_KIND,
                {"request_id": str(request_id), "tenant_id": str(tenant_id), "goal": goal_key},
                created_by=f"tenant:{tenant_id}",
            )
    logger.info("angle_gate_generation_enqueued", request_id=str(request_id), goal=goal_key, job_id=job_id)
    return await fetch_request(tenant_id, request_id, pool)


async def clear_failed_generation(request_id: str, pool) -> None:
    """AA-764 — on_terminal for a `t8_angles` job that ended without success: drop the in-flight
    goal so the request is back to a plain 'pending_goal' and the tenant can choose again."""
    async with pool.acquire() as conn:
        await conn.execute(
            """
            UPDATE acp_shared.angle_gate_request SET goal = NULL, updated_at = now()
            WHERE request_id = $1::uuid AND status = 'pending_goal'
            """,
            request_id,
        )


# AA-859 W3 (plan PR-D3) — choose / reopen run in ONE transaction the caller opens (the router: the tenant
# pool behind ANGLE_GATE_DECIDE_FLAG, or the main pool with its own transaction when the flag is off). The
# request row is locked first (FOR UPDATE), then its options, the same order as the t8_angles worker
# (UPDATE request, then INSERT options), so two decisions on one request serialize and the second sees the
# first one's status: no time-of-check / time-of-use gap between the status check and the writes. Every
# statement keeps its own tenant filter: the request statements on `tenant_id = $2`, the option statements
# (angle_gate_option has no tenant_id) through _OPTION_TENANT_FILTER on the parent request, so neither depends
# on running after _CHOOSE_LOCK_SQL to stay inside the tenant on the main pool (owner, RLS-exempt). On the
# tenant pool RLS (229 on angle_gate_request, 241 on angle_gate_option through its parent) holds the boundary
# even if one were forgotten. Module constants so tests can mutate them (forgotten WHERE, missing lock).
_CHOOSE_LOCK_SQL = """
    SELECT status FROM acp_shared.angle_gate_request
    WHERE request_id = $1 AND tenant_id = $2::uuid
    FOR UPDATE
"""
# $1 request_id, $3 tenant_id ($2 is the idx in both option statements).
_OPTION_TENANT_FILTER = ("EXISTS (SELECT 1 FROM acp_shared.angle_gate_request r "
                         "WHERE r.request_id = $1 AND r.tenant_id = $3::uuid)")
_OPTION_EXISTS_SQL = ("SELECT 1 FROM acp_shared.angle_gate_option WHERE request_id = $1 AND idx = $2 "
                      f"AND {_OPTION_TENANT_FILTER}")
# One statement for "this one chosen, the other two not" (AA-494: T9 reads the chosen=true row, so the
# previous choice must be unset). Writes only `chosen`, the one column 241 grants UPDATE on.
_OPTION_CHOOSE_SQL = ("UPDATE acp_shared.angle_gate_option SET chosen = (idx = $2) WHERE request_id = $1 "
                      f"AND {_OPTION_TENANT_FILTER}")
_REQUEST_APPROVE_SQL = """
    UPDATE acp_shared.angle_gate_request SET status = 'approved', updated_at = now()
    WHERE request_id = $1 AND tenant_id = $2::uuid AND status IN ('pending_choice', 'reusable')
"""
_REOPEN_SQL = """
    UPDATE acp_shared.angle_gate_request SET status = 'reusable', updated_at = now()
    WHERE request_id = $1 AND tenant_id = $2::uuid AND status = 'approved'
    RETURNING request_id
"""
_REQUEST_STATUS_SQL = """
    SELECT status FROM acp_shared.angle_gate_request
    WHERE request_id = $1 AND tenant_id = $2::uuid
"""


async def reopen_request(conn, tenant_id: UUID, request_id: UUID) -> None:
    """AA-497 (AA-494 Decision 3) — the tenant-triggered action that moves an 'approved' request
    back to 'reusable', unlocking choose_angle() below to re-point `chosen` at a different one of
    the 3 already-generated angle_gate_option rows — no new LLM call, they were generated once by
    set_goal_and_generate() and have sat in the DB ever since (AA-449's original design already
    persisted all 3, just never exposed a way back to pick a different one after 'approved').

    Only valid from 'approved' — a request that hasn't been approved yet has nothing to reopen
    (call set_goal_and_generate()/choose_angle() normally instead), and a request already
    'reusable' is already reopened. Raising WrongStatusError on a double-call (rather than a
    silent no-op) makes that visible instead of hiding it.

    AA-859 W3 — runs on the caller's `conn`, inside the caller's transaction (see the SQL constants
    above). One conditional UPDATE: a double click reopens once, the second call finds no 'approved'
    row and the re-read under the same connection tells "not this tenant's" (404) from "wrong
    status" (409). The response is the caller's fetch_request() after commit."""
    if await conn.fetchval(_REOPEN_SQL, request_id, tenant_id) is not None:
        return
    status = await conn.fetchval(_REQUEST_STATUS_SQL, request_id, tenant_id)
    if status is None:
        raise RequestNotFoundError(f"request_id={request_id} not found for this tenant")
    raise WrongStatusError(
        f"request_id={request_id} is status={status!r}, expected 'approved' — only "
        "an approved request can be reopened for re-selection."
    )


async def choose_angle(conn, tenant_id: UUID, request_id: UUID, idx: int) -> None:
    """Workflow step 7 — the real 'gate': tenant picks 1 of the 3 (recommended or not, both
    valid — workflow: 'có thể chọn theo đề xuất... hoặc chọn khác').

    AA-497 — also callable from status='reusable' (reopen_request() above), not just the
    original 'pending_choice' — re-points `chosen` at a different already-generated option, no
    LLM call, and lands back on 'approved' exactly like the first-time choice does.

    AA-859 W3 — runs on the caller's `conn`, inside the caller's transaction: lock the request
    (404 if it is not this tenant's), check its status (409), the idx (422), then point `chosen` at
    the option and approve. Any error rolls the whole decision back. The response is the caller's
    fetch_request() after commit (AA-448's lesson: re-read, never hand-mutate)."""
    status = await conn.fetchval(_CHOOSE_LOCK_SQL, request_id, tenant_id)
    if status is None:
        raise RequestNotFoundError(f"request_id={request_id} not found for this tenant")
    if status not in ("pending_choice", "reusable"):
        raise WrongStatusError(
            f"request_id={request_id} is status={status!r}, expected 'pending_choice' or "
            "'reusable'."
        )
    if idx not in (0, 1, 2):
        raise AngleGateError(f"idx must be 0, 1, or 2, got {idx!r}")
    if await conn.fetchval(_OPTION_EXISTS_SQL, request_id, idx, tenant_id) is None:
        raise AngleGateError(f"No angle option idx={idx} for request_id={request_id}")
    await conn.execute(_OPTION_CHOOSE_SQL, request_id, idx, tenant_id)
    # Backstop: under the FOR UPDATE above the status cannot change before this UPDATE, so 0 rows means
    # the lock was not taken (or the row is not this tenant's). Never a silent approve-nothing; the
    # caller's transaction rolls the option change back with it.
    if await conn.execute(_REQUEST_APPROVE_SQL, request_id, tenant_id) == "UPDATE 0":
        logger.error("aa859_angle_gate_choose_status_changed", request_id=str(request_id))
        raise WrongStatusError(
            f"request_id={request_id} changed while choosing — reload it and choose again."
        )


def needs_generation_status(result: dict) -> bool:
    """AA-859 wave 4 — `generation_failed` depends on the latest t8_angles job only for a request that is
    'pending_goal' with no goal (a failed generation cleared it); every other state needs no shared.job read."""
    return result.get("status") == "pending_goal" and result.get("goal") is None


async def generation_status(pool, request_id: UUID) -> str | None:
    """AA-764 — the latest t8_angles job's status for this request. AA-859 MAIN exception: shared.job has no
    tenant column and no tenant-role grant; the caller proved ownership on its own (tenant) connection first."""
    async with pool.acquire() as conn:
        return await conn.fetchval(_LAST_GENERATION_SQL, T8_ANGLES_KIND, str(request_id))


async def with_generation_status(result: dict, pool) -> dict:
    """Fill `generation_failed` from the job table, read only when it can matter (needs_generation_status)."""
    if needs_generation_status(result):
        result["generation_failed"] = await generation_status(pool, result["request_id"]) in \
            _GENERATION_FAILED_STATES
    return result


async def fetch_request_on(conn, tenant_id: UUID, request_id: UUID) -> dict:
    """The request, its options and its Subject header, all on `conn` (AA-859 wave 4: the tenant pool's one
    connection behind ANGLE_GATE_READ_FLAG / REVIEWS_FLAG, or a main-pool connection). `generation_failed` is
    False here; with_generation_status() fills it on the main pool when the request is in the one state where
    it matters. Raises RequestNotFoundError when the request is not this tenant's."""
    req = await _fetch_request_row_on(conn, tenant_id, request_id)
    option_rows = await conn.fetch(_OPTIONS_SQL, request_id)
    # AA-512 — fixed header data (Subject + Channel, "không sửa được ở đây"): joined live,
    # same LEFT JOIN/stale-but-harmless convention services/acp_shared/slate.py::fetch_slate()
    # already documents for a Segment/Route that's since been rebuilt away. NULL subject_id
    # (the legacy atom-picker path) simply returns no row — every field below stays None.
    subject_row = None
    if req["subject_id"] is not None:
        subject_row = await conn.fetchrow(_SUBJECT_HEADER_SQL, req["subject_id"], tenant_id)
    # AA-857 — a Subject stored on an id that has since merged into another shows the live
    # Segment's label, the same one the Slate showed when the tenant picked it.
    subject_label = None
    if subject_row is not None:
        subject_label = (await live_segment_labels(conn, [subject_row["segment_id"]])).get(
            subject_row["segment_id"])
    return _request_dict(req, option_rows, subject_row, subject_label, last_generation=None)


async def fetch_request(tenant_id: UUID, request_id: UUID, pool) -> dict:
    """fetch_request_on() on one main-pool connection, then the job status (worker, content writing, the
    flag-off route path)."""
    async with pool.acquire() as conn:
        result = await fetch_request_on(conn, tenant_id, request_id)
    return await with_generation_status(result, pool)


def _request_dict(req, option_rows, subject_row, subject_label, last_generation) -> dict:
    # AA-501 — dfs_paa_snapshot (migration 127) arrives as a raw JSON string (no jsonb codec
    # registered on this app's connections, same gap admin_a4.py's _parse_jsonb already works
    # around for gate_ledger/escalate_detail) — parse defensively, NULL stays None.
    snapshot = req["dfs_paa_snapshot"]
    if isinstance(snapshot, str):
        snapshot = json.loads(snapshot)

    # AA-511 Gap A (migration 134) — arrives as a raw JSON string, same no-jsonb-codec gap
    # dfs_paa_snapshot already works around above. NULL for a Segment pick / pre-Slate request.
    route_segment_ids = req["route_segment_ids"]
    if isinstance(route_segment_ids, str):
        route_segment_ids = json.loads(route_segment_ids)

    def _parse_option(o) -> dict:
        d = dict(o)
        # AA-512 — same no-jsonb-codec gap as dfs_paa_snapshot/route_segment_ids above. NULL
        # (never ranked — see migration 135's header) stays None, not [].
        for key in ("answers", "violations"):
            if isinstance(d[key], str):
                d[key] = json.loads(d[key])
        return d

    return {
        "request_id": str(req["request_id"]),
        "tenant_id": str(req["tenant_id"]),
        "atom_id": req["atom_id"],
        "trip_id": str(req["trip_id"]) if req["trip_id"] else None,
        "channel": req["channel"],
        "goal": req["goal"],
        "cta": req["cta"],
        "status": req["status"],
        # AA-764 — angles are being generated on the worker (see start_goal_generation()).
        "generating": req["status"] == "pending_goal" and req["goal"] is not None,
        "generation_failed": (
            req["status"] == "pending_goal" and req["goal"] is None
            and last_generation in _GENERATION_FAILED_STATES
        ),
        "dfs_paa_snapshot": snapshot,
        "route_segment_ids": route_segment_ids,
        "created_at": req["created_at"].isoformat(),
        "updated_at": req["updated_at"].isoformat(),
        "angles": [_parse_option(o) for o in option_rows],
        # AA-512 — fixed header (Subject + Channel, not editable here). All None for the legacy
        # atom-picker path (no subject_id) or a Subject whose Segment/Route was rebuilt away
        # since picking (LEFT JOIN, see this function's own comment above).
        "subject_id": str(req["subject_id"]) if req["subject_id"] else None,
        "subject_score": float(subject_row["score"]) if subject_row and subject_row["score"] is not None else None,
        "subject_place": (subject_label[1] if subject_label
                          else subject_row["canonical_place"] if subject_row else None),
        "subject_action": (subject_label[2] if subject_label
                           else subject_row["canonical_action"] if subject_row else None),
        "subject_hub_name": subject_row["hub_name"] if subject_row else None,
    }


__all__ = [
    "AngleGateError", "AtomNotFoundError", "RequestNotFoundError", "InvalidGoalError",
    "WrongStatusError", "set_goal_and_generate", "start_goal_generation", "clear_failed_generation",
    "T8_ANGLES_KIND", "choose_angle", "reopen_request", "fetch_request", "fetch_request_on",
    "generation_status", "needs_generation_status", "with_generation_status",
]
