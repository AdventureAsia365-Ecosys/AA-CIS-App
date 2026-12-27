"""AA-1480 slice 5b (CIS 572) — random sequences of everything that decides who may read a photo file: reject, undo, a
file leaves Google Drive and comes back, a copy that takes stored files, an edit that is stored again, a move to another
country, checks that fail in S3 or CloudFront half-way or are overtaken by a decision, a worker that dies.

After EVERY step the rule of services/photos/cdn_state.py holds: a file that is wrong has a photo that is to check. And
the files a rejected photo leaves (nothing names them any more, so nothing can check them) are closed when it
leaves them.
At the end, checks without a failure bring every file right and leave nothing to do. Fixed seeds; a failure prints the
steps. Invented names only.
"""
import asyncio
import glob
import os
import random
import sys
import uuid

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.insert(0, os.path.dirname(__file__))
from _aa1480_photo_world import ROOT, gone, open_pool, stand_ins, sync  # noqa: E402
from api.routers import admin_photos as AP  # noqa: E402
from services.photos import place_decisions as PD  # noqa: E402
from services.photos import reject_tag as RT  # noqa: E402

MIGRATIONS = os.path.join(os.path.dirname(__file__), "..", "..", "api", "migrations")
pytestmark = pytest.mark.skipif(
    not glob.glob(os.path.join(MIGRATIONS, "*_aa1480_photo_cdn_blocked_at.sql")),
    reason="the cdn_in_sync migration is not in this tree yet (the wave's migration PR merges first)")

STEPS = 60
ROWS_SQL = """SELECT id::text AS id, drive_file_id AS fid, status, cdn_in_sync,
                     array_remove(ARRAY[s3_key_large, s3_key_medium, s3_key_small, s3_key_original], NULL) AS keys
                FROM shared.place_photo WHERE drive_root_id = $1 ORDER BY drive_file_id"""


class World:
    def __init__(self, pool, seed):
        self.pool, self.rnd, self.log = pool, random.Random(seed), []
        self.s3, self.cf = stand_ins()
        self.drive: dict[str, tuple[str, str]] = {}          # file id -> (md5, country): what Drive holds now
        self.away: dict[str, tuple[str, str]] = {}
        self.made = 0

    async def rows(self):
        return [dict(r) for r in await self.pool.fetch(ROWS_SQL, ROOT)]

    async def wrong(self):
        """The files whose tag or edge copy is not what the statuses ask for."""
        rows, out = await self.rows(), {}
        for key in {k for r in rows for k in r["keys"]}:
            users = [r for r in rows if key in r["keys"]]
            want = (any(r["status"] == "rejected" for r in users)
                    and all(r["status"] in ("rejected", "gone") for r in users))
            if (self.s3.is_closed(key), key in self.cf.shut) != (want, want):
                out[key] = (want, users)
        return out

    async def assert_rule(self):
        for key, (want, users) in (await self.wrong()).items():
            assert any(not (r["status"] != "rejected" if r["cdn_in_sync"] is None else r["cdn_in_sync"])
                       for r in users), f"{key} should be {'closed' if want else 'open'}, nothing says so: {self.log}"

    async def assert_left_files_closed(self, before):
        named = {k for r in await self.rows() for k in r["keys"]}
        for key in {k for r in before for k in r["keys"]} - named:
            users = {r["status"] for r in before if key in r["keys"]}
            assert users - {"gone"} != {"rejected"} or self.s3.is_closed(key), f"{key} was left open: {self.log}"

    # ── what a person does (database only, so it may also run in the middle of a check) ──
    async def decide(self):
        rows = await self.rows()
        if not rows:
            return "nothing"
        r = self.rnd.choice(rows)
        if r["status"] == "rejected":
            await self.pool.execute(AP.ASSIGN_SQL, r["id"], None, None, "matched")
            return f"undo {r['fid']}"
        if self.rnd.random() < 0.3:
            await self.pool.execute(PD.REJECT_SQL, [r["id"]])
            return f"label reject {r['fid']}"
        await self.pool.execute(AP.ASSIGN_SQL, r["id"], None, None, "rejected")
        return f"reject {r['fid']}"

    # ── what happens in Drive, seen by the next sync ──
    async def drive_change(self):
        kind = self.rnd.choice(["new", "copy", "edit", "become a copy", "move", "leave", "leave", "back", "none"])
        md5s, fid = [m for m, _ in self.drive.values()], self.rnd.choice(sorted(self.drive) or [None])
        self.made += 1
        fresh = f"{self.made:032x}"
        if kind == "new" and len(self.drive) < 7 or fid is None:
            self.drive[f"zz1480-{self.made}"] = (fresh, "Laos")
        elif kind == "copy" and len(self.drive) < 7:
            self.drive[f"zz1480-{self.made}"] = (self.rnd.choice(md5s), "Laos")
        elif kind == "edit":
            self.drive[fid] = (fresh, self.drive[fid][1])
        elif kind == "become a copy":
            self.drive[fid] = (self.rnd.choice(md5s), self.drive[fid][1])
        elif kind == "move":
            self.drive[fid] = (fresh, "Nepal" if self.drive[fid][1] == "Laos" else "Laos")
        elif kind == "leave":
            self.away[fid] = self.drive.pop(fid)
        elif kind == "back" and self.away:
            fid = self.rnd.choice(sorted(self.away))
            self.drive[fid] = self.away.pop(fid)
        crash, stop = self.rnd.random() < 0.15, self.rnd.random() < 0.3
        self.s3.fail_after = self.rnd.randrange(8) if stop else None
        if self.rnd.random() < 0.3:                          # another process checks while the files are written
            self.s3.on_put = lambda: self._meanwhile(self._check(2))
        try:
            for country in ("Laos", "Nepal"):
                files = {f: m for f, (m, c) in self.drive.items() if c == country}
                await sync(self.pool, self.s3, files, country=country, crash=crash)
            await gone(self.pool, *self.away)
        except RuntimeError as exc:
            assert "worker died" in str(exc)
        finally:
            self.s3.on_put = None
        return f"{kind} {fid} crash={crash} s3_stops={self.s3.fail_after if stop else None}"

    # ── the checks ──
    def _meanwhile(self, coro):
        return asyncio.run_coroutine_threadsafe(coro, self.loop).result(30)

    async def _check(self, limit):
        return await RT.reconcile(self.pool, limit=limit, s3=self.s3, cf=self.cf)

    async def check(self):
        self.s3.fail_after = self.rnd.choice([None, None, None, self.rnd.randrange(12)])
        self.cf.down = self.rnd.random() < 0.25
        if self.rnd.random() < 0.3:                          # a decision between the tags and the settled rows
            self.cf.during = lambda: self.log.append(("meanwhile", self._meanwhile(self.decide())))
        try:
            if self.rnd.random() < 0.5:
                ids = [r["id"] for r in await self.rows()]
                out = await RT.after_decision(self.pool, self.rnd.sample(ids, min(2, len(ids))), s3=self.s3, cf=self.cf)
            else:
                out = await self._check(self.rnd.choice([1, 2, 50]))
        finally:
            self.cf.during = None
        return f"check cf_down={self.cf.down}: {out and {k: v for k, v in out.items() if k != 'error'}}"

    async def run(self):
        self.loop = asyncio.get_running_loop()
        for _ in range(STEPS):
            before = await self.rows()
            step = self.rnd.choices([self.decide, self.drive_change, self.check], [4, 3, 4])[0]
            self.s3.fail_after, self.cf.down = None, False
            self.log.append(await step())
            self.s3.fail_after, self.cf.down = None, False
            await self.assert_rule()
            await self.assert_left_files_closed(before)
        ours = {r["id"] for r in await self.rows()}
        for _ in range(2):
            out = await self._check(10_000)
            assert out["failed"] == 0, (out, self.log)
        left = {r["id"] for r in await self.pool.fetch(RT.PENDING_SQL, 10_000)} & ours
        assert not left and not await self.wrong(), (left, await self.wrong(), self.log)


@pytest.mark.asyncio
@pytest.mark.parametrize("seed", range(12))
async def test_random_sequences_keep_the_rule_and_end_right(monkeypatch, seed):
    monkeypatch.setenv("PHOTO_CDN_DISTRIBUTION_ID", "EZZ")
    async with open_pool() as pool:
        await World(pool, seed).run()


def test_the_stand_in_remembers_the_edge():
    s3, cf = stand_ins()
    key = f"photos/laos/{uuid.uuid4().hex}-960.webp"
    s3.put_object_tagging("zz", key, {"TagSet": [{"Key": RT.TAG_KEY, "Value": RT.TAG_VALUE}]})
    assert s3.is_closed(key) and key not in cf.shut
    cf.create_invalidation("EZZ", {"Paths": {"Items": ["/laos/*"]}})
    assert key in cf.shut
