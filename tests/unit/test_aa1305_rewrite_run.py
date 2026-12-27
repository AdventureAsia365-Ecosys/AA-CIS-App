"""AA-1305: how the job rows of a tour rewrite run read on the page (pure), and its limits when settings do not answer."""
from datetime import datetime, timedelta, timezone

import pytest

from services.content_generation import s1_rewrite_run as run
from shared import settings
from shared.jobs import lanes

T0 = datetime(2026, 12, 27, 8, 0, tzinfo=timezone.utc)
ME = "admin:71305000-0000-4000-8000-0000000000a1"


def _row(status="queued", n=1, **over):
    started = None if status in ("queued", "cancelled") else T0 + timedelta(minutes=1)
    ended = T0 + timedelta(minutes=n + 1) if status not in ("queued", "running") else None
    return {"job_id": f"job-{n}", "run_id": "run-1", "tour_id": f"tour-{n}", "seo_mode": "standard", "status": status,
            "created_by": ME, "created_at": T0, "started_at": started, "finished_at": ended, "error": None,
            "stage": "generate", "retries": 0, "version_id": None, "quality_score": None, "outcome": None,
            "skipped": False, "name": f"Quenna Walk {n}", "country": "Vietnam", "started_by_name": "Lead", **over}


def _view(rows, *, actor=ME, any_run=False):
    return run.run_view(rows, "running", actor=actor, may_stop_any=any_run)


@pytest.mark.parametrize("row, status, failure", [
    (_row("queued"), "queued", None),
    (_row("queued", started_at=T0), "running", None),            # a deploy put it back in the queue: it goes on
    (_row("running"), "running", None),
    (_row("succeeded"), "done", None),
    (_row("succeeded", skipped=True), "skipped", None),
    (_row("cancelled"), "stopped", None),
    (_row("failed", error="run_tour failed after retries"), "failed", "error"),
    (_row("failed", error="llm_access_denied: account"), "failed", "ai_refused"),
    (_row("stopped_budget"), "failed", "budget"),
])
def test_what_a_job_row_reads_as(row, status, failure):
    [tour] = _view([row])["tours"]
    assert (tour["status"], tour["failure"]) == (status, failure)
    assert "error" not in tour                                   # the job's own text stays on the Jobs page


def test_a_long_tour_is_still_running_and_shows_its_stage():
    out = _view([_row("running", started_at=T0 - timedelta(hours=2), retries=1), _row("queued", 2)])
    assert out["active"] is True and out["finished_at"] is None
    assert (out["tours"][0]["stage"], out["tours"][0]["retrying"], out["tours"][1]["stage"]) == ("generate", True, None)


def test_the_run_ends_with_its_last_tour_and_only_waiting_tours_can_be_stopped():
    out = _view([_row("succeeded", 1), _row("failed", 2)])
    assert out["active"] is False and out["finished_at"] == (T0 + timedelta(minutes=3)).isoformat()
    assert out["can_stop"] is False
    waiting = [_row("running", 1), _row("queued", 2)]
    assert _view(waiting)["can_stop"] is True
    assert _view(waiting, actor="admin:other")["can_stop"] is False
    assert _view(waiting, actor="admin:other", any_run=True)["can_stop"] is True


def test_a_key_is_one_run_per_person():
    assert run.run_id_of(ME, "k") == run.run_id_of(ME, "k") != run.run_id_of("admin:other", "k")


def test_the_parallel_limit_is_the_setting_and_falls_back_to_three(monkeypatch):
    assert lanes.rewrite_run_parallel() == 3 == settings.definition(lanes.REWRITE_RUN_PARALLEL_KEY).default_value

    def broken(_key):
        raise RuntimeError("no snapshot")

    monkeypatch.setattr(settings, "get", broken)
    assert lanes.rewrite_run_parallel() == 3


def test_the_setting_never_promises_more_than_the_job_kind_runs():
    from shared.jobs.worker import load_kinds
    from shared.jobs.registry import get_kind
    load_kinds()
    assert settings.definition(lanes.REWRITE_RUN_PARALLEL_KEY).max_value == get_kind("s1_rewrite").concurrency
