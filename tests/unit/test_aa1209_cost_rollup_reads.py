"""AA-1209 (S307, C4.3 W50 finding 2) — the closed-day rollup writer and its hook in the scheduled ai_usage_rollup run
(no DB). The statements' DB behaviour (parity with the reads they replace, the rollup's sums, the plans) is in
tests/integration/test_aa1209_cost_rollup_reads_db.py; the SQL shapes of the Tenant 360 sums, the Jev spend and the
External Spend tree are pinned in test_aa702_admin_audit_fixes.py and test_s299_jev_spend_ops_sample.py."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from services.retention import rollups

UTC = timezone.utc


def test_closed_days_statement_is_the_v2_rollup_with_a_lower_bound():
    sql = rollups.LLM_DAILY_CLOSED_DAYS_SQL
    assert sql != rollups.LLM_DAILY_INSERT_V2_SQL
    assert sql.replace(rollups._CLOSED_LOWER, "", 1) == rollups.LLM_DAILY_INSERT_V2_SQL
    assert "WHERE l.created_at < $1\n       AND l.created_at >= coalesce((SELECT (max(r.day) + 1)" in sql
    assert "'-infinity'::timestamptz" in sql and "ON CONFLICT ON CONSTRAINT llm_call_daily_key DO NOTHING" in sql


def test_closed_day_cutoff():
    assert rollups.closed_day_cutoff(datetime(2026, 12, 7, 5, 59, tzinfo=UTC)) == datetime(2026, 12, 6, tzinfo=UTC)
    assert rollups.closed_day_cutoff(datetime(2026, 12, 7, 6, 0, tzinfo=UTC)) == datetime(2026, 12, 7, tzinfo=UTC)
    ict = timezone(timedelta(hours=7))
    assert rollups.closed_day_cutoff(datetime(2026, 12, 7, 12, 0, tzinfo=ict)) == datetime(2026, 12, 6, tzinfo=UTC)


def _ctx(mode: str):
    out = {}
    ctx = SimpleNamespace(pool=object(), payload={"mode": mode, "from": "2026-12-06T00:00:00Z",
                                                  "to": "2026-12-06T02:00:00Z"},
                          set_result=lambda r: out.update(r), progress=AsyncMock())
    return ctx, out


@pytest.mark.asyncio
async def test_schedule_run_rolls_closed_days_and_never_fails_on_them(monkeypatch):
    from services.jobs import ai_usage_rollup_job as job

    monkeypatch.setattr(job.ur, "roll_hours", AsyncMock(return_value={"hours": 6, "rows_written": 3}))
    monkeypatch.setattr(job.ur, "clamp_range", lambda a, b, now=None: (a, b))
    roll = AsyncMock(return_value=42)
    monkeypatch.setattr(job.rollups, "roll_closed_days", roll)
    ctx, out = _ctx("schedule")
    await job.run(ctx)
    assert out["llm_daily_rows"] == 42 and "llm_daily_error" not in out and out["rows_written"] == 3
    assert roll.await_count == 1 and roll.await_args.args[0] is ctx.pool

    roll.side_effect = RuntimeError("statement timeout")
    ctx, out = _ctx("schedule")
    await job.run(ctx)
    assert out["llm_daily_rows"] == 0 and out["llm_daily_error"] == "RuntimeError: statement timeout"
    assert out["rows_written"] == 3

    roll.reset_mock()
    for mode in ("manual", "backfill"):
        ctx, out = _ctx(mode)
        await job.run(ctx)
        assert "llm_daily_rows" not in out
    assert roll.await_count == 0
