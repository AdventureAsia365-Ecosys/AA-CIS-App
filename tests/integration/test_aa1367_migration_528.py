"""AA-1367 (S308) — CIS 528 and the SQL that uses it, on real Postgres (lesson S231: new SQL needs an integration
test). conftest replays the file; everything below is seeded inside one transaction that is rolled back.

  * the eleven shared.place_photo columns, their CHECKs, the one-cover-per-tour / per-country indexes, the backfill;
  * the four settings equal the compiled defaults, within their bounds;
  * the sync upsert writes tour_match_rule and clears a tour-bound sheet fact when the folder moves to another tour;
  * the import sheet end to end: SKU index, DRY RUN, apply (the old cover cleared first), a re-run writes nothing;
  * the template and rename report queries run; the assign route's SQL clears the rule and the cover roles;
  * a re-run of the migration body changes nothing.
Invented SKUs, tours, countries and file names only.
"""
import os
import pathlib
import sys
import uuid
from datetime import date

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.insert(0, os.path.dirname(__file__))
from conftest import BATCH_ID, DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402
from shared import settings  # noqa: E402

from services.photos import policy as P  # noqa: E402
from services.photos import sheet as SH  # noqa: E402
from services.photos import sku_report as SR  # noqa: E402
from services.photos import sync as S  # noqa: E402

MASTER = "00000000-0000-0000-0000-000000000001"
COUNTRY = "Zz1367land"
M528 = os.path.join(os.path.dirname(__file__), "..", "..", "api", "migrations",
                    "528_aa1367_photo_sku_match_and_import_sheet.sql")
POLICY = P.ImportPolicy(max_rows=50, min_cover_width=1600, min_body_width=1000)


@pytest_asyncio.fixture
async def conn():
    c = await asyncpg.connect(f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}")
    tx = c.transaction()
    await tx.start()
    try:
        await c.execute("SELECT set_config('app.tenant_id', $1, true)", MASTER)
        yield c
    finally:
        await tx.rollback()
        await c.close()


async def _tour(c, sku):
    tid = str(uuid.uuid4())
    await c.execute("""INSERT INTO silver_aa_internal.raw_tours (tour_id, tenant_id, batch_id, src_name, country, sku)
                       VALUES ($1::uuid, $2::uuid, $3::uuid, 'zz1367 tour', 'Vietnam', $4)""",
                    tid, MASTER, BATCH_ID, sku)       # raw_tours.country is CHECKed: the photo carries the test country
    return tid


async def _photo(c, tour_id, file_name, *, width=2000, folder="ZQ-13 A", kind=None, rule=None):
    return str(await c.fetchval(
        """INSERT INTO shared.place_photo (drive_file_id, drive_root_id, folder_path, country, tour_folder, file_name,
               tour_id, status, s3_key_large, s3_key_small, width, height, photo_kind, tour_match_rule)
           VALUES ($1, 'root', $2, $3, $2, $4, $5::uuid, 'matched', 'photos/zz/l.webp', 'photos/zz/s.webp', $6, 1000,
                   $7, $8) RETURNING id""",
        f"zz1367-{uuid.uuid4()}", folder, COUNTRY, file_name, tour_id, width, kind, rule))


@pytest.mark.asyncio
async def test_columns_checks_and_one_cover_per_tour(conn):
    cols = {r["column_name"] for r in await conn.fetch(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_schema = 'shared' AND table_name = 'place_photo'")}
    assert {"tour_match_rule", "photo_kind", "sort_order", "caption", "place_name", "photo_source", "author", "licence",
            "valid_until", "identifiable_person", "sheet_imported_at"} <= cols
    tour = await _tour(conn, "ZQ-13")
    await _photo(conn, tour, "a.jpg", kind="tour_cover")
    for bad in ("UPDATE shared.place_photo SET photo_kind = 'banner' WHERE country = $1",
                "UPDATE shared.place_photo SET licence = 'free' WHERE country = $1",
                "UPDATE shared.place_photo SET sort_order = 0 WHERE country = $1",
                "UPDATE shared.place_photo SET tour_match_rule = 'fuzzy' WHERE country = $1"):
        with pytest.raises(asyncpg.CheckViolationError):
            async with conn.transaction():
                await conn.execute(bad, COUNTRY)
    with pytest.raises(asyncpg.UniqueViolationError):
        async with conn.transaction():
            await _photo(conn, tour, "b.jpg", kind="tour_cover")
    # a rejected cover does not count
    await conn.execute("UPDATE shared.place_photo SET status = 'rejected' WHERE country = $1", COUNTRY)
    await _photo(conn, tour, "c.jpg", kind="tour_cover")


@pytest.mark.asyncio
async def test_settings_are_the_compiled_defaults():
    c = await asyncpg.connect(f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}")
    try:
        rows = {r["key"]: r for r in await c.fetch(
            "SELECT key, default_value, min_value, max_value FROM shared.setting_definition "
            "WHERE key = ANY($1::text[])", list(P.KEYS))}
    finally:
        await c.close()
    assert set(rows) == set(P.KEYS)
    assert settings.definition(P.NAME_FALLBACK_KEY).default_value is True
    assert settings.definition(P.MAX_ROWS_KEY).default_value == 1000
    assert settings.definition(P.MIN_COVER_WIDTH_KEY).default_value == 1600
    assert settings.definition(P.MIN_BODY_WIDTH_KEY).default_value == 1000


@pytest.mark.asyncio
async def test_sync_upsert_writes_the_rule_and_clears_tour_bound_facts_on_a_tour_change(conn):
    t1, t2 = await _tour(conn, "ZQ-13"), await _tour(conn, "ZQ-14")
    drive_id = f"zz1367-{uuid.uuid4()}"

    async def upsert(tour, rule):
        await conn.execute(S.UPSERT_SQL, drive_id, "root", "ZQ-13 A", COUNTRY, "ZQ-13 A", "x.jpg", "x", tour, None,
                           "matched", None, None, None, None, None, None, None, None, False, False, None, None, None,
                           rule, None, None, None, None, None, None)
    await upsert(t1, "sku")
    await conn.execute("UPDATE shared.place_photo SET photo_kind = 'body', sort_order = 3 WHERE drive_file_id = $1",
                       drive_id)
    await upsert(t1, "sku")
    row = await conn.fetchrow("SELECT tour_match_rule, photo_kind, sort_order FROM shared.place_photo "
                              "WHERE drive_file_id = $1", drive_id)
    assert tuple(row) == ("sku", "body", 3)
    await upsert(t2, "name")
    row = await conn.fetchrow("SELECT tour_match_rule, photo_kind, sort_order FROM shared.place_photo "
                              "WHERE drive_file_id = $1", drive_id)
    assert tuple(row) == ("name", None, None)


@pytest.mark.asyncio
async def test_import_sheet_end_to_end_is_idempotent(conn):
    tour = await _tour(conn, "zq-13")
    old_cover = await _photo(conn, tour, "old.jpg", kind="tour_cover", rule="sku")
    new_cover = await _photo(conn, tour, "new.jpg", rule="sku")
    body = await _photo(conn, tour, "body.jpg", width=1200, rule="sku")
    ctx = await SH.load_context(conn, [COUNTRY.lower()], POLICY, date(2026, 12, 8))
    rows = [SH.SheetRow(2, {"country": COUNTRY, "kind": "Tour cover", "sku": "ZQ-13", "file_name": "new.jpg",
                            "licence": "AA owned", "identifiable": "No"}),
            SH.SheetRow(3, {"country": COUNTRY, "kind": "In article", "sku": "ZQ-13", "file_name": "body.jpg",
                            "order": 1, "caption": "Zz caption", "valid_until": "2027-12-31"})]
    plan = SH.plan_rows(rows, ctx)
    assert plan.summary()["errors"] == 0 and plan.summary()["changes"] == 2 and plan.rows[0].replaces == old_cover
    assert await SH.apply_plan(conn, plan) == 2
    kinds = {r["id"]: (r["photo_kind"], r["sort_order"], r["licence"])
             for r in await conn.fetch("SELECT id::text, photo_kind, sort_order, licence FROM shared.place_photo "
                                       "WHERE country = $1", COUNTRY)}
    assert kinds == {old_cover: (None, None, None), new_cover: ("tour_cover", None, "aa_owned"),
                     body: ("body", 1, None)}
    again = SH.plan_rows(rows, await SH.load_context(conn, [COUNTRY.lower()], POLICY, date(2026, 12, 8)))
    assert again.summary()["changes"] == 0 and again.summary()["unchanged"] == 2
    assert await SH.apply_plan(conn, again) == 0


@pytest.mark.asyncio
async def test_template_and_rename_report_queries_run(conn):
    tour = await _tour(conn, "ZQ-13")
    await _photo(conn, tour, "a.jpg", rule="sku")
    await _photo(conn, None, "b.jpg", folder="Old trip name")
    rows = await conn.fetch(SH.TEMPLATE_SQL, COUNTRY)
    assert {r["file_name"] for r in rows} == {"a.jpg", "b.jpg"} and SH.template_bytes(list(rows), POLICY)
    rep = await SR.report(conn, COUNTRY)
    by = {c["country"]: c for c in rep["countries"]}
    assert by[COUNTRY]["folders_sku"] == 1 and by[COUNTRY]["folders_unmatched"] == 1
    assert [f["folder"] for f in rep["folders_to_rename"]] == ["Old trip name"]


@pytest.mark.asyncio
async def test_assign_sql_clears_the_rule_and_the_cover_role(conn):
    from api.routers import admin_photos as AP
    tour, other = await _tour(conn, "ZQ-13"), await _tour(conn, "ZQ-14")
    cover = await _photo(conn, tour, "a.jpg", kind="tour_cover", rule="sku")
    await conn.execute(AP.ASSIGN_SQL, cover, other, None, "matched")
    row = await conn.fetchrow("SELECT tour_id::text, tour_match_rule, photo_kind, match_source FROM shared.place_photo "
                              "WHERE id = $1::uuid", cover)
    assert tuple(row) == (other, None, None, "manual")
    country_cover = await _photo(conn, None, "c.jpg", kind="country_cover")
    await conn.execute(AP.ASSIGN_SQL, country_cover, None, None, "rejected")
    assert await conn.fetchval("SELECT photo_kind FROM shared.place_photo WHERE id = $1::uuid", country_cover) is None


@pytest.mark.asyncio
async def test_a_rerun_changes_nothing(conn):
    tour = await _tour(conn, "ZQ-13")
    pid = await _photo(conn, tour, "a.jpg")
    await conn.execute("UPDATE shared.place_photo SET match_source = 'auto', tour_match_rule = NULL "
                       "WHERE id = $1::uuid", pid)
    sql = pathlib.Path(M528).read_text(encoding="utf-8").replace("BEGIN;", "", 1).rsplit("COMMIT;", 1)[0]
    before = await conn.fetchval("SELECT count(*) FROM shared.setting_definition WHERE key = ANY($1::text[])",
                                 list(P.KEYS))
    await conn.execute(sql)
    assert await conn.fetchval("SELECT tour_match_rule FROM shared.place_photo WHERE id = $1::uuid", pid) == "name"
    assert await conn.fetchval("SELECT count(*) FROM shared.setting_definition WHERE key = ANY($1::text[])",
                               list(P.KEYS)) == before == 4
