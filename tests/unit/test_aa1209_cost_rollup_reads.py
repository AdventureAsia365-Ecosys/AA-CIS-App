"""AA-1209 (S308, C4.3 W50 finding 2) — the closed-day rollup writer, its hook in the scheduled ai_usage_rollup run and
the read planner of api/services/llm_cost_split.py (no DB). The statements' DB behaviour (parity with raw-only reads,
the rollup's sums, the 17/09 shape, buffers with an empty and a current rollup) is in
tests/integration/test_aa1209_cost_rollup_reads_db.py."""
import re
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from api.routers.admin_llm_ops import _TREE_SQL
from api.services import llm_cost_split as split
from services.retention import rollups
from shared import settings
from shared.llm_client.call_log import OK_RATE_KEYS

UTC = timezone.utc


def _columns(sql: str) -> list[str]:
    head = sql.split("SELECT", 1)[0]
    return [c.strip() for c in head.split("(", 1)[1].rsplit(")", 1)[0].split(",")]


# ── the writer's statements ───────────────────────────────────────────────────────────────────────────────────────

def test_v3_writes_every_v2_column_and_the_tree_columns():
    v2, v3 = _columns(rollups.LLM_DAILY_INSERT_V2_SQL), _columns(rollups.LLM_DAILY_INSERT_V3_SQL)
    assert v3 == v2 + list(rollups.TREE_COLUMNS)
    for sql in (rollups.LLM_DAILY_INSERT_V3_SQL, rollups.LLM_DAILY_CLOSED_DAYS_SQL, rollups.LLM_DAILY_DAY_SQL):
        assert _columns(sql) == v3
        assert "WHERE d.day = (l.created_at AT TIME ZONE 'UTC')::date" in sql      # NOT EXISTS per day
        assert sql.rstrip().endswith("ON CONFLICT ON CONSTRAINT llm_call_daily_key DO NOTHING")
        assert "GROUP BY 1, 2, 3, 4, 5, 6, 7, 8, 9" in sql


def test_closed_days_statement_is_bounded_below_by_the_newest_rolled_day():
    sql = rollups.LLM_DAILY_CLOSED_DAYS_SQL
    assert "WHERE l.created_at < $1\n       AND l.created_at >= coalesce((SELECT (max(r.day) + 1)::timestamp" in sql
    assert "'-infinity'::timestamptz" in sql
    assert "WHERE l.created_at >= $1 AND l.created_at < $2" in rollups.LLM_DAILY_DAY_SQL


def test_the_tree_ok_keys_are_the_ledgers_ok_rate_keys():
    for fragment in (rollups.TREE_OK_SQL, rollups.TREE_OK_ELIGIBLE_SQL):
        keys = set(re.findall(r"quality_signal(?:->>| \? )'(\w+)'", fragment))
        assert keys == set(OK_RATE_KEYS), fragment
    # the raw tree reads the same fragments' keys (the rollup and the raw branch must count alike)
    assert set(re.findall(r"quality_signal \? '(\w+)'", _TREE_SQL)) == set(OK_RATE_KEYS)


def test_tree_number_sql_takes_identifiers_only():
    assert "atoms_extracted" in rollups.tree_number_sql("atoms_extracted")
    for bad in ("x'; drop", "a b", "a-b"):
        with pytest.raises(ValueError):
            rollups.tree_number_sql(bad)


def test_closed_day_cutoff():
    assert rollups.closed_day_cutoff(datetime(2026, 12, 7, 5, 59, tzinfo=UTC)) == datetime(2026, 12, 6, tzinfo=UTC)
    assert rollups.closed_day_cutoff(datetime(2026, 12, 7, 6, 0, tzinfo=UTC)) == datetime(2026, 12, 7, tzinfo=UTC)
    ict = timezone(timedelta(hours=7))
    assert rollups.closed_day_cutoff(datetime(2026, 12, 7, 12, 0, tzinfo=ict)) == datetime(2026, 12, 6, tzinfo=UTC)


def test_recheck_stays_inside_every_window_that_deletes_raw_rows():
    """A re-checked day must still have all its raw rows, or the re-check would read a short day as stale."""
    from services.jobs import retention_job

    floor = settings.definition("cis.retention.llm_call_log_days").min_value
    assert floor is not None and rollups.RECHECK_DAYS + 2 < floor
    assert rollups.RECHECK_DAYS + 2 < retention_job.OVERRIDE_MIN_AGE_DAYS


# ── the job hook ──────────────────────────────────────────────────────────────────────────────────────────────────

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
    roll = AsyncMock(return_value={"llm_daily_rows": 42, "llm_daily_rerolled": [], "llm_daily_short_days": 0})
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


# ── the read planner ──────────────────────────────────────────────────────────────────────────────────────────────

def _d(n: int) -> date:
    return date(2026, 11, 1) + timedelta(days=n)


def _t(n: int, h: int = 0) -> datetime:
    return datetime.combine(_d(n), datetime.min.time(), tzinfo=UTC) + timedelta(hours=h)


def test_full_days():
    assert split.full_days(_t(0), _t(3)) == (_d(0), _d(3))
    assert split.full_days(_t(0, 5), _t(3, 5)) == (_d(1), _d(3))         # partial first day is not whole
    assert split.full_days(None, None) == (split.MIN_DAY, split.MAX_DAY)
    ict = timezone(timedelta(hours=7))
    assert split.full_days(datetime(2026, 11, 2, 7, tzinfo=ict), None)[0] == _d(1)   # = 02/11 00:00 UTC


def test_nothing_rolled_is_the_raw_only_statement():
    assert split.plan([], None, None, _t(0), _t(30)) is None


def test_current_rollup_reads_the_edges_raw_through_ranges():
    rolled = [_d(i) for i in range(1, 29)]                    # 02/11 .. 29/11, today 30/11
    p = split.plan(rolled, _t(0, 13), _t(29, 8), _t(0), _t(29, 8))
    assert not p.scan and (p.rolled_from, p.rolled_to) == (_d(1), _d(28))
    assert list(zip(p.raw_lo, p.raw_hi)) == [(_t(0, 13), _t(1)), (_t(29), _t(29, 8))]


def test_a_hole_is_a_raw_range():
    rolled = [_d(i) for i in range(1, 29) if i not in (10, 11)]
    p = split.plan(rolled, None, None, _t(0), _t(29, 8))
    assert (p.raw_lo[-1], p.raw_hi[-1]) == (_t(10), _t(12))


def test_a_rollup_covering_little_scans_the_rest_in_one_pass():
    """The 17/09 shape before the first closed-day roll: one old rolled day, months of raw rows after it."""
    p = split.plan([_d(0)], None, None, _t(0, 7), _t(80, 10))
    assert p.scan and p.raw_lo == () and (p.span_lo, p.span_hi) == (_t(0), _t(1))
    # raw ranges outside the span count only the ledger time that holds rows
    p = split.plan([_d(5)], None, None, _t(3), _t(7))
    assert not p.scan and list(zip(p.raw_lo, p.raw_hi)) == [(split.MIN_TS, _t(5)), (_t(6), split.MAX_TS)]
    assert split.RAW_RANGE_MAX == timedelta(days=4)


def test_placeholders_follow_the_readers_own():
    assert split.placeholders(3, scan=False) == {"rf": "$3", "rt": "$4", "lo": "$5", "hi": "$6"}
    assert split.placeholders(1, scan=True)["b"] == "$8"
