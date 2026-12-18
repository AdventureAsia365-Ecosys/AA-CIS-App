"""AA-1302 — the Review Queue's three tabs (fix / ready / policy) and its "updating TripPlanner / Booking / agencies"
line (services/quality/review_tabs.py, GET /admin/review-queue?tab=, GET /admin/review-queue/sync)."""
import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from api.routers import admin_pipeline as ap
from services.quality import policy_review, review_tabs

T0 = datetime(2026, 12, 18, 3, 0, tzinfo=timezone.utc)


def test_tabs_are_disjoint_and_cover_every_row():
    policy = policy_review.row_is_policy_sql("rq")
    ready = review_tabs.ready_sql("rq")
    assert review_tabs.tab_sql("policy") == policy
    assert review_tabs.tab_sql("ready") == f"(NOT {policy} AND {ready})"
    assert review_tabs.tab_sql("fix") == f"(NOT {policy} AND NOT {ready})"
    assert review_tabs.tab_sql("all") is None and review_tabs.clauses("all") == []
    assert review_tabs.clauses("fix") == [review_tabs.tab_sql("fix")]


def test_ready_reads_the_pass_line_setting_and_the_newest_evaluation():
    with patch.object(review_tabs, "_approve_floor", lambda: 7.5):
        sql = review_tabs.ready_sql("rq")
    assert "rq.score_overall >= 7.5" in sql
    assert "tg.revalidate_passed IS TRUE" in sql                     # an edited version: its re-validation
    assert "max(tq2.evaluated_at)" in sql                            # the newest evaluation only
    assert "tq.brand_audit_status IS DISTINCT FROM 'manual_check'" in sql
    assert sql.startswith("COALESCE(") and sql.endswith(", false)")  # never NULL, so NOT ready is the rest


def test_counts_sql_counts_each_tab_under_the_given_filters():
    sql = review_tabs.counts_sql("rq.tenant_id = $1::uuid AND rt.country = $2")
    for tab in review_tabs.TABS:
        assert f"AS {tab}" in sql
    assert sql.endswith("WHERE rq.tenant_id = $1::uuid AND rt.country = $2")


@pytest.mark.parametrize("n,run_status,run_after,expected", [
    (0, None, False, "in_step"),
    (0, "failed", True, "in_step"),
    (3, None, False, "updating"),
    (3, "not_ready", True, "updating"),
    (3, "failed", False, "updating"),
    (3, "failed", True, "not_in_step"),
])
def test_sync_state(n, run_status, run_after, expected):
    run_at = T0 + timedelta(hours=1) if run_after else T0 - timedelta(hours=1)
    assert review_tabs.sync_state(n, T0 if n else None, run_status, run_at if run_status else None) == expected


def _conn(fetchrow):
    conn = MagicMock()
    conn.fetchrow = AsyncMock(side_effect=fetchrow)
    cm = MagicMock()
    cm.__aenter__ = AsyncMock(return_value=conn)
    cm.__aexit__ = AsyncMock(return_value=False)
    request = MagicMock()
    request.app.state.pool.acquire = MagicMock(return_value=cm)
    return request, conn


def test_sync_route_answers_the_line():
    row = {"n": 2, "since": T0, "run_status": "passed", "run_started_at": T0 - timedelta(hours=5)}
    request, conn = _conn(lambda *_a: row)
    with patch.object(ap, "verify_admin_secret", lambda _s: None):
        out = asyncio.run(ap.admin_review_queue_sync(request, x_admin_secret="x"))
    assert out == {"state": "updating", "published": 2, "since": T0.isoformat(),
                   "run": {"status": "passed", "started_at": (T0 - timedelta(hours=5)).isoformat()}}
    assert conn.fetchrow.call_args.args[1] == ap._REVIEW_TENANT_ID
    assert "rq.review_status = 'approved'" in conn.fetchrow.call_args.args[0]


def test_sync_without_check_tables_is_unknown():
    import asyncpg

    def boom(*_a):
        raise asyncpg.UndefinedTableError("no table")
    request, _conn_ = _conn(boom)
    with patch.object(ap, "verify_admin_secret", lambda _s: None):
        out = asyncio.run(ap.admin_review_queue_sync(request, x_admin_secret="x"))
    assert out["state"] == "unknown" and out["published"] == 0


def _queue(**query):
    conn = MagicMock()
    conn.fetch = AsyncMock(side_effect=[[], [{"country": "India", "n": 9, "policy_n": 2, "would_publish_n": 0}]])
    conn.fetchval = AsyncMock(side_effect=[4, None])
    tabs = {"fix": 4, "ready": 3, "policy": 2}
    conn.fetchrow = AsyncMock(side_effect=lambda sql, *_a: tabs if " AS fix" in sql else None)
    cm = MagicMock()
    cm.__aenter__ = AsyncMock(return_value=conn)
    cm.__aexit__ = AsyncMock(return_value=False)
    request = MagicMock()
    request.app.state.pool.acquire = MagicMock(return_value=cm)
    with patch.object(ap, "verify_admin_secret", lambda _s: None):
        return asyncio.run(ap.admin_review_queue(request, x_admin_secret="x", **query)), conn


def test_queue_tab_filters_rows_and_total_and_counts_every_tab_without_it():
    out, conn = _queue(tab="fix", country="India")
    fix = review_tabs.tab_sql("fix")
    rows_sql = conn.fetch.call_args_list[0].args[0]
    total_sql = conn.fetchval.call_args_list[0].args[0]
    count_sql, *count_args = conn.fetchrow.call_args_list[0].args
    assert fix in rows_sql and fix in total_sql
    assert fix not in count_sql.split(" FROM ", 1)[1]               # the counts ignore the tab itself
    assert "rt.country = $3" in count_sql and count_args[-1] == "India"   # and keep every other filter
    assert out["facets"]["tabs"] == {"fix": 4, "ready": 3, "policy": 2}


def test_queue_without_tab_lists_every_row():
    out, conn = _queue()
    rows_sql = conn.fetch.call_args_list[0].args[0]
    assert review_tabs.ready_sql("rq") not in rows_sql
    assert out["facets"]["tabs"]["policy"] == 2


def test_tab_values_are_a_closed_set():
    import typing
    hint = typing.get_type_hints(ap.admin_review_queue)["tab"]
    assert set(typing.get_args(hint)) == set(review_tabs.FILTERS)
