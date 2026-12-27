"""AA-1305 follow-up (S325): a tour rewrite always runs as a job. POST /admin/run-tour, which ran the paid S1 engine inside
the request (no job row, so no "already being rewritten" refusal and no person on its spend), is gone.

1. The app answers 404 / 405 for it and the staff policy does not know it; the job routes are still served.
2. What the removed route refused stays refused before any paid call: a tour a person locked (its job skips it).
The hold for approval and the daily limit of the job route: test_aa1393_*, test_aa1410_*, test_aa1429_*.

No DB, no model call; invented ids only."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.testclient import TestClient

from api.core.staff_authz import POLICY
from api.main import app
from services.content_generation import human_lock
from services.jobs import s1_rewrite_job

TOUR = "71305000-0000-4000-8000-000000000001"


def test_the_synchronous_route_is_gone():
    engine = AsyncMock()
    with patch("api.routers.admin.verify_admin_secret", lambda _s: None), \
            patch("api.routers.admin_pipeline._execute_run_tour", engine):
        res = TestClient(app).post("/admin/run-tour", headers={"X-Admin-Secret": "zz"},
                                   json={"tour_id": TOUR, "batch_id": "b-1305", "tenant_id": "aa_internal"})
    assert res.status_code in (404, 405)
    engine.assert_not_called()
    assert "/admin/run-tour" not in app.openapi()["paths"]


def test_no_staff_policy_names_it_and_the_job_routes_stay():
    assert not [k for k in POLICY if k[1] == "/admin/run-tour"]
    assert {("POST", "/admin/run-tour-async"), ("POST", "/admin/s1/runs")} <= set(POLICY)
    assert {"/admin/run-tour-async", "/admin/s1/runs"} <= set(app.openapi()["paths"])


def test_the_job_of_a_locked_tour_never_reaches_the_engine(monkeypatch):
    """The removed route answered 409 human_locked; the job route queues, and the job skips before any paid call."""
    async def locked(_conn, _tour_id):
        return {"locked": True, "by": "admin:zz", "at": None, "reason": "zz edit"}

    monkeypatch.setattr(human_lock, "lock_of", locked)
    pool = MagicMock()
    pool.acquire.return_value.__aenter__ = AsyncMock(return_value=MagicMock())
    pool.acquire.return_value.__aexit__ = AsyncMock(return_value=False)
    ctx = SimpleNamespace(pool=pool, job_id="job-zz", progress=AsyncMock(), job=SimpleNamespace(progress={}),
                          payload={"tour_id": TOUR, "batch_id": "b-1305", "tenant_id": "aa_internal"})
    run = AsyncMock()
    with patch("api.routers.admin_pipeline._run_tour_safe", run), \
            patch("api.routers.admin_pipeline._execute_run_tour", run):
        out = asyncio.run(s1_rewrite_job.run(ctx))
    assert out["skipped"] is True and out["reason"] == "human_locked"
    run.assert_not_called()
