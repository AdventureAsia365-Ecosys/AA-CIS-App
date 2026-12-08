"""WORKFORCE tokens of the other apps' staff clients on the CIS workqueue serve route (AA-1389, root ADR 0025
decision 6).

``GET /workqueue/v1/counts`` is the route class ``workqueue`` (ADR 0006 §8 rule 6 as amended by ADR 0025): the Booking
and Partner relays forward the person's own WORKFORCE access token, verified by them for that request, and CIS counts
what waits for that person here. This module holds the route's OWN :class:`MultiIssuerVerifier` with exactly the pairs
WORKFORCE x {booking-staff, crm-staff}. The peer clients are never added to
:func:`api.core.identity_config.cis_staff_issuers` (a test keeps them out), so a Booking or CRM staff token stays 401 on
every CIS staff path, and the CIS clients (``cis-admin``, ``breakglass``, the preview client) and ``academy-web`` are
403 ``wrong_audience`` here.

Configuration follows :mod:`api.core.learn_identity`: the Dev value is a code constant with an env override, so the Dev
CIS task definition needs no new variable. The code default applies **only** while ``ENVIRONMENT`` is dev / test /
local: any other environment must set both variables in its task definition, or the route answers 503 (fail closed,
so a client id of another pool can never match by accident). Client ids are public values (every authorize URL and
token carries them).

- ``COGNITO_BOOKING_STAFF_CLIENT_ID``  default (Dev only) :data:`DEV_BOOKING_STAFF_CLIENT_ID`
- ``COGNITO_CRM_STAFF_CLIENT_ID``      default (Dev only) :data:`DEV_CRM_STAFF_CLIENT_ID`

A peer client id that is not a Cognito client id, or equals a CIS staff client or ``academy-web``, fails closed:
:func:`workqueue_issuer_config` raises ``ValueError`` and the route answers 503.

Outcomes of :func:`verify_peer_token`: no key set -> ``AuthUnavailable`` (503); malformed, expired, badly signed, an
unknown issuer, an ID token -> ``InvalidToken`` (401); a validly signed WORKFORCE token of another client, or a token of
another known pool (PARTNER, M2M, EXTERNAL) -> :class:`WrongAudience` (403 ``wrong_audience``). The refusals read only
the unverified issuer to choose the status code; they never grant anything.

:func:`self_service_scope` reads the ``scope`` claim of an already verified token: the route refuses (403
``scope_refused``) a token that holds ``aws.cognito.signin.user.admin`` (ADR 0025 6.3, threat T1b).
"""

from __future__ import annotations

import os
from typing import Optional

import jwt

from api.core import identity_config
from api.core.identity_verifier import InvalidToken, IssuerConfig, JwksFetcher, MultiIssuerVerifier, Principal
from api.core.partner_identity import CLIENT_NOT_ALLOWED, _unverified_claims

WORKQUEUE = "workqueue"

DEV_BOOKING_STAFF_CLIENT_ID = "5ifl9dgkr8a5outnmsjc8v1kt3"
DEV_CRM_STAFF_CLIENT_ID = "7hhpl5q23ccm5pfjd55klo9l11"
ENV_BOOKING_STAFF_CLIENT_ID = "COGNITO_BOOKING_STAFF_CLIENT_ID"
ENV_CRM_STAFF_CLIENT_ID = "COGNITO_CRM_STAFF_CLIENT_ID"

# The Cognito self-service scope (enrol an authenticator, change attributes): never accepted here (T1b).
SELF_SERVICE_SCOPE = "aws.cognito.signin.user.admin"

BOOKING_STAFF = "booking-staff"
CRM_STAFF = "crm-staff"

_verifier: Optional[MultiIssuerVerifier] = None


class WrongAudience(Exception):  # noqa: N818 - reads as an outcome, like InvalidToken
    """A verified token of another client, or a token of another known pool: 403 ``wrong_audience``."""


DEV_ENVIRONMENTS = frozenset({"dev", "test", "local"})


def _client(env: str, default: str) -> str:
    """The env value, else the Dev default while ENVIRONMENT is dev / test / local, else "" (not configured)."""
    dev = os.environ.get("ENVIRONMENT", "").strip().lower() in DEV_ENVIRONMENTS
    return (os.environ.get(env) or "").strip() or (default if dev else "")


def peer_clients() -> dict[str, str]:
    """client id -> client kind of the clients this route accepts."""
    return {_client(ENV_BOOKING_STAFF_CLIENT_ID, DEV_BOOKING_STAFF_CLIENT_ID): BOOKING_STAFF,
            _client(ENV_CRM_STAFF_CLIENT_ID, DEV_CRM_STAFF_CLIENT_ID): CRM_STAFF}


def workqueue_issuer_config() -> IssuerConfig:
    """WORKFORCE x {booking-staff, crm-staff}, the Cognito access-token profile. ``ValueError`` on a bad configuration
    (not a Cognito client id, the two equal, or one equal to a CIS staff client or ``academy-web``)."""
    from api.core.learn_identity import academy_web_client_id  # noqa: PLC0415 - learn_identity imports partner code

    clients = peer_clients()
    if len(clients) != 2 or not all(c and c.isalnum() for c in clients):
        raise ValueError("the workqueue peer clients must be two distinct Cognito app client ids")
    own = {identity_config.cis_admin_client_id(), identity_config.breakglass_client_id(),
           identity_config.cis_admin_preview_client_id(), academy_web_client_id()} - {""}
    if own & set(clients):
        raise ValueError("a workqueue peer client equals a CIS client")
    return IssuerConfig(issuer=identity_config.workforce_issuer(), client_ids=frozenset(clients), name=WORKQUEUE)


def build_workqueue_verifier(fetcher: JwksFetcher | None = None) -> MultiIssuerVerifier:
    return MultiIssuerVerifier((workqueue_issuer_config(),), fetcher)


def get_workqueue_verifier() -> MultiIssuerVerifier:
    """Process-wide verifier of the serve route (built on first use). ``ValueError`` on a bad configuration."""
    global _verifier
    if _verifier is None:
        _verifier = build_workqueue_verifier()
    return _verifier


def set_workqueue_verifier(verifier: Optional[MultiIssuerVerifier]) -> None:
    """Install (tests) or drop (None) the process-wide verifier."""
    global _verifier
    _verifier = verifier


def _foreign_pool(token: str) -> bool:
    """A validly shaped token of another Cognito pool (PARTNER, M2M, EXTERNAL): a 403, not a 401."""
    iss = _unverified_claims(token).get("iss")
    return isinstance(iss, str) and iss.startswith("https://cognito-idp.") and iss != identity_config.workforce_issuer()


async def verify_peer_token(token: str) -> Principal:
    """The verified peer staff principal; raises InvalidToken (401), WrongAudience (403), AuthUnavailable (503) or
    ValueError (configuration, 503)."""
    verifier = get_workqueue_verifier()
    try:
        return await verifier.verify(token)
    except InvalidToken as exc:
        if str(exc) == CLIENT_NOT_ALLOWED or (str(exc) == "unknown issuer" and _foreign_pool(token)):
            raise WrongAudience(str(exc)) from exc
        raise


def client_kind(client_id: str) -> str:
    return peer_clients().get(client_id, "unknown")


def self_service_scope(token: str) -> bool:
    """True when the (already verified) token's ``scope`` holds the Cognito self-service scope."""
    try:
        claims = jwt.decode(token, options={"verify_signature": False})
    except jwt.PyJWTError:
        return True  # cannot read it: refuse (it verified, so this does not happen)
    scope = claims.get("scope") if isinstance(claims, dict) else None
    if scope is None:
        return False
    if not isinstance(scope, str):
        return True
    return SELF_SERVICE_SCOPE in scope.split()
