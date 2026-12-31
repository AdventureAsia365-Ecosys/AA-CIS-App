"""AA-1488 — unknown names that name a place we already know join it, against real Postgres: the report writes nothing,
a confirm writes only what the report listed and fills the places and nights that wait, a second confirm writes nothing,
and the log keeps what each name was. Invented country, towns and tours; rows tagged and removed at the end; no call."""
import json
import os
import sys
import uuid

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402
from _audit_cleanup import delete_audit_rows  # noqa: E402

from services.places import known_join, pipeline, store  # noqa: E402
from services.places.names import name_norm  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"


@pytest_asyncio.fixture
async def env():
    tag = "zq" + uuid.uuid4().hex[:8]
    country = f"Quillmark {tag}"
    source, tour = f"src-{tag}", str(uuid.uuid4())
    pool = await asyncpg.create_pool(DSN, min_size=1, max_size=4)

    async def dest(name, lat, lng, **kw):
        return await pool.fetchval(
            """INSERT INTO shared.destinations (name, country, lat, lng, located_by, geo_status, geo_precision,
                                                name_norm, locality_norm, geocoder_meta)
               VALUES ($1, $2, $3, $4, 'geoapify', $5, $6, $7, '', $8::jsonb) RETURNING id::text""",
            name, country, lat, lng, kw.get("status", "ok"), kw.get("precision", "point"), name_norm(name),
            json.dumps({"result_type": kw.get("result_type", "city")}))

    async def unknown(name, status="unknown", error="unconfirmed_by_geocoder"):
        await pool.execute(
            """INSERT INTO geo.place_name (name_norm, country_norm, locality_norm, display_name, country, status, tries,
                                           last_error, next_retry_at)
               VALUES ($1, $2, '', $3, $4, $5, 2, $6, now() - interval '1 hour')""",
            name_norm(name), name_norm(country), name, country, status, error)

    async def place(day, name, destination_id=None):
        cid = str(uuid.uuid4())
        await pool.execute(
            """INSERT INTO geo.tour_place (component_id, source_id, tour_id, day_index, name, name_norm, country,
                   country_norm, locality_norm, destination_id, activity, intensity_level, season_months, duration_hint,
                   text_extract, text_hash, atom_ids)
               VALUES ($1::uuid, $2, $3::uuid, $4, $5, $6, $7, $8, '', $9::uuid, 'cultural_heritage', 'leisurely',
                       '{}', 'half_day', $5, $5, '{}')""",
            cid, source, tour, day, name, name_norm(name), country, name_norm(country), destination_id)
        return cid

    async def night(day, town, destination_id=None):
        await pool.execute(
            """INSERT INTO geo.tour_day (source_id, day_index, tour_id, title, overnight_place, anchor_place, anchor_norm,
                   anchor_country_norm, anchor_locality_norm, overnight_destination_id, places, extracted_by,
                   is_transit_day)
               VALUES ($1, $2, $3::uuid, 'Day', $4, $4, $5, $6, '', $7::uuid, '{}', 'rule', false)""",
            source, day, tour, town, name_norm(town), name_norm(country), destination_id)

    e = {"pool": pool, "country": country, "source": source, "dest": dest, "unknown": unknown, "place": place,
         "night": night}
    e["town"] = await dest("Veldmoor", 10.0, 50.0)
    e["fort"] = await dest("Gull Fort", 10.01, 50.01, result_type="amenity")
    e["far"] = await dest("Ostrand", 18.0, 58.0)
    await dest("Hidden Bay", 10.0, 50.02, status="suspect")
    await night(1, "Veldmoor", e["town"])
    yield e
    try:
        async with pool.acquire() as c:
            await c.execute("DELETE FROM geo.tour_place WHERE source_id = $1", source)
            await c.execute("DELETE FROM geo.tour_day WHERE source_id = $1", source)
            await c.execute("DELETE FROM geo.place_name WHERE country_norm = $1", name_norm(country))
            await c.execute("DELETE FROM shared.destinations WHERE country = $1", country)
            await c.execute("DELETE FROM shared.job WHERE created_by = $1", source)
        await delete_audit_rows(pool, "resource_id LIKE $1", f"join_known:{country}:%")
    finally:
        await pool.close()


async def _status(e, name):
    return await e["pool"].fetchrow("SELECT status, destination_id::text AS d, last_error, tries FROM geo.place_name "
                                    "WHERE name_norm = $1 AND country_norm = $2",
                                    name_norm(name), name_norm(e["country"]))


async def _finished(e, report) -> str:
    """The report as the finished job a confirm reads."""
    return await e["pool"].fetchval(
        "INSERT INTO shared.job (kind, status, payload, result, created_by, finished_at) VALUES ('place_relocate', "
        "'succeeded', '{\"mode\": \"join_known\"}'::jsonb, $1::jsonb, $2, now()) RETURNING id::text",
        json.dumps(report), e["source"])


@pytest.mark.asyncio
async def test_report_then_confirm_then_nothing_left(env):
    e = env
    names = {"streets of Veldmoor": e["town"], "Gull Fort in Veldmoor": e["fort"], "beaches of Ostrand": None,
             "Veldmoor Museum": None, "waters of Hidden Bay": None}
    for n in names:
        await e["unknown"](n)
    cids = {n: await e["place"](1, n) for n in names}

    report = await known_join.run(e["pool"], country=e["country"], confirm=False)
    assert {r["name"]: r["destination_id"] for r in report["rows"]} == {n: d for n, d in names.items() if d}
    assert (report["names"], report["uses"], report["confirm"]) == (2, 2, False)
    assert (await _status(e, "streets of Veldmoor"))["status"] == "unknown"

    report_job = await _finished(e, report)
    # a name that came after the report is not written by its confirm
    await e["unknown"]("outskirts of Veldmoor")
    await e["place"](1, "outskirts of Veldmoor")
    done = await known_join.run(e["pool"], country=e["country"], confirm=True, dry_run_job=report_job,
                                actor="admin:t", job_id="j1")
    assert (done["names"], done["not_written"], done["relinked"]["places"]) == (2, 0, 2)
    assert (await _status(e, "outskirts of Veldmoor"))["status"] == "unknown"
    for n, d in names.items():
        row = await _status(e, n)
        assert (row["status"], row["d"]) == (("resolved", d) if d else ("unknown", None))
        assert await e["pool"].fetchval("SELECT destination_id::text FROM geo.tour_place WHERE component_id = $1::uuid",
                                        cids[n]) == d
    log = await e["pool"].fetch("SELECT details FROM acp_shared.audit_log WHERE resource_id = $1",
                                f"join_known:{e['country']}:j1")
    was = {n["name"]: n["was"] for r in log for n in json.loads(r["details"])["names"]}
    assert was == {n: {"status": "unknown", "last_error": "unconfirmed_by_geocoder", "tries": 2}
                   for n, d in names.items() if d}

    again = await known_join.run(e["pool"], country=e["country"], confirm=True, dry_run_job=report_job,
                                 actor="admin:t", job_id="j2")
    assert (again["names"], again["not_written"]) == (0, 2)


@pytest.mark.asyncio
async def test_a_confirm_without_its_report_writes_nothing(env):
    await env["unknown"]("streets of Veldmoor")
    await env["place"](1, "streets of Veldmoor")
    assert (await known_join.run(env["pool"], country=env["country"], confirm=True))["status"] == \
        "refused_no_report"
    assert (await _status(env, "streets of Veldmoor"))["status"] == "unknown"


class _NoGeocoder:
    name, calls_external, cost_per_request, requests = "model_only", False, 0.0, 0


@pytest.mark.asyncio
async def test_the_place_build_joins_before_the_paid_call(env, monkeypatch):
    await env["unknown"]("streets of Veldmoor", status="pending", error=None)
    cid = await env["place"](1, "streets of Veldmoor")
    real = store.due_names

    async def only_ours(conn, limit):
        return [r for r in await real(conn, 5000) if r["country"] == env["country"]]
    monkeypatch.setattr(store, "due_names", only_ours)

    async def generate(*_a, **_k):
        raise AssertionError("a paid call for a place we know")
    out = await pipeline.geocode_pending(env["pool"], generate, _NoGeocoder(), limit=10)
    assert (out["joined_known"], out["resolved"], out["unknown"]) == (1, 1, 0)
    assert await env["pool"].fetchval("SELECT destination_id::text FROM geo.tour_place WHERE component_id = $1::uuid",
                                      cid) == env["town"]


@pytest.mark.asyncio
async def test_a_town_located_by_the_run_takes_the_phrases_around_it(env, monkeypatch):
    """The town of the tour is itself new: no route in the first pass, so the phrase is asked, then joins at the end."""
    from services.places import locate
    e = env
    await e["pool"].execute("DELETE FROM geo.tour_day WHERE source_id = $1", e["source"])
    await e["unknown"]("Ostrand", status="pending", error=None)      # known by key: resolved without a call
    await e["unknown"]("streets of Ostrand", status="pending", error=None)
    await e["night"](1, "Ostrand")
    cid = await e["place"](1, "streets of Ostrand")
    real = store.due_names

    async def only_ours(conn, limit):
        return [r for r in await real(conn, 5000) if r["country"] == e["country"]]
    monkeypatch.setattr(store, "due_names", only_ours)

    async def nothing(items, _generate, _geocoder):
        return {i.key: locate.Outcome(None, reason="unconfirmed_by_geocoder") for i in items}
    monkeypatch.setattr(locate, "locate_many", nothing)
    out = await pipeline.geocode_pending(e["pool"], None, _NoGeocoder(), limit=10)
    assert (out["joined_known"], out["resolved"], out["unknown"]) == (1, 2, 0)
    assert await e["pool"].fetchval("SELECT destination_id::text FROM geo.tour_place WHERE component_id = $1::uuid",
                                    cid) == e["far"]
