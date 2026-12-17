"""AA-660 — the gateway's decision path: `decide(stage, subject_key, state, question_keys)`.

Jev (TypeSafe "System One") answers typed questions about a piece of state — Noul (probability a
statement is true), Choice (pick one label) or Score (a level on an ordered rubric) — and never
writes text. Design: docs/architecture/at-series-v2-design.md §3.

- The questions live in `shared.decision_question` (wording, mode, floors), so a stage names only
  question keys and admin can move a question between off / shadow / enforce.
- Each answer lands in a **zone**: `accept` / `reject` (confident — only these can change what a
  stage does, and only in `enforce` mode), `grey` (the stage keeps its existing rule), `error`
  (Jev unreachable or misconfigured: fail-open, the stage keeps its existing rule) or `skipped`
  (mode off, tenant content that may not leave AA yet, or a personal-data stage).
- **Tenant guard (design C2):** tenant content goes to TypeSafe only for tenants in
  `shared.jev_tenant_allowlist` until the DPA/ZDR is confirmed. Platform content always may.
- **Data class guard (AA-1039, root ADR 0019 d12):** TypeSafe is a vendor outside our AWS accounts, so a stage whose
  `shared.llm_role_config.pii_class` is `pii` never sends its state there: every question is `skipped`
  (`PII_STAGE_SKIP_ERROR`) and the stage keeps its own rule. The pii stages are read with the questions (same TTL);
  until a first read succeeds in the process every stage counts as pii, a later failed refresh keeps the last set.
- Every verdict is written to `shared.decision_log` (all probabilities kept) and each call to
  `shared.llm_call_log` (provider `typesafe`, role `decide` since AA-1025 D3; `validate` before), under the
  current job if any.

`decide()` never raises: a caller can always read `decision.accepted(k)` / `rejected(k)`, which are
True only for an enforced, confident verdict.
"""
from __future__ import annotations

import asyncio
import json
import os
import threading
import time
from collections import Counter, OrderedDict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional

import asyncpg
import httpx
import structlog

from shared.secrets import get_database_url, get_typesafe_api_key

from .call_log import current_job_id, gateway_failure_row, record_call_with_pool, resolve_tenant
from .errors import classify
from .catalog import get_model_sync

logger = structlog.get_logger()

JEV_MODEL = "jev-latest"
# AA-1025 D3 (root ADR 0009 decision 8, DM-10.4): a Jev call's llm_call_log row has role 'decide' (the CHECK of CIS 319
# allows it); rows before D3 say 'validate'. Readers that mean "Jev" filter on provider 'typesafe', never on the role.
JEV_ROLE = "decide"
JEV_URL = os.environ.get("TYPESAFE_BASE_URL", "https://api.typesafe.ai").rstrip("/") + "/v1/systemone"
_FALLBACK_PRICE_IN_PER_MTOK = 0.042          # used only if the catalog row cannot be read
_TIMEOUT_S = 3.0
_MAX_ATTEMPTS = 3
_RETRY_STATUS = {429, 500, 502, 503, 504, 529}
_CONFIG_TTL_S = 20.0  # technical-constant: in-process cache refresh of a read
# AA-1017 (registry v2, migration 322): Jev's connection row (shared.llm_provider_connection 'typesafe', seeded with the
# values above) gives the base URL, the timeout and the retries; JEV_URL / _TIMEOUT_S / _MAX_ATTEMPTS answer when there
# is no row or a field is NULL (row -> env TYPESAFE_BASE_URL -> constant). Read with the question config (same TTL).
JEV_CONNECTION_KEY = "typesafe"
_PROVIDER_SQL = ("SELECT base_url, timeout_s, max_retries, enabled FROM shared.llm_provider_connection "
                 "WHERE connection_key = $1")
# AA-642 (S263 L2, B1): the row's ``enabled`` is the Jev switch (admin AI providers › Providers). Off = no TypeSafe call
# from decide() or the daily canary; each ask writes its 0 USD refused llm_call_log row (account 'typesafe') and the
# stage keeps its own rule (fail-open, like an outage). No row / unreadable = on (the 322 seed).
JEV_SWITCHED_OFF = (f"connection {JEV_CONNECTION_KEY!r} is switched off (AI providers, Providers): nothing was sent "
                    "to the provider")
# AA-642 (S263 L2, B1): the lasting outcome of a Jev call in the row's access_state (cis_app has column UPDATE since
# 322). Written with its own SQL (decide.py stays off the connection registry, test_aa1002_no_behaviour_change) through
# the decide pool, once per change per process; a failed write waits _ACCESS_RETRY_S. Never raises.
_SET_ACCESS_SQL = ("UPDATE shared.llm_provider_connection SET access_state = $2 "
                   "WHERE connection_key = $1 AND access_state IS DISTINCT FROM $2")
_ACCESS_OF_CLASS = {"access_denied": "access_denied", "quota_exhausted": "quota_exhausted",
                    "credential": "unconfigured"}
_ACCESS_RETRY_S = 60.0
_access_written: Optional[str] = None
_access_retry_at = float("-inf")
PLATFORM_TENANT_ID = "00000000-0000-0000-0000-000000000001"

# AA-720 — Jev credit monitoring. TypeSafe has no balance API; a 402 with error_type
# "billing_error" is the only signal that credit ran out. decide() fails open (stages keep their
# existing rule), so a silent credit outage would otherwise cost ~_TIMEOUT_S per failed call across
# tens of thousands of verdicts (the China rerun, S209). The breaker stops calling TypeSafe for a
# cooldown window after a 402; the alert surfaces it to an admin.
JEV_CREDIT_EXHAUSTED_EVENT = "platform.jev_credit.exhausted"
_JEV_COOLDOWN_MIN = float(os.environ.get("JEV_CREDIT_COOLDOWN_MIN", "15"))
# Breaker state is process-local (same as the _questions / _allowlist caches below): each worker
# trips and recovers on its own clock. A truly global breaker would need DB/Redis; per-process is
# the minimal design that matches the existing caches and is enough to stop the latency bleed.
# AA-1025 B3: the shared circuit (shared/provider_circuit.py, table shared.provider_health) now covers every task and
# every failure class (outage / 5xx / timeouts too); this per-process credit breaker stays as the fast local stop.
_jev_cooldown_until = 0.0        # time.monotonic() deadline; 0.0 = breaker closed (calls allowed)


class JevBillingError(Exception):
    """Raised inside _call_jev when TypeSafe returns 402 with error_type 'billing_error' (credit
    exhausted). Distinct from generic failures so _decide can trip the breaker and alert."""


def jev_breaker_open() -> bool:
    """True while the credit breaker is cooling down (TypeSafe calls are being skipped)."""
    return time.monotonic() < _jev_cooldown_until


def _trip_jev_breaker() -> None:
    global _jev_cooldown_until
    _jev_cooldown_until = time.monotonic() + _JEV_COOLDOWN_MIN * 60.0


def reset_jev_breaker() -> None:
    """Close the breaker now (used by the canary once a probe succeeds, and by tests)."""
    global _jev_cooldown_until
    _jev_cooldown_until = 0.0


def is_billing_error(status_code: int, body: Any) -> bool:
    """A TypeSafe 402 whose body says error_type == 'billing_error' means credit is exhausted.
    Keyed on error_type (not the message text) per the AA-720 live probe (S209)."""
    if status_code != 402:
        return False
    detail = body.get("detail") if isinstance(body, dict) else None
    if isinstance(detail, dict):
        return detail.get("error_type") == "billing_error"
    return True        # any 402 from this endpoint is treated as a credit problem


@dataclass(frozen=True)
class Question:
    key: str
    stage: str
    kind: str                          # noul | choice | score
    instructions: str
    criteria: Any
    mode: str                          # off | shadow | enforce
    accept_floor: Optional[float]
    reject_ceiling: Optional[float]
    threshold_version: int
    question_hash: Optional[str] = None      # md5 of the wording (DB-generated, migration 184)


@dataclass
class Verdict:
    question_key: str
    mode: str
    zone: str                          # accept | grey | reject | error | skipped
    probability: Optional[float] = None
    choice: Optional[str] = None
    probabilities: Optional[dict] = None
    error: Optional[str] = None
    cached: bool = False                     # served from an earlier Verdict of the same wording

    @property
    def enforced(self) -> bool:
        """True only for a confident verdict of an enforce-mode question — the only case a stage acts on."""
        return self.mode == "enforce" and self.zone in ("accept", "reject")


@dataclass
class Decision:
    verdicts: dict[str, Verdict] = field(default_factory=dict)
    model: Optional[str] = None
    latency_ms: Optional[int] = None
    input_tokens: int = 0
    cost_usd: float = 0.0

    def accepted(self, key: str) -> bool:
        v = self.verdicts.get(key)
        return bool(v and v.enforced and v.zone == "accept")

    def rejected(self, key: str) -> bool:
        v = self.verdicts.get(key)
        return bool(v and v.enforced and v.zone == "reject")

    def choice(self, key: str) -> Optional[str]:
        """The picked label of a choice/score question, only when it is enforced and confident."""
        return self.verdicts[key].choice if self.accepted(key) else None


# ── pure helpers (unit-tested) ────────────────────────────────────────────────────────────────

def wire_question(q: Question) -> dict:
    """TypeSafe request shape for one question: {"type", "instructions", "criteria"?}."""
    out: dict[str, Any] = {"type": q.kind, "instructions": q.instructions}
    if q.criteria is not None:
        out["criteria"] = q.criteria
    return out


def zone_for(q: Question, answer: dict) -> Verdict:
    """Map one TypeSafe answer onto a zone using the question's floors.

    noul:          p >= accept_floor -> accept;  p <= reject_ceiling -> reject;  else grey.
    choice/score:  confidence >= accept_floor -> accept (the pick is trusted);   else grey.
    A missing floor never produces that zone, so an uncalibrated question is always grey."""
    kind = answer.get("type")
    if kind != q.kind:
        return Verdict(q.key, q.mode, "error", error=f"answer type {kind!r} != question kind {q.kind!r}")
    if kind == "noul":
        p = float(answer["noul"])
        zone = "grey"
        if q.accept_floor is not None and p >= q.accept_floor:
            zone = "accept"
        elif q.reject_ceiling is not None and p <= q.reject_ceiling:
            zone = "reject"
        return Verdict(q.key, q.mode, zone, probability=p)
    confidence = float(answer.get("confidence", 0.0))
    pick = answer.get("choice") if kind == "choice" else _top_level(answer.get("probabilities") or {})
    zone = "accept" if q.accept_floor is not None and confidence >= q.accept_floor else "grey"
    return Verdict(q.key, q.mode, zone, probability=confidence, choice=pick,
                   probabilities=answer.get("probabilities"))


def _top_level(probabilities: dict) -> Optional[str]:
    return max(probabilities, key=probabilities.get) if probabilities else None


# ── config caches ─────────────────────────────────────────────────────────────────────────────

_questions: dict[str, Question] = {}
_questions_loaded_at = 0.0
# AA-1039: the stages whose llm_role_config.pii_class is 'pii', refreshed with _questions (same timestamp). None =
# never read in this process: every stage counts as pii (fail closed) until a read succeeds; a failed refresh after a
# good read keeps the last set (a class changes only by a migration).
_pii_stages: Optional[frozenset[str]] = None
_allowlist: set[str] = set()
_allowlist_loaded_at = 0.0
_provider: dict = {}
_provider_loaded_at = 0.0


async def _load_provider(conn) -> None:
    """AA-1017: Jev's connection row into ``_provider`` (every _CONFIG_TTL_S). A failed read keeps the last good row
    (none at all = the constants). Call outside a transaction. Never raises."""
    global _provider, _provider_loaded_at
    now = time.monotonic()
    if now - _provider_loaded_at <= _CONFIG_TTL_S:
        return
    _provider_loaded_at = now
    try:
        row = await conn.fetchrow(_PROVIDER_SQL, JEV_CONNECTION_KEY)
        _provider = {k: _row_get(row, k) for k in ("base_url", "timeout_s", "max_retries", "enabled")} \
            if row is not None else {}
    except Exception as exc:  # noqa: BLE001 — no table / DB error: the last row (or the constants) stay in force
        logger.info("decide_provider_row_unavailable", error=str(exc)[:200])


def _row_get(row, key: str):
    try:
        return row[key]
    except (KeyError, IndexError):
        return None


def jev_enabled() -> bool:
    """AA-642 (S263 L2, B1): False only when Jev's connection row (last read by ``_load_provider``) says
    enabled = false."""
    return _provider.get("enabled") is not False


async def jev_connection_enabled(db) -> bool:
    """The Jev switch for a caller outside decide() (the daily canary): re-reads the row when the cached one is older
    than _CONFIG_TTL_S. ``db``: an asyncpg pool or connection. Never raises (unreadable = the last value, else on)."""
    try:
        if hasattr(db, "acquire"):
            async with db.acquire() as conn:
                await _load_provider(conn)
        else:
            await _load_provider(db)
    except Exception as exc:  # noqa: BLE001 — a settings read never stops the canary
        logger.info("decide_provider_row_unavailable", error=str(exc)[:200])
    return jev_enabled()


async def _write_jev_access(db, state: str) -> None:
    if hasattr(db, "acquire"):
        async with db.acquire() as conn:
            await conn.execute(_SET_ACCESS_SQL, JEV_CONNECTION_KEY, state)
    else:
        await db.execute(_SET_ACCESS_SQL, JEV_CONNECTION_KEY, state)


# Tests replace it (conftest: no database in unit tests).
jev_access_writer = _write_jev_access


async def note_jev_access(db, state: Optional[str]) -> None:
    """Write ``state`` as Jev's access_state when it changed in this process. ``db``: pool or connection. Never
    raises."""
    global _access_written, _access_retry_at
    now = time.monotonic()
    if state is None or state == _access_written or now < _access_retry_at:
        return
    _access_written = state
    try:
        await jev_access_writer(db, state)
    except Exception as exc:  # noqa: BLE001 — before 322 or DB busy: try again after the back-off
        _access_written = None
        _access_retry_at = now + _ACCESS_RETRY_S
        logger.warning("jev_access_state_write_failed", error=str(exc)[:200])


def reset_jev_access() -> None:
    """Tests: forget the access state written by this process."""
    global _access_written, _access_retry_at
    _access_written, _access_retry_at = None, float("-inf")


def jev_endpoint() -> tuple[str, float, int]:
    """(URL, timeout in seconds, attempts) of a Jev call: the connection row's base_url / timeout_s / max_retries + 1,
    else JEV_URL / _TIMEOUT_S / _MAX_ATTEMPTS. A base URL is used only when it is https (the table's CHECK holds it to
    api.typesafe.ai since migration 322)."""
    base = _provider.get("base_url")
    url = (base.rstrip("/") + "/v1/systemone") if isinstance(base, str) and base.startswith("https://") else JEV_URL
    timeout = _provider.get("timeout_s")
    retries = _provider.get("max_retries")
    return (url, float(timeout) if isinstance(timeout, int) and timeout > 0 else _TIMEOUT_S,
            retries + 1 if isinstance(retries, int) and retries >= 0 else _MAX_ATTEMPTS)


_PII_STAGES_SQL = "SELECT stage FROM shared.llm_role_config WHERE pii_class = 'pii'"
PII_STAGE_SKIP_ERROR = "pii stage: no vendor decision"


async def _load_pii_stages(conn) -> frozenset[str]:
    """AA-1039: the stages of class ``pii`` (shared.llm_role_config.pii_class, CIS 373). Before 373 the column is
    missing and every stage is ``content`` (an empty set). Any other failure raises (``_load_config`` keeps the last
    good set, or none: every stage is then pii and no state goes to TypeSafe)."""
    try:
        rows = await conn.fetch(_PII_STAGES_SQL)
    except (asyncpg.exceptions.UndefinedColumnError, asyncpg.exceptions.UndefinedTableError):
        return frozenset()
    return frozenset(r["stage"] for r in rows)


def stage_is_pii(stage: Optional[str]) -> bool:
    """True when ``stage`` is a personal-data stage (its llm_role_config row says ``pii``): decide() never sends its
    state to TypeSafe. A stage with no llm_role_config row is ``content``, like the gateway reads it. Before the first
    successful read of the classes in this process (``_pii_stages`` None: the read failed) every stage is pii."""
    if _pii_stages is None:
        return True
    return bool(stage) and stage in _pii_stages


async def _load_config(conn) -> None:
    global _questions, _questions_loaded_at, _allowlist, _allowlist_loaded_at, _pii_stages
    now = time.monotonic()
    if now - _questions_loaded_at > _CONFIG_TTL_S:
        rows = await conn.fetch(
            "SELECT question_key, stage, kind, instructions, criteria, mode, accept_floor, "
            "reject_ceiling, threshold_version, question_hash FROM shared.decision_question"
        )
        _questions = {
            r["question_key"]: Question(
                key=r["question_key"], stage=r["stage"], kind=r["kind"], instructions=r["instructions"],
                criteria=json.loads(r["criteria"]) if isinstance(r["criteria"], str) else r["criteria"],
                mode=r["mode"],
                accept_floor=float(r["accept_floor"]) if r["accept_floor"] is not None else None,
                reject_ceiling=float(r["reject_ceiling"]) if r["reject_ceiling"] is not None else None,
                threshold_version=r["threshold_version"],
                question_hash=r["question_hash"],
            )
            for r in rows
        }
        try:
            _pii_stages = await _load_pii_stages(conn)
        except Exception as exc:  # noqa: BLE001 — the class read never fails a decision: it fails closed
            logger.warning("decide_pii_class_unread", error=f"{type(exc).__name__}: {exc}"[:200],
                           kept_last_read=_pii_stages is not None,
                           hint=("last read kept" if _pii_stages is not None else
                                 "stage class unknown (role_config read failed): every stage skipped, "
                                 "no TypeSafe call"))
            if _pii_stages is None:
                return                            # questions kept, not timestamped: the next call reads again
        _questions_loaded_at = now
    if now - _allowlist_loaded_at > _CONFIG_TTL_S:
        rows = await conn.fetch("SELECT tenant_id::text AS t FROM shared.jev_tenant_allowlist")
        _allowlist = {r["t"] for r in rows}
        _allowlist_loaded_at = now


def _is_tenant_stage(stage: Optional[str]) -> bool:
    """T-series stages (`t2_…`, `t3_…`, `t10_…`) judge tenant content by definition."""
    return bool(stage) and len(stage) > 1 and stage[0] == "t" and stage[1].isdigit()


def tenant_allowed(tenant_id: Optional[str], stage: Optional[str] = None) -> bool:
    """May `tenant_id`'s content be sent to TypeSafe (DPA guard, at-series-v2 C2)?

    No tenant means platform content — EXCEPT on a T-series stage, where a missing tenant is a
    caller bug (the content is still a tenant's). That case fails closed (AA-741 pre-audit):
    before, `tenant_allowed(None)` was True and a call site that forgot `tenant_id=` sent a
    non-allow-listed tenant's text to Jev. `"None"`/`""` (a `str(None)` at a call site) count as
    missing."""
    t = None if tenant_id is None or str(tenant_id) in ("", "None") else str(tenant_id)
    if t is None:
        return not _is_tenant_stage(stage)
    return t == PLATFORM_TENANT_ID or t in _allowlist


# ── the call ──────────────────────────────────────────────────────────────────────────────────

# S275 (AI gateway hardening): ONE keep-alive httpx.AsyncClient per event loop for every Jev call, instead of a new
# client (TCP + TLS handshake) per call. On 09/11 one recompute sent > 240 asks a minute, each on a fresh connection;
# 20 failed with ConnectTimeout and opened the shared circuit. A client belongs to the loop that made it (its pooled
# connections are that loop's transports), so the api / worker loops keep one each and a job body that runs in its own
# ``asyncio.run`` (recompute, a3 atomize, decide_sync) gets its own. Closing: a small async generator started in the
# loop holds the client; ``asyncio.run`` finalizes every async generator of its loop (``shutdown_asyncgens``) before it
# closes the loop, which runs the generator's ``finally`` and closes the client there. A loop closed another way is
# dropped from the registry on the next new client (its client is left to the garbage collector).
_jev_clients: dict[int, tuple[Any, httpx.AsyncClient, Any]] = {}     # id(loop) -> (loop, client, holder generator)
_jev_clients_lock = threading.Lock()


def _new_jev_client() -> httpx.AsyncClient:
    """The shared client (tests replace it with one on an httpx.MockTransport). The timeout is passed per request
    (the connection row can change it), so the client's own default is only a fallback."""
    return httpx.AsyncClient(timeout=_TIMEOUT_S)


async def _hold_jev_client(key: int, client: httpx.AsyncClient):
    """Keeps ``client`` until its loop finalizes this generator (``asyncio.run`` shutdown), then closes it."""
    try:
        yield client                                 # never resumed: only aclose() ends it
    finally:
        with _jev_clients_lock:
            entry = _jev_clients.get(key)
            if entry is not None and entry[1] is client:
                _jev_clients.pop(key, None)
        try:
            await client.aclose()
        except Exception as exc:  # noqa: BLE001 — closing never fails a loop's shutdown
            logger.info("jev_client_close_failed", error=str(exc)[:200])


async def _jev_client() -> httpx.AsyncClient:
    """This event loop's Jev client, made on first use."""
    loop = asyncio.get_running_loop()
    key = id(loop)
    with _jev_clients_lock:
        entry = _jev_clients.get(key)
        if entry is not None and entry[0] is loop and not entry[1].is_closed:
            return entry[1]
        for k in [k for k, (lp, _c, _h) in _jev_clients.items() if lp.is_closed()]:
            _jev_clients.pop(k, None)                # a loop closed without asyncio.run's shutdown
    client = _new_jev_client()
    holder = _hold_jev_client(key, client)
    await holder.__anext__()                         # first iteration: the loop now tracks the generator
    with _jev_clients_lock:
        _jev_clients[key] = (loop, client, holder)
    return client


async def close_jev_client() -> None:
    """Close this event loop's Jev client now (a later call makes a new one). Never raises."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    with _jev_clients_lock:
        entry = _jev_clients.pop(id(loop), None)
    if entry is None or entry[0] is not loop:
        return
    try:
        await entry[2].aclose()                      # its finally closes the client
    except Exception as exc:  # noqa: BLE001
        logger.info("jev_client_close_failed", error=str(exc)[:200])


async def _call_jev(state: Any, questions: dict[str, dict]) -> dict:
    body = {"state": state, "model": JEV_MODEL, "questions": questions}
    headers = {"Authorization": f"Bearer {get_typesafe_api_key()}", "Content-Type": "application/json"}
    last: Exception | None = None
    url, timeout_s, attempts = jev_endpoint()          # AA-1017: from Jev's connection row, else the constants
    client = await _jev_client()                       # S275: this loop's keep-alive client
    for attempt in range(attempts):
        try:
            resp = await client.post(url, json=body, headers=headers, timeout=timeout_s)
            if resp.status_code == 402:          # AA-720 — credit exhausted, do not retry
                try:
                    parsed = resp.json()
                except Exception:
                    parsed = None
                if is_billing_error(402, parsed):
                    raise JevBillingError("TypeSafe 402 billing_error (credit exhausted)")
            if resp.status_code in _RETRY_STATUS and attempt < attempts - 1:
                await asyncio.sleep(0.5 * (attempt + 1))
                continue
            resp.raise_for_status()
            return resp.json()
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            last = exc
            if attempt < attempts - 1:
                await asyncio.sleep(0.5 * (attempt + 1))
    raise last or RuntimeError("TypeSafe call failed")


def _price_in_per_mtok() -> float:
    m = get_model_sync(JEV_MODEL)
    return float(m.price_in_per_mtok) if m is not None and m.price_in_per_mtok is not None \
        else _FALLBACK_PRICE_IN_PER_MTOK


def jev_usage(data: dict) -> tuple[str, int, float]:
    """(model, input tokens, cost USD) of one TypeSafe reply: Jev bills input tokens only, at the catalog price."""
    model = data.get("model", JEV_MODEL) if isinstance(data, dict) else JEV_MODEL
    usage = (data.get("usage") if isinstance(data, dict) else None) or {}
    tokens = int(usage.get("input_tokens") or 0)
    return model, tokens, tokens * _price_in_per_mtok() / 1_000_000


# A Verdict is a fact about (wording, subject): reuse it instead of asking Jev again (Ms. Thư's
# "judge once, store beside the subject"). The Zone is recomputed with today's Floors, so moving a
# Floor never needs a new call. Errors and skips are never reused.
CACHE_MAX_AGE_DAYS = 180
_CACHE_SQL = """
    SELECT DISTINCT ON (l.question_key) l.question_key, l.probability::float AS probability, l.choice,
           l.probabilities
    FROM shared.decision_log l
    JOIN unnest($2::text[], $3::text[]) AS w(question_key, question_hash)
      ON w.question_key = l.question_key AND w.question_hash = l.question_hash
    WHERE l.subject_key = $1
      AND l.tenant_id IS NOT DISTINCT FROM $4::uuid
      AND l.zone IN ('accept', 'grey', 'reject')
      AND NOT l.cached
      AND l.created_at > now() - make_interval(days => $5)
    ORDER BY l.question_key, l.created_at DESC
"""
# AA-742: `NOT l.cached` — the age check runs on the verdict Jev actually gave. Before, every cache
# hit was re-logged with a fresh created_at, so a verdict that kept being re-read never expired.

# AA-742: in-process memo of reusable answers, in front of the DB cache. A3 recomputes ask the same
# (subject, question) for every segment after each atomized tour; the memo answers those without a
# lookup query. Keyed by the wording hash, so a reworded question misses. The Zone is still computed
# with today's Floors (zone_for), exactly like a DB hit. TTL is far below CACHE_MAX_AGE_DAYS.
_MEMO_MAX = 50_000
_MEMO_TTL_S = 6 * 3600
_memo: OrderedDict = OrderedDict()            # key -> (expires_at monotonic, answer row)
_memo_lock = threading.Lock()                 # decide_sync runs loops in worker threads

# AA-742: cache hits are counted, not logged row by row — flushed into
# shared.decision_cache_hits_daily on the next ledger write once enough are pending or time passed.
# A crash loses at most the unflushed counts (observability only, never a verdict).
_HITS_FLUSH_N = 500
_HITS_FLUSH_S = 60.0
_hits: Counter = Counter()                    # (day, stage, question_key, mode, zone) -> n
_hits_flushed_at = time.monotonic()
_HITS_SQL = """
    INSERT INTO shared.decision_cache_hits_daily (day, stage, question_key, mode, zone, hits)
    VALUES ($1, $2, $3, $4, $5, $6)
    ON CONFLICT (day, stage, question_key, mode, zone)
    DO UPDATE SET hits = shared.decision_cache_hits_daily.hits + excluded.hits, updated_at = now()
"""


def _memo_key(subject_key: str, tenant_id, q: Question) -> tuple:
    return (subject_key, str(tenant_id) if tenant_id else None, q.key, q.question_hash or "")


def _memo_get(key: tuple) -> Optional[dict]:
    with _memo_lock:
        hit = _memo.get(key)
        if hit is None:
            return None
        if hit[0] < time.monotonic():
            _memo.pop(key, None)
            return None
        _memo.move_to_end(key)
        return hit[1]


def _memo_put(key: tuple, row: dict) -> None:
    with _memo_lock:
        _memo[key] = (time.monotonic() + _MEMO_TTL_S, row)
        _memo.move_to_end(key)
        while len(_memo) > _MEMO_MAX:
            _memo.popitem(last=False)


def _take_due_hits(force: bool = False) -> list[tuple]:
    """Pop the pending hit counts if a flush is due (or forced); [] otherwise."""
    global _hits_flushed_at
    with _memo_lock:
        if not _hits:
            return []
        if not force and sum(_hits.values()) < _HITS_FLUSH_N \
                and time.monotonic() - _hits_flushed_at < _HITS_FLUSH_S:
            return []
        rows = [(*k, n) for k, n in _hits.items()]
        _hits.clear()
        _hits_flushed_at = time.monotonic()
        return rows


def reset_decision_memo() -> None:
    """Tests: drop the memo and any pending hit counts, and restart the flush clock. The clock starts
    at import, so without the restart a test running more than _HITS_FLUSH_S after collection sees a
    time-based rollup flush on its first cache hit (a CI-only failure in AA-925)."""
    global _hits_flushed_at
    with _memo_lock:
        _memo.clear()
        _hits.clear()
        _hits_flushed_at = time.monotonic()
    reset_jev_budget()


def cached_answer(q: Question, row: dict) -> Optional[dict]:
    """Rebuild a TypeSafe-shaped answer from a stored Verdict, so zone_for() applies today's Floors."""
    if row.get("probability") is None:
        return None
    if q.kind == "noul":
        return {"type": "noul", "noul": row["probability"]}
    probs = row.get("probabilities")
    if isinstance(probs, str):
        probs = json.loads(probs)
    return {"type": q.kind, "choice": row.get("choice"), "confidence": row["probability"],
            "probabilities": probs or {}}


_LOG_SQL = """
    INSERT INTO shared.decision_log
        (stage, question_key, subject_key, tenant_id, job_id, mode, zone, probability, choice,
         probabilities, threshold_version, model, latency_ms, cost_usd, error, question_hash, cached)
    VALUES ($1, $2, $3, $4::uuid, $5::uuid, $6, $7, $8, $9, $10::jsonb, $11, $12, $13, $14, $15, $16, $17)
"""


class _SingleConn:
    """A one-connection stand-in for an asyncpg.Pool (the no-pool path): `acquire()` yields the same
    connection every time. `_decide()` only ever holds one acquisition at a time, so this is safe."""

    def __init__(self, conn):
        self._conn = conn

    def acquire(self):
        return self

    async def __aenter__(self):
        return self._conn

    async def __aexit__(self, *exc):
        return False


_JEV_ALERT_RECENT_SQL = """
    SELECT 1 FROM shared.notifications
     WHERE event_type = $1 AND is_read = FALSE AND created_at >= now() - interval '24 hours'
       AND coalesce(payload->>'test', 'false') <> 'true'
     LIMIT 1
"""
_JEV_ALERT_INSERT_SQL = """
    INSERT INTO shared.notifications
        (tenant_id, actor_type, event_type, entity_type, entity_id, payload, target_roles)
    VALUES ($1::uuid, 'system', $2, 'jev_account', 'typesafe', $3::jsonb, $4::text[])
"""
# AA-845: a test bell (test=True) goes to admins only; a real one to admin + content, as before.
_JEV_ALERT_ROLES = ["admin", "content"]
_JEV_TEST_ALERT_ROLES = ["admin"]
_JEV_ALERT_MESSAGE = (
    "Jev (TypeSafe) returned 402 billing_error — API credits are exhausted. The decision layer is "
    "failing open (stages run on their existing rules without Jev). Top up the TypeSafe account "
    "(thu@adventure.asia); there is no balance API, so this bell is the only signal."
)
# AA-756 — a fixed advisory-lock key so the check-then-insert below runs one-at-a-time across
# parallel decides. On 10/10 04:09 UTC three identical exhausted alerts landed at the same
# millisecond: several decide() coroutines each read "no unread alert in 24h" before any of them
# inserted (a classic check-then-insert race). pg_advisory_xact_lock serialises them within one
# transaction; the lock is released automatically when the transaction ends. The constant is an
# arbitrary but stable 64-bit key, distinct from the job-claim lock in shared/jobs/queue.py.
_JEV_ALERT_LOCK_KEY = 756_020_720


async def maybe_alert_jev_credit(conn, *, source: str, test: bool = False) -> bool:
    """Insert a platform.jev_credit.exhausted notification unless one is already unread within 24h
    (mirrors AA-627's _maybe_alert_low_balance throttle). Returns True if a new alert was inserted.

    AA-756: the check and the insert run inside one transaction holding pg_advisory_xact_lock, so
    concurrent decides can never each see "no recent alert" and all insert — at most one alert is
    written per 24h window even under heavy parallelism.

    AA-845: a newly written bell also queues one operator e-mail (shared.ops_alerts, the AA-828 SES path,
    the same recipients as the spend budget mails; at most one per UTC day). `test=True` (only from
    POST /admin/decisions/jev-credit/check) skips the throttle, marks the bell and the e-mail as a test, and
    a test bell never counts for the real throttle — so verifying the path cannot hide a real alert.

    Best-effort: a notification failure must never fail the calling stage."""
    message = f"[TEST] {_JEV_ALERT_MESSAGE}" if test else _JEV_ALERT_MESSAGE
    try:
        async with conn.transaction():
            await conn.execute("SELECT pg_advisory_xact_lock($1)", _JEV_ALERT_LOCK_KEY)
            if not test and await conn.fetchval(_JEV_ALERT_RECENT_SQL, JEV_CREDIT_EXHAUSTED_EVENT):
                return False
            payload = json.dumps({"message": message, "error_type": "billing_error",
                                  "source": source, "test": test})
            await conn.execute(_JEV_ALERT_INSERT_SQL, PLATFORM_TENANT_ID, JEV_CREDIT_EXHAUSTED_EVENT,
                               payload, _JEV_TEST_ALERT_ROLES if test else _JEV_ALERT_ROLES)
        logger.warning("jev_credit_exhausted_alert", source=source, test=test)
    except Exception as exc:
        logger.warning("jev_credit_alert_insert_failed", error=str(exc)[:200])
        return False
    await _queue_exhausted_email(conn, source=source, message=message, test=test)
    return True


async def _queue_exhausted_email(conn, *, source: str, message: str, test: bool) -> None:
    """AA-845: the e-mail half of the exhausted alert, after the bell's transaction committed (a mail
    failure never rolls the bell back). Best effort."""
    try:
        from shared import ops_alerts   # lazy: keeps decide's import graph free of the SES mailer

        await ops_alerts.enqueue_jev_credit_email(
            conn, template=ops_alerts.TEMPLATE_JEV_CREDIT_EXHAUSTED, test=test,
            details={"source": source, "message": message, "error_type": "billing_error"})
    except Exception as exc:  # noqa: BLE001
        logger.warning("jev_credit_exhausted_email_enqueue_failed", error=f"{type(exc).__name__}: {exc}"[:200])


# AA-756 — write back the ground truth a later human action establishes, so Jev precision can be
# measured per question without a manual labelling sample. `outcome` is a JSON object stored in the
# decision_log.outcome column:
#     {"truth": <bool>, "source": <str>, "ref": <str|null>, "at": <iso now>}
# `truth` is the answer to the question as asked (e.g. a1_claim_supported truth=True = "the sentence
# IS supported"). All logged rows of that (question_key, subject_key) are stamped — a later action
# simply overwrites an earlier one. See GET /admin/decisions/outcomes/summary (admin_decisions.py).
#
# NOTE (schema): decision_log.outcome is a TEXT column (migration 181), not jsonb; the object is
# stored as a JSON string (json.dumps) and read with `outcome::jsonb` casts. No schema change.
_OUTCOME_SQL = """
    UPDATE shared.decision_log
       SET outcome = $3
     WHERE question_key = $1 AND subject_key = $2
"""

# AA-845 — the same write, skipped for the WHOLE subject when any of its rows carries an outcome from
# one of `keep_sources` ($4): a reviewer's per-sentence "unsupported" belongs to the sentence, not to
# single rows. decide() logs a fresh row (outcome NULL, cached or not) every time a later S1 run asks
# about the same sentence, so a per-row guard would stamp truth=True on those newer rows and leave the
# sentence with both truths.
_OUTCOME_KEEP_SQL = """
    UPDATE shared.decision_log
       SET outcome = $3
     WHERE question_key = $1 AND subject_key = $2
       AND NOT EXISTS (
           SELECT 1 FROM shared.decision_log k
            WHERE k.question_key = $1 AND k.subject_key = $2
              AND k.outcome IS NOT NULL AND k.outcome::jsonb ->> 'source' = ANY($4::text[]))
"""

# AA-845 — undo one source's label: only rows whose stored outcome came from `source` ($3).
_CLEAR_OUTCOME_SQL = """
    UPDATE shared.decision_log
       SET outcome = NULL
     WHERE question_key = $1 AND subject_key = $2
       AND outcome IS NOT NULL AND outcome::jsonb ->> 'source' = $3
"""


def _row_count(tag) -> int:
    # asyncpg returns a command tag like "UPDATE 7"; the trailing integer is the row count.
    return int(tag.rsplit(" ", 1)[-1]) if isinstance(tag, str) and tag else 0


async def _execute(conn_or_pool, sql: str, *args):
    if hasattr(conn_or_pool, "acquire"):
        async with conn_or_pool.acquire() as conn:
            return await conn.execute(sql, *args)
    return await conn_or_pool.execute(sql, *args)


async def record_outcome(conn_or_pool, question_key: str, subject_key: str, truth: Optional[bool],
                         source: str, ref: Optional[str] = None, *, keep_sources: tuple = (),
                         by: Optional[str] = None, extra: Optional[dict] = None) -> int:
    """Stamp `outcome` on every decision_log row of (question_key, subject_key) with the truth a
    human later established. Returns the number of rows updated.

    AA-845: `keep_sources` — if any row of the subject carries an outcome from one of these sources,
    nothing is written for that subject (the approve path keeps a reviewer's per-sentence label, also
    against rows logged after the mark). `by` — who established the truth (an admin user id), `extra` — more keys
    of the answer (AA-1428); both only when given. `truth` None: answered, but not whether the source says it.

    Best-effort by contract: never raises into the caller's request and never blocks the user action
    (log + return 0 on any failure). No Jev call. `conn_or_pool` may be an asyncpg Pool/_SingleConn
    (anything with `.acquire()`) or a bare connection."""
    payload = {
        "truth": None if truth is None else bool(truth), "source": source, "ref": ref,
        "at": datetime.now(timezone.utc).isoformat(), **(extra or {}), **({"by": by} if by else {}),
    }
    outcome = json.dumps(payload)
    try:
        if keep_sources:
            tag = await _execute(conn_or_pool, _OUTCOME_KEEP_SQL, question_key, subject_key, outcome,
                                 list(keep_sources))
        else:
            tag = await _execute(conn_or_pool, _OUTCOME_SQL, question_key, subject_key, outcome)
        return _row_count(tag)
    except Exception as exc:
        logger.warning("record_outcome_failed", question_key=question_key, subject=subject_key,
                       error=str(exc)[:200])
        return 0


async def clear_outcome(conn_or_pool, question_key: str, subject_key: str, source: str) -> int:
    """AA-845 — remove the outcome a given `source` wrote on (question_key, subject_key) (a reviewer's
    undo). An outcome from any other source is untouched. Best-effort like record_outcome: never
    raises, returns the number of rows cleared (0 on failure)."""
    try:
        return _row_count(await _execute(conn_or_pool, _CLEAR_OUTCOME_SQL, question_key, subject_key, source))
    except Exception as exc:
        logger.warning("clear_outcome_failed", question_key=question_key, subject=subject_key,
                       error=str(exc)[:200])
        return 0


# ── AA-642 (S0): the Jev daily cap, checked before every ask ────────────────────────────────────
#
# shared.spend_budget row (jev, global) per_day_usd (migration 318) against today's (UTC) Jev spend
# (cost_guard.day_spend 'jev' = llm_call_log provider 'typesafe', the figure the admin Overview shows). decide() is not
# run-scoped, so the cap is per day across every caller. The row and the spend are read at most once per
# _JEV_BUDGET_TTL_S per process; between reads this process adds what its own asks cost, so several processes can
# overshoot by at most one TTL of their traffic. Over a hard cap the questions get zone 'error' (error
# 'budget_exceeded'), no TypeSafe call is made, the decision_log rows are still written and the stage keeps its own
# rule (fail-open, like the credit breaker). An unreadable budget keeps the last value read, and before the first
# good read fails open (logged), like connection_budget.
# hard_stop false = alert only. Alerts: cost_guard.maybe_alert (one bell + e-mail per provider per 24 h) on refresh.
JEV_BUDGET_EXCEEDED = "budget_exceeded"
_JEV_BUDGET_TTL_S = 60.0  # technical-constant: in-process cache refresh of a read
_JEV_BUDGET_KIND = "decide"          # load_run_budget label: reads jev/global (and jev/job:decide if ever seeded)
_jev_budget = None                   # cost_guard.RunBudget of the last refresh (None = never read / unreadable)
_jev_budget_read_at = float("-inf")  # time.monotonic() of the last refresh attempt
_jev_budget_lock = threading.Lock()  # one refresh at a time; others use the last value (never wait)


def reset_jev_budget() -> None:
    """Tests: forget the cached Jev budget so the next decide() reads it again."""
    global _jev_budget, _jev_budget_read_at
    _jev_budget = None
    _jev_budget_read_at = float("-inf")


def _jev_budget_over(budget) -> bool:
    return (budget is not None and budget.per_day_usd is not None and budget.day_is_hard
            and budget.day_spent >= budget.per_day_usd)


async def _refresh_jev_budget(db) -> None:
    """Re-read the Jev budget when the cached one is older than the TTL. Never raises."""
    global _jev_budget, _jev_budget_read_at
    if time.monotonic() - _jev_budget_read_at < _JEV_BUDGET_TTL_S:
        return
    if not _jev_budget_lock.acquire(blocking=False):
        return                        # another ask is refreshing: use the last value
    try:
        from shared import cost_guard   # lazy, like the alert paths: keeps decide's import graph small

        _jev_budget_read_at = time.monotonic()
        try:
            budget = await cost_guard.load_run_budget(db, "jev", _JEV_BUDGET_KIND)
        except Exception as exc:
            # Keep the last value read (None before the first good read = no cap known: fail open).
            logger.warning("jev_budget_unreadable", error=f"{type(exc).__name__}: {exc}"[:200])
            return
        _jev_budget = budget
        if budget.per_day_usd is None:
            return
        reason = None
        if _jev_budget_over(budget):
            reason = (f"Jev daily budget ${budget.per_day_usd:.2f} reached (spent today ${budget.day_spent:.2f}). "
                      "Jev questions are skipped until the UTC day ends; stages keep their own rule.")
            logger.warning("jev_budget_exceeded", per_day_usd=budget.per_day_usd, day_spent=budget.day_spent)
        await cost_guard.maybe_alert(db, budget, reason=reason)
    finally:
        _jev_budget_lock.release()


def _charge_jev_budget(cost_usd: float) -> None:
    """Add what this process just spent on Jev to the cached day spend (until the next refresh)."""
    if _jev_budget is not None and cost_usd:
        _jev_budget.charge(cost_usd)


async def jev_budget_blocks(db) -> bool:
    """True when the Jev daily budget is a hard cap and today's spend reached it. Never raises."""
    try:
        await _refresh_jev_budget(db)
    except Exception as exc:  # noqa: BLE001 — the cap must never break a decision
        logger.warning("jev_budget_check_failed", error=str(exc)[:200])
        return False
    return _jev_budget_over(_jev_budget)


async def _decide(db, stage: str, subject_key: str, state: Any, question_keys: list[str],
                  tenant_id: Optional[str], use_cache: bool = True) -> Decision:
    """`db` is a pool (or `_SingleConn`). A connection is held only while reading config and while
    writing logs — never across the Jev HTTP call and never two at once. Holding one across the
    whole call and then acquiring a second for llm_call_log deadlocked a pool under concurrent
    decides (S203: 8 parallel calls on a 4-connection pool hung until timeout).

    AA-741 G1: no tenant from the caller → the bound job's tenant (call_log.bind_tenant), so the
    allow-list guard, cache scope and decision_log/llm_call_log rows see the real tenant."""
    tenant_id = resolve_tenant(tenant_id)
    decision = Decision()
    try:
        async with db.acquire() as conn:
            await _load_config(conn)
            await _load_provider(conn)            # AA-1017: Jev's URL / timeout / retries (never raises)
    except Exception as exc:                      # tables missing / DB error → fail open
        logger.warning("decide_config_unavailable", stage=stage, error=str(exc))
        decision.verdicts = {k: Verdict(k, "off", "error", error=f"config: {exc}") for k in question_keys}
        return decision

    asked: dict[str, Question] = {}
    for key in question_keys:
        q = _questions.get(key)
        if q is None:
            decision.verdicts[key] = Verdict(key, "off", "error", error="unknown question")
        elif q.mode == "off":
            decision.verdicts[key] = Verdict(key, "off", "skipped")
        elif not tenant_allowed(tenant_id, stage):
            if tenant_id is None or str(tenant_id) in ("", "None"):
                logger.warning("decide_tenant_stage_without_tenant", stage=stage, subject=subject_key[:120])
                err = "tenant stage called without tenant_id"
            else:
                err = "tenant not on Jev allow-list"
            decision.verdicts[key] = Verdict(key, q.mode, "skipped", error=err)
        elif stage_is_pii(stage):                 # AA-1039: personal data never leaves for a vendor (ADR 0019 d12)
            decision.verdicts[key] = Verdict(key, q.mode, "skipped", error=PII_STAGE_SKIP_ERROR)
        else:
            asked[key] = q

    to_ask = dict(asked)
    if asked and use_cache:
        for key, q in list(to_ask.items()):
            row = _memo_get(_memo_key(subject_key, tenant_id, q))
            answer = cached_answer(q, row) if row else None
            if answer is not None:
                v = zone_for(q, answer)
                v.cached = True
                decision.verdicts[key] = v
                to_ask.pop(key)
    if to_ask and use_cache:
        try:
            async with db.acquire() as conn:
                rows = await conn.fetch(
                    _CACHE_SQL, subject_key, list(to_ask), [q.question_hash or "" for q in to_ask.values()],
                    str(tenant_id) if tenant_id else None, CACHE_MAX_AGE_DAYS,
                )
            for r in rows:
                q = to_ask[r["question_key"]]
                answer = cached_answer(q, dict(r))
                if answer is not None:
                    v = zone_for(q, answer)
                    v.cached = True
                    decision.verdicts[q.key] = v
                    to_ask.pop(q.key, None)
                    _memo_put(_memo_key(subject_key, tenant_id, q), dict(r))
        except Exception as exc:                  # a cache miss is never an error
            logger.warning("decide_cache_read_failed", stage=stage, error=str(exc)[:200])

    # AA-804 (ledger v2): a refused or failed ask gets its own 0 USD llm_call_log row: (status, error_class, error,
    # questions, latency_ms). None = no refusal / failure (an answered ask is logged with its cost as before).
    failed_ask: Optional[tuple] = None
    access_state: Optional[str] = None            # AA-642 (S263 L2): the call's lasting outcome, for access_state

    if to_ask:
        # AA-1025 H1a: the app's AI switched off in its app profile: no TypeSafe call; the stage keeps its own rule
        # (fail-open, like the Jev switch) and the ask gets its 0 USD refused row (error_class disabled).
        from . import app_profile
        off = await app_profile.ai_off_async(db)
        if off is not None:
            text = app_profile.refusal_text(off.app)
            for key, q in to_ask.items():
                decision.verdicts[key] = Verdict(key, q.mode, "error", error=text)
            failed_ask = ("refused", "disabled", text, len(to_ask), None)
            to_ask = {}

    if to_ask and not jev_enabled():
        # AA-642 (S263 L2, B1): the admin switched Jev off: no TypeSafe call; the stage keeps its own rule (fail-open).
        for key, q in to_ask.items():
            decision.verdicts[key] = Verdict(key, q.mode, "error", error=JEV_SWITCHED_OFF)
        failed_ask = ("refused", "other", JEV_SWITCHED_OFF, len(to_ask), None)
        to_ask = {}

    if to_ask and jev_breaker_open():
        # AA-720 — credit breaker open: skip TypeSafe entirely (no 3s-per-call bleed), the stage
        # keeps its existing rule just as it would on a fail-open error.
        for key, q in to_ask.items():
            decision.verdicts[key] = Verdict(key, q.mode, "error", error="credit_exhausted (breaker open)")
        failed_ask = ("refused", "quota_exhausted", "credit_exhausted (breaker open)", len(to_ask), None)
        to_ask = {}

    if to_ask and await jev_budget_blocks(db):
        # AA-642 (S0): over the Jev daily cap — no TypeSafe call; the verdicts are errors (fail-open) and are logged.
        for key, q in to_ask.items():
            decision.verdicts[key] = Verdict(key, q.mode, "error", error=JEV_BUDGET_EXCEEDED)
        failed_ask = ("refused", "budget", JEV_BUDGET_EXCEEDED, len(to_ask), None)
        to_ask = {}

    if to_ask:
        # AA-1025 B3: the shared Jev circuit (shared.provider_health, every api / worker task): open after a run of
        # failed calls (5xx, timeouts, 401 / 403, 402), so no task spends its 3 x 3 s on a provider that is down. Open
        # = no TypeSafe call; the stage keeps its own rule (fail-open), and the ask gets its 0 USD refused row.
        from shared import provider_circuit

        refusal = await provider_circuit.admit(JEV_CONNECTION_KEY)
        if refusal:
            for key, q in to_ask.items():
                decision.verdicts[key] = Verdict(key, q.mode, "error", error=refusal)
            # S275: the row names the class that opened the circuit (the ledger CHECK has no circuit class) and is
            # marked quality_signal.refusal = circuit_open, so readers count it as a refusal, not a provider error.
            failed_ask = ("refused", provider_circuit.open_class(JEV_CONNECTION_KEY) or "other", refusal,
                          len(to_ask), None, provider_circuit.refusal_signal())
            to_ask = {}

    if to_ask:
        started = time.perf_counter()
        try:
            data = await _call_jev(state, {k: wire_question(q) for k, q in to_ask.items()})
            decision.latency_ms = int((time.perf_counter() - started) * 1000)
            decision.model, decision.input_tokens, decision.cost_usd = jev_usage(data)
            _charge_jev_budget(decision.cost_usd)
            access_state = "ok"
            await _circuit_success()
            answers = data.get("answers") or {}
            for key, q in to_ask.items():
                answer = answers.get(key)
                decision.verdicts[key] = zone_for(q, answer) if answer else \
                    Verdict(key, q.mode, "error", error="no answer returned")
                v = decision.verdicts[key]
                if v.zone in ("accept", "grey", "reject") and v.probability is not None:
                    _memo_put(_memo_key(subject_key, tenant_id, q),
                              {"probability": v.probability, "choice": v.choice, "probabilities": v.probabilities})
        except JevBillingError as exc:
            # AA-720 — credit exhausted: trip the breaker and raise one throttled alert, then fail
            # open like any other error so the stage keeps running on its existing rule.
            decision.latency_ms = int((time.perf_counter() - started) * 1000)
            _trip_jev_breaker()
            access_state = "quota_exhausted"
            await _circuit_failure(402, str(exc) or "credit_exhausted")
            logger.warning("decide_call_billing_error", stage=stage, subject=subject_key)
            for key, q in to_ask.items():
                decision.verdicts[key] = Verdict(key, q.mode, "error", error="credit_exhausted")
            failed_ask = ("refused", "quota_exhausted", str(exc) or "credit_exhausted", len(to_ask),
                          decision.latency_ms)
            try:
                async with db.acquire() as conn:
                    await maybe_alert_jev_credit(conn, source="decide")
            except Exception as alert_exc:
                logger.warning("jev_credit_alert_failed", error=str(alert_exc)[:200])
        except Exception as exc:
            decision.latency_ms = int((time.perf_counter() - started) * 1000)
            # AA-845: some httpx timeout/transport errors carry an empty message, so str(exc) logged
            # error = '' (120 rows on 08/10/2026, cause unknown). Keep the exception type in the text.
            err = f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__
            logger.warning("decide_call_failed", stage=stage, subject=subject_key, error=err[:200])
            for key, q in to_ask.items():
                decision.verdicts[key] = Verdict(key, q.mode, "error", error=err[:500])
            cls = jev_failure_class(exc)
            access_state = _ACCESS_OF_CLASS.get(cls)
            await _circuit_failure(_http_status(exc), err)
            failed_ask = ("refused" if cls in ("access_denied", "quota_exhausted", "throttled") else "error",
                          cls if cls in ("access_denied", "quota_exhausted", "throttled") else "other",
                          err, len(to_ask), decision.latency_ms)

    await _write_logs(db, stage, subject_key, tenant_id, decision, to_ask, failed_ask=failed_ask)
    await note_jev_access(db, access_state)
    return decision


def _http_status(exc: BaseException) -> Optional[int]:
    """The HTTP status of a failed call (an httpx.HTTPStatusError's response), else None (timeout / transport)."""
    status = getattr(getattr(exc, "response", None), "status_code", None)
    return status if isinstance(status, int) else None


def jev_failure_class(exc: BaseException) -> str:
    """S275: the ledger class of a failed Jev call. ``classify`` reads the text, and httpx's "Client error '401
    Unauthorized'" matches none of its patterns, so a refused key was written ``other`` and Jev's access_state never
    moved. When the text says nothing, the HTTP status decides through the circuit's own table
    (``provider_circuit.failure_class``: 401 / 403 access_denied, 402 quota_exhausted, 429 throttled); a content 4xx,
    a 5xx, a 404 and a timeout stay ``other``. Pure."""
    cls = classify(exc)
    status = _http_status(exc)
    if cls != "other" or status is None:
        return cls
    from shared import provider_circuit

    return provider_circuit.failure_class(status) or "other"


async def _circuit_success() -> None:
    """AA-1025 B3: TypeSafe answered: the shared Jev circuit closes (written at most once a minute when healthy)."""
    from shared import provider_circuit

    await provider_circuit.record_success(JEV_CONNECTION_KEY)


async def _circuit_failure(status: Optional[int], message: str) -> None:
    """AA-1025 B3: one failed decide call (after its own retries) on the shared Jev circuit. ``status`` = the last HTTP
    status (None = timeout / transport error); a 400 / 422 (the request's own content) is not counted."""
    from shared import provider_circuit

    await provider_circuit.record_failure(JEV_CONNECTION_KEY, provider_circuit.failure_class(status), message)


async def _insert_logs(conn, rows, hit_rows) -> None:
    """Ledger rows + cache-hit counts in one transaction, so a retry never writes either twice."""
    async with conn.transaction():
        if rows:
            await conn.executemany(_LOG_SQL, rows)
        if hit_rows:
            await conn.executemany(_HITS_SQL, hit_rows)


async def _write_logs(db, stage, subject_key, tenant_id, decision: Decision, asked,
                     failed_ask: Optional[tuple] = None) -> None:
    """One ledger row per verdict that was asked, errored or skipped. A cache hit gets no row
    (AA-742): it is counted into shared.decision_cache_hits_daily, flushed in batches.

    llm_call_log: one row per answered ask (its cost, latency, the questions as units); AA-804 (ledger v2): one 0 USD
    row per refused or failed ask (``failed_ask`` = status, error_class, error, questions, latency_ms[, extra
    quality_signal keys: S275, the circuit-open marker])."""
    job_id = current_job_id()
    per_q_cost = decision.cost_usd / len(asked) if asked else 0.0
    rows = []
    day = datetime.now(timezone.utc).date()
    for key, v in decision.verdicts.items():
        if v.cached:
            with _memo_lock:
                _hits[(day, stage, key, v.mode, v.zone)] += 1
            continue
        q = _questions.get(key)
        rows.append((
            stage, key, subject_key, str(tenant_id) if tenant_id else None, job_id, v.mode,
            v.zone, v.probability, v.choice,
            json.dumps(v.probabilities) if v.probabilities is not None else None,
            q.threshold_version if q else None, decision.model, decision.latency_ms,
            per_q_cost if key in asked else 0.0, v.error, q.question_hash if q else None, v.cached,
        ))
    hit_rows = _take_due_hits()
    if rows or hit_rows:
        try:
            async with db.acquire() as conn:
                await _insert_logs(conn, rows, hit_rows)
        except Exception as exc:
            # AA-756: retry once on a fresh connection — a lost row is a billed verdict that the
            # cache never sees, so every later run asks Jev (and pays) again.
            logger.warning("decision_log_pool_write_failed", stage=stage, error=str(exc))
            try:
                conn = await asyncpg.connect(get_database_url(), ssl="require")
                try:
                    await _insert_logs(conn, rows, hit_rows)
                finally:
                    await conn.close()
            except Exception as exc2:
                logger.warning("decision_log_write_failed", stage=stage, error=str(exc2))
                if hit_rows:                        # keep the counts for the next flush
                    with _memo_lock:
                        for *k, n in hit_rows:
                            _hits[tuple(k)] += n
    if asked and decision.model:
        zones: dict[str, int] = {}
        for v in decision.verdicts.values():
            zones[v.zone] = zones.get(v.zone, 0) + 1
        kwargs = dict(stage=stage, role=JEV_ROLE, model=decision.model, tokens_in=decision.input_tokens,
                      tokens_out=0, cost_usd=decision.cost_usd, provider="typesafe",
                      quality_signal={"source": "decide", "questions": len(asked), "zones": zones},
                      tenant_id=str(tenant_id) if tenant_id else None,
                      latency_ms=decision.latency_ms, units=len(asked), unit_kind="question",
                      connection_key=JEV_CONNECTION_KEY)      # AA-642 (S263 L2): account = the Jev connection
        await record_call_with_pool(db, **kwargs)       # its own, separate acquisition
    elif failed_ask is not None:
        status, error_class, error, questions, latency_ms, *extra = failed_ask
        row = gateway_failure_row(
            stage=stage, role=JEV_ROLE, model=JEV_MODEL, status=status, error_class=error_class, error=error,
            provider="typesafe", connection_key=JEV_CONNECTION_KEY, latency_ms=latency_ms, units=questions,
            unit_kind="question",
            quality_signal_extra={"source": "decide", "questions": questions, **(extra[0] if extra else {})},
            tenant_id=str(tenant_id) if tenant_id else None)
        await record_call_with_pool(db, **row)          # its own, separate acquisition


async def decide(stage: str, subject_key: str, state: Any, question_keys: list[str], *,
                 tenant_id: Optional[str] = None, pool=None, use_cache: bool = True) -> Decision:
    """Ask Jev `question_keys` about `state` (text or a JSON object). Never raises.

    `subject_key` identifies what was judged (e.g. "kw:US:mongar bhutan", "atom:atom_1a2b") so the
    Decisions view and calibration can join back to it. `tenant_id` = whose content `state` is
    (None or aa_internal = platform content)."""
    try:
        if pool is not None:
            return _counted(stage, await _decide(pool, stage, subject_key, state, question_keys, tenant_id,
                                                 use_cache))
        conn = await asyncpg.connect(get_database_url(), ssl="require")
        try:
            return _counted(stage, await _decide(_SingleConn(conn), stage, subject_key, state, question_keys,
                                                 tenant_id, use_cache))
        finally:
            await conn.close()
    except Exception as exc:                      # never break the calling stage
        logger.warning("decide_failed", stage=stage, subject=subject_key, error=str(exc)[:200])
        return _counted(stage, Decision(verdicts={k: Verdict(k, "off", "error", error=str(exc)[:500])
                                                  for k in question_keys}))


def _counted(stage: str, decision: Decision) -> Decision:
    """AA-925 — Jev fails open; every zone='error' verdict is counted in the running job's degraded collector
    (services/quality/degraded.py, written to shared.job.result.degraded), so A3, ingestion and the S1
    prefetch outages are visible without each stage knowing about it. Never raises."""
    try:
        from services.quality import degraded
        degraded.note_verdicts(stage, decision.verdicts.values())
    except Exception as exc:  # pragma: no cover — counting must never break a decision
        logger.warning("decide_degraded_note_failed", error=str(exc)[:200])
    return decision


def decide_sync(stage: str, subject_key: str, state: Any, question_keys: list[str], *,
                tenant_id: Optional[str] = None) -> Decision:
    """For plain-`def` call sites that run off the event loop (S1 graph nodes run in a worker
    thread). Opens its own connection. Called from a thread that already runs a loop, it cannot
    wait, so it fails open (zone='error') instead of blocking that loop."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(decide(stage, subject_key, state, question_keys, tenant_id=tenant_id))
    logger.warning("decide_sync_called_on_event_loop", stage=stage)
    return _counted(stage, Decision(verdicts={k: Verdict(k, "off", "error", error="decide_sync on event loop")
                                              for k in question_keys}))


# ── AA-982 — read-only reuse of platform verdicts ─────────────────────────────────────────────

_PLATFORM_VERDICTS_SQL = """
    SELECT DISTINCT ON (l.subject_key, l.question_key) l.subject_key, l.question_key,
           l.probability::float AS probability, l.choice, l.probabilities
    FROM shared.decision_log l
    JOIN unnest($2::text[], $3::text[]) AS w(question_key, question_hash)
      ON w.question_key = l.question_key AND w.question_hash = l.question_hash
    WHERE l.subject_key = ANY($1::text[])
      AND (l.tenant_id IS NULL OR l.tenant_id = $4::uuid)
      AND l.zone IN ('accept', 'grey', 'reject')
      AND NOT l.cached
      AND l.created_at > now() - make_interval(days => $5)
    ORDER BY l.subject_key, l.question_key, l.created_at DESC
"""


async def active_questions(conn, question_keys: list[str]) -> list[str]:
    """AA-1083 — the keys among `question_keys` decide() would ask today (known, mode not `off`), in order. A caller
    that reads stored verdicts with platform_verdicts() needs this to tell "no stored verdict" from "never asked"."""
    await _load_config(conn)
    return [k for k in question_keys if k in _questions and _questions[k].mode != "off"]


async def platform_verdicts(conn, question_keys: list[str], subject_keys: list[str]) -> dict[tuple[str, str], Verdict]:
    """AA-982 — the stored verdicts an A-series stage already got on PLATFORM content, read the way
    the decide() cache reads them (current wording hash, `NOT cached`, ≤ CACHE_MAX_AGE_DAYS), with the
    Zone recomputed from today's Floors and mode. Never calls TypeSafe and never writes, so it needs
    no tenant guard: the subjects were judged as platform data (tenant NULL / aa_internal) and a
    T-stage caller only reuses the outcome. Returns {(question_key, subject_key): Verdict}; a miss is
    absent (the caller keeps its own rule). A question in mode `off` (or unknown) returns nothing.
    Act only on `Verdict.enforced`."""
    if not question_keys or not subject_keys:
        return {}
    await _load_config(conn)
    questions = {k: _questions[k] for k in question_keys if k in _questions and _questions[k].mode != "off"}
    if not questions:
        return {}
    rows = await conn.fetch(
        _PLATFORM_VERDICTS_SQL, sorted(set(subject_keys)), list(questions),
        [q.question_hash or "" for q in questions.values()], PLATFORM_TENANT_ID, CACHE_MAX_AGE_DAYS,
    )
    out: dict[tuple[str, str], Verdict] = {}
    for r in rows:
        q = questions.get(r["question_key"])
        answer = cached_answer(q, dict(r)) if q else None
        if answer is not None:
            v = zone_for(q, answer)
            v.cached = True
            out[(q.key, r["subject_key"])] = v
    return out
