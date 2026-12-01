"""AA-1198 (S300) — the Ecosystem status page leftovers: the SEV1/2 push (episode plan, cache-only verdict), the GitHub
Actions cache source (sampler read, forecast rows, verdict item), the timeline rows of the new ops_event kinds and the
synthetic drill item. No DB, no network."""
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock

import pytest

from api.services.ops_overview import cache
from api.services.ops_status import forecast, push, sampler, sections, verdict
from shared import ops_status_thresholds as th

NOW = datetime(2026, 12, 1, 3, 0, tzinfo=timezone.utc)
RULES = {"enabled": True, "floor": "sev2", "clear_minutes": 15}


def _item(iid="health-cis", sev="sev2", status="open", title="CIS health check is not ready"):
    return {"id": iid, "severity": sev, "status": status, "app": "cis", "title": title, "source": "health"}


def _ep(subject="health-cis", notified=None, last_seen=NOW, event_id=7):
    d = {"item_id": subject, "last_seen": last_seen.isoformat()}
    if notified:
        d.update({"notified_at": (NOW - timedelta(minutes=5)).isoformat(), "notified_severity": notified})
    return {"event_id": event_id, "subject": subject, "severity": notified or "sev2", "title": "x",
            "occurred_at": NOW - timedelta(minutes=10), "details": d}


# ── the push plan ───────────────────────────────────────────────────────────────────────────────────────────────────

def test_a_new_open_sev2_item_starts_an_episode_and_notifies_once():
    p = push.plan([_item()], [], NOW, RULES)
    assert [i["id"] for i in p["create"]] == ["health-cis"] and p["create"][0]["_notify"] is True
    assert p["notify"] == [] and p["close"] == []


def test_the_next_tick_of_the_same_episode_sends_nothing():
    p = push.plan([_item()], [_ep(notified="sev2")], NOW, RULES)
    assert p["create"] == [] and p["notify"] == [] and len(p["touch"]) == 1


@pytest.mark.parametrize("state", ["acked", "snoozed", "muted"])
def test_a_set_aside_item_is_watched_but_never_notified(state):
    p = push.plan([_item(status=state)], [], NOW, RULES)
    assert p["create"][0]["_notify"] is False
    p2 = push.plan([_item(status=state)], [_ep()], NOW, RULES)
    assert p2["notify"] == []


def test_an_ack_that_ends_with_the_item_still_there_notifies_then():
    p = push.plan([_item(status="open")], [_ep(notified=None)], NOW, RULES)
    assert [(i["id"], e["event_id"]) for i, e in p["notify"]] == [("health-cis", 7)]


def test_an_escalation_from_sev2_to_sev1_notifies_once_more():
    p = push.plan([_item(sev="sev1")], [_ep(notified="sev2")], NOW, RULES)
    assert len(p["notify"]) == 1
    assert push.plan([_item(sev="sev1")], [_ep(notified="sev1")], NOW, RULES)["notify"] == []


def test_the_floor_sev1_ignores_sev2_and_sev3_is_never_pushed():
    assert push.plan([_item(sev="sev2")], [], NOW, {**RULES, "floor": "sev1"})["create"] == []
    assert push.plan([_item(sev="sev3")], [], NOW, RULES)["create"] == []
    assert push.plan([_item(sev="sev1")], [], NOW, {**RULES, "floor": "sev1"})["create"][0]["_notify"]


def test_an_episode_ends_only_after_the_item_was_gone_for_the_clear_minutes():
    recent = _ep(notified="sev2", last_seen=NOW - timedelta(minutes=5))
    old = _ep(subject="alarm-e9", notified="sev2", last_seen=NOW - timedelta(minutes=20), event_id=8)
    p = push.plan([], [recent, old], NOW, RULES)
    assert [e["event_id"] for e in p["close"]] == [8]


def test_switched_off_nothing_is_sent_but_episodes_still_end():
    p = push.plan([_item()], [_ep(subject="gone", last_seen=NOW - timedelta(hours=1))], NOW,
                  {**RULES, "enabled": False})
    assert p["create"][0]["_notify"] is False and len(p["close"]) == 1


def test_email_retry_is_bounded():
    assert push.email_due({"notified_at": "x", "email": "failed", "email_attempts": 1})
    assert not push.email_due({"notified_at": "x", "email": "failed", "email_attempts": push.EMAIL_ATTEMPTS})
    assert not push.email_due({"notified_at": "x", "email": "sent", "email_attempts": 1})


def test_the_mail_subject_is_ascii_and_short_and_links_the_page(monkeypatch):
    monkeypatch.setenv("ADMIN_BASE_URL", "https://admin.example")
    subject, text = push.render(_item(sev="sev1", title="Booking health check fails — ñ"), escalated_from="sev2",
                                environment="dev")
    assert len(subject) <= 100 and subject.isascii() and subject.startswith("[AA-CIS dev] SEV1")
    assert "https://admin.example/admin/overview?range=24h&sev=sev1&apps=cis" in text and "(was SEV2)" in text


def test_the_bell_is_not_an_ops_check_bell():
    # the page lists platform.ops_check.* bells as SEV3 items: a push bell must not become one
    assert not push.EVENT_TYPE.startswith("platform.ops_check.")


def test_push_rules_read_the_settings():
    r = th.push()
    assert r["enabled"] is True and r["floor"] == "sev2" and r["clear_minutes"] == 15
    c = th.actions_cache()
    assert c["limit_gb"] == 10 and c["every_minutes"] == 60


# ── cache-only reads ────────────────────────────────────────────────────────────────────────────────────────────────

class _Redis:
    def __init__(self, hit=None):
        self.hit, self.sets = hit, []

    async def get(self, key):
        return self.hit

    async def set(self, key, value, **kw):
        self.sets.append(key)
        return True

    async def delete(self, key):
        return 1


@pytest.mark.asyncio
async def test_cache_only_never_computes_a_paid_section():
    compute = AsyncMock(return_value={"status": "ok"})
    with cache.cache_only():
        a = await cache.cached_section(None, "s", 60, compute, needs_cache=True)
        b = await cache.cached_section(_Redis(), "s", 60, compute, needs_cache=True)
        c = await cache.cached_section(_Redis(b'{"status": "ok", "v": 1}'), "s", 60, compute, needs_cache=True)
        d = await cache.cached_section(None, "db", 60, compute, needs_cache=False)
    assert a["reason"] == b["reason"] == cache.CACHE_ONLY_REASON and c["v"] == 1 and d["status"] == "ok"
    assert compute.await_count == 1   # the DB-only section only
    e = await cache.cached_section(_Redis(), "s", 60, compute, needs_cache=True)   # outside the block: computes
    assert e["status"] == "ok" and compute.await_count == 2


# ── the Actions cache source ────────────────────────────────────────────────────────────────────────────────────────

def test_actions_cache_read_is_due_on_its_interval():
    assert sampler.actions_cache_due(None, NOW, 60)
    assert not sampler.actions_cache_due(NOW - timedelta(minutes=30), NOW, 60)
    assert sampler.actions_cache_due(NOW - timedelta(minutes=59), NOW, 60)   # a minute of slack on the 5-min grid


def test_actions_cache_sample_shapes():
    ok = sampler.actions_cache_sample("AA-CIS-App", "cis", 200, {"active_caches_size_in_bytes": 10_614_850_716,
                                                                "active_caches_count": 88}, 10.0, "55")
    assert ok[2] == "ok" and ok[3]["gb"] == 10.615 and ok[3]["pct"] == 106.1 and ok[3]["count"] == 88
    bad = sampler.actions_cache_sample("AA-Website", "shared", 403, {"message": "rate"}, 10.0)
    assert bad[2] == "unknown" and bad[3]["reason"] == "rate_limited"
    assert len({r for r, _ in sampler.GITHUB_REPOS}) == 7


@pytest.mark.asyncio
async def test_actions_cache_part_writes_one_sample_per_repo(monkeypatch):
    sampler._actions_cache_tried.clear()
    pool = AsyncMock()
    pool.fetchval = AsyncMock(return_value=None)
    written = []

    async def write(pool_, rows, job_id):
        written.extend(rows)
        return len(rows)

    monkeypatch.setattr(sampler, "_write_samples", write)

    class _R:
        status_code, headers = 200, {"x-ratelimit-remaining": "50"}

        def json(self):
            return {"active_caches_size_in_bytes": 2_000_000_000, "active_caches_count": 3}

    class _C:
        urls: list = []

        async def get(self, url, headers=None):
            self.urls.append(url)
            assert "Authorization" not in (headers or {})
            return _R()

    monkeypatch.delenv("GITHUB_READ_TOKEN", raising=False)
    out: dict = {}
    c = _C()
    await sampler.actions_cache_part(pool, NOW, None, out, c)
    assert out["actions_cache_samples"] == 7 and {r[2] for r in written} == {r for r, _ in sampler.GITHUB_REPOS}
    assert all(u.endswith("/actions/cache/usage") and "/repos/AdventureAsia365-Ecosys/" in u for u in c.urls)
    out2: dict = {}
    await sampler.actions_cache_part(pool, NOW + timedelta(minutes=5), None, out2, c)   # this process read it
    assert out2 == {"actions_cache": "not_due"} and len(c.urls) == 7
    sampler._actions_cache_tried.clear()


def _s(repo, gb, minutes_ago, state="ok"):
    return {"subject": repo, "app": "cis", "state": state, "sampled_at": NOW - timedelta(minutes=minutes_ago),
            "value": {"bytes": int(gb * 1e9), "count": 5} if state == "ok" else {"reason": "rate_limited"}}


def test_forecast_rows_per_repo_with_as_of_and_days_left():
    lim = {"warn": 30, "crit": 7}
    rules = {"limit_gb": 10, "every_minutes": 60}
    samples = [_s("AA-Booking", 8.0, 10 * 1440), _s("AA-Booking", 9.0, 60), _s("AA-CIS-App", 10.6, 10),
               _s("AA-Website", 0, 10, state="unknown")]
    rows = {r["id"]: r for r in forecast.actions_cache_rows(samples, NOW, lim, rules, 3)}
    bk = rows["actions_cache:AA-Booking"]
    assert bk["latest"] == 9.0 and bk["level"] == "warn" and bk["as_of"] == (NOW - timedelta(minutes=60)).isoformat()
    assert bk["stale"] is False and 9 < bk["days_left"] < 11
    full = rows["actions_cache:AA-CIS-App"]
    assert full["days_left"] == 0.0 and full["level"] == "crit" and full["used_pct"] == 106.0
    assert rows["actions_cache:AA-Website"]["status"] == "unavailable"
    old = forecast.actions_cache_rows([_s("AA-Partner", 1, 5 * 60)], NOW, lim, rules, 3)[0]
    assert old["stale"] is True and old["days_left"] is None and old["level"] == "ok"
    assert forecast.actions_cache_rows([], NOW, lim, rules, 3)[0]["status"] == forecast.NOT_MEASURED


def test_a_full_cache_is_a_sev3_item_with_its_words():
    rows = forecast.actions_cache_rows([_s("AA-CIS-App", 10.6, 10)], NOW, {"warn": 30, "crit": 7},
                                       {"limit_gb": 10, "every_minutes": 60}, 3)
    items = verdict.forecast_items(rows)
    assert len(items) == 1 and items[0]["severity"] == "sev3" and items[0]["id"] == "forecast-actions_cache:AA-CIS-App"
    assert "AA-CIS-App is at 10.6 GB of 10 GB" in items[0]["title"]
    assert items[0]["msg"]["repo"] == "AA-CIS-App" and items[0]["msg"]["limit"] == 10


# ── the new ops_event kinds on the timeline and in the verdict ──────────────────────────────────────────────────────

def _ev(kind, sev="sev2", ended=None, details=None):
    return {"event_id": 5, "occurred_at": NOW - timedelta(minutes=3), "ended_at": ended, "kind": kind,
            "severity": sev, "app": "shared", "subject": "health-cis", "title": "SYNTHETIC push drill", "detail": None,
            "details": details or {}}


def test_a_push_marker_is_a_check_lane_row_never_open():
    row = sections._ops_event_row(_ev("status_push", details={"item_id": "health-cis", "notified_at": "t"}))
    assert row["lane"] == "check" and row["open"] is False
    assert row["msg"] == {"key": "status_push", "sev": "sev2", "item": "health-cis", "notified": True}


def test_a_drill_is_open_until_its_planned_end_and_listed_as_an_item():
    future = datetime.now(timezone.utc) + timedelta(minutes=30)
    row = sections._ops_event_row(_ev("drill", ended=future))
    assert row["open"] is True and row["lane"] == "alarm" and row["msg"]["key"] == "drill"
    items = verdict.alarm_items([row])
    assert len(items) == 1 and items[0]["id"] == "drill-e5" and items[0]["severity"] == "sev2"
    past = sections._ops_event_row(_ev("drill", ended=datetime.now(timezone.utc) - timedelta(minutes=1)))
    assert past["open"] is False and verdict.alarm_items([past]) == []


def test_no_workflow_runs_the_owner_live_checks():
    # the A10h owner specs (owner-live, incident-live) write on Dev: agent-only, never CI
    import pathlib

    root = pathlib.Path(__file__).resolve().parents[2] / ".github" / "workflows"
    assert not [p.name for p in root.glob("*.yml") if "E2EOWNER" in p.read_text(encoding="utf-8")]


# ── review fixes (S300): blind sources, fail-closed acks, no shared-key writes, pending e-mail, drill guard ─────────

def test_an_episode_whose_source_was_not_seen_stays_open_with_its_clock():
    ep = _ep(subject="errors-cis", notified="sev2", last_seen=NOW - timedelta(hours=2))
    # cache-only tick: the CloudWatch read missed, the item is simply not visible
    cold = push.plan([], [ep], NOW, RULES, lambda iid: push.blind(iid, {"signals"}, True))
    assert cold["close"] == [] and cold["touch"] == []
    # the next warm read sees it again: same episode, no second notification
    warm = push.plan([_item(iid="errors-cis")], [ep], NOW + timedelta(minutes=5), RULES,
                     lambda iid: push.blind(iid, set(), False))
    assert warm["create"] == [] and warm["notify"] == [] and len(warm["touch"]) == 1
    assert [e["event_id"] for e in cold["blind"]] == [7]
    # a warm read without it after a blind spell: the clear clock restarts there (no early close) ...
    marked = {**ep, "details": {**ep["details"], "blind": True}}
    first = push.plan([], [marked], NOW + timedelta(minutes=10), RULES, lambda iid: push.blind(iid, set(), False))
    assert first["close"] == [] and [e["event_id"] for e in first["restart"]] == [7]
    # ... and it ends once gone for the clear minutes since then
    restarted = {**ep, "details": {**ep["details"], "blind": False,
                                   "last_seen": (NOW + timedelta(minutes=10)).isoformat()}}
    later = push.plan([], [restarted], NOW + timedelta(minutes=20), RULES, lambda iid: push.blind(iid, set(), False))
    assert later["close"] == []
    done = push.plan([], [restarted], NOW + timedelta(minutes=26), RULES, lambda iid: push.blind(iid, set(), False))
    assert [e["event_id"] for e in done["close"]] == [7]


def test_blind_maps_item_prefixes_to_their_sources():
    assert push.blind("errors-cis", set(), True) and push.blind("slo-fast-cis", set(), True)
    assert push.blind("forecast-rds_free", set(), True) and not push.blind("forecast-ai:x", set(), True)
    assert not push.blind("health-cis", set(), True) and push.blind("health-cis", {"apps"}, False)
    assert push.blind("svc-aa-cis-dev-api", {"runtimes"}, False) and not push.blind("svc-x", {"jobs"}, False)
    assert push.blind("alarm-e5", {"events"}, False) and push.blind("zz-unknown", {"cost"}, False)
    assert not push.blind("zz-unknown", set(), False)


def test_view_of_names_unseen_sections_misses_and_the_acks_read():
    status = {"verdict": {"attention": [_item()], "status": "attention"},
              "sections": {"signals": {"status": "unavailable"}, "apps": {"status": "ok"}},
              "acks": {"read_ok": False}}
    v = push.view_of(status, ["k1"])
    assert v["unseen"] == {"signals"} and v["cache_missed"] is True and v["acks_ok"] is False
    assert len(v["items"]) == 1


@pytest.mark.asyncio
async def test_the_push_fails_closed_when_the_acks_read_failed():
    pool = AsyncMock()
    pool.acquire = lambda: (_ for _ in ()).throw(AssertionError("no DB write when acks are unknown"))
    out = await push.run(pool, view={"items": [_item()], "acks_ok": False, "unseen": set(), "cache_missed": False})
    assert out["status"] == "acks_unavailable" and out["notified"] == 0


def test_a_pending_email_is_retried_once_it_is_old():
    d = {"notified_at": (NOW - timedelta(minutes=5)).isoformat(), "email": "pending", "email_attempts": 0}
    assert push.email_due(d, NOW) and not push.email_due(d, NOW - timedelta(minutes=4))
    assert not push.email_due({**d, "email_attempts": push.EMAIL_ATTEMPTS}, NOW)


@pytest.mark.asyncio
async def test_cache_only_records_its_misses_and_skips_the_app_cards(monkeypatch):
    from api.services import ops_status, platform_apps

    async def never(*a, **k):
        raise AssertionError("collect_apps must not run (it writes the shared App health key)")

    monkeypatch.setattr(platform_apps, "collect_apps", never)
    with cache.cache_only() as misses:
        assert cache.cache_only_active()
        await cache.cached_section(_Redis(), "sig", 60, AsyncMock(), needs_cache=True)
        assert await ops_status._cards(None, _Redis()) == {}
    assert len(misses) == 1 and not cache.cache_only_active()


def test_a_drill_needs_dev_and_a_synthetic_title(monkeypatch):
    future = datetime.now(timezone.utc) + timedelta(minutes=30)
    row = sections._ops_event_row(_ev("drill", ended=future))
    assert len(verdict.alarm_items([row])) == 1
    assert verdict.alarm_items([{**row, "text": "Real-looking drill"}]) == []
    monkeypatch.setenv("ENVIRONMENT", "prod")
    assert verdict.alarm_items([row]) == []


# ── review round 2: cached failures, rows not measured, at-most-twice e-mail ────────────────────────────────────────

@pytest.mark.asyncio
async def test_a_cached_failure_is_a_miss_for_the_background_reader():
    compute = AsyncMock()
    with cache.cache_only() as misses:
        out = await cache.cached_section(_Redis(b'{"status": "unavailable", "reason": "aws_error"}'), "sig", 60,
                                         compute, needs_cache=True)
    assert out["reason"] == cache.CACHE_ONLY_REASON and len(misses) == 1 and compute.await_count == 0


@pytest.mark.parametrize("iid", ["res-cpu", "res-connections", "res-free_storage", "slo-fast-cis", "slo-slow-booking",
                                 "forecast-rds_free"])
def test_cloudwatch_backed_items_are_blind_when_a_cached_read_failed(iid):
    ep = _ep(subject=iid, notified="sev2", last_seen=NOW - timedelta(hours=1))
    # resources / slo / forecast answered "ok" from the DB part, but a CloudWatch read failed (a cache-only miss)
    p = push.plan([], [ep], NOW, RULES, lambda i: push.blind(i, set(), True))
    assert p["close"] == [] and len(p["blind"]) == 1


def test_rows_not_measured_inside_an_answering_section_are_blind():
    secs = {"runtimes": {"status": "ok", "data": {"rows": [
                {"kind": "ecs_service", "subject": "aa-cis-dev-api", "state": "no_sample"},
                {"kind": "ecs_service", "subject": "aa-cis-dev-worker", "state": "ok"}]}},
            "apps": {"status": "ok", "data": [{"app": "crm", "health": {"state": "no_sample"}},
                                              {"app": "cis", "health": {"state": "ok"}}]},
            "jobs": {"status": "ok", "data": {"queues": [{"id": "crm.job", "status": "unavailable"},
                                                         {"id": "shared.job", "status": "ok"}]}}}
    assert push.unseen_rows(secs) == {"svc-aa-cis-dev-api", "health-crm", "queue-crm.job"}
    v = push.view_of({"verdict": {"attention": [], "unknown": ["runtimes"]}, "sections": secs,
                      "acks": {"read_ok": True}}, [])
    assert "runtimes" in v["unseen"] and v["blind_ids"] == {"svc-aa-cis-dev-api", "health-crm", "queue-crm.job"}
    assert push.blind("health-crm", set(), False, v["blind_ids"]) and not push.blind("health-cis", set(), False,
                                                                                      v["blind_ids"])


def test_a_maybe_sent_email_is_retried_at_most_once():
    base = {"notified_at": (NOW - timedelta(minutes=5)).isoformat()}
    assert push.email_due({**base, "email": "sending", "email_attempts": 1}, NOW)
    assert not push.email_due({**base, "email": "sending", "email_attempts": 2}, NOW)
    assert not push.email_due({**base, "email": "pending", "email_attempts": 1}, NOW)
