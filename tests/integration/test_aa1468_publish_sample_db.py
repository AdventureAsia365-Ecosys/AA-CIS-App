"""AA-1468 (S320) — the cheap publish gate's two reads on Postgres (services/quality/publish_sample.py): a tour with a
tour text of the pilot agency always waits; a tour of an open rerun wave is drawn per country from the wave's expected
set (2 of 30 + 1 of 10 at 5 %), the same tours on every read; a closed wave is not read. Rolled back; invented data."""
import os
import sys
import uuid

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER, TTV_STANDIN_DDL  # noqa: E402

from services.quality import publish_gate_settings, publish_sample as ps  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
MASTER = "00000000-0000-0000-0000-000000000001"
PILOT = "00000000-0000-0000-0000-00000a146801"
TOURS_A = [str(uuid.UUID(int=0x71468000_0000_4000_8000_000000000000 + i)) for i in range(30)]
TOURS_B = [str(uuid.UUID(int=0x71468000_0000_4000_8000_000000000100 + i)) for i in range(10)]
PILOT_TOUR = str(uuid.UUID(int=0x71468000_0000_4000_8000_000000000999))


@pytest_asyncio.fixture
async def conn(monkeypatch):
    monkeypatch.setattr(publish_gate_settings, "sample_pct", lambda: 5.0)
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
