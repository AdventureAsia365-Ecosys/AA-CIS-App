"""AA-1305 on real Postgres: a tour rewrite run lives in the job queue, not in the browser tab.

One start queues every tour in order, the SEO prefetch first; the same key never queues twice; one tour that cannot be
rewritten queues nothing; the claim runs as many tours of a run as the setting says, and a run at its limit does not
hold back other work; Stop cancels only the tours that never started; the limits and the sending-for-approval rule
hold. A fake runner (claim + complete) stands in for the worker. Invented tours only; no model is called."""
import asyncio
import json
import os
import sys
import uuid
from types import SimpleNamespace

import asyncpg
import pytest
import pytest_asyncio
from fastapi import HTTPException

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.insert(0, os.path.dirname(__file__))
os.environ.setdefault("JWT_SECRET", "test-secret-not-used-to-sign-anything-real")
from conftest import BATCH_ID, DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402
from api.core.staff_authz import principal_from_role  # noqa: E402
from api.routers.admin_pipeline import TourRunRequest, _publish, rewrite_runs as api, runs  # noqa: E402
from services.content_generation import human_lock, s1_daily_cap, s1_rewrite_run as service  # noqa: E402
from shared import settings  # noqa: E402
from shared.jobs import backlog, lanes, queue  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
MASTER = "00000000-0000-0000-0000-000000000001"
TOURS = [f"00000000-0000-4000-8000-00000a1305{n:02d}" for n in range(8)]
KEY = "00000000-0000-4000-8000-0000a13050ff"
LEAD, WRITER = "71305000-0000-4000-8000-0000000000a1", "71305000-0000-4000-8000-0000000000b2"
CAPS = {"s1_rewrite": 6, "t9_write": 1}


@pytest_asyncio.fixture
async def pool(monkeypatch):
    monkeypatch.setattr(api, "verify_admin_secret", lambda _s: None)
    monkeypatch.setattr(runs, "verify_admin_secret", lambda _s: None)
    monkeypatch.setattr(_publish, "_principal", lambda r: principal_from_role(r.role))
    monkeypatch.setattr(lanes, "rewrite_run_parallel", lambda: 3)
    p = await asyncpg.create_pool(DSN, min_size=1, max_size=8)
    clean = ("DELETE FROM shared.job", "DELETE FROM silver_aa_internal.raw_tours WHERE src_name LIKE 'zz1305%'")
    for sql in clean:
        await p.execute(sql)
    for n, tour in enumerate(TOURS):
        await p.execute(
            "INSERT INTO silver_aa_internal.raw_tours (tour_id, tenant_id, batch_id, src_name, country, duration, "
            "source_status, src_itineraries) VALUES ($1::uuid, $2::uuid, $3::uuid, $4, 'Vietnam', '2 days', 'active', "
            "'Day 1: Walk to Quenna. Day 2: Home.')", tour, MASTER, str(BATCH_ID), f"zz1305 Quenna Walk {n}")
    yield p
    for sql in clean:
        await p.execute(sql)
    await p.close()


def _request(pool, person=LEAD, role="content_lead"):
    identity = SimpleNamespace(admin_id=person, auth="cognito")
    return SimpleNamespace(headers={}, scope={"state": {"staff_identity": identity}}, role=role,
                           app=SimpleNamespace(state=SimpleNamespace(pool=pool)))


async def _start(pool, tours, *, key=KEY, seo="standard", **who):
    body = api.RewriteRunStart(client_key=key, tour_ids=tours, seo_mode=seo)
    return json.loads((await api.start_rewrite_run(body, _request(pool, **who))).body)


async def _refused(pool, tours, **kw):
    with pytest.raises(HTTPException) as e:
        await _start(pool, tours, **kw)
    return e.value


async def _claim(pool):
    return await queue.claim(pool, "zz1305-w", CAPS, 60)


async def _claim_all(pool):
    out = []
    while (job := await _claim(pool)) is not None:
        out.append(job)
    return out


async def _finish(pool, job, **result):
    assert await queue.complete(pool, job.id, "zz1305-w", {"version_id": str(uuid.UUID(int=1305)), **result}, 0.0)


async def _queued(pool):
    return await pool.fetchval("SELECT count(*) FROM shared.job")


@pytest.mark.asyncio
async def test_one_request_queues_every_tour_in_order_with_the_prefetch_first(pool):
    out = await _start(pool, TOURS[:5])
    assert out["created"] is True and out["run"]["counts"]["queued"] == 5 and out["run"]["mine"] is True
    assert [t["tour_id"] for t in out["run"]["tours"]] == TOURS[:5] and out["run"]["seo_data"] == "queued"
    rows = await pool.fetch("SELECT kind, payload, created_by, max_attempts FROM shared.job ORDER BY run_after")
    assert [r["kind"] for r in rows] == ["s1_seo_prefetch"] + ["s1_rewrite"] * 5
    assert json.loads(rows[0]["payload"])["tour_ids"] == TOURS[:5]
    first = json.loads(rows[1]["payload"])
    assert first["tour_id"] == TOURS[0] and first["batch_id"] == str(BATCH_ID) and first["tenant_id"] == MASTER
    assert first["hold_for_approval"] is False and first["started_by"] == f"admin:{LEAD}" and first["cap_usd"] > 0
    assert {r["created_by"] for r in rows} == {f"admin:{LEAD}"} and rows[1]["max_attempts"] == 1


@pytest.mark.asyncio
async def test_the_run_without_seo_data_buys_none(pool):
    out = await _start(pool, TOURS[:1], seo="minimal")
    assert out["run"]["seo_data"] is None and await _queued(pool) == 1


@pytest.mark.asyncio
async def test_a_double_click_and_a_retry_return_the_same_run(pool):
    both = await asyncio.gather(_start(pool, TOURS[:3]), _start(pool, TOURS[:3]))
    assert sorted(o["created"] for o in both) == [False, True]
    assert both[0]["run"]["run_id"] == both[1]["run"]["run_id"] and await _queued(pool) == 4
    for job in await _claim_all(pool):
        await _finish(pool, job)
    again = await _start(pool, TOURS[:3])                       # a retry long after: still the finished run
    assert again["created"] is False and again["run"]["active"] is False and await _queued(pool) == 4
    assert (await _refused(pool, TOURS[:2])).detail["code"] == "client_key_used"
    other = await _start(pool, TOURS[4:5], person=WRITER)       # another person's same key is another run
    assert other["created"] is True and other["run"]["run_id"] != again["run"]["run_id"]


@pytest.mark.asyncio
async def test_one_tour_that_cannot_run_queues_nothing_and_says_why(pool, monkeypatch):
    await pool.execute("UPDATE silver_aa_internal.raw_tours SET source_status = 'trashed' WHERE tour_id = $1::uuid",
                       TOURS[1])
    await queue.enqueue(pool, "s1_rewrite", {"tour_id": TOURS[2]})          # a Regenerate on its way
    await queue.enqueue(pool, "s1_batch_ingest", {"tour_ids": [TOURS[3]]})
    await queue.enqueue(pool, "llm_batch", {"consumer": "s1_attempt1", "tour_ids": [TOURS[4]]})
    await queue.enqueue(pool, "llm_batch", {"consumer": "a3_atomize", "tour_ids": [TOURS[6]]})   # no rewrite

    async def locks(_conn, ids):
        return {TOURS[5]: {"locked": True}} if TOURS[5] in ids else {}

    monkeypatch.setattr(human_lock, "locks_of", locks)
    unknown = "00000000-0000-4000-8000-00000a130599"
    e = await _refused(pool, [*TOURS[:7], unknown])
    assert e.status_code == 409 and e.detail["code"] == "tours_refused"
    assert {t["tour_id"]: t["reason"] for t in e.detail["tours"]} == {
        TOURS[1]: "not_available", TOURS[2]: "in_progress", TOURS[3]: "in_progress", TOURS[4]: "in_progress",
        TOURS[5]: "locked", unknown: "not_available"}
    assert e.detail["tours"][0]["name"] == "zz1305 Quenna Walk 1" and await _queued(pool) == 4


@pytest.mark.asyncio
async def test_two_people_cannot_take_the_same_tour(pool):
    got = await asyncio.gather(_start(pool, TOURS[:3]), _start(pool, TOURS[2:5], person=WRITER),
                               return_exceptions=True)
    refused = [g for g in got if isinstance(g, HTTPException)]
    assert len(refused) == 1 and [t["tour_id"] for t in refused[0].detail["tours"]] == [TOURS[2]]
    assert await pool.fetchval("SELECT count(*) FROM shared.job WHERE payload ->> 'tour_id' = $1", TOURS[2]) == 1


async def _regenerate(pool, tour, batch="b-1", **who):
    req = TourRunRequest(tour_id=tour, batch_id=batch, tenant_id=MASTER)
    return json.loads((await runs.run_tour_async(req, _request(pool, **who), x_admin_secret="s")).body)


async def _regenerate_refused(pool, tour, **kw):
    with pytest.raises(HTTPException) as e:
        await _regenerate(pool, tour, **kw)
    assert e.value.status_code == 409 and e.value.detail["code"] == "tours_refused"
    [refused] = e.value.detail["tours"]
    assert refused["reason"] == "in_progress" and refused["name"].startswith("zz1305 Quenna Walk")


@pytest.mark.asyncio
async def test_regenerate_refuses_a_tour_a_run_holds_and_allows_it_when_the_run_is_over(pool):
    run_id = (await _start(pool, TOURS[:4], seo="minimal"))["run"]["run_id"]
    taken = await _claim_all(pool)                              # three at work, the fourth waits
    for tour in (TOURS[0], TOURS[3], TOURS[0].upper(), TOURS[0].replace("-", "")):
        await _regenerate_refused(pool, tour)
    assert await _queued(pool) == 4
    assert (await _regenerate(pool, TOURS[7]))["dedup"] is False                            # a tour of no run
    await _finish(pool, taken[0])
    assert await queue.fail(pool, taken[1], "zz1305-w", "boom", retryable=False, cost_usd=0.0) == "failed"
    await api.stop_rewrite_run(uuid.UUID(run_id), _request(pool))
    await _regenerate_refused(pool, TOURS[2])                   # the run was stopped, this tour is still at work
    for tour in (TOURS[0], TOURS[1], TOURS[3]):                 # done, failed, cancelled
        assert (await _regenerate(pool, tour))["status"] == "queued"


@pytest.mark.asyncio
async def test_regenerate_refuses_a_tour_of_a_batch_or_of_another_regenerate_but_not_its_own_double_click(pool):
    await queue.enqueue(pool, "s1_batch_ingest", {"tour_ids": [TOURS[3]]})                  # a job without a key
    await _regenerate_refused(pool, TOURS[3])
    both = await asyncio.gather(_regenerate(pool, TOURS[0]), _regenerate(pool, TOURS[0]))
    assert sorted(o["dedup"] for o in both) == [False, True] and both[0]["job_id"] == both[1]["job_id"]
    await _regenerate_refused(pool, TOURS[0], batch="b-2")
    assert await _queued(pool) == 2


@pytest.mark.asyncio
async def test_a_regenerate_with_another_spelling_of_the_id_still_holds_the_tour(pool):
    for tour, spelled in ((TOURS[0], TOURS[0].upper()), (TOURS[1], TOURS[1].replace("-", ""))):
        first = await _regenerate(pool, spelled)
        assert (await _regenerate(pool, tour))["job_id"] == first["job_id"]                 # its own double click
        await _regenerate_refused(pool, tour, batch="b-2")
        with pytest.raises(HTTPException) as e:
            await _start(pool, [tour], seo="minimal")
        assert e.value.detail["code"] == "tours_refused"
    assert await _queued(pool) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("who", [{}, {"person": WRITER, "role": "content"}], ids=["lead", "limited_writer"])
async def test_a_regenerate_and_a_run_start_at_the_same_moment_queue_one_rewrite(pool, who):
    for n, tour in enumerate(TOURS[:4]):
        got = await asyncio.gather(_start(pool, [tour], key=TOURS[n], seo="minimal"), _regenerate(pool, tour, **who),
                                   _regenerate(pool, tour, batch="b-2"), return_exceptions=True)
        refused = [g for g in got if isinstance(g, HTTPException)]
        assert len(refused) == 2 and {g.detail["code"] for g in refused} == {"tours_refused"}, got
        assert await pool.fetchval("SELECT count(*) FROM shared.job WHERE payload ->> 'tour_id' = $1", tour) == 1


@pytest.mark.asyncio
async def test_a_run_over_the_size_limit_is_refused(pool, monkeypatch):
    real = settings.aget

    async def two(key, *a, **k):
        return 2 if key == service.MAX_TOURS_SETTING else await real(key, *a, **k)

    monkeypatch.setattr(settings, "aget", two)
    e = await _refused(pool, TOURS[:3])
    assert e.status_code == 422 and (e.detail["code"], e.detail["max_tours"]) == ("too_many_tours", 2)
    assert await _queued(pool) == 0
    assert (await _start(pool, [TOURS[0], TOURS[0], TOURS[1]]))["run"]["total"] == 2      # each tour once


@pytest.mark.asyncio
async def test_the_claim_runs_as_many_tours_of_a_run_as_the_setting_says(pool, monkeypatch):
    await _start(pool, TOURS[:6])
    taken = await _claim_all(pool)
    assert [j.payload["tour_id"] for j in taken] == TOURS[:3]
    due = {r["kind"]: r["n"] for r in await pool.fetch(backlog.QUEUED_DUE_SQL)}
    assert "s1_rewrite" not in due                              # they wait for their own run: not a starved queue
    await queue.enqueue(pool, "s1_rewrite", {"tour_id": TOURS[7]})
    await _start(pool, TOURS[6:7], person=WRITER)
    assert [j.payload["tour_id"] for j in await _claim_all(pool)] == [TOURS[7], TOURS[6]]   # other work goes on
    await _finish(pool, taken[1])
    assert [j.payload["tour_id"] for j in await _claim_all(pool)] == [TOURS[3]]             # one ends, the next starts
    monkeypatch.setattr(lanes, "rewrite_run_parallel", lambda: 4)                           # read at every claim
    assert [j.payload["tour_id"] for j in await _claim_all(pool)] == [TOURS[4]]


@pytest.mark.asyncio
async def test_stop_cancels_the_waiting_tours_and_leaves_the_running_ones(pool):
    run_id = (await _start(pool, TOURS[:6]))["run"]["run_id"]
    taken = await _claim_all(pool)
    await queue.release(pool, taken[2].id, "zz1305-w", None)    # a deploy put a started tour back in the queue
    out = await api.stop_rewrite_run(uuid.UUID(run_id), _request(pool))
    assert out["stopped"] == 3 and out["run"]["can_stop"] is False
    assert [t["status"] for t in out["run"]["tours"]] == ["running"] * 3 + ["stopped"] * 3
    prefetch = await pool.fetchrow("SELECT status, payload FROM shared.job WHERE kind = 's1_seo_prefetch'")
    assert prefetch["status"] == "queued" and json.loads(prefetch["payload"])["tour_ids"] == TOURS[:3]
    assert await pool.fetchval("SELECT bool_or(cancel_requested) FROM shared.job WHERE status = 'running'") is False
    assert [j.payload["tour_id"] for j in await _claim_all(pool)] == [TOURS[2]]             # it goes on by itself
    for job in taken:
        await _finish(pool, job, outcome="published")
    [run] = (await api.list_rewrite_runs(_request(pool)))["runs"]
    assert run["active"] is False and run["finished_at"] and run["counts"] == {
        "queued": 0, "running": 0, "done": 3, "failed": 0, "stopped": 3, "skipped": 0}
    assert (await api.stop_rewrite_run(uuid.UUID(run_id), _request(pool)))["stopped"] == 0


@pytest.mark.asyncio
async def test_a_run_stopped_before_it_began_buys_no_seo_data(pool):
    run_id = (await _start(pool, TOURS[:2]))["run"]["run_id"]
    await api.stop_rewrite_run(uuid.UUID(run_id), _request(pool))
    assert {r["status"] for r in await pool.fetch("SELECT status FROM shared.job")} == {"cancelled"}
    async with pool.acquire() as conn:
        today = s1_daily_cap.day_start(await conn.fetchval("SELECT now()"))
        usage = await s1_daily_cap.read_usage(conn, f"admin:{LEAD}", today)
    assert usage.tours_used == 0


@pytest.mark.asyncio
async def test_another_person_sees_the_run_and_only_a_publisher_or_its_starter_stops_it(pool):
    lead_run = (await _start(pool, TOURS[:1]))["run"]["run_id"]
    writer = {"person": WRITER, "role": "content"}
    [seen] = (await api.list_rewrite_runs(_request(pool, **writer)))["runs"]
    assert seen["run_id"] == lead_run and seen["mine"] is False and seen["can_stop"] is False
    with pytest.raises(HTTPException) as e:
        await api.stop_rewrite_run(uuid.UUID(lead_run), _request(pool, **writer))
    assert e.value.status_code == 403 and e.value.detail["code"] == "not_your_run"
    own = (await _start(pool, TOURS[1:2], **writer))["run"]
    assert own["can_stop"] is True
    assert (await api.stop_rewrite_run(uuid.UUID(own["run_id"]), _request(pool)))["stopped"] == 1    # a lead may
    with pytest.raises(HTTPException) as gone:
        await api.stop_rewrite_run(uuid.UUID(KEY), _request(pool))
    assert gone.value.status_code == 404


@pytest.mark.asyncio
async def test_a_writer_run_waits_for_approval_and_counts_against_the_daily_limit(pool, monkeypatch):
    async def limits():
        return 3, 10.0

    monkeypatch.setattr(s1_daily_cap, "_limits", limits)
    writer = {"person": WRITER, "role": "content"}
    e = await _refused(pool, TOURS[:4], **writer)
    assert e.status_code == 409 and e.detail["code"] == "daily_ai_limit" and await _queued(pool) == 0
    await _start(pool, TOURS[:3], **writer)
    held = await pool.fetch("SELECT payload ->> 'hold_for_approval' AS held FROM shared.job WHERE kind = 's1_rewrite'")
    assert [r["held"] for r in held] == ["true"] * 3
    assert (await _start(pool, TOURS[:3], **writer))["created"] is False        # a retry is not a new start
    assert (await _refused(pool, TOURS[4:5], key=TOURS[0], **writer)).detail["code"] == "daily_ai_limit"


@pytest.mark.asyncio
async def test_a_failed_insert_leaves_nothing_behind(pool, monkeypatch):
    real, calls = service.enqueue, []

    async def third_fails(*a, **k):
        calls.append(a)
        if len(calls) == 3:
            raise RuntimeError("connection lost")
        return await real(*a, **k)

    monkeypatch.setattr(service, "enqueue", third_fails)
    with pytest.raises(RuntimeError):
        await _start(pool, TOURS[:3])
    assert await _queued(pool) == 0


@pytest.mark.asyncio
async def test_the_settings_of_the_migration_are_the_compiled_defaults(pool):
    for key, default, lo, hi, approval in ((lanes.REWRITE_RUN_PARALLEL_KEY, 3, 1, 6, "single"),
                                           (service.MAX_TOURS_SETTING, 2000, 1, 5000, "maker_checker")):
        row = await pool.fetchrow("SELECT default_value::text AS d, min_value::int AS lo, max_value::int AS hi, label, "
                                  "description, approval, enforced, shared.setting_guide_complete(guide) AS guided "
                                  "FROM shared.setting_definition WHERE key = $1", key)
        have = settings.definition(key)
        assert json.loads(row["d"]) == default == have.default_value
        assert (row["lo"], row["hi"], row["approval"]) == (lo, hi, approval) and row["enforced"] and row["guided"]
        assert (row["label"], row["description"]) == (have.label, have.description)
