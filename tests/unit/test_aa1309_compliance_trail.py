"""AA-1309 — GET /admin/tenant-qa/compliance says who resolved a flag by name (the id stays in ``resolved_by``)."""
import json
import uuid
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest

from api.routers import admin_tenant_compliance as compliance

STAFF = str(uuid.UUID(int=7))
GONE = str(uuid.UUID(int=8))


def _flag(resolved_by):
    return {"codes": ["no_aa_subject"], "detail": json.dumps({"release_reason": "Contract allows it"}),
            "state": "resolved" if resolved_by else "open", "resolved_by": resolved_by}


class _Conn:
    def __init__(self, flags):
        self.flags = flags
        self.name_reads = []

    async def fetch(self, sql, *args):
        if "shared.admin_users" in sql:
            self.name_reads.append(args)
            return [{"id": STAFF, "username": "mai", "name": "Mai Tran"}]
        return [] if sql == compliance.OPEN_COUNTS_SQL else self.flags

    async def fetchval(self, sql, *args):
        return len(self.flags)


async def _list(conn):
    @asynccontextmanager
    async def acquire():
        yield conn
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(pool=SimpleNamespace(acquire=acquire))))
    out = await compliance.list_flags(request, state="all", kind=None, tenant_id=None, limit=50, offset=0)
    return out["data"]


@pytest.mark.asyncio
async def test_a_flag_names_the_person_who_resolved_it():
    conn = _Conn([_flag(f"admin:{STAFF}"), _flag(f"admin:{GONE}"), _flag("system:subject_gate"), _flag(None)])
    rows = await _list(conn)
    assert [r["resolved_by_name"] for r in rows] == ["Mai Tran", None, None, None]
    assert rows[0]["detail"]["release_reason"] == "Contract allows it"
    assert rows[2]["resolved_by"] == "system:subject_gate"


@pytest.mark.asyncio
async def test_open_flags_read_no_staff_name():
    conn = _Conn([_flag(None)])
    assert (await _list(conn))[0]["resolved_by_name"] is None
    assert conn.name_reads == []
