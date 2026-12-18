"""AA-1427 step 2 (S315) — the SQL of the tour SKU field on real Postgres (lesson S231: new SQL needs an integration
test). Everything is seeded inside one transaction that is rolled back. Invented tour names and SKUs only.

  * set_one stores the normalised SKU and one audit row; a SKU another active tour has is refused with the tour named;
    a change of an existing SKU without a reason is refused; a trashed tour is refused; the same SKU is unchanged;
  * check answers "taken" with the holder, and "ok" for the tour's own SKU;
  * report counts the missing SKUs and the shared ones of the seeded tours;
  * bulk: DRY RUN writes nothing, the apply writes the free rows with an audit row each;
  * a save queues one photo_match run for a country that has a Drive source (trigger sku_edit, coalesced).
"""
import json
import os
import sys
import uuid

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
from conftest import BATCH_ID, DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402
from services.content_workspace import sku as S  # noqa: E402

MASTER = "00000000-0000-0000-0000-000000000001"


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


def _pool(c):
    class _Acquire:
        async def __aenter__(self):
            return c

        async def __aexit__(self, *exc):
            return False

    class _Pool:
        def acquire(self):
            return _Acquire()
    return _Pool()


async def _tour(c, name, sku=None, deleted=False, country="Vietnam"):
    tid = str(uuid.uuid4())
    await c.execute("""INSERT INTO silver_aa_internal.raw_tours (tour_id, tenant_id, batch_id, src_name, country, sku,
                                                                 deleted_at)
                       VALUES ($1::uuid, $2::uuid, $3::uuid, $4, $5, $6, CASE WHEN $7 THEN now() END)""",
                    tid, MASTER, BATCH_ID, name, country, sku, deleted)
    return tid


async def _audits(c, tid):
    return [json.loads(r["details"]) if isinstance(r["details"], str) else r["details"] for r in await c.fetch(
        "SELECT details FROM acp_shared.audit_log WHERE action = $1 AND resource_id = $2 "
        "ORDER BY created_at, chain_seq",
        S.AUDIT_ACTION, tid)]


async def _sku(c, tid):
    return await c.fetchval("SELECT sku FROM silver_aa_internal.raw_tours WHERE tour_id = $1::uuid", tid)


@pytest.mark.asyncio
async def test_set_one_stores_the_sku_refuses_a_taken_one_and_needs_a_reason_to_change(conn):
    pool = _pool(conn)
    a = await _tour(conn, "Zz1427f Lumen Lake Walk")
    b = await _tour(conn, "Zz1427f Orrin Pass Ride", sku="ZQF-HELD")
    out = await S.set_one(pool, a, " zqf-01 ", reason=None, actor="admin:test")
    assert out["changed"] and out["sku"] == "ZQF-01" and await _sku(conn, a) == "ZQF-01"
    assert (await _audits(conn, a))[-1] == {"sku": "ZQF-01", "previous_sku": None, "reason": None,
                                             "source": "tour_editor", "country": "Vietnam",
                                             "tour_name": "Zz1427f Lumen Lake Walk"}
    assert (await S.set_one(pool, a, "ZQF-01", reason=None, actor="admin:test"))["changed"] is False

    with pytest.raises(S.SkuError) as e:
        await S.set_one(pool, a, "zqf-held", reason="Typo in the sheet", actor="admin:test")
    assert e.value.status == 409 and e.value.code == S.SKU_TAKEN
    assert e.value.extra["holders"][0]["tour_id"] == b and "Zz1427f Orrin Pass Ride" in e.value.message

    with pytest.raises(S.SkuError) as e:
        await S.set_one(pool, a, "ZQF-02", reason=" ", actor="admin:test")
    assert e.value.code == "reason_required" and await _sku(conn, a) == "ZQF-01"

    out = await S.set_one(pool, a, "ZQF-02", reason="Folder sheet says 02", actor="admin:test")
    assert out["previous_sku"] == "ZQF-01"
    # one transaction: every audit row has the same created_at, so the rows are compared as a set
    assert {(d["sku"], d["previous_sku"], d["reason"]) for d in await _audits(conn, a)} == {
        ("ZQF-01", None, None), ("ZQF-02", "ZQF-01", "Folder sheet says 02")}


@pytest.mark.asyncio
async def test_a_trashed_tour_is_refused_and_does_not_hold_its_sku(conn):
    pool = _pool(conn)
    gone = await _tour(conn, "Zz1427f Hidden Gone Walk", sku="ZQF-GONE", deleted=True)
    live = await _tour(conn, "Zz1427f Quiet Bay")
    with pytest.raises(S.SkuError) as e:
        await S.set_one(pool, gone, "ZQF-NEW", reason="x" * 5, actor="admin:test")
    assert e.value.code == "tour_not_active"
    assert (await S.set_one(pool, live, "ZQF-GONE", reason=None, actor="admin:test"))["changed"] is True


@pytest.mark.asyncio
async def test_check_names_the_holder_and_accepts_the_tours_own_sku(conn):
    pool = _pool(conn)
    a = await _tour(conn, "Zz1427f Harbour City Day", sku="ZQF-ICN")
    b = await _tour(conn, "Zz1427f Island Loop")
    taken = await S.check(pool, "zqf-icn", b)
    assert taken["ok"] is False and taken["problem"] == S.SKU_TAKEN and taken["holders"][0]["tour_id"] == a
    assert (await S.check(pool, "ZQF-ICN", a))["ok"] is True
    assert (await S.check(pool, "ZQ", b))["problem"] == "too_short"


@pytest.mark.asyncio
async def test_report_and_bulk_on_real_rows(conn):
    pool = _pool(conn)
    k1 = await _tour(conn, "Zz1427f Harbour City Day", sku="ZQF-ICN", country="South Korea")
    k2 = await _tour(conn, "Zz1427f Island Loop", sku="zqf-icn", country="South Korea")
    m = await _tour(conn, "Zz1427f Lumen Lake Walk")
    conflicts = await S.report(pool, view="conflicts", q="zz1427f", limit=200)
    assert {i["tour_id"] for i in conflicts["items"]} == {k1, k2}
    assert {i["shared_by"] for i in conflicts["items"]} == {2}
    missing = await S.report(pool, view="missing", q="zz1427f", limit=200)
    assert [i["tour_id"] for i in missing["items"]] == [m]

    items = [{"tour_id": k2, "sku": "ZQF-ICN-02"}, {"tour_id": m, "sku": "ZQF-ICN"}]
    dry = await S.bulk(pool, items, reason="First fill", dry_run=True, actor="admin:test")
    assert [r["outcome"] for r in dry["rows"]] == [S.SET, S.SKU_TAKEN] and await _sku(conn, k2) == "zqf-icn"
    done = await S.bulk(pool, items, reason="First fill", dry_run=False, actor="admin:test")
    assert done["written"] == 1 and await _sku(conn, k2) == "ZQF-ICN-02" and await _sku(conn, m) is None
    assert (await _audits(conn, k2))[-1]["source"] == "sku_list"
    assert (await S.report(pool, view="conflicts", q="zz1427f"))["total"] == 0


@pytest.mark.asyncio
async def test_a_save_queues_one_photo_match_run_for_a_country_with_a_source(conn):
    pool = _pool(conn)
    await conn.execute("""INSERT INTO shared.drive_source (id, country_iso2, drive_id, label, kind, active, counts,
                                                           created_by, created_at, updated_at)
                          VALUES ($1::uuid, 'VN', 'zq1427driveFolderA', 'Zz1427f photos', 'auto', true, '{}'::jsonb,
                                  'test', now(), now())""", str(uuid.uuid4()))
    a = await _tour(conn, "Zz1427f Lumen Lake Walk")
    b = await _tour(conn, "Zz1427f Orrin Pass Ride")
    first = await S.set_one(pool, a, "ZQF-31", reason=None, actor="admin:test")
    second = await S.set_one(pool, b, "ZQF-32", reason=None, actor="admin:test")
    assert first["photo_match"] and first["photo_match"] == second["photo_match"]   # one run absorbs the burst
    job = await conn.fetchrow("SELECT kind, status, payload::text AS payload FROM shared.job WHERE id = $1::uuid",
                              first["photo_match"])
    payload = json.loads(job["payload"])
    assert job["kind"] == "photo_match" and job["status"] == "queued"
    country = await conn.fetchval("SELECT name FROM shared.countries WHERE iso2 = 'VN'")
    assert (payload["trigger"], payload["country"], payload["dry_run"], payload["parts"]) == (
        "sku_edit", country, False, ["folders"])


# ── the other write paths of the Upload: the staged accept (supersede) and set_active (review of S315) ──────────────
async def _live(c, name, sku=None):
    """A live sheet version 1 of its own key (the shape a Replace / Update of the Upload's Duplicate Review matches)."""
    tid = str(uuid.uuid4())
    await c.execute("""INSERT INTO silver_aa_internal.raw_tours (tour_id, tenant_id, batch_id, src_name, country, sku,
                                                                 entry_origin, source_group_id, source_version,
                                                                 source_status)
                       VALUES ($1::uuid, $2::uuid, $3::uuid, $4, 'Vietnam', $5, 'sheet', $1::uuid, 1, 'active')""",
                    tid, MASTER, BATCH_ID, name, sku)
    return tid


async def _accept(c, decision, matched, sheet_sku, name="Zz1427f Lumen Lake Walk"):
    from services.tour_lifecycle import supersede
    payload = {"src_name": name, "country": "Vietnam", "sku": sheet_sku, "source_tab": "Tour Data",
               "source_row_from": 9}
    return await supersede(c, decision=decision, tenant_id=MASTER, batch_id=BATCH_ID, payload=payload,
                           matched_tour_id=matched, matched_group_id=matched, actor="admin:test")


@pytest.mark.asyncio
@pytest.mark.parametrize("decision", ["replace", "update"])
async def test_a_reupload_without_a_sku_keeps_the_tour_sku(conn, decision):
    live = await _live(conn, "Zz1427f Lumen Lake Walk", sku="ZQF-41")
    out = await _accept(conn, decision, live, None)
    assert await _sku(conn, out.tour_id) == "ZQF-41" and "sku_refused" not in out.extra
    assert await _audits(conn, out.tour_id) == []                                 # the tour's SKU did not change


@pytest.mark.asyncio
async def test_a_reupload_with_a_sku_another_tour_has_keeps_the_tour_sku_and_names_the_row(conn):
    live = await _live(conn, "Zz1427f Lumen Lake Walk", sku="ZQF-42")
    await _live(conn, "Zz1427f Orrin Pass Ride", sku="ZQF-HELD2")
    out = await _accept(conn, "replace", live, " zqf-held2 ")
    assert await _sku(conn, out.tour_id) == "ZQF-42"
    refused = out.extra["sku_refused"]
    assert (refused["sku"], refused["kept"], refused["reason"]) == ("ZQF-HELD2", "ZQF-42", "sku_shared")
    assert refused["message"].startswith("Row 9 of Tour Data (\u201cZz1427f Lumen Lake Walk\u201d): SKU ZQF-HELD2 "
                                         "is already on \u201cZz1427f Orrin Pass Ride\u201d")
    assert await _audits(conn, out.tour_id) == []


@pytest.mark.asyncio
async def test_a_reupload_with_a_free_new_sku_takes_it_with_an_audit_row(conn):
    live = await _live(conn, "Zz1427f Lumen Lake Walk", sku="ZQF-43")
    out = await _accept(conn, "update", live, "zqf-43b")
    assert await _sku(conn, out.tour_id) == "ZQF-43B" and "sku_refused" not in out.extra
    audit = (await _audits(conn, out.tour_id))[-1]
    assert (audit["sku"], audit["previous_sku"], audit["source"]) == ("ZQF-43B", "ZQF-43", "upload")


@pytest.mark.asyncio
async def test_create_new_never_takes_a_sku_another_tour_has(conn):
    live = await _live(conn, "Zz1427f Lumen Lake Walk", sku="ZQF-44")
    out = await _accept(conn, "create_new", live, "ZQF-44")
    assert out.tour_id != live and await _sku(conn, out.tour_id) is None
    assert out.extra["sku_refused"]["kept"] is None and await _sku(conn, live) == "ZQF-44"


@pytest.mark.asyncio
async def test_set_active_brings_the_tour_sku_to_the_older_version(conn):
    from services.tour_lifecycle import set_active
    live = await _live(conn, "Zz1427f Lumen Lake Walk", sku="ZQF-45")
    old = await _live(conn, "Zz1427f Lumen Lake Walk")
    await conn.execute("UPDATE silver_aa_internal.raw_tours SET source_group_id = $1::uuid, source_version = CASE "
                       "WHEN tour_id = $1::uuid THEN 2 ELSE 1 END, source_status = CASE WHEN tour_id = $1::uuid THEN "
                       "'active' ELSE 'superseded' END::silver_aa_internal.source_status_enum "
                       "WHERE tour_id IN ($1::uuid, $2::uuid)", live, old)
    out = await set_active(conn, old)
    assert await _sku(conn, old) == "ZQF-45" and "sku_refused" not in out.extra
    assert await _audits(conn, old) == []


@pytest.mark.asyncio
async def test_set_active_drops_an_old_version_sku_another_tour_now_has(conn):
    from services.tour_lifecycle import set_active
    live = await _live(conn, "Zz1427f Lumen Lake Walk")
    old = await _live(conn, "Zz1427f Lumen Lake Walk", sku="ZQF-46")
    await _live(conn, "Zz1427f Orrin Pass Ride", sku="ZQF-46")
    await conn.execute("UPDATE silver_aa_internal.raw_tours SET source_group_id = $1::uuid, source_version = CASE "
                       "WHEN tour_id = $1::uuid THEN 2 ELSE 1 END, source_status = CASE WHEN tour_id = $1::uuid THEN "
                       "'active' ELSE 'superseded' END::silver_aa_internal.source_status_enum "
                       "WHERE tour_id IN ($1::uuid, $2::uuid)", live, old)
    out = await set_active(conn, old)
    assert await _sku(conn, old) is None and out.extra["sku_refused"]["sku"] == "ZQF-46"
