"""
api/routers/admin_atoms.py — AA-300 curation UI backend.

Auth: x-admin-secret header only (no tenant JWT) — same convention as
admin.py/admin_pipeline.py (STEP 0/PHẦN A decision, AA-300). Reuses
verify_admin_secret from admin.py rather than redefining it. Reached only
through the existing frontend/app/api/admin/[...path]/route.ts BFF proxy —
no new proxy route needed (it already forwards any /api/admin/* path to
/admin/* on this backend). AA-431 had added a tenant-JWT branch to list/summary/patch;
AA-859 (S240) removed it — a Bearer token without the admin secret gets 403
(_require_atoms_staff).

Does NOT touch api/routers/v1_atoms.py (decompose) at all — this is a
separate, purely additive resource: list/filter + star/delete/edit on
already-decomposed atoms, plus a read-only preview wrapper around the real
N4/N5/N6 pipeline (services/acp_planning/) for the first visual look at the
whole ACP v2 pipeline end to end.

GET   /admin/atoms                    — list/filter, batch of 50 by default
GET   /admin/atoms/summary            — dashboard counts + by-tour accordion data
PATCH /admin/atoms/{atom_id}          — star / soft-delete / light text edit

Route order note: /atoms/summary is registered BEFORE /atoms/{atom_id} — this
repo's own CRITICAL rule (CLAUDE.md: "/{id}/full MUST come BEFORE /{id}")
applies here too, since FastAPI would otherwise greedily match "summary" as
{atom_id} on a GET /atoms/summary request.

AA-475: PATCH /admin/atoms/bulk and GET /admin/atoms/preview-slotgrid were
deleted along with /admin/curation + /admin/curation/preview (their only
callers, STEP0-confirmed no owner_scope/JWT path ever reached them from T6) —
see docs/claude_audit/AA-475-step0-atomize-curation-teardown.md.
"""
import json
from decimal import Decimal
from typing import Optional
from uuid import UUID

import structlog
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from api.core.staff_authz import staff_policy_if_staff
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel

from api.routers.admin import verify_admin_secret
from api.routers.auth import verify_tenant_jwt
from services.acp_contract.served_version import NOTES_WITH_MARK, NOTES_WITHOUT_MARK
from services.acp_shared.atom_constants import THIN_TRIP_ATOM_MIN

# AA-882 (GĐ3): staff_policy_if_staff narrows the staff calls (X-Admin-Secret) by role, per
# api/core/staff_authz.py POLICY; the routes' own guard still decides who else gets in.
router = APIRouter(prefix="/admin", tags=["admin-atoms"], dependencies=[Depends(staff_policy_if_staff)])

# AA-723 — the delete-triggered Segment/Score/Route recompute is now a durable `recompute` job
# (services/jobs/recompute_job.py), not an in-process asyncio task, so no task-reference set.
_recompute_logger = structlog.get_logger()


# ── AA-859 — staff only (X-Admin-Secret); the AA-431 tenant-JWT branch is removed ──────────────
#
# AA-431 let a tenant Bearer JWT reach list/summary/patch, scoped to owner_scope = <tenant_id>.
# Its only caller, the portal page /portal/t6-atoms, was removed at AA-526; atoms are platform-wide
# (owner_scope = 'platform') and curated by staff on /admin/atom-curation (admin BFF, X-Admin-Secret
# only). 30 days of WAF logs (S240, docs/audits/2026-10-16-S240-aa859/admin_atoms_waf_results.json)
# showed 1,041 calls to /admin/atoms*, every one with X-Admin-Secret and none with a Bearer token.
# Nghiệp decided (S240) to delete the branch outright, with no flag: it was the only tenant write
# on acp_contract.tour_atoms, and keeping it would need tenant-pool grants for no caller.
#
# A request with a valid X-Admin-Secret is staff (same check as every other admin route). Anything
# else carrying a Bearer token — a tenant JWT through the tenant BFF, which forwards any path, or a
# direct call — is refused with 403 and logged as aa859_admin_atoms_tenant_refused, so a caller we
# did not know about shows up in Logs Insights instead of failing silently.
_atoms_bearer = HTTPBearer(auto_error=False)
_auth_logger = structlog.get_logger()


def _bearer_tenant_id(token: str) -> Optional[str]:
    """The tenant id of a valid tenant JWT, for the refusal log only (never for access). None for
    an invalid, expired or staff token."""
    try:
        return verify_tenant_jwt(token).get("sub")
    except Exception:
        return None


def _require_atoms_staff(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(_atoms_bearer),
    x_admin_secret: str = Header(None),
) -> None:
    """Staff only: X-Admin-Secret (verify_admin_secret, 403 / 503 as on every admin route). A
    Bearer token without a valid admin secret gets 403 and one aa859_admin_atoms_tenant_refused
    log line."""
    try:
        verify_admin_secret(x_admin_secret)
    except HTTPException:
        if credentials is None:
            raise
        tenant_id = _bearer_tenant_id(credentials.credentials)
        _auth_logger.warning(
            "aa859_admin_atoms_tenant_refused", method=request.method, path=request.url.path,
            tenant_id=tenant_id, tenant_token_valid=tenant_id is not None,
        )
        raise HTTPException(status_code=403, detail="Staff only: /admin/atoms does not accept a tenant token")


def _safe(row) -> dict:
    """Same pattern as v1_tours.py's local safe() helper — UUID/Decimal/
    datetime -> JSON-safe. No shared api/utils.safe() exists in this repo
    (checked); every router defines its own local copy.

    Also parses `media` (tour_atoms.media, JSONB) if it comes back as a raw
    string — asyncpg has no jsonb codec registered on this app's
    connections (same gap AA-314 already found for src_highlights
    elsewhere, api/routers/v1_tours.py; also just found for
    cooldown_until/usage_log in services/acp_planning/quarter.py). Without
    this, atom.media?.has_photo on the frontend silently reads undefined
    off a JSON string instead of the real boolean — no crash, just always
    "no photo" regardless of actual data."""
    if not row:
        return {}
    d = dict(row)
    for k, v in d.items():
        if isinstance(v, UUID):
            d[k] = str(v)
        elif isinstance(v, Decimal):
            d[k] = float(v)
        elif hasattr(v, "isoformat"):
            d[k] = v.isoformat()
    if "media" in d and isinstance(d["media"], str):
        d["media"] = json.loads(d["media"]) if d["media"] else {}
    return d


# ── GET /admin/atoms — list/filter, batch of 50 ─────────────────────────────

_LIST_FROM = """
    FROM acp_contract.tour_atoms ta
    JOIN silver_aa_internal.raw_tours rt ON rt.tour_id = ta.tour_id
    JOIN (
        SELECT tour_id, count(*) AS atom_count
        FROM acp_contract.tour_atoms
        WHERE NOT deleted AND NOT is_empty_marker
        GROUP BY tour_id
    ) tc ON tc.tour_id = ta.tour_id
    -- AA-509 — Segment: LEFT JOIN, an atom atomized before migration 129 (or not yet
    -- re-atomized since) has no place/action and so was never fed to segment_matching.py —
    -- segment_id/canonical_* come back NULL for it, same "ungrouped" treatment the frontend
    -- already gives an atom with no segment.
    LEFT JOIN acp_contract.atom_segment_member asm ON asm.atom_id = ta.atom_id
    LEFT JOIN acp_contract.atom_segment asg ON asg.segment_id = asm.segment_id
    -- AA-519 Việc 2 — atom_ranking is Segment-grain (migration 130, AA-515), not per-atom: a
    -- lone/ungrouped atom (asm.segment_id NULL) simply never matches, ar.total_rank comes back
    -- NULL, same "nothing to show" convention canonical_place/canonical_action already use for
    -- an ungrouped atom.
    -- AA-545 — atom_ranking now has up to 6 rows per (tour, segment), one per finite market
    -- (PK (market, tour_id, segment_id)); pinned to 'US' here (the platform's own established
    -- default, services/seo_intelligence/seed_builder.py::_DEFAULT_MARKET) so this admin listing
    -- shows exactly one representative row per atom, not a 6x fan-out — this page is a curation
    -- list, not a per-market audit (that's admin_dashboard.py's job).
    LEFT JOIN acp_contract.atom_ranking ar
        ON ar.tour_id = ta.tour_id AND ar.segment_id = asm.segment_id AND ar.market = 'US'
       AND ar.superseded_at IS NULL  -- AA-734: current ranking row only
    -- Route/Hub link — a Segment is "part of a Route" when some Route's ordered_segment_ids
    -- (migration 131, AA-510) contains it. LATERAL + LIMIT 1: a Segment could in principle
    -- appear in more than one Route (re-detection across tours); this page only ever needs ONE
    -- name to display, not an exhaustive list — same "best-effort single representative" choice
    -- services/acp_content_writing/service.py::_fetch_route_segments() already makes elsewhere.
    LEFT JOIN LATERAL (
        SELECT r.route_id, r.hub_name
        FROM acp_contract.route r
        -- AA-532: current version only — a superseded route (versioning replaced the old
        -- DELETE+INSERT-whole rebuild, never deleted) must not still read as "part of Route X"
        -- once re-detection has moved this Segment on.
        WHERE r.tour_id = ta.tour_id AND r.superseded_at IS NULL
          AND r.ordered_segment_ids @> jsonb_build_array(asm.segment_id)
        LIMIT 1
    ) rte ON asm.segment_id IS NOT NULL
    -- AA-527 (bổ sung, "Bổ sung yêu cầu kiểm tra" comment, point 3) — real usage count: how many
    -- DISTINCT T8 requests (acp_shared.angle_gate_request, keyed by atom_id) this atom has ever
    -- been written from, regardless of write outcome (held/approved/failed) — "was a write
    -- actually attempted from this atom", not attempt-count (2 attempts of 1 request = 1 use).
    -- Confirmed NOT backlog (STEP0, live DB read 05/09/2026): angle_gate_request.atom_id already
    -- exists (migration 113, AA-449) and real repeat usage already exists in prod data (e.g. atom
    -- 338e362c081d98d5 written from 3 separate times) — this is a plain aggregate over data that
    -- already exists, distinct from atom_ranking.recurrence (which counts Segment/itinerary
    -- overlap at atomize time, not actual downstream write usage).
    LEFT JOIN (
        SELECT atom_id, count(DISTINCT request_id) AS usage_count
        FROM acp_shared.angle_gate_request
        GROUP BY atom_id
    ) uc ON uc.atom_id = ta.atom_id
    WHERE NOT ta.is_empty_marker
"""

_LIST_SELECT_COLS = """
    SELECT ta.atom_id, ta.tour_id, rt.src_name AS tour_name, ta.text,
           ta.activity_type, ta.emotional_hook, ta.visual_potential,
           -- AA-754 — the per-atom `distinctiveness` column is no longer surfaced (the signal was
           -- removed end-to-end; the DB column still exists but is a stale default).
           ta.media, ta.deleted,
           ta.created_at, ta.updated_at,
           (ta.updated_at = ta.created_at) AS unreviewed,
           tc.atom_count AS tour_atom_count,
           asm.segment_id, asg.canonical_place, asg.canonical_action,
           ar.total_rank AS segment_score, rte.route_id, rte.hub_name AS route_hub_name,
           ta.owner_scope,
           -- AA-527 (bổ sung): recurrence (Phần 12 kết luận #3 — "N itinerary/Segment", ĐÃ CÓ ở
           -- atom_ranking, chỉ thiếu JOIN vào response, effort thấp) + usage_count (điểm 3 kiểm
           -- tra bổ sung — real content_piece write-usage, see uc CTE above) +
           -- rt.lifecycle_stage (điểm 2 kiểm tra bổ sung — tour active/phasing_out/retired,
           -- silver_aa_internal.raw_tours, migration 086, đã có sẵn từ AA-301).
           ar.recurrence, COALESCE(uc.usage_count, 0) AS usage_count,
           rt.lifecycle_stage::text AS lifecycle_stage
"""


@router.get("/atoms", dependencies=[Depends(_require_atoms_staff)])
async def list_atoms(
    request: Request,
    tour_id: Optional[str] = Query(None),
    tour_ids: Optional[str] = Query(None),
    atom_ids: Optional[str] = Query(None),
    unreviewed_only: bool = Query(False),
    thin_only: bool = Query(False),
    include_deleted: bool = Query(False),
    owner_scope_class: Optional[str] = Query(
        None, pattern="^(platform|legacy)$",
        description="admin-only coarse filter: 'platform' (owner_scope='platform', "
                    "the shared pool) vs 'legacy' (any other owner_scope — a real tenant_id, "
                    "an older row not yet cleaned up).",
    ),
    lifecycle_stage: Optional[str] = Query(
        None, pattern="^(active|phasing_out|retired)$",
        description="filter by the tour's own "
                    "silver_aa_internal.raw_tours.lifecycle_stage (migration 086), so AA can find "
                    "atoms sitting on a phasing_out/retired tour, not just active ones.",
    ),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    """List/filter atoms for curation. Defaults to a 50-atom batch (issue
    AA-300: "50 atom trên 1 màn hình", not one atom at a time). Returns a
    `total` matching-filter count (a second COUNT(*) query, same WHERE
    clause) alongside the page — needed so the frontend can reuse the
    existing Pagination.tsx component as-is, which requires a total item
    count to compute page numbers (not something the original single-query
    design produced; added specifically for that reuse — self-chosen, see
    AA-300 implementation notes).

    "unreviewed" is derived from updated_at == created_at rather than a new
    column — tour_atoms has no reviewed/reviewed_at field, and both
    timestamps are set to the same now() at insert time (v1_atoms.py's
    INSERT, migration 079/084/085), so they stay exactly equal until the
    first PATCH touches the row. Self-chosen — see AA-300 implementation
    notes. "thin" reuses the tour_atom_count already computed in the JOIN
    (< THIN_TRIP_ATOM_MIN, the same constant N5's B5 fix imports).

    AA-859: staff only, so no owner_scope pin — staff see platform + every legacy owner_scope,
    narrowed only by owner_scope_class."""
    pool = request.app.state.pool

    clauses = []
    params: list = []

    def _add(clause: str, value) -> None:
        params.append(value)
        clauses.append(clause.format(n=len(params)))

    if owner_scope_class == "platform":
        clauses.append("ta.owner_scope = 'platform'")
    elif owner_scope_class == "legacy":
        clauses.append("ta.owner_scope != 'platform'")

    if lifecycle_stage:
        # rt.lifecycle_stage is a Postgres ENUM (silver_aa_internal.tour_lifecycle_stage_enum) —
        # cast to text rather than the param, Postgres has no implicit text->enum cast for `=`.
        _add("rt.lifecycle_stage::text = ${n}", lifecycle_stage)

    # AA-345 round 2, Việc 4: tour_ids (comma-separated, plural) is the deep
    # link from /admin/atomize after a multi-tour decompose run — lets the
    # curation page filter to exactly the tours just processed instead of
    # losing them in a long list. tour_id (singular) is the older single-tour
    # link, kept unchanged for backward compat; tour_ids wins if both given.
    if tour_ids:
        id_list = [t.strip() for t in tour_ids.split(",") if t.strip()]
        if id_list:
            _add("ta.tour_id = ANY(${n}::uuid[])", id_list)
    elif tour_id:
        _add("ta.tour_id = ${n}::uuid", tour_id)
    # AA-323 Gap 4 — Preview's slot cards link an atom_id list straight to this
    # endpoint for a detail panel, rather than adding a separate single-purpose
    # route. Independent of tour_id/tour_ids so it can be combined or used alone.
    if atom_ids:
        atom_id_list = [a.strip() for a in atom_ids.split(",") if a.strip()]
        if atom_id_list:
            _add("ta.atom_id = ANY(${n})", atom_id_list)
    if not include_deleted:
        clauses.append("NOT ta.deleted")
    if unreviewed_only:
        clauses.append("ta.updated_at = ta.created_at")
    if thin_only:
        _add("tc.atom_count < ${n}", THIN_TRIP_ATOM_MIN)

    where_sql = _LIST_FROM
    if clauses:
        where_sql += " AND " + " AND ".join(clauses)

    count_query = "SELECT count(*) " + where_sql
    select_query = _LIST_SELECT_COLS + where_sql

    select_params = list(params)
    select_params.append(limit)
    select_query += f" ORDER BY ta.tour_id, ta.created_at LIMIT ${len(select_params)}"
    select_params.append(offset)
    select_query += f" OFFSET ${len(select_params)}"

    async with pool.acquire() as conn:
        total = await conn.fetchval(count_query, *params)
        rows = await conn.fetch(select_query, *select_params)

    return {
        "atoms": [_safe(r) for r in rows], "count": len(rows),
        "total": total, "limit": limit, "offset": offset,
    }


# ── GET /admin/atoms/summary — dashboard counts + by-tour accordion data ───

_SUMMARY_TOTALS_SQL = """
    SELECT count(*) AS total,
           count(*) FILTER (WHERE updated_at != created_at) AS reviewed
    FROM acp_contract.tour_atoms
    WHERE NOT deleted AND NOT is_empty_marker
"""

_SUMMARY_BY_TOUR_SQL = """
    SELECT ta.tour_id, rt.src_name AS tour_name,
           rt.lifecycle_stage::text AS lifecycle_stage,
           count(*) AS atom_count,
           count(*) FILTER (WHERE ta.updated_at = ta.created_at) AS unreviewed_count,
           count(*) FILTER (WHERE uc.atom_id IS NOT NULL) AS used_atom_count,
           MAX(ta.created_at) AS atomized_at,
           array_agg(DISTINCT ta.owner_scope) AS owner_scopes
    FROM acp_contract.tour_atoms ta
    JOIN silver_aa_internal.raw_tours rt ON rt.tour_id = ta.tour_id
    -- AA-527 (bổ sung, kiểm tra điểm 3) — per-tour "how many distinct atoms of this tour
    -- have ever been used to write content" (same angle_gate_request.atom_id source as
    -- the per-atom usage_count added to GET /atoms above). The subquery is DISTINCT
    -- (atom_id, trip_id) up front, so it can join at most 1 row per ta row — required so
    -- this LEFT JOIN can't fan out ta rows and inflate the plain count(*) used for
    -- atom_count/unreviewed_count just above (a JOIN straight onto angle_gate_request,
    -- which can have several requests per atom, would double-count both).
    LEFT JOIN (
        SELECT DISTINCT atom_id, trip_id
        FROM acp_shared.angle_gate_request
    ) uc ON uc.atom_id = ta.atom_id AND uc.trip_id = ta.tour_id
    WHERE NOT ta.deleted AND NOT ta.is_empty_marker
    GROUP BY ta.tour_id, rt.src_name, rt.lifecycle_stage
    ORDER BY rt.src_name
"""


@router.get("/atoms/summary", dependencies=[Depends(_require_atoms_staff)])
async def atoms_summary(request: Request):
    """Whole-dataset counts, deliberately independent of whatever filter is
    currently applied on the paginated /atoms list — a separate endpoint
    rather than extra fields bolted onto GET /atoms, because the dashboard
    only needs to change when the underlying data changes (a star/delete/
    bulk action), not on every filter click or load-more page fetch. Folding
    it into the list response would mean recomputing 3 extra aggregate
    queries on every single filter/pagination round-trip for no reason —
    fewer total queries over a real editing session with this split.

    AA-859: staff only — counts cover every owner_scope (platform + legacy)."""
    pool = request.app.state.pool
    async with pool.acquire() as conn:
        totals = await conn.fetchrow(_SUMMARY_TOTALS_SQL)
        by_tour_rows = await conn.fetch(_SUMMARY_BY_TOUR_SQL)

    # AA-754 — the distinctiveness breakdown was removed with the signal itself.
    by_tour = [
        {
            "tour_id": str(r["tour_id"]), "tour_name": r["tour_name"],
            "atom_count": r["atom_count"], "is_thin": r["atom_count"] < THIN_TRIP_ATOM_MIN,
            "unreviewed_count": r["unreviewed_count"],
            # AA-527 (bổ sung, kiểm tra điểm 3) — atoms of this tour with >=1 real write attempt.
            "used_atom_count": r["used_atom_count"],
            # AA-527 (bổ sung, kiểm tra điểm 2) — active|phasing_out|retired (migration 086,
            # AA-301). Lets the dashboard flag a tour that's winding down/stopped but still has
            # atoms sitting in the curation pool.
            "lifecycle_stage": r["lifecycle_stage"],
            # AA-345 round 2, Việc 4: MAX(created_at) — same "last touched"
            # choice as GET /admin/tours-for-atomization's atomized_at, for
            # the new "Newest first" sort + section-header date display.
            "atomized_at": r["atomized_at"].isoformat() if r["atomized_at"] else None,
            # AA-527 — which owner_scope(s) this tour's (live) atoms actually carry: always
            # ["platform"] for anything atomized after AA-526 (A3), or a real tenant_id for a
            # pre-AA-526 legacy row (still exists, not yet cleaned up — see AA-526's own
            # implementation notes). Exposed so the new admin curation page can flag legacy data
            # distinctly rather than silently mixing it with the new platform-wide atoms.
            "owner_scopes": list(r["owner_scopes"]) if r["owner_scopes"] else [],
        }
        for r in by_tour_rows
    ]

    return {
        "total_count": totals["total"] if totals else 0,
        "reviewed_count": totals["reviewed"] if totals else 0,
        "by_tour": by_tour,
    }


# ── PATCH /admin/atoms/{atom_id} — star / delete / light edit ──────────────

class AtomPatchRequest(BaseModel):
    deleted: Optional[bool] = None
    text: Optional[str] = None


@router.patch("/atoms/{atom_id}", dependencies=[Depends(_require_atoms_staff)])
async def patch_atom(
    atom_id: str,
    body: AtomPatchRequest,
    request: Request,
):
    """Soft-delete / light text edit. `deleted=true` is the existing
    tour_atoms.deleted column (soft delete) — excluded by the segment_matching
    filter (`WHERE NOT ta.deleted`). (The N6 allocator that also read it was
    deleted in AA-840.)

    AA-609: the `starred` curation flag was removed — it had no live effect
    (its only reader sat behind compute_slot_grid(), which has no production
    caller), so `deleted` is the only real curation lever left here.

    AA-859: staff only (the AA-431 tenant owner_scope WHERE guard went with the tenant branch)."""
    if body.text is not None and not body.text.strip():
        raise HTTPException(status_code=400, detail="text cannot be empty")
    if body.deleted is None and body.text is None:
        raise HTTPException(status_code=400, detail="no fields to update")

    sets = []
    params: list = []

    def _set(column: str, value) -> None:
        params.append(value)
        sets.append(f"{column} = ${len(params)}")

    if body.deleted is not None:
        _set("deleted", body.deleted)
        # AA-1428: a staff delete is marked on the atom, so the next atomize of the tour does not bring it back
        sets.append(f"human_seam_notes = {NOTES_WITH_MARK if body.deleted else NOTES_WITHOUT_MARK}")
    if body.text is not None:
        _set("text", body.text)
    sets.append("updated_at = now()")

    params.append(atom_id)
    atom_id_idx = len(params)
    query = f"""
        UPDATE acp_contract.tour_atoms
        SET {", ".join(sets)}
        WHERE atom_id = ${atom_id_idx} AND NOT is_empty_marker
        RETURNING atom_id, tour_id, text, deleted,
                  visual_potential, media, created_at, updated_at
    """

    pool = request.app.state.pool
    async with pool.acquire() as conn:
        row = await conn.fetchrow(query, *params)

    if not row:
        raise HTTPException(status_code=404, detail=f"Atom {atom_id} not found (or is an empty-marker row)")

    # AA-1052 W6 — the T9 pieces that cite this atom were written from its old text / state: the $0 `source_fanout`
    # job marks them (never regenerates). Best-effort after the commit, never fails the PATCH.
    from services.quality import source_fanout
    await source_fanout.enqueue_safe(pool, source_fanout.Change(
        source_kind=source_fanout.ATOM, reason="atom_deleted" if body.deleted else "atom_edited",
        changed_at=row["updated_at"], tour_id=str(row["tour_id"]), source_ref=str(atom_id)[:source_fanout.REF_MAX]),
        created_by="admin:atom_curate")

    # AA-564 3.1 (decision 2, AA-563) — `deleted` is the only atom-curation flag that actually
    # affects Segment eligibility (`WHERE NOT ta.deleted`, segment_matching.py). Before this,
    # curating an atom's `deleted` flag never recomputed Segment/Score/Route at all — a real
    # staleness gap
    # AA-563's investigation confirmed matches Nghiệp's own suspicion. Fire-and-forget, same
    # pattern as `_run_a3_atomize_background()` (own connection via the request's pool, best-effort
    # — a recompute failure must never surface as this PATCH having failed, the star/delete itself
    # already committed above).
    if body.deleted is not None:
        # AA-723 (ADR 0003): the Segment/Score/Route recompute now runs as a durable `recompute`
        # job on the worker (scope=tour) instead of a fire-and-forget asyncio task that died on
        # deploy and was invisible. Enqueue is just a row insert, so the PATCH still returns at
        # once; debounced so a burst of atom edits on one tour reuses a single pending job.
        try:
            from services.jobs.recompute_job import enqueue_recompute
            job_id, created = await enqueue_recompute(
                pool, scope="tour", tour_id=str(row["tour_id"]),
                reason=f"atom_delete:{atom_id}", created_by="admin:atom_curate")
            _recompute_logger.info("atom_delete_recompute_enqueued", atom_id=atom_id,
                                   tour_id=str(row["tour_id"]), job_id=job_id, created=created)
        except Exception:
            _recompute_logger.warning("atom_delete_recompute_enqueue_failed", atom_id=atom_id,
                                      exc_info=True)
        # AA-1428: and the tour's places, which rest on its atoms (a pinned place kept a deleted atom before)
        from services.places.enqueue import after_atom_curation
        await after_atom_curation(pool, tour_id=str(row["tour_id"]), atom_id=atom_id, created_by="admin:atom_curate")

        # AA-756 — best-effort: a soft-delete / undo is a human verdict on a3_atom_in_text. deleted
        # = the atom is NOT in the day's text (truth=False); undo (deleted=false) = it IS (truth
        # =True). Stamp decision_log.outcome on the rows Jev wrote for this atom, keyed by the SAME
        # subject_key the a3_atomize run used. Never block or fail the PATCH on this.
        try:
            await _record_atom_delete_outcome(pool, str(row["tour_id"]), atom_id, bool(body.deleted))
        except Exception:
            _recompute_logger.warning("atom_delete_outcome_failed", atom_id=atom_id, exc_info=True)

    return _safe(row)


# AA-756 — the master itinerary source that a3_atomize derived the atom's day_text from (so the
# subject_key can be rebuilt). The published tour's generated version holds aa_itineraries; the atom
# carries its place/action/itinerary_day.
_ATOM_OUTCOME_SQL = """
    SELECT ta.place, ta.action, ta.itinerary_day, gc.aa_itineraries
    FROM acp_contract.tour_atoms ta
    JOIN gold_aa_internal.published_tours pt ON pt.tour_id = ta.tour_id
    JOIN silver_aa_internal.generated_content gc ON gc.id = pt.generated_content_id
    WHERE ta.atom_id = $1 AND ta.tour_id = $2::uuid
"""


async def _record_atom_delete_outcome(pool, tour_id: str, atom_id: str, deleted: bool) -> None:
    """Rebuild the a3_atom_in_text subject_key from the atom's day text + place/action (the single
    builder in a3_atomize.atom_subject_key) and stamp the outcome. truth = not deleted."""
    from services.acp_contract.a3_atomize import ATOM_Q, atom_subject_key
    from services.content_generation.itinerary_utils import parse_canonical_itinerary_days
    from shared.llm_client.decide import record_outcome

    row = await pool.fetchrow(_ATOM_OUTCOME_SQL, atom_id, tour_id)
    if row is None or row["itinerary_day"] is None:
        return
    days = parse_canonical_itinerary_days(row["aa_itineraries"] or "")
    day = days.get(int(row["itinerary_day"])) if days else None
    if not day:
        return
    day_text = f"{day.get('title') or ''}\n{day.get('body') or ''}".strip()
    key = atom_subject_key(day_text, row["place"] or "", row["action"] or "")
    updated = await record_outcome(pool, ATOM_Q, key, truth=(not deleted), source="admin_atom_delete")
    _recompute_logger.info("atom_delete_outcome", atom_id=atom_id, truth=(not deleted),
                           rows_updated=updated)


# ── GET /admin/atoms/unatomized-tours + POST /admin/atoms/atomize ──────────────
# AA-564 3.1/3.2 (decision 1, AA-563) — a manual backfill trigger. Per AA-563's investigation,
# atomize has exactly ONE automatic trigger point (services/export/handler.py::process_export(),
# fired the instant a tour is admin-approved/published) and NO backfill ever existed — any tour
# that entered Master Content before that mechanism went live (~04-05/09/2026), or by any other
# path than a fresh publish, never gets atomized on its own. These two endpoints are admin-only
# (x-admin-secret, no tenant-JWT path — matches AA-526's decision that tenants never trigger
# atomize directly anymore).

_MASTER_TENANT_ID = "00000000-0000-0000-0000-000000000001"  # api/routers/admin_pipeline.py's own constant


@router.get("/atoms/unatomized-tours")
async def list_unatomized_tours(
    request: Request,
    x_admin_secret: str = Header(None),
):
    """Master Content tours (gold_aa_internal.published_tours, the aa_internal sentinel tenant)
    with zero real atoms yet — the FE's "N tours not yet atomized" warning + picker, and also the
    poll target while a manual atomize run is in flight (a tour drops off this list once its
    atoms actually land)."""
    verify_admin_secret(x_admin_secret)
    pool = request.app.state.pool
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT pt.tour_id, pt.aa_name AS tour_name
            FROM gold_aa_internal.published_tours pt
            WHERE pt.tenant_id = $1::uuid
              AND NOT EXISTS (
                  SELECT 1 FROM acp_contract.tour_atoms ta
                  WHERE ta.tour_id = pt.tour_id AND NOT ta.is_empty_marker
              )
            ORDER BY pt.aa_name
            """,
            _MASTER_TENANT_ID,
        )
    return {
        "total": len(rows),
        "tours": [{"tour_id": str(r["tour_id"]), "tour_name": r["tour_name"]} for r in rows],
    }


class AtomizeTriggerRequest(BaseModel):
    tour_id: Optional[str] = None
    all: bool = False


@router.post("/atoms/atomize")
async def trigger_atomize(
    body: AtomizeTriggerRequest,
    request: Request,
    x_admin_secret: str = Header(None),
):
    """Manually fires the same atomize + Segment/Score/Route recompute chain
    (services/export/handler.py::_run_a3_atomize_background()) that a fresh publish triggers
    automatically — for a Master Content tour that never went through that path. Body is either
    `{"tour_id": "..."}` (one tour) or `{"all": true}` (every currently un-atomized tour).

    AA-652 — enqueues one durable `a3_atomize` job per tour (returned as `job_ids`, visible on the
    admin Jobs page). The kind runs one at a time, so tours still atomize SEQUENTIALLY —
    `run_a3_atomize()` can issue several LLM calls per tour and "all" has no cap. The client
    can still poll `GET /admin/atoms/unatomized-tours` (or `/admin/atoms/summary`) until the
    tour(s) drop off / gain a real atom_count."""
    verify_admin_secret(x_admin_secret)
    if not body.tour_id and not body.all:
        raise HTTPException(status_code=400, detail="must specify tour_id or all=true")

    pool = request.app.state.pool
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT pt.tour_id, pt.generated_content_id, pt.aa_name, pt.aa_summary,
                   pt.aa_highlights, pt.aa_itineraries, rt.country
            FROM gold_aa_internal.published_tours pt
            JOIN silver_aa_internal.raw_tours rt ON rt.tour_id = pt.tour_id
            WHERE pt.tenant_id = $1::uuid
              AND NOT EXISTS (
                  SELECT 1 FROM acp_contract.tour_atoms ta
                  WHERE ta.tour_id = pt.tour_id AND NOT ta.is_empty_marker
              )
              AND ($2::uuid IS NULL OR pt.tour_id = $2::uuid)
            """,
            _MASTER_TENANT_ID, None if body.all else body.tour_id,
        )

    if not rows:
        raise HTTPException(status_code=404, detail="No un-atomized Master Content tour matches this request")

    # AA-652 — one durable `a3_atomize` job per tour (was one in-process task looping over every
    # tour, lost on any deploy). cis.ops.wave_atomize_parallel_tours (1 to 4) says how many run at once (AA-1474).
    from services.jobs.a3_atomize_job import enqueue_a3_atomize
    job_ids = []
    for r in rows:
        job_ids.append(await enqueue_a3_atomize(
            pool, tour_id=str(r["tour_id"]), version_id=str(r["generated_content_id"]),
            country=r["country"] or "",
            rewritten={
                "name": r["aa_name"], "summary": r["aa_summary"],
                "highlights": r["aa_highlights"], "itineraries": r["aa_itineraries"],
            },
            created_by="admin:atoms_atomize", dedupe=False,
        ))

    return {
        "accepted": True, "tour_count": len(rows),
        "tour_ids": [str(r["tour_id"]) for r in rows],
        "job_ids": job_ids,
    }
