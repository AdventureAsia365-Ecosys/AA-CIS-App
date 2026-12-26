"""AA-1480 slice 5b (CIS 572) — the reject tag on real Postgres with a stand-in S3: reject, undo, shared files, S3 and
CloudFront failures, decisions made while a run works, photos rejected before the slice, files stored again, and the
database pool while S3 is slow. The random sequences of all of it: test_aa1480_reject_tag_random_pg.py.
Invented names only.
"""
import asyncio
import glob
import os
import sys
import threading
import uuid

import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.insert(0, os.path.dirname(__file__))
from api.routers import admin_photos as AP  # noqa: E402
from services.jobs import photo_medium_backfill_job as MB  # noqa: E402
from services.photos import place_decisions as PD  # noqa: E402
from services.photos import reject_tag as RT  # noqa: E402
from services.photos import sync as S  # noqa: E402

from _aa1480_photo_world import ROOT, SIZES, gone, open_pool, stand_ins, sync  # noqa: E402

# The code PR is built without its migration (MIG-4: the migration PR merges first). The skip asks for the file, not
# for the column: once the migration is in the tree, a missing column is a failure.
MIGRATIONS = os.path.join(os.path.dirname(__file__), "..", "..", "api", "migrations")
pytestmark = pytest.mark.skipif(
    not glob.glob(os.path.join(MIGRATIONS, "*_aa1480_photo_cdn_blocked_at.sql")),
    reason="the cdn_in_sync migration is not in this tree yet (the wave's migration PR merges first)")


@pytest_asyncio.fixture
async def pool(monkeypatch):
    monkeypatch.setenv("PHOTO_CDN_DISTRIBUTION_ID", "EZZ")
    async with open_pool() as p:
        yield p


async def _photo(pool, stem, *, status="matched", md5=None, medium=None, fid=None):
    keys = [f"photos/laos/{stem}-{s}" for s in SIZES]
    keys[1] = medium or keys[1]
    return await pool.fetchval(
        """INSERT INTO shared.place_photo (drive_file_id, drive_root_id, folder_path, country, file_name, status, md5,
                                           s3_key_large, s3_key_medium, s3_key_small, s3_key_original)
           VALUES ($1, $2, 'x', 'Laos', 'a.jpg', $3, $4, $5, $6, $7, $8) RETURNING id::text""",
        fid or f"zz1480-{uuid.uuid4().hex}", ROOT, status, md5, *keys)


async def _assign(pool, pid, status):
    await pool.execute(AP.ASSIGN_SQL, pid, None, None, status)


async def _pending(pool, *ours):
    return {r["id"] for r in await pool.fetch(RT.PENDING_SQL, 10_000)} & set(ours)


@pytest.mark.asyncio
async def test_a_reject_closes_every_file_and_an_undo_opens_them(pool):
    s3, cf, pid = *stand_ins(), await _photo(pool, "aa")
    await _assign(pool, pid, "rejected")
    assert await RT.after_decision(pool, [pid], s3=s3, cf=cf) == {"checked": 1, "closed": 1, "failed": 0}
    assert s3.closed("aa") == {True} and not await _pending(pool, pid)
    await _assign(pool, pid, "matched")
    assert await _pending(pool, pid) == {pid}
    assert await RT.after_decision(pool, [pid], s3=s3, cf=cf) == {"checked": 1, "closed": 0, "failed": 0}
    assert s3.closed("aa") == {False} and not await _pending(pool, pid)
    assert cf.paths == [["/laos/aa-*"]] * 2


@pytest.mark.asyncio
async def test_a_shared_file_is_closed_only_when_every_photo_of_it_is_rejected(pool):
    s3, cf = stand_ins()
    one, two = await _photo(pool, "bb"), await _photo(pool, "bb")
    await _assign(pool, one, "rejected")
    await RT.after_decision(pool, [one], s3=s3, cf=cf)
    assert s3.closed("bb") == {False} and not await _pending(pool, one, two)
    await pool.execute(PD.REJECT_SQL, [two])
    await RT.after_decision(pool, [two], s3=s3, cf=cf)
    assert s3.closed("bb") == {True}
    await _assign(pool, one, "matched")                               # one comes back: the file opens for both rows
    await RT.after_decision(pool, [one], s3=s3, cf=cf)
    assert s3.closed("bb") == {False} and not await _pending(pool, one, two)


async def _gone(pool, pid):
    await gone(pool, await pool.fetchval("SELECT drive_file_id FROM shared.place_photo WHERE id = $1::uuid", pid))


async def _reconcile(pool, s3, cf):
    return await RT.reconcile(pool, limit=10_000, s3=s3, cf=cf)


@pytest.mark.asyncio
async def test_a_gone_photo_does_not_keep_the_files_of_a_rejected_one_open(pool):
    s3, cf = stand_ins()
    old = await _photo(pool, "ii", fid="zz1480-old", md5="1" * 32)    # deleted in Drive, then uploaded again as new
    new = await _photo(pool, "ii", md5="1" * 32)
    await _gone(pool, old)
    await _assign(pool, new, "rejected")
    assert await _pending(pool, new) == {new}                         # found even if the step after the answer is lost
    await _reconcile(pool, s3, cf)
    assert s3.closed("ii") == {True} and not await _pending(pool, old, new)
    await sync(pool, s3, {"zz1480-old": "1" * 32})     # the first file is back in Drive
    await _reconcile(pool, s3, cf)
    assert s3.closed("ii") == {False} and not await _pending(pool, old, new)
    await _gone(pool, old)                                            # and leaves again: closed again
    await _reconcile(pool, s3, cf)
    assert s3.closed("ii") == {True} and not await _pending(pool, old, new)


@pytest.mark.asyncio
async def test_a_photo_that_goes_before_its_undo_is_settled_is_checked_once(pool):
    s3, cf, pid = *stand_ins(), await _photo(pool, "kk")
    await _assign(pool, pid, "rejected")
    await RT.after_decision(pool, [pid], s3=s3, cf=cf)
    await _assign(pool, pid, "matched")                               # the step after the undo never ran
    await _gone(pool, pid)
    await _reconcile(pool, s3, cf)
    assert s3.closed("kk") == {False} and not await _pending(pool, pid)      # and not queued every night


def _break(broken, s3, cf):
    """CloudFront is down, or S3 fails in the middle of the photo."""
    if broken == "cf":
        cf.down = True
    else:
        s3.fail_after = 3


def _repair(s3, cf):
    cf.down, s3.fail_after = False, None


# ── The sequences of the second review (S323): each one left a file wrong for good, with nothing pending ────────────

@pytest.mark.asyncio
@pytest.mark.parametrize("broken", ["cf", "s3"])
@pytest.mark.parametrize("back", ["the gone photo", "a third photo with the same bytes"])
async def test_a_photo_that_becomes_live_after_a_half_done_reject_is_opened(pool, broken, back):
    s3, cf, md5 = *stand_ins(), uuid.uuid4().hex
    old, new = await _photo(pool, "jj", md5=md5, fid="zz1480-old"), await _photo(pool, "jj", md5=md5)
    await _gone(pool, old)
    await _assign(pool, new, "rejected")
    _break(broken, s3, cf)
    assert (await RT.after_decision(pool, [new], s3=s3, cf=cf))["failed"] == 1
    assert True in s3.closed("jj")
    _repair(s3, cf)
    await sync(pool, s3, {"zz1480-old" if back == "the gone photo" else "zz1480-third": md5})
    assert not s3.puts                                                # the files are the stored ones
    await _reconcile(pool, s3, cf)
    assert s3.closed("jj") == {False} and cf.closed("jj") == {False}
    assert not await _pending(pool, old, new)


@pytest.mark.asyncio
@pytest.mark.parametrize("broken", ["cf", "s3"])
async def test_a_photo_that_goes_after_a_half_done_undo_leaves_the_rejected_one_closed(pool, broken):
    s3, cf = stand_ins()
    one, two = await _photo(pool, "ll"), await _photo(pool, "ll")
    for pid in (one, two):
        await _assign(pool, pid, "rejected")
    await _reconcile(pool, s3, cf)
    assert s3.closed("ll") == {True}
    await _assign(pool, one, "matched")
    _break(broken, s3, cf)
    assert (await RT.after_decision(pool, [one], s3=s3, cf=cf))["failed"] == 1
    assert False in s3.closed("ll")
    _repair(s3, cf)
    await _gone(pool, one)
    await _reconcile(pool, s3, cf)
    assert s3.closed("ll") == {True} and cf.closed("ll") == {True} and not await _pending(pool, one, two)


@pytest.mark.asyncio
@pytest.mark.parametrize("broken", [None, "cf", "s3"])
async def test_a_photo_that_shares_only_some_files_is_settled_after_one_check(pool, broken):
    s3, cf = stand_ins()
    live = await _photo(pool, "mm")
    rejected = await _photo(pool, "mm", medium="photos/laos/own-960.webp")
    outside = await _photo(pool, "nn", medium="elsewhere/zz-960.webp")
    await pool.execute("UPDATE shared.place_photo SET s3_key_large = 'elsewhere/zz-1600.webp', s3_key_small = NULL, "
                       "s3_key_original = NULL WHERE id = $1::uuid", outside)
    for pid in (rejected, outside):
        await _assign(pool, pid, "rejected")
    if broken:
        _break(broken, s3, cf)
        assert (await _reconcile(pool, s3, cf))["failed"] >= 1 and rejected in await _pending(pool, rejected)
        _repair(s3, cf)
    await _reconcile(pool, s3, cf)
    assert s3.is_closed("photos/laos/own-960.webp") and s3.closed("mm") == {False}
    assert not await _pending(pool, live, rejected, outside)
    sent = len(cf.paths)
    await _reconcile(pool, s3, cf)
    assert len(cf.paths) == sent                                      # no invalidation every night
    await _assign(pool, live, "rejected")                             # the question is open again with the live photo
    await _reconcile(pool, s3, cf)
    assert s3.closed("mm") == {True} and not await _pending(pool, live, rejected)


@pytest.mark.asyncio
@pytest.mark.parametrize("stop", ["s3", "worker"])
async def test_a_half_done_store_of_a_rejected_photo_that_then_leaves_drive_is_closed(pool, stop):
    s3, cf, fid = *stand_ins(), "zz1480-edit"
    await sync(pool, s3, {fid: "1" * 32})
    pid = await pool.fetchval("SELECT id::text FROM shared.place_photo WHERE drive_file_id = $1", fid)
    await _assign(pool, pid, "rejected")
    await RT.after_decision(pool, [pid], s3=s3, cf=cf)
    assert s3.closed(fid) == {True}
    if stop == "s3":                                                  # the photo is edited; the original is not stored
        s3.fail_after = 3
        assert (await sync(pool, s3, {fid: "2" * 32}))["errors"] == 1
        _repair(s3, cf)
    else:                                                             # or the worker dies before the row is written
        with pytest.raises(RuntimeError, match="worker"):
            await sync(pool, s3, {fid: "2" * 32}, crash=True)
    assert False in s3.closed(fid)
    await _gone(pool, pid)                                            # no later sync stores it again
    await _reconcile(pool, s3, cf)
    assert s3.closed(fid) == {True} and cf.closed(fid) == {True} and not await _pending(pool, pid)


# ── What may run at the same time ───────────────────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
@pytest.mark.parametrize("dies", [False, True])
async def test_a_check_made_while_the_files_are_written_does_not_settle_the_photo(pool, dies):
    """The sync marks the photo, then writes; a check of another process between the two must not call it done."""
    s3, cf, fid = *stand_ins(), "zz1480-store"
    await sync(pool, s3, {fid: "1" * 32})
    pid = await pool.fetchval("SELECT id::text FROM shared.place_photo WHERE drive_file_id = $1", fid)
    twin = await _photo(pool, fid)                                    # shares the files, has no row change of its own
    for one in (pid, twin):
        await _assign(pool, one, "rejected")
    await _reconcile(pool, s3, cf)
    loop, conn, seen = asyncio.get_running_loop(), await pool.acquire(), []

    def check():
        seen.append(asyncio.run_coroutine_threadsafe(_reconcile(pool, s3, cf), loop).result(20))
        if dies:                                                      # its connection and its S3 writes end together
            s3.on_put, s3.fail_after = None, 1
            loop.call_soon_threadsafe(conn.terminate)

    s3.on_put = check
    try:
        if dies:
            with pytest.raises(Exception):  # noqa: B017 — whatever a lost connection raises
                await sync(conn, s3, {fid: "2" * 32})
        else:
            await sync(conn, s3, {fid: "2" * 32})
    finally:
        s3.on_put, s3.fail_after = None, None
        await pool.release(conn)
    assert seen and all(r["failed"] == 0 and r["checked"] == 0 for r in seen)
    assert await _pending(pool, pid, twin) == {pid, twin} and False in s3.closed(fid)
    await _reconcile(pool, s3, cf)
    assert s3.closed(fid) == {True} and not await _pending(pool, pid, twin)


@pytest.mark.asyncio
async def test_a_photo_that_takes_other_files_leaves_the_question_to_the_ones_that_keep_them(pool):
    s3, cf = stand_ins()
    await sync(pool, s3, {"zz1480-a": "1" * 32, "zz1480-b": "1" * 32, "zz1480-c": "3" * 32})   # b takes the files of a
    b = await pool.fetchval("SELECT id::text FROM shared.place_photo WHERE drive_file_id = 'zz1480-b'")
    await _assign(pool, b, "rejected")
    await _reconcile(pool, s3, cf)
    assert s3.closed("zz1480-a") == {False}                           # a is live
    await sync(pool, s3, {"zz1480-a": "3" * 32})                      # a is replaced in Drive by a copy of c
    assert await _pending(pool, b) == {b}
    await _reconcile(pool, s3, cf)
    assert s3.closed("zz1480-a") == {True} and s3.closed("zz1480-c") == {False} and not await _pending(pool, b)


@pytest.mark.asyncio
async def test_many_rejects_take_one_connection_while_s3_is_slow(pool):
    s3, cf, go = *stand_ins(), threading.Event()
    pids = [await _photo(pool, f"oo{n}") for n in range(8)]
    for pid in pids:
        await _assign(pool, pid, "rejected")
    s3.on_tag = lambda: go.wait(20)
    tasks = [asyncio.create_task(RT.after_decision(pool, [pid], s3=s3, cf=cf)) for pid in pids]
    try:
        await asyncio.sleep(0.5)
        assert await asyncio.wait_for(pool.fetchval("SELECT 1"), 3) == 1
        assert pool.get_size() - pool.get_idle_size() <= 1
    finally:
        go.set()
        done = await asyncio.gather(*tasks)
    assert [d["closed"] for d in done] == [1] * 8 and not await _pending(pool, *pids)


@pytest.mark.asyncio
async def test_a_busy_lock_and_a_slow_s3_leave_the_photo_to_do(pool, monkeypatch):
    s3, cf, pid = *stand_ins(), await _photo(pool, "pp")
    await _assign(pool, pid, "rejected")
    monkeypatch.setattr(RT, "LOCK_TIMEOUT_SQL", "SET LOCAL lock_timeout = '200ms'")
    async with pool.acquire() as other, other.transaction():
        await other.execute(RT.LOCK_SQL)
        out = await asyncio.wait_for(RT.after_decision(pool, [pid], s3=s3, cf=cf), 5)
    assert out["failed"] == 1 and "LockNotAvailable" in out["error"] and await _pending(pool, pid) == {pid}
    monkeypatch.setattr(RT, "S3_BUDGET_S", 0.0)
    out = await RT.after_decision(pool, [pid], s3=s3, cf=cf)
    assert out["failed"] == 1 and "TimeoutError" in out["error"] and await _pending(pool, pid) == {pid}
    monkeypatch.undo()


@pytest.mark.asyncio
@pytest.mark.parametrize("broken", ["s3", "cf"])
async def test_a_failure_stays_to_do_and_the_reconcile_step_repairs_it(pool, broken):
    s3, cf, pid = *stand_ins(), await _photo(pool, "cc")
    for status, closed in (("rejected", True), ("matched", False)):
        await _assign(pool, pid, status)
        _break(broken, s3, cf)
        out = await RT.after_decision(pool, [pid], s3=s3, cf=cf)
        assert out["failed"] == 1 and await _pending(pool, pid) == {pid}
        _repair(s3, cf)
        out = await RT.reconcile(pool, limit=10_000, s3=s3, cf=cf)
        assert out["failed"] == 0 and out["pending"] >= 1
        assert s3.closed("cc") == {closed} and not await _pending(pool, pid)


@pytest.mark.asyncio
async def test_a_crash_between_the_tag_and_the_row_is_found_after_the_undo(pool):
    (s3, cf), pid = stand_ins(), await _photo(pool, "dd")
    await _assign(pool, pid, "rejected")
    await RT._tag_photo(pool, s3, "zz", pid)                          # the task stops here: the row says nothing
    await _assign(pool, pid, "matched")                               # and the undo's own step never ran
    await RT.reconcile(pool, limit=10_000, s3=s3, cf=cf)
    assert s3.closed("dd") == {False}


@pytest.mark.asyncio
async def test_a_decision_made_meanwhile_is_not_settled_by_the_older_run(pool):
    (s3, _), pid = stand_ins(), await _photo(pool, "ee")
    await _assign(pool, pid, "rejected")
    old = await RT._tag_photo(pool, s3, "zz", pid)
    await _assign(pool, pid, "matched")
    await pool.execute(RT.SETTLE_SQL, [pid], [old["seen"]])
    assert await _pending(pool, pid) == {pid}


@pytest.mark.asyncio
async def test_old_rejects_are_covered_batch_by_batch(pool):
    s3, cf = stand_ins()
    pids = [await _photo(pool, f"ff{n}", status="rejected") for n in range(3)]
    live = await _photo(pool, "gg")
    assert await _pending(pool, *pids, live) == set(pids)
    for _ in range(3):
        assert (await RT.reconcile(pool, limit=1, s3=s3, cf=cf))["closed"] == 1
    assert all(s3.closed(f"ff{n}") == {True} for n in range(3)) and s3.closed("gg") == {False}
    assert not await _pending(pool, *pids, live)


@pytest.mark.asyncio
async def test_files_stored_again_are_closed_again_and_rejected_files_are_not_reused(pool):
    s3, cf, fid = *stand_ins(), "zz1480-hh"
    await sync(pool, s3, {fid: "1" * 32})
    pid = await pool.fetchval("SELECT id::text FROM shared.place_photo WHERE drive_file_id = $1", fid)
    assert not await _pending(pool, pid)                              # a new photo of its own costs no check
    assert set(await S._stored_by_md5(pool, ["1" * 32])) == {"1" * 32}
    await _assign(pool, pid, "rejected")
    await RT.after_decision(pool, [pid], s3=s3, cf=cf)
    assert await S._stored_by_md5(pool, ["1" * 32]) == {}
    await sync(pool, s3, {fid: "1" * 32})                             # an unchanged file: nothing stored
    assert not await _pending(pool, pid)
    await sync(pool, s3, {fid: "2" * 32})                             # PutObject writes new objects without a tag
    assert s3.closed(fid) == {False} and await _pending(pool, pid) == {pid}
    await _reconcile(pool, s3, cf)
    assert s3.closed(fid) == {True}


# ── The sequences of the third review (S323) ────────────────────────────────────────────────────────────────────────

async def _pid(pool, fid):
    return await pool.fetchval("SELECT id::text FROM shared.place_photo WHERE drive_file_id = $1", fid)


class _Meanwhile:
    """A connection that runs ``then`` right after the sync read the rows of its files (or ran ``after``)."""

    def __init__(self, conn, then, after=S.EXISTING_SQL):
        self._conn, self._then, self._after = conn, then, after

    def __getattr__(self, name):
        return getattr(self._conn, name)

    async def fetch(self, sql, *args):
        rows = await self._conn.fetch(sql, *args)
        if sql == self._after:
            await self._then()
        return rows


@pytest.mark.asyncio
async def test_a_row_made_after_the_run_read_its_rows_is_marked_before_its_files_are_written(pool):
    s3, cf, fid = *stand_ins(), "zz1480-two-runs"

    async def other_run_and_reject():
        await sync(pool, s3, {fid: "1" * 32})
        await _assign(pool, await _pid(pool, fid), "rejected")
        assert (await _reconcile(pool, s3, cf))["failed"] == 0
        assert s3.closed(fid) == {True}
        s3.fail_after = 3                                             # the first run then stores all but the original

    async with pool.acquire() as conn:
        out = await sync(_Meanwhile(conn, other_run_and_reject), s3, {fid: "1" * 32})
    _repair(s3, cf)
    pid = await _pid(pool, fid)
    assert out["errors"] == 1 and s3.closed(fid) == {True, False} and await _pending(pool, pid) == {pid}
    await _reconcile(pool, s3, cf)
    assert s3.closed(fid) == {True} and cf.closed(fid) == {True} and not await _pending(pool, pid)


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["a copy of a live photo", "edited and in another country"])
@pytest.mark.parametrize("when", ["before the run", "after the run read its rows"])
async def test_a_reject_still_to_check_closes_the_old_files_before_the_photo_gets_others(pool, change, when):
    s3, cf, a, c = *stand_ins(), "zz1480-a", "zz1480-c"
    await sync(pool, s3, {a: "1" * 32, c: "3" * 32})
    pid, copy = await _pid(pool, a), change == "a copy of a live photo"
    files, country = {a: "3" * 32 if copy else "2" * 32}, "Laos" if copy else "Nepal"

    async def reject():                                               # the step after the answer never runs
        await _assign(pool, pid, "rejected")

    async def nothing():
        pass
    if when == "before the run":
        await reject()
    async with pool.acquire() as conn:
        out = await sync(_Meanwhile(conn, nothing if when == "before the run" else reject), s3, files, country=country)
    assert (out["deferred"], out["skipped"]) == (1, {"deferred_reject": 1})
    await _reconcile(pool, s3, cf)
    assert s3.closed(a) == {True} and cf.closed(a) == {True} and not await _pending(pool, pid)
    out = await sync(pool, s3, files, country=country)                # the next run moves the row
    assert out["deferred"] == 0 and out["reused" if copy else "downloaded"] == 1
    await _reconcile(pool, s3, cf)
    assert s3.closed(a) == {True} and s3.closed(c) == {False} and not await _pending(pool, pid)
    large = await pool.fetchval("SELECT s3_key_large FROM shared.place_photo WHERE id = $1::uuid", pid)
    assert large == (f"photos/laos/{c}-1600.webp" if copy else f"photos/nepal/{a}-1600.webp")
    assert s3.is_closed(large) is (not copy)


async def _waiting(pool, n):
    """Until ``n`` statements that write a photo row wait for a lock."""
    for _ in range(200):
        if await pool.fetchval("SELECT count(*) FROM pg_stat_activity WHERE wait_event_type = 'Lock' "
                               "AND datname = current_database() AND query LIKE '%shared.place_photo%'") >= n:
            return
        await asyncio.sleep(0.02)
    raise AssertionError(f"never saw {n} waiting statements")


@pytest.mark.asyncio
async def test_two_runs_that_move_photos_off_the_same_files_both_finish(pool):
    s3, cf, a, b, c = *stand_ins(), "zz1480-a", "zz1480-b", "zz1480-c"
    await sync(pool, s3, {a: "1" * 32, b: "1" * 32, c: "3" * 32})     # b takes the files of a
    runs = []
    async with pool.acquire() as holder:
        async with holder.transaction():
            await holder.execute("SELECT 1 FROM shared.place_photo WHERE drive_file_id = $1 FOR UPDATE", b)
            runs.append(asyncio.create_task(sync(pool, s3, {b: "3" * 32})))      # first in line for b, wants a next
            await _waiting(pool, 1)
            runs.append(asyncio.create_task(sync(pool, s3, {a: "3" * 32})))      # has a, wants b
            await _waiting(pool, 2)
    done = await asyncio.wait_for(asyncio.gather(*runs, return_exceptions=True), 30)
    assert [isinstance(d, dict) and d["reused"] for d in done] == [1, 1], done
    keys = await pool.fetch("SELECT s3_key_large FROM shared.place_photo WHERE drive_file_id = ANY($1::text[])", [a, b])
    assert [r["s3_key_large"] for r in keys] == [f"photos/laos/{c}-1600.webp"] * 2
    await _reconcile(pool, s3, cf)
    assert not await _pending(pool, await _pid(pool, a), await _pid(pool, b), await _pid(pool, c))


# ── The last two findings (S323): the 960 w backfill, and files taken from an index read earlier ───────────────────

class _Job:
    def __init__(self, pool):
        self.pool, self.payload = pool, {"country": "Laos"}

    async def progress(self, **_f):
        pass

    def set_result(self, _r):
        pass


async def _without_medium(pool, s3, fid):
    """A photo stored before the 960 w size existed."""
    await sync(pool, s3, {fid: "1" * 32})
    pid = await _pid(pool, fid)
    await pool.execute("UPDATE shared.place_photo SET s3_key_medium = NULL WHERE id = $1::uuid", pid)
    s3.puts.clear()
    return pid


def _once(s3, hook, work):
    """Run ``work`` on the test's loop the first time the S3 ``hook`` is called (from the job's thread)."""
    loop = asyncio.get_running_loop()

    def call():
        setattr(s3, hook, None)
        asyncio.run_coroutine_threadsafe(work(), loop).result(20)
    setattr(s3, hook, call)


def _lose_the_answer(s3):
    def lost():
        s3.on_stored = None
        raise RuntimeError("read timeout: S3 stored the file, the job does not know")
    s3.on_stored = lost


@pytest.mark.asyncio
async def test_a_backfill_does_not_reopen_a_photo_stored_again_and_rejected_after_it_read_the_row(pool):
    s3, cf, fid = *stand_ins(), "zz1480-medium"
    pid = await _without_medium(pool, s3, fid)

    async def stored_again_and_rejected():
        await sync(pool, s3, {fid: "2" * 32})
        await _assign(pool, pid, "rejected")
        await _reconcile(pool, s3, cf)
        assert s3.closed(fid) == {True} and not await _pending(pool, pid)
        _lose_the_answer(s3)                                          # of the next put: the job's own

    _once(s3, "on_get", stored_again_and_rejected)
    await MB.run(_Job(pool), s3=s3)
    assert s3.closed(fid) == {True} or await _pending(pool, pid) == {pid}
    s3.on_stored = None
    await _reconcile(pool, s3, cf)
    assert s3.closed(fid) == {True} and cf.closed(fid) == {True} and not await _pending(pool, pid)


@pytest.mark.asyncio
async def test_a_check_made_while_the_backfill_writes_does_not_settle_the_photo(pool):
    s3, cf, fid = *stand_ins(), "zz1480-medium"
    pid = await _without_medium(pool, s3, fid)

    async def named_and_rejected():                                   # a sync that stored the files writes its row now
        await pool.execute("UPDATE shared.place_photo SET s3_key_medium = $2, sha256 = 'new', cdn_in_sync = false, "
                           "updated_at = now() WHERE id = $1::uuid", pid, f"photos/laos/{fid}-960.webp")
        await _assign(pool, pid, "rejected")
        await _reconcile(pool, s3, cf)
        _lose_the_answer(s3)

    _once(s3, "on_put", named_and_rejected)
    assert (await MB.run(_Job(pool), s3=s3))["failed"] == 1
    assert s3.puts == [f"photos/laos/{fid}-960.webp"] and await _pending(pool, pid) == {pid}
    await _reconcile(pool, s3, cf)
    assert s3.closed(fid) == {True} and cf.closed(fid) == {True} and not await _pending(pool, pid)


@pytest.mark.asyncio
async def test_a_backfill_writes_no_file_for_a_photo_rejected_after_it_read_the_row(pool):
    """If the job then died, the row would not name the file, so no check would ever close it."""
    s3, fid = stand_ins()[0], "zz1480-medium"
    pid = await _without_medium(pool, s3, fid)
    _once(s3, "on_get", lambda: _assign(pool, pid, "rejected"))
    out = await MB.run(_Job(pool), s3=s3)
    assert (out["changed"], out["written"], out["failed"], s3.puts) == (1, 0, 0, [])


@pytest.mark.asyncio
async def test_a_new_photo_that_takes_files_their_photo_left_meanwhile_is_opened(pool):
    s3, cf, c, f, md5 = *stand_ins(), "zz1480-c", "zz1480-f", "1" * 32
    await sync(pool, s3, {c: md5})

    async def rejected_and_moved():                                   # after the run read which files it may reuse
        await _assign(pool, await _pid(pool, c), "rejected")
        await _reconcile(pool, s3, cf)
        assert s3.closed(c) == {True}
        await sync(pool, s3, {c: "2" * 32}, country="Nepal")          # no row names the closed files now

    async with pool.acquire() as conn:
        out = await sync(_Meanwhile(conn, rejected_and_moved, after=S.MD5_STORED_SQL), s3, {f: md5})
    pid = await _pid(pool, f)
    assert out["reused"] == 1 and await _pending(pool, pid) == {pid}
    await _reconcile(pool, s3, cf)
    assert s3.closed(c) == {False} and cf.closed(c) == {False} and not await _pending(pool, pid)
