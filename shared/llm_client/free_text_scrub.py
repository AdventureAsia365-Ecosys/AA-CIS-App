"""AA-1113 (root ADR 0009 decision 10, accepted S283): the free-text PII scrub of the gateway, fail closed.

A stage that carries tenant or traveller free text (:func:`is_free_text_stage`: its registry row says ``free_text``, or
it is a ``t<n>_`` stage) never sends a prompt to a model before this scrub has run on it. ``LLMClient._generate_with``
(and the admin ``probe``) call :func:`scrub_for_stage` after the switch and budget gates and before the first provider
attempt, so every path that follows (the stage route, a legacy key, the truncation retry, the A/B shadow, the
cassette) only ever sees the scrubbed request. Any other stage gets the very same request object back (no copy, no
change: the catalogue stages ``s1_*``, ``a3_*`` and ``tp_compose`` carry no tenant text, S283 measure-first).

**Fail closed.** When the scrub cannot run (any error inside it), or its result still holds an e-mail address or a
``+``-prefixed phone number, :class:`FreeTextScrubFailed` is raised: the gateway writes its 0 USD ledger row (status
``refused``, error_class ``other``, ``quality_signal.pii_scrub.status = failed``; the CHECK of
``shared.llm_call_log.error_class`` has no scrub class yet) and the call is refused. Nothing is ever sent unscrubbed.

**What is redacted** (the CRM's log scrub, AA-Partner ``api/app/observability/scrub.py`` ``scrub_text``, AA-871 and
AA-938, ported, never imported): JWTs, Bearer / Basic credentials, key-like ``name=value`` parameters, Postgres key
details, e-mail addresses and ``+``-prefixed phone numbers, then the F3 detectors of
:mod:`shared.llm_client.pii_patterns` (signed links, cards, Vietnamese CCCD numbers, passports, phones without a
``+``, OTPs after a code cue), then (AA-1352) the CIS-only detectors of :mod:`shared.llm_client.pii_extended`: names
after an honorific or a traveller / contact field label, postal addresses, more passport and national id forms. Dates
are left alone (a prompt is full of trip dates). A value becomes a bracket label (``[email]``, ``[phone]``, ``[name]``,
``[address]`` ...); nothing is restored in the reply. A name with no cue ("Lena said ...") is not found by a pattern:
the CRM's known-value pass (its own gateway, root ADR 0008a section 5) is not part of this port.

**Which types** (AA-1352): ``cis.llm.pii_scrub_types`` (Platform › Settings, :mod:`shared.llm_client.pii_fence`)
switches the heuristic name and address detectors only; e-mails, phones, credentials and the F3 kinds (cards,
national ids, passports, OTPs, signed links, with the AA-1352 passport and national id forms) are always redacted.

**Fence** (AA-1352): a judge / validate / guard call (``cis.llm.pii_fence_roles``) that carries tenant content (a
free-text stage, or a call bound to a customer tenant) is scrubbed, then checked for traps left
(:func:`shared.llm_client.pii_fence.traps`); by the stage's fence mode a trap refuses the call
(:class:`PiiFenceRefused`, a 0 USD ``refused`` row) or is redacted. The receipt's ``fence`` names the mode, the status
and the trap labels with counts.

**Receipt.** Counts per label only (``{"version": ..., "redacted": {"[email]": 1}, "scrubbed_hash": ...}``), set on the
request's attempt scope (``quality_signal.pii_scrub`` of the gateway's own rows) and logged as
``llm_free_text_scrubbed``; never a value.

**Which stages.** The registry ``shared.llm_role_config.free_text`` (CIS 451, migration-only: root ADR 0009 decision 10,
"a scope change happens only by migration") marks every stage whose prompts carry tenant or traveller free text; the
gateway reads it with the stage row (``StageConfig.free_text``). Under it a fail-safe floor by name: every tenant stage
(``t<n>_``, the rule ``batch_lane.TENANT_STAGE_RE`` uses) is scrubbed whatever its row says, so a new tenant stage
shipped before its row (or a row seeded false by mistake) is never sent raw. The repair, FAQ and judge stages
(``t9_repair``, ``t9_faq_*``, ``t10_*``, ``t2_judge``, ``t2_flag_fix``, ``t2_brand_audit``, ``t7_debate_judge``, ...)
re-read the same content seed, agency facts and brand rules, so they are scrubbed too. A stage whose row could not be
read (the database down on a cold cache) and was never read in this process is scrubbed as well
(``role_config._read_failed_default``: fail safe). ``pii_class = 'pii'`` is the opposite rule (US AWS deployments
only, no scrub: the stage needs the data); a CHECK keeps a pii row from being marked free_text.

**Ledger evidence.** The receipt carries ``scrubbed_hash``: the sha256 of what was sent (:func:`scrubbed_hash`, the
scrubbed system prompt, user prompt and few-shots), so a probe that plants an e-mail and a phone can show, from the
ledger row alone, that the model got the scrubbed text. Never the text itself (DM-6.4).
"""
from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from typing import Any, Optional

import structlog

from . import pii_extended, pii_fence
from . import pii_patterns as patterns
from .errors import OTHER

logger = structlog.get_logger()

# The rules of the scrub: bumped whenever the same prompt can scrub to a different text.
VERSION = "aa1352-1"
# The fail-safe floor under the registry (shared.llm_role_config.free_text, CIS 451): every tenant stage is "t<n>_..."
# (batch_lane.TENANT_STAGE_RE, the same rule; S283 measure: tenant rows on the writers and on every repair / FAQ / judge
# stage, root docs/audits/2026-11-17-S283-session/aa1113-provider-stage-30d.psv, tech lead decision s283-d10).
TENANT_STAGE_RE = re.compile(r"^t\d+_")
SCRUB_STATUS_FAILED = "failed"
SCRUB_STATUS_OK = "scrubbed"

FILTERED = "[Filtered]"

# Starts only where a local part can start: a long run without "@" is scanned once, not once per character.
_EMAIL = re.compile(r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
_PHONE = re.compile(r"(?<![\w+])\+\d[\d\s().-]{6,18}\d")
_BEARER = re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=-]{8,}")
_JWT = re.compile(r"\beyJ[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]*")
# Key-like query parameters, plus key=value pairs in text.
_SECRET_PARAM = re.compile(
    r"(?i)\b((?:api_?key|apikey|access_token|refresh_token|id_token|token|key|password|secret|code)=)[^&\s'\"]+"
)
# Postgres unique-violation detail: Key (email)=(a@b.c) already exists.
_PG_DETAIL = re.compile(r"(?i)\(((?:[a-z_]*(?:email|phone|name|address)[a-z_]*)(?:,\s*[a-z_]+)*)\)=\([^)]*\)")

# Kinds of pii_patterns the scrub redacts (dates are left alone).
_F3_KINDS = {
    "LINK": "[link]",
    "SECRET": "[jwt]",
    "CARD": "[card]",
    "NATIONAL_ID": "[national_id]",
    "PASSPORT": "[passport]",
    "PHONE": "[phone]",
    "OTP": "[otp]",
}
_HAS_DIGIT_OR_LINK = re.compile(r"\d|https?://", re.IGNORECASE)
# The kinds an administrator may switch off (cis.llm.pii_scrub_types): NAME and ADDRESS; every F3 kind is always on.
_SWITCHABLE = pii_fence.kinds_of(pii_fence.SCRUB_TYPE_NAMES)
FENCE_STATUS_CLEAN = "clean"
FENCE_STATUS_REDACTED = "redacted"
FENCE_STATUS_REFUSED = "refused"


class FreeTextScrubFailed(RuntimeError):
    """The free-text scrub of ``stage`` could not run, or left an e-mail / phone in the prompt: the gateway refused
    the call before any provider attempt (fail closed). The message names the stage and the failure type only, never
    the text. Not account-level: a job retries it with its normal backoff (0 USD each time)."""

    llm_error_class = OTHER

    def __init__(self, stage: Optional[str], reason: str):
        super().__init__(stage, reason)    # every arg, so pickle / copy rebuild it (B042)
        self.stage = stage
        self.reason = reason

    def __str__(self) -> str:
        return (f"free-text PII scrub failed for stage {self.stage!r} ({self.reason}): the call was refused, "
                "nothing was sent")


class PiiFenceRefused(FreeTextScrubFailed):
    """AA-1352: a judge / filter call whose scrubbed prompt still held personal data (a trap), in fence mode
    ``refuse``. The same 0 USD ``refused`` / ``other`` ledger row as a failed scrub; ``reason`` lists the trap labels,
    never a value. A retry sends the same text, so it is refused again (0 USD each time)."""

    def __str__(self) -> str:
        return (f"PII fence refused stage {self.stage!r}: personal data left after the scrub ({self.reason}); "
                "nothing was sent")


def is_free_text_stage(stage: Optional[str], stage_cfg: Any = None) -> bool:
    """True when the stage's row in the registry says free_text (``stage_cfg.free_text``), or the stage is a tenant
    stage (``t<n>_...``, the fail-safe floor a row cannot lower). A stage with no name is never free text."""
    if not isinstance(stage, str) or not stage:
        return False
    return TENANT_STAGE_RE.match(stage) is not None or getattr(stage_cfg, "free_text", False) is True


def _sub(rx: re.Pattern[str], repl, text: str, label: str, counts: Counter) -> str:
    text, n = rx.subn(repl, text)
    if n:
        counts[label] += n
    return text


def scrub_text(text: str, counts: Optional[Counter] = None, kinds: Optional[frozenset] = None) -> str:
    """Redact personal data and credentials inside one string (the CRM log scrub's ``scrub_text``, same order, then
    the AA-1352 detectors). ``counts`` (optional) gains one per redaction, keyed by label. ``kinds``: the switchable
    detector kinds that are on (``pii_fence.kinds_of(pii_fence.scrub_types())``); None = every kind."""
    counts = counts if counts is not None else Counter()
    if not text:
        return text
    text = _sub(_JWT, "[jwt]", text, "[jwt]", counts)
    text = _sub(_BEARER, lambda m: f"{m.group(1)} {FILTERED}", text, FILTERED, counts)
    text = _sub(_SECRET_PARAM, lambda m: f"{m.group(1)}***", text, "***", counts)
    text = _sub(_PG_DETAIL, lambda m: f"({m.group(1)})=({FILTERED})", text, FILTERED, counts)
    text = _sub(_EMAIL, "[email]", text, "[email]", counts)
    text = _sub(_PHONE, "[phone]", text, "[phone]", counts)
    text = _scrub_f3(text, counts)
    return _scrub_extended(text, counts, kinds)


def _off(kind: str, kinds: Optional[frozenset]) -> bool:
    return kinds is not None and kind in _SWITCHABLE and kind not in kinds


def _scrub_f3(text: str, counts: Counter) -> str:
    if not _HAS_DIGIT_OR_LINK.search(text):
        return text
    out, pos = [], 0
    for span in patterns.find(text):
        label = _F3_KINDS.get(span.kind)
        if label is None:
            continue
        out.append(text[pos : span.start])
        out.append(label)
        counts[label] += 1
        pos = span.end
    out.append(text[pos:])
    return "".join(out)


def _scrub_extended(text: str, counts: Counter, kinds: Optional[frozenset] = None) -> str:
    """AA-1352: names, addresses, more passport / national id forms (:mod:`pii_extended`), on the kinds that are on."""
    want = [k for k in pii_extended.KINDS if not _off(k, kinds)]
    spans = pii_extended.find(text, want) if want else []
    if not spans:
        return text
    out, pos = [], 0
    for span in spans:
        label = pii_extended.LABELS[span.kind]
        out.append(text[pos : span.start])
        out.append(label)
        counts[label] += 1
        pos = span.end
    out.append(text[pos:])
    return "".join(out)


def _map_strings(value: Any, fn, depth: int = 0) -> Any:
    """``fn`` on every string inside a few-shot message (dicts, lists, tuples); other types unchanged."""
    if depth > 12:
        raise ValueError("few-shot structure nested too deep to scrub")
    if isinstance(value, str):
        return fn(value)
    if isinstance(value, dict):
        return {k: _map_strings(v, fn, depth + 1) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return type(value)(_map_strings(v, fn, depth + 1) for v in value)
    return value


def _scrub_value(value: Any, counts: Counter, depth: int = 0, kinds: Optional[frozenset] = None) -> Any:
    """Strings inside a few-shot message (dicts, lists, tuples) scrubbed; other types unchanged."""
    return _map_strings(value, lambda s: scrub_text(s, counts, kinds), depth)


def _residual(texts: list[str]) -> bool:
    """True when a scrubbed text still holds an e-mail or a ``+`` phone (the self-check of the fail-closed rule)."""
    return any(_EMAIL.search(t) or _PHONE.search(t) for t in texts if t)


def scrub_request(request, kinds: Optional[frozenset] = None):
    """``(scrubbed copy of request, counts per label)``: system prompt, user prompt and few-shot strings. Raises
    whatever the scrub raises (the caller turns it into :class:`FreeTextScrubFailed`). ``kinds``: as
    :func:`scrub_text`."""
    counts: Counter = Counter()
    system = scrub_text(request.system_prompt, counts, kinds)
    user = scrub_text(request.user_prompt, counts, kinds)
    shots = [_scrub_value(s, counts, kinds=kinds) for s in (request.few_shots or [])]
    if _residual([system, user, *(str(s) for s in shots)]):
        raise ValueError("residual e-mail or phone after the scrub")
    return request.model_copy(update={"system_prompt": system, "user_prompt": user, "few_shots": shots}), counts


def scrubbed_hash(request) -> str:
    """sha256 hex of what a scrubbed request sends: its system prompt, user prompt and few-shots (canonical JSON). The
    receipt's ``scrubbed_hash``; a probe recomputes it from the text it expects the model to get."""
    payload = [request.system_prompt or "", request.user_prompt or "", list(request.few_shots or [])]
    text = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _note(scope, receipt: dict) -> None:
    """The receipt on the request's attempt scope (its quality_signal extras), when there is one."""
    extra = getattr(scope, "extra", None)
    if isinstance(extra, dict):
        extra["pii_scrub"] = receipt


def _request_traps(request) -> Counter:
    """Trap labels left in a (scrubbed) request, counted (:func:`pii_fence.traps` on every string it sends)."""
    found: Counter = Counter()

    def look(text: str) -> str:
        found.update(label for _, _, label in pii_fence.traps(text))
        return text
    look(request.system_prompt or "")
    look(request.user_prompt or "")
    for shot in request.few_shots or []:
        _map_strings(shot, look)
    return found


def _fence_redact(request, counts: Counter):
    def fix(text: str) -> str:
        return pii_fence.redact(text, counts)
    return request.model_copy(update={
        "system_prompt": fix(request.system_prompt or "") if request.system_prompt else request.system_prompt,
        "user_prompt": fix(request.user_prompt or ""),
        "few_shots": [_map_strings(s, fix) for s in (request.few_shots or [])],
    })


def _apply_fence(scrubbed, mode: Optional[str]):
    """``(request to send, fence receipt or None, trap counts)`` for the fence ``mode`` (None = no fence)."""
    if mode is None:
        return scrubbed, None, Counter()
    found = _request_traps(scrubbed)
    if not found:
        return scrubbed, {"mode": mode, "status": FENCE_STATUS_CLEAN}, found
    if mode == pii_fence.REDACT:
        fixed: Counter = Counter()
        scrubbed = _fence_redact(scrubbed, fixed)
        return scrubbed, {"mode": mode, "status": FENCE_STATUS_REDACTED, "traps": dict(sorted(fixed.items()))}, found
    return scrubbed, {"mode": mode, "status": FENCE_STATUS_REFUSED, "traps": dict(sorted(found.items()))}, found


def scrub_for_stage(request, scope=None, stage_cfg=None, role: Optional[str] = None,
                    tenant_bound: Optional[bool] = None):
    """The request a free-text stage may send (:func:`is_free_text_stage`, ``stage_cfg`` = the stage's registry row): a
    scrubbed copy, or ``request`` itself (same object) for any other stage. AA-1352: a fenced call (``role`` in the
    fence roles, tenant content: a free-text stage or ``tenant_bound``, default: a customer tenant is bound to the call,
    ``call_log.current_tenant_id``) is scrubbed too, then fenced. Raises
    :class:`FreeTextScrubFailed` (fail closed) when the scrub or the fence cannot run, :class:`PiiFenceRefused` when
    the fence refuses; the receipt goes on ``scope`` either way. Never logs a value."""
    stage = getattr(request, "stage", None)
    free_text = is_free_text_stage(stage, stage_cfg)
    if tenant_bound is None:
        from .call_log import current_tenant_id
        tenant_bound = bool(current_tenant_id())
    try:
        mode = pii_fence.fence_mode(stage, role, free_text or bool(tenant_bound))
        if not free_text and mode is None:
            return request
        kinds = pii_fence.kinds_of(pii_fence.scrub_types())
        scrubbed, counts = scrub_request(request, kinds)
        scrubbed, fence, found = _apply_fence(scrubbed, mode)
        digest = scrubbed_hash(scrubbed)
    except Exception as e:  # noqa: BLE001 — any failure refuses the call (fail closed)
        _note(scope, {"version": VERSION, "status": SCRUB_STATUS_FAILED, "error_type": type(e).__name__})
        logger.warning("llm_free_text_scrub_failed", stage=stage, error_type=type(e).__name__, version=VERSION)
        raise FreeTextScrubFailed(stage, type(e).__name__) from e
    receipt = {"version": VERSION, "status": SCRUB_STATUS_OK, "redacted": dict(sorted(counts.items())),
               "scrubbed_hash": digest}
    if fence is not None:
        receipt["fence"] = fence
    _note(scope, receipt)
    if fence is not None and fence["status"] == FENCE_STATUS_REFUSED:
        logger.warning("llm_pii_fence_refused", stage=stage, role=role, version=VERSION, traps=fence["traps"])
        raise PiiFenceRefused(stage, ", ".join(f"{k} x{v}" for k, v in sorted(found.items())))
    if counts or (fence is not None and fence["status"] == FENCE_STATUS_REDACTED):
        logger.info("llm_free_text_scrubbed", stage=stage, version=VERSION, redacted=receipt["redacted"],
                    fence=fence)
    return scrubbed
