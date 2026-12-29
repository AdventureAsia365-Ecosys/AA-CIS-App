"""AA-1300 — GET /admin/overview/status?part=now|trends|reference reads and answers only what one tab of the Ecosystem status page
shows; without ``part`` the answer is the whole build; the verdict of ``now`` is the verdict of the whole build. No DB,
no AWS: every reader is a stub that records its call. Invented values only."""
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest

from api.services import ops_status
from api.services.ops_status import acks, anomaly, external, forecast, pipelines, sections, slo, verdict

NOW = datetime(2026, 11, 23, 6, 0, tzinfo=timezone.utc)
T = NOW.isoformat()
_SECRET = "zz1300-secret"
WHOLE_KEYS = {"generated_at", "environment", "range", "previous", "buckets", "verdict", "thresholds", "sections",
              "sources", "pipelines", "acks", "viewer"}
PART_KEYS = {"generated_at", "environment", "range", "previous", "buckets", "thresholds", "sections", "sources",
             "viewer"}
ALL_READS = {"signals", "cards", "activity", "health", "runtimes", "resources", "jobs", "ai", "cost", "events",
             "delivery", "changes", "forecast", "anomaly", "slo", "external", "acks", "ack_trail", "pipelines"}
EVENTS = [
    {"id": "zz-alarm", "kind": "alarm", "lane": "alarm", "open": True, "severity": "sev2", "app": "cis",
     "text": "Alarm: zz1300", "t": T},
    {"id": "zz-deploy", "kind": "deploy", "lane": "deploy", "severity": "info", "app": "cis", "text": "Deploy zz1300",
     "t": T},
]
DATA = {
    "runtimes": {"slo_pct": 99.5, "rows": [{"kind": "ecs_service", "subject": "zz-api", "app": "cis", "state": "ok"}]},
    "resources": {"tiles": [{"id": "cpu", "label": "Database CPU", "unit": "%", "latest": 93.0, "level": "crit",
                             "warn": 70.0, "crit": 90.0, "dir": "above"}]},
    "jobs": {"queues": [], "deploy_gate": {"safe_to_deploy": True}},
    "ai": {"apps": []},
    "cost": {"month_usd": 1},
    "delivery": {"repos": [], "guards": []},
    "changes": {"rows": [{"id": "zz-c1", "t": T, "type": "deploy", "app": "cis", "title": "zz change"}]},
    "forecast": {"rows": [{"id": "rds_free", "level": "crit", "days_left": 5}]},
    "anomaly": {"rows": [{"app": "cis", "route": "zz-route", "hour": T, "usd": 3, "median_usd_h": 1,
                          "times_median": 3, "threshold_usd": 2}]},
    "slo": {"apps": []},
    "external": {"rows": []},
}


@pytest.fixture
def calls(monkeypatch):
    """Every reader of build_status answers fixed rows and records its name."""
    seen: list[str] = []

    def reader(name, answer):
        async def read(*a, **k):
            seen.append(name)
            return answer
        return read

    async def signals(redis, rng, *, previous=False):
        seen.append("signals_previous" if previous else "signals")
        return {"status": "ok", "as_of": T, "apps": {}}

    monkeypatch.setattr(ops_status, "_signals", signals)
    monkeypatch.setattr(ops_status, "_cards", reader("cards", {}))
    monkeypatch.setattr(ops_status, "_health", reader("health", {}))
    monkeypatch.setattr(ops_status, "_events", reader("events", sections.ok(EVENTS, 300)))
    monkeypatch.setattr(ops_status, "_cost", reader("cost", sections.ok(DATA["cost"], 900)))
    monkeypatch.setattr(ops_status, "_changes", reader("changes", sections.ok(DATA["changes"], 300)))
    monkeypatch.setattr(sections, "activity", reader("activity", {}))
    for name in ("runtimes", "resources", "jobs", "ai", "delivery"):
        monkeypatch.setattr(sections, name, reader(name, sections.ok(DATA[name], 300)))
    for mod, name in ((forecast, "forecast"), (anomaly, "anomaly"), (slo, "slo"), (external, "external")):
        monkeypatch.setattr(mod, "collect", reader(name, sections.ok(DATA[name], 300)))
        if hasattr(mod, "verdict_items"):
            monkeypatch.setattr(mod, "verdict_items", lambda data: [])
    monkeypatch.setattr(pipelines, "collect", reader("pipelines", [{"key": "zz"}]))
    monkeypatch.setattr(acks, "read_in_force", reader("acks", ({}, {})))
    monkeypatch.setattr(acks, "history", reader("ack_trail", [{"id": "zz-trail"}]))
    return seen


async def _build(**kw):
    return await ops_status.build_status(MagicMock(), None, range_key="1h", now=NOW, **kw)


@pytest.mark.asyncio
async def test_without_part_everything_is_read_once_and_answered(calls):
    out = await _build(compare=True)
    assert sorted(calls) == sorted(ALL_READS | {"signals_previous"})
    assert set(out) == WHOLE_KEYS and list(out["sections"]) == list(ops_status.SOURCES)
    assert [s["section"] for s in out["sources"]] == list(ops_status.SOURCES)
    sig = out["sections"]["signals"]
    assert set(sig) == {"status", "as_of", "apps", "refresh_s", "previous", "deploys", "alarm_bands", "annotations"}
    assert [d["text"] for d in sig["deploys"]] == ["Deploy zz1300"]
    assert [b["text"] for b in sig["alarm_bands"]] == ["Alarm: zz1300"]
    assert [a["id"] for a in sig["annotations"]] == ["zz-c1"]
    assert out["acks"]["recent"] == [{"id": "zz-trail"}] and out["acks"]["read_ok"] is True
    assert out["pipelines"] == [{"key": "zz"}]


@pytest.mark.asyncio
async def test_now_skips_cost_changes_pipelines_and_the_previous_period(calls):
    out = await _build(part="now", compare=True)
    assert sorted(calls) == sorted(ALL_READS - {"cost", "changes", "pipelines"})
    assert set(out) == PART_KEYS | {"verdict", "acks"} and out["previous"] is None
    assert set(out["sections"]) == {"signals", "apps", "anomaly", "slo"}
    assert {s["section"] for s in out["sources"]} == set(ops_status.SOURCES) - {"cost", "changes"}
    assert "annotations" not in out["sections"]["signals"]   # not read, so not shown as "no change"


@pytest.mark.asyncio
async def test_trends_reads_the_charts_and_has_no_verdict(calls):
    out = await _build(part="trends", compare=True)
    shown = {"signals", "jobs", "ai", "cost", "changes", "forecast", "slo"}
    assert sorted(calls) == sorted(shown | {"events", "signals_previous"})
    assert set(out) == PART_KEYS and set(out["sections"]) == shown
    assert out["previous"] is not None and "previous" in out["sections"]["signals"]
    sig = out["sections"]["signals"]
    assert sig["deploys"] and sig["alarm_bands"] and sig["annotations"]


@pytest.mark.asyncio
async def test_trends_reads_no_previous_period_without_compare(calls):
    out = await _build(part="trends")
    assert "signals_previous" not in calls and out["previous"] is None


@pytest.mark.asyncio
async def test_reference_reads_what_is_looked_up_and_has_no_verdict(calls):
    out = await _build(part="reference", compare=True)
    shown = {"runtimes", "resources", "events", "delivery", "external"}
    assert sorted(calls) == sorted(shown | {"signals", "pipelines"})
    assert set(out) == PART_KEYS | {"pipelines"} and set(out["sections"]) == shown and out["previous"] is None
    assert {s["section"] for s in out["sources"]} == shown | {"signals"}
    assert out["pipelines"] == [{"key": "zz"}]


@pytest.mark.asyncio
async def test_the_verdict_of_now_is_the_verdict_of_the_whole_build(calls):
    whole, now = await _build(), await _build(part="now")
    assert now["verdict"] == whole["verdict"] and now["acks"] == whole["acks"]
    # the input is not trivial: events, a resource, the forecast and the anomaly each give an item
    ids = {i["id"] for i in whole["verdict"]["attention"]}
    assert {"forecast-rds_free", "anomaly-cis-zz-route"} <= ids and whole["verdict"]["open"] >= 4


def test_now_reads_every_section_the_verdict_looks_at():
    asked: set[str] = set()

    class Spy(dict):
        def get(self, key, default=None):
            asked.add(key)
            return default

    verdict.decide(Spy(), ops_status.th.snapshot(), [])
    assert asked and asked <= set(ops_status.PARTS["now"].reads)


def test_every_part_is_consistent():
    for name, plan in ops_status.PARTS.items():
        assert {"signals", "events"} <= set(plan.reads) and set(plan.shows) <= set(plan.reads), name
        assert set(plan.reads) <= set(ops_status.SOURCES), name


@pytest.fixture
def client(monkeypatch):
    from fastapi.testclient import TestClient

    from api.main import app
    from api.routers import admin

    build = AsyncMock(return_value={"ok": True})
    monkeypatch.setattr(admin, "ADMIN_SECRET", _SECRET)
    monkeypatch.setattr(app.state, "pool", MagicMock(), raising=False)
    monkeypatch.setattr(app.state, "redis", None, raising=False)
    monkeypatch.setattr(ops_status, "build_status", build)
    http = TestClient(app, headers={"X-Admin-Secret": _SECRET, "x-admin-user-id": "aa1300", "x-admin-role": "admin"})
    return http, build


@pytest.mark.parametrize("query,part", [("", None), ("&part=now", "now"), ("&part=trends", "trends"),
                                        ("&part=reference", "reference")])
def test_the_route_passes_the_part(client, query, part):
    http, build = client
    assert http.get(f"/admin/overview/status?range=6h{query}").status_code == 200
    assert build.await_args.kwargs["part"] == part


@pytest.mark.parametrize("bad", ["references", "", "NOW", "now,trends"])
def test_the_route_refuses_an_unknown_part(client, bad):
    http, build = client
    assert http.get("/admin/overview/status", params={"part": bad}).status_code == 422
    build.assert_not_awaited()
