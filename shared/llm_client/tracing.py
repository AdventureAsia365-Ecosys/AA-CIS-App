"""AA-842 (S309 pilot) — OpenTelemetry gen_ai spans of the AI gateway, metadata only, exported to AWS X-Ray.

What is traced (the switches are settings, ``tracing_settings``; everything is off by default):

- one **gateway span** per logical call (``LLMClient.generate``), named ``llm_gateway <stage>``: the stage, role,
  bound job / job kind / tenant / tour / content piece / eval run, the route trace id (``quality_signal.route_trace``
  on every ``shared.llm_call_log`` row of the call, the join key), and at the end the answering model, provider,
  connection, route position, fallback, tokens, cost and stop reason, or the error type and class;
- one **attempt span** per provider attempt (``LLMClient._attempt``), a child named ``chat <model>`` (OTel gen_ai
  client span): model, provider, connection, deployment wire id, attempt number, route position, truncation retry,
  latency, tokens, cost, stop reason, provider request id, or the outcome class of a failed attempt (the structured
  fallback reason ``llm_call_log`` keeps only as a 0 USD row);
- the route on the gateway span (``aa.route``: the stage's models in order) and the rungs deferred behind an open
  circuit (``aa.route_skips``), so a fallback chain reads in order: a route position with no attempt span was skipped;
- a **shadow span** (the A/B shadow runs on a plain thread): its own root, linked to the primary gateway span.

How it hooks in: :func:`instrument` wraps ``LLMClient.generate``, ``_attempt``, ``_start_shadow`` and ``_run_shadow``
once, at package import (``shared/llm_client/__init__.py``). ``client.py`` itself is unchanged: the wrappers read the
attempt scope (``client._ATTEMPT_SCOPE``) and the reply, and call the originals as they are; when the call is not
traced they only forward.

Never prompt or reply text, never an error message (it may quote the request): only types, classes, ids, counts.

How it is exported, and why so: an in-process ``BatchSpanProcessor`` (a background thread; the call never waits) and
the OTLP/HTTP span exporter of the OpenTelemetry SDK, signed with SigV4 (``xray`` service, the task role's credentials
through boto3), to the X-Ray OTLP endpoint of the region, with the ``x-aws-log-group`` / ``x-aws-log-stream`` headers:
the spans land in the CIS span log group (``/ecs/aa-cis-<env>/llm-spans``, AA-CIS-Infra, its own retention), so no
collector sidecar, no ADOT distro and no account-wide Transaction Search change is needed. A private
``TracerProvider`` (never the global one): Sentry and the Anthropic SDK see no provider, so nothing else starts
tracing or propagating trace headers because of this module.

Outside the AWS environments (``ENVIRONMENT`` local / test / unset) nothing is exported whatever the settings say.
Every function here is an observer: it never raises into a call and costs one settings snapshot read when off.
Tests install an in-memory exporter with :func:`use_exporter_for_tests`.
"""
from __future__ import annotations

import functools
import os
import random
import threading
from contextvars import ContextVar
from typing import Any, Optional

import structlog

from . import tracing_settings

logger = structlog.get_logger(__name__)

TRACER_NAME = "aa.cis.llm_gateway"
# The environments whose processes export (ENVIRONMENT of the ECS task definitions). A technical constant: where AWS
# is, not a policy value.
EXPORT_ENVIRONMENTS = frozenset({"dev", "staging", "prod"})
# Attribute names of the OTel gen_ai semantic conventions (development status), written out rather than imported from
# the incubating module, whose names move between releases.
OPERATION = "gen_ai.operation.name"
PROVIDER = "gen_ai.provider.name"
REQUEST_MODEL = "gen_ai.request.model"
REQUEST_MAX_TOKENS = "gen_ai.request.max_tokens"
RESPONSE_MODEL = "gen_ai.response.model"
RESPONSE_ID = "gen_ai.response.id"
FINISH_REASONS = "gen_ai.response.finish_reasons"
INPUT_TOKENS = "gen_ai.usage.input_tokens"
OUTPUT_TOKENS = "gen_ai.usage.output_tokens"
CONVERSATION_ID = "gen_ai.conversation.id"
ERROR_TYPE = "error.type"

# Our gateway span of the current call. Kept apart from the OpenTelemetry context on purpose: nothing else (the
# Anthropic SDK, Sentry) sees it as the current span, so no other library parents or propagates on it.
_CURRENT: ContextVar[Optional[Any]] = ContextVar("aa_llm_gateway_span", default=None)

_lock = threading.Lock()
_UNSET = object()
_tracer: Any = _UNSET          # the process tracer once built; None = this process does not export
_test_tracer: Any = None
_warned: set = set()


def _warn_once(event: str, **kw) -> None:
    if event not in _warned:
        _warned.add(event)
        logger.warning(event, **kw)


def span_log_group(environment: str) -> str:
    """The CIS span log group of ``environment`` (created by AA-CIS-Infra, never by X-Ray)."""
    return f"/ecs/aa-cis-{environment}/llm-spans"


def traces_endpoint(region: str) -> str:
    return f"https://xray.{region}.amazonaws.com/v1/traces"


def provider_name(provider: Optional[str]) -> Optional[str]:
    """The gen_ai provider name of a gateway provider label (``LLMResponse.provider`` / the attempt's provider)."""
    if not provider:
        return None
    p = provider.lower()
    if p.startswith("bedrock"):
        return "aws.bedrock"
    if p == "azure_openai":
        return "azure.ai.openai"
    return p


def _process_service() -> str:
    try:
        from shared import log_config
        return getattr(log_config, "_process_service", None) or "cis"
    except Exception:  # noqa: BLE001
        return "cis"


class _SigV4Auth:
    """A ``requests`` auth hook that signs each OTLP request (body included) with SigV4 for the ``xray`` service,
    with the current credentials of the default boto3 chain (the ECS task role; refreshed by botocore)."""

    def __init__(self, region: str):
        import boto3
        self._region = region
        self._session = boto3.Session()

    def __call__(self, r):
        from botocore.auth import SigV4Auth
        from botocore.awsrequest import AWSRequest
        creds = self._session.get_credentials()
        if creds is None:
            raise RuntimeError("no AWS credentials for the span export")
        frozen = creds.get_frozen_credentials()
        headers = {k: v for k, v in r.headers.items() if k.lower() in (
            "content-type", "content-encoding", "x-aws-log-group", "x-aws-log-stream")}
        aws = AWSRequest(method=r.method, url=r.url, data=r.body, headers=headers)
        SigV4Auth(frozen, "xray", self._region).add_auth(aws)
        for k, v in aws.headers.items():
            r.headers[k] = v
        return r


def _build_tracer() -> Any:
    """The process tracer: a private TracerProvider with a BatchSpanProcessor and the signed OTLP exporter, or None
    when this process must not export (not an AWS environment, no region, the SDK missing)."""
    environment = (os.getenv("ENVIRONMENT") or "").lower()
    if environment not in EXPORT_ENVIRONMENTS:
        return None
    region = os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION")
    if not region:
        _warn_once("llm_tracing_no_region")
        return None
    try:
        import requests
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor

        from shared.sentry_init import release
    except Exception as e:  # noqa: BLE001 — a missing package turns tracing off, never the call
        _warn_once("llm_tracing_sdk_missing", error=str(e)[:200])
        return None
    service = _process_service()
    session = requests.Session()
    session.auth = _SigV4Auth(region)
    exporter = OTLPSpanExporter(
        endpoint=traces_endpoint(region), session=session,
        headers={"x-aws-log-group": span_log_group(environment), "x-aws-log-stream": service})
    provider = TracerProvider(resource=Resource.create({
        "service.name": service, "service.namespace": "aa-cis", "service.version": release(),
        "deployment.environment.name": environment}))
    provider.add_span_processor(BatchSpanProcessor(exporter))
    logger.info("llm_tracing_exporter_ready", service=service, log_group=span_log_group(environment))
    return provider.get_tracer(TRACER_NAME)


def _get_tracer() -> Any:
    global _tracer
    if _test_tracer is not None:
        return _test_tracer
    if _tracer is _UNSET:
        with _lock:
            if _tracer is _UNSET:
                try:
                    _tracer = _build_tracer()
                except Exception as e:  # noqa: BLE001
                    _warn_once("llm_tracing_setup_failed", error=str(e)[:200])
                    _tracer = None
    return _tracer


def use_exporter_for_tests(exporter) -> Any:
    """Tests: send every span to ``exporter`` synchronously (``None`` = back to the normal process tracer). Returns
    the provider (or None)."""
    global _test_tracer
    if exporter is None:
        _test_tracer = None
        return None
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    _test_tracer = provider.get_tracer(TRACER_NAME)
    return provider


def _sampled(pct: float) -> bool:
    return pct >= 100.0 or (pct > 0.0 and random.random() * 100.0 < pct)


def _set(span, attrs: dict) -> None:
    """Set the attributes that have a value (OTel takes str / bool / int / float or a list of one of them)."""
    for k, v in attrs.items():
        if v is None or v == "":
            continue
        if not isinstance(v, (str, bool, int, float, list, tuple)):
            v = str(v)
        span.set_attribute(k, v)


def _bound_context() -> dict:
    """The business context bound to this call (job, kind, tenant, tour, content piece, eval run). Ids only."""
    from .call_log import current_attribution, current_job_id, current_tenant_id, eval_label
    out: dict = {"aa.job_id": current_job_id(), "aa.tenant_id": current_tenant_id()}
    attribution = current_attribution() or {}
    out["aa.tour_id"] = attribution.get("tour_id")
    out["aa.content_piece_id"] = attribution.get("content_piece_id")
    label = eval_label()
    if label:
        out["aa.eval_run"] = label[1]
    try:
        import structlog.contextvars as scv
        out["aa.job_kind"] = scv.get_contextvars().get("job_kind")
    except Exception:  # noqa: BLE001
        pass
    if out["aa.job_id"]:
        out[CONVERSATION_ID] = str(out["aa.job_id"])
    return {k: (str(v) if v is not None and not isinstance(v, str) else v) for k, v in out.items()}


# ── the gateway span (one per logical call) ─────────────────────────────────────────────────────────────────────────


def start_gateway(request, *, shadow_of: Any = None) -> Any:
    """The gateway span of ``request`` when tracing is on for its stage and the call is sampled, else None.
    ``shadow_of``: the span context of the primary call a shadow belongs to (a link; a shadow is never sampled on its
    own: it is traced exactly when its primary was)."""
    try:
        stage = getattr(request, "stage", None)
        if shadow_of is None:
            policy = tracing_settings.policy()
            if not policy.allows(stage) or not _sampled(policy.sample_pct):
                return None
        tracer = _get_tracer()
        if tracer is None:
            return None
        from opentelemetry import trace
        from opentelemetry.trace import Link, SpanKind
        parent = _CURRENT.get()
        context = trace.set_span_in_context(parent) if parent is not None and shadow_of is None else None
        span = tracer.start_span(
            f"llm_gateway {stage or 'unstaged'}", kind=SpanKind.INTERNAL, context=context,
            links=[Link(shadow_of)] if shadow_of is not None else None)
        _set(span, {OPERATION: "chat", "aa.stage": stage, "aa.shadow": shadow_of is not None or None,
                    "aa.model_tier": getattr(request, "model_tier", None),
                    REQUEST_MAX_TOKENS: getattr(request, "max_tokens", None),
                    "aa.structured": bool(getattr(request, "json_schema", None)), **_bound_context()})
        return span
    except Exception as e:  # noqa: BLE001 — never into the call
        _warn_once("llm_tracing_span_failed", error=str(e)[:200])
        return None


def activate(span) -> Any:
    """Make ``span`` the gateway span of this context (attempt spans attach to it). A token for
    :func:`deactivate`; None when there is no span."""
    return _CURRENT.set(span) if span is not None else None


def deactivate(token) -> None:
    if token is not None:
        _CURRENT.reset(token)


def current_span_context() -> Any:
    """The span context of the current gateway span (for a shadow's link), or None."""
    span = _CURRENT.get()
    try:
        return span.get_span_context() if span is not None else None
    except Exception:  # noqa: BLE001
        return None


def annotate(**attrs) -> None:
    """Add ``aa.<name>`` attributes to the current gateway span (no-op without one)."""
    span = _CURRENT.get()
    if span is None:
        return
    try:
        _set(span, {f"aa.{k}": v for k, v in attrs.items()})
    except Exception:  # noqa: BLE001
        pass


def _response_attrs(resp) -> dict:
    g = lambda name: getattr(resp, name, None)  # noqa: E731
    out = {
        RESPONSE_MODEL: g("model_used"), PROVIDER: provider_name(g("provider")),
        INPUT_TOKENS: g("input_tokens"), OUTPUT_TOKENS: g("output_tokens"),
        FINISH_REASONS: [g("stop_reason")] if g("stop_reason") else None,
        RESPONSE_ID: g("request_id"),
        "aa.cost_usd": g("cost_usd"), "aa.cache_read_tokens": g("cache_read_tokens"),
        "aa.cache_write_tokens": g("cache_write_tokens"), "aa.reasoning_tokens": g("reasoning_tokens"),
        "aa.connection": g("connection_key") or g("satellite_account"),
        "aa.deployment_wire_id": g("deployment_wire_id"), "aa.provider_requests": g("provider_requests"),
        "aa.effort": g("effort"), "aa.prompt_version": g("prompt_version"),
    }
    return {k: v for k, v in out.items() if isinstance(v, (str, bool, int, float, list))}


def end_gateway(span, *, resp=None, error: Optional[BaseException] = None,
                outcome: Optional[tuple] = None) -> None:
    """End the gateway span with the answer, or with the error type and its (status, error_class)."""
    if span is None:
        return
    try:
        if error is None:
            attrs = _response_attrs(resp)
            g = lambda name: getattr(resp, name, None)  # noqa: E731
            skips = [f"{x.get('model')}@{x.get('connection')}:{x.get('reason')}" for x in (g("route_skips") or [])
                     if isinstance(x, dict)]
            if skips:
                attrs["aa.route_skips"] = skips
            for k, v in {"aa.fallback_used": g("fallback_used"), "aa.route_position": g("route_position"),
                         "aa.route_trace": g("route_trace"), "aa.attempts": g("attempt_no"),
                         "aa.truncation_retry": g("truncation_retry_max_tokens") is not None or None,
                         "aa.status": "ok"}.items():
                if isinstance(v, (str, bool, int, float)):
                    attrs[k] = v
            _set(span, attrs)
        else:
            _fail(span, error, outcome)
        span.end()
    except Exception as e:  # noqa: BLE001
        _warn_once("llm_tracing_end_failed", error=str(e)[:200])


def _fail(span, error: BaseException, outcome: Optional[tuple]) -> None:
    from opentelemetry.trace import Status, StatusCode
    status, error_class = outcome if outcome else (None, None)
    _set(span, {ERROR_TYPE: type(error).__name__, "aa.status": status, "aa.error_class": error_class})
    span.set_status(Status(StatusCode.ERROR))


# ── attempt spans (one per provider attempt) ────────────────────────────────────────────────────────────────────────


def start_attempt(*, model: str, connection_key: Optional[str], wire_id: Optional[str], provider: Optional[str],
                  attempt_no: Optional[int], position: Optional[int], route_trace: Optional[str],
                  shadow: bool = False, truncation_retry: bool = False) -> Any:
    """A child span of the current gateway span for one provider attempt; None when the call is not traced."""
    parent = _CURRENT.get()
    if parent is None:
        return None
    try:
        tracer = _get_tracer()
        if tracer is None:
            return None
        from opentelemetry import trace
        from opentelemetry.trace import SpanKind
        span = tracer.start_span(f"chat {model}", kind=SpanKind.CLIENT, context=trace.set_span_in_context(parent))
        _set(span, {OPERATION: "chat", REQUEST_MODEL: model, PROVIDER: provider_name(provider),
                    "aa.connection": connection_key, "aa.deployment_wire_id": wire_id, "aa.attempt_no": attempt_no,
                    "aa.route_position": position, "aa.route_trace": route_trace, "aa.shadow": shadow or None,
                    "aa.truncation_retry": truncation_retry or None})
        return span
    except Exception as e:  # noqa: BLE001
        _warn_once("llm_tracing_attempt_failed", error=str(e)[:200])
        return None


def end_attempt(span, *, resp=None, error: Optional[BaseException] = None, outcome: Optional[tuple] = None,
                latency_ms: Optional[int] = None) -> None:
    if span is None:
        return
    try:
        _set(span, {"aa.latency_ms": latency_ms})
        if error is None:
            _set(span, {**_response_attrs(resp), "aa.status": "ok"})
        else:
            _fail(span, error, outcome)
        span.end()
    except Exception as e:  # noqa: BLE001
        _warn_once("llm_tracing_end_failed", error=str(e)[:200])


def end_span(span) -> None:
    """End a span whose outcome its children carry (the shadow's gateway span)."""
    if span is None:
        return
    try:
        span.end()
    except Exception as e:  # noqa: BLE001
        _warn_once("llm_tracing_end_failed", error=str(e)[:200])


# ── instrumentation of LLMClient (installed once by shared/llm_client/__init__.py) ─────────────────────────────────


def _outcome(exc: BaseException) -> Optional[tuple]:
    """The (status, error_class) a failed span carries: 'billed_unusable' when the provider billed a reply the gateway
    could not use, else the ledger's ``attempt_outcome``. Never raises (None)."""
    try:
        from .client import UnusableReply, _billed_usage_of, attempt_outcome
        if _billed_usage_of(exc) or isinstance(exc, UnusableReply):
            return "billed_unusable", "unusable"
        return attempt_outcome(exc)
    except Exception:  # noqa: BLE001 — a span label never breaks a call
        return None


def _route_of(request) -> Optional[list]:
    """The models the call will try, in order (the explicit model tier, else the stage's route). Never raises."""
    try:
        if getattr(request, "model_tier", None):
            return [request.model_tier]
        from . import client as client_mod             # the gateway's own binding (20 s cache, the same read)
        cfg = client_mod.get_stage_config_sync(request.stage) if request.stage else None
        return [cfg.model_id, *cfg.fallback_model_ids] if cfg is not None else None
    except Exception:  # noqa: BLE001
        return None


def traced_generate(original, client, request):
    """``LLMClient.generate`` under the call's gateway span (only forwards when the call is not traced)."""
    span = start_gateway(request)
    if span is None:
        return original(client, request)
    token = activate(span)
    annotate(route=_route_of(request))
    try:
        resp = original(client, request)
    except BaseException as e:
        end_gateway(span, error=e, outcome=_outcome(e))
        raise
    finally:
        deactivate(token)
    end_gateway(span, resp=resp)
    return resp


def traced_attempt(original, client, request, call, *args, **kw):
    """``LLMClient._attempt`` with one child span around the provider call (the attempt number, route position and
    route trace are read from the attempt scope once the original has numbered the attempt)."""
    gateway = _CURRENT.get()
    if gateway is None:
        return original(client, request, call, *args, **kw)
    from . import client as client_mod
    holder: dict = {}

    def attempt():
        scope = client_mod._ATTEMPT_SCOPE.get()
        if scope is not None:
            annotate(role=scope.role, route_trace=scope.trace_id)
        holder["span"] = start_attempt(
            model=kw.get("model"), connection_key=kw.get("connection_key"), wire_id=kw.get("wire_id"),
            provider=kw.get("provider"), attempt_no=scope.attempts if scope is not None else None,
            position=scope.position if scope is not None else None,
            route_trace=scope.trace_id if scope is not None else None,
            shadow=bool(scope is not None and scope.extra.get("shadow")),
            truncation_retry=bool(scope is not None and scope.retry_of is not None))
        return call()

    try:
        resp = original(client, request, attempt, *args, **kw)
    except Exception as e:
        end_attempt(holder.get("span"), error=e, outcome=_outcome(e))
        raise
    end_attempt(holder.get("span"), resp=resp, latency_ms=getattr(resp, "latency_ms", None))
    return resp


# id(primary reply) -> the primary's span context, handed from the calling thread to the shadow's thread.
_SHADOW_LINKS: dict = {}
_SHADOW_LINKS_MAX = 1000  # technical-constant: bounds a hand-off map a shadow thread that never ran could grow


def traced_start_shadow(original, client, request, cfg, primary, *args, **kw):
    link = current_span_context()
    if link is not None:
        with _lock:
            if len(_SHADOW_LINKS) >= _SHADOW_LINKS_MAX:
                _SHADOW_LINKS.clear()
            _SHADOW_LINKS[id(primary)] = link
    return original(client, request, cfg, primary, *args, **kw)


def traced_run_shadow(original, client, request, cfg, primary, *args, **kw):
    """The shadow's own gateway span, linked to its primary; traced exactly when the primary was."""
    with _lock:
        link = _SHADOW_LINKS.pop(id(primary), None)
    span = start_gateway(request, shadow_of=link) if link is not None else None
    token = activate(span)
    try:
        return original(client, request, cfg, primary, *args, **kw)
    finally:
        deactivate(token)
        end_span(span)


_HOOKS = {"generate": traced_generate, "_attempt": traced_attempt, "_start_shadow": traced_start_shadow,
          "_run_shadow": traced_run_shadow}


def _wrap(original, hook):
    @functools.wraps(original)
    def wrapper(self, *args, **kw):
        return hook(original, self, *args, **kw)
    return wrapper


def instrument(cls) -> None:
    """Wrap the gateway methods of ``cls`` once (idempotent)."""
    if getattr(cls, "_aa_tracing_instrumented", False):
        return
    for name, hook in _HOOKS.items():
        setattr(cls, name, _wrap(getattr(cls, name), hook))
    cls._aa_tracing_instrumented = True
