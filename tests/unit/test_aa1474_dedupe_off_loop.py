"""AA-1474: a place_dedupe run and the place validity report read their pairs outside the event loop.

On Dev the planning ran in the coroutine and the worker claimed no job for about a minute. Here one large made-up
country goes through the real dedupe_run.run (database reads stubbed, no model, dry run) while a ticker counts on the
same loop. A thread still shares the interpreter lock, and a full garbage collection of the heap a long test session leaves
stops every thread for up to a second on CI, so the test measures with collection off and asks for ticks spread over the
run; it does not bound the longest stall.
"""
from __future__ import annotations

import asyncio
import contextlib
import gc
import random
import threading
import time

import pytest

from services.places import dedupe as dd
from services.places import dedupe_run, merges, validity, validity_cache, validity_fix

COUNTRY = "zedland"
ROWS = 150
NAMES = ("Velo", "Marun", "Tasik", "Ondra", "Kesh", "Bolun", "Farai", "Quill", "Sorben", "Lumet")
KINDS = ("Temple", "Market", "Bridge", "Beach", "Old Quarter", "Village", "Museum", "Waterfall", "Town")


def _id(n: int) -> str:
    return f"{n:08d}-0000-4000-8000-000000000000"


def _country():
    """(usable rows, {keeper id: merged rows}, active merges): all within reach of each other, so every pair is read."""
    rnd = random.Random(1474)
    rows = [dd.Row(_id(i), f"{rnd.choice(NAMES)} {rnd.choice(NAMES)} {rnd.choice(KINDS)}", "Zedland",
                   10 + rnd.random() * 0.05, 100 + rnd.random() * 0.05, located_by="llm", precision="point")
            for i in range(ROWS)]
    merged = {r.id: [dd.Row(_id(9000 + i), r.name, "Zedland", r.lat, r.lng, located_by="llm")]
              for i, r in enumerate(rows[:10])}
    # one merged row moved far away since: the re-check undoes that merge
    far = merged[rows[0].id][0]
    merged[rows[0].id] = [dd.Row(far.id, far.name, "Zedland", 20.0, 110.0, located_by="llm")]
    active = [{"id": f"merge-{k}", "merged_id": m.id, "keeper_id": k, "decided_by": "rule"}
              for k, ms in merged.items() for m in ms]
    return rows, merged, active


class _Pool:
    @contextlib.asynccontextmanager
    async def acquire(self):
        yield object()


@pytest.fixture
def run_country(monkeypatch):
    rows, merged, active = _country()

    def answer(value):
        async def read(*_a, **_k):
            return value
        return read

    async def cosines(_conn, pairs):
        return {p: 0.99 for p in pairs}

    monkeypatch.setattr(merges, "allow_list", answer({}))
    monkeypatch.setattr(merges, "load_rows", answer((rows, merged)))
    monkeypatch.setattr(merges, "verdicts", answer(({}, {})))
    monkeypatch.setattr(merges, "embedding_cosines", cosines)
    monkeypatch.setattr(dedupe_run, "_active_merges", answer(active))
    return lambda: dedupe_run.run(_Pool(), mode="dry_run")


def test_the_loop_keeps_ticking_while_a_large_country_is_planned(run_country):
    async def main():
        ticks, done = [], asyncio.Event()

        async def ticker():
            while not done.is_set():
                await asyncio.sleep(0.001)
                ticks.append(time.perf_counter())

        task = asyncio.create_task(ticker())
        await asyncio.sleep(0)
        started = time.perf_counter()
        out = await run_country()
        took = time.perf_counter() - started
        done.set()
        await task
        return out, took, [t - started for t in ticks]

    gc.collect()
    gc.disable()
    try:
        out, took, ticks = asyncio.run(main())
    finally:
        gc.enable()
    assert out["countries"][COUNTRY]["pairs"] > 10_000, "the country is too small to prove anything"
    # on the loop every tick fell at the start or the end of the run
    tenths = {int(10 * t / took) for t in ticks if 0 <= t < took}
    assert len(tenths) >= 4, f"the loop ticked only in tenths {sorted(tenths)} of a {took:.2f} s run"
    assert len(ticks) > 20


def test_every_planning_step_runs_off_the_loop_thread(run_country, monkeypatch):
    seen: dict[str, set] = {}

    def watch(name):
        real = getattr(dd, name)

        def wrapper(*a, **k):
            seen.setdefault(name, set()).add(threading.get_ident())
            return real(*a, **k)
        monkeypatch.setattr(dd, name, wrapper)

    steps = ("localities_of", "plan_country", "recheck", "input_hash")
    for name in steps:
        watch(name)
    asyncio.run(run_country())
    assert set(seen) == set(steps)
    assert all(threading.get_ident() not in threads for threads in seen.values())


def test_the_result_is_the_one_of_a_run_on_the_loop(run_country, monkeypatch):
    in_threads = asyncio.run(run_country())

    async def inline(fn, *a, **k):
        return fn(*a, **k)

    monkeypatch.setattr(dedupe_run.asyncio, "to_thread", inline)
    on_loop = asyncio.run(run_country())
    assert in_threads == on_loop
    country = in_threads["countries"][COUNTRY]
    assert country["merges"] and country["embedding_promoted"] and country["band_unasked"]
    assert [u["merge_id"] for u in country["undos"]] == [f"merge-{_id(0)}"]


def _catalog(tours=12, stops=24):
    rows, _, _ = _country()
    live = [{"source_id": f"s{i}", "tour_id": _id(i), "title": f"Trip {i}", "country": "Zedland",
             "duration_raw": "3 days", "itinerary": "Day 1 — Velo\nA walk.\nDay 2 — Marun\nA rest."}
            for i in range(tours)]
    comps = [{"source_id": t["source_id"], "day_index": 1, "name": r.name, "name_norm": r.name.lower(),
              "destination_id": r.id, "destination_name": r.name, "country": "Zedland", "lat": r.lat, "lng": r.lng,
              "located_by": "llm", "precision": "point"}
             for n, t in enumerate(live) for r in rows[n:n + stops]]
    return live, comps


def test_the_validity_report_and_its_fix_plan_read_off_the_loop_thread(monkeypatch):
    seen, real = [], validity.evaluate

    def watched(*a):
        seen.append(threading.get_ident())
        return real(*a)

    async def load(_conn, _country=None):
        return _catalog()

    async def no_rows(_conn, _ids):
        return {}
    monkeypatch.setattr(validity, "evaluate", watched)
    monkeypatch.setattr(validity, "load", load)
    monkeypatch.setattr(validity_fix, "_destinations", no_rows)
    summary, items = asyncio.run(validity.report(object()))
    assert items == real(*_catalog()) and summary == validity.summarize(_catalog()[0], items)
    assert {i.reason for i in items} >= {"near_duplicate", "possible_duplicate"}
    asyncio.run(validity_fix.plan(object(), "not_a_pin"))
    assert len(seen) == 2 and threading.get_ident() not in seen


def test_two_callers_share_one_validity_read_and_a_fix_meanwhile_is_not_hidden(monkeypatch):
    loads = []

    async def load(_conn, _country=None):
        loads.append(1)
        return _catalog(2, 4)

    monkeypatch.setattr(validity, "load", load)
    monkeypatch.setattr(validity_cache, "_lock", asyncio.Lock())
    monkeypatch.setattr(validity_cache, "_answers", {})

    async def main():
        a, b = await asyncio.gather(validity_cache.read(_Pool(), None), validity_cache.read(_Pool(), None))
        assert a == b and len(loads) == 1
        validity_cache.clear()
        real = validity.findings

        async def fixed_meanwhile(*rows):
            validity_cache.clear()
            return await real(*rows)
        monkeypatch.setattr(validity, "findings", fixed_meanwhile)
        await validity_cache.read(_Pool(), None)
        await validity_cache.read(_Pool(), None)
        assert len(loads) == 3   # the answer read before the fix was not kept
    asyncio.run(main())


def test_an_older_report_is_shown_at_once_while_the_next_is_read(monkeypatch):
    """AA-1314: past the minute the caller gets the old answer without waiting and one background read replaces it; a
    failed read keeps the old answer; after a fix, or when the answer is too old to show, the caller waits."""
    reads, clock, broken = [], [1000.0], []
    gate = asyncio.Event()

    async def load(_conn, country):
        reads.append(country)
        await gate.wait()
        if broken:
            raise OSError("no database")
        return [], []

    async def findings(_tours, _comps):
        return {"read": len(reads)}, []

    monkeypatch.setattr(validity, "load", load)
    monkeypatch.setattr(validity, "findings", findings)
    monkeypatch.setattr(validity_cache.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(validity_cache, "_answers", {})
    monkeypatch.setattr(validity_cache, "_refreshing", {})

    async def main():
        monkeypatch.setattr(validity_cache, "_lock", asyncio.Lock())

        async def shown():
            return (await validity_cache.read(_Pool(), None))[0]["read"]

        async def settle():
            gate.set()
            await asyncio.gather(*validity_cache._refreshing.values())
            await asyncio.sleep(0)

        gate.set()
        assert await shown() == 1
        gate.clear()
        clock[0] += validity_cache.KEEP_S + 1
        assert [await shown(), await shown()] == [1, 1]   # the gate is closed: neither waited
        await settle()
        assert await shown() == 2 and len(reads) == 2      # two callers, one background read
        clock[0] += validity_cache.KEEP_S + 1
        broken.append(True)
        assert await shown() == 2
        await settle()
        assert await shown() == 2                          # the failed read left the old answer
        await settle()
        broken.clear()
        validity_cache.clear()
        n = len(reads)
        assert await shown() == n + 1                      # a fix was written: a new read, waited for
        clock[0] += validity_cache.SHOW_S + 1
        assert await shown() == n + 2                      # too old to show
        assert not validity_cache._refreshing
    # the clock is patched for the module only through its own name, so the loop's timers are not used here
    asyncio.run(main())
