"""AA-1413 (CIS 541) — the SQL of the Drive source registry and the full-tree sync on real Postgres (lesson S231: new
SQL needs an integration test). Invented Drive ids ('zz1413…'), countries' test rows and file names only.

  * the sync upsert: a file seen under another source / root / country follows it; a gone row comes back (a
    hand-matched one as matched); the md5 is kept when a download fails;
  * mark_gone: the rows of the source the walk did not see become gone (a rejected row keeps its status and gets
    gone_at), their cover role is cleared, rows of other sources are untouched, and a row stored under a folder that
    is now another source (a path the walk skipped) is not gone;
  * the photo sheet template never names a gone photo (the prefilled file imports as is: every template row is a
    row PHOTOS_SQL finds);
  * MD5_STORED_SQL and EXISTING_SQL answer what the sync reads;
  * the routes' SQL: list (SOURCES_SQL with stored / gone counts and the latest job), add (409 on a second add of the
    same folder, 422 on an unknown country), change, deactivate, Sync now (one job per source, a second click returns
    it), POST /sync by country (both sources of one country); every add and change writes one audit row with the
    values before and after.
"""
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
from api.routers import admin_photo_sources as APS  # noqa: E402
from api.routers import admin_photos as AP  # noqa: E402
from services.photos import sources as SRC  # noqa: E402
from services.jobs import photo_sync_job as J  # noqa: E402  (registers the kind)
from services.photos import sync as S  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
MD5 = "d" * 32


def _did() -> str:
    return "zz1413" + uuid.uuid4().hex[:20]


@pytest_asyncio.fixture
async def conn():
    c = await asyncpg.connect(DSN)
    tr = c.transaction()
    await tr.start()
    try:
        yield c
    finally:
        await tr.rollback()
        await c.close()


@pytest_asyncio.fixture
async def pool():
    p = await asyncpg.create_pool(DSN, min_size=1, max_size=4)
    made: list = []
    yield p, made
    await p.execute("DELETE FROM shared.job WHERE kind = 'photo_sync' AND payload ->> 'source_id' = ANY($1::text[])",
                    made)
    await p.execute("DELETE FROM shared.drive_source WHERE id::text = ANY($1::text[])", made)
    await p.execute("DELETE FROM shared.job WHERE kind = 'photo_sync' AND created_by = 'admin:zz1413'")
    await p.close()


async def _source(c, iso2="VN", kind="auto"):
    root = _did()
    sid = await c.fetchval("""INSERT INTO shared.drive_source (country_iso2, drive_id, label, kind, created_by)
                              VALUES ($1, $2, 'Zz source', $3, 'admin:zz1413') RETURNING id::text""", iso2, root, kind)
    return sid, root


async def _upsert(c, file_id, *, root, source, country="Vietnam", folder="Zz folder", status="unmatched",
                  keep=False, large=None, md5=None, error=None):
    await c.execute(S.UPSERT_SQL, file_id, root, folder, country, folder, "zz.jpg", "zz", None, None, status,
                    large, "photos/zz/s.webp" if large else None, 10 if large else None, 10 if large else None,
                    99 if large else None, "e" * 64 if large else None, None, error, keep, False,
                    "photos/zz/o.jpg" if large else None, None, None, None, source, md5, None, None,
                    None, None)
    return await c.fetchrow("SELECT drive_root_id, country, drive_source_id::text AS source, folder_path, status, "
                            "gone_at, md5 FROM shared.place_photo WHERE drive_file_id = $1", file_id)


@pytest.mark.asyncio
async def test_a_moved_file_follows_its_new_source_root_and_country(conn):
    a, root_a = await _source(conn, "VN")
    b, root_b = await _source(conn, "TH")
    fid = _did()
    row = await _upsert(conn, fid, root=root_a, source=a, large="photos/zz/l.webp", md5=MD5)
    assert (row["source"], row["country"], row["md5"]) == (a, "Vietnam", MD5)
    row = await _upsert(conn, fid, root=root_b, source=b, country="Thailand", folder="Zz moved")
    assert (row["drive_root_id"], row["source"], row["country"], row["folder_path"]) == (root_b, b, "Thailand",
                                                                                         "Zz moved")
    assert row["md5"] == MD5                         # no new bytes this run: the stored md5 is kept
    row = await _upsert(conn, fid, root=root_b, source=b, country="Thailand", error="Drive API 500")
    assert row["md5"] == MD5


@pytest.mark.asyncio
async def test_mark_gone_and_the_way_back(conn):
    a, root_a = await _source(conn)
    b, root_b = await _source(conn)
    seen, missing, rejected, manual, other = _did(), _did(), _did(), _did(), _did()
    for fid in (seen, missing, rejected, manual):
        await _upsert(conn, fid, root=root_a, source=a)
    await _upsert(conn, other, root=root_b, source=b)
    await conn.execute("UPDATE shared.place_photo SET status = 'rejected' WHERE drive_file_id = $1", rejected)
    await conn.execute("UPDATE shared.place_photo SET match_source = 'manual', status = 'matched', "
                       "photo_kind = 'country_cover' WHERE drive_file_id = $1", manual)
    legacy = _did()                                   # a row from before CIS 541: no source, the root only
    await _upsert(conn, legacy, root=root_a, source=None)
    assert await S.mark_gone(conn, source_id=a, root_id=root_a, seen=[seen]) == 4
    rows = {r["drive_file_id"]: r for r in await conn.fetch(
        "SELECT drive_file_id, status, gone_at, photo_kind FROM shared.place_photo WHERE drive_file_id = ANY($1)",
        [seen, missing, rejected, manual, other, legacy])}
    assert rows[seen]["status"] == "unmatched" and rows[seen]["gone_at"] is None
    assert rows[missing]["status"] == "gone" and rows[missing]["gone_at"] is not None
    assert rows[legacy]["status"] == "gone"
    assert rows[rejected]["status"] == "rejected" and rows[rejected]["gone_at"] is not None
    assert rows[manual]["status"] == "gone" and rows[manual]["photo_kind"] is None
    assert rows[other]["gone_at"] is None
    assert await S.mark_gone(conn, source_id=a, root_id=root_a, seen=[seen]) == 0     # nothing twice
    back = await _upsert(conn, missing, root=root_a, source=a)
    assert back["status"] == "unmatched" and back["gone_at"] is None
    # a hand-matched row (match_source manual, its tour kept by the sync: $19) that comes back is matched again
    tour = str(uuid.uuid4())
    await conn.execute("""INSERT INTO silver_aa_internal.raw_tours (tour_id, tenant_id, batch_id, src_name, country)
                          VALUES ($1::uuid, '00000000-0000-0000-0000-000000000001'::uuid, $2::uuid, 'zz1413 tour',
                                  'Vietnam')""", tour, BATCH_ID)
    await conn.execute("UPDATE shared.place_photo SET tour_id = $2::uuid WHERE drive_file_id = $1", manual, tour)
    hand = await _upsert(conn, manual, root=root_a, source=a, keep=True)
    assert hand["gone_at"] is None and hand["status"] == "matched"


@pytest.mark.asyncio
async def test_mark_gone_spares_the_folder_of_another_source(conn):
    a, root_a = await _source(conn)
    under, beside, deeper = _did(), _did(), _did()
    await _upsert(conn, under, root=root_a, source=a, folder="Zz country › Photos of Zz")
    await _upsert(conn, deeper, root=root_a, source=a, folder="Zz country › Photos of Zz › Zz falls")
    await _upsert(conn, beside, root=root_a, source=a, folder="Zz country › Photos of Zz old")
    assert await S.mark_gone(conn, source_id=a, root_id=root_a, seen=[],
                             skip_paths=("Zz country › Photos of Zz",)) == 1
    rows = {r["drive_file_id"]: r["gone_at"] for r in await conn.fetch(
        "SELECT drive_file_id, gone_at FROM shared.place_photo WHERE drive_file_id = ANY($1)", [under, beside, deeper])}
    assert rows[under] is None and rows[deeper] is None and rows[beside] is not None


@pytest.mark.asyncio
async def test_the_sheet_template_never_names_a_gone_photo(conn):
    from services.photos import sheet
    a, root_a = await _source(conn, "LK")
    kept, gone = _did(), _did()
    for fid in (kept, gone):
        await _upsert(conn, fid, root=root_a, source=a, country="Sri Lanka", large="photos/zz/l.webp")
    await conn.execute("UPDATE shared.place_photo SET file_name = drive_file_id || '.jpg', photo_kind = 'body' "
                       "WHERE drive_file_id = ANY($1)", [kept, gone])
    await S.mark_gone(conn, source_id=a, root_id=root_a, seen=[kept])
    names = {r["file_name"] for r in await conn.fetch(sheet.TEMPLATE_SQL, "Sri Lanka")}
    assert f"{kept}.jpg" in names and f"{gone}.jpg" not in names
    # every template row is a photo the import finds (PHOTOS_SQL skips gone rows): the prefilled file imports as is
    found = {r["file_name"] for r in await conn.fetch(sheet.PHOTOS_SQL, ["sri lanka"])}
    assert names <= found


@pytest.mark.asyncio
async def test_the_sync_reads(conn):
    a, root_a = await _source(conn)
    fid = _did()
    await _upsert(conn, fid, root=root_a, source=a, large="photos/zz/l.webp", md5=MD5)
    stored = await conn.fetch(S.MD5_STORED_SQL, [MD5])
    assert stored and stored[0]["s3_key_large"] == "photos/zz/l.webp" and stored[0]["s3_key_original"]
    old = await conn.fetchrow(S.EXISTING_SQL, [fid])
    assert old["md5"] == MD5 and old["drive_source_id"] == a and old["s3_key_small"]
    row = await conn.fetchrow(SRC.SOURCES_SQL, a)
    assert row["photos_stored"] == 1 and row["photos_gone"] == 0 and row["country"] == "Vietnam"
    src = await conn.fetchrow(J.SOURCE_SQL, a)
    assert src["country"] == "Vietnam" and src["drive_id"] == root_a
    await conn.execute(J.SOURCE_DONE_SQL, a, '{"photos": 1, "skipped": {"doc": 2}}')
    await conn.execute(J.SOURCE_FAILED_SQL, a, "DriveError: Drive API 500 backendError")
    done = await conn.fetchrow("SELECT last_ok_at, last_walk_at, last_error, counts FROM shared.drive_source "
                               "WHERE id = $1::uuid", a)
    assert done["last_ok_at"] and done["last_walk_at"] and "backendError" in done["last_error"]


def _req(p):
    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(pool=p)))


@pytest.mark.asyncio
async def test_add_change_and_sync_a_source(pool, monkeypatch):
    monkeypatch.setattr(AP, "verify_admin_secret", lambda secret: None)    # the route's own secret check
    p, made = pool
    link = f"https://drive.google.com/drive/folders/{_did()}?usp=sharing"
    body = APS.SourceCreateRequest(link=link, country_iso2="lk", label="Zz Sri Lanka extra", kind="place_library")
    got = await APS.create_source(body, _req(p), x_admin_user_id="zz1413")
    made.append(got["id"])
    assert got["country"] == "Sri Lanka" and got["kind"] == "place_library" and got["active"]
    assert got["created_by"] == "admin:zz1413" and got["photos_stored"] == 0
    with pytest.raises(HTTPException) as dup:
        await APS.create_source(body, _req(p), x_admin_user_id="zz1413")
    assert dup.value.status_code == 409 and dup.value.detail["source_id"] == got["id"]
    with pytest.raises(HTTPException) as bad:
        await APS.create_source(APS.SourceCreateRequest(link=_did(), country_iso2="QQ", label="Zz"), _req(p))
    assert bad.value.status_code == 422

    changed = await APS.update_source(got["id"], APS.SourceUpdateRequest(label="Zz renamed", supplier_hint="Zz Co"),
                                     _req(p), x_admin_user_id="zz1413")
    assert changed["label"] == "Zz renamed" and changed["supplier_hint"] == "Zz Co"

    first = await APS.sync_source(got["id"], _req(p), APS.SourceSyncRequest(), x_admin_user_id="zz1413")
    again = await APS.sync_source(got["id"], _req(p), None, x_admin_user_id="zz1413")
    assert first["created"] and not again["created"] and again["job_id"] == first["job_id"]
    listed = await APS.list_sources(_req(p))
    mine = next(s for s in listed["sources"] if s["id"] == got["id"])
    assert mine["job_id"] == first["job_id"] and mine["job_status"] == "queued"

    # POST /sync by country: one job per active source of Sri Lanka (the seeded tour folders and this one)
    out = await AP.sync(AP.SyncRequest(countries=["Sri Lanka"]), _req(p), x_admin_secret=None,
                        x_admin_user_id="zz1413")
    assert len(out["jobs"]) >= 2 and out["folders"] == ["Sri Lanka"]
    assert next(j for j in out["jobs"] if j["source_id"] == got["id"])["job_id"] == first["job_id"]

    off = await APS.update_source(got["id"], APS.SourceUpdateRequest(active=False, country_iso2="VN"), _req(p),
                                  x_admin_user_id="zz1413")
    assert off["active"] is False and off["country"] == "Vietnam"
    audit = await p.fetch("SELECT actor, action, details FROM acp_shared.audit_log "
                          "WHERE resource_type = 'drive_source' AND resource_id = $1 ORDER BY created_at, chain_seq",
                          got["id"])
    assert [r["action"] for r in audit] == ["photo_source.added", "photo_source.changed", "photo_source.changed"]
    assert {r["actor"] for r in audit} == {"admin:zz1413"}
    last = json.loads(audit[2]["details"])
    assert last == {"before": {"country_iso2": "LK", "active": True}, "after": {"country_iso2": "VN", "active": False}}
    with pytest.raises(HTTPException) as none:
        await APS.update_source(str(uuid.uuid4()), APS.SourceUpdateRequest(active=True), _req(p))
    assert none.value.status_code == 404
