"""AA-1468 (S320) — the cheap publish gate's two reads on Postgres (services/quality/publish_sample.py): a tour with a
tour text of the pilot agency always waits; a tour of an open rerun wave is drawn per country from the wave's expected
set (2 of 30 + 1 of 10 at 5 %), the same tours on every read; a closed wave is not read. A version the gate holds
through ``_route_approved`` lands on the Review Queue tab of the page's Approve rule: Ready to approve for an approved
run's clean evaluation, Needs a fix for one with a leftover non-blocking code. Rolled back; invented data."""
import json
import os
import sys

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER, TTV_STANDIN_DDL  # noqa: E402

from api.routers import admin_pipeline  # noqa: E402
from api.routers.admin_pipeline import _engine  # noqa: E402
from services.quality import publish_gate_settings, publish_sample as ps, review_tabs  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
MASTER = "00000000-0000-0000-0000-000000000001"
PILOT = "00000000-0000-0000-0000-00000a146801"
TOURS_A = [f"71468000-0000-4000-8000-{i:012d}" for i in range(30)]
TOURS_B = [f"71468000-0000-4000-8000-{i:012d}" for i in range(100, 110)]
PILOT_TOUR = f"71468000-0000-4000-8000-{999:012d}"


@pytest_asyncio.fixture
async def conn(monkeypatch):
    monkeypatch.setattr(publish_gate_settings, "sample_pct", lambda: 5.0)
    monkeypatch.setattr(review_tabs, "_approve_floor", lambda: 7.0)
    c = await asyncpg.connect(DSN)
    tr = c.transaction()
    await tr.start()
    try:
        await c.execute("SET LOCAL session_replication_role = replica")
        await c.execute("UPDATE shared.tenants SET is_pilot = false, pilot_ends_at = NULL WHERE is_pilot")
        await c.execute("DELETE FROM shared.rerun_wave")
        await c.execute(
            "INSERT INTO shared.tenants (tenant_id, name, slug, plan_tier, posts_per_week, kind, is_pilot, "
            "pilot_ends_at) VALUES ($1::uuid, 'Probe Zemlia Tours', 'aa1468-zemlia', 'starter', 3, 'agency', true, "
            "now() + interval '7 days')", PILOT)
        for tours, country in ((TOURS_A, "Vietnam"), (TOURS_B, "Laos"), ([PILOT_TOUR], "Vietnam")):
            for t in tours:
                await c.execute(
                    "INSERT INTO silver_aa_internal.raw_tours (tour_id, tenant_id, batch_id, src_name, country, "
                    "source_status, source_group_id, source_version) VALUES ($1::uuid, $2::uuid, "
                    "'11111111-1111-1111-1111-111111111111', 'zz1468 Velmora', $3, 'active', $1::uuid, 1)",
                    t, MASTER, country)
        pt = await c.fetchval(
            "INSERT INTO gold_aa_internal.published_tours (tour_id, generated_content_id, tenant_id, aa_name) "
            "VALUES ($1::uuid, gen_random_uuid(), $2::uuid, 'zz1468 Velmora pilot') RETURNING id", PILOT_TOUR, MASTER)
        if await c.fetchval("SELECT to_regclass('gold_aa_internal.tenant_tour_versions') IS NULL AS missing"):
            await c.execute(TTV_STANDIN_DDL)          # the CI replay has no CIS 001 (rolled back with the rest)
        await c.execute("INSERT INTO gold_aa_internal.tenant_tour_versions (tenant_id, published_tour_id) "
                        "VALUES ($1::uuid, $2)", PILOT, pt)
        yield c
    finally:
        await tr.rollback()
        await c.close()


async def _wave(c, status="open"):
    return await c.fetchval("INSERT INTO shared.rerun_wave (name, expected_tour_ids, status) "
                            "VALUES ('zz1468 wave', $1::uuid[], $2) RETURNING id::text", TOURS_A + TOURS_B, status)


@pytest.mark.asyncio
async def test_a_pilot_agency_tour_always_waits(conn):
    s = await ps.decide(conn, PILOT_TOUR, "b-1468")
    assert s.hold and s.reason == ps.PILOT
    assert not (await conn.fetchrow(ps.PILOT_SQL, TOURS_A[0]))["pilot"]


@pytest.mark.asyncio
async def test_an_open_wave_is_drawn_per_country_and_the_same_on_every_read(conn):
    wave = await _wave(conn)
    held = {t for t in TOURS_A + TOURS_B if (await ps.decide(conn, t, "b-1468")).hold}
    assert len(held & set(TOURS_A)) == 2 and len(held & set(TOURS_B)) == 1
    assert held == {t for t in TOURS_A + TOURS_B if (await ps.decide(conn, t, "b-other")).hold}
    s = await ps.decide(conn, sorted(held)[0], "b-1468")
    assert s.reason == ps.WAVE and s.wave_id == wave and s.stratum in {"vietnam", "laos"}


@pytest.mark.asyncio
async def test_a_closed_wave_is_not_read(conn):
    await _wave(conn, status="closed")
    assert await conn.fetch(ps.WAVE_SQL, TOURS_A[0]) == []


async def _held_tab(c, codes: str) -> tuple[str, str]:
    """Hold an approved version of the pilot tour through the S1 auto publish; return (outcome, its queue tab)."""
    gc = await c.fetchval(
        "INSERT INTO silver_aa_internal.generated_content (tour_id, tenant_id, version_num, aa_name, aa_summary, "
        "aa_highlights, status) VALUES ($1::uuid, $2::uuid, 1, 'zz1468 Velmora', 'Two days by the Velmora lake', "
        "'[]'::jsonb, 'approved'::content_status_enum) RETURNING id", PILOT_TOUR, MASTER)
    await c.execute(
        "INSERT INTO silver_aa_internal.quality_scores (generated_content_id, tour_id, tenant_id, score_overall, "
        "failure_codes, brand_audit_status, brand_audit_codes, evaluated_at) "
        "VALUES ($1, $2::uuid, $3::uuid, 8.6, $4::jsonb, 'pass', '[]', now())", gc, PILOT_TOUR, MASTER, codes)
    req = admin_pipeline.TourRunRequest(tour_id=PILOT_TOUR, batch_id="b-1468", tenant_id="x")
    result = {"quality_score": 8.6, "failure_codes": json.loads(codes), "brand_audit_status": "pass"}
    outcome = await _engine._route_approved(c, req, gc, result)
    row = await c.fetchrow(
        f"SELECT rq.review_status::text AS status, {review_tabs.tab_sql(review_tabs.READY)} AS ready, "
        f"{review_tabs.tab_sql(review_tabs.FIX)} AS fix FROM silver_aa_internal.review_queue rq "
        "WHERE rq.generated_content_id = $1", gc)
    assert row["status"] == "pending" and row["ready"] != row["fix"]
    assert await c.fetchval("SELECT status::text AS s FROM silver_aa_internal.generated_content WHERE id = $1",
                            gc) == "hitl"
    return outcome, (review_tabs.READY if row["ready"] else review_tabs.FIX)


@pytest.mark.asyncio
async def test_a_held_approved_run_lands_on_ready_to_approve(conn):
    assert await _held_tab(conn, "[]") == ("held_pilot", review_tabs.READY)


@pytest.mark.asyncio
async def test_a_held_run_with_a_leftover_soft_code_lands_on_needs_a_fix(conn):
    assert await _held_tab(conn, '["SEO_META_TOO_LONG"]') == ("held_pilot", review_tabs.FIX)


@pytest.mark.asyncio
async def test_every_guard_of_a_held_row_knows_the_pilot_and_sample_holds(conn):
    """A pilot or sample hold waits for an approver like a staff-role hold: the dismiss / supersede read, the key read
    of an upload Replace and the expiry pass's exclusion all match its summary (a policy review may prefix it)."""
    from api.routers.admin_pipeline import _publish
    from api.services import content_publish_gate as gate

    await _held_tab(conn, "[]")
    rq = await conn.fetchval("SELECT id::text AS id FROM silver_aa_internal.review_queue WHERE tour_id = $1::uuid",
                             PILOT_TOUR)
    held = list(gate.HELD_SUMMARIES)
    for summary in [*ps.SUMMARY.values(), f"POLICY_REVIEW zz: x; {ps.SUMMARY[ps.WAVE]}", gate.HELD_SUMMARY]:
        await conn.execute("UPDATE silver_aa_internal.review_queue SET failure_summary = $2 WHERE id = $1::uuid",
                           rq, summary)
        assert await conn.fetchval(_publish._HELD_ROW_SQL, rq, held) is True, summary
        assert await conn.fetchval(_publish._KEY_HELD_ROWS_SQL, PILOT_TOUR, held) is True, summary
        assert await conn.fetchval(f"SELECT NOT {gate.HELD_ROW_MATCH.format(col='$1::text', arr='$2')} AS ok",
                                   summary, held) is False
    await conn.execute("UPDATE silver_aa_internal.review_queue SET failure_summary = 'zz plain review' "
                       "WHERE id = $1::uuid", rq)
    assert await conn.fetchval(_publish._HELD_ROW_SQL, rq, held) is False
    assert await conn.fetchval(_publish._KEY_HELD_ROWS_SQL, PILOT_TOUR, held) is False
