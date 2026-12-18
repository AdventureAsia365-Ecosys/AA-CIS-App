"""Sentry AA-CIS-API-1R: GET /admin/review-queue?status=escalated reached Postgres and answered 500
(``invalid input value for enum review_status_enum``). Unknown filter values are a 422 before any SQL runs."""
import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException

from api.routers import admin_pipeline as ap
from api.routers.admin_pipeline import review as rv


def _request():
    conn = MagicMock()
    conn.fetch = AsyncMock(side_effect=[[], []])
    conn.fetchval = AsyncMock(side_effect=[0, None])
    tabs = {"fix": 0, "ready": 0, "policy": 0}   # AA-1302: the tab counts (any other fetchrow: no row)
    conn.fetchrow = AsyncMock(side_effect=lambda sql, *_a: tabs if " AS fix" in sql else None)
    cm = MagicMock()
    cm.__aenter__ = AsyncMock(return_value=conn)
    cm.__aexit__ = AsyncMock(return_value=False)
    request = MagicMock()
    request.app.state.pool.acquire = MagicMock(return_value=cm)
    return request, conn


def _call(**query):
    request, conn = _request()
    with patch.object(ap, "verify_admin_secret", lambda _s: None):
        out = asyncio.run(ap.admin_review_queue(request, x_admin_secret="x", **query))
    return out, conn


@pytest.mark.parametrize("query, field", [
    ({"status": "escalated"}, "status"),
    ({"status": "PENDING"}, "status"),
    ({"score": "terrible"}, "score"),
    ({"policy": "unknown_policy"}, "policy"),
])
def test_unknown_filter_value_is_422_and_runs_no_sql(query, field):
    request, conn = _request()
    with patch.object(ap, "verify_admin_secret", lambda _s: None), pytest.raises(HTTPException) as err:
        asyncio.run(ap.admin_review_queue(request, x_admin_secret="x", **query))
    assert err.value.status_code == 422
    assert err.value.detail.startswith(f"{field} must be one of")
    conn.fetch.assert_not_called()
    request.app.state.pool.acquire.assert_not_called()


def test_status_filters_are_the_enum_values_plus_all():
    # public.review_status_enum (docs/architecture/db-schema-reference.md), plus "all" (no status filter).
    enum = {"pending", "approved", "rejected", "skipped", "superseded", "dismissed"}
    assert set(rv.REVIEW_STATUS_FILTERS) == enum | {"all"}


@pytest.mark.parametrize("status", ["pending", "approved", "rejected", "dismissed", "all"])
def test_known_status_still_lists(status):
    out, conn = _call(status=status)
    assert out["pagination"]["total"] == 0
    assert conn.fetch.call_count >= 1


@pytest.mark.parametrize("policy", [None, "all", "none", "elephant_riding"])
def test_known_policy_values_pass(policy):
    rv._check_review_queue_filters("pending", "all", policy)


def test_admin_page_filter_values_are_accepted():
    # The values the admin page sends (frontend/app/admin/review/page.tsx + frontend/lib/reviewPolicy.ts).
    for status in ("pending", "approved", "rejected", "all"):
        for score in ("all", "critical", "low", "ok"):
            rv._check_review_queue_filters(status, score, None)
