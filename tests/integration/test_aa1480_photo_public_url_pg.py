"""AA-1480 slice 2a — migration 566: shared.photo_public_url, the url_* / cover_url_* view columns and the setting
cis.photos.public_host.

conftest replays only the file's Part A (Part B needs 253 ... 359 and the catalog recipe). Each test runs in ONE
transaction on the RDS-like state of test_aa860_migration_245 (module fixture), the way test_aa1040_migration_359 builds
it: 253 ... 289, 279 and 359 are applied as cis_owner, then the whole file, and the transaction is rolled back.

Checks: re-runnable, registered once, owner / barrier / grants kept; the old columns keep their values and the new ones
come last; with the seeded cis_api every URL is the CIS route URL of ``path``; with cdn every URL equals what
services/photos/sync.py cdn_url builds for the canonical row (medium falls back to large; no file or a key the CDN cannot
reach keeps the CIS route); an original never gets a URL; booking, tripplanner and aa_app_user read the columns through
the views although they read no table of schema shared; a hand-typed place cover is passed as is; the file refuses a
changed view. Invented names only.
"""
import os
import sys
import uuid

import psycopg2
import psycopg2.extensions
import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.insert(0, os.path.dirname(__file__))
import test_aa712_migration_228 as t228  # noqa: E402  (seed helpers only)
import test_aa860_migration_245 as t245  # noqa: E402
import test_aa990_migration_289 as t289  # noqa: E402  (helpers: _apply, _cols, _body, migration_255)
from services.photos import sync as S  # noqa: E402
from test_aa860_migration_245 import rds_like_245  # noqa: E402,F401  (module fixture: Dev after 244 + 245)
from test_aa990_migration_289 import migration_255  # noqa: E402,F401  (module autouse fixture)

BEFORE = t289.BEFORE + (t289.MIGRATION, "279_countries_iso3166.sql", "359_catalog_tour_text_updated_at.sql")
MIGRATION = "566_aa1480_photo_public_url.sql"
CONSUMERS = ("booking", "tripplanner", "aa_app_user")
SIZES = ("large", "medium", "small")
URLS = ["url_large", "url_medium", "url_small"]
COVERS = ["cover_url_large", "cover_url_medium", "cover_url_small"]
VIEWS = {"catalog.v_tour": COVERS, "catalog.v_destination": COVERS,
         "catalog.v_tour_photo": URLS, "catalog.v_destination_photo": URLS}
SHA = "ab12cd34ef56" + "0" * 52
TYPED = "https://pictures.example.com/zz1480-harbour.jpg"


class _Cur(psycopg2.extensions.cursor):
    """Carries the seeded ids and the state before the file."""


def _as(c, role, sql, *args):
    c.execute(f"SET LOCAL ROLE {role}")
    c.execute(sql, args)
    out = c.fetchall()
    c.execute("RESET ROLE")
    return out


def _photo(c, *, tour=None, dest=None, name="a.jpg", large="photos/laos/zz_A-1-1600.webp", medium=None, small=None,
           sha=None):
    pid = str(uuid.uuid4())
    c.execute("""INSERT INTO shared.place_photo (id, drive_file_id, drive_root_id, folder_path, country, file_name, tour_id,
                     destination_id, match_source, status, s3_key_large, s3_key_medium, s3_key_small, sha256)
                 VALUES (%s, %s, 'root', 'Laos/zz1480', 'Laos', %s, %s, %s, 'manual', 'matched', %s, %s, %s, %s)""",
              (pid, f"zz1480-{pid}", name, tour, dest, large, medium, small, sha))
    return pid


def _place(c, typed=None):
    did = str(uuid.uuid4())
    c.execute("""INSERT INTO shared.destinations (id, name, country, lat, lng, geo_status, cover_image_url)
                 VALUES (%s, %s, 'Laos', 18.1, 102.6, 'ok', %s)""", (did, f"zz1480 Torvane {did[:8]}", typed))
    return did


def _switch(c, value):
    c.execute("""INSERT INTO shared.setting_value (key, value, version, status, proposed_by, reason)
                 VALUES ('cis.photos.public_host', to_jsonb(%s::text), 1, 'proposed', 'zz1480',
                         'a test of the photo host switch') RETURNING id""", (value,))
    c.execute("""UPDATE shared.setting_value SET status = 'approved', self_approved = true, decided_by = 'zz1480',
                        decided_at = now() WHERE id = %s""", (c.fetchone()[0],))


def _legacy(photo_id):
    return tuple(f"{S.public_base()}/content/photos/{photo_id}?size={s}" for s in SIZES)


def _urls(c, view, key, value, cols=URLS, role="tripplanner"):
    return _as(c, role, f"SELECT {', '.join(cols)} FROM {view} WHERE {key} = %s::uuid", value)


@pytest.fixture
def cur(rds_like_245, monkeypatch):  # noqa: F811
    monkeypatch.delenv("PUBLIC_API_BASE", raising=False)     # the code defaults, which the SQL function repeats
    monkeypatch.delenv("PHOTO_CDN_BASE", raising=False)
    conn = t245._connect()
    conn.autocommit = False
    c = conn.cursor(cursor_factory=_Cur)
    try:
        c.execute("ALTER TABLE gold_aa_internal.published_tours DROP COLUMN IF EXISTS updated_at")   # Dev before 273
        c.execute("SELECT 1 FROM pg_attribute WHERE attrelid = 'geo.tour_place'::regclass AND attname = 'embedding'")
        if not c.fetchone():
            c.execute("ALTER TABLE geo.tour_place ADD COLUMN IF NOT EXISTS embedding float8[]")
        for name in BEFORE:
            t289._apply(c, name)
        c.tour, _ = t228._tour(c, name=f"zz1480 Lantern walk {uuid.uuid4().hex[:8]}", country="Laos")
        c.place, c.typed, c.bare = _place(c), _place(c, TYPED), _place(c)
        c.full = _photo(c, tour=c.tour, dest=c.place, small="photos/laos/zz_A-1-600.webp",
                        medium="photos/laos/zz_A-1-960.webp", sha=SHA)
        c.copy = _photo(c, tour=c.tour, dest=c.place, name="b.jpg", large="photos/laos/zz_B-1600.webp", sha=SHA)
        c.execute("UPDATE shared.place_photo SET created_at = now() + interval '1 hour' WHERE id = %s", (c.copy,))
        c.sparse = _photo(c, tour=c.tour, name="c.jpg", large="photos/laos/zz_C-1600.webp")
        c.odd = _photo(c, tour=c.tour, name="d.jpg", large="elsewhere/zz_D.webp", small="photos/laos/a b.webp",
                       sha="cd" * 32)
        c.on_typed = _photo(c, dest=c.typed)
        c.before = {v: t289._cols(c, v) for v in VIEWS}
        t289._apply(c, MIGRATION)
        yield c
    finally:
        conn.rollback()
        conn.close()


def test_rerunnable_registered_owned_and_columns_appended(cur):
    t289._apply(cur, MIGRATION)
    cur.execute("SELECT count(*) FROM shared.schema_versions WHERE version = '566'")
    assert cur.fetchone()[0] == 1
    for view, new in VIEWS.items():
        assert t289._cols(cur, view) == cur.before[view] + [(n, "text") for n in new], view
        cur.execute("SELECT pg_get_userbyid(relowner), reloptions FROM pg_class WHERE oid = %s::regclass", (view,))
        owner, options = cur.fetchone()
        assert owner == "catalog_owner" and "security_barrier=true" in options, view
    cur.execute("SELECT has_schema_privilege('catalog_owner', 'catalog', 'CREATE')")
    assert cur.fetchone()[0] is False


def test_the_seeded_host_gives_todays_urls(cur):
    cur.execute("SELECT public_host FROM shared.v_photo_public_host")
    assert cur.fetchone()[0] == "cis_api"
    for photo, canonical in ((cur.full, cur.full), (cur.copy, cur.full), (cur.sparse, cur.sparse), (cur.odd, cur.odd)):
        assert _urls(cur, "catalog.v_tour_photo", "photo_id", photo) == [_legacy(canonical)]
    assert _urls(cur, "catalog.v_destination_photo", "photo_id", cur.copy) == [_legacy(cur.full)]
    assert _urls(cur, "catalog.v_tour", "tour_id", cur.tour, COVERS) == [_legacy(cur.full)]
    assert _urls(cur, "catalog.v_destination", "destination_id", cur.place, COVERS) == [_legacy(cur.full)]


def test_cdn_gives_the_url_the_route_redirects_to(cur):
    _switch(cur, "cdn")
    full = tuple(S.cdn_url(f"photos/laos/zz_A-1-{w}.webp", SHA) for w in (1600, 960, 600))
    assert full[0] == "https://img.lumiguides.it.com/laos/zz_A-1-1600.webp?v=ab12cd34ef56"
    assert _urls(cur, "catalog.v_tour_photo", "photo_id", cur.full) == [full]
    assert _urls(cur, "catalog.v_tour_photo", "photo_id", cur.copy) == [full]          # one URL per file (290)
    assert _urls(cur, "catalog.v_tour", "tour_id", cur.tour, COVERS) == [full]
    assert _urls(cur, "catalog.v_destination", "destination_id", cur.place, COVERS) == [full]
    large = S.cdn_url("photos/laos/zz_C-1600.webp")                                    # no sha256: no ?v=
    assert _urls(cur, "catalog.v_tour_photo", "photo_id", cur.sparse) == [(large, large, _legacy(cur.sparse)[2])]
    assert _urls(cur, "catalog.v_tour_photo", "photo_id", cur.odd) == [_legacy(cur.odd)]


def test_the_partner_catalog_api_reads_the_view_url(cur):
    """catalog.http.v1 with the host cdn (slice 2b): the reader's statement as aa_app_user."""
    from services.catalog_http import reader

    _switch(cur, "cdn")
    cond = reader.DETAIL_COND.replace("$1::uuid[]", "%s::uuid[]")
    rows = _as(cur, "aa_app_user", "SELECT photo_id::text, url_large FROM ("
               + reader.PHOTOS_CDN_SQL.format(cond=cond) + ") x", [cur.tour])
    assert dict(rows)[cur.full] == S.cdn_url("photos/laos/zz_A-1-1600.webp", SHA)


def test_switching_the_host_moves_no_other_value(cur):
    sql = """SELECT cover_photo_path, content_hash, updated_at FROM catalog.v_tour WHERE tour_id = %s::uuid"""
    before = _as(cur, "tripplanner", sql, cur.tour)
    _switch(cur, "cdn")
    assert _as(cur, "tripplanner", sql, cur.tour) == before


@pytest.mark.parametrize("host", ["cis_api", "cdn"])
def test_every_consumer_reads_the_urls_without_table_rights(cur, host):
    _switch(cur, host)
    for role in CONSUMERS:
        cur.execute("SELECT has_table_privilege(%s, 'shared.place_photo', 'SELECT')", (role,))
        assert cur.fetchone()[0] is False, role
        for view, cols in VIEWS.items():
            rows = _as(cur, role, f"SELECT {', '.join(cols)} FROM {view} WHERE {cols[0]} IS NOT NULL")
            assert rows and all(all(r) for r in rows), (role, view)


def test_a_place_cover_typed_by_hand_is_passed_as_is(cur):
    for host in ("cis_api", "cdn"):
        if host == "cdn":
            _switch(cur, host)
        assert _urls(cur, "catalog.v_destination", "destination_id", cur.typed, COVERS) == [(TYPED,) * 3]
        assert _urls(cur, "catalog.v_destination", "destination_id", cur.bare, COVERS) == [(None,) * 3]


def test_a_job_owned_stored_cover_is_computed_from_the_photo(cur):
    cur.execute("UPDATE shared.destinations SET cover_image_url = %s WHERE id = %s", (_legacy(cur.full)[0], cur.place))
    _switch(cur, "cdn")
    (large, _, _), = _urls(cur, "catalog.v_destination", "destination_id", cur.place, COVERS)
    assert large == S.cdn_url("photos/laos/zz_A-1-1600.webp", SHA)


@pytest.mark.parametrize("size", ["original", "", None])
def test_no_url_for_another_size(cur, size):
    for host in ("cis_api", "cdn"):
        cur.execute("SELECT shared.photo_public_url(%s::uuid, %s, 'photos/a/b.webp', NULL, NULL, NULL, %s)",
                    (cur.full, size, host))
        assert cur.fetchone()[0] is None


@pytest.mark.parametrize("old, new, message", [
    ("COALESCE(photos.n, 0) AS photo_count,\n           photos.last_update", "0::bigint AS photo_count,\n"
     "           photos.last_update", "an existing column of a catalog view changed"),
    ("'/content/photos/' || r.canon_id::text AS path", "'/content/photos/' || r.photo_id::text AS path",
     "a shared photo view changed"),
    ("https://api-cis.lumiguides.it.com/content/photos/' || photo_id", "https://zz.example.com/content/photos/' || "
     "photo_id", "not today's CIS route URL"),
])
def test_the_file_refuses_a_changed_view(cur, old, new, message):
    body = t289._body(MIGRATION)
    assert body.count(old) == 1
    cur.execute("SAVEPOINT zz1480")
    try:
        cur.execute("SET LOCAL ROLE cis_owner")
        with pytest.raises(psycopg2.Error, match=message):
            cur.execute(body.replace(old, new))
    finally:
        cur.execute("ROLLBACK TO SAVEPOINT zz1480")
