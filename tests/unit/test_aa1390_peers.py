"""AA-1390 — GET /admin/today/peers: the relay that asks another app for the signed-in person's counts with the person's
own access token (root ADR 0025 decision 6; relay tests 2, 5, 6, 7, 10 and 11 of 6.9). The twin of AA-Booking
backend/tests/unit/test_aa1390_peers.py.

- who may be asked for: view-as, preview, break-glass, another client, the self-service scope, no verified token and the
  switch give their state with ZERO calls, also when the person's own answer is in the cache;
- what goes out: exactly Authorization, Accept and a constant User-Agent (Sentry on), no query, no redirect followed, no
  cookie, never the raw header;
- what each answer becomes, the cache rules, the limits; log lines without token, name, e-mail or count.
httpx MockTransport, a fake clock, local RSA keys: no network."""
from __future__ import annotations

import asyncio
import json
from dataclasses import replace
from pathlib import Path
from typing import Any, Callable, Optional
from unittest.mock import patch

import httpx
import pytest
import sentry_sdk
from fastapi.testclient import TestClient
from structlog.testing import capture_logs

from api.core import identity_config, staff_identity, staff_view_as
from api.main import app
from api.services import workqueue_counts as wc
from api.services import workqueue_peers as wp
from api.services import workqueue_relay_settings as rs
from shared import sentry_init
from tests.unit.aa854_cognito_staff import (
    BREAKGLASS, CIS_ADMIN, EMAIL, ISS, SUB, Directory, StaffIssuer, install_issuer,
)

ROOT = Path(__file__).resolve().parents[2]
PATH = "/admin/today/peers"
ORIGIN = "https://api-booking.lumiguides.it.com"
BOOKING_URL = ORIGIN + "/booking/workqueue/v1/counts"
PERSON = "Quynh Example"
ON = rs.RelayValues(enabled=True, fresh_s=60, stale_max_s=900, timeout_ms=2000, max_parallel=8)
OFF = replace(ON, enabled=False)
KEYS = StaffIssuer(ISS)  # one RSA key for the relay tests: a token is signed, never verified, there


def queue(key: str = "b2b_on_request", counted: Any = 7, **extra: Any) -> dict[str, Any]:
    band = wp.BOOKING.queues.get(key, "do")
    return {"key": key, "band": band, "counted": counted, "late": None, "due_today": None, "available": True,
            **extra}


def counts(*queues: dict[str, Any], access: str = "granted", **extra: Any) -> dict[str, Any]:
    return {"contract": "workqueue.counts.v1", "app": "booking", "checked_at": "2026-12-29T01:12:00Z",
            "access": access, "queues": list(queues), **extra}


class FakePeer:
    """The Booking serve route: answers ``self.answer`` (a body, a (status, body, headers) or a handler); keeps calls."""

    def __init__(self, answer: Any = None) -> None:
        self.answer = counts(queue()) if answer is None else answer
        self.requests: list[httpx.Request] = []

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        answer = self.answer
        if isinstance(answer, Exception):
            raise answer
        if callable(answer):
            return await answer(request)
        status, body, headers = answer if isinstance(answer, tuple) else (200, answer, {})
        if isinstance(body, dict):
            return httpx.Response(status, json=body, headers=headers)
        return httpx.Response(status, content=body, headers=headers)


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def make_relay(peer: Any, clock: Optional[Callable[[], float]] = None) -> wp.Relay:
    return wp.Relay(transport=httpx.MockTransport(peer), clock=clock or Clock())


def session(sub: str = "sub-a", amr: tuple[str, ...] = ("pwd", "otp"), view: Any = None, token: Any = "", *,
            client_id: str = CIS_ADMIN, flags: Optional[dict] = None, **claims: Any) -> wp.Session:
    identity = staff_identity.StaffIdentity(
        admin_id=f"id-{sub}", username=sub, role="admin", db_role="admin", email=EMAIL, display_name=PERSON, iss=ISS,
        sub=sub, client_id=client_id, **(flags or {}))
    if token == "":
        token = KEYS.token(sub=sub, client_id=client_id, amr=list(amr), **claims)
    return wp.Session(identity=identity, view=view, token=token)


@pytest.fixture(autouse=True)
def _dev(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "test")
    for name, _ in wp.ORIGINS.values():
        monkeypatch.delenv(name, raising=False)


async def ask(relay: wp.Relay, who: Optional[wp.Session] = None, values: rs.RelayValues = ON) -> wp.PeerCounts:
    out = await relay.fetch_peers(who or session(), values)
    assert [p.app for p in out.peers] == ["booking", "partner"]
    assert out.peers[1] == wp.PeerCounts(app="partner", state="none")  # no registry keys yet: never asked
    return out.peers[0]


def counted(p: wp.PeerCounts) -> dict[str, Optional[int]]:
    return {q.key: q.counted for q in p.queues}


def test_the_peer_keys_are_the_registry_blocks():
    apps = json.loads((ROOT / "docs/contracts/rules/workqueue.registry.v1.json").read_text())["apps"]
    for peer in wp.PEERS:
        assert list(peer.queues.items()) == [(k, q["band"]) for k, q in apps[peer.app]["queues"].items()]
    assert {p.app for p in wp.PEERS} | {wc.APP} == set(apps)


# ── zero calls, also with a warm cache ────────────────────────────────────────────────────────────────────────

SCOPE = "openid aws.cognito.signin.user.admin"
REFUSED = {
    "view_as": ({"view": object()}, ON, "view_as"),
    "view_as_identity": ({"flags": {"view_as": object()}}, ON, "view_as"),
    "view_as_no_token": ({"view": object(), "token": None}, ON, "view_as"),
    "view_as_breakglass": ({"view": object(), "client_id": BREAKGLASS}, ON, "view_as"),
    "preview": ({"flags": {"preview": True}}, ON, "unavailable"),
    "breakglass": ({"client_id": BREAKGLASS}, ON, "unavailable"),
    "other_client": ({"client_id": "booking-staff"}, ON, "unavailable"),
    "admin_scope": ({"scope": SCOPE}, ON, "unavailable"),
    "odd_scope": ({"scope": ["openid"]}, ON, "unavailable"),
    "no_token": ({"token": None}, ON, "unavailable"),
    "relay_off": ({}, OFF, "disabled"),
}


@pytest.mark.asyncio
@pytest.mark.parametrize("case", list(REFUSED))
async def test_nothing_is_sent_and_no_kept_count_is_shown(case):
    who, values, state = REFUSED[case]
    peer = FakePeer()
    relay = make_relay(peer)
    for warm in (False, True):
        if warm:
            assert (await ask(relay)).state == "ok" and len(peer.requests) == 1
        assert await ask(relay, session(**who), values) == wp.PeerCounts(app="booking", state=state)
        assert len(peer.requests) == int(warm)


@pytest.mark.parametrize("scope", [{}, {"state": None}, {"state": {}}, {"state": {"staff_access_token": "x.y.z"}},
                                   {"state": {"staff_identity": "someone", "staff_access_token": "x.y.z"}}])
def test_a_request_the_middleware_did_not_verify_has_no_caller(scope):
    who = wp.session_of({**scope, "headers": [(b"authorization", b"Bearer raw.header.token")]})
    assert who.identity is None and wp.caller_or_refusal(who) == ("unavailable", "no_verified_token")


@pytest.mark.asyncio
async def test_no_origin_is_unavailable_without_a_call(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "prod")
    peer = FakePeer()
    assert (await ask(make_relay(peer))).state == "unavailable" and peer.requests == []


# ── what goes out ─────────────────────────────────────────────────────────────────────────────────────────────


class _Capture(sentry_sdk.transport.Transport):
    def capture_envelope(self, envelope: Any) -> None:
        pass


@pytest.mark.asyncio
async def test_exactly_three_headers_leave_with_sentry_on(monkeypatch):
    who = session()
    peer = FakePeer((200, counts(queue()), {"Set-Cookie": "track=1; Domain=lumiguides.it.com; Path=/"}))
    clock = Clock()
    real_init = sentry_sdk.init
    monkeypatch.setattr(sentry_init, "_get_dsn", lambda: "https://public@o1.ingest.example.test/1")
    with patch("sentry_sdk.init", lambda **kw: real_init(**{**kw, "traces_sample_rate": 1.0}, transport=_Capture)):
        sentry_init.init_sentry()
    try:
        assert sentry_sdk.get_client().get_integration("httpx") is not None  # it starts by itself
        with sentry_sdk.start_transaction(name="today"):
            relay = make_relay(peer, clock)
            await ask(relay, who)
            clock.now += 61  # a second call: a cookie the peer set must not come back
            await ask(relay, who)
    finally:
        sentry_sdk.get_client().close()
        real_init()  # back to a disabled client for the rest of the run
    assert len(peer.requests) == 2
    for request in peer.requests:
        assert (request.method, str(request.url), request.content) == ("GET", BOOKING_URL, b"")
        assert dict(request.headers) == {
            "host": "api-booking.lumiguides.it.com",
            "authorization": f"Bearer {who.token}",
            "accept": "application/json",
            # Required: the web ACL of the peer's API blocks a request without one (AWSManagedRulesCommonRuleSet,
            # sub-rule NoUserAgent_HEADER) with a 403 before the app sees it. MockTransport has no web ACL.
            "user-agent": "aa-cis-relay",
        }


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
async def test_a_redirect_is_refused(status: int) -> None:
    peer = FakePeer((status, b"", {"Location": "https://elsewhere.example.test/"}))
    assert (await ask(make_relay(peer))).state == "unavailable"
    assert [str(r.url) for r in peer.requests] == [BOOKING_URL]


@pytest.mark.asyncio
async def test_the_environment_adds_no_proxy_and_no_netrc(monkeypatch) -> None:
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.example.test:3128")
    relay = make_relay(FakePeer())
    await ask(relay)
    assert relay._client is not None and relay._client.trust_env is False and relay._client._mounts == {}
    await relay.aclose()
    assert relay._client is None


# ── what each answer becomes ──────────────────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_a_good_answer_is_kept_for_the_fresh_window() -> None:
    peer, clock = FakePeer(counts(queue("stop_sales_to_review", 0), queue("b2b_on_request", 4))), Clock()
    relay = make_relay(peer, clock)
    first = await ask(relay)
    assert (first.state, first.age_s, counted(first)) == ("ok", 0, {"b2b_on_request": 4, "stop_sales_to_review": 0})
    assert [q.key for q in first.queues] == ["b2b_on_request", "stop_sales_to_review"]  # the registry's order
    clock.now += 59
    again = await ask(relay)
    assert (again.state, again.age_s, len(peer.requests)) == ("ok", 59, 1)
    assert again.checked_at == first.checked_at and first.checked_at.tzinfo is not None
    clock.now += 1
    assert (await ask(relay)).age_s == 0 and len(peer.requests) == 2
    clock.now += 11
    await ask(relay, values=replace(ON, fresh_s=10))  # the setting in force decides, also for a kept answer
    assert len(peer.requests) == 3


@pytest.mark.asyncio
@pytest.mark.parametrize("hole", [{"counted": None}, {"available": False}, {"available": False, "counted": None}])
async def test_a_queue_without_a_number_is_partial_never_zero(hole: dict[str, Any]) -> None:
    peer = FakePeer(counts(queue("b2b_on_request", 4), queue("suppliers_to_activate", **{"counted": 9, **hole})))
    relay = make_relay(peer)
    out = await ask(relay)
    assert out.state == "partial" and counted(out) == {"b2b_on_request": 4, "suppliers_to_activate": None}
    assert [q.available for q in out.queues] == [True, False]
    assert await ask(relay) == out and len(peer.requests) == 1


BAD = {
    "timeout": httpx.ReadTimeout("slow"),
    "network": httpx.ConnectError("no route"),
    "odd_error": RuntimeError("boom"),
    "500": (500, {"detail": "x"}, {}),
    "503": (503, {"detail": "unavailable"}, {}),
    "503_list": (503, b"[]", {}),
    "503_html": (503, b"<html></html>", {}),
    "404": (404, {"detail": "Not Found"}, {}),
    "302": (302, b"", {"Location": BOOKING_URL}),
    "204": (204, b"", {}),
    "html": (200, b"<html><body>Sign in</body></html>", {"Content-Type": "text/html"}),
    "empty": (200, b"", {}),
    "nan": (200, json.dumps(counts(queue(counted=float("nan")))).encode(), {}),
    "infinity": (200, json.dumps(counts(queue(counted=float("inf")))).encode(), {}),
    "fraction": counts(queue(counted=1.5)),
    "float": counts(queue(counted=3.0)),
    "text": counts(queue(counted="3")),
    "bool": counts(queue(counted=True)),
    "negative": counts(queue(counted=-1)),
    "too_big": counts(queue(counted=100_001)),
    "late_too_big": counts(queue(late=100_001)),
    "missing_field": counts({"key": "b2b_on_request", "band": "decide", "counted": 1}),
    "odd_available": counts(queue(available="yes")),
    "duplicate": counts(queue(counted=1), queue(counted=2)),
    "too_many": counts(*[queue(f"made_up_{n}") for n in range(65)]),
    "other_app": counts(queue(), app="partner"),
    "other_contract": counts(queue(), contract="workqueue.counts.v2"),
    "odd_access": counts(queue(), access="admin"),
    "odd_time": counts(queue(), checked_at="soon"),
    "list": (200, b"[]", {}),
    "deep": (200, b"[" * 60_000, {}),
    "too_long": counts(queue(), note="x" * 70_000),
    "encoded": (200, b"x", {"Content-Encoding": "br"}),
}


@pytest.mark.asyncio
@pytest.mark.parametrize("bad", list(BAD))
async def test_a_failure_shows_the_last_counts_as_stale_then_unavailable(bad: str) -> None:
    peer, clock = FakePeer(BAD[bad]), Clock()
    relay = make_relay(peer, clock)
    assert await ask(relay) == wp.PeerCounts(app="booking", state="unavailable")  # nothing kept: no number at all
    peer.answer = counts(queue(counted=7))
    good = await ask(relay)
    assert good.state == "ok" and len(peer.requests) == 2  # the failure itself was not kept
    peer.answer = BAD[bad]
    clock.now += 900
    old = await ask(relay)
    assert (old.state, old.age_s, counted(old)) == ("stale", 900, {"b2b_on_request": 7})
    assert old.checked_at == good.checked_at
    clock.now += 1  # the age runs from the last good answer, not from the last try
    assert await ask(relay) == wp.PeerCounts(app="booking", state="unavailable")
    assert len(peer.requests) == 4


@pytest.mark.asyncio
async def test_stale_max_zero_never_shows_an_old_count() -> None:
    peer, clock = FakePeer(), Clock()
    relay, values = make_relay(peer, clock), replace(ON, stale_max_s=0)
    await ask(relay, values=values)
    peer.answer, clock.now = BAD["500"], clock.now + 61
    assert (await ask(relay, values=values)).state == "unavailable"


@pytest.mark.asyncio
@pytest.mark.parametrize("answer", [(401, {}, {}), (403, {}, {}), (503, {"detail": "workqueue_disabled"}, {})])
async def test_a_refusal_or_the_serve_switch_drops_the_kept_counts(answer: Any) -> None:
    peer, clock = FakePeer(), Clock()
    relay = make_relay(peer, clock)
    await ask(relay)
    peer.answer, clock.now = answer, clock.now + 61
    assert await ask(relay) == wp.PeerCounts(app="booking", state="unavailable")
    peer.answer = BAD["500"]
    assert (await ask(relay)).state == "unavailable"  # dropped: a later failure has nothing to show as stale


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("header", "wait"),
    [("5", 5), ("0", 1), ("60", 60), ("99999", 60), ("9" * 5000, 60), ("-1", 60), ("²", 60), (None, 60),
     ("Wed, 30 Dec 2026 00:00:00 GMT", 60)],
)
async def test_rate_limited_waits_for_retry_after(header: str | None, wait: int) -> None:
    peer, clock = FakePeer(), Clock()
    relay = make_relay(peer, clock)
    await ask(relay)
    headers = {} if header is None else {"Retry-After": header.encode()}
    peer.answer, clock.now = (429, {"detail": "rate_limited"}, headers), clock.now + 100
    first = await ask(relay)
    assert (first.state, first.age_s, counted(first)) == ("rate_limited", 100, {"b2b_on_request": 7})
    clock.now += wait - 0.5
    assert (await ask(relay)).state == "rate_limited" and len(peer.requests) == 2  # no call while told to wait
    peer.answer, clock.now = counts(queue(counted=1)), clock.now + 1
    assert counted(await ask(relay)) == {"b2b_on_request": 1} and len(peer.requests) == 3


@pytest.mark.asyncio
async def test_rate_limited_without_a_young_count_has_no_number() -> None:
    peer, clock = FakePeer((429, {}, {"Retry-After": "60"})), Clock()
    relay = make_relay(peer, clock)
    assert await ask(relay) == wp.PeerCounts(app="booking", state="rate_limited") == await ask(relay)
    assert len(peer.requests) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("access", ["none", "link_required", "mfa_required"])
async def test_an_access_state_is_kept_without_counts(access: str) -> None:
    peer, clock = FakePeer(), Clock()
    relay = make_relay(peer, clock)
    await ask(relay)
    peer.answer, clock.now = counts(queue(counted=9), access=access), clock.now + 61
    out = await ask(relay)
    assert (out.state, out.queues) == (access, [])
    assert (await ask(relay)).state == access and len(peer.requests) == 2  # one call per fresh window
    peer.answer, clock.now = BAD["500"], clock.now + 61
    assert await ask(relay) == wp.PeerCounts(app="booking", state="unavailable")  # the old counts are gone


@pytest.mark.asyncio
async def test_unknown_keys_and_fields_are_dropped_and_logged_without_their_text():
    peer = FakePeer(counts(queue(counted=2, title="Secret Tour"), queue("made_up_key", 5), owner_name="Secret Person"))
    with capture_logs() as logs:
        out = await ask(make_relay(peer))
    assert out.state == "ok" and counted(out) == {"b2b_on_request": 2}
    dropped = [e for e in logs if e["event"] == "workqueue_peer_dropped"]
    assert [(e["unknown_queues"], e["unknown_fields"]) for e in dropped] == [(1, 2)]
    assert "Secret" not in str(logs) + out.model_dump_json() and "made_up_key" not in str(logs)


# ── who shares an answer ──────────────────────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_another_person_or_other_factors_never_share_an_answer():
    peer = FakePeer()
    relay = make_relay(peer)
    people = [session("sub-a"), session("sub-a", ("email_otp",)), session("sub-a", ()), session("sub-b"),
              session("sub-a", flags={"e2e_owner": True}), session("sub-b", flags={"e2e_read_only": True})]
    await asyncio.gather(*(ask(relay, who) for who in people))  # together: no shared call either
    assert [r.headers["authorization"] for r in peer.requests] == [f"Bearer {who.token}" for who in people]
    await ask(relay, session("sub-a", ("otp", "pwd"), jti="renewed"))  # a renewed token, the same person and factors
    assert len(peer.requests) == len(people)


def test_the_token_is_in_no_repr():
    who = session()
    caller = wp.caller_or_refusal(who)
    assert isinstance(caller, wp._Caller) and who.token not in repr(who) + repr(caller)


@pytest.mark.asyncio
async def test_loads_that_arrive_together_share_one_call_and_survive_a_closed_browser() -> None:
    gate = asyncio.Event()

    async def held(_: httpx.Request) -> httpx.Response:
        await gate.wait()
        return httpx.Response(200, json=counts(queue()))

    peer = FakePeer(held)
    relay = make_relay(peer)
    loads = [asyncio.create_task(ask(relay)) for _ in range(5)]
    await asyncio.sleep(0.01)
    loads[0].cancel()  # the one that started the call goes away
    gate.set()
    done = await asyncio.gather(*loads, return_exceptions=True)
    assert isinstance(done[0], asyncio.CancelledError) and [p.state for p in done[1:]] == ["ok"] * 4
    assert len(peer.requests) == 1 and relay._flights == {}


@pytest.mark.asyncio
async def test_the_cache_is_bounded(monkeypatch) -> None:
    monkeypatch.setattr(wp, "MAX_ENTRIES", 3)
    peer = FakePeer()
    relay = make_relay(peer)
    for n in range(5):
        await ask(relay, session(f"sub-{n}"))
    assert len(relay._entries) == 3 and {k[2] for k in relay._entries} == {"sub-2", "sub-3", "sub-4"}


# ── limits ────────────────────────────────────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
@pytest.mark.parametrize("limit", [8, 3])
async def test_fifty_people_at_once_stay_within_the_limit(limit: int) -> None:
    out, most = 0, 0

    async def slow(_: httpx.Request) -> httpx.Response:
        nonlocal out, most
        out += 1
        most = max(most, out)
        await asyncio.sleep(0.005)
        out -= 1
        return httpx.Response(200, json=counts(queue()))

    peer = FakePeer(slow)
    relay, values = make_relay(peer), replace(ON, max_parallel=limit)
    people = [session(f"sub-{n}") for n in range(50)]
    got = await asyncio.gather(*(ask(relay, who, values=values) for who in people))
    assert [p.state for p in got] == ["ok"] * 50 and (most, len(peer.requests)) == (limit, 50)


class Drip(httpx.AsyncByteStream):
    """A body that never ends: each byte arrives in time, the whole never does."""

    async def __aiter__(self):
        while True:
            await asyncio.sleep(0.02)
            yield b" "


@pytest.mark.asyncio
async def test_a_slow_body_and_the_wait_for_a_slot_stop_at_the_total_limit() -> None:
    async def drip(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, stream=Drip())

    peer = FakePeer(drip)
    relay, values = make_relay(peer), replace(ON, timeout_ms=500, max_parallel=1)
    loop = asyncio.get_running_loop()
    started = loop.time()
    with capture_logs() as logs:
        got = await asyncio.gather(*(ask(relay, session(f"sub-{n}"), values=values) for n in range(3)))
    assert [p.state for p in got] == ["unavailable"] * 3
    assert 0.4 < loop.time() - started < 1.4  # the waiting ones did not get a limit of their own after the first
    assert [e["reason"] for e in logs] == ["timeout"] * 3


# ── logs ──────────────────────────────────────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_the_log_line_holds_no_token_name_email_count_or_body():
    who = session()
    peer, clock = FakePeer(counts(queue(counted=73_519))), Clock()
    relay = make_relay(peer, clock)
    with capture_logs() as logs:
        await ask(relay, who)
        for answer in (httpx.ConnectError(who.token), (401, {"detail": "body text"}, {}), (200, b"body text", {})):
            peer.answer, clock.now = answer, clock.now + 61
            await ask(relay, who)
        await ask(relay, replace(who, view=object()))
    assert [(e["event"], e["app"], e["state"], e.get("status"), e["reason"], e.get("stale")) for e in logs] == [
        ("workqueue_peer_read", "booking", "ok", 200, "-", False),
        ("workqueue_peer_read", "booking", "stale", None, "ConnectError", True),
        ("workqueue_peer_read", "booking", "unavailable", 401, "refused", False),
        ("workqueue_peer_read", "booking", "unavailable", 200, "bad_body_not_json", False),
        ("workqueue_peer_not_asked", "booking", "view_as", None, "view_as", None),
    ]
    assert logs[0]["queues"] == 1 and logs[0]["staff_id"] == "id-sub-a"
    for secret in (who.token, who.token.split(".")[2], "Bearer", PERSON, EMAIL, "73519", "body text"):
        assert secret not in str(logs)


# ── origins ───────────────────────────────────────────────────────────────────────────────────────────────────

BAD_ORIGINS = [
    "http://api-booking.lumiguides.it.com",
    "https://api-booking.lumiguides.it.com/",
    "https://api-booking.lumiguides.it.com/x",
    "https://api-booking.lumiguides.it.com:8443",
    "https://api-booking.lumiguides.it.com?x=1",
    "https://api-booking.lumiguides.it.com\n",
    "https://user@api-booking.lumiguides.it.com",
    "https://api-booking.lumiguides.it.com@evil.example",
    "https://api-booking.lumiguides.it.com.evil.example",
    "https://evil.example/.lumiguides.it.com",
    "https://evillumiguides.it.com",
    "https://lumiguides.it.com",
    "api-booking.lumiguides.it.com",
]


@pytest.mark.parametrize("name", ["WORKQUEUE_PEER_BOOKING_ORIGIN", "WORKQUEUE_PEER_CRM_ORIGIN"])
@pytest.mark.parametrize("origin", BAD_ORIGINS)
def test_a_bad_origin_stops_start_up(name, origin, monkeypatch):
    monkeypatch.setenv(name, origin)
    with pytest.raises(ValueError, match=name):
        wp.Relay()  # built when the module is imported (wp.RELAY)


@pytest.mark.parametrize("environment, dev", [("dev", True), ("test", True), ("local", True), ("prod", False),
                                              ("", False)])
def test_the_origins_have_defaults_in_dev_only(environment, dev, monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", environment)
    assert wp.peer_origin("booking") == (ORIGIN if dev else "")
    assert wp.peer_origin("partner") == ("https://partner-dev.lumiguides.it.com" if dev else "")
    monkeypatch.setenv("WORKQUEUE_PEER_BOOKING_ORIGIN", "https://booking2.lumiguides.it.com")
    assert wp.peer_origin("booking") == "https://booking2.lumiguides.it.com"


# ── the route, through the real staff sign-in ─────────────────────────────────────────────────────────────────


@pytest.fixture
def signed_in(monkeypatch):
    """(issuer, fake Booking): the real app, its bearer middleware, a directory row for SUB and the relay switched on
    (stated here: the seeded values belong to tests/unit/test_aa1390_relay_settings.py)."""
    async def on():
        return ON

    issuer, _ = install_issuer()
    directory, peer = Directory(), FakePeer()
    directory.add(role="admin", iss=ISS, sub=SUB)
    monkeypatch.setattr(app.state, "pool", directory, raising=False)
    monkeypatch.setattr(wp, "RELAY", make_relay(peer))
    monkeypatch.setattr(rs, "current", on)
    yield issuer, peer
    identity_config.reset_cis_staff_verifier()
    staff_identity.clear_cache()


def load(token: Optional[str], path: str = PATH, **headers: str) -> httpx.Response:
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    return TestClient(app).get(path, headers=headers)


@pytest.mark.parametrize("role", ["admin", "content_lead", "content", "tenant_qa", "support", "finance"])
def test_any_staff_member_gets_the_counts_with_the_token_of_this_request(signed_in, role, monkeypatch):
    issuer, peer = signed_in
    directory = Directory()
    directory.add(role=role, iss=ISS, sub=SUB)
    monkeypatch.setattr(app.state, "pool", directory, raising=False)
    token = issuer.token(**{"cognito:groups": [f"cis-{role}"], "amr": ["pwd", "otp"]})
    r = load(token)
    assert r.status_code == 200, r.text
    assert r.headers["cache-control"] == "no-store"
    first, second = r.json()["peers"]
    assert set(first) == {"app", "state", "checked_at", "age_s", "queues"}
    assert (first["app"], first["state"], first["queues"]) == ("booking", "ok", [queue()])
    assert (second["app"], second["state"], second["queues"]) == ("partner", "none", [])
    assert [x.headers["authorization"] for x in peer.requests] == [f"Bearer {token}"]


def test_a_query_string_never_reaches_the_peer(signed_in):
    issuer, peer = signed_in
    assert load(issuer.token(), PATH + "?origin=https://evil.example&app=x").status_code == 200
    assert [str(r.url) for r in peer.requests] == [BOOKING_URL]


def test_without_a_verified_staff_session_nothing_is_sent(signed_in, monkeypatch):
    from api.routers import admin

    issuer, peer = signed_in
    monkeypatch.setattr(admin, "ADMIN_SECRET", "aa1390-test-secret", raising=False)
    assert load(None).status_code in (401, 403)
    assert load("not.a.token").status_code in (401, 403)
    assert load(issuer.token(client_id="booking-staff")).status_code == 401
    assert peer.requests == []


def test_a_view_and_a_break_glass_session_send_nothing_after_the_persons_own_load(signed_in, monkeypatch):
    issuer, peer = signed_in
    own = issuer.token(amr=["pwd", "otp"])
    assert load(own).json()["peers"][0]["state"] == "ok"

    async def resolve(_pool, identity, _header):
        view = staff_view_as.StaffViewAs.__new__(staff_view_as.StaffViewAs)
        for name, value in (("session_id", "s-1"), ("viewer_role", "admin")):
            object.__setattr__(view, name, value)
        return replace(identity, view_as=view), view

    nothing = {"app": "booking", "checked_at": None, "age_s": None, "queues": []}
    breakglass = load(issuer.token(client_id=BREAKGLASS, amr=["pwd", "otp"]))
    assert breakglass.json()["peers"][0] == {**nothing, "state": "unavailable"}
    monkeypatch.setattr(staff_view_as, "resolve", resolve)
    assert load(own, **{staff_view_as.HEADER: "a-view"}).json()["peers"][0] == {**nothing, "state": "view_as"}
    assert len(peer.requests) == 1


def test_the_switch_off_sends_nothing(signed_in, monkeypatch):
    issuer, peer = signed_in

    async def off():
        return OFF

    monkeypatch.setattr(rs, "current", off)
    assert load(issuer.token()).json()["peers"][0]["state"] == "disabled" and peer.requests == []
