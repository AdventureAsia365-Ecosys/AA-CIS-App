"""AA-1390 — the relay behind ``GET /admin/today/peers``: what waits for the signed-in person in the other apps (root
ADR 0025 decision 6, contract ``workqueue.counts.v1``), asked with the person's OWN verified access token. The twin of
AA-Booking ``backend/app/workqueue_peers.py``: same states, limits and cache rules.

**Who may be asked for.** The token comes only from what the staff bearer middleware verified for this request (the
scope state, :func:`session_of`), never from a raw header (``platform_apps.relay_authorization`` falls back to one: not
used here). Before the cache is read, in this order, each with **zero** outbound calls: a peer whose registry block has
no keys -> ``none``; the relay switched off, unreadable, or outside dev / test / local before Phase B -> ``disabled``
(:mod:`api.services.workqueue_relay_settings`); a view-as session -> ``view_as``; no verified token, a client other than
``cis-admin`` (break-glass and the Preview client pass the staff verifier), a preview session or the self-service scope
-> ``unavailable``.

**What goes out.** One GET to a fixed https origin (:func:`peer_origin`, never an admin setting: it decides where a
token goes) and a fixed path, no query, no redirect, no proxy or netrc from the environment, exactly three headers:
``Authorization``, ``Accept`` and the constant ``User-Agent`` (``Host`` is HTTP itself). The user agent is there because
the web ACL in front of the peer refuses a request without one (AWS sub-rule ``NoUserAgent_HEADER``, a 403 at the edge).
The request is built by hand so httpx adds none of its defaults; Sentry adds none either
(``trace_propagation_targets=[]``, ``shared/sentry_init.py``).

**What comes back.** Counts belong to the owning app: nothing is recounted or guessed, and unknown is never 0. A strict
body (registry keys only, whole numbers or null); anything else is a failure. The outcomes (:meth:`Relay._settle`):

- 200 granted -> ``ok``, or ``partial`` when a queue has no number; 200 with access ``none`` / ``link_required`` /
  ``mfa_required`` -> that state, without counts. All are kept ``relay_fresh_s``;
- a timeout, a network error, a bad body, any other status -> the last counts as ``stale`` while they are at most
  ``relay_stale_max_s`` old (age from the last good answer), then ``unavailable``. The failure is never kept;
- 429 -> ``rate_limited``, with the last counts under the same age rule, and no call until Retry-After has passed;
- 401, 403 and 503 ``workqueue_disabled`` -> the kept answer is dropped, ``unavailable``.

**Cache.** In this process only, never in the database. The key is the verified person (issuer, sub, client, the set of
``amr`` factors, the E2E and preview flags) and the peer: the owning app's MFA rule reads ``amr``, so two sessions of
one administrator with different factors never share an answer. Requests of one key that arrive together share one call.

One log line per call: peer, state, HTTP status, reason, ms, number of queues, stale flag, staff id. Never a token,
name, e-mail, count or body.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Annotated, Any, Literal, Mapping, Optional

import httpx
import structlog
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from api.core import identity_config, staff_mfa, workqueue_identity
from api.core.app_registry import APPS, CRM_PARTNER_ORIGIN
from api.core.staff_identity import StaffIdentity
from api.services import workqueue_counts as wc
from api.services.workqueue_relay_settings import TIMEOUT_MS_HIGH, RelayValues

logger = structlog.get_logger()

OK, PARTIAL, STALE, UNAVAILABLE = "ok", "partial", "stale", "unavailable"
RATE_LIMITED, VIEW_AS, DISABLED = "rate_limited", "view_as", "disabled"
State = Literal[
    "ok", "partial", "stale", "unavailable", "rate_limited",
    "none", "link_required", "mfa_required", "view_as", "disabled",
]

MAX_ENTRIES = 2000  # technical-constant: memory bound of the answer cache (people x peers), oldest use dropped first
MAX_BODY_BYTES = 65_536  # technical-constant: far above 64 queues of the contract; a longer body is a bad body
USER_AGENT = "aa-cis-relay"  # fixed text: no version, person or environment (module docstring)
RETRY_AFTER_S = 60  # technical-constant: the serve routes count per minute; used when Retry-After is missing or longer


@dataclass(frozen=True)
class Peer:
    """One serve route: its name in the contract and its queue keys (key -> band), in registry order."""

    app: str
    path: str
    queues: dict[str, str]


# The Booking and CRM blocks of the root registry (docs/contracts/rules/workqueue.registry.v1.json; the image does not
# hold docs/, so they are constants here and a test keeps them in step). A peer without keys is never asked.
BOOKING = Peer(
    "booking",
    "/booking/workqueue/v1/counts",
    {
        "my_open_cases": "do",
        "trip_checks_overdue": "late",
        "trip_checks_unassigned": "late",
        "b2b_on_request": "do",
        "supplier_bills_overdue": "late",
        "supplier_bills_due_soon": "do",
        "agency_invoices_overdue": "late",
        "contracts_ending_soon": "watch",
        "supplier_bills_to_approve": "decide",
        "supplier_bills_to_pay": "decide",
        "agency_payments_to_approve": "decide",
        "stop_sales_to_review": "decide",
        "suppliers_to_activate": "decide",
        "billing_changes_to_approve": "decide",
        "supplier_bank_to_approve": "decide",
        "price_versions_to_approve": "decide",
        "addons_to_publish": "decide",
        "season_changes_to_approve": "decide",
        "holiday_events_to_approve": "decide",
        "owner_self_approvals": "watch",
        "cancellations_contract_mismatch": "watch",
    },
)
PARTNER = Peer("partner", "/crm/workqueue/v1/counts", {})
PEERS = (BOOKING, PARTNER)

# Where the person's own token may be sent: the Dev origin in dev / test / local, else (or to override it) the env
# variable. A value that is not https://<name>.<ecosystem zone> stops start-up (the relay is built on import).
ORIGINS: dict[str, tuple[str, str]] = {
    BOOKING.app: ("WORKQUEUE_PEER_BOOKING_ORIGIN", APPS["booking"].health_base or ""),
    PARTNER.app: ("WORKQUEUE_PEER_CRM_ORIGIN", CRM_PARTNER_ORIGIN),
}
ORIGIN_RE = re.compile(r"https://[a-z0-9-]{1,63}\.lumiguides\.it\.com")


def peer_origin(app: str) -> str:
    """The https origin of one peer's API, "" when none is configured (the peer is then not asked)."""
    name, dev_default = ORIGINS[app]
    dev = os.environ.get("ENVIRONMENT", "").strip().lower() in wc.DEV_ENVIRONMENTS
    origin = os.environ.get(name) or (dev_default if dev else "")
    if origin and not ORIGIN_RE.fullmatch(origin):
        raise ValueError(f"{name} must be an https:// origin of the ecosystem zone, or empty")
    return origin


Count = Annotated[int, Field(strict=True, ge=0, le=wc.MAX_COUNT)]


class _Queue(BaseModel):
    model_config = ConfigDict(extra="allow")  # an unknown field is dropped and logged, never passed on
    key: str = Field(strict=True, pattern=r"^[a-z][a-z0-9_]{1,63}$")
    band: Literal["late", "due_today", "decide", "do", "watch"]
    counted: Optional[Count]
    late: Optional[Count]
    due_today: Optional[Count]
    available: bool = Field(strict=True)


class _Body(BaseModel):
    model_config = ConfigDict(extra="allow")
    contract: Literal["workqueue.counts.v1"]
    app: str = Field(strict=True)
    checked_at: str = Field(strict=True, pattern=r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d{1,9})?(Z|[+-]\d\d:\d\d)$")
    access: Literal["granted", "none", "link_required", "mfa_required"]
    queues: list[_Queue] = Field(max_length=64)


class PeerQueue(BaseModel):
    """One queue of another app, as that app counted it (``counted`` null: no number, never 0)."""

    key: str
    band: Literal["late", "due_today", "decide", "do", "watch"]
    counted: Optional[int]
    late: Optional[int]
    due_today: Optional[int]
    available: bool


class PeerCounts(BaseModel):
    app: Literal["booking", "partner"]
    state: State
    checked_at: Optional[datetime] = Field(default=None, description="When CIS last got an answer (UTC)")
    age_s: Optional[int] = Field(default=None, description="Seconds since that answer")
    queues: list[PeerQueue] = Field(default_factory=list)


class PeersOut(BaseModel):
    peers: list[PeerCounts]


@dataclass(frozen=True)
class Answer:
    """A good answer of a peer: counts (ok, partial) or an access state without counts."""

    state: State
    queues: tuple[PeerQueue, ...]
    checked_at: datetime
    at: float  # the relay's clock

    @property
    def has_counts(self) -> bool:
        return self.state in (OK, PARTIAL)


@dataclass(frozen=True)
class Outcome:
    """One call: ``answered`` (state, queues), ``failed``, ``dropped`` or ``limited`` (retry_after)."""

    kind: Literal["answered", "failed", "dropped", "limited"]
    status: Optional[int] = None
    reason: str = "-"
    state: State = UNAVAILABLE
    queues: tuple[PeerQueue, ...] = ()
    retry_after: int = 0


@dataclass
class _Entry:
    answer: Optional[Answer] = None
    retry_at: float = 0.0


@dataclass(frozen=True)
class _Caller:
    """The verified person of one request. The token lives here and in the one request made with it."""

    token: str = field(repr=False)
    identity: tuple[Any, ...]
    staff_id: str


class BadBody(ValueError):
    """The peer's 200 body is not a workqueue.counts.v1 answer of that peer (the text is a fixed code)."""


@dataclass(frozen=True)
class Session:
    """What the staff bearer middleware verified for one request: the person, the view-as session, the token."""

    identity: Optional[StaffIdentity]
    view: Any
    token: Optional[str] = field(default=None, repr=False)


def session_of(scope: Mapping[str, Any]) -> Session:
    """The verified session of a request, from the scope state only (empty when the middleware verified nothing)."""
    from api.middleware.staff_bearer import STAFF_ACCESS_TOKEN, STAFF_VIEW_AS  # noqa: PLC0415 - imports staff_authz

    state = scope.get("state")
    state = state if isinstance(state, dict) else {}
    identity, token = state.get("staff_identity"), state.get(STAFF_ACCESS_TOKEN)
    return Session(identity=identity if isinstance(identity, StaffIdentity) else None, view=state.get(STAFF_VIEW_AS),
                   token=token if isinstance(token, str) and token else None)


def caller_or_refusal(session: Session) -> _Caller | tuple[State, str]:
    """The person to ask for, or (state, reason) when nothing may be sent. The view check is first: inside a view the
    session is still the viewer's own."""
    identity, token = session.identity, session.token
    if session.view is not None or (identity is not None and identity.view_as is not None):
        return VIEW_AS, "view_as"
    if identity is None or token is None:
        return UNAVAILABLE, "no_verified_token"
    if identity.client_id != identity_config.cis_admin_client_id():
        return UNAVAILABLE, "other_client"
    if identity.preview:
        return UNAVAILABLE, "preview"
    if workqueue_identity.self_service_scope(token):
        return UNAVAILABLE, "self_service_scope"
    amr = frozenset(staff_mfa.token_amr(token))
    e2e = identity.e2e_read_only or identity.e2e_owner
    key = (identity.iss, identity.sub, identity.client_id, amr, e2e, identity.preview)
    return _Caller(token, key, identity.admin_id)


def _no_constant(name: str) -> Any:
    raise ValueError(name)  # NaN, Infinity: not JSON


def parse_body(peer: Peer, raw: bytes) -> tuple[State, tuple[PeerQueue, ...]]:
    """(state, queues) of a 200 body, or :class:`BadBody`. Unknown keys and fields are dropped, with one log line that
    holds how many (never what the peer wrote)."""
    try:
        body = _Body.model_validate(json.loads(raw, parse_constant=_no_constant))
    except ValidationError as exc:
        raise BadBody("shape") from exc
    except (ValueError, RecursionError) as exc:
        raise BadBody("not_json") from exc
    if body.app != peer.app:
        raise BadBody("other_app")
    keys = [q.key for q in body.queues]
    if len(set(keys)) != len(keys):
        raise BadBody("duplicate_key")
    unknown = sum(1 for key in keys if key not in peer.queues)
    fields = len(body.model_extra or {}) + sum(len(q.model_extra or {}) for q in body.queues)
    if unknown or fields:
        logger.warning("workqueue_peer_dropped", app=peer.app, unknown_queues=unknown, unknown_fields=fields)
    if body.access != wc.GRANTED:
        return body.access, ()
    by_key = {q.key: q for q in body.queues}
    queues = tuple(_peer_queue(by_key[key], band) for key, band in peer.queues.items() if key in by_key)
    return (OK if all(q.available for q in queues) else PARTIAL), queues


def _peer_queue(q: _Queue, band: str) -> PeerQueue:
    known = q.available and q.counted is not None
    return PeerQueue(
        key=q.key,
        band=band,
        counted=q.counted if known else None,
        late=q.late if known else None,
        due_today=q.due_today if known else None,
        available=known,
    )


def _retry_after(response: httpx.Response) -> int:
    value = response.headers.get("retry-after", "").strip()
    if not (value.isascii() and value.isdigit()) or len(value) > len(str(RETRY_AFTER_S)):
        return RETRY_AFTER_S
    return max(1, min(RETRY_AFTER_S, int(value)))


async def _read(response: httpx.Response) -> bytes:
    if response.headers.get("content-encoding", "identity").lower() != "identity":
        raise BadBody("encoded")  # never asked for: we send no Accept-Encoding
    raw = bytearray()
    async for chunk in response.aiter_bytes():
        raw += chunk
        if len(raw) > MAX_BODY_BYTES:
            raise BadBody("too_long")
    return bytes(raw)


def _switched_off(raw: bytes) -> bool:
    try:
        body = json.loads(raw)
    except (ValueError, RecursionError):
        return False
    return isinstance(body, dict) and body.get("detail") == "workqueue_disabled"


async def _outcome(peer: Peer, response: httpx.Response) -> Outcome:
    status = response.status_code
    if status in (401, 403):
        return Outcome("dropped", status, "refused")
    if status == 429:
        return Outcome("limited", status, "rate_limited", retry_after=_retry_after(response))
    try:
        if status == 200:
            state, queues = parse_body(peer, await _read(response))
            return Outcome("answered", status, state=state, queues=queues)
        if status == 503 and _switched_off(await _read(response)):
            return Outcome("dropped", status, "workqueue_disabled")
    except BadBody as exc:
        return Outcome("failed", status, f"bad_body_{exc}")
    return Outcome("failed", status, "redirect" if response.is_redirect else "http_error")


class Relay:
    """The relay of one API process: its cache, the calls in flight and one HTTP client (:data:`RELAY`)."""

    def __init__(self, *, transport: Optional[httpx.AsyncBaseTransport] = None,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._origins = {peer.app: peer_origin(peer.app) for peer in PEERS}
        self._transport = transport
        self._clock = clock
        self._client: Optional[httpx.AsyncClient] = None
        self._entries: OrderedDict[tuple[Any, ...], _Entry] = OrderedDict()
        self._flights: dict[tuple[Any, ...], asyncio.Task[PeerCounts]] = {}
        self._slots: dict[str, tuple[int, asyncio.Semaphore]] = {}

    async def aclose(self) -> None:
        for task in list(self._flights.values()):
            task.cancel()
        client, self._client = self._client, None
        if client is not None:
            await client.aclose()

    async def fetch_peers(self, session: Session, values: RelayValues) -> PeersOut:
        """Every peer's counts for this person, peers in parallel. Never raises for a peer's sake."""
        caller = caller_or_refusal(session) if values.enabled else (DISABLED, "switched_off")
        return PeersOut(peers=await asyncio.gather(*(self._peer(peer, caller, values) for peer in PEERS)))

    async def _peer(self, peer: Peer, caller: _Caller | tuple[State, str], values: RelayValues) -> PeerCounts:
        if not peer.queues:
            return PeerCounts(app=peer.app, state=wc.NONE)
        if not isinstance(caller, _Caller):
            state, reason = caller
            logger.info("workqueue_peer_not_asked", app=peer.app, state=state, reason=reason)
            return PeerCounts(app=peer.app, state=state)
        origin = self._origins[peer.app]
        if not origin:
            logger.warning("workqueue_peer_not_asked", app=peer.app, state=UNAVAILABLE, reason="no_origin")
            return PeerCounts(app=peer.app, state=UNAVAILABLE)
        key = (peer.app, *caller.identity)
        entry = self._entries.get(key)
        if entry is not None:
            self._entries.move_to_end(key)
            now = self._clock()
            if entry.answer is not None and now - entry.answer.at < values.fresh_s:
                return self._shown(peer, entry.answer, entry.answer.state)
            if now < entry.retry_at:
                return self._old_or(peer, entry.answer, RATE_LIMITED, values)
        flight = self._flights.get(key)
        if flight is None:
            flight = asyncio.create_task(self._ask(peer, origin, caller, key, values), name="workqueue-peer")
            self._flights[key] = flight
            flight.add_done_callback(lambda _: self._flights.pop(key, None))
        # shield: a browser that goes away cancels its own request, not the call other requests wait for
        return await asyncio.shield(flight)

    async def _ask(self, peer: Peer, origin: str, caller: _Caller, key: tuple[Any, ...],
                   values: RelayValues) -> PeerCounts:
        started = time.monotonic()
        outcome = await self._call(peer, origin, caller.token, values)
        out = self._settle(peer, key, outcome, values)
        emit = logger.info if outcome.kind == "answered" else logger.warning
        emit("workqueue_peer_read", app=peer.app, state=out.state, status=outcome.status, reason=outcome.reason,
             ms=int((time.monotonic() - started) * 1000), queues=len(out.queues),
             stale=outcome.kind != "answered" and out.checked_at is not None, staff_id=caller.staff_id)
        return out

    async def _call(self, peer: Peer, origin: str, token: str, values: RelayValues) -> Outcome:
        """One GET under one total limit; the wait for a free slot counts inside it. Never raises (only the type of an
        error is kept: its text may quote the request)."""
        try:
            async with asyncio.timeout(values.timeout_ms / 1000):
                async with self._slot(peer.app, values.max_parallel):
                    return await self._get(peer, origin, token)
        except TimeoutError:
            return Outcome("failed", reason="timeout")
        except Exception as exc:  # noqa: BLE001 - a peer's failure is a state on the page, never a 500 of Today
            return Outcome("failed", reason=type(exc).__name__)

    async def _get(self, peer: Peer, origin: str, token: str) -> Outcome:
        if self._client is None:
            # trust_env=False: no proxy and no netrc from the environment; httpx's own limit is per phase, so it is
            # only the outer bound; the total limit of _call is the one in force.
            self._client = httpx.AsyncClient(
                transport=self._transport, trust_env=False, follow_redirects=False, timeout=TIMEOUT_MS_HIGH / 1000
            )
        # Built by hand and sent as it is: client.get() would add httpx's own headers and cookies.
        request = httpx.Request(
            "GET",
            origin + peer.path,
            headers={"Authorization": f"Bearer {token}", "Accept": "application/json", "User-Agent": USER_AGENT},
        )
        response = await self._client.send(request, stream=True, auth=None, follow_redirects=False)
        try:
            return await _outcome(peer, response)
        finally:
            await response.aclose()

    def _slot(self, app: str, limit: int) -> asyncio.Semaphore:
        """The calls in flight to one peer. A changed limit starts a new semaphore; those out finish on theirs."""
        held = self._slots.get(app)
        if held is None or held[0] != limit:
            held = self._slots[app] = (limit, asyncio.Semaphore(limit))
        return held[1]

    def _settle(self, peer: Peer, key: tuple[Any, ...], outcome: Outcome, values: RelayValues) -> PeerCounts:
        """Keep or drop the answer (module docstring) and say what the page shows."""
        if outcome.kind == "answered":
            answer = Answer(outcome.state, outcome.queues, datetime.now(timezone.utc), self._clock())
            self._keep(key, _Entry(answer))
            return self._shown(peer, answer, answer.state)
        if outcome.kind == "dropped":
            self._entries.pop(key, None)
            return PeerCounts(app=peer.app, state=UNAVAILABLE)
        old = self._entries.get(key)
        answer = old.answer if old is not None else None
        if outcome.kind == "limited":
            self._keep(key, _Entry(answer, self._clock() + outcome.retry_after))
            return self._old_or(peer, answer, RATE_LIMITED, values)
        return self._old_or(peer, answer, UNAVAILABLE, values, shown=STALE)

    def _keep(self, key: tuple[Any, ...], entry: _Entry) -> None:
        self._entries[key] = entry
        self._entries.move_to_end(key)
        while len(self._entries) > MAX_ENTRIES:
            self._entries.popitem(last=False)

    def _old_or(
        self, peer: Peer, answer: Optional[Answer], state: State, values: RelayValues, *, shown: Optional[State] = None
    ) -> PeerCounts:
        """The last counts while they are young enough (as ``shown``, default ``state``), else ``state`` alone."""
        if answer is None or not answer.has_counts or self._clock() - answer.at > values.stale_max_s:
            return PeerCounts(app=peer.app, state=state)
        return self._shown(peer, answer, shown or state)

    def _shown(self, peer: Peer, answer: Answer, state: State) -> PeerCounts:
        age = max(0, int(self._clock() - answer.at))
        return PeerCounts(
            app=peer.app, state=state, checked_at=answer.checked_at, age_s=age, queues=list(answer.queues)
        )


RELAY = Relay()  # built on import, so a bad origin stops start-up
