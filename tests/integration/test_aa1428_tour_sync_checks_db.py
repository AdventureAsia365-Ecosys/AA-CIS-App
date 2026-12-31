"""AA-1428 (S314) — every check of the tour sync check on real Postgres.

1. Each statement runs on the migrated schema and answers the agreed shape (n, examples, older).
2. A small catalogue goes through the pipeline's OWN functions (atomize write, segment stage, score, route detection,
   place extraction, tour graph, photo place and cover): every ``must_be_zero`` check is 0. This is what makes a check
   provable: the SQL agrees with the code that writes the rows.
3. One planted fault per ``must_be_zero`` check: that check finds it.

Each test runs in one transaction that is rolled back. Invented tours and places only; the models are fakes ($0)."""
import json
import os
import sys
import uuid
from unittest.mock import AsyncMock, patch

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.insert(0, os.path.dirname(__file__))
from services.acp_contract import atom_ranking, route_detection, segment_matching  # noqa: E402
from services.photos import sync as photo_sync  # noqa: E402
from services.places import pipeline, read_model, store as place_store  # noqa: E402
from services.tour_sync import gate, registry, runner, schedule, store as sync_store  # noqa: E402
from services.tour_sync.defs import MUST  # noqa: E402
from _tour_sync_live_shape import live_shape  # noqa: E402
from test_aa1428_tour_change_follow_db import MASTER, OnePool, _atomize, _tour, _version  # noqa: E402
from test_aa1428_tour_change_follow_db import conn  # noqa: E402,F401  (the fixture)


async def _run(conn, check_id: str) -> dict:
    return dict(await conn.fetchrow(registry.BY_ID[check_id].sql))


@pytest_asyncio.fixture
async def world(conn):  # noqa: F811
    """Two tours in step: what the pipeline leaves behind after both were published and read."""
    await live_shape(conn)
    for table in ("gold_aa_internal.published_tours", "acp_contract.atom_segment_member", "acp_contract.atom_ranking",
                  "geo.tour_stop", "geo.graph_build"):
        await conn.execute(f"DELETE FROM {table}")
    await conn.execute("DELETE FROM shared.job")
    places = {}
    for name in ("Velmora Canal", "Velmora Mill", "Corran Ridge"):
        places[name] = await conn.fetchval(
            "INSERT INTO shared.destinations (name, country, lat, lng, located_by, geo_status, name_norm, geo_precision) "
            "VALUES ($1, 'Vietnam', 15.5, 108.5, 'manual', 'ok', geo.name_norm($1), 'point') RETURNING id", name)
        await conn.execute(
            "INSERT INTO geo.place_name (name_norm, country_norm, locality_norm, display_name, country, status, "
            "destination_id) "
            "VALUES (geo.name_norm($1), 'vietnam', '', $1, 'Vietnam', 'resolved', $2)", name, places[name])
    tours = [await _tour(conn) for _ in range(2)]
    for tour, version in tours:
        await _pipeline(conn, tour, version)
    await _platform(conn)
    return {"tours": tours, "places": places}


async def _pipeline(conn, tour: str, version: str) -> None:
    out = await _atomize(conn, tour, version)
    assert out["status"] == "success"
    with patch.object(segment_matching, "_apart_pairs", AsyncMock(return_value=(frozenset(), 0))):
        await segment_matching.run_segment_matching(tour, OnePool(conn))
    live = await place_store.live_tour(conn, tour)
    deps = pipeline.ExtractDeps(generate_days=AsyncMock(side_effect=AssertionError("no model call expected")),
                                embed=AsyncMock(side_effect=lambda texts: [[0.1] * 1536 for _ in texts]), spent={})
    await pipeline.extract_tour_places(OnePool(conn), live, deps)


async def _platform(conn) -> None:
    async def keep_all(*_a, **_k):
        return None
    for market in ("US", "AU"):
        await atom_ranking.run_atom_ranking(market, OnePool(conn), {})
    await route_detection.run_route_detection(OnePool(conn))
    await pipeline.build_tour_graph(OnePool(conn))
    await read_model.refresh_stale(OnePool(conn))       # AA-1461: the job the new graph queues


@pytest.mark.asyncio
async def test_every_check_runs_and_answers_the_agreed_shape(conn):  # noqa: F811
    await live_shape(conn)
    for check in registry.CHECKS:
        row = await _run(conn, check.id)
        assert set(row) <= {"n", "older", "examples"} and {"n", "examples"} <= set(row), check.id
        assert isinstance(row["n"], int) and (row["examples"] is None or len(row["examples"]) <= 10), check.id


@pytest.mark.asyncio
async def test_nothing_differs_after_the_pipelines_own_functions(conn, world):  # noqa: F811
    differs = {}
    for check in registry.CHECKS:
        row = await _run(conn, check.id)
        if row["n"] and check.severity == MUST:
            differs[check.id] = row
    assert differs == {}
    # and the world is not empty: there is something to compare
    assert await conn.fetchval("SELECT count(*) FROM acp_contract.atom_ranking WHERE superseded_at IS NULL") > 0
    assert await conn.fetchval("SELECT count(*) FROM acp_contract.route WHERE superseded_at IS NULL "
                               "AND tour_id = $1::uuid", world["tours"][0][0]) == 1
    assert await conn.fetchval("SELECT count(*) FROM geo.tour_stop") > 0


# ── one planted fault per check ─────────────────────────────────────────────────────────────────────────────────

async def _scalar(conn, sql, *args):
    return await conn.fetchval(sql, *args)


JOB = ("INSERT INTO shared.job (kind, payload, status, result, created_at, started_at, finished_at) "
       "VALUES ($1, $2::jsonb, $3, $4::jsonb, now() + make_interval(secs => $5), now(), now())")


async def _photo(conn, tour=None, place=None, *, source="auto", folder=None) -> uuid.UUID:
    fid = f"zz1428{uuid.uuid4().hex[:12]}"
    return await conn.fetchval(
        "INSERT INTO shared.place_photo (drive_file_id, drive_root_id, folder_path, country, file_name, status, tour_id, "
        "destination_id, destination_match_source, match_source, drive_folder_id, s3_key_large, s3_key_small, sha256) "
        "VALUES ($1, 'zz1428root', 'Zz', 'Vietnam', 'zz.jpg', 'matched', $2, $3, CASE WHEN $3::uuid IS NULL THEN NULL "
        "ELSE 'auto' END, $4, $5, 'photos/zz/l.webp', 'photos/zz/s.webp', $1) RETURNING id",
        fid, tour and uuid.UUID(tour), place, source, folder)


async def _link(conn, folder: str, tour: str) -> None:
    source = await conn.fetchval("INSERT INTO shared.drive_source (country_iso2, drive_id, label, created_by) "
                                 "VALUES ('VN', $1, 'zz1428', 'admin:zz') RETURNING id", f"zz1428{uuid.uuid4().hex}")
    await conn.execute("INSERT INTO shared.photo_folder_link (drive_folder_id, drive_source_id, folder_path, state, "
                       "rule, tour_id) VALUES ($1, $2, 'Zz', 'auto', 'exact', $3::uuid)", folder, source, tour)


async def _copy(conn, tour: str, *, status="ready", qa="passed", when="now() - interval '2 days'") -> uuid.UUID:
    published = await conn.fetchval("SELECT id FROM gold_aa_internal.published_tours WHERE tour_id = $1::uuid", tour)
    return await conn.fetchval(
        "INSERT INTO gold_aa_internal.tenant_tour_versions (tenant_id, published_tour_id, status, qa_status, created_at) "
        f"VALUES (gen_random_uuid(), $1, $2, $3, {when}) RETURNING id", published, status, qa)


async def _article(conn, atom: str) -> None:
    tenant = await conn.fetchval("SELECT tenant_id FROM shared.tenants LIMIT 1")
    request = await conn.fetchval("INSERT INTO acp_shared.angle_gate_request (tenant_id, atom_id, channel) "
                                  "VALUES ($1, $2, 'blog') RETURNING request_id", tenant, atom)
    await conn.execute("INSERT INTO acp_shared.content_piece (tenant_id, angle_gate_request_id, attempt_number, status, "
                       "content_text, created_at) VALUES ($1, $2, 1, 'approved', 'zz', now() - interval '2 days')",
                       tenant, request)


async def _plant(conn, world, check_id: str) -> None:  # noqa: C901 (one branch per check, read as a table)
    (tour, version), (other, _v2) = world["tours"]
    run = conn.execute
    atom = await _scalar(conn, "SELECT atom_id FROM acp_contract.tour_atoms WHERE tour_id = $1::uuid "
                               "AND place = 'Velmora Canal'", tour)
    segment = await _scalar(conn, "SELECT segment_id FROM acp_contract.atom_segment_member WHERE atom_id = $1", atom)
    if check_id == "master_equals_version":
        await run("UPDATE gold_aa_internal.published_tours SET seo_title = 'Old' WHERE tour_id = $1::uuid", tour)
    elif check_id == "live_tour_on_dead_source":
        await run("UPDATE silver_aa_internal.raw_tours SET deleted_at = now() WHERE tour_id = $1::uuid", tour)
    elif check_id == "quality_score_of_version":
        await run("INSERT INTO silver_aa_internal.quality_scores (generated_content_id, tour_id, tenant_id, "
                  "score_overall, failure_codes, passed_count, failed_count) VALUES ($1::uuid, $2::uuid, $3::uuid, 9, "
                  "'[]', 4, 0)", version, tour, MASTER)
    elif check_id == "source_mark_on_repaired_text":
        new = await _version(conn, tour, 2)
        await run("UPDATE silver_aa_internal.generated_content SET metadata = jsonb_build_object('copy_repair_of', "
                  "$2::text) WHERE id = $1::uuid", new, version)
        await run("UPDATE gold_aa_internal.published_tours SET generated_content_id = $2::uuid "
                  "WHERE tour_id = $1::uuid", tour, new)
        await run("INSERT INTO shared.source_change_mark (object_kind, object_id, tour_id, source_kind, source_ref, "
                  "reason, changed_at, object_created_at) VALUES ('s1', $1::uuid, $2::uuid, 'raw_tour', '', "
                  "'raw_tour_edited', now(), now())", version, tour)
    elif check_id == "tour_without_atoms":
        await run("UPDATE acp_contract.tour_atoms SET deleted = true WHERE tour_id = $1::uuid", tour)
    elif check_id == "atoms_of_served_text":
        await run("UPDATE gold_aa_internal.published_tours SET aa_itineraries = aa_itineraries || ' More.' "
                  "WHERE tour_id = $1::uuid", tour)
    elif check_id == "day_read_for_served_version":
        await run("DELETE FROM acp_contract.atomize_day_fingerprint WHERE tenant_tour_version_id = $1::uuid "
                  "AND day_number = 2", version)
    elif check_id == "days_match_atoms":
        await run("UPDATE acp_contract.tour_atoms SET itinerary_day = 9 WHERE tour_id = $1::uuid AND itinerary_day = 2",
                  tour)
    elif check_id == "staff_deleted_atom_back":
        await run("UPDATE acp_contract.tour_atoms SET human_seam_notes = '[{\"kind\": \"staff_deleted\"}]' "
                  "WHERE atom_id = $1", atom)
    elif check_id == "atomize_steps_incomplete":
        await run(JOB, "a3_atomize", json.dumps({"tour_id": tour, "version_id": version}), "succeeded",
                  '{"segment_score_route": "ok", "place_extract": "enqueue failed: X: y"}', 0)
    elif check_id == "atom_in_two_segments":
        await run("INSERT INTO acp_contract.atom_segment (segment_id, canonical_place, canonical_action) "
                  "VALUES ('zz1428_2', 'x', 'y')")
        await run("INSERT INTO acp_contract.atom_segment_member (segment_id, atom_id) VALUES ('zz1428_2', $1)", atom)
    elif check_id == "segment_on_dead_atoms":
        await run("UPDATE acp_contract.tour_atoms SET deleted = true WHERE atom_id = $1", atom)
    elif check_id == "segment_spans_countries":
        await run("UPDATE silver_aa_internal.raw_tours SET country = 'Thailand' WHERE tour_id = $1::uuid", tour)
    elif check_id == "recompute_not_finished":
        await run(JOB, "recompute", '{"scope": "platform"}', "stopped_budget", "{}", 1)
    elif check_id == "scores_of_todays_moments":
        await run("DELETE FROM acp_contract.atom_ranking WHERE tour_id = $1::uuid AND market = 'US'", tour)
    elif check_id == "score_values_of_todays_atoms":
        await run("UPDATE acp_contract.tour_atoms SET evidence = 'longer ' || evidence WHERE atom_id = $1", atom)
    elif check_id == "routes_of_todays_moments":
        await run("UPDATE acp_contract.route SET ordered_segment_ids = '[\"gone\"]' WHERE tour_id = $1::uuid", tour)
    elif check_id == "places_of_served_text":
        await run("UPDATE geo.tour_build SET days_hash = 'old' WHERE source_id = $1", tour)
    elif check_id == "tour_without_places":
        await run("DELETE FROM geo.tour_build WHERE source_id = $1", tour)
    elif check_id == "place_on_removed_fact":
        await run("UPDATE acp_contract.tour_atoms SET deleted = true WHERE atom_id = $1", atom)
    elif check_id == "pointer_to_merged_place":
        await run("UPDATE shared.destinations SET duplicate_of = $2 WHERE id = $1", world["places"]["Velmora Mill"],
                  world["places"]["Corran Ridge"])
    elif check_id == "graph_of_todays_places":
        await run("DELETE FROM geo.tour_stop WHERE source_id = $1", tour)
    elif check_id == "photo_follows_its_folder":
        await _link(conn, "zz1428folder01", tour)
        await _photo(conn, other, folder="zz1428folder01")
    elif check_id == "flagged_photo_on_show":
        await run("INSERT INTO shared.photo_place_review (photo_id, kind, label_key, source_country_iso2, state) "
                  "VALUES ($1, 'wrong_country', 'zz', 'VN', 'open')", await _photo(conn, tour))
    elif check_id == "place_cover_of_its_photo":
        await _photo(conn, tour, world["places"]["Corran Ridge"])
    elif check_id == "public_pages_before_last_change":
        await run(JOB, "a3_atomize", json.dumps({"tour_id": tour, "version_id": version}), "succeeded",
                  '{"segment_score_route": "ok", "place_extract_job": "p"}', 0)
    elif check_id == "agency_copy_not_marked":
        await _copy(conn, tour)
    elif check_id == "agency_copy_not_followed":      # AA-1442: a follow of the tour that decided no copy
        await _copy(conn, tour)
        await run(JOB, "source_fanout", json.dumps({"source_kind": "master", "reason": "master_published",
                                                    "tour_id": tour}), "succeeded",
                  json.dumps({"t2_follow": {"decided": [], "queued": []}}), 60)
    elif check_id == "agency_review_closed_by_publish":
        copy = await _copy(conn, tour, status="needs_review", when="now() + interval '1 day'")
        tenant = await _scalar(conn, "SELECT tenant_id FROM shared.tenants LIMIT 1")
        await run("INSERT INTO silver_aa_internal.review_queue (tour_id, tenant_id, tenant_tour_version_id, "
                  "review_status) VALUES ($1::uuid, $2, $3, 'dismissed')", tour, tenant, copy)
    elif check_id == "review_of_replaced_version":
        await run("INSERT INTO silver_aa_internal.review_queue (tour_id, tenant_id, generated_content_id, "
                  "review_status) VALUES ($1::uuid, $2::uuid, $3::uuid, 'pending')", tour, MASTER, version)
    elif check_id == "article_not_marked":
        await _article(conn, atom)
    elif check_id == "brand_fit_older_than_moment":
        await run("INSERT INTO acp_shared.debate_brand_fit_cache (tenant_id, segment_id, brand_version, judge_score, "
                  "brand_fit_score, cross_brand_distinct, mission_present, computed_at) SELECT tenant_id, $1, 1, 1, 1, "
                  "1, true, now() - interval '1 day' FROM shared.tenants LIMIT 1", segment)
    elif check_id == "place_read_model_stale":
        await run("INSERT INTO gold_aa_internal.tour_place_read (tour_id, ord, destination_id) "
                  "VALUES (gen_random_uuid(), 1, gen_random_uuid())")
    else:
        raise AssertionError(f"no planted fault for {check_id}: add one")


@pytest.mark.asyncio
@pytest.mark.parametrize("check_id", registry.MUST_IDS)
async def test_a_planted_fault_is_found(conn, world, check_id):  # noqa: F811
    assert (await _run(conn, check_id))["n"] == 0
    await _plant(conn, world, check_id)
    row = await _run(conn, check_id)
    assert row["n"] >= 1 and row["examples"], check_id


@pytest.mark.asyncio
@pytest.mark.parametrize("status,wrong,partly", [("partial", 0, 1), ("failed", 1, 0), ("retired", 1, 0)])
async def test_a_partly_done_place_build_is_a_list_and_an_unusable_one_is_wrong(conn, world, status, wrong, partly):  # noqa: F811
    await conn.execute("UPDATE geo.tour_build SET status = $2 WHERE source_id = $1", world["tours"][0][0], status)
    assert (await _run(conn, "tour_without_places"))["n"] == wrong
    assert (await _run(conn, "places_not_complete"))["n"] == partly


# ── the two repair scripts read the rows of their check ─────────────────────────────────────────────────────────

async def _script(module, conn, **env):  # noqa: F811
    out: list[str] = []
    code = await module.run(OnePool(conn), env, out=out.append)
    return code, out


@pytest.mark.asyncio
async def test_the_reopen_script_lists_then_reopens_and_keeps_what_a_person_closed(conn, world):  # noqa: F811
    from scripts.aa1428 import reopen_agency_reviews as S
    for _ in range(2):
        await _plant(conn, world, "agency_review_closed_by_publish")
    rows = sorted(str(r["id"]) for r in await conn.fetch("SELECT id FROM silver_aa_internal.review_queue WHERE "
                                                         "review_status = 'dismissed'"))
    code, out = await _script(S, conn)
    pin = out[-1].split("PIN=")[1]
    assert code == 0 and out[-2] == "reviews_closed_without_an_answer=2" and rows[0] in out[0]
    assert (await _script(S, conn, APPLY="1"))[0] == 2 and (await _script(S, conn, APPLY="1", PIN="2:x"))[0] == 3
    assert (await _script(S, conn, APPLY="1", PIN=pin, KEEP_CLOSED=str(uuid.uuid4())))[0] == 2
    assert (await _run(conn, "agency_review_closed_by_publish"))["n"] == 2                    # nothing written so far
    code, out = await _script(S, conn, APPLY="1", PIN=pin, KEEP_CLOSED=rows[1])
    assert code == 0 and out[-1] == "applied: {'reopened': 1, 'kept_closed': 1}"
    state = {str(r["id"]): (r["s"], r["reviewed_by"]) for r in await conn.fetch(
        "SELECT id, review_status::text AS s, reviewed_by FROM silver_aa_internal.review_queue")}
    assert state == {rows[0]: ("pending", None), rows[1]: ("dismissed", S.ACTOR)}
    audit = {(r["action"], r["resource_id"]) for r in await conn.fetch(
        "SELECT action, resource_id FROM acp_shared.audit_log WHERE actor = $1", S.ACTOR)}
    assert audit == {("review.reopened", rows[0]), ("review.kept_closed", rows[1])}
    assert (await _run(conn, "agency_review_closed_by_publish"))["n"] == 0


@pytest.mark.asyncio
async def test_a_review_a_person_dismisses_is_answered(conn, world, monkeypatch):  # noqa: F811
    from types import SimpleNamespace
    from api.routers.admin_pipeline import review as route
    monkeypatch.setattr(route, "verify_admin_secret", lambda _s: None)
    monkeypatch.setattr(route, "refuse_closing_held", AsyncMock())
    monkeypatch.setattr(route, "staff_id_of", lambda _r: "zz-admin")
    await _plant(conn, world, "agency_review_closed_by_publish")
    row = await conn.fetchval("UPDATE silver_aa_internal.review_queue SET review_status = 'pending' RETURNING id::text")
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(pool=OnePool(conn))))
    await route.admin_dismiss_review(row, request, None, x_admin_secret="x")
    assert await conn.fetchval("SELECT reviewed_by FROM silver_aa_internal.review_queue") == "admin:zz-admin"
    assert (await _run(conn, "agency_review_closed_by_publish"))["n"] == 0


@pytest.mark.asyncio
async def test_the_brand_score_script_clears_only_what_is_old(conn, world):  # noqa: F811
    from scripts.aa1428 import clear_old_brand_scores as S
    await _plant(conn, world, "brand_fit_older_than_moment")
    fresh = await conn.fetchval("SELECT m.segment_id FROM acp_contract.atom_segment_member m JOIN acp_contract.tour_atoms "
                                "a ON a.atom_id = m.atom_id WHERE a.place = 'Corran Ridge' LIMIT 1")
    await conn.execute("INSERT INTO acp_shared.debate_brand_fit_cache (tenant_id, segment_id, brand_version, judge_score, "
                       "brand_fit_score, cross_brand_distinct, mission_present, computed_at) SELECT tenant_id, $1, 1, 1, "
                       "1, 1, true, now() + interval '1 minute' FROM shared.tenants LIMIT 1", fresh)
    code, out = await _script(S, conn)
    assert code == 0 and out[-2] == "segments_with_old_scores=1"
    code, out = await _script(S, conn, APPLY="1", PIN=out[-1].split("PIN=")[1])
    assert code == 0 and out[-1] == "applied: scores_cleared=1"
    assert (await _run(conn, "brand_fit_older_than_moment"))["n"] == 0
    assert await conn.fetchval("SELECT count(*) FROM acp_shared.debate_brand_fit_cache WHERE segment_id = $1", fresh) == 1
