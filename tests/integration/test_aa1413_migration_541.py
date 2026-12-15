"""AA-1413 (S312) — CIS 541: the Drive source registry, the place_photo columns of the full-tree walk and the three
scale settings (conftest replays every migration). Each test runs in one transaction that is rolled back; invented
Drive ids ('zz1413…') and file names only.

  * registered; seven seeded sources (the old CON_FOLDERS list, one per country), every drive_id unique; no new
    Drive id is written in the public repo;
  * the table's CHECKs (kind, drive_id shape, label, counts) and the country FK refuse bad rows;
  * cis_app may SELECT, INSERT, UPDATE a source, never DELETE it;
  * place_photo: status 'gone' needs gone_at, md5 is 32 lower-case hex, the source FK is SET NULL on delete;
  * each setting equals the compiled default the reader serves, within its bounds;
  * a re-run of the file body changes nothing and backfills drive_source_id of a row whose root is a source.
"""
import json
import os
import pathlib
import sys
import uuid

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402
from services.photos import policy as P  # noqa: E402
from shared import settings  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
M541 = os.path.join(os.path.dirname(__file__), "..", "..", "api", "migrations",
                    "541_aa1413_drive_source_registry.sql")
EXPECTED = {
    P.MAX_PARALLEL_SOURCES_KEY: (2, 1, 6, "sources"),
    P.MAX_NEW_PER_RUN_KEY: (600, 1, 20000, "photos"),
    P.WALK_MAX_DEPTH_KEY: (12, 2, 32, "levels"),
}
INSERT_SOURCE = """INSERT INTO shared.drive_source (country_iso2, drive_id, label, kind, created_by)
                   VALUES ($1, $2, $3, $4, 'admin:zz') RETURNING id::text"""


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


def _drive_id() -> str:
    return "zz1413" + uuid.uuid4().hex[:20]


async def _photo(c, source_id, root, status="unmatched"):
    return str(await c.fetchval(
        """INSERT INTO shared.place_photo (drive_file_id, drive_root_id, folder_path, country, file_name, status,
               drive_source_id)
           VALUES ($1, $2, 'Zz folder', 'Zz1413land', 'zz.jpg', $3, $4::uuid) RETURNING id""",
        _drive_id(), root, status, source_id))


@pytest.mark.asyncio
async def test_541_registered_and_seven_sources_seeded(conn):
    assert await conn.fetchval("SELECT version FROM shared.schema_versions WHERE version = '541'") == "541"
    rows = await conn.fetch("SELECT country_iso2, kind, drive_id FROM shared.drive_source "
                            "WHERE created_by = 'migration:541'")
    assert len(rows) == 7
    assert sorted(r["country_iso2"] for r in rows) == ["BT", "CN", "KR", "LK", "MN", "PH", "TW"]
    assert {r["kind"] for r in rows} == {"auto"}
    assert len({r["drive_id"] for r in rows}) == 7


def test_541_seeds_no_drive_id_beyond_the_old_folder_list():
    """DM-6.10: a link-shared folder opens with its id, so the seed holds only the ids that were already public in
    the code (the seven of the old folder list); every other source is added in the app."""
    import re

    body = pathlib.Path(M541).read_text(encoding="utf-8")
    seed = body[body.index("INSERT INTO shared.drive_source"):body.index("ON CONFLICT (drive_id)")]
    assert len(re.findall(r"'1[A-Za-z0-9_-]{20,}'", seed)) == 7


@pytest.mark.asyncio
async def test_source_checks_and_country_fk(conn):
    good = _drive_id()
    await conn.fetchval(INSERT_SOURCE, "VN", good, "Zz source", "auto")
    await _refused(conn, asyncpg.UniqueViolationError, INSERT_SOURCE, "VN", good, "Zz again", "auto")
    await _refused(conn, asyncpg.CheckViolationError, INSERT_SOURCE, "VN", _drive_id(), "Zz", "everything")
    await _refused(conn, asyncpg.CheckViolationError, INSERT_SOURCE, "VN", "bad id/../x", "Zz", "auto")
    await _refused(conn, asyncpg.CheckViolationError, INSERT_SOURCE, "VN", _drive_id(), "   ", "auto")
    await _refused(conn, asyncpg.ForeignKeyViolationError, INSERT_SOURCE, "QQ", _drive_id(), "Zz", "auto")
    await _refused(conn, asyncpg.CheckViolationError,
                   "UPDATE shared.drive_source SET counts = '[1]'::jsonb WHERE drive_id = $1", good)


@pytest.mark.asyncio
async def test_cis_app_writes_but_never_deletes_a_source(conn):
    sid = await conn.fetchval(INSERT_SOURCE, "TH", _drive_id(), "Zz cis_app", "place_library")
    await conn.execute("GRANT USAGE ON SCHEMA shared TO cis_app")
    await conn.execute("SET LOCAL ROLE cis_app")
    assert await conn.fetchval("SELECT count(*) AS n FROM shared.drive_source WHERE id = $1::uuid", sid) == 1
    await conn.execute("UPDATE shared.drive_source SET active = false, updated_at = now() WHERE id = $1::uuid", sid)
    await conn.fetchval(INSERT_SOURCE, "TH", _drive_id(), "Zz by cis_app", "auto")
    await _refused(conn, asyncpg.InsufficientPrivilegeError,
                   "DELETE FROM shared.drive_source WHERE id = $1::uuid", sid)


@pytest.mark.asyncio
async def test_place_photo_gone_md5_and_source_fk(conn):
    root = _drive_id()
    sid = await conn.fetchval(INSERT_SOURCE, "VN", root, "Zz photos", "auto")
    pid = await _photo(conn, sid, root)
    await _refused(conn, asyncpg.CheckViolationError,
                   "UPDATE shared.place_photo SET status = 'gone' WHERE id = $1::uuid", pid)
    await conn.execute("UPDATE shared.place_photo SET status = 'gone', gone_at = now() WHERE id = $1::uuid", pid)
    await _refused(conn, asyncpg.CheckViolationError,
                   "UPDATE shared.place_photo SET status = 'lost' WHERE id = $1::uuid", pid)
    await _refused(conn, asyncpg.CheckViolationError,
                   "UPDATE shared.place_photo SET md5 = 'ABC' WHERE id = $1::uuid", pid)
    await conn.execute("UPDATE shared.place_photo SET md5 = $2 WHERE id = $1::uuid", pid, "0" * 31 + "f")
    await conn.execute("DELETE FROM shared.drive_source WHERE id = $1::uuid", sid)   # superuser: the FK sets NULL
    assert await conn.fetchval("SELECT drive_source_id FROM shared.place_photo WHERE id = $1::uuid", pid) is None


@pytest.mark.asyncio
async def test_settings_equal_the_compiled_defaults(conn):
    for key, (default, lo, hi, unit) in EXPECTED.items():
        row = await conn.fetchrow("SELECT default_value, min_value, max_value, unit, enforced, approval "
                                  "FROM shared.setting_definition WHERE key = $1", key)
        assert row is not None, key
        assert json.loads(row["default_value"]) == default == settings.definition(key).default_value
        assert (float(row["min_value"]), float(row["max_value"]), row["unit"]) == (lo, hi, unit)
        assert row["enforced"] and row["approval"] == "single"


@pytest.mark.asyncio
async def test_rerun_changes_nothing_and_backfills_the_source(conn):
    root = _drive_id()
    await conn.fetchval(INSERT_SOURCE, "TH", root, "Zz backfill", "place_library")
    pid = await _photo(conn, None, root)
    sql = pathlib.Path(M541).read_text(encoding="utf-8").replace("BEGIN;", "", 1).rsplit("COMMIT;", 1)[0]
    n_sources = await conn.fetchval("SELECT count(*) FROM shared.drive_source")
    n_keys = await conn.fetchval("SELECT count(*) FROM shared.setting_definition WHERE key = ANY($1::text[])",
                                 list(P.SCALE_KEYS))
    await conn.execute(sql)
    assert await conn.fetchval("SELECT count(*) FROM shared.drive_source") == n_sources
    assert await conn.fetchval("SELECT count(*) FROM shared.setting_definition WHERE key = ANY($1::text[])",
                               list(P.SCALE_KEYS)) == n_keys == 3
    got = await conn.fetchval("SELECT s.drive_id FROM shared.place_photo p JOIN shared.drive_source s "
                              "ON s.id = p.drive_source_id WHERE p.id = $1::uuid", pid)
    assert got == root
