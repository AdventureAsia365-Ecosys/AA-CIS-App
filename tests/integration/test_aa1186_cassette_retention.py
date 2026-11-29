"""AA-1186 — the 30-day TTL of the AI reply cassette (shared.llm_cassette, CIS 385) on a real Postgres (conftest
replays every migration, CIS 500 included).

The window key equals the compiled default with a complete guide; a DRY RUN counts the expired rows and deletes
nothing; a manual live run deletes exactly the expired rows (the pilot tenant's too: a cassette row is a replay cache),
archives nothing, and keeps the young rows; the first scheduled run is a DRY RUN. The delete batches also run AS the
runtime role cis_app, with the CIS 385 grants (SELECT, INSERT, DELETE: no UPDATE, so no row lock is possible). Invented
values only; assertions are on the seeded rows (marker stage), because the shared test DB may hold other tests' rows.
"""
import hashlib
import json
import os
import sys
import uuid

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402
from services.jobs import retention_job  # noqa: E402
from services.retention import runner  # noqa: E402
from services.retention.policy import SPECS, WINDOW_SETTINGS, Part  # noqa: E402
from shared import settings  # noqa: E402
from shared.jobs import queue  # noqa: E402
from shared.jobs.registry import JobContext  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
KIND = "retention_llm_cassette"
KEY = WINDOW_SETTINGS[(KIND, "raw")]
STAGE = "zz_aa1186_cassette_ttl"


@pytest_asyncio.fixture
async def pool():
    p = await asyncpg.create_pool(DSN, min_size=1, max_size=4)
    await p.execute("DELETE FROM shared.llm_cassette WHERE stage = $1", STAGE)
    await p.execute("DELETE FROM shared.job WHERE kind = $1", KIND)
    yield p
    await p.execute("DELETE FROM shared.llm_cassette WHERE stage = $1", STAGE)
    await p.execute("DELETE FROM shared.job WHERE kind = $1", KIND)
    await p.close()


def _sha(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


async def _seed(pool, age_days: int, tenant_id=None) -> str:
    return str(await pool.fetchval(
        "INSERT INTO shared.llm_cassette (created_at, stage, role, request_sha256, model_key, reply_text, "
        "reply_sha256, reply_bytes, tenant_id) "
        "VALUES (now() - make_interval(days => $1), $2, 'writer', $3, 'zz-model', 'invented reply', $4, 14, "
        "$5::uuid) RETURNING id",
        age_days, STAGE, _sha(f"req-{uuid.uuid4()}"), _sha("invented reply"), tenant_id))


async def _left(pool, ids) -> set:
    rows = await pool.fetch("SELECT id::text AS id FROM shared.llm_cassette WHERE id = ANY($1::uuid[])", list(ids))
    return {r["id"] for r in rows}


async def _run(pool, payload):
    job_id, _ = await queue.enqueue(pool, KIND, payload)
    row = await pool.fetchrow("SELECT * FROM shared.job WHERE id = $1::uuid", job_id)
    result = await retention_job.run_spec(JobContext(pool, queue._to_job(row)), SPECS[KIND])
    await pool.execute("UPDATE shared.job SET status = 'succeeded', finished_at = now(), "
                       "result = $2::jsonb WHERE id = $1::uuid", job_id, json.dumps(result, default=str))
    return result


@pytest.mark.asyncio
async def test_500_key_is_the_compiled_default(pool):
    row = await pool.fetchrow(
        "SELECT default_value::text AS d, value_type, unit, min_value, max_value, area, scope_kind, approval, "
        "enforced, shared.setting_guide_complete(guide) AS guided FROM shared.setting_definition WHERE key = $1", KEY)
    assert row is not None
    assert json.loads(row["d"]) == 30 == settings.definition(KEY).default_value
    assert (row["value_type"], row["unit"], float(row["min_value"]), float(row["max_value"])) == ("int", "days", 7, 180)
    assert (row["area"], row["scope_kind"], row["approval"], row["enforced"]) == (
        "retention", "platform", "maker_checker", True)
    assert row["guided"] is True
    assert await pool.fetchval("SELECT count(*) AS n FROM shared.schema_versions WHERE version = '500'") == 1


async def _pilot_tenant(pool) -> str:
    tid = str(uuid.uuid4())
    await pool.execute("UPDATE shared.tenants SET is_pilot = false, pilot_ends_at = NULL WHERE is_pilot")
    await pool.execute(
        "INSERT INTO shared.tenants (tenant_id, name, slug, plan_tier, rate_limit_rpm, is_active, posts_per_week, "
        "kind, is_canary, is_pilot, pilot_ends_at) VALUES ($1::uuid, 'Invented Pilot Agency', $2, 'starter', 60, true, "
        "3, 'agency', false, true, now() + interval '7 days')", tid, f"aa1186-{tid[:8]}")
    return tid


@pytest.mark.asyncio
async def test_dry_run_counts_and_live_run_deletes_only_expired_rows_the_pilots_too(pool):
    pilot = await _pilot_tenant(pool)
    try:
        old = {await _seed(pool, 45), await _seed(pool, 31, pilot)}
        young = {await _seed(pool, 2), await _seed(pool, 29, pilot)}

        dry = await _run(pool, {"trigger": "manual"})
        assert dry["mode"] == "dry_run" and dry["windows"] == {"raw": 30} and dry["candidates_total"] >= 2
        assert await _left(pool, old | young) == old | young

        live = await _run(pool, {"trigger": "manual", "dry_run": False, "max_rows": dry["candidates_total"]})
        assert live["mode"] == "live" and live["archived_total"] == 0 and live["rollup"] is None
        assert live["deleted_total"] >= 2
        assert await _left(pool, old | young) == young
    finally:
        await pool.execute("DELETE FROM shared.tenants WHERE tenant_id = $1::uuid", pilot)


@pytest.mark.asyncio
async def test_the_first_scheduled_run_is_a_dry_run(pool):
    old = await _seed(pool, 60)
    res = await _run(pool, {"trigger": "schedule"})
    assert res["mode"] == "dry_run" and "first run is a DRY RUN" in res["reason"]
    assert await _left(pool, {old}) == {old}


@pytest.mark.asyncio
async def test_the_delete_batches_run_as_cis_app_with_its_delete_only_grant(pool):
    # cis_app's runtime grants (CIS 385 and the schema usage Dev has), granted for the test only where needed.
    await pool.execute("GRANT USAGE ON SCHEMA shared TO cis_app")
    grants = await pool.fetchrow(
        "SELECT has_table_privilege('cis_app', 'shared.llm_cassette', 'DELETE') AS can_delete, "
        "has_table_privilege('cis_app', 'shared.llm_cassette', 'UPDATE') AS can_update")
    assert grants["can_delete"] and not grants["can_update"]
    old = {await _seed(pool, 50) for _ in range(3)}
    young = {await _seed(pool, 3)}
    spec = SPECS[KIND]
    part = spec.parts[0]
    async with pool.acquire() as conn:
        await conn.execute("SET ROLE cis_app")
        try:
            cut = await conn.fetchval("SELECT now() - interval '30 days' AS cut")
            # the marker stage keeps the test to its own rows; batches of 2 exercise the keyset resume
            mine = Part(part.name, part.window_days, archive=False, where=f"t.stage = '{STAGE}'")
            res = runner.PartResult(part=part.name, window_days=part.window_days, archive=False, cutoff="t")
            out = await runner.delete_part(conn, spec, mine, [], cut, res, limit_rows=10, batch_size=2, pause_s=0)
        finally:
            await conn.execute("RESET ROLE")
    assert out.deleted == 3 and out.batches == 2
    assert await _left(pool, old | young) == young
