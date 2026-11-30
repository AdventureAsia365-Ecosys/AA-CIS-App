"""AA-1181 (S299) slice (b) — the read TripPlanner's preview page makes: the draft of a hand-made tour, by its signed
preview link.

  GET /content/tour-previews/{token}     public; the token is the credential (services/content_workspace/preview.py:
                                          HMAC signature with the CIS↔TripPlanner shared sub-key, expiry, draft
                                          version). Answers the ``catalog.tour.preview`` v1 document.

Under ``/content/`` because the API Gateway already forwards that prefix (``/content/photos`` is the other public route
of it): no gateway change. Every refusal is ``{"detail": {"code", "message"}}`` with ``X-Error-Code``: 404
``preview_not_found`` (malformed, foreign signature, tour gone / not hand-made / retired), 410 ``preview_expired`` /
``preview_stale``, 503 ``preview_unavailable`` (the shared secret cannot be read). The signature is checked before any
database read, so a guessed token costs no query. Every answer is ``no-store``, ``noindex`` and sends no referrer. The
app's log lines hold at most a 12-character prefix of the token (``shared.log_config.redact_preview_token``); the
gateway / load-balancer access logs outside the app keep the full path for the link's lifetime.
"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Path, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from services.content_workspace import preview as PV

public_router = APIRouter(prefix="/content/tour-previews", tags=["tour-preview"])

_HEADERS = {"Cache-Control": "no-store", "X-Robots-Tag": "noindex, nofollow", "Referrer-Policy": "no-referrer"}


class PreviewMeta(BaseModel):
    expires_at: str
    issued_at: str
    draft_version: str
    state: str


class PreviewDay(BaseModel):
    day_number: int
    title: str
    body: str
    places: list[str]


class PreviewPlace(BaseModel):
    day_number: Optional[int]
    position: int
    place_name: str
    place_display_name: Optional[str]
    destination_id: Optional[str]
    destination_name: Optional[str]
    lat: Optional[float]
    lng: Optional[float]
    activity_types: list[str]
    located_by: Optional[str]
    precision: Optional[str]


class PreviewPhoto(BaseModel):
    photo_id: str
    path: str
    place_label: Optional[str]
    width: Optional[int]
    height: Optional[int]
    position: int
    url: str
    url_small: str


class TourPreview(BaseModel):
    """``catalog.tour.preview`` v1: the catalog.tour v1.2 fields TripPlanner's tour page reads, from the draft."""
    contract: str
    version: int
    preview: PreviewMeta
    source_system: str
    source_id: str
    tour_id: str
    title: str
    subtitle: Optional[str]
    summary: Optional[str]
    description: Optional[str]
    highlights: list[str]
    country: Optional[str]
    country_iso2: Optional[str]
    duration_raw: Optional[str]
    duration_days: Optional[int]
    activities: list[str]
    inclusions: Optional[str]
    exclusions: Optional[str]
    best_time_to_go: Optional[str]
    group_size: Optional[str]
    lifecycle_stage: Optional[str]
    itinerary_text: Optional[str]
    cover_photo_path: Optional[str]
    cover_url: Optional[str]
    photo_count: int
    published_at: Optional[str]
    updated_at: Optional[str]
    from_price: None = None
    days: list[PreviewDay]
    places: list[PreviewPlace]
    photos: list[PreviewPhoto]


class PreviewRefusal(BaseModel):
    code: str
    message: str


class PreviewRefused(BaseModel):
    detail: PreviewRefusal


_REFUSED = {"model": PreviewRefused}


@public_router.get("/{token}", summary="The draft of a hand-made tour, by its TripPlanner preview link",
                   response_model=TourPreview, responses={404: _REFUSED, 410: _REFUSED, 503: _REFUSED})
async def tour_preview(request: Request, token: str = Path(..., max_length=PV.TOKEN_MAX_LEN)):
    try:
        doc = await PV.redeem(request.app.state.pool, token)
    except PV.PreviewError as e:
        return JSONResponse({"detail": e.detail()}, status_code=e.status,
                            headers={**_HEADERS, "X-Error-Code": e.code})
    # Validated against the contract model, so a shape drift is a 500 here rather than a broken page on TripPlanner.
    return JSONResponse(TourPreview.model_validate(doc).model_dump(mode="json"), headers=_HEADERS)
