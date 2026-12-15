"""The one-connection pool adapter of the export handler (moved out of handler.py by AA-1425)."""
import asyncio
import inspect


class _SingleConnAsPool:
    """AA-526 — process_export() owns exactly ONE asyncpg.Connection, Lambda-handler style: no
    asyncpg.Pool in scope the way other callers (e.g. a FastAPI request with request.app.state.pool)
    have. This thin adapter exposes the `.acquire()` async-context-manager shape the post-commit
    helpers call, yielding the SAME connection every time.
    Only for work that uses the pool from ONE task at a time (process_export's post-commit steps).
    AA-1425 (lesson S219): concurrent work on one connection collides ("another operation is in progress") and
    fails open, so a second task that touches the pool while the first holds it gets a RuntimeError that names the
    fix: a real pool (open_job_pool). Nested use by the holding task itself is sequential and stays allowed."""

    def __init__(self, conn):
        self._conn = conn
        self._holder = None     # the task using the connection now
        self._depth = 0

    def _enter(self):
        task = asyncio.current_task()
        if self._holder is not None and self._holder is not task:
            raise RuntimeError("single connection in use: use open_job_pool")
        self._holder = task
        self._depth += 1

    def _leave(self):
        self._depth -= 1
        if self._depth == 0:
            self._holder = None

    def acquire(self):
        return self

    async def __aenter__(self):
        self._enter()
        return self._conn

    async def __aexit__(self, *exc):
        self._leave()
        return False

    def __getattr__(self, name):
        # AA-1049: the pool-level helpers (fetchval / execute) the recompute enqueue calls run on the same connection.
        attr = getattr(self._conn, name)
        if not inspect.iscoroutinefunction(attr):
            return attr

        async def call(*args, **kwargs):
            self._enter()
            try:
                return await attr(*args, **kwargs)
            finally:
                self._leave()
        return call
