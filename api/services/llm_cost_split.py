"""AA-1209 (S308, C4.3 W50 finding 2) — read LLM spend over a time window from the daily rollup where it can, and
from the raw ledger elsewhere, never slower than reading the raw ledger alone.

The rule every reader shares (services/retention/rollups.py): a UTC day with any row in ``shared.llm_call_daily`` is
"rolled", and its rollup rows are the whole day (even after the retention job deleted some of its raw rows). A reader
takes a rolled day from the rollup only when the day lies wholly inside its window; everything else (today, yesterday
until the closed-day roll, the window's partial first and last day, a closed day nobody rolled) comes from
``shared.llm_call_log``.

How a reader runs (``plan`` decides, pure; ``load`` asks the database):
  1. ``ROLLED_DAYS_SQL`` lists the rolled days wholly inside the window (a loose index scan of ``llm_call_daily_key``:
     one index probe per rolled day) and the ledger's first and last ``created_at`` (index endpoints).
  2. No rolled day: ``None``. The reader runs its old raw-only statement, verbatim. This is the "rollup empty" case
     (before the first closed-day roll after a deploy, or with ``AI_USAGE_ROLLUP=off``): the same plan and the same
     cost as before, which is what S307's per-day reader got wrong (118 → 300 ms on Dev: one index range per day reads
     the heap row by row, where the old statement read it in order).
  3. Otherwise the rollup rows of the days from the first to the last rolled day, plus the raw rows of the ranges
     around and between them (``raw_lo`` / ``raw_hi``, one index range each). When the raw ranges outside the rolled
     span are long (more than ``RAW_RANGE_MAX`` of ledger time: the rollup covers little of the window), ``scan`` is
     set and the reader instead reads the window's raw rows in one pass that skips the rolled span (the old
     statement's plan with one more filter), and only the gaps inside the span as ranges.

Run the plan and the read in one REPEATABLE READ snapshot (``snapshot``) so a day rolled, or raw rows deleted, between
the two cannot be counted twice or lost.
"""
from __future__ import annotations

from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Optional

UTC = timezone.utc
MIN_TS = datetime(1, 1, 1, tzinfo=UTC)       # stands for "no lower bound" (an all-time sum)
MAX_TS = datetime(9999, 12, 31, tzinfo=UTC)  # stands for "no upper bound"
MIN_DAY = date(1, 1, 1)
MAX_DAY = date(9999, 12, 31)
# Above this much ledger time in the raw ranges outside the rolled span, one ordered pass beats an index range (the old
# raw-only plans read the heap in order; an index range fetches it row by row). With the closed-day roll current, a
# window's raw ranges are its partial first day, yesterday until 06:00 UTC and today: under 3 days.
RAW_RANGE_MAX = timedelta(days=4)  # technical-constant: plan-shape switch point, not a policy value

ROLLED_DAYS_SQL = """
    WITH RECURSIVE r(day) AS (
        (SELECT d.day FROM shared.llm_call_daily d WHERE d.day >= $1 AND d.day < $2 ORDER BY d.day LIMIT 1)
        UNION ALL
        SELECT (SELECT d.day FROM shared.llm_call_daily d WHERE d.day > r.day AND d.day < $2 ORDER BY d.day LIMIT 1)
          FROM r
         WHERE r.day IS NOT NULL
    )
    SELECT coalesce((SELECT array_agg(day ORDER BY day) FROM r WHERE day IS NOT NULL), '{}'::date[]) AS days,
           (SELECT min(l.created_at) FROM shared.llm_call_log l) AS first_at,
           (SELECT max(l.created_at) FROM shared.llm_call_log l) AS last_at
"""


@dataclass(frozen=True)
class Split:
    rolled_from: date                 # first rolled day wholly inside the window
    rolled_to: date                   # last one (inclusive); a day between them without rollup rows is in raw_*
    raw_lo: tuple[datetime, ...]      # raw ranges [raw_lo[i], raw_hi[i]) read through an index
    raw_hi: tuple[datetime, ...]
    scan: bool                        # also read [since, until) minus [span_lo, span_hi) in one pass
    since: datetime
    until: datetime
    span_lo: datetime                 # midnight of rolled_from
    span_hi: datetime                 # midnight after rolled_to

    def range_args(self) -> tuple:
        return (self.rolled_from, self.rolled_to, list(self.raw_lo), list(self.raw_hi))

    def scan_args(self) -> tuple:
        return self.range_args() + (self.since, self.until, self.span_lo, self.span_hi)


def _utc(t: datetime) -> datetime:
    return t.astimezone(UTC) if t.tzinfo else t.replace(tzinfo=UTC)


def day_start(d: date) -> datetime:
    return datetime.combine(d, time.min, tzinfo=UTC)


def full_days(since: Optional[datetime], until: Optional[datetime]) -> tuple[date, date]:
    """[first, end) of the UTC days wholly inside [since, until). Pure."""
    if since is None:
        lo = MIN_DAY
    else:
        s = _utc(since)
        lo = s.date() if s == day_start(s.date()) else s.date() + timedelta(days=1)
    hi = MAX_DAY if until is None else _utc(until).date()
    return lo, hi


def plan(rolled: list[date], since: Optional[datetime], until: Optional[datetime],
         first_at: Optional[datetime], last_at: Optional[datetime]) -> Optional[Split]:
    """The read plan for [since, until) (None = unbounded) given the rolled days wholly inside it (sorted). None when
    nothing is rolled: the caller runs its raw-only statement. Pure, unit-tested."""
    if not rolled:
        return None
    s = MIN_TS if since is None else _utc(since)
    u = MAX_TS if until is None else _utc(until)
    a, b = rolled[0], rolled[-1]
    span_lo, span_hi = day_start(a), day_start(b + timedelta(days=1))
    outside = [(lo, hi) for lo, hi in ((s, span_lo), (span_hi, u)) if lo < hi]
    gaps = [(day_start(x + timedelta(days=1)), day_start(y))
            for x, y in zip(rolled, rolled[1:]) if y > x + timedelta(days=1)]
    # Ledger time the outside ranges really hold: nothing before the first raw row or after the last one.
    held = timedelta(0)
    if first_at is not None and last_at is not None:
        floor, ceil = _utc(first_at), _utc(last_at)
        held = sum((max(timedelta(0), min(hi, ceil) - max(lo, floor)) for lo, hi in outside), timedelta(0))
    scan = held > RAW_RANGE_MAX
    ranges = gaps if scan else outside + gaps
    return Split(rolled_from=a, rolled_to=b, raw_lo=tuple(r[0] for r in ranges), raw_hi=tuple(r[1] for r in ranges),
                 scan=scan, since=s, until=u, span_lo=span_lo, span_hi=span_hi)


async def load(conn, since: Optional[datetime], until: Optional[datetime]) -> Optional[Split]:
    lo, hi = full_days(since, until)
    if lo >= hi:
        return None
    row = await conn.fetchrow(ROLLED_DAYS_SQL, lo, hi)
    return plan(list(row["days"] or []), since, until, row["first_at"], row["last_at"])


@asynccontextmanager
async def snapshot(conn):
    """One read-only REPEATABLE READ transaction for the plan and the read (a no-op inside a caller's transaction)."""
    if conn.is_in_transaction():
        yield conn
        return
    async with conn.transaction(isolation="repeatable_read", readonly=True):
        yield conn


def placeholders(first: int, scan: bool) -> dict[str, str]:
    """The $n of the split parameters when the reader's own ones are $1 .. $(first - 1)."""
    names = ["rf", "rt", "lo", "hi"] + (["s", "u", "a", "b"] if scan else [])
    return {n: f"${first + i}" for i, n in enumerate(names)}
