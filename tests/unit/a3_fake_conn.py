"""An asyncpg connection double for A3 atomize unit tests: AsyncMock plus what a write needs since AA-1428: a
transaction, the version the tour serves (None = no published row, so nothing is superseded) and the atoms staff
deleted. Every other read keeps the test's own `return_value`."""
from contextlib import asynccontextmanager
from unittest.mock import DEFAULT, AsyncMock, MagicMock


def atomize_conn(*, served=None, staff_deleted=()) -> AsyncMock:
    """``served``: a version id, or a callable asked on every check (a publish that lands while the run goes on)."""
    conn = AsyncMock()
    conn.fetch.return_value = []
    conn.fetchval.return_value = None

    @asynccontextmanager
    async def _transaction():
        yield

    async def _fetchval(sql, *args):
        if "gold_aa_internal.published_tours" in sql:
            return served() if callable(served) else served
        return DEFAULT

    async def _fetch(sql, *args):
        if "human_seam_notes" in sql:
            return [{"atom_id": a} for a in staff_deleted]
        return DEFAULT

    conn.transaction = MagicMock(side_effect=lambda *a, **k: _transaction())
    conn.fetchval.side_effect = _fetchval
    conn.fetch.side_effect = _fetch
    return conn
