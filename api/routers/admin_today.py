"""AA-1390 — ``GET /admin/today/peers``: what waits for the signed-in person in the other apps, for the CIS Today and
the number in the sidebar's Apps list (root ADR 0025 decision 6.2; :mod:`api.services.workqueue_peers`).

Any signed-in staff member (staff_authz.POLICY asks for the capability every role holds), no parameters: the owning
app decides what this person may count, from the person's own token. Always 200 with one entry per peer and its state; a
peer that does not answer is a state, never an error of this route and never a 0. ``Cache-Control: no-store``. Called by
the staff admin's own BFF, never by another app.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Header, Request, Response

from api.core.staff_authz import staff_policy
from api.routers.admin import verify_admin_secret
from api.services import workqueue_peers, workqueue_relay_settings

router = APIRouter(prefix="/admin/today", tags=["admin"], dependencies=[Depends(staff_policy)])


@router.get("/peers", response_model=workqueue_peers.PeersOut,
            summary="Open-item counts of the signed-in person in the other apps (counts only)")
async def today_peers(request: Request, response: Response,
                      x_admin_secret: str = Header(None)) -> workqueue_peers.PeersOut:
    verify_admin_secret(x_admin_secret)
    response.headers["Cache-Control"] = "no-store"
    session = workqueue_peers.session_of(request.scope)
    return await workqueue_peers.RELAY.fetch_peers(session, await workqueue_relay_settings.current())
