"""AA-1428 (S314 tour sync) — the steps after an A3 atomize: a failed one is repeated, then shown, never hidden in a
succeeded job; a version that is no longer served runs none of them; the end of the place jobs queues the photo recheck
and the purge of the trip pages. No database, no model."""
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from services.export import a3_follow_steps as steps
from services.export import handler
from services.jobs import a3_atomize_job as a3
from services.jobs import tour_graph_job, tripplanner_purge_job
from shared.jobs import queue
from shared.jobs.registry import JobContext

TOUR, VERSION = "11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222"
PAYLOAD = {"tour_id": TOUR, "version_id": VERSION, "country": "Vietnam", "rewritten": {"name": "Velmora"}}


def _ctx(progress=None, attempt=1):
    job = queue.Job(id="j1", kind=a3.KIND, payload=PAYLOAD, status="running", attempt=attempt, max_attempts=2,
                    progress=progress or {}, cost_usd=0.0)
    ctx = JobContext(MagicMock(), job, {})
    ctx.progress = AsyncMock()
    return ctx


@pytest.mark.parametrize("outcome,failed", [
    ({"segment_score_route": "ok", "place_cards_relink": {"linked": 3}, "place_extract_job": "j2"}, []),
    ({"segment_score_route": "ok", "place_extract_job": None, "place_extract_skipped": "auto off"}, []),
    ({"segment_score_route": "not_run"}, []),
    ({"segment_score_route": "failed: X: y", "place_extract": "enqueue failed: X: y"},
     ["segment_score_route", "place_extract"]),
    ({"brand_fit_cache_cleared": "failed: X: y", "place_cards_relink": "failed: X: y"},
     ["brand_fit_cache_cleared", "place_cards_relink"]),
    ({"brand_fit_cache_cleared": 4}, []),
])
def test_which_steps_failed(outcome, failed):
    assert steps.failed_steps(outcome) == failed


@pytest.mark.asyncio
@pytest.mark.parametrize("attempt", [1, 2])
async def test_a_failed_step_fails_the_attempt_and_names_what_to_repeat(attempt):
    outcome = {"atomize": {"status": "success"}, "segment_score_route": "ok",
               "place_cards_relink": "failed: OSError: gone", steps.REDO_SEGMENTS: ["seg_a", "seg_b"]}
    ctx = _ctx(attempt=attempt)
    with patch("services.export.handler._run_a3_atomize_background", AsyncMock(return_value=outcome)):
        with pytest.raises(steps.A3StepsIncomplete, match="place_cards_relink failed: OSError"):
            await a3.run(ctx)
    assert ctx.result["atomize"] == {"status": "success"} and ctx.result["place_cards_relink"].startswith("failed")
    ctx.progress.assert_awaited_with(steps_failed=["place_cards_relink"], redo_segment_ids=["seg_a", "seg_b"])


@pytest.mark.asyncio
async def test_the_next_attempt_repeats_the_steps_for_the_same_segments_and_clears_the_note():
    ctx = _ctx({"steps_failed": ["segment_score_route"], "redo_segment_ids": ["seg_a"]}, attempt=2)
    with patch("services.export.handler._run_a3_atomize_background",
               AsyncMock(return_value={"segment_score_route": "ok"})) as chain:
        await a3.run(ctx)
    assert chain.call_args.kwargs["redo_segment_ids"] == ["seg_a"]
    ctx.progress.assert_awaited_with(phase="done", steps_failed=[], redo_segment_ids=[])


@pytest.mark.asyncio
async def test_a_superseded_version_succeeds_without_any_later_step():
    read = AsyncMock(return_value={"status": "superseded", "atom_count": 0, "served_version_id": "v9"})
    with patch.object(handler, "open_job_pool", AsyncMock(return_value=AsyncMock())), \
            patch("services.acp_contract.a3_atomize.run_a3_atomize", read), \
            patch("services.recompute.run_stages", AsyncMock()) as stages, \
            patch("services.jobs.recompute_job.enqueue_recompute", AsyncMock()) as recompute, \
            patch.object(handler, "place_steps", AsyncMock()) as places:
        out = await handler._a3_atomize_chain(TOUR, {}, "Vietnam", VERSION, reraise=True, retry_failed_days=True)
    assert out["atomize"] == {"status": "superseded", "atom_count": 0, "served_version_id": "v9"}
    assert out["segment_score_route"] == "not_run" and steps.failed_steps(out) == []
    stages.assert_not_awaited(), recompute.assert_not_awaited(), places.assert_not_awaited()


async def _chain(segments, **kw):
    """The chain with a working atomize; ``segments``: what each read of the tour's Segments gives."""
    clear, recompute = AsyncMock(return_value=0), AsyncMock(return_value=("job", True))
    with patch.object(handler, "open_job_pool", AsyncMock(return_value=AsyncMock())), \
            patch("services.acp_contract.a3_atomize.run_a3_atomize", AsyncMock(return_value={"status": "skipped"})), \
            patch.object(handler, "tour_segment_ids", AsyncMock(side_effect=segments)), \
            patch.object(handler, "segment_states",
                         AsyncMock(side_effect=lambda _p, ids: {i: ("p", "a", ()) for i in ids})), \
            patch.object(handler, "clear_brand_fit_cache", clear), \
            patch("services.recompute.run_stages", kw.pop("stages", AsyncMock())), \
            patch("services.jobs.recompute_job.enqueue_recompute", recompute), \
            patch("services.acp_shared.place_cards.relink_tour_place_cards", AsyncMock(return_value={})), \
            patch("services.places.enqueue.after_atomize", AsyncMock(return_value={"place_extract_job": "p1"})):
        return await handler._a3_atomize_chain(TOUR, {}, "Vietnam", VERSION, **kw), clear, recompute


@pytest.mark.asyncio
async def test_a_repeat_covers_the_segments_the_first_attempt_already_moved():
    """Attempt 1 moved the atoms out of seg_old and then failed; attempt 2 no longer sees seg_old on the tour."""
    out, clear, recompute = await _chain([["seg_new"], ["seg_new"]], redo_segment_ids=["seg_old"])
    assert recompute.call_args.kwargs["segment_ids"] == ["seg_new", "seg_old"]
    assert clear.call_args.args[1] == ["seg_old"]                # seg_new did not change in this attempt
    assert out["segment_score_route"] == "ok" and steps.REDO_SEGMENTS not in out


@pytest.mark.asyncio
async def test_a_failed_segment_step_says_which_segments_to_repeat():
    out, _clear, recompute = await _chain([["seg_a"], ["seg_a"]], stages=AsyncMock(side_effect=RuntimeError("lock")))
    assert steps.failed_steps(out) == ["segment_score_route"] and out[steps.REDO_SEGMENTS] == ["seg_a"]
    recompute.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("status,queued", [("ok", True), ("refused_no_live_sources", False)])
async def test_a_new_graph_queues_the_photo_recheck_and_the_purge(status, queued):
    ctx = MagicMock(payload={}, job_id="j1", progress=AsyncMock())
    with patch.object(tour_graph_job, "build_tour_graph", AsyncMock(return_value={"status": status})), \
            patch.object(tour_graph_job, "enqueue_after_places", AsyncMock(return_value="r1")) as recheck, \
            patch.object(tour_graph_job, "enqueue_catalog_text", AsyncMock(return_value="p1")) as purge:
        out = await tour_graph_job.run(ctx)
    assert (recheck.await_count, purge.await_count) == ((1, 1) if queued else (0, 0))
    assert out.get("photo_recheck_job") == ("r1" if queued else None)


@pytest.mark.asyncio
async def test_the_catalogue_purge_is_best_effort_and_its_reason_is_checked():
    db = MagicMock(fetchval=AsyncMock(side_effect=OSError("down")))
    assert await tripplanner_purge_job.enqueue_catalog_text(db, reason="graph_built") is None
    assert await tripplanner_purge_job.enqueue_catalog_text(db, reason="because") is None
    assert db.fetchval.await_count == 1
    assert tripplanner_purge_job.CATALOG_TEXT_WIRE["reason"] in tripplanner_purge_job.TENANT_TEXT_REASONS
