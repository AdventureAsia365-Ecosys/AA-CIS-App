"""AA-1493 — Replace keeps what belongs to the tour, on real Postgres (each test in one transaction, rolled back):

* after Replace and publish the new version has the tour's SKU, supplier, chosen cover and hand-set photos, and the
  photo match of its country is queued once; another company's sheet leaves the tour without a supplier; going back
  (set_active) brings the photos back;
* an agency copy written from the replaced version is found by the source fan-out, the paid follow (one rewrite, of the
  tour now on sale, under the same cap) and the tour sync checks; a mark alone queues nothing;
* a new and a replaced tour store highlights, links and activities in one shape.
Invented tours, companies, agencies and places only; no model is called.
"""
import json
import os
import sys
import uuid
from datetime import timedelta
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.insert(0, os.path.dirname(__file__))
from conftest import BATCH_ID  # noqa: E402
from services.quality import source_fanout as sf  # noqa: E402
from services.tour_lifecycle import set_active, supersede  # noqa: E402
from services.tour_lifecycle import effects  # noqa: E402
from services.tour_sync import registry  # noqa: E402
from shared.repository.raw_tour_repository import RawTourRepository  # noqa: E402
from test_aa1428_tour_change_follow_db import MASTER, OnePool, _version  # noqa: E402
from test_aa1428_tour_change_follow_db import conn  # noqa: E402,F401  (the fixture)
from test_aa1442_t2_follow_db import _agency, _copy, _follow, _shape, _store_follow  # noqa: E402

NAME, COMPANY = "Zz1493 Lumen Lake Walk", "Zz1493 Orrin Trails Co., Ltd"
SHEET = {"src_name": NAME, "country": "Vietnam", "duration": "2 days", "src_itineraries": "Day 1: Velmora",
         "src_highlights": "Canal walk", "links": "https://example.test/lumen", "activities": '["Walking", "Boat"]'}


async def _live(conn, supplier=None, **over) -> str:  # noqa: F811
    tour = await RawTourRepository(conn, MASTER).insert(
        {**SHEET, "provider": COMPANY, "sku": "ZQ93-1", "batch_id": BATCH_ID, "source_group_id": str(uuid.uuid4()),
         **over})
    await conn.execute("UPDATE silver_aa_internal.raw_tours SET supplier_id = $2::uuid WHERE tour_id = $1::uuid", tour,
                       supplier)
    await _publish(conn, tour)
    return tour


async def _publish(conn, tour: str) -> str:  # noqa: F811
    """The Master insert of process_export (services/export/handler.py) for a new generated version."""
    num = await conn.fetchval("SELECT count(*) + 1 FROM silver_aa_internal.generated_content WHERE tour_id = $1::uuid",
                              tour)
    version = await _version(conn, tour, num)
    await conn.execute(
        "INSERT INTO gold_aa_internal.published_tours (tour_id, generated_content_id, tenant_id, aa_name, aa_summary, "
        "aa_highlights, aa_itineraries, seo_title, seo_meta, master_status) SELECT tour_id, id, tenant_id, aa_name, "
        "aa_summary, aa_highlights, aa_itineraries, seo_title, seo_meta, 'active' "
        "FROM silver_aa_internal.generated_content WHERE id = $1::uuid", version)
    return version


async def _replace(conn, old: str, **over):  # noqa: F811
    group = await conn.fetchval("SELECT source_group_id::text FROM silver_aa_internal.raw_tours "
                                "WHERE tour_id = $1::uuid", old)
    return await supersede(conn, decision="replace", tenant_id=MASTER, batch_id=BATCH_ID,
                           payload={**SHEET, "provider": COMPANY, "src_itineraries": "Day 1: Corran Ridge", **over},
                           matched_tour_id=old, matched_group_id=group, actor="admin:test")


async def _photo(conn, tour: str, name: str, kind=None, source="auto") -> str:  # noqa: F811
    return str(await conn.fetchval(
        "INSERT INTO shared.place_photo (drive_file_id, drive_root_id, folder_path, country, file_name, tour_id, "
        "match_source, status, photo_kind, sort_order) VALUES ($1, 'zz1493', 'zz1493', 'Vietnam', $2, $3::uuid, $4, "
        "'matched', $5, CASE WHEN $5::text = 'body' THEN 2 END) RETURNING id", f"zz1493-{uuid.uuid4().hex}", name,
        tour, source, kind))


async def _photos(conn, tour: str) -> dict:  # noqa: F811
    return {r["file_name"]: (r["photo_kind"], r["match_source"], r["sort_order"]) for r in await conn.fetch(
        "SELECT file_name, photo_kind, match_source, sort_order FROM shared.place_photo WHERE tour_id = $1::uuid",
        tour)}


@pytest.mark.asyncio
async def test_replace_and_publish_keep_the_sku_the_supplier_the_cover_and_the_hand_set_photos(conn):  # noqa: F811
    supplier = str(uuid.uuid4())
    old = await _live(conn, supplier)
    await _photo(conn, old, "cover.jpg", "tour_cover")
    await _photo(conn, old, "body.jpg", "body")
    await _photo(conn, old, "hand.jpg", source="manual")
    before = await _photos(conn, old)

    out = await _replace(conn, old, provider="zz1493 orrin trails")       # the same company, written another way
    new = out.tour_id
    await _publish(conn, new)
    row = await conn.fetchrow("SELECT sku, supplier_id::text AS supplier_id, source_status::text AS status "
                              "FROM silver_aa_internal.raw_tours WHERE tour_id = $1::uuid", new)
    assert (row["sku"], row["supplier_id"], row["status"]) == ("ZQ93-1", supplier, "active")
    assert await _photos(conn, new) == before == {
        "cover.jpg": ("tour_cover", "auto", None), "body.jpg": ("body", "auto", 2), "hand.jpg": (None, "manual", None)}
    assert await _photos(conn, old) == {}
    assert out.extra["carried"] == {"supplier": "carried", "photos": 3, "cover": True}
    assert out.extra["photo_countries"] == ["VN"]

    back = await set_active(conn, old)                                    # the way back takes them along
    assert await _photos(conn, old) == before and await _photos(conn, new) == {}
    assert back.extra["carried"]["supplier"] == "own"


@pytest.mark.asyncio
async def test_another_company_leaves_the_tour_without_a_supplier(conn):  # noqa: F811
    old = await _live(conn, str(uuid.uuid4()))
    out = await _replace(conn, old, provider="Zz1493 Velmora Boats")
    assert out.extra["carried"]["supplier"] == "not_linked"
    assert await conn.fetchval("SELECT supplier_id FROM silver_aa_internal.raw_tours WHERE tour_id = $1::uuid",
                               out.tour_id) is None


@pytest.mark.asyncio
async def test_photos_left_on_older_versions_come_along_with_one_cover(conn):  # noqa: F811
    first = await _live(conn)
    second = (await _replace(conn, first)).tour_id
    await _photo(conn, first, "first.jpg", "tour_cover")        # as a Replace before AA-1493 left it
    await _photo(conn, second, "second.jpg", "tour_cover")
    third = (await _replace(conn, second)).tour_id
    assert await _photos(conn, third) == {"first.jpg": (None, "auto", None), "second.jpg": ("tour_cover", "auto", None)}


@pytest.mark.asyncio
async def test_a_replace_queues_one_photo_match_for_the_country(conn, monkeypatch):  # noqa: F811
    calls = []

    async def rematch(_db, iso2s, **kw):
        calls.append((list(iso2s), kw))
    monkeypatch.setattr("services.content_workspace.sku.enqueue_rematch", rematch)
    out = await _replace(conn, await _live(conn))
    await effects.match_photos(OnePool(conn), out)
    await effects.match_photos(OnePool(conn), SimpleNamespace(extra={}))          # not a new live version
    assert calls == [(["VN"], {"reason": "tour version replaced"})]


@pytest.mark.asyncio
async def test_new_and_replaced_tours_store_their_lists_in_one_shape(conn):  # noqa: F811
    old = await _live(conn)
    new = (await _replace(conn, old)).tour_id
    rows = [dict(await conn.fetchrow("SELECT src_highlights, links, activities FROM silver_aa_internal.raw_tours "
                                     "WHERE tour_id = $1::uuid", t)) for t in (old, new)]
    assert rows[0] == rows[1]
    assert {k: json.loads(v) for k, v in rows[0].items()} == {
        "src_highlights": ["Canal walk"], "links": ["https://example.test/lumen"], "activities": ["Walking", "Boat"]}


async def _check(conn, check_id: str) -> tuple:  # noqa: F811
    row = await conn.fetchrow(next(c for c in registry.CHECKS if c.id == check_id).sql)
    return row["n"], list(row["examples"] or [])


async def _master_change(conn, tour: str) -> sf.Change:  # noqa: F811
    return sf.Change(source_kind=sf.MASTER, reason="master_published", tour_id=tour,
                     changed_at=await conn.fetchval("SELECT now() + interval '1 second' AS ok"))


@pytest.mark.asyncio
async def test_an_agency_copy_of_the_old_version_is_marked_after_the_new_one_is_published(conn):  # noqa: F811
    await _shape(conn)
    old, agency = await _live(conn), await _agency(conn)
    copy = await _copy(conn, old, agency)
    new = (await _replace(conn, old)).tour_id
    await _publish(conn, new)
    assert await _check(conn, "agency_copy_not_marked") == (1, [new])            # nobody was told yet

    jobs = await conn.fetchval("SELECT count(*) FROM shared.job WHERE kind = 't2_rewrite'")
    change = await _master_change(conn, new)
    done = await sf.fan_out(conn, change)
    assert [m["object_id"] for m in done["marked"]] == [copy]
    mark = await conn.fetchrow("SELECT tour_id::text AS tour_id, reason FROM shared.source_change_mark "
                               "WHERE object_id = $1::uuid AND cleared_at IS NULL", copy)
    assert (mark["tour_id"], mark["reason"]) == (new, "master_published")
    assert await _check(conn, "agency_copy_not_marked") == (0, [])
    assert await _check(conn, "agency_copy_older_than_tour") == (1, [copy])
    assert await conn.fetchval("SELECT count(*) FROM shared.job WHERE kind = 't2_rewrite'") == jobs   # a mark is $0

    # a change of the replaced version itself concerns its own copies only; a newer copy speaks for the agency
    newer = await _copy(conn, new, agency)
    await conn.execute("UPDATE gold_aa_internal.tenant_tour_versions SET created_at = created_at + interval '1 day' "
                       "WHERE id = $1::uuid", newer)
    assert [d.object_id for d in await sf.dependents(conn, change)] == [newer]
    old_edit = sf.Change(source_kind=sf.RAW_TOUR, reason="raw_tour_edited", tour_id=old,
                         changed_at=change.changed_at + timedelta(seconds=1))
    assert [d.object_id for d in await sf.dependents(conn, old_edit) if d.object_kind == sf.T2] == [copy]


@pytest.mark.asyncio
async def test_the_follow_rewrites_the_copy_of_the_old_version_as_the_tour_on_sale(conn):  # noqa: F811
    await _shape(conn)
    old = await _live(conn)
    a, b, c = await _agency(conn), await _agency(conn), await _agency(conn)
    written = await _copy(conn, old, a)
    edited = await _copy(conn, old, b, edit_source="tenant_edit")
    writing = await _copy(conn, old, c, status="pending")                   # still reads the old tour
    new = (await _replace(conn, old)).tour_id
    await _publish(conn, new)

    out = await _follow(conn, new)
    assert out["counts"]["queued"] == 2 and out["counts"]["locked"] == 1 and out["counts"]["in_flight"] == 0
    assert sorted(out["decided"]) == sorted([written, edited, writing])
    queued = next(q for q in out["queued"] if q["version_id"] == written)
    row = await conn.fetchrow("SELECT pt.tour_id::text AS tour_id, v.version_number, "
                              "v.parent_version_id::text AS parent FROM gold_aa_internal.tenant_tour_versions v "
                              "JOIN gold_aa_internal.published_tours pt ON pt.id = v.published_tour_id "
                              "WHERE v.id = $1::uuid", queued["new_version_id"])
    assert (row["tour_id"], row["version_number"], row["parent"]) == (new, 1, written)
    payload = json.loads(await conn.fetchval("SELECT payload FROM shared.job WHERE id = $1::uuid", queued["job_id"]))
    assert payload["published_tour_id"] == str(await conn.fetchval(
        "SELECT id FROM gold_aa_internal.published_tours WHERE tour_id = $1::uuid", new))
    again = await _follow(conn, new)                                         # the new rewrites run: nothing twice
    assert again["counts"]["in_flight"] == 2 and again["counts"]["queued"] == 0


async def _failed_after(conn, tour: str, agency: str, status: str) -> str:  # noqa: F811
    """A later version of the agency's copy that never reached its page."""
    later = await _copy(conn, tour, agency, status=status)
    await conn.execute("UPDATE gold_aa_internal.tenant_tour_versions SET version_number = 2, created_at = created_at + "
                       "interval '1 day' WHERE id = $1::uuid", later)
    return later


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["failed", "rejected"])
async def test_a_failed_or_rejected_version_does_not_hide_the_copy_the_page_shows(conn, status):  # noqa: F811
    await _shape(conn)
    old, agency = await _live(conn), await _agency(conn)
    shown = await _copy(conn, old, agency, status="approved")
    await _failed_after(conn, old, agency, status)
    new = (await _replace(conn, old)).tour_id
    await _publish(conn, new)
    assert await _check(conn, "agency_copy_not_marked") == (1, [new])            # nobody was told yet
    assert await _check(conn, "agency_copy_older_than_tour") == (1, [shown])

    change = await _master_change(conn, new)
    assert [m["object_id"] for m in (await sf.fan_out(conn, change))["marked"]] == [shown]
    assert await _check(conn, "agency_copy_not_marked") == (0, [])
    out = await _follow(conn, new)
    assert out["decided"] == [shown] and out["counts"]["queued"] == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["failed", "rejected"])
async def test_a_follow_that_failed_or_was_rejected_is_not_paid_again_by_a_recheck(conn, status):  # noqa: F811
    await _shape(conn)
    old, agency = await _live(conn), await _agency(conn)
    shown = await _copy(conn, old, agency, status="approved")
    new = (await _replace(conn, old)).tour_id
    await _publish(conn, new)
    change = await _master_change(conn, new)
    await sf.fan_out(conn, change)
    jobs = "SELECT count(*) FROM shared.job WHERE kind = 't2_rewrite'"
    before = await conn.fetchval(jobs)

    await _store_follow(conn, new, {"decided": []})  # a follow that did not see the copy
    assert await _check(conn, "agency_copy_not_followed") == (1, [new])
    out = await _follow(conn, new)
    await conn.execute("DELETE FROM shared.job WHERE kind = 'source_fanout' AND payload ->> 'tour_id' = $1", new)
    await _store_follow(conn, new, out)
    (queued,) = out["queued"]
    await conn.execute("UPDATE gold_aa_internal.tenant_tour_versions SET status = $2 WHERE id = $1::uuid",
                       queued["new_version_id"], status)

    assert await _check(conn, "agency_copy_older_than_tour") == (1, [shown])  # the page still shows it: listed
    assert await _check(conn, "agency_copy_not_marked") == (0, [])
    assert await _check(conn, "agency_copy_not_followed") == (0, [])          # so the paid repair does not list it
    again = await sf.fan_out(conn, change)                                   # the $0 re-check
    assert [m["object_id"] for m in again["bumped"]] == [shown] and again["marked"] == []
    assert await conn.fetchval(jobs) == before + 1
