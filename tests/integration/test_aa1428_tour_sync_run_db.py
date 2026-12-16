"""AA-1428 (S314) on real Postgres: a run of the tour sync check, its record, the routes, Today's row and the close of a
rerun wave. Each test runs in one transaction that is rolled back. Invented tours only."""
import json
import os
import sys
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.insert(0, os.path.dirname(__file__))
from api.core.staff_authz import OPS_WRITE, WAVE_RUN  # noqa: E402
from api.routers import admin_my_work, admin_tour_sync, admin_waves  # noqa: E402
from services.jobs import tour_sync_check_job as J  # noqa: E402
from services.tour_sync import registry, runner, schedule, store  # noqa: E402
from _tour_sync_live_shape import live_shape  # noqa: E402
from test_aa1428_tour_change_follow_db import OnePool, _tour, conn  # noqa: E402,F401

SOME = ("master_equals_version", "tour_without_atoms", "tour_without_search_data")
ADMIN = SimpleNamespace(perms=frozenset({OPS_WRITE, WAVE_RUN}))
LEAD = SimpleNamespace(perms=frozenset({WAVE_RUN}))


@pytest.fixture(autouse=True)
def _no_secret(monkeypatch):
    monkeypatch.setattr(admin_waves, "verify_admin_secret", lambda _s: None)


async def _clear(conn):  # noqa: F811
    await live_shape(conn)
    await conn.execute("DELETE FROM gold_aa_internal.published_tours")
    await conn.execute("DELETE FROM shared.job")


async def _checked(conn, checks=SOME, trigger="manual") -> dict:  # noqa: F811
    """One run of the job over a few checks."""
    ctx = SimpleNamespace(payload={"trigger": trigger, "requested_by": "admin:zz"}, pool=OnePool(conn), job_id=None,
                          progress=AsyncMock())
    with patch.object(registry, "CHECKS", tuple(registry.BY_ID[c] for c in checks)):
        return await J.run(ctx)


def _req(conn):  # noqa: F811
    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(pool=OnePool(conn))))


async def _queue(conn, kind="place_extract", **kw) -> None:  # noqa: F811
    await conn.execute("INSERT INTO shared.job (kind, run_after) VALUES ($1, now() + make_interval(mins => $2))", kind,
                       kw.get("minutes", 0))


# ── the run ─────────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_a_run_is_stored_with_what_it_found(conn):  # noqa: F811
    await _clear(conn)
    assert (await _checked(conn))["status"] == "passed"
    tour, _version = await _tour(conn)                         # published, never read
    out = await _checked(conn)
    assert out["status"] == "failed" and out["failing"] == {"tour_without_atoms": 1}
    run = await store.latest(conn)
    assert run["failing"] == 1 and run["requested_by"] == "admin:zz" and run["trigger"] == "manual"
    got = {c["id"]: c for c in run["checks"]}
    assert got["tour_without_atoms"]["examples"] == [tour] and got["tour_without_search_data"]["state"] == "differs"


@pytest.mark.asyncio
async def test_a_working_pipeline_proves_nothing_and_a_parked_geocode_does_not_count(conn):  # noqa: F811
    await _clear(conn)
    await _queue(conn, "place_geocode", minutes=400)
    assert (await _checked(conn))["status"] == "passed"
    await _queue(conn)
    out = await _checked(conn)
    assert out["status"] == "not_ready" and out["queue_open"] == 1
    assert out["not_run"] == ["tour_without_atoms", "tour_without_search_data"]      # the third needs no quiet queue


@pytest.mark.asyncio
async def test_work_that_starts_during_the_run_takes_its_findings_back(conn):  # noqa: F811
    await _clear(conn)
    await _tour(conn)
    real = runner.run_check

    async def and_then_work(c, check, timeout):
        res = await real(c, check, timeout)
        await _queue(conn)
        return res
    with patch.object(runner, "run_check", and_then_work):
        out = await _checked(conn, ("tour_without_atoms",))
    assert out["status"] == "not_ready" and out["not_run"] == ["tour_without_atoms"]


@pytest.mark.asyncio
async def test_a_slow_or_broken_check_is_not_a_pass_and_stops_nothing(conn):  # noqa: F811
    await _clear(conn)
    base = registry.BY_ID["master_equals_version"]
    from dataclasses import replace
    slow = replace(base, id="slow", sql="SELECT 0 AS n, NULL::text[] AS examples FROM pg_sleep(3)")
    broken = replace(base, id="broken", sql="SELECT 0 AS n, NULL::text[] AS examples FROM no_such_table")
    writes = replace(base, id="writes", sql="WITH x AS (DELETE FROM shared.tour_sync_run RETURNING 1) "
                                            "SELECT count(*)::int AS n, NULL::text[] AS examples FROM x")
    run = await runner.run_all(OnePool(conn), timeout_s=1, checks=(slow, broken, writes, base))
    assert [(r["state"], r.get("error")) for r in run.results] == [
        ("error", "QueryCanceledError"), ("error", "UndefinedTableError"), ("error", "ReadOnlySQLTransactionError"),
        ("ok", None)]
    assert run.status == "not_ready"


@pytest.mark.asyncio
async def test_old_runs_go_and_the_newest_stays(conn):  # noqa: F811
    insert = ("INSERT INTO shared.tour_sync_run (trigger, started_at, finished_at, status) VALUES ('schedule', "
              "now() - make_interval(days => $1), now() - make_interval(days => $1), 'passed')")
    for days in (200, 120):
        await conn.execute(insert, days)
    assert await store.prune(conn, 90) == 1                     # the newest is old too, and stays
    await conn.execute(insert, 1)
    assert await store.prune(conn, 90) == 1


# ── the schedule ────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_the_sampler_queues_one_run_once_the_pipeline_is_quiet(conn):  # noqa: F811
    await _clear(conn)
    now = datetime.now(timezone.utc)
    pool, kinds = OnePool(conn), {schedule.KIND: object()}
    await conn.execute("INSERT INTO shared.job (kind, status, finished_at) VALUES ('a3_atomize', 'succeeded', $1)",
                       now - timedelta(minutes=30))
    await _queue(conn)
    out: dict = {}
    await schedule.tick_part(pool, kinds, now, out)
    assert out == {}                                            # still working
    await conn.execute("DELETE FROM shared.job WHERE kind = 'place_extract'")
    await schedule.tick_part(pool, {}, now, out)
    assert out == {}                                            # a worker that does not know the kind
    await schedule.tick_part(pool, kinds, now, out)
    assert out[schedule.KIND]["trigger"] == "after_change"
    again: dict = {}
    await schedule.tick_part(pool, kinds, now, again)
    assert again == {} and await conn.fetchval("SELECT count(*) FROM shared.job WHERE kind = $1", schedule.KIND) == 1


# ── the routes and Today ────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_the_page_names_the_tours_and_run_now_is_one_job(conn):  # noqa: F811
    await _clear(conn)
    empty = await admin_tour_sync.tour_sync(_req(conn))
    assert empty["run"] is None and {c["state"] for c in empty["checks"]} == {"not_run"}
    assert len(empty["checks"]) == len(registry.CHECKS)
    tour, _version = await _tour(conn)
    await _checked(conn)
    got = await admin_tour_sync.tour_sync(_req(conn))
    row = next(c for c in got["checks"] if c["id"] == "tour_without_atoms")
    assert row["examples"] == [{"id": tour, "name": "Velmora Canal Walk"}] and row["repair"]["vi"]
    admin_tour_sync.TourSyncAnswer(**got)
    first = await admin_tour_sync.run_now(_req(conn), x_admin_user_id="zz")
    assert first["created"] and (await admin_tour_sync.run_now(_req(conn), x_admin_user_id="zz")) == {
        "job_id": first["job_id"], "created": False}
    assert (await admin_tour_sync.tour_sync(_req(conn)))["active_job_id"] == first["job_id"]


@pytest.mark.asyncio
async def test_today_shows_the_failing_checks_to_the_tech_lead_only(conn):  # noqa: F811
    await _clear(conn)
    lead = admin_my_work.Viewer(role="admin", perms=frozenset())
    assert await admin_my_work.tour_sync_open(conn, lead) is None
    await _checked(conn)
    await _tour(conn)
    await _checked(conn)
    first = (await store.latest(conn))["started_at"]
    await _checked(conn)
    await _queue(conn)
    await _checked(conn)                                        # proves nothing: the failure before it still stands
    assert await admin_my_work.tour_sync_open(conn, lead) == {"count": 1, "oldest_at": first}
    for other in (admin_my_work.Viewer(role="admin", perms=frozenset(), is_business_owner=True),
                  admin_my_work.Viewer(role="content_lead", perms=frozenset())):
        assert await admin_my_work.tour_sync_open(conn, other) is None
    await _clear(conn)
    await _checked(conn)
    assert await admin_my_work.tour_sync_open(conn, lead) is None


# ── the wave ────────────────────────────────────────────────────────────────────────────────────────────────────

async def _wave(conn, tour: str) -> str:  # noqa: F811
    return str(await conn.fetchval("INSERT INTO shared.rerun_wave (name, expected_tour_ids, created_at) VALUES "
                                   "('zz1428', $1::uuid[], now() - interval '1 hour') RETURNING id", [uuid.UUID(tour)]))


async def _close(conn, wave, reason=None, who=ADMIN):  # noqa: F811
    body = admin_waves.WaveClose(reason=reason) if reason else None
    return await admin_waves.close_wave(wave, _req(conn), body, x_admin_secret="x", x_admin_user_id="zz", principal=who)


async def _refused(conn, wave, **kw) -> dict:  # noqa: F811
    with pytest.raises(HTTPException) as e:
        await _close(conn, wave, **kw)
    assert e.value.status_code == 409 and e.value.detail["error"] == "tour_sync_not_clean"
    assert await conn.fetchval("SELECT status FROM shared.rerun_wave WHERE id = $1::uuid", wave) == "open"
    return e.value.detail


@pytest.mark.asyncio
async def test_a_wave_closes_only_on_a_run_that_passed_after_its_last_job(conn):  # noqa: F811
    await _clear(conn)
    tour, version = await _tour(conn)
    wave = await _wave(conn, tour)
    assert (await _refused(conn, wave))["reason"] == "no_run_after_the_wave"
    job = await conn.fetchval("INSERT INTO shared.job (kind, payload, status, locked_by, locked_until) VALUES "
                              "('a3_atomize', $1::jsonb, 'running', 'w', now()) RETURNING id",
                              json.dumps({"tour_id": tour, "version_id": version}))
    assert (await _refused(conn, wave))["reason"] == "jobs_running"
    await conn.execute("UPDATE shared.job SET status = 'succeeded', finished_at = now() - interval '5 minutes' "
                       "WHERE id = $1", job)
    await _checked(conn)
    refused = await _refused(conn, wave)
    assert refused["reason"] == "checks_failed" and [f["id"] for f in refused["failing"]] == ["tour_without_atoms"]
    assert refused["failing"][0]["examples"] == [tour] and refused["may_close_with_reason"] is True
    await conn.execute("INSERT INTO acp_contract.tour_atoms (atom_id, tour_id, text, itinerary_day) "
                       "VALUES ($1, $2::uuid, 'x', 1)", f"zz{tour}", tour)
    passed = (await _checked(conn))["run_id"]
    out = await _close(conn, wave, who=LEAD)
    assert out["status"] == "closed" and out["close"]["run_id"] == passed and out["close"]["override_reason"] is None
    assert (await _close(conn, wave))["close"]["run_id"] == passed           # a second call changes nothing


@pytest.mark.asyncio
async def test_an_administrator_may_close_with_a_written_reason(conn):  # noqa: F811
    await _clear(conn)
    tour, _version = await _tour(conn)
    wave = await _wave(conn, tour)
    await _checked(conn)
    why = "The one tour left is a test upload"
    refused = await _refused(conn, wave, reason=why, who=LEAD)
    assert refused["may_close_with_reason"] is False and "administrator" in refused["reason_refused"]
    with pytest.raises(ValidationError):
        admin_waves.WaveClose(reason="   no   ok   "[:11])
    out = await _close(conn, wave, reason=why)
    assert out["close"]["override_reason"] == why and out["close"]["run_id"] is None
    assert out["close"]["failing"] == [{"id": "tour_without_atoms", "n": 1}] and out["close"]["closed_by"] == "admin:zz"
    listed = await admin_waves.list_waves(_req(conn), status="closed", limit=50, x_admin_secret="x")
    assert next(w for w in listed["data"] if w["id"] == wave)["close"]["override_reason"] == why
    report = await admin_waves.wave_report_endpoint(wave, _req(conn), x_admin_secret="x")
    assert report["wave"]["close"]["override_reason"] == why
    shown = (await admin_tour_sync.tour_sync(_req(conn)))["closed_with_reason"]
    assert [(w["name"], w["reason"], w["failing"]) for w in shown] == [("zz1428", why, 1)]
