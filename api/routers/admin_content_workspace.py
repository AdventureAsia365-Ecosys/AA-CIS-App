"""AA-1148 (S290) — /admin/content-workspace: content staff create and edit tours by hand, tied to an AA supplier of
AA-Booking, and link the old tours whose supplier is only the sheet's text.

  GET  /admin/content-workspace/options                       countries, the limits in force, the tour types and the
                                                              one-click included / not included items (settings an
                                                              administrator edits), whether the Booking supplier list
                                                              can be read, two-person publishing
  GET  /admin/content-workspace/suppliers                     the supplier picker (Booking view supply.supplier.v1)
  GET  /admin/content-workspace/places                        the catalog place picker of the day cards (AA-1181 c:
                                                              shared.destinations, at most the search limit setting)
  GET  /admin/content-workspace/photos                        the photo library of the image picker (AA-1181 f:
                                                              served shared.place_photo rows, one per file, the day's
                                                              places first; at most the photo search limit setting)
  GET  /admin/content-workspace/tours                         the hand-made tours (state, supplier, days)
  POST /admin/content-workspace/tours                         create a hand-made tour + its first wording draft
                                                                                               content.write
  GET  /admin/content-workspace/tours/{tour_id}               facts, supplier, required list, state, from price
  GET  /admin/content-workspace/tours/{tour_id}/impact        the impact box (AA-1181 e): the agencies, TripPlanner
                                                              pages and Booking trip plans a publish reaches; names
                                                              only within the caller's tenant scope; fail soft
  PUT  /admin/content-workspace/tours/{tour_id}/facts         save the facts (autosave before the first publish;
                                                              a reason once published)          content.write
  POST /admin/content-workspace/tours/{tour_id}/tripplanner-preview
                                                              sign a short-lived TripPlanner preview link of the
                                                              hand-made tour as it is now (AA-1181 b; lifetime =
                                                              setting, bound to the draft)      content.write
  GET  /admin/content-workspace/supplier-links                the live tours not linked to a supplier yet, with the
                                                              suggested supplier when the sheet's text names one
  POST /admin/content-workspace/supplier-links                link tours to one supplier        content.write
  POST /admin/content-workspace/supplier-links/apply-suggestions
                                                              link the suggested matches (DRY RUN first)
                                                                                               content.publish
  GET  /admin/content-workspace/skus                          AA-1427: the active tours without a SKU, the SKUs two
                                                              or more tours share (conflicts), or all, with counts
  GET  /admin/content-workspace/skus/check                    may this tour take this SKU? (asked while typing)
  POST /admin/content-workspace/skus                          set many tours' SKUs (DRY RUN first, one reason)
                                                                                               content.write
  GET  /admin/content-workspace/skus/proposal                 AA-1482: the newest dry run of the new-format SKUs: a
                                                              proposal or the reason a person must decide, per tour
  POST /admin/content-workspace/skus/proposal                 queue that dry run (job tour_sku_proposal; no SKU changes)
  PUT  /admin/content-workspace/tours/{tour_id}/sku           the tour editor's SKU field: a SKU another tour has is
                                                              refused (409 sku_taken), a change needs a reason; the
                                                              photo match of the country runs again content.write

The wording of a hand-made tour is a draft version like every other tour's (AA-1146): PUT /admin/tours/{id}/draft,
the re-validation, then POST /admin/tours/{id}/draft/publish, which for a hand-made tour also requires the complete
required list (services/content_workspace/store.publish_check, 409 ``required_missing``). Writes need the capability in
api/core/staff_authz.py POLICY; reads are content.read. Logic: services/content_workspace/.
"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from api.core.staff_authz import staff_policy
from api.core.tenant_scope import tenant_scope_filter
from api.routers.admin import verify_admin_secret
from api.routers.admin_pipeline._publish import request_actor
from api.services import content_publish_gate as publish_gate
from services.content_workspace import facts as F
from services.content_workspace import images as IMG
from services.content_workspace import impact as IM
from services.content_workspace import places as P
from services.content_workspace import policy
from services.content_workspace import preview as PV
from services.content_workspace import sku as SKU
from services.content_workspace import sku_proposal as SP
from services.content_workspace import store
from services.content_workspace import suppliers as S
from shared.admin_limits import OrdinaryReason

router = APIRouter(prefix="/admin/content-workspace", tags=["admin-content-workspace"],
                   dependencies=[Depends(verify_admin_secret), Depends(staff_policy)])


class FactsSave(F.FactsIn):
    expected_saved_at: Optional[str] = Field(None, max_length=64)
    reason: Optional[str] = Field(None, max_length=500)


class LinkBody(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)   # the reason's 3 characters do not count spaces
    tour_ids: list[str] = Field(..., min_length=1, max_length=500)
    supplier_id: str = Field(..., max_length=36)
    reason: OrdinaryReason = Field(..., min_length=3, max_length=500)


class ApplyBody(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    dry_run: bool = True
    reason: OrdinaryReason = Field(..., min_length=3, max_length=500)


class SkuSave(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    sku: Optional[str] = Field(None, max_length=200)          # blank clears it; the format check names the problem
    reason: Optional[str] = Field(None, max_length=500)


class SkuItem(BaseModel):
    tour_id: str = Field(..., max_length=36)
    sku: str = Field(..., max_length=200)


class SkuBulk(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    # technical-constant: a request size bound (about the whole active catalogue), not a business limit
    items: list[SkuItem] = Field(..., min_length=1, max_length=2000)
    reason: OrdinaryReason = Field(..., min_length=3, max_length=500)
    dry_run: bool = True


def _sku_raise(e: SKU.SkuError):
    raise HTTPException(status_code=e.status, detail=e.detail(), headers={"X-Error-Code": e.code})


def _raise(e: store.WorkspaceError):
    raise HTTPException(status_code=e.status, detail=e.detail(), headers={"X-Error-Code": e.code})


@router.get("/options", summary="Countries, limits, option lists and switches of the content workspace")
async def options(request: Request):
    from shared import countries

    pool = request.app.state.pool
    sup = await S.list_all(pool)
    async with pool.acquire() as conn:
        two_person = await publish_gate.switch_on(conn)
    return {"countries": sorted(({"iso2": c.iso2, "name": c.name} for c in countries.all_countries()),
                                key=lambda c: c["name"]),
            "limits": (await policy.limits()).as_dict(), **(await policy.form_options()).as_dict(),
            "place_picker": (await policy.place_picker()).as_dict(), "images": (await policy.images()).as_dict(),
            "suppliers_available": sup is not None, "two_person_publish": two_person}


@router.get("/suppliers", summary="AA suppliers of Booking for the picker")
async def list_suppliers(request: Request, q: str = Query("", max_length=100),
                         country: Optional[str] = Query(None, pattern="^[A-Za-z]{2}$"),
                         include_inactive: bool = False, limit: int = Query(50, ge=1, le=200)):
    rows = await S.list_all(request.app.state.pool)
    if rows is None:
        return {"available": False, "items": [], "total": 0}
    ranked = S.rank(rows, query=q, country=country, include_inactive=include_inactive)
    return {"available": True, "items": ranked[:limit], "total": len(ranked)}


@router.get("/places", summary="Catalog places for the day cards' place picker")
async def search_places(request: Request, q: str = Query("", max_length=100),
                        country: Optional[str] = Query(None, pattern="^[A-Za-z]{2}$"),
                        limit: Optional[int] = Query(None, ge=1, le=200)):
    """Places of the catalog whose name contains ``q`` (accent- and case-blind), the tour's ``country`` first. At most
    the search limit setting (a smaller ``limit`` is honoured). ``available`` False when the catalog cannot be read."""
    cap = (await policy.place_picker()).search_limit
    rows = await P.search(request.app.state.pool, q, country=country, limit=min(limit or cap, cap))
    if rows is None:
        return {"available": False, "items": [], "limit": cap}
    return {"available": True, "items": rows, "limit": cap}


@router.get("/photos", summary="Photo library for the image picker of a hand-made tour")
async def search_photos(request: Request, q: str = Query("", max_length=100),
                        country: Optional[str] = Query(None, pattern="^[A-Za-z]{2}$"),
                        place: list[str] = Query([], max_length=12), limit: Optional[int] = Query(None, ge=1, le=200),
                        near_country: Optional[str] = Query(None, pattern="^[A-Za-z]{2}$")):
    """Served library photos (one per file) of the ``country`` (none: every country) matching ``q``, the photos of the
    day card's ``place`` names first, then the nearest to those places (``distance_km``; the places are looked up in
    ``near_country``, the tour's country, which the editor sends even when "only this country" is off). At most the
    photo search limit setting (a smaller ``limit`` is honoured). ``available`` False when the library cannot be
    read."""
    cap = (await policy.images()).search_limit
    if any(len(p) > F.TEXT_SHORT for p in place):
        raise HTTPException(status_code=422, detail="A place name is too long")
    rows = await IMG.search(request.app.state.pool, q, country=country, places=place, limit=min(limit or cap, cap),
                            near_country=near_country)
    if rows is None:
        return {"available": False, "items": [], "limit": cap}
    return {"available": True, "items": rows, "limit": cap}


@router.get("/tours", summary="Hand-made tours")
async def list_tours(request: Request, q: str = Query("", max_length=100), limit: int = Query(50, ge=1, le=200),
                     offset: int = Query(0, ge=0)):
    return await store.list_manual(request.app.state.pool, q=q, limit=limit, offset=offset)


@router.post("/tours", status_code=201, summary="Create a hand-made tour")
async def create_tour(request: Request, body: F.FactsIn):
    try:
        return await store.create_tour(request.app.state.pool, body, actor=request_actor(request))
    except store.WorkspaceError as e:
        _raise(e)


@router.get("/supplier-links", summary="Live tours not linked to an AA supplier yet")
async def supplier_links(request: Request, country: Optional[str] = Query(None, pattern="^[A-Za-z]{2}$"),
                         q: str = Query("", max_length=100), only_suggested: bool = False,
                         limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0)):
    return await store.unlinked_report(request.app.state.pool, country=country, q=q, only_suggested=only_suggested,
                                       limit=limit, offset=offset)


@router.post("/supplier-links/apply-suggestions", summary="Link the suggested supplier matches (DRY RUN first)")
async def apply_suggestions(request: Request, body: ApplyBody):
    try:
        return await store.apply_suggestions(request.app.state.pool, dry_run=body.dry_run, reason=body.reason.strip(),
                                             actor=request_actor(request))
    except store.WorkspaceError as e:
        _raise(e)


@router.post("/supplier-links", summary="Link tours to one AA supplier")
async def link_tours(request: Request, body: LinkBody):
    try:
        return await store.link_tours(request.app.state.pool, body.tour_ids, body.supplier_id,
                                      reason=body.reason.strip(), actor=request_actor(request))
    except store.WorkspaceError as e:
        _raise(e)


@router.get("/skus", summary="Tours without a SKU and SKUs two tours share")
async def sku_report(request: Request, view: str = Query("missing", pattern="^(missing|conflicts|all)$"),
                     country: Optional[str] = Query(None, pattern="^[A-Za-z]{2}$"), q: str = Query("", max_length=100),
                     limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0)):
    return await SKU.report(request.app.state.pool, view=view, country=country, q=q, limit=limit, offset=offset)


@router.get("/skus/check", summary="May this tour take this SKU?")
async def sku_check(request: Request, sku: str = Query("", max_length=200),
                    tour_id: Optional[str] = Query(None, max_length=36)):
    return await SKU.check(request.app.state.pool, sku, tour_id)


@router.get("/skus/proposal", summary="The newest dry run of the new-format SKUs")
async def sku_proposal(request: Request, state: Optional[str] = Query(None, pattern="^(undecided|proposed|current)$"),
                       reason: Optional[str] = Query(None, pattern="^[a-z0-9_]{1,40}$"),
                       country: Optional[str] = Query(None, pattern="^[A-Za-z]{2}$"),
                       q: str = Query("", max_length=100), limit: int = Query(50, ge=1, le=200),
                       offset: int = Query(0, ge=0)):
    return await SP.listing(request.app.state.pool, state=state, reason=reason, country=country, q=q, limit=limit,
                            offset=offset)


@router.post("/skus/proposal", summary="Queue a dry run of the new-format SKUs (no SKU changes)")
async def queue_sku_proposal(request: Request):
    job_id, created = await SP.queue(request.app.state.pool, request_actor(request) or "admin")
    return {"job_id": job_id, "created": created}


@router.post("/skus", summary="Set the SKUs of many tours (DRY RUN first)")
async def sku_bulk(request: Request, body: SkuBulk):
    return await SKU.bulk(request.app.state.pool, [i.model_dump() for i in body.items], reason=body.reason,
                          dry_run=body.dry_run, actor=request_actor(request))


@router.put("/tours/{tour_id}/sku", summary="Set a tour's SKU (the tour editor's SKU field)")
async def save_sku(tour_id: str, request: Request, body: SkuSave):
    _uuid(tour_id)
    try:
        return await SKU.set_one(request.app.state.pool, tour_id, body.sku, reason=body.reason,
                                 actor=request_actor(request))
    except SKU.SkuError as e:
        _sku_raise(e)


@router.get("/tours/{tour_id}", summary="A tour in the content workspace")
async def get_tour(tour_id: str, request: Request):
    """AA-1407: an open facts draft carries ``publish_refusal`` / ``publish_refusal_message``: whether the caller's
    Publish of it would be refused (the gate and editors of its publish, fact_drafts.fact_draft_refusal); PR 3 adds
    ``sent_for_approval`` and ``send_problem`` (Send for approval)."""
    _uuid(tour_id)
    try:
        view = await store.read_tour(request.app.state.pool, tour_id)
    except store.WorkspaceError as e:
        _raise(e)
    if view.get("facts_draft"):
        from api.routers.admin_pipeline._publish import refusal_fields
        from api.routers.admin_pipeline.fact_drafts import fact_draft_refusal
        from services.content_workspace import facts_draft as fd
        from api.routers.admin_pipeline.fact_drafts import send_problem_of
        from services.content_generation import send_marks
        async with request.app.state.pool.acquire() as conn:
            d = await fd.open_draft(conn, tour_id)
            code = await fact_draft_refusal(conn, request, d)
            # AA-1407 PR 3: its send mark and why Send would be refused now (the send checks the required list too)
            mark = await send_marks.view(conn, send_marks.FACTS, d["id"]) if d is not None else None
        problem = send_problem_of(view["facts_draft"].get("stale") or [], False)
        view["facts_draft"] = {**view["facts_draft"], **refusal_fields(code), "sent_for_approval": mark,
                               "send_problem": problem}
    return view


@router.get("/tours/{tour_id}/impact", summary="Who a publish of the tour reaches (agencies, TripPlanner, Booking)")
async def tour_impact(tour_id: str, request: Request):
    """Read only, every part fail soft (``available`` false): the box never blocks a publish. Agency names only for
    the tenants the caller's scope reaches (api/core/tenant_scope.py); the rest are counted in ``hidden``."""
    _uuid(tour_id)
    pool = request.app.state.pool
    try:
        async with pool.acquire() as conn:
            visible = await tenant_scope_filter(request, conn)
    except Exception:  # noqa: BLE001 — scope unreadable: counts only, no names
        visible = frozenset()
    try:
        return await IM.impact(pool, tour_id, visible=visible)
    except IM.TourNotFound:
        raise HTTPException(status_code=404, detail="Tour not found")


@router.put("/tours/{tour_id}/facts", summary="Save the facts of a hand-made tour")
async def save_facts(tour_id: str, request: Request, body: FactsSave):
    _uuid(tour_id)
    form = F.FactsIn(**body.model_dump(exclude={"expected_saved_at", "reason"}))
    try:
        return await store.save_facts(request.app.state.pool, tour_id, form,
                                      expected_saved_at=body.expected_saved_at, reason=body.reason,
                                      actor=request_actor(request))
    except store.WorkspaceError as e:
        _raise(e)


@router.post("/tours/{tour_id}/tripplanner-preview", summary="Make a TripPlanner preview link of a hand-made tour")
async def tripplanner_preview(tour_id: str, request: Request):
    """A signed link to ``/preview/tours/<token>`` on TripPlanner showing the tour as it is now (facts + the open
    wording draft), valid for the preview lifetime setting and until the facts or the wording change. Anyone holding
    the link can open it until then; the issue is audited (never the token)."""
    _uuid(tour_id)
    try:
        return await PV.issue(request.app.state.pool, tour_id, actor=request_actor(request))
    except PV.PreviewError as e:
        raise HTTPException(status_code=e.status, detail=e.detail(), headers={"X-Error-Code": e.code})


def _uuid(value: str) -> None:
    import uuid

    try:
        uuid.UUID(value)
    except ValueError:
        raise HTTPException(status_code=404, detail="Tour not found")
