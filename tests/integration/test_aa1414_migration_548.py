"""AA-1414 (S314) — CIS 548: shared.photo_folder_link, shared.photo_place_review and place_photo.drive_folder_id
(conftest replays every migration). Each test runs in one transaction that is rolled back; invented Drive ids ('zz1414…')
and names only.

  * registered; both tables exist without rows; the column exists and is empty of a default;
  * the CHECKs: state, rule, score, at most three candidates, the folder id shape, "hand" exactly when decided_by is set;
  * deleting a tour leaves the folder row with tour_id NULL (a hand decision survives); deleting a photo removes its
    review row; deleting a place clears the suggestion;
  * cis_app may SELECT, INSERT, UPDATE both tables, never DELETE;
  * 548 seeds no setting; a re-run changes nothing.
"""
import os
import pathlib
import sys
import uuid

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
from conftest import BATCH_ID, DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
M548 = os.path.join(os.path.dirname(__file__), "..", "..", "api", "migrations", "548_aa1414_photo_folder_link.sql")
MASTER = "00000000-0000-0000-0000-000000000001"
LINK = """INSERT INTO shared.photo_folder_link (drive_folder_id, drive_source_id, folder_path, folder_name, state, rule,
                                               score, candidates, decided_by, tour_id)
          VALUES ($1, $2::uuid, 'Zz › Copper Loop', 'Copper Loop', $3, $4, $5, $6::jsonb, $7, $8::uuid)"""
REVIEW = """INSERT INTO shared.photo_place_review (photo_id, kind, label_key, source_country_iso2, state, decided_by,
                                                  suggested_destination_id)
            VALUES ($1::uuid, $2, 'copper falls', 'VN', $3, $4, $5::uuid)"""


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


async def _refused(c, exc, sql, *args):
    with pytest.raises(exc):
        async with c.transaction():
            await c.execute(sql, *args)


def _did() -> str:
    return "zz1414" + uuid.uuid4().hex[:20]


async def _source(c) -> str:
    return await c.fetchval("""INSERT INTO shared.drive_source (country_iso2, drive_id, label, kind, created_by)
                               VALUES ('VN', $1, 'Zz 1414', 'auto', 'admin:zz1414') RETURNING id::text""", _did())


async def _tour(c) -> str:
    tid = str(uuid.uuid4())
    await c.execute("""INSERT INTO silver_aa_internal.raw_tours (tour_id, tenant_id, batch_id, src_name, country)
                       VALUES ($1::uuid, $2::uuid, $3::uuid, 'Zz1414 Copper Loop', 'Vietnam')""", tid, MASTER, BATCH_ID)
    return tid


async def _photo(c) -> str:
    return str(await c.fetchval(
        """INSERT INTO shared.place_photo (drive_file_id, drive_root_id, folder_path, country, file_name, status)
           VALUES ($1, 'zz1414root00', 'Zz', 'Vietnam', 'zz.jpg', 'unmatched') RETURNING id""", _did()))


@pytest.mark.asyncio
async def test_548_registered_and_empty(conn):
    assert await conn.fetchval("SELECT count(*) AS n FROM shared.schema_versions WHERE version = '548'") == 1
    assert await conn.fetchval("SELECT count(*) AS n FROM shared.photo_folder_link") == 0
    assert await conn.fetchval("SELECT count(*) AS n FROM shared.photo_place_review") == 0
    col = await conn.fetchrow("""SELECT is_nullable, column_default FROM information_schema.columns
                                  WHERE table_schema = 'shared' AND table_name = 'place_photo'
                                    AND column_name = 'drive_folder_id'""")
    assert col["is_nullable"] == "YES" and col["column_default"] is None


@pytest.mark.asyncio
async def test_folder_link_checks(conn):
    sid = await _source(conn)
    good = _did()
    await conn.execute(LINK, good, sid, "auto", "exact", 0.95, '[{"score": 0.95}]', None, None)
    row = await conn.fetchrow("SELECT version, photos, rejected_tours FROM shared.photo_folder_link "
                              "WHERE drive_folder_id = $1", good)
    assert (row["version"], row["photos"], row["rejected_tours"]) == (1, 0, [])
    await _refused(conn, asyncpg.UniqueViolationError, LINK, good, sid, "auto", "exact", 0.9, "[]", None, None)
    bad = asyncpg.CheckViolationError
    await _refused(conn, bad, LINK, _did(), sid, "maybe", None, None, "[]", None, None)
    await _refused(conn, bad, LINK, _did(), sid, "auto", "guess", None, "[]", None, None)
    await _refused(conn, bad, LINK, _did(), sid, "auto", "exact", 1.2, "[]", None, None)
    await _refused(conn, bad, LINK, _did(), sid, "review", None, None, "[1, 2, 3, 4]", None, None)
    await _refused(conn, bad, LINK, _did(), sid, "review", None, None, "{}", None, None)
    await _refused(conn, bad, LINK, "bad id/..", sid, "review", None, None, "[]", None, None)
    # a hand decision names its person, and only a hand decision does
    await _refused(conn, bad, LINK, _did(), sid, "hand", "hand", None, "[]", None, None)
    await _refused(conn, bad, LINK, _did(), sid, "auto", "exact", None, "[]", "admin:zz", None)
    await conn.execute(LINK, _did(), sid, "hand", None, None, "[]", "admin:zz", None)       # "no tour", by hand
    await _refused(conn, asyncpg.ForeignKeyViolationError, LINK, _did(), str(uuid.uuid4()), "review", None, None, "[]",
                   None, None)


@pytest.mark.asyncio
async def test_a_deleted_tour_photo_or_place_leaves_no_dangling_row(conn):
    sid, tid, fid = await _source(conn), await _tour(conn), _did()
    await conn.execute(LINK, fid, sid, "hand", "hand", None, "[]", "admin:zz", tid)
    await conn.execute("DELETE FROM silver_aa_internal.raw_tours WHERE tour_id = $1::uuid", tid)
    row = await conn.fetchrow("SELECT state, tour_id, decided_by FROM shared.photo_folder_link "
                              "WHERE drive_folder_id = $1", fid)
    assert (row["state"], row["tour_id"], row["decided_by"]) == ("hand", None, "admin:zz")
    place = str(await conn.fetchval("INSERT INTO shared.destinations (name, country, lat, lng) "
                                    "VALUES ('Zz1414 Copper Falls', 'Vietnam', 12.5, 108.5) RETURNING id"))
    pid = await _photo(conn)
    await conn.execute(REVIEW, pid, "place", "open", None, place)
    await conn.execute("DELETE FROM shared.destinations WHERE id = $1::uuid", place)
    assert await conn.fetchval("SELECT suggested_destination_id FROM shared.photo_place_review "
                               "WHERE photo_id = $1::uuid", pid) is None
    await conn.execute("DELETE FROM shared.place_photo WHERE id = $1::uuid", pid)
    assert await conn.fetchval("SELECT count(*) AS n FROM shared.photo_place_review WHERE photo_id = $1::uuid", pid) == 0


@pytest.mark.asyncio
async def test_place_review_checks(conn):
    pid = await _photo(conn)
    bad = asyncpg.CheckViolationError
    await _refused(conn, bad, REVIEW, pid, "colour", "open", None, None)
    await _refused(conn, bad, REVIEW, pid, "place", "maybe", None, None)
    await _refused(conn, bad, REVIEW, pid, "place", "dismissed", None, None)      # a decision names its person
    await _refused(conn, bad, REVIEW, pid, "place", "open", "admin:zz", None)
    await conn.execute(REVIEW, pid, "wrong_country", "open", None, None)
    await _refused(conn, asyncpg.UniqueViolationError, REVIEW, pid, "no_place", "open", None, None)
    await conn.execute("UPDATE shared.photo_place_review SET state = 'dismissed', decided_by = 'admin:zz', "
                       "decided_at = now() WHERE photo_id = $1::uuid", pid)


@pytest.mark.asyncio
async def test_cis_app_writes_but_never_deletes(conn):
    sid, pid, fid = await _source(conn), await _photo(conn), _did()
    await conn.execute("GRANT USAGE ON SCHEMA shared TO cis_app")
    await conn.execute("SET LOCAL ROLE cis_app")
    await conn.execute(LINK, fid, sid, "review", None, None, "[]", None, None)
    await conn.execute("UPDATE shared.photo_folder_link SET version = version + 1 WHERE drive_folder_id = $1", fid)
    await conn.execute(REVIEW, pid, "place", "open", None, None)
    await conn.execute("UPDATE shared.photo_place_review SET reason = 'zz' WHERE photo_id = $1::uuid", pid)
    denied = asyncpg.InsufficientPrivilegeError
    await _refused(conn, denied, "DELETE FROM shared.photo_folder_link WHERE drive_folder_id = $1", fid)
    await _refused(conn, denied, "DELETE FROM shared.photo_place_review WHERE photo_id = $1::uuid", pid)


@pytest.mark.asyncio
async def test_548_rerun_changes_nothing(conn):
    body = pathlib.Path(M548).read_text(encoding="utf-8")
    assert "setting_definition" not in body and "settings-seed" not in body    # a seed ships with its reader
    sid, fid = await _source(conn), _did()
    await conn.execute(LINK, fid, sid, "auto", "exact", 0.9, "[]", None, None)
    await conn.execute(body.replace("BEGIN;", "", 1).rsplit("COMMIT;", 1)[0])
    assert await conn.fetchval("SELECT state FROM shared.photo_folder_link WHERE drive_folder_id = $1", fid) == "auto"
    assert await conn.fetchval("SELECT count(*) AS n FROM shared.schema_versions WHERE version = '548'") == 1
