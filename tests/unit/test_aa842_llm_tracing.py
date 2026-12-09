"""AA-842 (S309 pilot) — OpenTelemetry gen_ai spans of the AI gateway (shared/llm_client/tracing.py).

Through the S3 routing world (fake registry and providers, tests/unit/test_aa1002_s3_deployment_routing.World) and an
in-memory span exporter: off by default and for a stage not on the list; one gateway span per logical call with one
child span per provider attempt (a failed deployment, then the one that answered); route events (a skipped rung, the
rung used); the bound job / tour context; a failed call's error type and class; never prompt or reply text; a shadow
linked to its primary; a tracing failure never reaches the call; the exporter is built only in an AWS environment and
signs its requests with SigV4 for X-Ray. No network, no AWS, no paid call; invented names only.
"""
from __future__ import annotations

from unittest.mock import MagicMock

import pytest
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import SpanKind, StatusCode

from shared.llm_client import call_log, tracing, tracing_settings
from shared.llm_client.models import LLMRequest
from tests.unit.test_aa1002_s3_deployment_routing import World, _dep, _org, _route
from shared.llm_client import catalog, vendor_route

PROMPT = "Invented prompt about the Lantern Valley loop"
JOB = "0b7c2d4e-1111-4a2b-9c3d-000000000842"
TOUR = "5e6f7a8b-2222-4c3d-8e9f-000000000842"


@pytest.fixture
def world(monkeypatch):
    hook = vendor_route.circuit_open
    w = World(monkeypatch)
    yield w
    w.reset()
    catalog.invalidate()
    vendor_route.circuit_open = hook


@pytest.fixture(autouse=True)
def no_ledger_writes(monkeypatch):
    """The gateway's background ledger writes go nowhere (no DB in unit tests)."""
    async def record_calls(rows):
        return None
    monkeypatch.setattr(call_log, "record_calls", record_calls)


@pytest.fixture
def spans():
    exporter = InMemorySpanExporter()
    tracing.use_exporter_for_tests(exporter)
    yield exporter
    tracing.use_exporter_for_tests(None)


def _policy(monkeypatch, *, enabled=True, stages=("adhoc_s3",), pct=100):
    values = {tracing_settings.ENABLED: enabled, tracing_settings.STAGES: list(stages),
              tracing_settings.SAMPLE_PCT: pct}
    monkeypatch.setattr(tracing_settings, "_read", lambda key: values[key])


def _two_deployments(world):
    world.conns["bedrock-llm-org"] = _org()
    world.deps.append(_dep("sonnet-5-5", "bedrock-llm-org", "us.anthropic.claude-sonnet-5-5", 20))
    world.reset()


def _gateway(spans):
    return [s for s in spans.get_finished_spans() if s.name.startswith("llm_gateway ")]


def _attempts(spans):
    return sorted([s for s in spans.get_finished_spans() if s.name.startswith("chat ")],
                  key=lambda s: s.attributes.get("aa.attempt_no") or 0)


def test_off_by_default_makes_no_span(world, spans, monkeypatch):
    _route(monkeypatch, "sonnet-5-5")
    assert world.generate(stage="adhoc_s3").content == "from acc3"
    assert spans.get_finished_spans() == ()


def test_a_stage_not_on_the_list_or_a_zero_share_makes_no_span(world, spans, monkeypatch):
    _route(monkeypatch, "sonnet-5-5")
    _policy(monkeypatch, stages=("s1_*", "ops_assist"))
    world.generate(stage="adhoc_s3")
    _policy(monkeypatch, pct=0)
    world.generate(stage="adhoc_s3")
    assert spans.get_finished_spans() == ()


def test_one_gateway_span_with_one_child_per_attempt(world, spans, monkeypatch):
    _two_deployments(world)
    world.fail = {"acc3": RuntimeError("invented acc3 outage")}
    _route(monkeypatch, "sonnet-5-5")
    _policy(monkeypatch)
    resp = world.generate(stage="adhoc_s3", system_prompt=PROMPT)
    assert resp.content == "from bedrock-llm-org"

    (gw,) = _gateway(spans)
    a1, a2 = _attempts(spans)
    assert gw.kind == SpanKind.INTERNAL and gw.name == "llm_gateway adhoc_s3"
    a = gw.attributes
    assert a["gen_ai.operation.name"] == "chat" and a["aa.stage"] == "adhoc_s3" and a["aa.role"] == "writer"
    assert list(a["aa.route"]) == ["sonnet-5-5"] and a["aa.status"] == "ok"
    assert a["aa.route_trace"] == resp.route_trace and a["aa.attempts"] == 2
    assert a["gen_ai.response.model"] == resp.model_used and a["gen_ai.provider.name"] == "aws.bedrock"
    assert a["aa.connection"] == "bedrock-llm-org"
    assert a["gen_ai.usage.input_tokens"] == 10 and a["gen_ai.usage.output_tokens"] == 5

    for child in (a1, a2):
        assert child.kind == SpanKind.CLIENT and child.name == "chat sonnet-5-5"
        assert child.parent.span_id == gw.context.span_id and child.context.trace_id == gw.context.trace_id
        assert child.attributes["aa.route_trace"] == resp.route_trace
        assert child.attributes["aa.route_position"] == 0
    assert (a1.attributes["aa.attempt_no"], a1.attributes["aa.connection"]) == (1, "acc3")
    assert a1.status.status_code == StatusCode.ERROR and a1.attributes["error.type"] == "RuntimeError"
    assert a1.attributes["aa.status"] == "error" and a1.attributes["aa.error_class"]
    assert (a2.attributes["aa.attempt_no"], a2.attributes["aa.connection"]) == (2, "bedrock-llm-org")
    assert a2.attributes["aa.status"] == "ok" and a2.attributes["aa.latency_ms"] >= 0
    assert a2.attributes["aa.deployment_wire_id"] == "us.anthropic.claude-sonnet-5-5"


def test_the_route_reads_in_order_and_a_skipped_rung_has_no_attempt(world, spans, monkeypatch):
    _route(monkeypatch, "opus-9-9", "sonnet-5-5")
    _policy(monkeypatch)
    resp = world.generate(stage="adhoc_s3")
    assert resp.fallback_used is True
    (gw,) = _gateway(spans)
    assert list(gw.attributes["aa.route"]) == ["opus-9-9", "sonnet-5-5"]
    assert gw.attributes["aa.fallback_used"] is True and gw.attributes["aa.route_position"] == 1
    assert [a.attributes["aa.route_position"] for a in _attempts(spans)] == [1]       # position 0 was skipped


def test_a_rung_deferred_behind_an_open_circuit_is_on_the_span(world, spans, monkeypatch):
    _route(monkeypatch, "sonnet-5-5")
    _policy(monkeypatch)
    real = tracing.end_gateway

    def with_skips(span, *, resp=None, **kw):
        if resp is not None:
            resp.route_skips = [{"model": "opus-9-9", "connection": "acc3", "reason": "circuit_open:access_denied",
                                 "position": 0}]
        return real(span, resp=resp, **kw)
    monkeypatch.setattr(tracing, "end_gateway", with_skips)
    world.generate(stage="adhoc_s3")
    (gw,) = _gateway(spans)
    assert list(gw.attributes["aa.route_skips"]) == ["opus-9-9@acc3:circuit_open:access_denied"]


def test_the_bound_job_and_tour_are_on_the_span(world, spans, monkeypatch):
    _route(monkeypatch, "sonnet-5-5")
    _policy(monkeypatch)
    with call_log.bind_job(JOB), call_log.bind_attribution(tour_id=TOUR):
        world.generate(stage="adhoc_s3")
    (gw,) = _gateway(spans)
    assert gw.attributes["aa.job_id"] == JOB and gw.attributes["gen_ai.conversation.id"] == JOB
    assert gw.attributes["aa.tour_id"] == TOUR


def test_a_failed_call_ends_its_span_with_the_error_type_and_class(world, spans, monkeypatch):
    world.fail = {"acc3": RuntimeError("invented acc3 outage")}
    _route(monkeypatch, "sonnet-5-5")
    _policy(monkeypatch)
    with pytest.raises(Exception) as raised:
        world.generate(stage="adhoc_s3")
    (gw,) = _gateway(spans)
    assert gw.status.status_code == StatusCode.ERROR
    assert gw.attributes["error.type"] == raised.value.__class__.__name__ and gw.attributes["aa.status"]
    assert len(_attempts(spans)) == 1


def test_no_prompt_or_reply_text_and_no_error_message_in_any_span(world, spans, monkeypatch):
    _two_deployments(world)
    world.fail = {"acc3": RuntimeError("invented outage quoting " + PROMPT)}
    _route(monkeypatch, "sonnet-5-5")
    _policy(monkeypatch)
    resp = world.generate(stage="adhoc_s3", system_prompt=PROMPT, user_prompt=PROMPT)
    texts = []
    for s in spans.get_finished_spans():
        texts += [str(v) for v in s.attributes.values()]
        texts += [str(v) for e in s.events for v in e.attributes.values()]
    joined = " ".join(texts)
    assert "Lantern Valley" not in joined and resp.content not in joined and "outage" not in joined


class _InlineThread:
    """threading.Thread that runs its target at start(), so the shadow is observed without waiting."""

    def __init__(self, target=None, args=(), kwargs=None, daemon=None):
        self._run = lambda: target(*args, **(kwargs or {}))

    def start(self):
        self._run()


def _shadow_cfg():
    from shared.llm_client.role_config import StageConfig
    return StageConfig(stage="adhoc_s3", role="judge", provider="claude", model_id="sonnet-5-5",
                       account_route="acc3", fallback_model_ids=(), shadow_model_id="sonnet-5-5")


def test_a_shadow_is_its_own_span_linked_to_the_primary(world, spans, monkeypatch):
    from shared.llm_client import client as client_mod
    _policy(monkeypatch)
    monkeypatch.setattr("shared.llm_client.shadow.record_shadow_sync", lambda **kw: None)
    monkeypatch.setattr(client_mod.threading, "Thread", _InlineThread)
    request = LLMRequest(system_prompt="s", user_prompt="u", stage="adhoc_s3")
    primary = tracing.start_gateway(request)
    token = tracing.activate(primary)
    try:
        world.client._start_shadow(request, _shadow_cfg(), MagicMock(), "acc3")
    finally:
        tracing.deactivate(token)
        tracing.end_span(primary)
    (sh,) = [s for s in _gateway(spans) if s.attributes.get("aa.shadow")]
    assert sh.parent is None and [lk.context.span_id for lk in sh.links] == [primary.get_span_context().span_id]
    (attempt,) = _attempts(spans)
    assert attempt.parent.span_id == sh.context.span_id and attempt.attributes["aa.shadow"] is True
    assert tracing._SHADOW_LINKS == {}


def test_a_shadow_of_an_untraced_call_makes_no_span(world, spans, monkeypatch):
    from shared.llm_client import client as client_mod
    _policy(monkeypatch)
    monkeypatch.setattr("shared.llm_client.shadow.record_shadow_sync", lambda **kw: None)
    monkeypatch.setattr(client_mod.threading, "Thread", _InlineThread)
    world.client._start_shadow(LLMRequest(system_prompt="s", user_prompt="u", stage="adhoc_s3"), _shadow_cfg(),
                               MagicMock(), "acc3")
    assert spans.get_finished_spans() == ()


def test_the_gateway_is_instrumented_once():
    from shared.llm_client import LLMClient
    before = LLMClient.generate
    tracing.instrument(LLMClient)
    assert LLMClient.generate is before and LLMClient._aa_tracing_instrumented is True
    for name in ("generate", "_attempt", "_start_shadow", "_run_shadow"):
        assert getattr(LLMClient, name).__wrapped__.__qualname__ == f"LLMClient.{name}"


def test_a_tracing_failure_never_reaches_the_call(world, spans, monkeypatch):
    _route(monkeypatch, "sonnet-5-5")
    _policy(monkeypatch)
    broken = MagicMock()
    broken.start_span.side_effect = RuntimeError("invented tracer fault")
    monkeypatch.setattr(tracing, "_test_tracer", broken)
    assert world.generate(stage="adhoc_s3").content == "from acc3"

    def unreadable(key):
        raise RuntimeError("invented settings fault")
    monkeypatch.setattr(tracing_settings, "_read", unreadable)
    assert world.generate(stage="adhoc_s3").content == "from acc3"


def test_an_attempt_without_a_traced_call_makes_no_span(spans):
    assert tracing.start_attempt(model="m", connection_key="c", wire_id=None, provider="bedrock", attempt_no=1,
                                 position=0, route_trace=None) is None
    tracing.annotate(role="writer")
    assert spans.get_finished_spans() == ()


@pytest.mark.parametrize("pct,draw,sampled", [(100, 0.999, True), (0, 0.0, False), (25, 0.2, True),
                                               (25, 0.3, False)])
def test_the_share_is_decided_once_per_call(monkeypatch, pct, draw, sampled):
    monkeypatch.setattr(tracing.random, "random", lambda: draw)
    assert tracing._sampled(pct) is sampled


@pytest.mark.parametrize("label,name", [("bedrock", "aws.bedrock"), ("bedrock-satellite", "aws.bedrock"),
                                        ("anthropic", "anthropic"), ("openai", "openai"),
                                        ("azure_openai", "azure.ai.openai"), (None, None)])
def test_provider_names_follow_the_gen_ai_conventions(label, name):
    assert tracing.provider_name(label) == name


# ── the exporter ────────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("env", ["", "local", "test"])
def test_no_exporter_outside_the_aws_environments(monkeypatch, env):
    monkeypatch.setenv("ENVIRONMENT", env)
    monkeypatch.setenv("AWS_REGION", "us-west-1")
    assert tracing._build_tracer() is None


def test_no_exporter_without_a_region(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "dev")
    monkeypatch.delenv("AWS_REGION", raising=False)
    monkeypatch.delenv("AWS_DEFAULT_REGION", raising=False)
    assert tracing._build_tracer() is None


def test_the_dev_exporter_targets_the_region_endpoint_and_the_span_log_group(monkeypatch):
    from opentelemetry.exporter.otlp.proto.http import trace_exporter
    seen = {}
    real = trace_exporter.OTLPSpanExporter

    def capture(**kw):
        seen.update(kw)
        return real(**kw)
    monkeypatch.setattr(trace_exporter, "OTLPSpanExporter", capture)
    monkeypatch.setattr("boto3.Session", MagicMock())
    monkeypatch.setenv("ENVIRONMENT", "dev")
    monkeypatch.setenv("AWS_REGION", "us-west-1")
    assert tracing._build_tracer() is not None
    assert seen["endpoint"] == "https://xray.us-west-1.amazonaws.com/v1/traces"
    assert seen["headers"]["x-aws-log-group"] == "/ecs/aa-cis-dev/llm-spans"
    assert seen["headers"]["x-aws-log-stream"]
    assert isinstance(seen["session"].auth, tracing._SigV4Auth)


def test_the_sigv4_hook_signs_the_body_and_the_log_group_headers(monkeypatch):
    import requests
    from botocore.credentials import Credentials
    session = MagicMock()
    session.get_credentials.return_value = Credentials("invented-access-id", "invented-signing-value", "tok")
    monkeypatch.setattr("boto3.Session", lambda: session)
    auth = tracing._SigV4Auth("us-west-1")
    req = requests.Request("POST", "https://xray.us-west-1.amazonaws.com/v1/traces", data=b"\x0a\x01\x02",
                           headers={"Content-Type": "application/x-protobuf", "x-aws-log-group": "/ecs/x/llm-spans",
                                    "x-aws-log-stream": "cis-worker"}, auth=auth).prepare()
    authz = req.headers["Authorization"]
    assert authz.startswith("AWS4-HMAC-SHA256 Credential=invented-access-id/")
    assert "/us-west-1/xray/aws4_request" in authz
    assert "x-aws-log-group" in authz and "content-type" in authz
    assert req.headers["X-Amz-Security-Token"] == "tok" and req.headers["X-Amz-Date"]


def test_the_sigv4_hook_refuses_without_credentials(monkeypatch):
    import requests
    session = MagicMock()
    session.get_credentials.return_value = None
    monkeypatch.setattr("boto3.Session", lambda: session)
    with pytest.raises(RuntimeError, match="no AWS credentials"):
        requests.Request("POST", "https://xray.us-west-1.amazonaws.com/v1/traces", data=b"x",
                         auth=tracing._SigV4Auth("us-west-1")).prepare()
