"""AA-1201 (S304, the Web Vitals slice; CIS 522) — the Web Vitals ingest and the admin summary, without a database.

The ingest (POST /content/web-vitals/v1/samples) stores a report only when it is under the per-minute limit of its
address and app, under the body cap, of a known shape, from an allowed site and in the sample; every limit is a setting
(shared/web_vitals_settings.py). The route is normalised so no id reaches the table. The summary rates each 75th
percentile with the thresholds in force. Review fixes (S304): one row per page-view metric, upserted on a hashed key so
a CLS / INP sent again keeps its final value; digit-free tokens and capability paths masked; a cap over all callers;
the route section bounded by a setting; the admin read clamps the range and runs under a statement timeout. Invented
routes and hosts only."""
from __future__ import annotations

import json
from contextlib import asynccontextmanager
from datetime import date, datetime, timezone
from pathlib import Path

import asyncpg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.routers import web_vitals as router_mod
from api.services import web_vitals as wv
from shared import settings
from shared import web_vitals_settings as cfg

HOSTS = ["lumiguides.it.com"]
ORIGIN = "https://aa-cis.lumiguides.it.com"


def body(**over) -> dict:
    b = {"app": "cis", "origin": ORIGIN, "nav_id": "zzpageview0001", "route": "/admin/zz-page",
         "device": "desktop", "nav_type": "navigate", "build_sha": "0123abcd",
         "metrics": [{"name": "LCP", "value": 1800.5, "id": "v5-1-1"}, {"name": "CLS", "value": 0.02, "id": "v5-1-2"}]}
    b.update(over)
    return b


def raw(**over) -> bytes:
    return json.dumps(body(**over)).encode()


# ── pure rules ──────────────────────────────────────────────────────────────────────────────────────────────────

ROUTES = json.loads((Path(__file__).resolve().parents[1] / "fixtures" / "aa1201_web_vital_routes.json")
                    .read_text(encoding="utf-8"))["cases"]


@pytest.mark.parametrize("path,route", ROUTES)
def test_normalize_route(path, route):
    """The same fixture as the kit's normalizeRoute test (frontend/lib/webVitals.test.mjs), so both sides agree."""
    assert wv.normalize_route(path) == route


def test_route_is_capped_at_the_table_limit():
    long = "/" + "a" * 500
    assert len(wv.normalize_route(long)) == wv.ROUTE_MAX_CHARS


@pytest.mark.parametrize("origin,env,ok", [
    ("https://aa-cis.lumiguides.it.com", "dev", True),
    ("https://lumiguides.it.com", "dev", True),
    ("https://evil-lumiguides.it.com", "dev", False),
    ("https://lumiguides.it.com.zz.test", "dev", False),
    ("http://aa-cis.lumiguides.it.com", "dev", False),
    ("https://aa-cis.lumiguides.it.com/path", "dev", False),
    ("http://localhost:3000", "test", True),
    ("http://localhost:3000", "dev", False),
    (None, "dev", False),
    ("not a url", "dev", False),
])
def test_check_origin(origin, env, ok):
    if ok:
        assert wv.check_origin(origin, HOSTS, env)
    else:
        with pytest.raises(wv.Refused) as e:
            wv.check_origin(origin, HOSTS, env)
        assert e.value.status == 403


def test_parse_report_accepts_and_normalises():
    r = wv.parse_report(raw(route="/admin/tenants/12345?tab=x", build_sha="0123ABCD", nav_type="soft-nav"),
                        max_metrics=10, allowed_hosts=HOSTS, environment="dev")
    assert (r.app, r.route, r.device, r.nav_type, r.build_sha) == ("cis", "/admin/tenants/:id", "desktop", None,
                                                                   "0123abcd")
    assert [(n, v) for n, v, _ in r.metrics] == [("LCP", 1800.5), ("CLS", 0.02)]
    assert r.metrics[0][2] == wv.metric_key("cis", "zzpageview0001", "LCP", "v5-1-1")
    assert all(len(k) == 32 and int(k, 16) >= 0 for _, _, k in r.metrics)


def test_metric_key_is_stable_and_separates_page_views_apps_and_metrics():
    k = wv.metric_key("cis", "zzpageview0001", "CLS", "v5-1-2")
    assert k == wv.metric_key("cis", "zzpageview0001", "CLS", "v5-1-2")
    others = {wv.metric_key("crm", "zzpageview0001", "CLS", "v5-1-2"),
              wv.metric_key("cis", "zzpageview0002", "CLS", "v5-1-2"),
              wv.metric_key("cis", "zzpageview0001", "INP", "v5-1-2"),
              wv.metric_key("cis", "zzpageview0001", "CLS", "v5-1-3")}
    assert k not in others and len(others) == 4


def test_a_metric_sent_twice_in_one_report_keeps_its_last_value():
    r = wv.parse_report(raw(metrics=[{"name": "CLS", "value": 0.02, "id": "v5-1-2"},
                                     {"name": "LCP", "value": 900, "id": "v5-1-1"},
                                     {"name": "CLS", "value": 0.3, "id": "v5-1-2"}]),
                        max_metrics=10, allowed_hosts=HOSTS, environment="dev")
    assert [(n, v) for n, v, _ in r.metrics] == [("LCP", 900.0), ("CLS", 0.3)]


@pytest.mark.parametrize("over,reason", [
    ({"app": "zz"}, "unknown_app"),
    ({"nav_id": "x"}, "bad_nav_id"),
    ({"route": "admin"}, "bad_route"),
    ({"device": "watch"}, "bad_device"),
    ({"metrics": []}, "no_metrics"),
    ({"metrics": [{"name": "FID", "value": 1, "id": "v5-1"}]}, "unknown_metric"),
    ({"metrics": [{"name": "LCP", "value": -1, "id": "v5-1"}]}, "bad_value"),
    ({"metrics": [{"name": "LCP", "value": True, "id": "v5-1"}]}, "bad_value"),
    ({"metrics": [{"name": "LCP", "value": 1e9, "id": "v5-1"}]}, "bad_value"),
    ({"metrics": [{"name": "LCP", "value": 1, "id": "v5-1"}] * 3}, "too_many_metrics"),
    ({"metrics": [{"name": "LCP", "value": 1}]}, "bad_metric_id"),
    ({"metrics": [{"name": "LCP", "value": 1, "id": "has space"}]}, "bad_metric_id"),
    ({"metrics": [{"name": "LCP", "value": 1, "id": 7}]}, "bad_metric_id"),
])
def test_parse_report_refuses(over, reason):
    with pytest.raises(wv.Refused) as e:
        wv.parse_report(raw(**over), max_metrics=2, allowed_hosts=HOSTS, environment="dev")
    assert (e.value.status, e.value.reason) == (422, reason)


def test_parse_report_refuses_non_json_and_bad_origin():
    with pytest.raises(wv.Refused) as e:
        wv.parse_report(b"{", max_metrics=10, allowed_hosts=HOSTS, environment="dev")
    assert e.value.reason == "not_json"
    with pytest.raises(wv.Refused) as e:
        wv.parse_report(raw(origin="https://zz.test"), max_metrics=10, allowed_hosts=HOSTS, environment="dev")
    assert e.value.status == 403


def test_sampled_is_deterministic_and_follows_the_share():
    ids = [f"zzview{i:08d}" for i in range(2000)]
    assert all(wv.sampled(i, 100) for i in ids) and not any(wv.sampled(i, 0) for i in ids)
    kept = sum(wv.sampled(i, 25) for i in ids)
    assert 400 < kept < 600
    assert [wv.sampled(i, 25) for i in ids[:50]] == [wv.sampled(i, 25) for i in ids[:50]]


@pytest.mark.parametrize("p75,n,expected", [
    (2000.0, 10, "good"), (2500.0, 10, "good"), (3000.0, 10, "needs_improvement"), (4000.0, 10, "needs_improvement"),
    (4000.1, 10, "poor"), (100.0, 4, "few"), (None, 0, "few"),
])
def test_rating(p75, n, expected):
    assert wv.rating(p75, n, {"good": 2500.0, "poor": 4000.0}, 5) == expected


def test_window_is_whole_utc_days_including_today():
    now = datetime(2026, 12, 4, 15, 30, tzinfo=timezone.utc)
    start, end = wv.window(7, now)
    assert start == datetime(2026, 11, 28, tzinfo=timezone.utc) and end == now


# ── ingest route ────────────────────────────────────────────────────────────────────────────────────────────────

class FakeConn:
    def __init__(self, rows=None):
        self.executed = []
        self.rows = rows or {}
        self.readonly = None

    @asynccontextmanager
    async def _tx(self):
        yield

    def transaction(self, readonly=False):
        self.readonly = readonly
        return self._tx()

    async def execute(self, sql, *args):
        self.executed.append((sql, args))

    async def fetch(self, sql, *args):
        for marker, rows in self.rows.items():
            if marker in sql:
                return rows
        return []


class FakePool:
    def __init__(self, conn=None, down=False):
        self.conn = conn or FakeConn()
        self.down = down

    @asynccontextmanager
    async def _acquire(self):
        if self.down:
            raise OSError("database down")
        yield self.conn

    def acquire(self, timeout=None):
        return self._acquire()


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(router_mod.public_router)
    app.state.redis = None
    app.state.pool = FakePool()
    router_mod._window.clear()
    yield TestClient(app), app
    router_mod._window.clear()


def _serve(monkeypatch, **values):
    real = settings.get

    def get(key, tenant_id=None):
        return values[key] if key in values else real(key, tenant_id)
    monkeypatch.setattr(settings, "get", get)


PATH = "/content/web-vitals/v1/samples"


def test_ingest_stores_a_report(client):
    c, app = client
    r = c.post(PATH, content=raw(), headers={"X-Web-Vitals-App": "cis"})
    assert r.status_code == 202 and r.json() == {"stored": 2, "sampled": True}
    assert r.headers["cache-control"] == "no-store"
    sql, args = app.state.pool.conn.executed[0]
    assert "acp_shared.web_vital_sample" in sql
    assert "ON CONFLICT (metric_key) DO UPDATE SET value = EXCLUDED.value" in sql
    keys = [wv.metric_key("cis", "zzpageview0001", "LCP", "v5-1-1"), wv.metric_key("cis", "zzpageview0001", "CLS",
                                                                                    "v5-1-2")]
    assert args == ("cis", "/admin/zz-page", "desktop", "navigate", "0123abcd", ["LCP", "CLS"], [1800.5, 0.02], keys)


def test_ingest_cap_over_all_callers_is_the_setting(client, monkeypatch):
    _serve(monkeypatch, **{cfg.INGEST_GLOBAL_PER_MINUTE: 3})
    c, app = client
    codes = [c.post(PATH, content=raw(app=a), headers={"X-Web-Vitals-App": a}).status_code
             for a in ("cis", "crm", "booking", "tripplanner")]
    assert codes == [202, 202, 202, 429]
    assert len(app.state.pool.conn.executed) == 3


def test_ingest_drops_a_page_view_outside_the_sample(client, monkeypatch):
    _serve(monkeypatch, **{cfg.SAMPLE_PCT: 0})
    c, app = client
    r = c.post(PATH, content=raw())
    assert r.status_code == 202 and r.json() == {"stored": 0, "sampled": False}
    assert app.state.pool.conn.executed == []


def test_ingest_limit_is_the_setting_per_app(client, monkeypatch):
    _serve(monkeypatch, **{cfg.INGEST_REQUESTS_PER_MINUTE: 2})
    c, _ = client
    codes = [c.post(PATH, content=raw(), headers={"X-Web-Vitals-App": "cis"}).status_code for _ in range(3)]
    assert codes == [202, 202, 429]
    # another app has its own window
    assert c.post(PATH, content=raw(app="crm"), headers={"X-Web-Vitals-App": "crm"}).status_code == 202
    over = c.post(PATH, content=raw(), headers={"X-Web-Vitals-App": "cis"})
    assert over.json() == {"error": "rate_limited"} and 0 < int(over.headers["retry-after"]) <= 60


def test_ingest_body_cap_is_the_setting(client, monkeypatch):
    _serve(monkeypatch, **{cfg.MAX_BODY_BYTES: 1024})
    c, app = client
    big = raw(route="/" + "a" * 1500)
    r = c.post(PATH, content=big)
    assert r.status_code == 413 and r.json() == {"error": "too_large"}
    assert app.state.pool.conn.executed == []


def test_ingest_refuses_shape_and_origin(client, monkeypatch):
    c, _ = client
    assert c.post(PATH, content=raw(app="zz")).json() == {"error": "unknown_app"}
    r = c.post(PATH, content=raw(origin="https://zz.test"))
    assert r.status_code == 403 and r.json() == {"error": "origin_refused"}
    _serve(monkeypatch, **{cfg.ALLOWED_ORIGIN_HOSTS: ["zz.test"]})
    assert c.post(PATH, content=raw(origin="https://www.zz.test")).status_code == 202
    _serve(monkeypatch, **{cfg.MAX_METRICS_PER_REPORT: 1})
    assert c.post(PATH, content=raw()).json() == {"error": "too_many_metrics"}


def test_ingest_answers_503_when_the_database_is_down(client):
    c, app = client
    app.state.pool = FakePool(down=True)
    r = c.post(PATH, content=raw())
    assert r.status_code == 503 and r.headers["retry-after"] == "5"


# ── summary ─────────────────────────────────────────────────────────────────────────────────────────────────────

def _row(**kw):
    return kw


@pytest.mark.asyncio
async def test_summary_rates_each_cell_with_the_thresholds_in_force():
    day = date(2026, 12, 3)
    conn = FakeConn({
        "GROUP BY app, metric": [_row(app="crm", metric="LCP", p75=4100.0, n=20),
                                 _row(app="cis", metric="LCP", p75=1200.0, n=9),
                                 _row(app="cis", metric="CLS", p75=0.123456, n=3)],
        "GROUP BY 1, app, metric": [_row(day=day, app="cis", metric="LCP", p75=1200.0, n=9)],
        "GROUP BY s.app, s.route, s.metric": [
            _row(app="cis", route="/admin", metric="INP", p75=350.0, n=6, routes_total=2),
            _row(app="crm", route="/bff/zz", metric="INP", p75=100.0, n=40, routes_total=2)],
    })
    out = await wv.summary(conn, days=7, now=datetime(2026, 12, 4, tzinfo=timezone.utc))
    assert [a["app"] for a in out["apps"]] == ["cis", "crm"]
    cis = out["apps"][0]
    assert cis["metrics"]["LCP"] == {"p75": 1200.0, "n": 9, "rating": "good"}
    assert cis["metrics"]["CLS"] == {"p75": 0.1235, "n": 3, "rating": "few"}
    assert out["apps"][1]["metrics"]["LCP"]["rating"] == "poor"
    assert out["daily"] == [{"day": "2026-12-03", "app": "cis", "metrics": {"LCP": {"p75": 1200.0, "n": 9,
                                                                                     "rating": "good"}}}]
    assert [r["route"] for r in out["routes"]] == ["/bff/zz", "/admin"]
    assert out["routes"][1]["metrics"]["INP"]["rating"] == "needs_improvement"
    assert out["thresholds"]["LCP"]["good"] == 2500.0 and out["min_samples"] == 5
    assert out["window"]["max_days"] == 30 and out["window"]["days"] == 7
    assert (out["routes_total"], out["routes_limit"]) == (2, 200)


@pytest.mark.asyncio
async def test_summary_lists_at_most_the_route_setting(monkeypatch):
    _serve(monkeypatch, **{cfg.MAX_ROUTES_SHOWN: 25})
    seen = {}

    class Conn(FakeConn):
        async def fetch(self, sql, *args):
            seen[sql] = args
            if "LIMIT $4" in sql:
                return [_row(app="cis", route="/a", metric="LCP", p75=1.0, n=9, routes_total=480)]
            return []
    out = await wv.summary(Conn(), days=1)
    routes_sql = [s for s in seen if "LIMIT $4" in s]
    assert len(routes_sql) == 1 and seen[routes_sql[0]][-1] == 25
    assert "ORDER BY total DESC" in routes_sql[0]
    assert (out["routes_total"], out["routes_limit"], len(out["routes"])) == (480, 25, 1)


@pytest.mark.asyncio
async def test_summary_normalises_the_route_filter():
    seen = []

    class Conn(FakeConn):
        async def fetch(self, sql, *args):
            seen.append(args)
            return []
    await wv.summary(Conn(), days=1, app="cis", route="/admin/tenants/12345?x=1")
    assert all(a[1:3] == ("cis", "/admin/tenants/:id") for a in seen)


# ── admin route ─────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def admin_client():
    from api.core.staff_authz import staff_policy
    app = FastAPI()
    app.include_router(router_mod.router)
    app.dependency_overrides[staff_policy] = lambda: None
    app.state.pool = FakePool()
    return TestClient(app)


def test_admin_route_answers_the_summary(admin_client):
    r = admin_client.get("/admin/platform/web-vitals?days=3&app=crm")
    assert r.status_code == 200 and r.headers["cache-control"] == "private, no-store"
    body = r.json()
    assert body["window"]["days"] == 3 and body["filter"] == {"app": "crm", "route": None}
    assert body["apps"] == [] and body["metrics"] == ["LCP", "INP", "CLS", "FCP", "TTFB"]


def test_admin_route_days_are_clamped_to_the_retention_setting(admin_client, monkeypatch):
    r = admin_client.get("/admin/platform/web-vitals?days=31")
    assert r.status_code == 200 and r.json()["window"]["days"] == 30 and r.json()["window"]["max_days"] == 30
    _serve(monkeypatch, **{cfg.RETENTION_DAYS: 60})
    assert admin_client.get("/admin/platform/web-vitals?days=31").json()["window"]["days"] == 31
    assert admin_client.get("/admin/platform/web-vitals?days=0").status_code == 422
    assert admin_client.get("/admin/platform/web-vitals?app=zz").status_code == 422


def test_admin_read_is_read_only_under_a_statement_timeout(admin_client):
    assert admin_client.get("/admin/platform/web-vitals").status_code == 200
    conn = admin_client.app.state.pool.conn
    assert conn.readonly is True
    assert conn.executed[0][0] == f"SET LOCAL statement_timeout = '{router_mod.READ_STATEMENT_TIMEOUT}'"


def test_admin_read_that_times_out_answers_503(admin_client):
    class Slow(FakeConn):
        async def fetch(self, sql, *args):
            raise asyncpg.QueryCanceledError("canceling statement due to statement timeout")
    admin_client.app.state.pool = FakePool(Slow())
    r = admin_client.get("/admin/platform/web-vitals")
    assert r.status_code == 503
