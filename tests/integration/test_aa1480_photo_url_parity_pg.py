"""AA-1480 slice 2b — services/photos/urls.py and the SQL function shared.photo_public_url (CIS 566) give the same URL
for the same row, over every host, size and fallback; the row read behind the Python builder, the agency pool on both
pools and the reject read run on real Postgres. Every test is one transaction that is rolled back. Invented names only.
"""
import itertools
import os
import sys
import uuid

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.insert(0, os.path.dirname(__file__))
import test_aa671_pool_facets as t671  # noqa: E402
import test_aa859_t2_version_reads_pool as t859  # noqa: E402
from services.photos import cdn_invalidation as CI  # noqa: E402
from services.photos import policy  # noqa: E402
from services.photos import urls as U  # noqa: E402
from test_aa671_pool_facets import ctx  # noqa: E402,F401  (fixture)

HOSTS = ("cis_api", "cdn")
SIZES = ("large", "medium", "small", "original", "")
PID = "11111111-1111-1111-1111-111111111111"
SHA = "ab12cd34ef56" + "0" * 52
KEYS = (None, "", "photos/laos/zz_A-1-1600.webp", "photos/laos/zz b.webp", "photos/laos/zz.webp\n", "elsewhere/zz.webp",
        "photos/", "Photos/laos/zz.webp", "photos/laos/zz~1.webp", "photos/laos/zz%20.webp", "photos/laos/zzé.webp")
SQL = "SELECT shared.photo_public_url($1::uuid, $2, $3, $4, $5, $6, $7)"


@pytest.fixture(autouse=True)
def code_defaults(monkeypatch):
    monkeypatch.delenv("PUBLIC_API_BASE", raising=False)      # the code defaults, which the SQL function repeats
    monkeypatch.delenv("PHOTO_CDN_BASE", raising=False)


@pytest.fixture
def cdn(monkeypatch):
    async def host():
        return "cdn"
    monkeypatch.setattr(policy, "public_host", host)


@pytest_asyncio.fixture
async def conn():
    c = await asyncpg.connect(t671.DSN)
    tr = c.transaction()
    await tr.start()
    try:
        yield c
    finally:
        await tr.rollback()
        await c.close()


@pytest.mark.asyncio
async def test_python_and_sql_agree_on_every_fallback(conn):
    seen, statement = set(), await conn.prepare(SQL)
    for large, medium, sha in itertools.product(KEYS, KEYS, (None, "", SHA)):
        row = {"id": PID, "s3_key_large": large, "s3_key_medium": medium, "s3_key_small": medium, "sha256": sha}
        for host, size in itertools.product(HOSTS, SIZES):
            want = await statement.fetchval(PID, size, large, medium, medium, sha, host)
            assert U.photo_url(row, size, host=host) == want, (host, size, row)
            seen.add("none" if want is None else "cdn" if want.startswith("https://img.") else "route")
    assert seen == {"none", "cdn", "route"}


async def _photo(c, name, *, large, medium=None, small=None, sha=None, status="matched", tour=None):
    pid = str(uuid.uuid4())
    await c.execute(
        """INSERT INTO shared.place_photo (id, drive_file_id, drive_root_id, folder_path, country, file_name, tour_id,
               match_source, status, s3_key_large, s3_key_medium, s3_key_small, sha256)
           VALUES ($1::uuid, $2, 'root', 'Vietnam/zz1480', 'Vietnam', $3, $4, 'manual', $5, $6, $7, $8, $9)""",
        pid, f"zz1480-{pid}", name, tour, status, large, medium, small, sha)
    return pid


@pytest.mark.asyncio
async def test_the_row_read_gives_the_sql_urls_and_leaves_rejected_photos_on_the_route(conn, cdn):
    full = await _photo(conn, "a.jpg", large="photos/laos/zz-1600.webp", medium="photos/laos/zz-960.webp",
                        small="photos/laos/zz-600.webp", sha=SHA)
    bare = await _photo(conn, "b.jpg", large="photos/laos/yy-1600.webp")
    hidden = await _photo(conn, "c.jpg", large="photos/laos/xx-1600.webp", small="photos/laos/xx-600.webp",
                          status="rejected")
    built = await U.load(conn, [full, bare, hidden])
    for pid, size in itertools.product((full, bare), ("large", "medium", "small")):
        want = await conn.fetchval(
            """SELECT shared.photo_public_url(p.id, $2, p.s3_key_large, p.s3_key_medium, p.s3_key_small, p.sha256, 'cdn')
                 FROM shared.place_photo p WHERE p.id = $1::uuid""", pid, size)
        assert built.url(pid, size) == want
    assert built.url(full, "large").startswith("https://img.")
    assert built.url(hidden, "large").endswith(f"/content/photos/{hidden}?size=large")
    keys = [r["s3_key"] for r in await conn.fetch(CI.KEYS_SQL, [full, hidden])]
    assert CI.paths(keys) == ["/laos/xx-*"]                                 # only what is rejected now


@pytest.mark.asyncio
async def test_the_agency_pool_serves_the_view_url_on_both_pools(ctx, cdn, monkeypatch):  # noqa: F811
    async def fetch(self, sql, *args):            # asyncpg.Pool.fetch, which the one-connection stand-in has not
        return await ctx.conn.fetch(sql, *args)
    monkeypatch.setattr(t859._OneConnPool, "fetch", fetch, raising=False)
    await ctx.conn.execute("""UPDATE shared.place_photo SET s3_key_large = 'photos/vietnam/zz-1600.webp',
                                     s3_key_small = 'photos/vietnam/zz-600.webp' WHERE id = $1""", ctx.cover)
    on, off = await t671._browse(ctx, True), await t671._browse(ctx, False)
    assert on == off
    row = t671._by_id(on)[ctx.pt1]
    assert row["cover_image_url"] == "https://img.lumiguides.it.com/vietnam/zz-600.webp"
    assert row["cover_image_large_url"] == "https://img.lumiguides.it.com/vietnam/zz-1600.webp"
