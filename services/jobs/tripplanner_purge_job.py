"""AA-987 — job kind `tripplanner_purge`: a tour's served state changed, tell TripPlanner to drop its caches.

Why. A retired tour left every CIS read at once (AA-986), but the public TripPlanner site kept it for up to 30 min:
the browse list and the Next.js pages are cached for up to 30 min (ISR in the TripPlanner web task, then its CDN).
TripPlanner has no scheduler that could pull the outbox every minute, so CIS pushes a signed notice and TripPlanner
purges on demand (`POST /api/revalidate/catalog` in AA-TripPlanner-Web, served on the public host by the ECS service
behind CloudFront since AA-1038; the Vercel project was retired).

Outbox-driven, not fire-and-forget:
  - one job per lifecycle event, idempotency key ``tripplanner_purge:<event idempotency_key>``: shared.job is the
    delivery inbox (contracts README rule 3 / 4: anti-join on the event key, never the BIGSERIAL id alone);
  - enqueued right after the lifecycle action commits (services/tour_lifecycle/effects.run_after_commit, and the
    publish of services/export/handler.process_export), best-effort;
  - a sweep (api ops sampler, every OPS_METRICS_INTERVAL_S) enqueues every event of the last SWEEP_WINDOW_S that has
    no job yet, so an enqueue lost after a commit is delivered a few minutes later, not never;
  - the handler re-reads the event from gold_aa_internal.tour_lifecycle_event (the base table of the contract view
    catalog.v_tour_lifecycle_outbox; cis_app has no grant on the view) and sends it;
  - a purge is idempotent on the TripPlanner side (dropping a cache twice drops it once), so a replay or a retry is
    safe; the worker retries a 5xx / network error with backoff (MAX_ATTEMPTS), a 4xx fails at once (NonRetryable:
    a bad signature or payload is not fixed by waiting). When every attempt fails, TripPlanner's own time-based
    refresh (30 min) is the bound, as before AA-987.

Authenticated with an HMAC-SHA256 shared secret: header ``X-AA-Signature: t=<unix seconds>,v1=<hex>`` over
``f"{t}.{body}"``. TripPlanner refuses a signature older than 5 minutes. The secret lives in Secrets Manager under
``aa-cis/<ENVIRONMENT>/tripplanner-revalidate-hmac`` (the CIS task role may not read ``tripplanner/*``); the same
value is ``catalog_revalidate_secret`` of the TripPlanner web secret (its env ``CATALOG_REVALIDATE_SECRET``). Not
configured (secret missing, URL empty) = the job succeeds with ``{"delivered": false, "skipped": "not_configured"}``
and one warning line, so an environment without the secret never piles up failed jobs.

Payload: ``{"event_key": "<tour_lifecycle_event.idempotency_key>", "trigger": "after_commit" | "publish" | "sweep"}``.

AA-1372 (contract minor 1.1): an agency's served tour text also changes without a lifecycle event, when the agency
approves, rejects or edits a version in the Content studio (PATCH /v1/tours/versions/{id}) or an administrator changes
``cis.content.t2_requires_agency_approval`` (Platform › Settings, per agency or platform-wide). TripPlanner served such
a page from its cache for 78+ minutes (S304). Those paths enqueue a job with payload
``{"tenant_text": {"tenant_id": "<uuid>" | null, "reason": <TENANT_TEXT_REASONS>}, "trigger": ...}`` (null = the
platform value: every agency), and the job sends ``{"contract": ..., "tenant_text": [{tenant_id, reason}]}``;
TripPlanner drops that agency's cache tag. No outbox row and no sweep: the enqueue is best-effort after the commit, and
when it (or every delivery attempt) is lost, TripPlanner's own bound (it never serves an agency tour answer older than
30 minutes, AA-1372 TripPlanner half) is what the setting guide promises. TripPlanner must accept 1.1 before CIS sends
one (a 1.0 route answers 400, final here).

AA-1428 (S314): the AA catalogue itself also changes without a lifecycle event: a new text of a tour that stays live, a
new tour graph (stops, coordinates, routes), photos that moved. The public pages kept the old answer for up to 30
minutes after each, and one visitor more. Those paths call ``enqueue_catalog_text`` with payload
``{"catalog_text": {"reason": <CATALOG_TEXT_REASONS>}}``. One queued job absorbs every later enqueue (shared/jobs/
coalesce.py: it starts 3 minutes after the last one, at most 20 minutes after the first), so a wave of 200 tours sends a
handful of notices, not 200. On the wire it is the 1.1 ``tenant_text`` notice with ``tenant_id`` null, which drops the
whole catalogue tag; it carries the reason ``approval_setting`` because TripPlanner answers 400 to a reason it does not
know (final here). The job's own payload and result name the real cause. The TripPlanner browse Lambda keeps the places
of a country for up to 30 minutes of its own, so a moved place can still show that long after a purge.

Observable: the job row (Jobs page: status, attempts, result with HTTP status and latency), the AA/Jobs/CIS
CloudWatch metrics every kind gets, and one log line per attempt (``tripplanner_purge_delivered`` /
``tripplanner_purge_failed`` / ``tripplanner_purge_not_configured``). No secret, no payload body in logs.
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import os
import threading
import time
import uuid
from typing import Any, Iterable, Optional

import structlog

from shared.jobs import queue
from shared.jobs.coalesce import enqueue_coalesced
from shared.jobs.registry import JobContext, NonRetryable, job_kind

logger = structlog.get_logger()

KIND = "tripplanner_purge"
KEY_PREFIX = f"{KIND}:"
# 30 s, 60 s, 120 s backoff between attempts (shared.jobs.queue.backoff_seconds): ~3.5 min of retries. Short on
# purpose: a queued retry counts in the CIS deploy gate (DM-11.4), and past a few minutes the 30-min TTL is near.
MAX_ATTEMPTS = 4
HTTP_TIMEOUT_S = 10.0

# The public TripPlanner host (ECS behind CloudFront, AA-1038). The Infra sets TRIPPLANNER_REVALIDATE_URL to the same
# URL; this default only matters for a task started without it.
DEFAULT_URL = "https://tripplanner.lumiguides.it.com/api/revalidate/catalog"
SIGNATURE_HEADER = "X-AA-Signature"
CONTRACT = "catalog.tour.lifecycle.v1"

# The sweep looks back this far; an event older than the TripPlanner TTL (30 min) needs no purge any more, the margin
# covers an api that was down for a while. SWEEP_LAG_S leaves the after-commit enqueue its chance first (the key is
# unique either way, so a race only costs one no-op INSERT).
SWEEP_WINDOW_S = 7200
SWEEP_LAG_S = 30

_SECRET_TTL_S = 600  # technical-constant: re-read the secret every 10 min (a rotation needs no deploy)
_SECRET_FAILURE_TTL_S = 60  # technical-constant: back-off after a failed cache read
_SM_CONNECT_TIMEOUT_S = 2
_SM_READ_TIMEOUT_S = 3

# AA-1372: why an agency's served tour text changed (TripPlanner lib/catalogPurge.ts TENANT_TEXT_REASONS).
TENANT_TEXT_REASONS = ("version_approved", "version_rejected", "version_edited", "approval_setting")
TENANT_TEXT_KEY_PREFIX = f"{KEY_PREFIX}tenant_text:"
# AA-1428: why the AA catalogue changed without a lifecycle event (job payload; never sent)
CATALOG_TEXT_REASONS = ("master_published", "graph_built", "photos_changed", "places_refreshed", "manual")
# places_refreshed (AA-1461): the stored places of country browse changed (services/jobs/tour_place_read_job.py)
CATALOG_TEXT_WIRE = {"tenant_id": None, "reason": "approval_setting"}   # every page: see the module docstring

# 4xx answers a retry cannot fix (TripPlanner refused the signature, the payload or the route). 408 / 425 / 429 and
# every 5xx (503 = TripPlanner's secret not set yet) are retried.
_RETRYABLE_4XX = {408, 425, 429}

EVENT_SQL = """
    SELECT e.id AS event_id, e.source_system, e.source_id, e.tour_id::text AS tour_id, e.event, e.reason,
           e.replaced_by_tour_id::text AS replaced_by_tour_id, e.occurred_at, e.idempotency_key
      FROM gold_aa_internal.tour_lifecycle_event e
     WHERE e.idempotency_key = $1
"""

SWEEP_SQL = f"""
    WITH created AS (
    INSERT INTO shared.job (kind, payload, idempotency_key, max_attempts, created_by)
    SELECT '{KIND}', jsonb_build_object('event_key', e.idempotency_key, 'trigger', 'sweep'),
           '{KEY_PREFIX}' || e.idempotency_key, {MAX_ATTEMPTS}, 'system:{KIND}_sweep'
      FROM gold_aa_internal.tour_lifecycle_event e
     WHERE e.occurred_at > now() - make_interval(secs => $1)
       AND e.occurred_at < now() - make_interval(secs => $2)
       AND NOT EXISTS (SELECT 1 FROM shared.job j WHERE j.idempotency_key = '{KEY_PREFIX}' || e.idempotency_key)
    ON CONFLICT (idempotency_key) WHERE idempotency_key IS NOT NULL DO NOTHING
    RETURNING 1
    )
    SELECT count(*) FROM created
"""


# ── configuration ──────────────────────────────────────────────────────────────────────────────────────────────────

def target_url() -> str:
    """Where the notice goes. `TRIPPLANNER_REVALIDATE_URL` = "" switches delivery off."""
    value = os.environ.get("TRIPPLANNER_REVALIDATE_URL")
    return DEFAULT_URL if value is None else value.strip()


def secret_name() -> str:
    env = (os.environ.get("ENVIRONMENT") or "dev").strip().lower() or "dev"
    return os.environ.get("TRIPPLANNER_REVALIDATE_SECRET_NAME") or f"aa-cis/{env}/tripplanner-revalidate-hmac"


def _fetch_secret_string(name: str) -> str:
    import boto3
    from botocore.config import Config
    region = os.environ.get("AWS_REGION") or os.environ.get("AWS_DEFAULT_REGION") or "us-west-1"
    client = boto3.client("secretsmanager", region_name=region, config=Config(
        connect_timeout=_SM_CONNECT_TIMEOUT_S, read_timeout=_SM_READ_TIMEOUT_S,
        retries={"max_attempts": 2, "mode": "standard"},
    ))
    return client.get_secret_value(SecretId=name)["SecretString"]


def parse_secret(raw: Optional[str]) -> Optional[str]:
    """The HMAC key from the secret string: the bare value, or JSON ``{"secret": "..."}``. None when empty."""
    value = (raw or "").strip()
    if value.startswith("{"):
        try:
            value = str(json.loads(value).get("secret") or "").strip()
        except (ValueError, AttributeError):
            return None
    return value or None


class _SecretCache:
    """TTL cache of the HMAC key. A failed read is cached for _SECRET_FAILURE_TTL_S (None = not configured)."""

    def __init__(self, fetch=_fetch_secret_string):
        self._fetch = fetch
        self._lock = threading.Lock()
        self._value: Optional[str] = None
        self._until = 0.0

    def get(self) -> Optional[str]:
        local = os.environ.get("TRIPPLANNER_REVALIDATE_SECRET")
        if local:
            return local.strip() or None
        with self._lock:
            now = time.monotonic()
            if now < self._until:
                return self._value
            try:
                self._value = parse_secret(self._fetch(secret_name()))
                self._until = now + (_SECRET_TTL_S if self._value else _SECRET_FAILURE_TTL_S)
            except Exception as e:  # ResourceNotFound, AccessDenied, network: not configured for now
                logger.warning("tripplanner_purge_secret_unavailable", secret=secret_name(), error=type(e).__name__)
                self._value = None
                self._until = now + _SECRET_FAILURE_TTL_S
            return self._value

    def reset(self) -> None:
        with self._lock:
            self._value, self._until = None, 0.0


_secret = _SecretCache()


async def hmac_secret() -> Optional[str]:
    return await asyncio.to_thread(_secret.get)


# ── the notice ─────────────────────────────────────────────────────────────────────────────────────────────────────

def event_body(row: Any) -> dict:
    """One outbox row as the notice payload (the catalog.v_tour_lifecycle_outbox columns, CIS 274)."""
    occurred = row["occurred_at"]
    return {
        "event_id": int(row["event_id"]),
        "idempotency_key": row["idempotency_key"],
        "source_system": row["source_system"],
        "source_id": row["source_id"],
        "tour_id": row["tour_id"],
        "event": row["event"],
        "reason": row["reason"],
        "replaced_by_tour_id": row["replaced_by_tour_id"],
        "occurred_at": occurred.isoformat() if hasattr(occurred, "isoformat") else str(occurred),
    }


def encode_body(events: list[dict]) -> bytes:
    return json.dumps({"contract": CONTRACT, "events": events}, separators=(",", ":"), sort_keys=True).encode()


def encode_tenant_text_body(changes: list[dict]) -> bytes:
    """AA-1372: the 1.1 notice of agencies whose served tour text changed (``[{tenant_id, reason}]``)."""
    return json.dumps({"contract": CONTRACT, "tenant_text": changes}, separators=(",", ":"), sort_keys=True).encode()


def tenant_text_change(payload: Any) -> dict:
    """The ``tenant_text`` part of a job payload, checked (NonRetryable when malformed: waiting will not fix it)."""
    change = payload.get("tenant_text") if isinstance(payload, dict) else None
    if not isinstance(change, dict):
        raise NonRetryable("payload needs tenant_text")
    tenant_id, reason = change.get("tenant_id"), change.get("reason")
    if tenant_id is not None:
        try:
            tenant_id = str(uuid.UUID(str(tenant_id)))
        except ValueError:
            raise NonRetryable("tenant_text.tenant_id is not a uuid") from None
    if reason not in TENANT_TEXT_REASONS:
        raise NonRetryable(f"tenant_text.reason must be one of {', '.join(TENANT_TEXT_REASONS)}")
    return {"tenant_id": tenant_id, "reason": reason}


def sign(secret: str, body: bytes, timestamp: int) -> str:
    """The X-AA-Signature value: ``t=<timestamp>,v1=<hex hmac_sha256(secret, f"{t}.{body}")>``."""
    mac = hmac.new(secret.encode(), f"{timestamp}.".encode() + body, hashlib.sha256).hexdigest()
    return f"t={timestamp},v1={mac}"


async def _post(url: str, body: bytes, headers: dict) -> tuple[int, str]:
    import httpx
    async with httpx.AsyncClient(timeout=HTTP_TIMEOUT_S, follow_redirects=False) as client:
        resp = await client.post(url, content=body, headers=headers)
        return resp.status_code, resp.text[:500]


async def deliver(row: Any, *, secret: str, url: str, post=None, now: Optional[float] = None) -> dict:
    """POST one event. Returns the result dict on 2xx; raises NonRetryable on a final 4xx, RuntimeError otherwise.
    `post` defaults to the module's _post, looked up per call (tests patch it)."""
    return await _send(encode_body([event_body(row)]), row["idempotency_key"], secret=secret, url=url, post=post,
                       now=now)


async def deliver_tenant_text(change: dict, *, key: str, secret: str, url: str, post=None,
                              now: Optional[float] = None) -> dict:
    """AA-1372: POST one agency text change (``{tenant_id, reason}``), same answers as :func:`deliver`."""
    return await _send(encode_tenant_text_body([change]), key, secret=secret, url=url, post=post, now=now)


async def _send(body: bytes, event_key: str, *, secret: str, url: str, post=None, now: Optional[float] = None) -> dict:
    post = post or _post
    ts = int(now if now is not None else time.time())
    headers = {"content-type": "application/json", SIGNATURE_HEADER: sign(secret, body, ts),
               "x-aa-event-key": event_key}
    started = time.monotonic()
    try:
        status, text = await post(url, body, headers)
    except Exception as e:  # network, DNS, timeout: retried by the runner
        raise RuntimeError(f"tripplanner purge request failed: {type(e).__name__}") from e
    ms = int((time.monotonic() - started) * 1000)
    if 200 <= status < 300:
        try:
            answer = json.loads(text) if text else {}
        except ValueError:
            answer = {}
        return {"delivered": True, "status": status, "ms": ms,
                "purged": answer.get("purged") if isinstance(answer, dict) else None}
    message = f"tripplanner answered {status}: {text[:200]}"
    if 400 <= status < 500 and status not in _RETRYABLE_4XX:
        raise NonRetryable(message)
    raise RuntimeError(message)


@job_kind(KIND, concurrency=1, max_attempts=MAX_ATTEMPTS, expected_seconds=60)
async def run(ctx: JobContext) -> dict:
    if isinstance(ctx.payload, dict) and "tenant_text" in ctx.payload:
        change = tenant_text_change(ctx.payload)
        return await _run_text_notice(ctx, change, {"tenant_text": change["reason"], "tenant_id": change["tenant_id"]})
    if isinstance(ctx.payload, dict) and "catalog_text" in ctx.payload:      # AA-1428
        cause = ctx.payload["catalog_text"]
        return await _run_text_notice(ctx, CATALOG_TEXT_WIRE, {
            "catalog_text": cause.get("reason") if isinstance(cause, dict) else None,
            "coalesced": ctx.payload.get("coalesced", 0)})
    key = (ctx.payload or {}).get("event_key")
    if not key or not isinstance(key, str):
        raise NonRetryable("payload needs event_key")
    row = await ctx.pool.fetchrow(EVENT_SQL, key)
    if row is None:
        raise NonRetryable(f"no tour lifecycle event with key {key[:120]}")
    base = {"event_id": int(row["event_id"]), "lifecycle_event": row["event"], "source_id": row["source_id"],
            "trigger": (ctx.payload or {}).get("trigger")}

    url = target_url()
    secret = await hmac_secret() if url else None
    if not url or not secret:
        logger.warning("tripplanner_purge_not_configured", job_id=ctx.job_id, url_set=bool(url),
                       secret=secret_name(), **base)
        return {**base, "delivered": False, "skipped": "not_configured"}

    try:
        result = await deliver(row, secret=secret, url=url)
    except Exception as e:
        logger.warning("tripplanner_purge_failed", job_id=ctx.job_id, attempt=ctx.job.attempt,
                       error=str(e)[:300], **base)
        raise
    logger.info("tripplanner_purge_delivered", job_id=ctx.job_id, attempt=ctx.job.attempt,
                status=result["status"], ms=result["ms"], **base)
    return {**base, **result}


async def _run_text_notice(ctx: JobContext, change: dict, base: dict) -> dict:
    """AA-1372 / AA-1428: one text change, of an agency or of the catalogue (no outbox row to read: ``change`` is the
    whole notice). ``base`` names the cause in the result and the log."""
    base = {**base, "trigger": (ctx.payload or {}).get("trigger")}
    url = target_url()
    secret = await hmac_secret() if url else None
    if not url or not secret:
        logger.warning("tripplanner_purge_not_configured", job_id=ctx.job_id, url_set=bool(url),
                       secret=secret_name(), **base)
        return {**base, "delivered": False, "skipped": "not_configured"}
    try:
        result = await deliver_tenant_text(change, key=f"{TENANT_TEXT_KEY_PREFIX}{ctx.job_id}", secret=secret,
                                           url=url)
    except Exception as e:
        logger.warning("tripplanner_purge_failed", job_id=ctx.job_id, attempt=ctx.job.attempt,
                       error=str(e)[:300], **base)
        raise
    logger.info("tripplanner_purge_delivered", job_id=ctx.job_id, attempt=ctx.job.attempt,
                status=result["status"], ms=result["ms"], **base)
    return {**base, **result}


# ── enqueue + sweep ────────────────────────────────────────────────────────────────────────────────────────────────

async def enqueue_for_events(db, events: Iterable[dict], *, trigger: str = "after_commit",
                             created_by: str = "system:tour_lifecycle") -> int:
    """One job per lifecycle event (``events`` = Outcome.events, each with its ``idempotency_key``). Best-effort:
    never raises (the state change is committed already; the sweep catches what is lost here). Returns the number of
    jobs created. ``db`` is a pool or a connection outside a transaction."""
    created = 0
    for e in events or []:
        key = e.get("idempotency_key") if isinstance(e, dict) else None
        if not key:
            continue
        try:
            _, new = await queue.enqueue(db, KIND, {"event_key": key, "trigger": trigger},
                                         idempotency_key=KEY_PREFIX + key, max_attempts=MAX_ATTEMPTS,
                                         created_by=created_by)
            created += int(new)
        except Exception as exc:
            logger.warning("tripplanner_purge_enqueue_failed", lifecycle_event=e.get("event"),
                           error=type(exc).__name__)
    return created


async def enqueue_tenant_text(db, tenant_id: Optional[str], *, reason: str, ref: str, trigger: str,
                              created_by: str) -> bool:
    """AA-1372: one purge job for an agency whose served tour text changed (``tenant_id`` None = the platform value,
    every agency). ``ref`` makes the key unique per change (a setting value id; a version id plus a fresh token, since
    the same version may be approved, rejected and approved again). Best-effort like :func:`enqueue_for_events`:
    never raises (the change is committed already); TripPlanner's 30-minute bound covers a lost job. Returns whether a
    job was created."""
    if reason not in TENANT_TEXT_REASONS:
        logger.warning("tripplanner_purge_enqueue_failed", tenant_text=reason, error="unknown_reason")
        return False
    tenant = str(tenant_id) if tenant_id else None
    payload = {"tenant_text": {"tenant_id": tenant, "reason": reason}, "trigger": trigger}
    try:
        _, new = await queue.enqueue(db, KIND, payload, idempotency_key=f"{TENANT_TEXT_KEY_PREFIX}{reason}:{ref}",
                                     max_attempts=MAX_ATTEMPTS, created_by=created_by)
        return bool(new)
    except Exception as exc:
        logger.warning("tripplanner_purge_enqueue_failed", tenant_text=reason, error=type(exc).__name__)
        return False


async def enqueue_catalog_text(db, *, reason: str, trigger: str = "after_commit",
                               created_by: str = "system:tour_sync") -> Optional[str]:
    """AA-1428: the one shared purge after the catalogue changed (see the module docstring). Best-effort like
    :func:`enqueue_for_events`: never raises. Returns the job id (new or the queued one it folded into)."""
    if reason not in CATALOG_TEXT_REASONS:
        logger.warning("tripplanner_purge_enqueue_failed", catalog_text=reason, error="unknown_reason")
        return None
    try:
        job_id, _ = await enqueue_coalesced(db, KIND, {"catalog_text": {"reason": reason}, "trigger": trigger},
                                            match={"catalog_text": {}}, created_by=created_by,
                                            max_attempts=MAX_ATTEMPTS)
        return job_id
    except Exception as exc:
        logger.warning("tripplanner_purge_enqueue_failed", catalog_text=reason, error=type(exc).__name__)
        return None


async def sweep(db, *, window_s: int = SWEEP_WINDOW_S, lag_s: int = SWEEP_LAG_S) -> int:
    """Enqueue a job for every recent lifecycle event that has none (lost after-commit enqueue, a path that does not
    enqueue). One INSERT ... SELECT, idempotent. Returns the number of jobs created."""
    return int(await db.fetchval(SWEEP_SQL, float(window_s), float(lag_s)) or 0)
