"""AA-1474 on real Postgres: tours atomized side by side, and the DB-time cap of the waves.

* the claim takes as many `a3_atomize` jobs as the cap says, never more;
* two runs of one tour never overlap (a re-claimed attempt beside the old thread), two tours do, and the segment stage
  runs one tour at a time;
* over the cap the items of an open wave stay queued and say why, a tour a person publishes and any other job are
  claimed, and the next hour the wave goes on; a pause by the cap is not taken for a pause by a person;
* a job of another kind that waits for a reason of its own (`waiting_for`) is never taken for a held one;
* a pause whose worker is gone is lifted by a worker that never held;
* a job queued while the cap holds counts as work under way for the tour sync check;
* the two settings of the migration are the compiled defaults, and the measuring script's queries run.
Invented ids only; no model is called."""
import asyncio
import json
import os
import sys
from datetime import timedelta
from unittest.mock import patch

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.insert(0, os.path.dirname(__file__))
from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402
from scripts.aa1474 import wave_db_time  # noqa: E402
from services.export import handler  # noqa: E402
from services.tour_sync import registry as tour_sync  # noqa: E402
from shared import settings  # noqa: E402
from shared.jobs import backlog, db_budget, lanes, queue  # noqa: E402
from shared.llm_client import capacity  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
TOURS = [f"00000000-0000-4000-8000-00000a1474{n:02d}" for n in range(6)]
CAPS = {"a3_atomize": 4, "s1_rewrite": 6, "revalidate": 1, "t9_write": 1}


@pytest_asyncio.fixture
async def pool(monkeypatch):
    monkeypatch.setattr(handler, "_connect_tour_lock", lambda: asyncpg.connect(DSN))
    monkeypatch.setattr(handler, "A3_TOUR_LOCK_POLL_SECONDS", 0.02)
    p = await asyncpg.create_pool(DSN, min_size=1, max_size=6)
    clean = ("DELETE FROM shared.job", "DELETE FROM shared.rerun_wave WHERE name LIKE 'zz1474%'")
    for sql in clean:
        await p.execute(sql)
    yield p
    for sql in clean:
        await p.execute(sql)
    await p.close()


async def _job(pool, tour=None, kind="a3_atomize", by="system:a3_publish"):
    job_id, _ = await queue.enqueue(pool, kind, {"tour_id": tour} if tour else {}, created_by=by)
    return job_id


async def _wave(pool, tours, name="zz1474"):
    return await pool.fetchval("INSERT INTO shared.rerun_wave (name, expected_tour_ids) VALUES ($1, $2::uuid[]) "
                               "RETURNING id::text", name, tours)


async def _claim_all(pool, **kw):
    out = []
    while (job := await queue.claim(pool, "zz1474-w", CAPS, 60, **kw)) is not None:
        out.append(job)
    return out


@pytest.mark.asyncio
async def test_the_claim_takes_as_many_tours_as_the_cap(pool):
    for tour in TOURS:
        await _job(pool, tour)
    taken = await _claim_all(pool)
    assert len(taken) == 4 and len({j.payload["tour_id"] for j in taken}) == 4


@pytest.mark.asyncio
async def test_one_tour_never_runs_twice_at_once_and_segments_go_one_by_one(pool):
    running, most, together, segments = {}, {}, [0], [0, 0]

    async def chain(tour_id, *a, segment_lock=False, should_stop=None, **k):
        running[tour_id] = running.get(tour_id, 0) + 1
        most[tour_id] = max(most.get(tour_id, 0), running[tour_id])
        together[0] = max(together[0], sum(running.values()))
        await asyncio.sleep(0.2)
        assert segment_lock is True
        async with handler.a3_segment_lock(tour_id, should_stop):
            segments[0] += 1
            segments[1] = max(segments[1], segments[0])
            await asyncio.sleep(0.05)
            segments[0] -= 1
        running[tour_id] -= 1
        return {}

    with patch.object(handler, "_a3_atomize_chain", chain):
        await asyncio.gather(*(handler._run_a3_atomize_background(t, {}, "", "v", reraise=True, tour_lock=True)
                               for t in (TOURS[0], TOURS[0], TOURS[1], TOURS[2])))
    assert set(most.values()) == {1}, "one tour ran twice at once"
    assert together[0] == 3 and segments[1] == 1


@pytest.mark.asyncio
async def test_a_run_stopped_while_it_waits_for_the_segment_lock_ends_as_stopped(pool):
    from services.acp_contract.a3_atomize import AtomizeStopped
    async with handler.a3_segment_lock(TOURS[0]):
        with pytest.raises(AtomizeStopped):
            async with handler.a3_segment_lock(TOURS[1], lambda: True):
                pass


@pytest.mark.asyncio
async def test_over_the_cap_the_wave_waits_and_everything_else_runs(pool, monkeypatch):
    now, cap, seconds = [0.0], [100], ["1000"]
    monkeypatch.setattr(db_budget, "cap_seconds", lambda: cap[0])
    budget = db_budget.DbBudget(clock=lambda: now[0])

    async def tick(value):
        now[0] += db_budget.CHECK_EVERY_S
        monkeypatch.setattr(db_budget, "DB_SECONDS_SQL", f"SELECT {value}::float")
        return await budget.tick(pool)

    wave = await _wave(pool, TOURS[:3])
    held = {await _job(pool, TOURS[0]), await _job(pool, TOURS[1], kind="s1_rewrite", by="admin:zz")}
    free = {await _job(pool, TOURS[2], by="admin:review_publish"), await _job(pool, TOURS[0], by="admin:review_approve"),
            await _job(pool, TOURS[1], kind="revalidate", by="admin:revalidate"), await _job(pool, TOURS[4]),
            await _job(pool, kind="t9_write")}
    assert await tick(seconds[0]) is False
    other_now = [0.0]
    other = db_budget.DbBudget(clock=lambda: other_now[0])          # a second live worker, no pause yet
    assert await other.tick(pool) is False
    assert await tick("1150") is True
    late = await _job(pool, TOURS[2])                              # queued after the check: held too
    assert {j.id for j in await _claim_all(pool, hold_wave_items=True)} == free
    await pool.execute("UPDATE shared.job SET status = 'succeeded', finished_at = now() WHERE status = 'running'")

    row = await pool.fetchrow("SELECT * FROM shared.rerun_wave WHERE id = $1::uuid", wave)
    assert row["paused_by"] == "db_time" and "150 of 100 seconds" in row["pause_reason"]
    waiting = await pool.fetch("SELECT id::text AS id, progress ->> 'wave_db_hold' AS why FROM shared.job "
                               "WHERE progress ? 'wave_db_hold'")
    assert {r["id"] for r in waiting} == held and {r["why"] for r in waiting} == {row["pause_reason"]}
    staff = await pool.fetchval(capacity._STAFF_PAUSED_SQL, ["capacity", "db_time"])
    assert staff == 0                                              # not a person's pause: no line is held
    assert await tick("1151") is True                              # the late job gets the text at the next check
    due = {r["kind"]: r["n"] for r in await pool.fetch(backlog.QUEUED_DUE_SQL)}
    assert due == {}                                               # they wait by design, not starved

    assert await db_budget.DbBudget(clock=lambda: 0.0).tick(pool) is True      # a new worker keeps the pause
    other_now[0] += db_budget.CHECK_EVERY_S
    monkeypatch.setattr(db_budget, "DB_SECONDS_SQL", "SELECT 1010::float")
    assert await other.tick(pool) is True                          # so does a running one that counted only 10 s
    cap[0] = 200
    assert await other.tick(pool) is False                         # a higher cap: its own count decides again
    hour = await pool.fetchval("SELECT date_trunc('hour', now(), 'UTC')")
    assert await pool.fetch(db_budget.PAUSE_SQL, "db_time", "zz", hour - timedelta(hours=1)) == []   # a late pause
    cap[0] = 100
    assert await tick("1152") is True
    await pool.execute("UPDATE shared.rerun_wave SET paused_at = paused_at - interval '1 hour' "
                       "WHERE id = $1::uuid", wave)
    assert await db_budget.DbBudget(clock=lambda: 0.0).tick(pool) is False     # the hour is over
    assert await pool.fetchval("SELECT paused_at FROM shared.rerun_wave WHERE id = $1::uuid", wave) is None
    taken = await _claim_all(pool)
    assert {j.id for j in taken} == held | {late}
    assert all("wave_db_hold" not in (j.progress or {}) for j in taken)


@pytest.mark.asyncio
async def test_a_job_that_waits_for_its_own_reason_is_not_held(pool, monkeypatch):
    """The research lane and the erasure saga write `waiting_for` on the job they put back in the queue."""
    caps = {"segment_research": 1, "tenant_erasure_saga": 1, "a3_atomize": 4}
    own = {"segment_research": {"phase": "waiting_research_lane", "waiting_for": "tour_paa"},
           "tenant_erasure_saga": {"phase": "apply", "waiting_for": ["tripplanner"]}}
    for kind in own:
        await _job(pool, kind=kind)
    for _ in own:
        job = await queue.claim(pool, "zz1474-w", caps, 60)
        assert await queue.reschedule(pool, job.id, "zz1474-w", 0, own[job.kind], None, max_count=9) == "queued"
    await _wave(pool, TOURS[:1])
    await _job(pool, TOURS[0])

    monkeypatch.setattr(db_budget, "cap_seconds", lambda: 0)
    assert await db_budget.DbBudget(clock=lambda: 0.0).tick(pool) is False      # the first check of a worker, no cap
    rows = await pool.fetch("SELECT kind, progress -> 'waiting_for' AS why FROM shared.job WHERE kind <> 'a3_atomize'")
    assert {r["kind"]: json.loads(r["why"]) for r in rows} == {k: p["waiting_for"] for k, p in own.items()}
    due = {r["kind"] for r in await pool.fetch(backlog.QUEUED_DUE_SQL)}
    assert due == {"segment_research", "tenant_erasure_saga", "a3_atomize"}     # a starved one is still seen
    taken = {(await queue.claim(pool, "zz1474-w", caps, 60, hold_wave_items=True)).kind for _ in own}
    assert taken == set(own)
    assert await queue.claim(pool, "zz1474-w", caps, 60, hold_wave_items=True) is None      # the wave item stays


@pytest.mark.asyncio
async def test_a_pause_whose_worker_is_gone_is_lifted_in_the_next_hour(pool, monkeypatch):
    monkeypatch.setattr(db_budget, "cap_seconds", lambda: 100)
    monkeypatch.setattr(db_budget, "DB_SECONDS_SQL", "SELECT 0::float")
    wave, now = await _wave(pool, TOURS[:1]), [0.0]
    job = await _job(pool, TOURS[0])
    survivor = db_budget.DbBudget(clock=lambda: now[0])
    assert await survivor.tick(pool) is False
    hour = await pool.fetchval("SELECT date_trunc('hour', now(), 'UTC')")
    await pool.fetch(db_budget.PAUSE_SQL, "db_time", db_budget.pause_reason(150, 100, hour), hour)
    await pool.execute(db_budget.MARK_JOBS_SQL, "zz")
    await pool.execute("UPDATE shared.rerun_wave SET paused_at = paused_at - interval '1 hour' "
                       "WHERE id = $1::uuid", wave)
    now[0] += db_budget.CHECK_EVERY_S
    assert await survivor.tick(pool) is False
    assert await pool.fetchval("SELECT paused_by FROM shared.rerun_wave WHERE id = $1::uuid", wave) is None
    assert not await pool.fetchval("SELECT progress ? 'wave_db_hold' FROM shared.job WHERE id = $1::uuid", job)


@pytest.mark.asyncio
async def test_a_wave_a_person_paused_is_left_to_that_person(pool, monkeypatch):
    monkeypatch.setattr(db_budget, "cap_seconds", lambda: 100)
    wave = await _wave(pool, TOURS[:1])
    await pool.execute("UPDATE shared.rerun_wave SET paused_at = now(), paused_by = 'admin:zz' "
                       "WHERE id = $1::uuid", wave)
    now = [0.0]
    budget = db_budget.DbBudget(clock=lambda: now[0])
    for value, over in (("0", False), ("500", True)):
        now[0] += db_budget.CHECK_EVERY_S
        monkeypatch.setattr(db_budget, "DB_SECONDS_SQL", f"SELECT {value}::float")
        assert await budget.tick(pool) is over
    monkeypatch.setattr(db_budget, "cap_seconds", lambda: 0)
    assert await budget.tick(pool) is False
    assert await pool.fetchval("SELECT paused_by FROM shared.rerun_wave WHERE id = $1::uuid", wave) == "admin:zz"


@pytest.mark.asyncio
@pytest.mark.parametrize("paused_by, state", [("db_time", "open"), ("tech lead", "paused")])
async def test_a_queued_job_is_at_work_for_the_tour_sync_check_while_the_cap_holds(pool, paused_by, state):
    """The cap holds only the wave's items, for an hour at most: a check must not prove a tour a queued job will move."""
    wave = await _wave(pool, [TOURS[0]])
    await _job(pool, TOURS[1], by="admin:review_approve")
    await pool.execute("UPDATE shared.rerun_wave SET paused_at = now(), paused_by = $2 WHERE id = $1::uuid",
                       wave, paused_by)
    async with pool.acquire() as conn:
        assert [(j["kind"], j["state"]) for j in await tour_sync.pipeline_jobs(conn)] == [("a3_atomize", state)]
        assert await tour_sync.queue_open(conn) == (1 if state == "open" else 0)


@pytest.mark.asyncio
async def test_the_counter_grows_with_the_work_of_this_login(pool):
    try:
        before = await pool.fetchval(db_budget.DB_SECONDS_SQL)
    except asyncpg.ObjectNotInPrerequisiteStateError as e:
        # The extension exists but the server does not preload it (CI). The query was still parsed and planned against
        # the real function, so a wrong column or name fails here instead of skipping.
        pytest.skip(f"pg_stat_statements is not preloaded here: {e}")
    await pool.execute("SELECT pg_sleep(0.2)")
    assert await pool.fetchval(db_budget.DB_SECONDS_SQL) >= before + 0.2


@pytest.mark.asyncio
async def test_the_settings_are_the_compiled_defaults(pool):
    for key, default, lo, hi in ((lanes.ATOMIZE_PARALLEL_KEY, 1, 1, 4), (db_budget.CAP_KEY, 0, 0, 7200)):
        row = await pool.fetchrow("SELECT default_value::text AS d, min_value::int AS lo, max_value::int AS hi, "
                                  "approval, enforced, shared.setting_guide_complete(guide) AS guided "
                                  "FROM shared.setting_definition WHERE key = $1", key)
        assert json.loads(row["d"]) == default == settings.definition(key).default_value
        assert (row["lo"], row["hi"], row["approval"]) == (lo, hi, "single") and row["enforced"] and row["guided"]


@pytest.mark.asyncio
async def test_the_measuring_script_reads_a_wave(pool):
    wave = await _wave(pool, TOURS[:2])
    # One clock reading for the three rows: a now() per statement adds the time between the inserts to wall_seconds.
    base = await pool.fetchval("SELECT now()")
    for tour, start, end in ((TOURS[0], 100, 40), (TOURS[1], 90, 10), (TOURS[1], 50, 5)):
        await pool.execute(
            "INSERT INTO shared.job (kind, payload, status, attempt, started_at, finished_at, progress) VALUES "
            "('a3_atomize', jsonb_build_object('tour_id', $1::text), 'succeeded', 1, $4::timestamptz, "
            " $4::timestamptz - make_interval(secs => $3), jsonb_build_object('attempt_started_at', "
            " $4::timestamptz - make_interval(secs => $2)))", tour, float(start), float(end), base)
    async with pool.acquire() as conn:
        out = await wave_db_time.report(conn, {"WAVE": wave, "ESTIMATE": "10"})
    assert out["atomize"]["jobs"] == 3 and out["atomize"]["tours"] == 2
    assert out["atomize"]["wall_seconds"] == 95.0 and out["atomize"]["side_by_side_max"] == 3
    assert out["doubles"] == {"atoms": 0, "atoms_in_two_segments": 0, "overlapping_runs_of_a_tour": 1}
    assert out["estimate"] == {"error": "no atomized tour with ledger rows in the last 30 days"}
