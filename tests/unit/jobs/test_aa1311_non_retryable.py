"""AA-1311: the job reads say whether a failed job ended on a NonRetryable error, so the pages offer no Retry for it.

The runner stores only the error text; these tests write it with the runner's own worker.failure_outcome and read the
class back, so a change of that format fails here. The retry route and the runner's retry rule are not touched.
"""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from api.routers import admin_job_runner as router
from services.jobs.retention_job import RollupIncomplete
from shared.jobs import queue
from shared.jobs.registry import NonRetryable, OutputFailed, Refused, failed_non_retryable
from shared.jobs.worker import failure_outcome
from shared.llm_client.errors import LLMAccessDenied


@pytest.mark.parametrize("exc", [
    NonRetryable("payload needs example_id"), NonRetryable(""), RollupIncomplete("2 day(s) missing"),
    OutputFailed("t9_piece_failed", "TimeoutError: example"), OutputFailed("t9_piece_failed"),
    Refused("slug_taken", "example is taken"),
])
def test_a_non_retryable_end_is_read_back_from_its_error(exc):
    error, retryable, _ = failure_outcome(exc)
    assert retryable is False
    assert failed_non_retryable("failed", error) is True


@pytest.mark.parametrize("exc", [
    ValueError("example"), TimeoutError(), KeyError("slug_taken: example"),
    RuntimeError("NonRetryable: only in the message"),
    LLMAccessDenied("llm_access_denied: every example model refused"),
])
def test_any_other_end_is_not(exc):
    error, _, _ = failure_outcome(exc)
    assert failed_non_retryable("failed", error) is False


@pytest.mark.parametrize("error", [
    None, "", "lease expired (worker stopped); no attempts left", "stopped mid-run 3 times (the worker process keeps "
    "stopping while this job runs)", "rescheduled 600 times without finishing", "gaierror: [Errno -2] example",
])
def test_the_runners_own_texts_are_not(error):
    assert failed_non_retryable("failed", error) is False


@pytest.mark.parametrize("status", ["queued", "running", "stopped_budget", "cancelled", "succeeded"])
def test_only_a_failed_job_counts(status):
    assert failed_non_retryable(status, "NonRetryable: example") is False


def _row(status: str, error):
    return {"id": "j-1", "kind": "example_kind", "status": status, "error": error, "payload": None}


@pytest.mark.asyncio
async def test_the_list_and_the_single_read_carry_the_field(monkeypatch):
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(pool=object())), headers={})
    rows = [_row("failed", "NonRetryable: example"), _row("failed", "ValueError: example"), _row("queued", None)]
    monkeypatch.setattr(queue, "list_jobs", AsyncMock(return_value=rows))
    monkeypatch.setattr(queue, "count_jobs", AsyncMock(return_value=3))
    monkeypatch.setattr(queue, "get", AsyncMock(return_value=_row("failed", "NonRetryable: example")))
    monkeypatch.setattr(queue, "domain_links", AsyncMock(return_value=None))
    got = await router.list_jobs(request, status=None, limit=50, page=1, page_size=None, sort="created_at",
                                 sort_dir="desc", tour_id=None, since=None, until=None, created_by=None, q=None,
                                 reason=None, fields="summary")
    assert [j["non_retryable"] for j in got["jobs"]] == [True, False, False]
    assert (await router.get_job("j-1", request))["non_retryable"] is True
