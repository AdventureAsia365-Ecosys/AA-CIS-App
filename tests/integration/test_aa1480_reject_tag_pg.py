"""AA-1480 slice 5b (CIS 572) — the reject tag on real Postgres with a stand-in S3: reject, undo, shared files, S3 and
CloudFront failures, decisions made while a run works, photos rejected before the slice, and files stored again.
Invented names only.
"""
import glob
import os
import sys
import uuid

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402
from api.routers import admin_photos as AP  # noqa: E402
from services.photos import place_decisions as PD  # noqa: E402
from services.photos import reject_tag as RT  # noqa: E402
from services.photos import sync as S  # noqa: E402

ROOT = "zz1480-reject"
OURS = [{"Key": RT.TAG_KEY, "Value": RT.TAG_VALUE}]
# The code PR is built without its migration (MIG-4: the migration PR merges first). The skip asks for the file, not
# for the column: once the migration is in the tree, a missing column is a failure.
MIGRATIONS = os.path.join(os.path.dirname(__file__), "..", "..", "api", "migrations")
pytestmark = pytest.mark.skipif(
    not glob.glob(os.path.join(MIGRATIONS, "*_aa1480_photo_cdn_blocked_at.sql")),
    reason="the cdn_blocked_at migration is not in this tree yet (the wave's migration PR merges first)")
SIZES = ("1600.webp", "960.webp", "600.webp", "orig.jpg")


class S3:
    def __init__(self):
        self.tags, self.down = {}, False

    def _check(self):
        if self.down:
            raise RuntimeError("S3 is down")

    def get_object_tagging(self, Bucket, Key):
        self._check()
        return {"TagSet": self.tags.get(Key, [])}

    def put_object_tagging(self, Bucket, Key, Tagging):
        self._check()
        self.tags[Key] = Tagging["TagSet"]

    def delete_object_tagging(self, Bucket, Key):
        self._check()
        self.tags.pop(Key, None)

    def closed(self, stem):
        return {self.tags.get(f"photos/zzland/{stem}-{s}") == OURS for s in SIZES}


class Cf:
    def __init__(self):
        self.down, self.paths = False, []

    def create_invalidation(self, DistributionId, InvalidationBatch):
        if self.down:
            raise RuntimeError("CloudFront is down")
        self.paths.append(InvalidationBatch["Paths"]["Items"])
        return {"Invalidation": {"Id": "IZZ"}}


@pytest_asyncio.fixture
async def pool(monkeypatch):
    monkeypatch.setenv("PHOTO_CDN_DISTRIBUTION_ID", "EZZ")
    p = await asyncpg.create_pool(host=DB_HOST, port=int(DB_PORT), database=DB_NAME, user=DB_USER, password=DB_PASS,
                                  min_size=1, max_size=4)
    await p.execute("DELETE FROM shared.place_photo WHERE drive_root_id = $1", ROOT)
    yield p
    await p.execute("DELETE FROM shared.place_photo WHERE drive_root_id = $1", ROOT)
    await p.close()


async def _photo(pool, stem, *, status="matched", md5=None):
    keys = [f"photos/zzland/{stem}-{s}" for s in SIZES]
    return await pool.fetchval(
        """INSERT INTO shared.place_photo (drive_file_id, drive_root_id, folder_path, country, file_name, status, md5,
                                           s3_key_large, s3_key_medium, s3_key_small, s3_key_original)
           VALUES ($1, $2, 'x', 'Laos', 'a.jpg', $3, $4, $5, $6, $7, $8) RETURNING id::text""",
        f"zz1480-{uuid.uuid4().hex}", ROOT, status, md5, *keys)


async def _assign(pool, pid, status):
    await pool.execute(AP.ASSIGN_SQL, pid, None, None, status)


async def _state(pool, pid):
    return await pool.fetchval("SELECT cdn_blocked_at IS NOT NULL FROM shared.place_photo WHERE id = $1::uuid", pid)


async def _pending(pool, *ours):
    return {r["id"] for r in await pool.fetch(RT.PENDING_SQL, 10_000)} & set(ours)


@pytest.mark.asyncio
async def test_a_reject_closes_every_file_and_an_undo_opens_them(pool):
    s3, cf, pid = S3(), Cf(), await _photo(pool, "aa")
    await _assign(pool, pid, "rejected")
    assert await RT.after_decision(pool, [pid], s3=s3, cf=cf) == {"blocked": 1, "opened": 0, "failed": 0}
    assert s3.closed("aa") == {True} and await _state(pool, pid) and not await _pending(pool, pid)
    await _assign(pool, pid, "matched")
    assert await _pending(pool, pid) == {pid}
    assert await RT.after_decision(pool, [pid], s3=s3, cf=cf) == {"blocked": 0, "opened": 1, "failed": 0}
    assert s3.closed("aa") == {False} and not await _state(pool, pid) and not await _pending(pool, pid)
    assert cf.paths == [["/zzland/aa-*"]] * 2


@pytest.mark.asyncio
async def test_a_shared_file_is_closed_only_when_every_photo_of_it_is_rejected(pool):
    s3, cf = S3(), Cf()
    one, two = await _photo(pool, "bb"), await _photo(pool, "bb")
    await _assign(pool, one, "rejected")
    await RT.after_decision(pool, [one], s3=s3, cf=cf)
    assert s3.closed("bb") == {False} and not await _pending(pool, one, two)
    await pool.execute(PD.REJECT_SQL, [two])
    await RT.after_decision(pool, [two], s3=s3, cf=cf)
    assert s3.closed("bb") == {True}
    await _assign(pool, one, "matched")                               # one comes back: the file opens for both rows
    await RT.after_decision(pool, [one], s3=s3, cf=cf)
    assert s3.closed("bb") == {False} and not await _state(pool, two) and not await _pending(pool, one, two)


async def _gone(pool, pid):
    await pool.execute("UPDATE shared.place_photo SET status = 'gone', gone_at = now(), updated_at = now() "
                       "WHERE id = $1::uuid", pid)


@pytest.mark.asyncio
async def test_a_gone_photo_does_not_keep_the_files_of_a_rejected_one_open(pool):
    s3, cf = S3(), Cf()
    old, new = await _photo(pool, "ii"), await _photo(pool, "ii")     # deleted in Drive, then uploaded again
    await _gone(pool, old)
    await _assign(pool, new, "rejected")
    assert await _pending(pool, old, new) == {new}                    # found even if the step after the answer is lost
    assert await RT.after_decision(pool, [new], s3=s3, cf=cf) == {"blocked": 1, "opened": 0, "failed": 0}
    assert s3.closed("ii") == {True} and await _state(pool, new) and not await _pending(pool, old, new)
    await _assign(pool, old, "matched")                               # the first file is back in Drive
    assert await _pending(pool, old, new) == {new}
    await RT.reconcile(pool, limit=10_000, s3=s3, cf=cf)
    assert s3.closed("ii") == {False} and not await _pending(pool, old, new)
    await _gone(pool, old)                                            # and leaves again: closed again
    await RT.reconcile(pool, limit=10_000, s3=s3, cf=cf)
    assert s3.closed("ii") == {True} and not await _pending(pool, old, new)


@pytest.mark.asyncio
async def test_a_new_photo_that_reuses_the_closed_files_of_a_gone_one_opens_them(pool):
    s3, cf, md5 = S3(), Cf(), uuid.uuid4().hex
    old, new = await _photo(pool, "jj", md5=md5), await _photo(pool, "jj", md5=md5)
    await _gone(pool, old)
    await _assign(pool, new, "rejected")
    await RT.after_decision(pool, [new], s3=s3, cf=cf)
    assert set(await S._stored_by_md5(pool, [md5])) == {md5}          # the sync takes the files of the gone row
    third = await _photo(pool, "jj", md5=md5)
    await RT.reconcile(pool, limit=10_000, s3=s3, cf=cf)              # the last step of the same job
    assert s3.closed("jj") == {False} and not await _pending(pool, old, new, third)


@pytest.mark.asyncio
async def test_a_photo_that_goes_before_its_undo_is_settled_waits_and_is_opened_when_it_is_back(pool):
    s3, cf, pid = S3(), Cf(), await _photo(pool, "kk")
    await _assign(pool, pid, "rejected")
    await RT.after_decision(pool, [pid], s3=s3, cf=cf)
    await _assign(pool, pid, "matched")                               # the step after the undo never ran
    await _gone(pool, pid)
    assert await _state(pool, pid) and not await _pending(pool, pid)  # not queued every night
    await _assign(pool, pid, "matched")
    assert await _pending(pool, pid) == {pid}
    await RT.reconcile(pool, limit=10_000, s3=s3, cf=cf)
    assert s3.closed("kk") == {False} and not await _state(pool, pid)
    await _gone(pool, pid)                                            # a file only gone photos use is never tagged
    await RT.after_decision(pool, [pid], s3=s3, cf=cf)
    assert s3.closed("kk") == {False}


@pytest.mark.asyncio
@pytest.mark.parametrize("broken", ["s3", "cf"])
async def test_a_failure_stays_to_do_and_the_reconcile_step_repairs_it(pool, broken):
    s3, cf, pid = S3(), Cf(), await _photo(pool, "cc")
    for status, closed in (("rejected", True), ("matched", False)):
        await _assign(pool, pid, status)
        down = {"s3": s3, "cf": cf}[broken]
        down.down = True
        out = await RT.after_decision(pool, [pid], s3=s3, cf=cf)
        assert out["failed"] == 1 and await _pending(pool, pid) == {pid}
        down.down = False
        out = await RT.reconcile(pool, limit=10_000, s3=s3, cf=cf)
        assert out["failed"] == 0 and out["pending"] >= 1
        assert s3.closed("cc") == {closed} and not await _pending(pool, pid)


@pytest.mark.asyncio
async def test_a_crash_between_the_tag_and_the_row_is_found_after_the_undo(pool):
    s3, pid = S3(), await _photo(pool, "dd")
    await _assign(pool, pid, "rejected")
    await RT._tag_photo(pool, s3, "zz", pid)                          # the task stops here: the row says nothing
    await _assign(pool, pid, "matched")                               # and the undo's own step never ran
    await RT.reconcile(pool, limit=10_000, s3=s3, cf=Cf())
    assert s3.closed("dd") == {False}


@pytest.mark.asyncio
async def test_a_decision_made_meanwhile_is_not_settled_by_the_older_run(pool):
    s3, pid = S3(), await _photo(pool, "ee")
    await _assign(pool, pid, "rejected")
    old = await RT._tag_photo(pool, s3, "zz", pid)
    await _assign(pool, pid, "matched")
    await pool.execute(RT.SETTLE_SQL, [pid], [old["seen"]], [old["blocked"]])
    assert await _pending(pool, pid) == {pid}


@pytest.mark.asyncio
async def test_old_rejects_are_covered_batch_by_batch(pool):
    s3, cf = S3(), Cf()
    pids = [await _photo(pool, f"ff{n}", status="rejected") for n in range(3)]
    live = await _photo(pool, "gg")
    assert await _pending(pool, *pids, live) == set(pids)
    for _ in range(3):
        assert (await RT.reconcile(pool, limit=1, s3=s3, cf=cf))["blocked"] == 1
    assert all(s3.closed(f"ff{n}") == {True} for n in range(3)) and s3.closed("gg") == {False}
    assert not await _pending(pool, *pids, live)


@pytest.mark.asyncio
async def test_files_stored_again_are_to_do_again_and_rejected_files_are_not_reused(pool):
    s3, md5 = S3(), uuid.uuid4().hex
    pid = await _photo(pool, "hh", md5=md5)
    assert set(await S._stored_by_md5(pool, [md5])) == {md5}
    await _assign(pool, pid, "rejected")
    await RT.after_decision(pool, [pid], s3=s3, cf=Cf())
    assert await S._stored_by_md5(pool, [md5]) == {}
    fid = await pool.fetchval("SELECT drive_file_id FROM shared.place_photo WHERE id = $1::uuid", pid)

    async def upsert(large):
        args = [fid, ROOT, "x", "Laos", None, "a.jpg", "a", None, None, "unmatched", large] + [None] * 7
        args += [True, False] + [None] * 10
        await pool.execute(S.UPSERT_SQL, *args)
    await upsert(None)                                                # an unchanged file: nothing stored
    assert await _state(pool, pid) and not await _pending(pool, pid)
    s3.tags.clear()                                                   # PutObject writes new objects without a tag
    await upsert("photos/zzland/hh-1600.webp")
    assert await _pending(pool, pid) == {pid}
    await RT.reconcile(pool, limit=10_000, s3=s3, cf=Cf())
    assert s3.closed("hh") == {True}
