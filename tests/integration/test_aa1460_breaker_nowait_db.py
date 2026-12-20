"""AA-1460 (C4.3 W52) — on a real Postgres, a breaker transition never waits for another task's row lock on
shared.llm_provider_health: while one connection holds the row (FOR UPDATE), apply_transition on another connection is
refused at once with SQLSTATE 55P03 (which breaker_pending.lock_busy recognises) and writes nothing; once the lock is
released the same transition writes. Before, the second task waited (281 ms mean, 6 s max in W52)."""
import asyncio
import os
import sys
import time
from datetime import datetime, timezone

import asyncpg
import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402
from shared.llm_client import breaker  # noqa: E402

T0 = datetime(2026, 12, 20, 12, tzinfo=timezone.utc)


async def _connect():
    return await asyncpg.connect(host=DB_HOST, port=DB_PORT, database=DB_NAME, user=DB_USER, password=DB_PASS)


async def _key(conn):
    row = await conn.fetchrow(
        "SELECT c.connection_key, m.model_key FROM shared.llm_provider_connection c, shared.llm_model_catalog m "
        "ORDER BY c.connection_key, m.model_key LIMIT 1")
    if row is None:
        pytest.skip("no connection / catalog seed in this DB")
    return row["connection_key"], row["model_key"]


@pytest.mark.integration
def test_a_locked_row_refuses_the_transition_at_once():
    async def go():
        holder, other = await _connect(), await _connect()
        try:
            key = await _key(holder)
            await holder.execute(breaker._ENSURE_SQL, *key)
            fail = lambda h: breaker.after_failure(h, "throttled", "zz1460", T0)  # noqa: E731
            before_row = await holder.fetchrow("SELECT consecutive_failures AS n FROM shared.llm_provider_health "
                                               "WHERE connection_key = $1 AND model_key = $2", *key)
            tx = holder.transaction()
            await tx.start()
            await holder.execute("SELECT 1 FROM shared.llm_provider_health WHERE connection_key = $1 "
                                 "AND model_key = $2 FOR UPDATE", *key)
            started = time.monotonic()
            with pytest.raises(asyncpg.exceptions.LockNotAvailableError) as refused:
                await breaker.apply_transition(other, key, fail)
            assert time.monotonic() - started < 1.0                      # no lock wait
            assert breaker.bp.lock_busy(refused.value)
            await tx.rollback()
            _, after = await breaker.apply_transition(other, key, fail)  # the lock is free: it writes
            row = await holder.fetchrow("SELECT consecutive_failures AS n FROM shared.llm_provider_health "
                                        "WHERE connection_key = $1 AND model_key = $2", *key)
            assert row["n"] == after.consecutive_failures == before_row["n"] + 1
        finally:
            await holder.execute("DELETE FROM shared.llm_provider_health WHERE last_error LIKE '%zz1460%'")
            await holder.close()
            await other.close()
    asyncio.run(go())
