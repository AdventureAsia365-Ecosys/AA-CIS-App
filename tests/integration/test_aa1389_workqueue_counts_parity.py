"""AA-1389 — the CIS workqueue counts on real Postgres (root ADR 0025 6.4): every counter runs inside a READ ONLY
transaction (the database itself refuses a write), and the counts equal the My work counts of the same person, limited
to the tabs the CIS admin shows that role (AA-1390; serve keys = My work keys with a visible page, each count = the My
work count).

conftest replays every migration. The connection has no outer transaction (a READ ONLY transaction cannot nest in
asyncpg), and the tests write nothing.
"""
import dataclasses
import os
import sys
from contextlib import asynccontextmanager
from types import SimpleNamespace

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.insert(0, os.path.dirname(__file__))
from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402

from api.core import role_tabs  # noqa: E402
from api.core.staff_authz import principal_from_role  # noqa: E402
from api.routers import admin_my_work  # noqa: E402
from api.services import open_items  # noqa: E402
from api.services import workqueue_counts as wc  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"


class _OneConnPool:
    def __init__(self, conn):
        self.conn = conn

    @asynccontextmanager
    async def acquire(self, timeout=None):
        yield self.conn

    def __getattr__(self, name):
        return getattr(self.conn, name)


@pytest_asyncio.fixture
async def conn():
    c = await asyncpg.connect(DSN)
    try:
        yield c
    finally:
        await c.close()


def _viewer(role: str) -> admin_my_work.Viewer:
    p = principal_from_role(role)
    return admin_my_work.Viewer(role=p.role, perms=p.perms, actor=None, is_business_owner=False)


@pytest.mark.asyncio
@pytest.mark.parametrize("role", ["admin", "content_lead", "content", "tenant_qa"])
async def test_serve_counts_equal_my_work_for_each_role(conn, role):
    pool = _OneConnPool(conn)
    tabs = role_tabs.tabs_for(role, role_tabs.default_matrix())
    assert (tabs is None) == (role == "admin")
    queues = await wc.count_queues(pool, _viewer(role), tabs=tabs)
    req = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(pool=pool)), headers={})
    summary = await admin_my_work.my_work_summary(req, principal_from_role(role))
    # AA-1406: a tile is served only in its registry band (a viewer who only watches a publisher queue, e.g. the
    # content role's aa_content_drafts without master.admin, sees it on Today but another app is not sent it)
    my_work = {t.key: t.count for t in summary.tiles
               if open_items.BASE_BAND.get(t.group) == wc.QUEUES.get(t.key) and wc.visible(t.key, tabs)}
    assert [q["key"] for q in queues] == list(my_work)
    assert all(q["available"] for q in queues), queues
    assert {q["key"]: q["counted"] for q in queues} == my_work


@pytest.mark.asyncio
async def test_a_counter_that_writes_is_refused_by_the_database(conn, monkeypatch):
    real = wc.tiles_for

    async def writes(c, viewer):
        await c.execute("CREATE TEMP TABLE aa1389_probe (x int)")
        return {"count": 1}

    def tiles(perms, role=None, *, is_business_owner=False, publishes=None):
        out = real(perms, role, is_business_owner=is_business_owner, publishes=publishes)
        return [dataclasses.replace(out[0], count=writes), *out[1:]]

    monkeypatch.setattr(wc, "tiles_for", tiles)
    queues = await wc.count_queues(_OneConnPool(conn), _viewer("admin"), tabs=None)
    assert queues[0]["available"] is False and queues[0]["counted"] is None
    assert all(q["available"] for q in queues[1:])
    assert await conn.fetchval("SELECT to_regclass('pg_temp.aa1389_probe')") is None


@pytest.mark.asyncio
async def test_migration_531_seeds_the_switch_and_limits_equal_to_the_compiled_defaults(conn):
    """CIS 534: the three cis.platform.workqueue.serve_* definitions, single approval, the bounds the code clamps to."""
    from shared import settings

    rows = await conn.fetch(
        "SELECT key, value_type, min_value, max_value, default_value, approval, scope_kind"
        " FROM shared.setting_definition WHERE key LIKE 'cis.platform.workqueue.serve%' ORDER BY key")
    assert [r["key"] for r in rows] == ["cis.platform.workqueue.serve_enabled",
                                        "cis.platform.workqueue.serve_per_client_per_minute",
                                        "cis.platform.workqueue.serve_per_minute"]
    for r in rows:
        d = settings.definition(r["key"])
        assert r["approval"] == "single" and r["scope_kind"] == "platform" and r["value_type"] == d.value_type
        assert (r["min_value"], r["max_value"]) == (d.min_value, d.max_value)
    assert await conn.fetchval("SELECT 1 FROM shared.schema_versions WHERE version = '534'") == 1
