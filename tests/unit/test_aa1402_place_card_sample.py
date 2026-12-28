"""AA-1402 part B — the weekly stratified sample of place cards: strata, allocation, the seeded weighted draw, the
baseline, the kill switch, the strata error shares, the job kind and its weekly schedule, and the sampled verdict of
the place card PATCH (audit details, validation, no rebuild). Invented card names and places only; no DB, no model."""
from __future__ import annotations

import json
import random
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException

from api.core.staff_authz import StaffPrincipal, denial_reason, principal_from_role
from api.routers import admin_content_quality as cq
from services.acp_shared import place_card_sample as pcs
from services.acp_shared import place_card_sample_settings as ps
from services.acp_shared.audit_log import PlatformAuditAction
from services.jobs import place_card_sample_job as job

NOW = datetime(2026, 12, 21, 4, 0, tzinfo=timezone.utc)   # a Monday after 03:00 UTC
OLD = datetime(2026, 11, 20, tzinfo=timezone.utc)         # era_identity_rules
SECRET = "s3cret"
CARD_ID = "11111111-1111-4111-8111-111111111111"
SAMPLE_ID = "22222222-2222-4222-8222-222222222222"
FACTS3 = [{"text": "Fact one about the invented hill.", "kind": "history"},
          {"text": "Fact two about the invented hill.", "kind": "visiting"},
          {"text": "Fact three about the invented hill.", "kind": "nature"}]


@pytest.fixture(autouse=True)
def _secret(monkeypatch):
    monkeypatch.setattr("api.routers.admin.ADMIN_SECRET", SECRET)


def _settings(monkeypatch, **over):
    values = {k: v[0] for k, v in ps.SEED.items()} | over
    monkeypatch.setattr(ps.settings, "get", lambda key, tenant_id=None: values[key])


def _card(n, *, live=1, created=OLD, locality="Zorvan", region="Kelda Province", country="Testland",
          tours=("Testland",), name=None, facts=FACTS3):
    return {"card_id": f"00000000-0000-4000-8000-{n:012d}", "display_name": name or f"Mount Quillon {n}",
            "locality": locality, "region": region, "country": country, "facts": json.dumps(facts),
            "created_at": created, "live_tours": live, "tour_countries": list(tours)}


def _rules(era_list=None):
    return pcs.Rules(now=NOW, new_card_days=7, thin_max_facts=2, era_list=era_list or list(pcs.ERA_STARTS))


# ── strata ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_a_plain_card_is_in_its_era_only():
    assert pcs.strata_of(_card(1), _rules()) == ["era_identity_rules"]
    assert pcs.strata_of(_card(2, created=datetime(2026, 10, 1, tzinfo=timezone.utc)), _rules()) == ["era_sonnet"]
    assert pcs.strata_of(_card(3, created=datetime(2026, 10, 20, tzinfo=timezone.utc)), _rules()) == [
        "era_gpt56_luna"]


def test_flags_come_first_in_their_order():
    c = _card(1, created=NOW - timedelta(days=2), locality=None, tours=("Otherland",), name="City Palace", facts=[])
    assert pcs.strata_of(c, _rules()) == ["new_card", "identity_gap", "country_mismatch", "generic_name",
                                          "thin_facts", "era_identity_rules"]


def test_country_mismatch_reads_a_border_card_as_both_countries():
    assert pcs.country_mismatch("Testland / Otherland", ["otherland", " Testland "]) is False
    assert pcs.country_mismatch("Testland", ["Testland", "Otherland"]) is True
    assert pcs.country_mismatch("", ["Testland"]) is False


def test_a_route_change_after_the_last_era_opens_its_own_era():
    changed = datetime(2026, 12, 1, tzinfo=timezone.utc)
    era_list = pcs.eras(changed)
    assert era_list[-1] == (pcs.ROUTE_ERA, changed)
    assert pcs.era_of(datetime(2026, 12, 2, tzinfo=timezone.utc), era_list) == pcs.ROUTE_ERA
    assert pcs.eras(datetime(2026, 10, 1, tzinfo=timezone.utc)) == list(pcs.ERA_STARTS)
    assert pcs.eras(None) == list(pcs.ERA_STARTS)


# ── allocation and draw ─────────────────────────────────────────────────────────────────────────────────────────────

def test_allocation_gives_one_each_then_by_weight_and_never_more_than_a_stratum_holds():
    groups = {"a": [{"live_tours": 50}] * 20, "b": [{"live_tours": 1}] * 20, "c": [{"live_tours": 1}]}
    q = pcs.allocate(10, groups, ["a", "b", "c"])
    assert sum(q.values()) == 10 and q["c"] == 1 and q["b"] >= 1 and q["a"] > q["b"]
    assert pcs.allocate(2, groups, ["a", "b", "c"]) == {"a": 1, "b": 1, "c": 0}
    assert pcs.allocate(100, {"a": [{"live_tours": 3}] * 4}, ["a"]) == {"a": 4}


def test_weighted_pick_is_seeded_and_prefers_heavy_cards():
    cards = [_card(i, live=1) for i in range(1, 51)] + [_card(99, live=500)]
    a = pcs.weighted_pick(cards, 5, random.Random("w1"))
    b = pcs.weighted_pick(list(reversed(cards)), 5, random.Random("w1"))
    assert [c["card_id"] for c in a] == [c["card_id"] for c in b] and len(a) == 5
    hits = sum(any(c["card_id"].endswith("99") for c in pcs.weighted_pick(cards, 5, random.Random(f"s{i}")))
               for i in range(40))
    assert hits >= 35


def test_the_draw_takes_the_size_setting_and_labels_every_card():
    frame = [_card(i, live=i) for i in range(1, 31)] + [_card(100 + i, facts=[], live=2) for i in range(10)]
    out = pcs.draw(frame, _rules(), size=10, seed="k")
    assert len(out["cards"]) == 10 and len({c["card_id"] for c in out["cards"]}) == 10
    assert all(c["stratum"] == c["strata"][0] for c in out["cards"])
    assert out["quota"]["thin_facts"] >= 1 and out["frame"] == {"thin_facts": 10, "era_identity_rules": 30}
    bigger = pcs.draw(frame, _rules(), size=20, seed="k")
    assert len(bigger["cards"]) == 20
    again = pcs.draw(frame, _rules(), size=10, seed="k")
    assert again["cards"] == out["cards"]


def test_the_draw_skips_cards_of_earlier_samples_and_adds_the_route_change_extra():
    changed = datetime(2026, 12, 10, tzinfo=timezone.utc)
    rules = _rules(pcs.eras(changed))
    frame = [_card(i) for i in range(1, 11)] + [_card(50 + i, created=datetime(2026, 12, 12, tzinfo=timezone.utc))
                                                for i in range(5)]
    skip = {frame[0]["card_id"]}
    out = pcs.draw(frame, rules, size=3, seed="k", exclude=skip, extra_route_change=True)
    ids = [c["card_id"] for c in out["cards"]]
    assert frame[0]["card_id"] not in ids and len(ids) == len(set(ids))
    assert out["extra_route_change"] == 3 and len(ids) == 6


def test_the_baseline_takes_the_heaviest_cards_of_every_stratum():
    frame = [_card(i, live=i) for i in range(1, 41)] + [_card(100 + i, facts=[], live=i) for i in range(1, 5)]
    out = pcs.baseline(frame, _rules(), per_stratum=30)
    assert out["quota"] == {"thin_facts": 4, "era_identity_rules": 30}
    era = [c for c in out["cards"] if c["stratum"] == "era_identity_rules"]
    assert era[0]["live_tours"] == 40 and min(c["live_tours"] for c in era) == 11


def test_sampled_ids_read_earlier_results():
    assert pcs.sampled_ids([{"cards": [{"card_id": "a"}]}, json.dumps({"cards": [{"card_id": "b"}]}), None, "x"]) == {
        "a", "b"}


# ── evaluation ──────────────────────────────────────────────────────────────────────────────────────────────────────

def test_a_stratum_is_over_only_with_enough_checked_cards():
    v = [{"stratum": "thin_facts", "status": "rejected"}] * 2 + [{"stratum": "thin_facts", "status": "verified"}] * 28
    (r,) = pcs.stratum_rates(v, min_n=30, error_pct=3)
    assert (r["n"], r["errors"], r["error_pct"], r["over"]) == (30, 2, 6.67, True)
    (r,) = pcs.stratum_rates(v[:20], min_n=30, error_pct=3)
    assert r["over"] is False
    (r,) = pcs.stratum_rates(v, min_n=30, error_pct=10)
    assert r["over"] is False


def test_identity_errors_are_rejects_with_that_kind():
    v = [{"resource_id": "c1", "status": "rejected", "error_kind": "identity"},
         {"resource_id": "c2", "status": "rejected", "error_kind": "fact"},
         {"resource_id": "c3", "status": "verified", "error_kind": None}]
    assert pcs.identity_errors(v) == ["c1"]


class _Conn:
    """A connection that records SQL; fetch answers the verdict rows, fetchval a new bell id."""

    def __init__(self, verdicts):
        self.verdicts, self.sql = verdicts, []

    async def fetch(self, sql, *a):
        self.sql.append(sql)
        return self.verdicts

    async def fetchval(self, sql, *a):
        self.sql.append(sql)
        return 1

    async def execute(self, sql, *a):
        self.sql.append(sql)

    def transaction(self):
        tx = MagicMock()
        tx.__aenter__ = AsyncMock(return_value=None)
        tx.__aexit__ = AsyncMock(return_value=False)
        return tx


def _pool(conn):
    ctx = MagicMock()
    ctx.__aenter__ = AsyncMock(return_value=conn)
    ctx.__aexit__ = AsyncMock(return_value=False)
    pool = MagicMock()
    pool.acquire.return_value = ctx
    return pool


@pytest.mark.asyncio
async def test_evaluate_raises_bells_and_never_queues_a_job(monkeypatch):
    _settings(monkeypatch)
    v = ([{"resource_id": f"c{i}", "stratum": "generic_name", "status": "rejected", "error_kind": "fact"}
          for i in range(3)] + [{"resource_id": f"d{i}", "stratum": "generic_name", "status": "verified",
                                 "error_kind": None} for i in range(27)]
         + [{"resource_id": "e1", "stratum": "era_sonnet", "status": "rejected", "error_kind": "identity"}])
    conn = _Conn(v)
    out = await pcs.evaluate(_pool(conn), now=NOW)
    assert out["raised"] == ["generic_name:2026-W52", "identity:e1"] and out["exceptions_raised"] == 2
    assert any("pg_advisory_xact_lock" in s for s in conn.sql)
    assert not any("shared.job" in s for s in conn.sql)                  # no rebuild job, no model call
    assert all("NOT EXISTS" in s for s in conn.sql if "INSERT INTO shared.notifications" in s)


# ── the job and its schedule ────────────────────────────────────────────────────────────────────────────────────────

def test_the_schedule_is_monday_from_three_utc():
    assert pcs.due(NOW) and not pcs.due(datetime(2026, 12, 21, 2, 59, tzinfo=timezone.utc))
    assert pcs.iso_week(NOW)[0] == "2026-W52" and pcs.week_key("2026-W52") == "place_card_sample:2026-W52"


@pytest.mark.asyncio
async def test_the_kill_switch_skips_the_run_without_reading_the_cards(monkeypatch):
    _settings(monkeypatch, **{ps.ENABLED: False})
    pool = MagicMock()
    out = await pcs.run_sample(pool, job_id=SAMPLE_ID, mode="weekly", week="2026-W52", now=NOW)
    assert out == {"skipped": "disabled", "mode": "weekly", "week": "2026-W52", "cards": []}
    pool.acquire.assert_not_called()


@pytest.mark.asyncio
async def test_the_tick_queues_once_a_week_only_while_on(monkeypatch):
    _settings(monkeypatch)
    calls = []

    async def fake_enqueue(pool, kind, payload, **kw):
        calls.append((kind, payload, kw))
        return "j1", True
    monkeypatch.setattr(job, "enqueue", fake_enqueue)
    pool = MagicMock()
    pool.fetchval = AsyncMock(return_value=False)
    out = {}
    await job.tick_part(pool, {pcs.KIND: object()}, NOW, out)
    assert out == {pcs.KIND: {"job_id": "j1", "key": "place_card_sample:2026-W52"}}
    assert calls[0][1] == {"trigger": "schedule", "week": "2026-W52", "mode": "weekly"}
    assert calls[0][2]["idempotency_key"] == "place_card_sample:2026-W52"
    _settings(monkeypatch, **{ps.ENABLED: False})
    out2 = {}
    await job.tick_part(pool, {pcs.KIND: object()}, NOW, out2)
    await job.tick_part(pool, {}, NOW, out2)
    assert out2 == {} and len(calls) == 1


def test_the_kind_is_registered_background_and_exempt():
    from shared.jobs.registry import kinds
    k = kinds()[pcs.KIND]
    assert k.background and k.deploy_gate_exempt and not k.deploy_blocking and k.concurrency == 1


@pytest.mark.asyncio
async def test_the_job_refuses_a_bad_payload():
    from shared.jobs.registry import NonRetryable
    for payload in ({"trigger": "cron"}, {"mode": "everything"}):
        ctx = MagicMock()
        ctx.payload = payload
        with pytest.raises(NonRetryable):
            await job.run(ctx)


# ── the sampled verdict of the PATCH ────────────────────────────────────────────────────────────────────────────────

def _patch_conn(sample_result):
    conn = AsyncMock()
    tx = MagicMock()
    tx.__aenter__ = AsyncMock(return_value=None)
    tx.__aexit__ = AsyncMock(return_value=False)
    conn.transaction = MagicMock(return_value=tx)

    async def fetchval(sql, *args):
        assert "FROM shared.job" in sql and args == (SAMPLE_ID, pcs.KIND)
        return json.dumps(sample_result) if sample_result is not None else None

    async def fetchrow(sql, *args):
        return {"card_id": uuid.UUID(CARD_ID), "status": args[1], "verified_by": "u1",
                "verified_at": NOW, "display_name": "Mount Quillon", "country": "Testland", "changed_at": NOW}

    conn.fetchval.side_effect = fetchval
    conn.fetchrow.side_effect = fetchrow
    return conn


def _request(conn):
    ctx = MagicMock()
    ctx.__aenter__ = AsyncMock(return_value=conn)
    ctx.__aexit__ = AsyncMock(return_value=False)
    req = MagicMock()
    req.app.state.pool.acquire.return_value = ctx
    return req


def _audit_details(conn):
    (call,) = [c.args for c in conn.execute.await_args_list if "acp_shared.audit_log" in c.args[0]]
    assert call[3] == PlatformAuditAction.PLACE_CARD_STATUS
    return json.loads(call[6])


@pytest.fixture
def _no_side_jobs(monkeypatch):
    fanout, evaluate = AsyncMock(), AsyncMock()
    monkeypatch.setattr(cq, "_source_fanout_card", fanout)
    monkeypatch.setattr(pcs, "evaluate_safe", evaluate)
    return fanout, evaluate


@pytest.mark.asyncio
async def test_a_sampled_verdict_writes_source_sample_and_stratum(_no_side_jobs):
    fanout, evaluate = _no_side_jobs
    conn = _patch_conn({"cards": [{"card_id": CARD_ID, "stratum": "generic_name", "strata": ["generic_name"]}]})
    body = cq.PlaceCardVerdict(status="rejected", sample_id=SAMPLE_ID, error_kind="identity")
    out = await cq.set_place_card_status(CARD_ID, body, _request(conn), x_admin_secret=SECRET, x_admin_user_id="u1")
    d = _audit_details(conn)
    assert (d["source"], d["sample_id"], d["stratum"], d["error_kind"], d["status"]) == (
        "weekly_sample", SAMPLE_ID, "generic_name", "identity", "rejected")
    assert out["status"] == "rejected"
    fanout.assert_awaited_once()                       # the citing T9 posts are still marked
    evaluate.assert_awaited_once()                     # an identity error is reported at once


@pytest.mark.asyncio
async def test_an_undo_is_another_audited_sampled_verdict(_no_side_jobs):
    conn = _patch_conn({"cards": [{"card_id": CARD_ID, "stratum": "thin_facts"}]})
    body = cq.PlaceCardVerdict(status="auto_checked", sample_id=SAMPLE_ID)
    await cq.set_place_card_status(CARD_ID, body, _request(conn), x_admin_secret=SECRET, x_admin_user_id="u1")
    d = _audit_details(conn)
    assert d["source"] == "weekly_sample" and d["status"] == "auto_checked" and "error_kind" not in d


@pytest.mark.asyncio
async def test_an_ordinary_verdict_is_unchanged(_no_side_jobs):
    _fanout, evaluate = _no_side_jobs
    conn = _patch_conn(None)
    body = cq.PlaceCardVerdict(status="verified")
    await cq.set_place_card_status(CARD_ID, body, _request(conn), x_admin_secret=SECRET, x_admin_user_id="u1")
    assert _audit_details(conn) == {"status": "verified", "display_name": "Mount Quillon", "country": "Testland"}
    conn.fetchval.assert_not_awaited()
    evaluate.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("fields, result", [
    ({"status": "rejected", "sample_id": SAMPLE_ID}, {"cards": [{"card_id": "someone-else"}]}),
    ({"status": "rejected", "sample_id": SAMPLE_ID}, None),
    ({"status": "rejected", "sample_id": "not-a-uuid"}, None),
    ({"status": "verified", "sample_id": SAMPLE_ID, "error_kind": "identity"}, None),
    ({"status": "rejected", "error_kind": "identity"}, None),
    ({"status": "rejected", "sample_id": SAMPLE_ID, "error_kind": "spelling"}, None),
])
async def test_a_bad_sampled_verdict_is_422_and_writes_nothing(_no_side_jobs, fields, result):
    conn = _patch_conn(result)
    with pytest.raises(HTTPException) as e:
        await cq.set_place_card_status(CARD_ID, cq.PlaceCardVerdict(**fields), _request(conn), x_admin_secret=SECRET,
                                       x_admin_user_id="u1")
    assert e.value.status_code == 422
    conn.fetchrow.assert_not_awaited()
    conn.execute.assert_not_awaited()


CARDS = "/admin/content-quality/place-cards"
REVIEW_ONLY = StaffPrincipal(kind="staff", role="custom_zz_sample", auth="cognito",
                             perms=frozenset({"places.read", "place_cards.review"}))


@pytest.mark.parametrize("who", ["content", "custom"])
def test_content_staff_verify_or_reject_only(who):
    principal = REVIEW_ONLY if who == "custom" else principal_from_role(who)
    assert denial_reason(principal, "PATCH", CARDS + "/{card_id}") is None
    for key in (("POST", CARDS + "/{keep_id}/merge"), ("POST", CARDS + "/build"), ("POST", CARDS + "/rebuild"),
                ("PATCH", CARDS + "/{card_id}/facts")):
        assert denial_reason(principal, *key) is not None, (who, key)


@pytest.mark.parametrize("who", ["content", "custom", "admin"])
def test_verdict_givers_can_read_the_weekly_sample(who):
    principal = REVIEW_ONLY if who == "custom" else principal_from_role(who)
    assert denial_reason(principal, "GET", CARDS + "/sample") is None, who


def test_a_reader_without_verdicts_cannot_read_the_weekly_sample():
    reader = StaffPrincipal(kind="staff", role="custom_zz_reader", auth="cognito", perms=frozenset({"places.read"}))
    assert denial_reason(reader, "GET", CARDS + "/sample") is not None


def test_the_sample_route_is_declared_before_the_card_route():
    paths = [r.path for r in cq.router.routes if "GET" in getattr(r, "methods", ())]
    assert paths.index("/admin/content-quality/place-cards/sample") < paths.index(
        "/admin/content-quality/place-cards/{card_id}")


def _sample_conn(job_row, cards=(), verdicts=()):
    conn = AsyncMock()
    conn.fetchrow = AsyncMock(return_value=job_row)

    async def fetch(sql, *args):
        if "acp_shared.place_card " in sql:
            return list(cards)
        assert "acp_shared.audit_log" in sql and args == (pcs.SOURCE, SAMPLE_ID)
        return list(verdicts)

    conn.fetch = AsyncMock(side_effect=fetch)
    return conn


@pytest.mark.asyncio
async def test_the_weekly_sample_lists_each_card_with_stratum_status_and_sampled_verdict():
    other = "33333333-3333-4333-8333-333333333333"
    job_row = {"id": SAMPLE_ID, "created_at": NOW, "result": json.dumps({
        "mode": "weekly", "week": "2026-W52", "quota": {"generic_name": 1, "thin_facts": 1},
        "cards": [{"card_id": CARD_ID, "stratum": "generic_name", "strata": ["generic_name"]},
                  {"card_id": other, "stratum": "thin_facts"}]})}
    cards = [{"card_id": CARD_ID, "display_name": "Mount Quillon", "locality": "Zorvan", "region": "Kelda Province",
              "country": "Testland", "status": "rejected", "verified_by": "u1", "verified_at": NOW,
              "naming_note": "Named after a stone.", "facts": json.dumps([{"text": "A hill.", "kind": "what_it_is"}]),
              "atoms": 3},
             {"card_id": other, "display_name": "Vessa Falls", "locality": None, "region": None,
              "country": "Testland", "status": "auto_checked", "verified_by": None, "verified_at": None}]
    verdicts = [{"resource_id": CARD_ID, "status": "rejected", "error_kind": "identity", "actor": "admin:u1",
                 "created_at": NOW}]
    conn = _sample_conn(job_row, cards, verdicts)
    out = await cq.get_place_card_sample(_request(conn), sample_id="latest", x_admin_secret=SECRET)
    assert conn.fetchrow.await_args.args == (pcs.LATEST_SAMPLE_SQL, pcs.KIND)
    assert (out["sample_id"], out["week"], out["total"], out["checked"]) == (SAMPLE_ID, "2026-W52", 2, 1)
    first, second = out["cards"]
    assert (first["stratum"], first["status"], first["sampled_verdict"]["error_kind"]) == (
        "generic_name", "rejected", "identity")
    assert (first["naming_note"], first["facts"], first["atoms"]) == (    # AA-1314: what the reviewer judges
        "Named after a stone.", [{"text": "A hill.", "kind": "what_it_is"}], 3)
    assert (second["naming_note"], second["facts"], second["atoms"]) == (None, [], 0)
    assert (second["stratum"], second["status"], second["sampled_verdict"]) == ("thin_facts", "auto_checked", None)


@pytest.mark.asyncio
async def test_a_sample_by_id_and_the_errors():
    conn = _sample_conn({"id": SAMPLE_ID, "created_at": NOW, "result": {"mode": "baseline", "cards": []}})
    out = await cq.get_place_card_sample(_request(conn), sample_id=SAMPLE_ID, x_admin_secret=SECRET)
    assert conn.fetchrow.await_args.args == (pcs.SAMPLE_BY_ID_SQL, SAMPLE_ID, pcs.KIND)
    assert (out["mode"], out["total"], out["cards"]) == ("baseline", 0, [])
    with pytest.raises(HTTPException) as e:
        await cq.get_place_card_sample(_request(conn), sample_id="not-a-uuid", x_admin_secret=SECRET)
    assert e.value.status_code == 422
    with pytest.raises(HTTPException) as e:
        await cq.get_place_card_sample(_request(_sample_conn(None)), sample_id="latest", x_admin_secret=SECRET)
    assert e.value.status_code == 404
