"""AA-1460 (C4.3 W52) — the breaker's row lock never waits (``FOR UPDATE NOWAIT``). In W52 the lock on
shared.llm_provider_health waited 281 ms on average and up to 6 s while many wave tasks recorded outcomes for one
deployment. Now a busy row (SQLSTATE 55P03) is not a DB failure (no back-off): the outcome is applied in process and
queued, and the next transition of the deployment (or the next snapshot reload) writes the queued outcomes first, in
order, so no failure is lost; a half-open probe claim on a busy row is declined and never queued, so exactly one call
probes. A fake row store stands in for the table."""
import asyncio
from datetime import timedelta

import pytest

from shared.llm_client import breaker, breaker_pending, connections
from shared.llm_client.breaker import Health, after_failure, state_of

pytestmark = pytest.mark.real_breaker

REAL_DB = breaker._db                 # captured at import, before conftest's autouse stub replaces it
KEY = ("acc-zz", "model-zz")
THROTTLED = RuntimeError("ThrottlingException: Too many requests, please wait before trying again.")


class Store:
    """shared.llm_provider_health in memory: apply_transition runs on it unless ``busy`` (another task's lock)."""

    def __init__(self):
        self.rows: dict = {}
        self.busy = False
        self.writes = 0

    def db(self, fn):
        if self.busy:
            raise breaker_pending.RowBusy("busy")
        return asyncio.run(fn(_Conn(self)))


class _Conn:
    def __init__(self, store: Store):
        self.store = store

    def transaction(self):
        class _Tx:
            async def __aenter__(self):
                return None

            async def __aexit__(self, *a):
                return False
        return _Tx()

    async def execute(self, sql, *args):
        if sql.startswith("INSERT"):
            self.store.rows.setdefault((args[0], args[1]), Health(args[0], args[1]))
        elif sql.startswith("UPDATE"):
            self.store.rows[(args[0], args[1])] = Health(*args)
            self.store.writes += 1

    async def fetchrow(self, sql, *args):
        assert sql.endswith("FOR UPDATE NOWAIT")
        h = self.store.rows[(args[0], args[1])]
        return {c: getattr(h, c) for c in breaker._COLUMNS}

    async def fetch(self, sql, *args):
        return [{c: getattr(h, c) for c in breaker._COLUMNS} for h in self.store.rows.values()]


@pytest.fixture
def store(monkeypatch):
    s = Store()
    monkeypatch.setattr(breaker, "_db", s.db)
    return s


def test_the_lock_never_waits():
    assert breaker._LOCK_SQL.endswith("FOR UPDATE NOWAIT")


def test_a_failure_on_a_busy_row_is_queued_and_written_by_the_next_transition(store):
    breaker.record_failure(*KEY, THROTTLED)
    assert store.rows[KEY].consecutive_failures == 1
    store.busy = True
    breaker.record_failure(*KEY, THROTTLED)          # another task holds the row: in process + queued, no wait
    assert store.rows[KEY].consecutive_failures == 1
    assert breaker._get(KEY).consecutive_failures == 2 and breaker._pending.count(KEY) == 1
    store.busy = False
    breaker.record_failure(*KEY, THROTTLED)          # writes the queued failure, then this one
    assert store.rows[KEY].consecutive_failures == 3
    assert breaker._pending.count(KEY) == 0
    assert breaker._get(KEY).consecutive_failures == 3


def test_queued_failures_still_open_the_circuit(store):
    rule = breaker.RULES["throttled"]
    store.busy = True
    for _ in range(rule.threshold):
        breaker.record_failure(*KEY, THROTTLED)
    assert breaker.is_open(*KEY)                     # the in-process copy opened at once
    store.busy = False
    breaker.record_success("other-conn", "model-zz")  # an unrelated write does not flush this deployment
    assert KEY not in store.rows
    breaker._flush_pending()
    row = store.rows[KEY]
    assert row.consecutive_failures == rule.threshold and row.circuit_open_until is not None


def test_a_probe_claim_on_a_busy_row_is_declined_and_not_queued(store, monkeypatch):
    now = breaker._now()
    half_open = Health(*KEY, last_error_class="throttled", consecutive_failures=5, open_streak=1,
                       circuit_open_until=now - timedelta(seconds=1), opened_at=now - timedelta(minutes=2))
    store.rows[KEY] = half_open
    with breaker._lock:
        breaker._rows[KEY] = half_open
    monkeypatch.setattr(breaker, "_ensure_loaded", lambda: None)
    store.busy = True
    assert breaker.admit(*KEY) is False              # someone else is changing the row: no second probe
    assert breaker._pending.count(KEY) == 0
    assert breaker._get(KEY).probe_until is None
    store.busy = False
    assert breaker.admit(*KEY) is True               # the one probe
    assert breaker.admit(*KEY) is False              # the lease is taken
    assert store.rows[KEY].probe_until is not None


def test_a_reload_writes_the_queued_outcomes_before_reading(store, monkeypatch):
    store.busy = True
    breaker.record_failure(*KEY, THROTTLED)
    store.busy = False
    monkeypatch.setattr(breaker, "_loaded_at", 0.0)
    breaker._ensure_loaded()
    assert store.rows[KEY].consecutive_failures == 1
    assert breaker._get(KEY).consecutive_failures == 1 and breaker._pending.count(KEY) == 0


def test_a_failed_write_keeps_the_queue_in_order(store, monkeypatch):
    store.busy = True
    breaker.record_failure(*KEY, THROTTLED)
    breaker.record_failure(*KEY, THROTTLED)
    store.busy = False

    def down(fn):
        raise ConnectionError("db down")
    monkeypatch.setattr(breaker, "_db", down)
    breaker._flush_pending()                         # DB down: nothing lost
    assert breaker._pending.count(KEY) == 2
    monkeypatch.setattr(breaker, "_db", store.db)
    breaker._flush_pending()
    assert store.rows[KEY].consecutive_failures == 2 and breaker._pending.count(KEY) == 0


def test_a_busy_row_is_not_a_db_failure(monkeypatch):
    """The real _db: SQLSTATE 55P03 becomes RowBusy and sets no back-off; any other error still backs off."""
    monkeypatch.setattr(breaker, "_db", REAL_DB)

    class LockNotAvailableError(Exception):
        sqlstate = breaker_pending.LOCK_NOT_AVAILABLE

    def busy(fn):
        raise LockNotAvailableError("could not obtain lock on row in relation \"llm_provider_health\"")
    monkeypatch.setattr(connections, "run_sync", busy)
    with pytest.raises(breaker_pending.RowBusy):
        breaker._db(lambda conn: None)
    assert breaker._db_down_until == 0.0
    before, after = breaker._transition(KEY, lambda cur: after_failure(cur, "throttled", "x", breaker._now()))
    assert after.consecutive_failures == 1 and breaker._pending.count(KEY) == 1 and breaker._db_down_until == 0.0
    assert state_of(after, breaker._now()) == breaker.CLOSED
