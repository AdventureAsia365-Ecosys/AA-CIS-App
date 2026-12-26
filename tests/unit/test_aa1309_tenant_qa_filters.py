"""AA-1309 — one filter bar, one meaning: the WHERE clauses of the Tenant content QA reads."""
import os
import sys
import uuid
from datetime import date, datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from api.core import role_tabs
from api.routers import admin_a4
from api.services import tenant_qa_filters as f

SECRET = "aa1309-unit-secret"


@pytest.fixture(autouse=True)
def _admin(monkeypatch):
    monkeypatch.setattr("api.routers.admin.ADMIN_SECRET", SECRET)


def test_an_empty_filter_is_no_condition():
    assert f.piece_filters(None, "", None, None, "") == ("true", [])
    assert f.Where().eq("a", None).days("b", None, "").sql == "true"


def test_values_are_bound_never_written_into_the_sql():
    sql, params = f.piece_filters("t'1", "x'; --", "held", "F2", "50%", published="no",
                                  date_from="2026-12-01", date_to=date(2026, 12, 2))
    assert params == ["t'1", "x'; --", "held", "F2", "%50%%", date(2026, 12, 1), date(2026, 12, 2)]
    assert "'; --" not in sql and "NOT EXISTS (SELECT 1 FROM acp_shared.publish_log" in sql
    assert "$7::date + interval '1 day'" in sql


def test_a_day_that_is_not_one_is_refused():
    with pytest.raises(HTTPException) as e:
        f.as_day("last week", "date_from")
    assert e.value.status_code == 422


def test_statistics_use_the_chosen_days_else_the_last_days():
    first_day = datetime.now(timezone.utc).date() - timedelta(days=30)
    sql, params, day = f.stats_window(30, None, None, None)
    assert params == [first_day] and day == first_day
    assert sql in f.piece_filters(None, None, None, None, None, date_from=first_day)[0]   # the list's own condition
    assert f.stats_window(30, "t1", date(2026, 12, 1), None)[1:] == ([date(2026, 12, 1), "t1"], date(2026, 12, 1))
    assert f.stats_window(30, None, None, date(2026, 12, 2))[1:] == ([date(2026, 12, 2)], None)


@pytest.mark.asyncio
async def test_review_log_takes_the_tenant_and_the_day_range():
    conn = AsyncMock()
    conn.fetch.return_value = []
    ctx = MagicMock()
    ctx.__aenter__ = AsyncMock(return_value=conn)
    ctx.__aexit__ = AsyncMock(return_value=False)
    req = MagicMock()
    req.app.state.pool.acquire.return_value = ctx
    tenant = str(uuid.uuid4())
    await admin_a4.get_review_log(req, tenant_id=tenant, limit=100, x_admin_secret=SECRET,
                                  date_from=date(2026, 12, 1), date_to=date(2026, 12, 2))
    sql, *params = conn.fetch.call_args.args
    assert "rq.tenant_tour_version_id IS NOT NULL" in sql
    assert params == [tenant, date(2026, 12, 1), date(2026, 12, 2), 100]


def test_a_stored_list_with_the_retired_trace_tab_keeps_its_other_tabs():
    stored = {"content": ["review", "tenant-qa/trace", "tenant-qa/quality"]}
    assert role_tabs.value_problem(stored) is None
    assert role_tabs.clean(stored) == {"content": ["review", "tenant-qa/quality"]}
    assert "tenant-qa/trace" not in role_tabs.TABS
    assert role_tabs.value_problem({"content": ["tenant-qa/nothing"]}) is not None
