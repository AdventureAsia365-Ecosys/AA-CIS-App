"""AA-1474 — tours atomized side by side (a setting read at claim time) and the DB-time cap of the AI waves."""
from __future__ import annotations

import ast
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

import services.jobs  # noqa: F401 — registers the kinds
from api.routers import admin_job_runner
from scripts.aa1474 import wave_db_time
from shared import settings
from shared.jobs import backlog, db_budget, lanes, wave_items, worker
from shared.jobs.registry import get_kind

HOUR = datetime(2027, 1, 5, 10, tzinfo=timezone.utc)
API = Path(__file__).resolve().parents[3] / "api"


# ── the parallel setting ─────────────────────────────────────────────────────────────────────

def test_atomize_runs_one_tour_at_a_time_by_default_and_up_to_four_by_setting(monkeypatch):
    kind = get_kind("a3_atomize")
    assert (settings.definition(lanes.ATOMIZE_PARALLEL_KEY).default_value, kind.concurrency, kind.cap()) == (1, 4, 1)
    for value, cap in ((4, 4), (3, 3), (9, 4), (0, 1)):
        monkeypatch.setattr(settings, "get", lambda key, tenant_id=None, v=value: v)
        assert kind.cap() == cap        # read at every claim: no restart


def test_an_unreadable_setting_means_one_tour_and_no_cap(monkeypatch):
    def broken(key, tenant_id=None):
        raise RuntimeError("settings down")
    monkeypatch.setattr(settings, "get", broken)
    assert get_kind("a3_atomize").cap() == 1
    assert db_budget.cap_seconds() == 0


def test_every_person_publish_names_an_actor_the_cap_never_holds():
    """Every process_export call of the API but the automatic publish passes one of PERSON_PUBLISH_ACTORS."""
    seen = set()
    for path in sorted(API.rglob("*.py")):
        for call in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(call, ast.Call) or getattr(call.func, "id", getattr(call.func, "attr", "")) != "process_export":
                continue
            kw = {k.arg: k.value for k in call.keywords}
            if getattr(kw.get("contract_exit"), "value", None) == "auto_publish":
                continue
            where = f"{path.name}:{call.lineno}"
            assert "atomize_created_by" in kw, where
            value = kw["atomize_created_by"]
            branches = [value.body, value.orelse] if isinstance(value, ast.IfExp) else [value]
            actors = {getattr(b, "value", None) for b in branches}
            assert actors <= set(wave_items.PERSON_PUBLISH_ACTORS), (where, actors)
            seen |= actors
    assert seen == set(wave_items.PERSON_PUBLISH_ACTORS)


# ── the cap ──────────────────────────────────────────────────────────────────────────────────

class _Conn:
    def __init__(self):
        self.hour, self.open, self.passed_cap, self.any_pause, self.seconds = HOUR, 1, 0, False, 1000.0
        self.readings, self.sql = 0, []

    async def fetchrow(self, sql, *args):
        return {"hour": self.hour, "open_waves": self.open, "passed_cap": self.passed_cap,
                "any_pause": self.any_pause}

    async def fetchval(self, sql, *args):
        self.readings += 1
        if isinstance(self.seconds, Exception):
            raise self.seconds
        return self.seconds

    async def fetch(self, sql, *args):
        self.sql.append((sql, args))
        return []

    async def execute(self, sql, *args):
        self.sql.append((sql, args))

    @asynccontextmanager
    async def transaction(self):
        yield

    @asynccontextmanager
    async def acquire(self):
        yield self

    def last(self, sql):
        return next((a for s, a in reversed(self.sql) if s == sql), None)


class _World:
    def __init__(self):
        self.conn, self.now, self.cap = _Conn(), 0.0, 100
        self.budget = db_budget.DbBudget(clock=lambda: self.now)

    async def tick(self, used=0.0):
        """One minute later, ``used`` more seconds of statement time."""
        self.now += db_budget.CHECK_EVERY_S
        if not isinstance(self.conn.seconds, Exception):
            self.conn.seconds += used
        return await self.budget.tick(self.conn)


@pytest.fixture
def world(monkeypatch):
    w = _World()
    monkeypatch.setattr(db_budget, "cap_seconds", lambda: w.cap)
    return w


@pytest.mark.asyncio
async def test_over_the_cap_the_wave_waits_and_goes_on_in_the_next_hour(world):
    assert await world.tick() is False
    assert await world.tick(used=60) is False
    assert await world.tick(used=45) is True
    assert "105 of 100 seconds" in world.conn.last(db_budget.PAUSE_SQL)[1]
    assert "11:00 UTC" in world.conn.last(db_budget.MARK_JOBS_SQL)[0]
    world.conn.hour = HOUR + timedelta(hours=1)
    assert await world.tick(used=5) is False
    assert world.conn.last(db_budget.RESUME_SQL) == ("db_time",) and world.conn.last(db_budget.CLEAR_JOBS_SQL) == ()


@pytest.mark.asyncio
async def test_no_cap_reads_nothing_and_a_removed_cap_lifts_the_pause_at_once(world):
    world.cap = 0
    for _ in range(3):
        assert await world.tick() is False
    assert world.conn.readings == 0
    world.cap = 100
    await world.tick()
    assert await world.tick(used=200) is True
    world.cap = 0
    assert await world.budget.tick(world.conn) is False      # no wait for the next minute
    assert world.conn.last(db_budget.RESUME_SQL) == ("db_time",)


@pytest.mark.asyncio
async def test_a_higher_cap_lifts_the_pause(world):
    await world.tick()
    assert await world.tick(used=150) is True
    world.cap = 500
    assert await world.budget.tick(world.conn) is False


@pytest.mark.asyncio
async def test_a_failed_reading_holds_nothing_and_lifts_the_pause(world):
    await world.tick()
    assert await world.tick(used=150) is True
    world.conn.seconds = RuntimeError("pg_stat_statements is not loaded")
    world.conn.sql.clear()
    assert await world.tick() is False
    assert world.conn.last(db_budget.RESUME_SQL) == ("db_time",)


@pytest.mark.asyncio
async def test_time_used_while_no_cap_was_set_is_not_charged_to_the_hour_of_the_next_cap(world):
    await world.tick()
    world.cap = 0
    for n in range(1, 4):
        world.conn.hour = HOUR + timedelta(hours=n)
        assert await world.tick(used=1000) is False
    world.cap = 300
    assert await world.tick(used=1000) is False
    assert await world.tick(used=290) is False
    assert await world.tick(used=15) is True
    assert "305 of 300 seconds" in world.conn.last(db_budget.PAUSE_SQL)[1]


@pytest.mark.asyncio
async def test_failed_readings_over_an_hour_boundary_leave_no_old_baseline(world):
    await world.tick()
    seconds, world.conn.seconds = world.conn.seconds, RuntimeError("no reading")
    assert await world.tick() is False
    world.conn.hour = HOUR + timedelta(hours=1)
    assert await world.tick() is False
    world.conn.seconds = seconds + 500
    assert await world.tick() is False
    assert await world.tick(used=101) is True


@pytest.mark.asyncio
async def test_a_check_that_comes_late_starts_from_a_new_reading(world):
    await world.tick()
    await world.tick(used=60)
    world.now += db_budget.STALE_AFTER_S
    assert await world.tick(used=500) is False
    assert await world.tick(used=45) is True                  # the 60 s of this hour still count


@pytest.mark.asyncio
async def test_the_counter_is_read_once_a_minute_and_only_with_an_open_wave(world):
    world.conn.open = 0
    await world.tick()
    assert world.conn.readings == 0
    world.conn.open = 1
    await world.tick()
    for _ in range(5):
        await world.budget.tick(world.conn)
    assert world.conn.readings == 1


@pytest.mark.asyncio
async def test_a_counter_that_falls_gives_no_time_back(world):
    await world.tick()
    await world.tick(used=80)
    assert await world.tick(used=-500) is False
    assert await world.tick(used=25) is True


@pytest.mark.asyncio
async def test_a_new_worker_keeps_the_pause_of_this_hour(world):
    world.conn.passed_cap = 100
    assert await world.tick() is True
    assert await world.tick() is True
    world.conn.hour, world.conn.passed_cap = HOUR + timedelta(hours=1), 0
    assert await world.tick() is False


@pytest.mark.asyncio
async def test_a_running_worker_honours_a_pause_another_worker_makes_later(world):
    assert await world.tick() is False
    assert await world.tick(used=20) is False                 # its own count is far below the cap
    world.conn.passed_cap = 100
    assert await world.tick(used=5) is True
    assert "100 seconds an hour" in world.conn.last(db_budget.MARK_JOBS_SQL)[0]
    assert await world.tick(used=5) is True
    world.cap = 60                                            # lower: that much was used, it still holds
    assert await world.tick() is True
    world.cap = 200
    assert await world.tick() is False
    world.conn.passed_cap = 100                               # a worker that has not read the new cap yet pauses again
    assert await world.tick() is False


@pytest.mark.asyncio
async def test_a_removed_cap_ends_the_pause_of_another_worker(world):
    world.conn.passed_cap = 100
    assert await world.tick() is True
    world.cap = 0
    assert await world.tick() is False
    assert world.conn.last(db_budget.RESUME_SQL) == ("db_time",)


@pytest.mark.asyncio
async def test_a_pause_left_by_a_worker_that_is_gone_is_lifted(world):
    assert await world.tick() is False
    world.conn.sql.clear()
    assert await world.tick() is False
    assert world.conn.sql == []                               # nothing to lift: no write every minute
    world.conn.hour, world.conn.any_pause = HOUR + timedelta(hours=1), True     # paused late in the last hour
    assert await world.tick() is False
    assert world.conn.last(db_budget.RESUME_SQL) == ("db_time",) and world.conn.last(db_budget.CLEAR_JOBS_SQL) == ()


# ── the cap other readers show ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize("stored, in_force, starved", [(4, 1, False), (1, 4, True), (1, 1, False)])
def test_the_backlog_sample_uses_the_cap_in_force_not_the_one_of_the_worker_start(monkeypatch, stored, in_force, starved):
    monkeypatch.setattr(lanes.settings, "get", lambda key, tenant_id=None: in_force)
    kind = {"a3_atomize": get_kind("a3_atomize")}
    monkeypatch.setattr(backlog, "overdue_factor", lambda: 2.0)
    ago = {n: HOUR - timedelta(seconds=n) for n in (5, 60, 900, 3600)}
    w = {"worker_id": "w", "alive": True, "fresh": True, "max_parallel": 8, "caps": {"a3_atomize": stored},
         "started_at": ago[3600], "last_seen_at": ago[5], "task_revision": None}
    running = [{"id": "r", "kind": "a3_atomize", "locked_by": "w", "started_at": ago[60], "attempt_started_at": None}]
    queued = [{"kind": "a3_atomize", "n": 1, "oldest_run_after": ago[900]}]
    out = backlog.backlog_sample(queued, running, [w], kind, HOUR, ago[900])
    assert bool(out["starved"]) is starved


@pytest.mark.asyncio
async def test_the_jobs_page_shows_the_cap_in_force(monkeypatch):
    pool = SimpleNamespace(fetch=AsyncMock(return_value=[]))
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(pool=pool)))

    async def shown():
        out = await admin_job_runner.summary(request)
        return {k["kind"]: k["concurrency"] for k in out["kinds"]}

    assert (await shown())["a3_atomize"] == 1
    monkeypatch.setattr(lanes.settings, "get", lambda key, tenant_id=None: 3)
    assert (await shown())["a3_atomize"] == 3


# ── the measuring script ─────────────────────────────────────────────────────────────────────

def test_seconds_per_hour_between_two_readings():
    mark = f"{HOUR.isoformat()}=100.0"
    assert wave_db_time.per_hour(mark, HOUR + timedelta(minutes=30), 250.0)["seconds_per_hour"] == 300.0
    assert "error" in wave_db_time.per_hour(mark, HOUR + timedelta(minutes=30), 50.0)


def test_the_estimate_uses_the_catalogue_price_and_the_ledger_where_there_is_none():
    base = {"tours": 2, "calls": 20}
    rows = [{**base, "model": "zz-writer", "reads_days": True, "tokens_in": 1_000_000, "tokens_out": 100_000,
             "recorded_usd": 9.0, "usd_in": 0.1, "usd_out": 0.5},
            {**base, "model": "zz-check", "reads_days": False, "tokens_in": 0, "tokens_out": 0, "recorded_usd": 0.05,
             "usd_in": None, "usd_out": None}]
    out = wave_db_time.estimate(rows, 10)
    assert out["usd"] == 1.0 and [m["from"] for m in out["models"]] == ["catalogue", "ledger"]
    assert "error" in wave_db_time.estimate([], 10)
    with pytest.raises(SystemExit):
        wave_db_time.parse_args(["APPLY=1"])


def test_the_report_takes_its_arguments_from_the_environment_too():
    env = {"ESTIMATE": "10", "WAVE": "", "HOME": "/x"}
    assert wave_db_time.given([], env) == ["ESTIMATE=10"]
    assert wave_db_time.given(["WAVE=w1"], env) == ["WAVE=w1"]


# ── the slots ────────────────────────────────────────────────────────────────────────────────

def test_rewrites_and_atomizes_leave_one_slot_to_other_work():
    caps = {"s1_rewrite": 6, "a3_atomize": 4, "t9_write": 2}
    six = ["s1_rewrite"] * 3 + ["a3_atomize"] * 3
    assert wave_items.leave_a_slot(caps, 8, six + ["t9_write"]) == caps
    assert wave_items.leave_a_slot(caps, 8, six + ["a3_atomize"]) == {"t9_write": 2}
    assert wave_items.leave_a_slot(caps, 1, []) == caps


def test_the_worker_applies_it(monkeypatch):
    w = worker.Worker(None, max_parallel=8)
    monkeypatch.setattr(w, "caps", lambda: {"s1_rewrite": 6, "a3_atomize": 4, "t9_write": 2})
    w._running_kinds = {str(n): "a3_atomize" if n < 4 else "s1_rewrite" for n in range(7)}
    assert w.claim_caps(1) == {"t9_write": 2}
