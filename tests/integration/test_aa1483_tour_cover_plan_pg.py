"""AA-1483 — migration NEXT_cis: a read of catalog.v_tour that does not take the cover plans no photo table.

The conftest replay skips the file (catalog recipe over 566's Part B). Each test runs in ONE transaction on the RDS-like
state of test_aa860_migration_245, as test_aa1480_photo_public_url_pg does: 253 ... 359 and 566, then this file, all as
cis_owner; the transaction is rolled back.

Checks: every column of every row reads the same before and after (no photo, one, several, a staff choice, a copy of the
same file, a hand-made tour, both photo hosts); a title-only keyed read has no photo table in its plan; the file is
re-runnable; its guard refuses a view that answers differently and lets a tie between two files pass. Plans are read as EXPLAIN nodes, never as time. Invented names only.
"""
import json
import os
import sys
import uuid

import psycopg2
import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.insert(0, os.path.dirname(__file__))
import test_aa712_migration_228 as t228  # noqa: E402  (seed helpers only)
import test_aa860_migration_245 as t245  # noqa: E402
import test_aa990_migration_289 as t289  # noqa: E402  (helpers: _apply, _body, _cols)
import test_aa1480_photo_public_url_pg as t1480  # noqa: E402  (helpers: _as, _photo, _switch, _Cur)
from test_aa860_migration_245 import rds_like_245  # noqa: E402,F401  (module fixture: Dev after 244 + 245)
from test_aa990_migration_289 import migration_255  # noqa: E402,F401  (module autouse fixture)

MIGRATION = "NEXT_cis_aa1483_tour_cover_join.sql"
BEFORE = t1480.BEFORE + (t1480.MIGRATION,)
TITLE_ONLY = "SELECT title, country, duration_days FROM catalog.v_tour WHERE source_system = 'cis' AND source_id = %s"


def _rows(c):
    return dict(t1480._as(c, "booking", "SELECT tour_id::text, to_jsonb(t) FROM catalog.v_tour t"))


def _nodes(c, sql, *args):
    """The plan as the booking role gets it, as a flat list of nodes."""
    out = []

    def walk(node):
        out.append(node)
        for child in node.get("Plans", ()):
            walk(child)

    plan = t1480._as(c, "booking", "EXPLAIN (FORMAT JSON) " + sql, *args)[0][0]
    walk((json.loads(plan) if isinstance(plan, str) else plan)[0]["Plan"])
    return out


def _photo_scans(nodes):
    return [n for n in nodes if n.get("Relation Name") == "place_photo"]


@pytest.fixture
def cur(rds_like_245):  # noqa: F811
    conn = t245._connect()
    conn.autocommit = False
    c = conn.cursor(cursor_factory=t1480._Cur)
    try:
        c.execute("ALTER TABLE gold_aa_internal.published_tours DROP COLUMN IF EXISTS updated_at")   # Dev before 273
        c.execute("ALTER TABLE geo.tour_place ADD COLUMN IF NOT EXISTS embedding float8[]")
        for name in BEFORE:
            t289._apply(c, name)
        c.tours = {k: t228._tour(c, name=f"zz1483 {k} walk", country="Laos")[0]
                   for k in ("bare", "one", "several", "chosen", "copy", "hand_made")}
        c.photos = {"one": [t1480._photo(c, tour=c.tours["one"])]}
        c.photos["several"] = [t1480._photo(c, tour=c.tours["several"], name=f"{n}.jpg", sha=n * 64,
                                            large=f"photos/laos/zz_{n}-1600.webp") for n in "cab"]
        c.photos["chosen"] = [t1480._photo(c, tour=c.tours["chosen"], name=f"{n}.jpg") for n in "abc"]
        c.execute("UPDATE shared.place_photo SET photo_kind = 'tour_cover' WHERE id = %s", (c.photos["chosen"][2],))
        c.photos["copy"] = [t1480._photo(c, tour=c.tours[t], name="a.jpg", sha="ef" * 32) for t in ("copy", "copy")]
        library = t1480._photo(c, name="z.jpg")
        c.photos["hand_made"] = [library, t1480._photo(c, tour=c.tours["hand_made"], name="a.jpg")]
        c.execute("""UPDATE silver_aa_internal.raw_tours SET entry_origin = 'manual', manual_facts = %s::jsonb
                      WHERE tour_id = %s""",
                  (json.dumps({"cover_photo": library}), c.tours["hand_made"]))
        yield c
    finally:
        conn.rollback()
        conn.close()


@pytest.mark.parametrize("host", ["cis_api", "cdn"])
def test_every_column_of_every_tour_reads_the_same(cur, host):
    if host == "cdn":
        t1480._switch(cur, "cdn")
    before, cols = _rows(cur), t289._cols(cur, "catalog.v_tour")
    t289._apply(cur, MIGRATION)
    after = _rows(cur)
    assert after == before and set(cur.tours.values()) <= set(after)
    assert t289._cols(cur, "catalog.v_tour") == cols
    path = {k: after[t]["cover_photo_path"] for k, t in cur.tours.items()}
    assert path["bare"] is None and after[cur.tours["bare"]]["photo_count"] == 0
    assert path["several"] == f"/content/photos/{cur.photos['several'][1]}"          # a.jpg: first by file name
    assert path["chosen"] == f"/content/photos/{cur.photos['chosen'][2]}"            # the staff choice first
    assert path["hand_made"] == f"/content/photos/{cur.photos['hand_made'][0]}"      # the library pick first
    assert after[cur.tours["several"]]["cover_url_large"].startswith(
        "https://img." if host == "cdn" else "https://api-cis.")


def test_a_title_only_keyed_read_never_touches_the_photos(cur):
    cur.execute("SELECT source_id FROM catalog.v_tour WHERE tour_id = %s", (cur.tours["several"],))
    source_id = cur.fetchone()[0]
    assert _photo_scans(_nodes(cur, TITLE_ONLY, source_id))                          # 566: the unread cover is planned
    t289._apply(cur, MIGRATION)
    nodes = _nodes(cur, TITLE_ONLY, source_id)
    assert not _photo_scans(nodes)
    assert not [n for n in nodes if n["Node Type"] in ("WindowAgg", "Aggregate") and "photo" in json.dumps(n)]
    assert "raw_tours" in {n.get("Relation Name") for n in nodes}                    # the plan really was read


def test_rerunnable_and_owned_as_before(cur):
    meta = """SELECT pg_get_userbyid(relowner), reloptions, relacl::text, obj_description(oid, 'pg_class')
                FROM pg_class WHERE oid = 'catalog.v_tour'::regclass"""
    cur.execute(meta)
    before = cur.fetchone()
    t289._apply(cur, MIGRATION)
    t289._apply(cur, MIGRATION)
    cur.execute(meta)
    assert cur.fetchone() == before and before[0] == "catalog_owner"
    cur.execute("SELECT count(*) FROM shared.schema_versions WHERE version = 'NEXT_cis'")
    assert cur.fetchone()[0] == 1
    cur.execute("SELECT has_schema_privilege('catalog_owner', 'catalog', 'CREATE')")
    assert cur.fetchone()[0] is False


def _run_body(c, body):
    c.execute("SET LOCAL ROLE cis_owner")
    c.execute(body)
    c.execute("RESET ROLE")


OTHER_COVER = ("c.position = 1", "c.position = 2")


@pytest.mark.parametrize("change", [OTHER_COVER, ("count(*) AS n", "count(*) + 1 AS n")])
def test_the_guard_refuses_a_view_that_answers_differently(cur, change):
    body = t289._body(MIGRATION)
    assert body.count(change[0]) == 1
    with pytest.raises(psycopg2.errors.RaiseException, match="catalog.v_tour changed"):
        _run_body(cur, body.replace(*change))


def test_a_tie_between_two_files_does_not_stop_the_file(cur):
    """Two files with one name: 566's row_number() may pick either, so only that tour's cover and hash are not compared."""
    tour = t228._tour(cur, name=f"zz1483 tie {uuid.uuid4().hex[:6]}", country="Laos")[0]
    pair = {f"/content/photos/{t1480._photo(cur, tour=tour, name='same.jpg')}" for _ in range(2)}
    before = _rows(cur)
    t289._apply(cur, MIGRATION)
    cur.execute("SELECT current_setting('aa.mNEXT_cis_tied')")
    assert cur.fetchone()[0] == "{" + tour + "}"
    after = _rows(cur)
    assert after[tour]["cover_photo_path"] in pair and after[tour]["photo_count"] == 2
    before.pop(tour), after.pop(tour)
    assert after == before
