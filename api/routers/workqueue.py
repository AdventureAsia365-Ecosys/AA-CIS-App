"""``GET /workqueue/v1/counts`` — what waits in CIS for a staff member, for another app's Today (AA-1389, root ADR 0025
decision 6, contract ``workqueue.counts.v1``; route class ``workqueue``, ADR 0006 §8 rule 6 as amended).

A new top-level path outside ``STAFF_PATH_PREFIXES`` (like ``/learn/v1``): the staff bearer middleware never sees it,
and this route has its own guard and verifier (:mod:`api.core.workqueue_identity`). Steps, in order:

1. a query string -> 400 ``no_params`` (GET only: any other method is 405);
2. the switch ``cis.platform.workqueue.serve_enabled`` off (or any environment but dev / test / local before root ADR
   0025 Phase B, :data:`api.services.workqueue_counts.PHASE_B_LIVE`) -> 503 ``workqueue_disabled``;
3. no Bearer -> 401 ``missing_bearer_token``; a view-as header (any ``*-view-as``) -> 403 ``view_as_refused``;
4. the token: 401 ``invalid_token`` unless it verifies for WORKFORCE x {booking-staff, crm-staff}; a verified token of
   another client (``cis-admin``, ``breakglass``, the preview client, ``academy-web``) or of another pool -> 403
   ``wrong_audience``; the self-service scope ``aws.cognito.signin.user.admin`` -> 403 ``scope_refused``; 503
   ``auth_unavailable`` when no key set or the configuration is bad;
5. the limits: per person ``(iss, sub)`` and per peer client and minute -> 429 ``rate_limited`` with Retry-After (both
   windows checked before either is counted);
6. the person, read only: no CIS group -> ``access: none`` at once (no refusal log); else
   :func:`api.core.staff_identity.resolve_staff` with ``bind=False`` (the row by ``(iss, sub)``
   only, never the first link by e-mail, no ``last_login_at``), the pilot fence, E2E rules, custom role, then the
   administrator MFA check. No CIS group, an unknown, unlinked or inactive row and any other refusal of the person ->
   200 ``access: none``; the MFA rule -> 200 ``access: mfa_required``; the directory down -> 503 ``unavailable``.
   CIS cannot tell "never signed in to CIS" from "unknown" without the e-mail lookup, so it never answers
   ``link_required``;
7. the counts (:func:`api.services.workqueue_counts.count_queues`, read-only transaction), only of the queues whose page
   is one of the person's tabs (:func:`api.core.role_tabs.session_matrix`, AA-1390: the tabs the CIS admin shows them).

The handler makes no outbound HTTP call (T2), ignores ``x-admin-*`` and forwarding headers (identity comes from the
token only, T3), answers ``Cache-Control: no-store`` and no CORS header. Log lines: ``workqueue_counts_served`` (client
kind, ``sub``, access, number of queues, ms) and ``workqueue_counts_refused`` (status, reason); never a token, e-mail,
name or count value.
"""

from __future__ import annotations

import time
from typing import Optional

import structlog
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from api.core import role_tabs, staff_identity, staff_mfa, workqueue_identity
from api.core.identity_verifier import AuthUnavailable, InvalidToken
from api.routers.admin_my_work import Viewer
from api.services import workqueue_counts as wc

logger = structlog.get_logger()

router = APIRouter(prefix="/workqueue/v1", tags=["workqueue"])

NO_STORE = {"Cache-Control": "no-store"}
BUSINESS_OWNER_SQL = "SELECT is_business_owner AS ok FROM shared.admin_users WHERE id = $1::uuid"


def _refuse(status: int, reason: str, *, client: str = "-", headers: Optional[dict] = None) -> JSONResponse:
    logger.warning("workqueue_counts_refused", app=wc.APP, status=status, reason=reason, client=client)
    extra = {"WWW-Authenticate": "Bearer"} if status == 401 else {}
    return JSONResponse({"detail": reason}, status_code=status, headers={**NO_STORE, **extra, **(headers or {})})


def _bearer(request: Request) -> Optional[str]:
    value = request.headers.get("authorization") or ""
    if value[:7].lower() != "bearer " or not value[7:].strip():
        return None
    return value[7:].strip()


def _view_as(request: Request) -> bool:
    return any(name.lower().endswith("-view-as") for name in request.headers.keys())


async def _business_owner(pool, admin_id: str) -> bool:
    """The business-owner mark, read only (unknown = False: the platform queue then shows, as on My work)."""
    try:
        async with pool.acquire() as conn:
            return bool(await conn.fetchval(BUSINESS_OWNER_SQL, admin_id))
    except Exception as exc:  # noqa: BLE001
        logger.warning("workqueue_counts_business_owner_read_failed", error=type(exc).__name__)
        return False


class _Refused(Exception):  # noqa: N818 - carries the refusal response out of a step
    def __init__(self, response: JSONResponse) -> None:
        super().__init__(response.status_code)
        self.response = response


async def _peer_principal(request: Request, limits: wc.Limits) -> tuple[str, object, str]:
    """(token, principal, client kind) of an accepted peer request, else :class:`_Refused` (steps 3-5)."""
    token = _bearer(request)
    if token is None:
        raise _Refused(_refuse(401, "missing_bearer_token"))
    if _view_as(request):
        raise _Refused(_refuse(403, "view_as_refused"))
    try:
        principal = await workqueue_identity.verify_peer_token(token)
    except workqueue_identity.WrongAudience as exc:
        raise _Refused(_refuse(403, "wrong_audience")) from exc
    except InvalidToken as exc:
        raise _Refused(_refuse(401, "invalid_token")) from exc
    except (AuthUnavailable, ValueError) as exc:
        logger.error("workqueue_counts_verifier_unavailable", error=type(exc).__name__)
        raise _Refused(_refuse(503, "auth_unavailable")) from exc
    client = workqueue_identity.client_kind(principal.client_id)
    if workqueue_identity.self_service_scope(token):
        raise _Refused(_refuse(403, "scope_refused", client=client))
    retry = wc.rate_limited(principal.iss, principal.sub, principal.client_id, limits)
    if retry is not None:
        raise _Refused(_refuse(429, "rate_limited", client=client, headers={"Retry-After": str(retry)}))
    return token, principal, client


async def _publishes(pool, perms, role) -> frozenset:
    """AA-1406: what the person may publish (AA-1429: from the capabilities alone, no switch read)."""
    from api.routers import admin_my_work as mw
    return mw.publish_kinds(frozenset(perms))


async def _person_queues(pool, principal, token: str, client: str) -> tuple[str, str, list[dict]]:
    """(access, reason, queues) of the person, read only (step 6-7); :class:`_Refused` when CIS cannot answer.
    A person with no CIS group is ``none`` before :func:`staff_identity.resolve_staff` runs: a Booking-only or CRM-only
    person's Today load is a normal answer, so it leaves no ``staff_identity_refused`` line (ADR 0025 6.9 #8)."""
    if staff_identity.role_from_groups(principal.groups) is None and not staff_identity.has_custom_group(
            principal.groups):
        return wc.NONE, "no_cis_group", []
    try:
        identity = await staff_identity.resolve_staff(pool, principal, bind=False)
        staff_mfa.check(identity, token)
    except staff_identity.StaffAuthError as exc:
        if exc.status == 503:
            raise _Refused(_refuse(503, "unavailable", client=client)) from exc
        access = wc.MFA_REQUIRED if exc.detail == staff_mfa.MFA_REQUIRED else wc.NONE
        return access, exc.reason, []
    owner = await _business_owner(pool, identity.admin_id)
    publishes = await _publishes(pool, identity.capabilities, identity.role)
    # AA-1368: the staff id makes review_assigned_to_me count the caller's own assigned rows (My work's same filter)
    viewer = Viewer(role=identity.role, perms=identity.capabilities, actor=f"admin:{identity.admin_id}",
                    is_business_owner=owner, staff_id=str(identity.admin_id) if identity.admin_id else None,
                    publishes=publishes)
    try:
        tabs = role_tabs.tabs_for(identity.role, await role_tabs.session_matrix(identity))
        queues = await wc.count_queues(pool, viewer, tabs=tabs)
    except Exception as exc:  # noqa: BLE001 - a pool failure: the relay shows "unavailable", never 0
        logger.error("workqueue_counts_unavailable", app=wc.APP, error=type(exc).__name__)
        raise _Refused(_refuse(503, "unavailable", client=client)) from exc
    return wc.GRANTED, "ok", queues


@router.get("/counts", response_model=wc.WorkqueueCounts,
            summary="CIS open-item counts of a staff member of another app (counts only)")
async def workqueue_counts(request: Request) -> JSONResponse:
    started = time.monotonic()
    if request.url.query:
        return _refuse(400, "no_params")
    limits = await wc.Limits.current()
    if not limits.serve_enabled:
        return _refuse(503, "workqueue_disabled")
    try:
        token, principal, client = await _peer_principal(request, limits)
        access, reason, queues = await _person_queues(request.app.state.pool, principal, token, client)
    except _Refused as refused:
        return refused.response
    logger.info("workqueue_counts_served", app=wc.APP, client=client, sub=principal.sub, access=access,
                queues=len(queues), reason=reason, ms=int((time.monotonic() - started) * 1000))
    return JSONResponse(wc.body(access, queues), headers=NO_STORE)
