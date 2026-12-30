"""AA-1492 — the internal data check on real Postgres: a publish whose page or public source cell holds the supplier's
name, a contact or a net price is counted or held (setting), a person's approval covers exactly what it named, a write
on a live tour is refused, and an import marks its net prices. Invented names only; everything is rolled back."""
import json
import os
import sys
import uuid
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import asyncpg
import pytest
import pytest_asyncio
from fastapi import HTTPException

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

sys.path.insert(0, os.path.dirname(__file__))

from _tour_sync_live_shape import live_shape  # noqa: E402
from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402

from services.quality import internal_data_gate as gate, internal_data_policy as policy  # noqa: E402
from shared import settings  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
MASTER = "00000000-0000-0000-0000-000000000001"
BATCH_ID = "00000000-0000-0000-0000-000000000002"
PROVIDER = "Zorvane DMC"
LEAK = "Guide of Zorvane DMC, hotline 0912 345 678"


class _OneConnPool:
    def __init__(self, conn):
        self.conn = conn

    @asynccontextmanager
    async def acquire(self, timeout=None):
        yield self.conn


class _NoClose:
    def __init__(self, conn):
        self._conn = conn

    def __getattr__(self, name):
        return getattr(self._conn, name)

    async def close(self):
        return None


@pytest_asyncio.fixture
async def conn():
    c = await asyncpg.connect(DSN)
    tr = c.transaction()
    await tr.start()
    try:
        await c.execute("ALTER TABLE silver_aa_internal.raw_tours ADD COLUMN IF NOT EXISTS source_key text "
                        "GENERATED ALWAYS AS ((COALESCE(source_group_id, tour_id))::text) STORED")
        yield c
    finally:
        await tr.rollback()
        await c.close()


@pytest.fixture
def mode(monkeypatch):
    def use(value):
        monkeypatch.setattr(policy, "publish_check_mode", AsyncMock(return_value=value))
    return use


async def _tour(conn, *, inclusions="Guide and lunch", itineraries="Day 1: a walk", price=None, gc_status="approved",
                live=False):
    tour_id, gc = uuid.uuid4(), uuid.uuid4()
    await conn.execute(
        "INSERT INTO silver_aa_internal.raw_tours (tour_id, tenant_id, batch_id, src_name, country, duration, "
        "provider, inclusions, price_raw) VALUES ($1, $2, $3, 'Quillmere Walk', 'Laos', '1 day', $4, $5, $6)",
        tour_id, MASTER, BATCH_ID, PROVIDER, inclusions, price)
    await conn.execute(
        "INSERT INTO silver_aa_internal.generated_content (id, tour_id, tenant_id, version_num, aa_name, aa_summary, "
        "aa_itineraries, status, metadata) VALUES ($1, $2, $3, 1, 'Quillmere Walk', 'A day in the hills', $4, "
        "$5::content_status_enum, $6::jsonb)", gc, tour_id, MASTER, itineraries, gc_status,
        '{"grounding": {"found": 0, "violations": []}}')       # checked: the approve gates of AA-900 let it through
    await conn.execute(
        "INSERT INTO silver_aa_internal.quality_scores (generated_content_id, tour_id, tenant_id, score_overall, "
        "failure_codes, brand_audit_status, brand_audit_codes) VALUES ($1, $2, $3, 9.5, '[]', 'pass', '[]')",
        gc, tour_id, MASTER)
    if live:
        await conn.execute(
            "INSERT INTO gold_aa_internal.published_tours (tour_id, generated_content_id, tenant_id, aa_name, "
            "aa_summary, aa_itineraries, master_status) VALUES ($1, $2, $3, 'Quillmere Walk', 'A day', $4, 'active')",
            tour_id, gc, MASTER, itineraries)
    return SimpleNamespace(tour=str(tour_id), gc=str(gc))


async def _pending(conn, t):
    return str(await conn.fetchval(
        "INSERT INTO silver_aa_internal.review_queue (tour_id, generated_content_id, tenant_id, failure_summary) "
        "VALUES ($1::uuid, $2::uuid, $3::uuid, 'LOW_SCORE') RETURNING id", t.tour, t.gc, MASTER))


async def _export(conn, t, **kw):
    from services.export import handler
    with patch("services.export.handler.asyncpg.connect", AsyncMock(return_value=_NoClose(conn))), \
         patch("services.jobs.a3_atomize_job.enqueue_a3_atomize", AsyncMock()):
        return await handler.process_export(t.gc, **kw)


async def _approve(conn, review_id):
    from api.routers import v1_pipeline
    req = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(pool=_OneConnPool(conn))))
    with patch("services.export.handler.asyncpg.connect", AsyncMock(return_value=_NoClose(conn))), \
         patch("services.jobs.a3_atomize_job.enqueue_a3_atomize", AsyncMock()):
        return await v1_pipeline.approve_review(review_id, req, None)


async def _live(conn, t):
    return await conn.fetchval("SELECT count(*) FROM gold_aa_internal.published_tours WHERE tour_id = $1::uuid "
                               "AND master_status = 'active'", t.tour) == 1


async def _status(conn, t):
    return await conn.fetchval("SELECT status::text FROM silver_aa_internal.generated_content WHERE id = $1::uuid",
                               t.gc)


async def _rows(conn, t):
    return await conn.fetch("SELECT id::text AS id, review_status::text AS s, failure_summary AS f, "
                            "escalate_detail::text AS d FROM silver_aa_internal.review_queue WHERE tour_id = $1::uuid "
                            "ORDER BY created_at, id", t.tour)


@pytest.mark.asyncio
async def test_hold_keeps_the_tour_back_and_names_the_cell(conn, mode):
    mode("hold")
    t = await _tour(conn, inclusions=LEAK)
    with pytest.raises(gate.InternalDataHeldError) as e:
        await _export(conn, t)
    assert await _status(conn, t) == "hitl" and not await _live(conn, t)
    (row,) = await _rows(conn, t)
    assert row["s"] == "pending" and "Includes (source): the supplier's name, a phone number" in row["f"]
    assert {(i["where"], i["field"], i["kind"]) for i in json.loads(row["d"])} == {
        ("source", "inclusions", "supplier_name"), ("source", "inclusions", "phone")}
    assert "Zorvane" not in row["f"] + row["d"] + str(e.value) and "0912" not in row["f"] + row["d"] + str(e.value)


@pytest.mark.asyncio
@pytest.mark.parametrize("value", ["count", "off"])
async def test_count_and_off_publish(conn, mode, value):
    mode(value)
    t = await _tour(conn, inclusions=LEAK)
    await _export(conn, t)
    assert await _live(conn, t) and await _rows(conn, t) == []


@pytest.mark.asyncio
async def test_a_process_without_a_settings_pool_obeys_the_stored_hold(conn, monkeypatch):
    """A script that publishes through its own connection: nothing installed the settings reader."""
    monkeypatch.setattr(settings, "READER",
                        settings.SettingsReader(settings.load_definitions(), key_prefix=settings.KEY_PREFIX))
    monkeypatch.setenv("ENVIRONMENT", "dev")
    t = await _tour(conn, inclusions=LEAK)
    await gate.export_guard(conn, t.gc, t.tour)                # nothing stored: the shipped count
    value = await conn.fetchval(
        "INSERT INTO shared.setting_value (key, value, version, proposed_by, reason) VALUES ($1, $2::jsonb, 1, "
        "'admin:zz-a', 'zz test: a reason of at least twenty characters') RETURNING id", policy.MODE_KEY, '"hold"')
    await conn.execute("UPDATE shared.setting_value SET status = 'approved', decided_by = proposed_by, "
                       "decided_at = now(), effective_from = now() WHERE id = $1", value)
    with pytest.raises(gate.InternalDataHeldError):
        await gate.export_guard(conn, t.gc, t.tour)
    assert await _status(conn, t) == "hitl"


@pytest.mark.asyncio
async def test_hold_publishes_a_clean_tour(conn, mode):
    mode("hold")
    t = await _tour(conn, price="NET USD 450 per person")      # the price cell is never public: no finding
    await _export(conn, t)
    assert await _live(conn, t)


@pytest.mark.asyncio
async def test_the_second_approve_accepts_what_was_named_and_nothing_more(conn, mode):
    mode("hold")
    t = await _tour(conn, itineraries="Day 1: a walk with Zorvane DMC", gc_status="hitl")
    review = await _pending(conn, t)
    with pytest.raises(HTTPException) as e:
        await _approve(conn, review)
    assert e.value.status_code == 409 and e.value.detail["code"] == gate.HELD_CODE
    assert e.value.detail["items"] == [{"where": "version", "cell": "aa_itineraries", "kind": "supplier_name"}]
    (row,) = await _rows(conn, t)
    assert row["id"] == review and row["s"] == "pending" and row["f"].endswith("LOW_SCORE")
    # something else appears before the second approve: held again, both named
    await conn.execute("UPDATE silver_aa_internal.raw_tours SET inclusions = 'mail desk@quillmere.example' "
                       "WHERE tour_id = $1::uuid", t.tour)
    with pytest.raises(HTTPException):
        await _approve(conn, review)
    assert not await _live(conn, t)
    (row,) = await _rows(conn, t)
    assert "an e-mail address" in row["f"] and row["f"].count(gate.SUMMARY_PREFIX) == 1
    # unchanged: the approval is the person's answer
    assert (await _approve(conn, review))["status"] == "approved"
    assert await _live(conn, t)


@pytest.mark.asyncio
async def test_a_new_leak_in_a_public_cell_of_a_live_tour_is_refused(conn, mode):
    from api.routers.admin_pipeline.tour_detail import record_raw_revision

    async def write(t, value, before):
        async with conn.transaction():
            await conn.execute("UPDATE silver_aa_internal.raw_tours SET inclusions = $2 WHERE tour_id = $1::uuid",
                               t.tour, value)
            await record_raw_revision(conn, t.tour, source="staff_edit", before={"inclusions": before},
                                      after={"inclusions": value}, actor="admin:zz", reason="zz test: an invented edit")

    mode("hold")
    live, draft = await _tour(conn, live=True), await _tour(conn)
    with pytest.raises(HTTPException) as e:
        await write(live, LEAK, "Guide and lunch")
    assert e.value.status_code == 422 and e.value.detail["code"] == gate.LIVE_CODE
    assert await conn.fetchval("SELECT inclusions FROM silver_aa_internal.raw_tours WHERE tour_id = $1::uuid",
                               live.tour) == "Guide and lunch"
    await write(draft, LEAK, "Guide and lunch")                # not live: its publish is checked
    await write(live, "Guide, lunch and tea", "Guide and lunch")
    old = await _tour(conn, live=True, inclusions=LEAK)
    await write(old, LEAK + " and tea", LEAK)                  # the finding was there before this edit
    mode("count")
    await write(live, LEAK, "Guide, lunch and tea")


async def _write(conn, t, value, before):
    from api.routers.admin_pipeline.tour_detail import record_raw_revision
    async with conn.transaction():
        await conn.execute("UPDATE silver_aa_internal.raw_tours SET inclusions = $2 WHERE tour_id = $1::uuid",
                           t.tour, value)
        await record_raw_revision(conn, t.tour, source="staff_edit", before={"inclusions": before},
                                  after={"inclusions": value}, actor="admin:zz", reason="zz test: an invented edit")


async def _master(conn, t):
    r = await conn.fetchrow("SELECT master_status::text AS s, master_status_reason AS r FROM "
                            "gold_aa_internal.published_tours WHERE tour_id = $1::uuid", t.tour)
    return r["s"], r["r"]


@pytest.mark.asyncio
@pytest.mark.parametrize("away", ["pause_master", "trash_master", "retire_source"])
async def test_an_edit_while_the_tour_is_off_sale_is_no_way_round_the_check(conn, mode, away):
    from services import tour_lifecycle as tl
    await live_shape(conn)
    mode("hold")
    t = await _tour(conn, live=True)
    await getattr(tl, away)(conn, t.tour, actor="test")
    with pytest.raises(HTTPException) as e:
        await _write(conn, t, LEAK, "Guide and lunch")
    assert e.value.status_code == 422 and e.value.detail["code"] == gate.LIVE_CODE
    await _write(conn, t, "Guide, lunch and tea", "Guide and lunch")


@pytest.mark.asyncio
async def test_set_active_refuses_what_was_written_before_hold_until_a_person_accepts_it(conn, mode):
    from services import tour_lifecycle as tl
    mode("count")
    t = await _tour(conn, live=True)
    await tl.pause_master(conn, t.tour, actor="test")
    await _write(conn, t, LEAK, "Guide and lunch")
    mode("hold")
    with pytest.raises(tl.LifecycleError) as e:
        await tl.activate_master(conn, t.tour, actor="test")
    assert e.value.status == 409 and e.value.code == gate.HELD_CODE
    assert "Includes (source): the supplier's name" in e.value.detail and "Zorvane" not in e.value.detail
    assert not await _live(conn, t)
    # the way back for a false alarm: make the version current, approve it, set it active
    with pytest.raises(gate.InternalDataHeldError) as held:
        await _export(conn, t, contract_exit="promote")
    assert (await _approve(conn, held.value.review_id))["status"] == "approved"
    await tl.activate_master(conn, t.tour, actor="test")
    assert await _live(conn, t)


@pytest.mark.asyncio
async def test_set_active_takes_a_cleaned_tour_and_the_other_modes(conn, mode):
    from services import tour_lifecycle as tl
    t = await _tour(conn, live=True, inclusions=LEAK)
    for value in ("count", "off"):
        mode(value)
        await tl.pause_master(conn, t.tour, actor="test")
        await tl.activate_master(conn, t.tour, actor="test")
        assert await _live(conn, t)
    mode("hold")
    await tl.activate_master(conn, t.tour, actor="test")       # already on sale: nothing is switched on
    await tl.pause_master(conn, t.tour, actor="test")
    await _write(conn, t, "Guide and lunch", LEAK)
    await tl.activate_master(conn, t.tour, actor="test")
    assert await _live(conn, t)


@pytest.mark.asyncio
async def test_a_restored_source_leaves_a_leaking_master_off(conn, mode):
    from services import tour_lifecycle as tl
    await live_shape(conn)
    mode("hold")
    leak, clean = await _tour(conn, live=True, inclusions=LEAK), await _tour(conn, live=True)
    for t in (leak, clean):
        await tl.retire_source(conn, t.tour, actor="test")
    out = await tl.restore_source(conn, leak.tour, actor="test")
    assert await _master(conn, leak) == ("inactive", "staff_deactivated") and out.masters_on == []
    assert out.summary()["internal_data_held"] == [leak.tour] and out.after[0] != "served"
    out = await tl.restore_source(conn, clean.tour, actor="test")
    assert await _live(conn, clean) and "internal_data_held" not in out.summary()


@pytest.mark.asyncio
async def test_a_failed_count_never_stops_set_active(conn, mode, monkeypatch):
    from services import tour_lifecycle as tl
    t = await _tour(conn, live=True, inclusions=LEAK)
    await tl.pause_master(conn, t.tour, actor="test")
    monkeypatch.setattr(gate, "_MASTER_SQL", "SELECT no_such_column WHERE $1 = $1::uuid::text")
    mode("hold")
    with pytest.raises(asyncpg.PostgresError):
        await tl.activate_master(conn, t.tour, actor="test")
    mode("count")
    await tl.activate_master(conn, t.tour, actor="test")
    assert await _live(conn, t)


@pytest.mark.asyncio
async def test_the_live_count_names_cells_and_keys_only(conn):
    clean, leak = await _tour(conn, live=True), await _tour(conn, live=True, inclusions=LEAK)
    out = await gate.live_count(conn)
    keys = {t["source_key"]: t["cells"] for t in out["tours"]}
    assert out["short_name_min_chars"] == policy.short_name_min_chars()
    assert keys[leak.tour] == ["source.inclusions:supplier_name", "source.inclusions:phone"]
    assert clean.tour not in keys and "Zorvane" not in json.dumps(out)


@pytest.mark.asyncio
async def test_an_import_marks_its_net_prices(conn):
    from services.ingestion.handler import _parse_prices
    net, sell = await _tour(conn, price="NET USD 450 per person"), await _tour(conn, price="USD 600 per person")
    await _parse_prices(conn, BATCH_ID, [net.tour, sell.tour])
    rows = {r["source_key"]: r for r in await conn.fetch(
        "SELECT source_key, needs_review, review_reasons, reviewed_at FROM silver_aa_internal.tour_reference_price "
        "WHERE source_key = ANY($1::text[])", [net.tour, sell.tour])}
    assert rows[net.tour]["needs_review"] is True and "net_price" in rows[net.tour]["review_reasons"]
    assert rows[sell.tour]["needs_review"] is False
    audit = await conn.fetchval("SELECT count(*) FROM acp_shared.audit_log WHERE action = 'reference_price.parsed' "
                                "AND resource_id = $1 AND actor = 'system:tour_import'", BATCH_ID)
    assert audit == 1
