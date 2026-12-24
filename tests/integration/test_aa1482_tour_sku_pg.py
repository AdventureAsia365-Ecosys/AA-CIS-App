"""AA-1482 (S322) — the SQL of the new tour SKU format on real Postgres, in one rolled-back transaction per test:

  * the old SKU is kept as an alias only when a tour moves to the new format; no other tour can take it, the photo match
    reads it, and a sheet that still has it keeps the tour's new SKU;
  * the dry run reads the live tours and their day-1 places, stores a proposal or a reason, never changes a SKU, and a
    tour whose SKU changed since leaves the list; the route's job is queued once.
Invented names only."""
import os
import sys

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.insert(0, os.path.dirname(__file__))
import services.jobs  # noqa: E402,F401  (registers the job kinds)
from services.content_workspace import sku as S, sku_alias as A, sku_proposal as SP  # noqa: E402
from test_aa1428_tour_change_follow_db import OnePool  # noqa: E402
from test_aa1428_tour_change_follow_db import conn  # noqa: E402,F401  (the fixture)
from test_aa1428_tour_sync_checks_db import world  # noqa: E402,F401  (the fixture)

RAW = "silver_aa_internal.raw_tours"


async def _sku(conn, tid):
    return await conn.fetchval(f"SELECT sku FROM {RAW} WHERE tour_id = $1::uuid", tid)


@pytest.mark.asyncio
async def test_the_old_sku_stays_with_its_tour_after_the_move(conn, world):  # noqa: F811
    (one, _), (two, _) = world["tours"]
    pool = OnePool(conn)
    await S.set_one(pool, one, "VN-ZZZ-997", reason=None, actor="admin:zz")
    await S.set_one(pool, one, "VN-ZZZ-998", reason="typing mistake", actor="admin:zz")
    assert await A.alias_rows(conn) == []                       # an older SKU corrected keeps nothing
    await S.set_one(pool, one, "vn-zzz-26998", reason="new format", actor="admin:zz")
    assert await A.alias_rows(conn) == [(one, "VN-ZZZ-998")]
    taken = await S.check(pool, "VN-ZZZ-998", two)
    assert taken["problem"] == S.SKU_TAKEN and taken["holders"][0]["tour_id"] == one
    with pytest.raises(S.SkuError) as e:
        await S.set_one(pool, two, "VN-ZZZ-998", reason=None, actor="admin:zz")
    assert e.value.code == S.SKU_TAKEN
    # a sheet that still has the old SKU: the tour keeps the new one, nothing refused; another tour is refused
    assert await S.version_sku(conn, {"sku": "VN-ZZZ-998"}, live_key="VN-ZZZ-26998", group_key=one) == (
        "VN-ZZZ-26998", None)
    key, refused = await S.version_sku(conn, {"sku": "VN-ZZZ-998"}, live_key=None, group_key=two)
    assert key is None and refused["reason"] == "sku_shared"


@pytest.mark.asyncio
async def test_the_list_save_keeps_the_old_sku_too(conn, world):  # noqa: F811
    one = world["tours"][0][0]
    await conn.execute(f"UPDATE {RAW} SET sku = 'VN-ZZZ-996' WHERE tour_id = $1::uuid", one)
    out = await S.bulk(OnePool(conn), [{"tour_id": one, "sku": "VN-ZZZ-26996"}], reason="new format", dry_run=False,
                       actor="admin:zz")
    assert out["written"] == 1 and await A.alias_rows(conn) == [(one, "VN-ZZZ-996")]


@pytest.mark.asyncio
async def test_the_dry_run_proposes_or_says_why_and_changes_no_sku(conn, world, monkeypatch):  # noqa: F811
    (one, _), (two, _) = world["tours"]
    pool = OnePool(conn)
    await conn.execute(f"UPDATE {RAW} SET sku = 'VN-VLM-028' WHERE tour_id = $1::uuid", one)
    before = await SP.run(pool)
    assert before["tours"] == 2 and before["proposed"] == 0      # invented places are in no airport list

    first = await conn.fetchval("SELECT place_name FROM catalog.v_tour_place WHERE tour_id = $1::uuid "
                                "AND day_number = 1 ORDER BY position LIMIT 1", one)
    others = [r["place_name"] for r in await conn.fetch(
        "SELECT DISTINCT place_name FROM catalog.v_tour_place WHERE day_number = 1")]

    async def confirmed():
        return [{"country": "VN", "place": p, "code": "VLM"} for p in others]
    monkeypatch.setattr(SP, "place_codes", confirmed)
    got = await SP.run(pool)
    assert got == {"tours": 2, "undecided": 1, "proposed": 1, "current": 0, "reasons": {SP.NO_ORDER: 1}}
    assert await _sku(conn, one) == "VN-VLM-028" and await _sku(conn, two) is None

    listed = await SP.listing(pool)
    assert [(i["tour_id"], i["state"], i["reason"], i["proposed_sku"]) for i in listed["items"]] == [
        (two, "undecided", SP.NO_ORDER, None), (one, "proposed", None, "VN-VLM-26028")]
    assert listed["items"][1]["detail"]["places"][0] == first and listed["computed_at"]
    assert (await SP.listing(pool, state="undecided", reason=SP.NO_ORDER, country="vn", q="velmora"))["total"] == 1
    # a person settles the waiting tour: it leaves the list without a new run
    await S.set_one(pool, two, "VN-VLM-26029", reason=None, actor="admin:zz")
    after = await SP.listing(pool)
    assert after["undecided"] == 0 and after["total"] == 1


@pytest.mark.asyncio
async def test_the_dry_run_is_queued_once(conn, world):  # noqa: F811
    pool = OnePool(conn)
    job, created = await SP.queue(pool, "admin:zz")
    assert created and await SP.queue(pool, "admin:zz") == (job, False)
