"""AA-1414 (S314) — the link of each Drive photo folder on real Postgres (CIS 548): the photo_match job, the photo_sync
of a source with links, and the decision routes. Invented Drive ids ('zz1414…'), tours and file names only.

  * bootstrap gate: while a source has no link row its sync keeps the name match and only fills the folder ids; the
    dry run of photo_match writes nothing; the apply writes the rows and moves the photos, and a folder whose photos
    were all set by hand becomes a hand link;
  * a photo added later follows its folder (a hand link as 'manual'); a photo set alone keeps its own tour; a rename and
    a new version of the tour keep a hand link; a folder renamed to another tour's SKU is kept and listed;
  * the decision route: stale version 409, link to a tour of another country, reject, no tour, reopen, one audit row,
    the old tour's cover role cleared; a decision made while a sync runs wins;
  * photo_match stops while a photo_sync runs, and the assign route links the folder.
"""
import io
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
from conftest import BATCH_ID, DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402
from api.routers import admin_photo_folders as APF  # noqa: E402
from api.routers import admin_photos as AP  # noqa: E402
from services.jobs import photo_match_job as J  # noqa: E402
from services.photos import folder_links as FL  # noqa: E402
from services.photos import sync as S  # noqa: E402
from services.photos.drive import DriveFile, WalkedFile, WalkResult  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
MASTER = "00000000-0000-0000-0000-000000000001"
COUNTRY = "Uzbekistan"                    # no tour of it in the test data: only this file's tours are candidates
TAG = "Zz1414"


def _id(kind: str) -> str:
    return f"zz1414{kind}{uuid.uuid4().hex[:16]}"


def _jpeg() -> bytes:
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (64, 48), (10, 120, 40)).save(buf, "JPEG")
    return buf.getvalue()


class _Drive:
    async def download_to(self, file_id, dest, *, thumbnail_link=None, max_bytes=None):
        return dest.write(_jpeg())


class _S3:
    def put_object(self, **kw):
        pass


class World:
    """One Drive source with tours and folders, and the calls a person, the job and the sync make on it."""

    def __init__(self, pool):
        self.pool, self.tours = pool, []
        self.req = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(pool=pool)))
        self.files: dict[str, tuple] = {}          # file id -> (path, folder id, name)

    async def setup(self):
        self.root = _id("root")
        self.source = await self.pool.fetchval(
            """INSERT INTO shared.drive_source (country_iso2, drive_id, label, kind, created_by)
               VALUES ('UZ', $1, 'Zz 1414', 'auto', 'admin:zz1414') RETURNING id::text""", self.root)
        return self

    async def tour(self, name, duration, *, country=COUNTRY, group=None, sku=None) -> str:
        tid = str(uuid.uuid4())
        await self.pool.execute(
            """INSERT INTO silver_aa_internal.raw_tours (tour_id, tenant_id, batch_id, src_name, country, duration,
                                                         source_group_id, sku)
               VALUES ($1::uuid, $2::uuid, $3::uuid, $4, $5, $6, $7::uuid, $8)""",
            tid, MASTER, BATCH_ID, name, country, duration, group, sku)
        self.tours.append(tid)
        return tid

    def add(self, folder_id, path, *names):
        for n in names:
            self.files[_id("file")] = (path, folder_id, n)

    def rename(self, folder_id, path):
        self.files = {f: (path if d == folder_id else p, d, n) for f, (p, d, n) in self.files.items()}

    async def sync(self, **kw):
        walked = WalkResult()
        walked.photos = [WalkedFile(path.split(" › "), DriveFile(fid, n, "image/jpeg", "2026-12-01T00:00:00Z", 900),
                                    False, folder) for fid, (path, folder, n) in self.files.items()]
        async with self.pool.acquire() as conn:
            return await S.sync_folder(conn, _Drive(), _S3(), country=COUNTRY, root_id=self.root, walked=walked,
                                       source_id=self.source, kind="auto", max_new=500, name_fallback=True, **kw)

    async def match(self, **payload):
        out = {}

        async def progress(**_kw):
            pass
        ctx = SimpleNamespace(payload={"source_id": self.source, **payload}, pool=self.pool, job_id="zz",
                              progress=progress, set_result=out.update)
        return await J.run(ctx)

    async def decide(self, folder, action, *, version=None, tour_id=None):
        version = (await self.link(folder))["version"] if version is None else version
        return await APF.decide(APF.FolderDecisionRequest(action=action, tour_id=tour_id, version=version), self.req,
                                drive_folder_id=folder, x_admin_user_id="zz1414")

    async def link(self, folder) -> dict:
        async with self.pool.acquire() as conn:
            return (await FL.load_links(conn, [], [folder])).get(folder)

    async def photos(self, folder) -> dict:
        return {r["file_name"]: (r["tour"], r["match_source"], r["status"]) for r in await self.pool.fetch(
            "SELECT file_name, tour_id::text AS tour, match_source, status FROM shared.place_photo "
            "WHERE drive_folder_id = $1", folder)}

    async def photo_id(self, name) -> str:
        return await self.pool.fetchval("SELECT id::text FROM shared.place_photo WHERE file_name = $1 "
                                        "AND drive_source_id = $2::uuid", name, self.source)

    async def cleanup(self):
        p = self.pool
        await p.execute("DELETE FROM shared.job WHERE kind IN ('photo_match', 'photo_sync') "
                        "AND created_by = 'admin:zz1414'")
        await p.execute("DELETE FROM shared.place_photo WHERE drive_source_id = $1::uuid", self.source)
        await p.execute("DELETE FROM shared.photo_folder_link WHERE drive_source_id = $1::uuid", self.source)
        await p.execute("DELETE FROM shared.drive_source WHERE id = $1::uuid", self.source)
        await p.execute("DELETE FROM silver_aa_internal.raw_tours WHERE tour_id = ANY($1::uuid[])", self.tours)


@pytest_asyncio.fixture
async def w(monkeypatch):
    monkeypatch.setattr(AP, "verify_admin_secret", lambda secret: None)     # the assign route's own secret check
    pool = await asyncpg.create_pool(DSN, min_size=1, max_size=4)
    world = await World(pool).setup()
    try:
        yield world
    finally:
        await world.cleanup()
        await pool.close()


async def _opened(w) -> tuple[str, str, str, str]:
    """A source with two folders and its links applied: (loop folder, ridge folder, loop tour, ridge tour)."""
    loop, ridge = await w.tour(f"{TAG} Copper Loop", "4 days"), await w.tour(f"{TAG} Misty Ridge Trek", "3 days")
    fl, fr = _id("loop"), _id("ridge")
    w.add(fl, f"{TAG} Copper Loop - 4 days", "a1.jpg", "a2.jpg")
    w.add(fr, f"{TAG} Misty Ridge Trek - 3 days", "b1.jpg")
    await w.sync()
    await w.match(dry_run=False)
    return fl, fr, loop, ridge


@pytest.mark.asyncio
async def test_bootstrap_gate_dry_run_and_first_apply(w):
    loop, ridge = await w.tour(f"{TAG} Copper Loop", "4 days"), await w.tour(f"{TAG} Misty Ridge Trek", "3 days")
    other = await w.tour(f"{TAG} Heron Coast Cruise", "9 days")
    fl, fh, fn = _id("loop"), _id("hand"), _id("near")
    w.add(fl, f"{TAG} Copper Loop - 4 days", "a1.jpg", "a2.jpg")
    w.add(fh, "Photos from the team", "h1.jpg", "h2.jpg")
    w.add(fn, f"{TAG} Misty Ridge Hike 3D2N", "n1.jpg")            # only the score knows a hike is a trek
    out = await w.sync()
    assert out["folder_links"] is None and out["folders_by_name"] == 1          # the name match, no link row written
    assert await w.link(fl) is None
    assert await w.photos(fl) == {"a1.jpg": (loop, "auto", "matched"), "a2.jpg": (loop, "auto", "matched")}
    assert (await w.photos(fn))["n1.jpg"][0] is None
    # a person sets the whole folder by hand before there are links: only its photos are written
    done = await AP.assign(await w.photo_id("h1.jpg"), AP.AssignRequest(tour_id=other), w.req, x_admin_secret=None,
                           x_admin_user_id="zz1414")
    assert done["photos_updated"] == 2 and await w.link(fh) is None

    dry = await w.match()
    assert dry["dry_run"] is True and await w.link(fl) is None
    source = dry["sources"][0]
    assert (source["folders"], source["photos"], source["photos_without_folder"]) == (3, 5, 0)
    assert source["by_action"] == {"hand": {"folders": 1, "photos": 2}, "keep": {"folders": 1, "photos": 2},
                                   "link": {"folders": 1, "photos": 1}}
    assert [(c["action"], c["to"]["tour_id"], c["rule"]) for c in dry["changes"]] == [("link", ridge, "same")]

    applied = await w.match(dry_run=False)
    assert (applied["rows_saved"], applied["photos_moved"], applied["decided_meanwhile"]) == (3, 1, 0)
    assert (await w.photos(fn))["n1.jpg"] == (ridge, "auto", "matched")
    hand = await w.link(fh)
    assert (hand["state"], hand["tour_id"], hand["decided_by"]) == ("hand", other, FL.BACKFILL_ACTOR)
    await w.decide(fh, "link", tour_id=ridge)                      # a new decision: its person and its time
    decided = await w.link(fh)
    assert decided["decided_by"] == "admin:zz1414" and decided["decided_at"] > hand["decided_at"]
    again = await w.match(dry_run=False)
    assert (await w.link(fh))["decided_at"] == decided["decided_at"]
    assert again["changes"] == [] and again["photos_moved"] == 0 and (await w.link(fl))["version"] == 1


@pytest.mark.asyncio
async def test_later_photos_follow_a_hand_link_through_rename_and_new_version(w):
    fl, _fr, loop, ridge = await _opened(w)
    await w.pool.execute("UPDATE shared.place_photo SET photo_kind = 'tour_cover' WHERE file_name = 'a1.jpg' "
                         "AND drive_folder_id = $1", fl)
    done = await w.decide(fl, "link", tour_id=ridge)
    assert done["photos_moved"] == 2 and done["folder"]["state"] == "hand" and done["folder"]["version"] == 2
    assert await w.pool.fetchval("SELECT photo_kind FROM shared.place_photo WHERE file_name = 'a1.jpg' "
                                 "AND drive_folder_id = $1", fl) is None        # the old tour's cover role
    # one photo is set to another tour alone, then a photo is added in Drive and the folder is renamed
    await AP.assign(await w.photo_id("a2.jpg"), AP.AssignRequest(tour_id=loop, whole_folder=False), w.req,
                    x_admin_secret=None, x_admin_user_id="zz1414")
    w.add(fl, f"{TAG} Copper Loop - 4 days", "a3.jpg")
    w.rename(fl, "A quite different name")
    out = await w.sync()
    assert out["folder_links"]["hand"] == 1 and out["folders_by_hand"] == 1
    assert await w.photos(fl) == {"a1.jpg": (ridge, "manual", "matched"), "a2.jpg": (loop, "manual", "matched"),
                                  "a3.jpg": (ridge, "manual", "matched")}
    link = await w.link(fl)
    assert (link["folder_name"], link["photos"], link["version"], link["decided_name"]) == (
        "A quite different name", 3, 2, f"{TAG} Copper Loop - 4 days")
    # the tour is uploaded again: the new version takes the folder and its photos, not the photo set alone
    await w.pool.execute("UPDATE silver_aa_internal.raw_tours SET source_status = 'superseded' WHERE tour_id = $1::uuid",
                         ridge)
    newer = await w.tour(f"{TAG} Misty Ridge Trek", "3 days", group=ridge)
    await w.sync()
    assert (await w.link(fl))["tour_id"] == newer
    got = await w.photos(fl)
    assert (got["a1.jpg"][0], got["a3.jpg"][0], got["a2.jpg"][0]) == (newer, newer, loop)


@pytest.mark.asyncio
async def test_a_rename_to_another_tours_sku_is_kept_and_listed(w):
    fl, fr, loop, _ridge = await _opened(w)
    await w.tour(f"{TAG} Heron Coast Cruise", "9 days", sku="ZQ-ZZZ-1414")
    await w.decide(fl, "link", tour_id=loop)
    w.rename(fl, "Copper Loop ZQ-ZZZ-1414")
    out = await w.sync()
    assert (await w.link(fl))["reason"] == FL.R_RENAMED_OTHER_SKU and (await w.link(fl))["tour_id"] == loop
    assert [c["drive_folder_id"] for c in out["link_changes"]] == [fl]
    listed = await APF.review(w.req, kind="folder", country=COUNTRY, state=None, limit=50, offset=0)
    assert [i["drive_folder_id"] for i in listed["items"]] == [fl] and listed["items"][0]["tour"]["id"] == loop
    # a folder that is not linked by hand follows the SKU
    w.rename(fr, "Some name ZQ-ZZZ-1414")
    await w.sync()
    assert ((await w.link(fr))["rule"], (await w.link(fr))["state"]) == ("sku", "auto")


@pytest.mark.asyncio
async def test_the_decision_route(w):
    fl, fr, loop, ridge = await _opened(w)
    abroad = await w.tour(f"{TAG} Three Rivers", "9 days", country="Vietnam")
    with pytest.raises(HTTPException) as stale:
        await w.decide(fl, "link", tour_id=ridge, version=7)
    assert stale.value.status_code == 409 and stale.value.detail["folder"]["version"] == 1
    with pytest.raises(HTTPException) as unknown:
        await w.decide(_id("none"), "library", version=1)
    assert unknown.value.status_code == 404
    with pytest.raises(HTTPException) as gone:
        await w.decide(fl, "link", tour_id=str(uuid.uuid4()))
    assert gone.value.status_code == 422 and (await w.link(fl))["version"] == 1
    assert (await w.decide(fl, "link", tour_id=abroad))["folder"]["tour_id"] == abroad        # any country
    with pytest.raises(HTTPException) as first_reopen:
        await w.decide(fl, "reject_candidate", tour_id=abroad)
    assert first_reopen.value.status_code == 422
    # back to the matcher: the name decides again
    back = await w.decide(fl, "reopen")
    assert (back["folder"]["state"], back["folder"]["tour_id"], back["photos_moved"]) == ("auto", loop, 2)
    assert (await w.photos(fl))["a1.jpg"] == (loop, "auto", "matched")
    # not this tour: never offered again, also not by the next sync
    no = await w.decide(fl, "reject_candidate", tour_id=loop)
    assert no["folder"]["tour_id"] is None and loop not in [c["tour_id"] for c in no["folder"]["candidates"]]
    await w.sync()
    assert (await w.photos(fl))["a1.jpg"] == (None, "auto", "unmatched")
    # a folder of places, by hand: the next sync leaves it alone although its name is the tour's
    await w.decide(fr, "library")
    out = await w.sync()
    row = await w.link(fr)
    assert (row["state"], row["reason"], row["tour_id"]) == ("hand", "library", None) and out["link_changes"] == []
    assert (await w.photos(fr))["b1.jpg"] == (None, "auto", "unmatched")
    audit = await w.pool.fetch("SELECT actor, action, details FROM acp_shared.audit_log WHERE resource_type = "
                               "'photo_folder' AND resource_id = $1 ORDER BY created_at, chain_seq", fl)
    assert [json.loads(r["details"])["decision"] for r in audit] == ["link", "reopen", "reject_candidate"]
    assert {(r["actor"], r["action"]) for r in audit} == {("admin:zz1414", "photo_folder.decided")}
    last = json.loads(audit[-1]["details"])
    assert last["before"]["tour_id"] == loop and last["after"]["rejected_tours"] == [loop]


@pytest.mark.asyncio
async def test_a_decision_made_while_a_sync_runs_wins(w):
    fl, _fr, loop, ridge = await _opened(w)
    w.rename(fl, f"{TAG} Copper Loops - 4 days")
    async with w.pool.acquire() as conn:
        walked = [WalkedFile([path], DriveFile(f, n, "image/jpeg", None, 900), False, d)
                  for f, (path, d, n) in w.files.items()]
        links = await FL.plan_sync(conn, w.source, walked, {}, True)             # the sync has read the links …
        await w.decide(fl, "link", tour_id=ridge)                                # … a person decides …
        await conn.execute("UPDATE shared.place_photo SET tour_id = $2::uuid, match_source = 'auto' "
                           "WHERE drive_folder_id = $1 AND file_name = 'a1.jpg'", fl, loop)   # … the sync writes on
        saved = await FL.save_sync(conn, w.source, links, True)
    assert saved == {"restored": 1, "decided_meanwhile": 1}
    assert (await w.link(fl))["tour_id"] == ridge
    assert {p[:2] for p in (await w.photos(fl)).values()} == {(ridge, "manual")}
    # a sync that began before the source had links (the name match) ends after their first apply: the links win too
    await w.pool.execute("UPDATE shared.place_photo SET tour_id = $2::uuid, match_source = 'auto' "
                         "WHERE drive_folder_id = $1", fl, loop)
    async with w.pool.acquire() as conn:
        assert await FL.save_sync(conn, w.source, None, True) == {"restored": 2}
    assert {p[:2] for p in (await w.photos(fl)).values()} == {(ridge, "manual")}


@pytest.mark.asyncio
async def test_the_assign_route_links_the_folder_and_a_moved_photo_follows_its_new_folder(w):
    fl, fr, loop, ridge = await _opened(w)
    done = await AP.assign(await w.photo_id("a1.jpg"), AP.AssignRequest(tour_id=ridge), w.req, x_admin_secret=None,
                           x_admin_user_id="zz1414")
    assert done["photos_updated"] == 2
    link = await w.link(fl)
    assert (link["state"], link["tour_id"], link["decided_by"]) == ("hand", ridge, "admin:zz1414")
    await w.decide(fr, "link", tour_id=loop)
    # a2 is moved in Drive into the other folder: it was 'manual' only through its old folder
    moved = next(f for f, (_p, d, n) in w.files.items() if n == "a2.jpg")
    w.files[moved] = (f"{TAG} Misty Ridge Trek - 3 days", fr, "a2.jpg")
    await w.sync()
    assert (await w.photos(fr))["a2.jpg"] == (loop, "manual", "matched")
    # a folder that lost every photo asks nothing any more
    w.files = {f: v for f, v in w.files.items() if v[1] != fr}
    await w.sync()
    assert (await w.link(fr))["photos"] == 0 and (await w.link(fr))["state"] == "hand"


@pytest.mark.asyncio
async def test_the_review_list_and_the_match_route(w):
    fl, _fr, loop, _ridge = await _opened(w)
    await w.tour(f"{TAG} Copper Loop", "4 days")                                  # a second tour of that name and length
    await w.sync()
    listed = await APF.review(w.req, kind="folder", country=COUNTRY, state=None, limit=10, offset=0)
    assert listed["counts"] == {"folder": {"items": 1, "photos": 2}} and listed["total"] == 1
    item = listed["items"][0]
    assert (item["drive_folder_id"], item["state"], item["reason"]) == (fl, "confirm", "close_second")
    assert item["tour"]["id"] == loop and len(item["candidates"]) == 3 and len(item["sample"]) == 2
    assert [i["state"] for i in (await APF.review(w.req, kind="folder", country=COUNTRY, state="auto", limit=10,
                                                  offset=0))["items"]] == ["auto"]
    body = APF.MatchRequest(country=COUNTRY)
    first, again = [await APF.match(body, w.req, x_admin_user_id="zz1414") for _ in range(2)]
    assert first["created"] and not again["created"] and again["job_id"] == first["job_id"] and first["dry_run"]
    await w.pool.execute("""INSERT INTO shared.job (kind, status, payload, created_by, locked_by, locked_until)
                            VALUES ('photo_sync', 'running', '{}'::jsonb, 'admin:zz1414', 'zz', now())""")
    assert (await w.match(dry_run=False))["stopped"] == "photo_sync_running"
